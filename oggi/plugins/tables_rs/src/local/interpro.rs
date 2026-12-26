// Public precomputed annotations only. Validate every ID before the first request.
use super::*;
pub(super) mod architecture;
pub(super) mod lookup;
use std::{
    process::{Command, Stdio},
    time::Duration,
};
type Table = csv::Writer<Vec<u8>>;
fn accession(id: &str) -> bool {
    let b = id.as_bytes();
    let alpha = |x: u8| x.is_ascii_uppercase();
    let digit = |x: u8| x.is_ascii_digit();
    let group = |part: &[u8]| {
        alpha(part[0]) && part[1..3].iter().all(u8::is_ascii_alphanumeric) && digit(part[3])
    };
    matches!(b.len(), 6 | 10)
        && alpha(b[0])
        && digit(b[1])
        && if b"OPQ".contains(&b[0]) {
            b.len() == 6 && digit(b[5]) && b[2..5].iter().all(u8::is_ascii_alphanumeric)
        } else {
            group(&b[2..6]) && (b.len() == 6 || group(&b[6..10]))
        }
}
fn fetch(curl: &str, url: &str) -> Result<Option<Vec<u8>>> {
    let data = Command::new(curl)
        .args([
            "-q",
            "--http1.1",
            "--silent",
            "--show-error",
            "--proto",
            "=https",
            "--globoff",
            "--connect-timeout",
            "15",
            "--max-time",
            "60",
            "--max-filesize",
            "8388608",
            "--retry",
            "2",
            "--retry-max-time",
            "90",
            "--write-out",
            "\n%{http_code}",
            url,
        ])
        .stdin(Stdio::null())
        .output()?;
    if !data.status.success() {
        return Err(format!("InterPro request failed ({})", data.status).into());
    }
    let pos = data
        .stdout
        .iter()
        .rposition(|&b| b == b'\n')
        .ok_or("Missing HTTP status")?;
    let body = &data.stdout[..pos];
    let status = &data.stdout[pos + 1..];
    match status {
        b"204" => Ok(None),
        b"200" => Ok(Some(body.to_vec())),
        _ => Err(format!("InterPro returned HTTP {}", String::from_utf8_lossy(status)).into()),
    }
}
fn list<'a>(v: &'a Value, key: &str) -> Result<&'a Vec<Value>> {
    v[key]
        .as_array()
        .ok_or_else(|| format!("Missing list: {key}").into())
}
fn number(v: &Value, key: &str) -> Result<u64> {
    v[key]
        .as_u64()
        .filter(|&n| n > 0)
        .ok_or_else(|| format!("Invalid {key}").into())
}
#[derive(Default)]
struct Counts {
    entries: BTreeSet<String>,
    locations: usize,
    fragments: usize,
    length: Option<u64>,
}
impl Counts {
    fn add(
        &mut self,
        entry: &Value,
        id: &str,
        db: &str,
        detail: &mut Table,
        notes: &mut Table,
    ) -> Result<()> {
        let meta = &entry["metadata"];
        let acc = field(meta, "accession")?;
        let title = field(meta, "name")?;
        let kind = field(meta, "type")?;
        let prefix = if db == "smart" { "SM" } else { "IPR" };
        if field(meta, "source_database")? != db
            || !acc
                .strip_prefix(prefix)
                .is_some_and(|s| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit()))
            || !self.entries.insert(acc.into())
            || title.trim().is_empty()
        {
            return Err("Unexpected or duplicate database entry".into());
        }
        let integrated = if db == "interpro" {
            acc
        } else {
            meta["integrated"].as_str().unwrap_or("")
        };
        notes.serialize((id, format!("{acc} · {title}")))?;
        let [protein] = list(entry, "proteins")?.as_slice() else {
            return Err("Expected a single matching protein".into());
        };
        let len = number(protein, "protein_length")?;
        if !field(protein, "accession")?.eq_ignore_ascii_case(id)
            || self.length.replace(len).is_some_and(|n| n != len)
        {
            return Err("Inconsistent protein accession or length".into());
        }
        let locations = list(protein, "entry_protein_locations")?;
        if locations.is_empty() {
            return Err("No locations in entry".into());
        }
        for (i, loc) in locations.iter().enumerate() {
            self.locations += 1;
            let fragments = list(loc, "fragments")?;
            if fragments.is_empty() {
                return Err("Empty fragment list".into());
            }
            for (j, part) in fragments.iter().enumerate() {
                let start = number(part, "start")?;
                let end = number(part, "end")?;
                if start > end || end > len {
                    return Err("Invalid fragment coordinates".into());
                }
                self.fragments += 1;
                detail.serialize((
                    id,
                    db,
                    acc,
                    kind,
                    title,
                    integrated,
                    i + 1,
                    j + 1,
                    start,
                    end,
                    len,
                ))?;
            }
        }
        Ok(())
    }
}

