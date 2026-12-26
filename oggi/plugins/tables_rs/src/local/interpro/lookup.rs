// A lookup log is optional on older exports. When present it must account for
// every completed response and exactly the accessions in the retry list.
use super::*;

#[derive(Default)]
pub(in crate::local) struct Audit {
    pub(in crate::local) pending: BTreeMap<(String, String), String>,
    pub(in crate::local) files: Files,
}

pub(super) fn check(
    z: &mut zip::ZipArchive<File>,
    db: &str,
    records: &BTreeMap<String, Record>,
) -> Result<Audit> {
    let mut audit = Audit::default();
    let retry = z.index_for_name("retry.txt").is_some();
    if z.index_for_name("lookup.tsv").is_none() {
        if retry {
            return Err("Retry list without lookup log".into());
        }
        return Ok(audit);
    }
    let mut budget = 64 << 10;
    let raw = super::super::archive_text(z, "lookup.tsv", &mut budget)?;
    let mut input = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(raw.as_bytes());
    if !input
        .headers()?
        .iter()
        .eq(["id", "database", "source", "status"])
    {
        return Err("Invalid lookup header".into());
    }
    let mut seen = BTreeSet::new();
    let mut expected = String::new();
    for row in input.records() {
        let row = row?;
        let id = &row[0];
        if !accession(id)
            || id != id.to_ascii_uppercase()
            || &row[1] != db
            || !seen.insert(id.to_owned())
            || seen.len() > 100
        {
            return Err("Invalid lookup ID, source or duplicate".into());
        }
        let status = &row[3];
        if records.contains_key(id) {
            if status != "complete" || !matches!(&row[2], "online" | "retry" | "both" | "cache") {
                return Err("Completed result conflicts with lookup log".into());
            }
        } else {
            if &row[2] != "none" || !valid_reason(status) {
                return Err("Unresolved result conflicts with lookup log".into());
            }
            writeln!(expected, "{id}")?;
            audit
                .pending
                .insert((id.to_owned(), db.to_owned()), status.to_owned());
        }
    }
    if !records.keys().all(|id| seen.contains(id)) || retry == expected.is_empty() {
        return Err("Lookup log does not cover summary or retry list".into());
    }
    if retry {
        let saved = super::super::archive_text(z, "retry.txt", &mut budget)?;
        if saved != expected {
            return Err("Retry list disagrees with lookup log".into());
        }
        audit
            .files
            .push(("retry.txt".into(), expected.into_bytes()));
    }
    audit.files.push(("lookup.tsv".into(), raw.into_bytes()));
    Ok(audit)
}

fn valid_reason(s: &str) -> bool {
    matches!(
        s,
        "not_cached"
            | "request_failed"
            | "rate_limited"
            | "not_attempted"
            | "invalid_response"
            | "response_limit"
    )
}

impl Audit {
    pub(super) fn combined_files(&self) -> Result<Files> {
        if self.pending.is_empty() {
            return Ok(Vec::new());
        }
        let mut files = Vec::new();
        let mut table = writer();
        table.write_record(["id", "database", "status"])?;
        for ((id, db), status) in &self.pending {
            table.serialize((id, db, status))?;
        }
        files.push(("pending-lookups.tsv".into(), table.into_inner()?));
        for db in ["interpro", "smart"] {
            let mut ids = String::new();
            for (id, source) in self.pending.keys() {
                if source == db {
                    writeln!(ids, "{id}")?
                }
            }
            if !ids.is_empty() {
                files.push((format!("retry-{db}.txt"), ids.into_bytes()))
            }
        }
        Ok(files)
    }
}

fn combined(z: &mut zip::ZipArchive<File>) -> Result<Audit> {
    if ["lookup.tsv", "retry.txt", "reports.tsv"]
        .iter()
        .any(|f| z.index_for_name(f).is_some())
    {
        return Err("Conflicting source and combined lookup metadata".into());
    }
    let mut budget = 64 << 10;
    let data = super::super::archive_text(z, "pending-lookups.tsv", &mut budget)?;
    let mut r = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(data.as_bytes());
    let mut audit = Audit::default();
    if !r.headers()?.iter().eq(["id", "database", "status"]) {
        return Err("Invalid pending lookup header".into());
    }
    for row in r.records() {
        let row = row?;
        let id = &row[0];
        let db = &row[1];
        let status = &row[2];
        if !accession(id)
            || id != id.to_ascii_uppercase()
            || !matches!(db, "smart" | "interpro")
            || !valid_reason(status)
            || audit
                .pending
                .insert((id.to_owned(), db.to_owned()), status.to_owned())
                .is_some()
        {
            return Err("Invalid or repeated pending lookup".into());
        }
    }
    if audit.pending.is_empty() {
        return Err("Empty pending lookup log".into());
    }
    audit.files = audit.combined_files()?;
    for db in ["interpro", "smart"] {
        let name = format!("retry-{db}.txt");
        let expected = audit
            .files
            .iter()
            .find(|(key, _)| key == &name)
            .map(|(_, v)| v.as_slice());
        let stored = if z.index_for_name(&name).is_some() {
            Some(super::super::archive_text(z, &name, &mut budget)?)
        } else {
            None
        };
        if expected != stored.as_deref().map(str::as_bytes)
            || expected.is_some_and(|v| v.iter().filter(|&&b| b == b'\n').count() > 100)
        {
            return Err("Inconsistent or oversized per-source retry list".into());
        }
    }
    let summary = super::super::archive_text(z, "summary.tsv", &mut (128 << 20))?;
    let mut r = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(summary.as_bytes());
    let id = crate::columns(r.headers()?, "id")?;
    let db = crate::columns(r.headers()?, "database")?;
    for row in r.records() {
        let row = row?;
        if audit
            .pending
            .contains_key(&(row[id].to_owned(), row[db].to_owned()))
        {
            return Err("Completed source also marked pending".into());
        }
    }
    Ok(audit)
}

pub(in crate::local) fn load(entries: &Value, path: &str) -> Result<Audit> {
    if !path.to_ascii_lowercase().ends_with(".zip") {
        return Ok(Audit::default());
    }
    let mut z = zip::ZipArchive::new(File::open(path)?)?;
    if entries.as_u64() != Some(z.len() as u64) {
        return Err("Ambiguous annotation ZIP directory".into());
    }
    if [
        "pending-lookups.tsv",
        "retry-interpro.txt",
        "retry-smart.txt",
    ]
    .iter()
    .any(|name| z.index_for_name(name).is_some())
    {
        return combined(&mut z);
    }
    if z.index_for_name("lookup.tsv").is_none() && z.index_for_name("retry.txt").is_none() {
        return Ok(Audit::default());
    }
    if [
        "reports.tsv",
        "selection.tsv",
        "integrated.tsv",
        "links.tsv",
    ]
    .iter()
    .any(|name| z.index_for_name(name).is_some())
    {
        return Err("Lookup metadata requires an original query report".into());
    }
    let text = super::super::archive_text(&mut z, "summary.tsv", &mut (128 << 20))?;
    let db = text
        .lines()
        .nth(1)
        .and_then(|r| r.split('\t').nth(1))
        .filter(|s| matches!(*s, "smart" | "interpro"))
        .ok_or("Missing query database")?;
    let (_, audit) = restore(entries, path, db, &mut 0)?;
    Ok(audit)
}