type Files = Vec<(String, Vec<u8>)>;
struct Record {
    notes: Vec<u8>,
    detail: Vec<u8>,
    summary: Vec<u8>,
    files: Files,
}
fn record(
    id: &str,
    db: &str,
    compact: bool,
    bytes: &mut usize,
    mut next_page: impl FnMut(&str, usize) -> Result<Option<Vec<u8>>>,
) -> Result<Record> {
    let mut notes = writer();
    let mut detail = writer();
    let mut summary = writer();
    let mut files = vec![];
    let base = format!("https://www.ebi.ac.uk/interpro/api/entry/{db}/protein/uniprot/{id}/?");
    let mut url = format!("{base}page_size=200");
    let mut visited = BTreeSet::new();
    let mut counts = Counts::default();
    let mut expected = None;
    loop {
        if visited.len() >= 50 || !visited.insert(url.clone()) {
            return Err("Invalid pagination loop".into());
        }
        let Some(body) = next_page(&url, visited.len())? else {
            if visited.len() > 1 {
                return Err("Incomplete InterPro results".into());
            }
            break;
        };
        *bytes += body.len();
        if *bytes > 64 * 1024 * 1024 {
            return Err("Response budget exceeded; split the list".into());
        }
        let response: Value = serde_json::from_slice(&body)?;
        let count = response["count"].as_u64().ok_or("Missing result count")?;
        if expected.replace(count).is_some_and(|old| old != count) {
            return Err("Result count changed during query".into());
        }
        for entry in list(&response, "results")? {
            counts.add(entry, id, db, &mut detail, &mut notes)?;
        }
        if !compact {
            files.push((format!("responses/{id}-{}.json", visited.len()), body))
        }
        match response.get("next") {
            Some(Value::Null) => break,
            Some(Value::String(next))
                if next.starts_with(&base)
                    && next.len() < 4096
                    && next
                        .bytes()
                        .all(|b| b.is_ascii_graphic() && !b"#\\".contains(&b)) =>
            {
                url = next.clone()
            }
            _ => return Err("Invalid InterPro pagination URL".into()),
        }
    }
    if counts.entries.len() as u64 != expected.unwrap_or(0) {
        return Err("Incomplete InterPro result count".into());
    }
    let status = if counts.entries.is_empty() {
        notes.serialize((id, ""))?;
        "no_match"
    } else {
        "matched"
    };
    summary.serialize((
        id,
        db,
        status,
        counts.entries.len(),
        counts.locations,
        counts.fragments,
    ))?;

    Ok(Record {
        notes: notes.into_inner()?,
        detail: detail.into_inner()?,
        summary: summary.into_inner()?,
        files,
    })
}

fn tables(records: &BTreeMap<String, Record>) -> Result<[Vec<u8>; 3]> {
    let mut notes = writer();
    let mut detail = writer();
    let mut summary = writer();
    notes.write_record(["id", "annotation"])?;
    detail.write_record([
        "id", "database", "entry", "type", "name", "interpro", "location", "fragment", "start",
        "end", "length",
    ])?;
    summary.write_record([
        "id",
        "database",
        "status",
        "entries",
        "locations",
        "fragments",
    ])?;

    let mut tables = [
        summary.into_inner()?,
        notes.into_inner()?,
        detail.into_inner()?,
    ];
    for record in records.values() {
        tables[0].extend_from_slice(&record.summary);
        tables[1].extend_from_slice(&record.notes);
        tables[2].extend_from_slice(&record.detail);
    }
    Ok(tables)
}

// Replay saved JSON through the same parser. Never follow a URL from the cache.
fn restore(
    entries: &Value,
    path: &str,
    db: &str,
    bytes: &mut usize,
) -> Result<(BTreeMap<String, Record>, lookup::Audit)> {
    let mut z = zip::ZipArchive::new(File::open(path)?)?;
    if z.len() > 5100 || entries.as_u64() != Some(z.len() as u64) {
        return Err("Invalid annotation ZIP directory".into());
    }
    let mut limit = 128u64 << 20;
    let summary = super::archive_text(&mut z, "summary.tsv", &mut limit)?;
    let mut pages: BTreeSet<_> = z
        .file_names()
        .filter(|n| n.starts_with("responses/"))
        .map(str::to_owned)
        .collect();
    let mut rows = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(summary.as_bytes());
    let mut records = BTreeMap::new();
    for row in rows.records() {
        let row = row?;
        let id = row.get(0).ok_or("Missing cached accession")?;
        if row.len() != 6
            || !accession(id)
            || row.get(1) != Some(db)
            || records.contains_key(id)
            || records.len() >= 100
        {
            return Err("Wrong database, duplicate or invalid cached accession".into());
        }
        let item = record(id, db, false, bytes, |_, index| {
            let name = format!("responses/{id}-{index}.json");
            if !pages.remove(&name) {
                if index == 1 && &row[2] == "no_match" {
                    return Ok(None);
                }
                return Err("Missing cached InterPro page".into());
            }
            let mut left = 8u64 << 20;
            Ok(Some(
                super::archive_text(&mut z, &name, &mut left)?.into_bytes(),
            ))
        })?;
        records.insert(id.to_owned(), item);
    }
    if records.is_empty() || !pages.is_empty() {
        return Err("Empty report or unexpected cached page".into());
    }
    let [expected, notes, detail] = tables(&records)?;
    if summary.as_bytes() != expected
        || super::archive_text(&mut z, "annotations.tsv", &mut limit)?.as_bytes() != notes
        || super::archive_text(&mut z, "matches.tsv", &mut limit)?.as_bytes() != detail
    {
        return Err("Saved annotation tables disagree with response pages".into());
    }
    let checked = lookup::check(&mut z, db, &records)?;
    Ok((records, checked))
}

pub(super) fn run(op: &str, v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let compact = op == "annotation-lookup";
    let db = if compact {
        "interpro"
    } else {
        field(v, "database")?
    };
    if !matches!(db, "smart" | "interpro") {
        return Err("Invalid annotation source".into());
    }
    let ids: BTreeSet<_> = lines(path)?
        .into_iter()
        .map(|s| s.to_ascii_uppercase())
        .collect();
    if ids.len() > 100 || !ids.iter().all(|id| accession(id)) {
        return Err("Expected up to 100 canonical UniProt accessions, one per line".into());
    }

    let mut bytes = 0;
    let prior = v["resume-report"].as_str().filter(|p| !p.is_empty());
    let mut records = if let Some(src) = prior {
        restore(&v["resume-entries"], src, db, &mut bytes)?.0
    } else {
        BTreeMap::new()
    };
    // Validate both complete inputs before any network access. Never replace
    // an earlier result silently, including an explicit no-match declaration.
    let mut from_retry = BTreeMap::new();
    if let Some(src) = v["retry-report"].as_str().filter(|p| !p.is_empty()) {
        if prior.is_none() || prior == Some(src) {
            return Err("Expected separate original and retry reports".into());
        }
        let retry = restore(&v["retry-entries"], src, db, &mut bytes)?.0;
        if !retry.keys().any(|id| ids.contains(id)) {
            return Err("No requested accessions in retry report".into());
        }
        for (id, row) in retry {
            if let Some(old) = records.get(&id) {
                if old.summary != row.summary || old.notes != row.notes || old.detail != row.detail
                {
                    return Err(format!("Conflicting annotation reports for {id}").into());
                }
                from_retry.insert(id, "both");
            } else {
                from_retry.insert(id.clone(), "retry");
                records.insert(id, row);
            }
        }
    }
    records.retain(|id, _| ids.contains(id));
    let keep = v["keep-completed"] == true;
    let mut first = true;
    let mut pending = String::new();
    let mut audit = writer();
    audit.write_record(["id", "database", "source", "status"])?;
    let mut stopped = false;
    for id in ids {
        if records.contains_key(&id) {
            audit.serialize((
                &id,
                db,
                from_retry.get(&id).copied().unwrap_or("cache"),
                "complete",
            ))?;
            continue;
        }
        let reason = if v["fetch"] != true {
            "not_cached"
        } else if stopped {
            "not_attempted"
        } else {
            let item = record(&id, db, compact, &mut bytes, |url, _| {
                if !first {
                    std::thread::sleep(Duration::from_millis(500))
                }
                first = false;
                fetch(field(v, "curl")?, url)
            });
            match item {
                Ok(row) => {
                    records.insert(id.clone(), row);
                    audit.serialize((&id, db, "online", "complete"))?;
                    continue;
                }
                Err(error) if !keep => return Err(error),
                Err(error) => {
                    let msg = error.to_string();
                    if bytes > 64 * 1024 * 1024 {
                        stopped = true;
                        "response_limit"
                    } else if msg == "InterPro returned HTTP 429" {
                        stopped = true;
                        "rate_limited"
                    } else if msg.starts_with("InterPro request failed")
                        || msg.starts_with("InterPro returned HTTP")
                    {
                        "request_failed"
                    } else {
                        "invalid_response"
                    }
                }
            }
        };
        if !keep {
            return Err(
                format!("No cached result for {id}, enable fetch or keep completed").into(),
            );
        }
        audit.serialize((&id, db, "none", reason))?;
        writeln!(pending, "{id}")?;
    }
    if records.is_empty() {
        return Err("No complete annotation results".into());
    }
    let [summary, notes, detail] = tables(&records)?;
    if compact {
        out.write_all(&notes)?;
        return Ok(());
    }
    let mut files: Files = records.into_values().flat_map(|r| r.files).collect();
    if prior.is_some() || keep {
        files.push(("lookup.tsv".into(), audit.into_inner()?));
        if !pending.is_empty() {
            files.push(("retry.txt".into(), pending.into_bytes()))
        }
    }
    if v["architecture"] == true {
        files.extend(architecture::online(&summary, &detail)?)
    }
    files.extend([
        ("summary.tsv".into(), summary),
        ("annotations.tsv".into(), notes),
        ("matches.tsv".into(), detail),
    ]);
    archive(files, out)
}
