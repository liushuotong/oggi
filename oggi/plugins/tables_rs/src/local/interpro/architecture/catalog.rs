// Resolve only explicit IPR links. Signature coordinates remain with their source.
use super::*;
mod collection;
type Dictionary = BTreeMap<String, (String, String)>;
type Inventory = BTreeMap<String, (Option<usize>, BTreeSet<String>)>;
pub(in crate::local) struct Projection {
    pub(in crate::local) inventory: Inventory,
    pub(in crate::local) table: Vec<u8>,
    pub(in crate::local) links: Vec<u8>,
}

fn dictionary(path: &str) -> Result<BTreeMap<String, (String, String)>> {
    let mut raw = Vec::new();
    crate::input(path)?
        .take((64 << 20) + 1)
        .read_to_end(&mut raw)?;
    if raw.len() > 64 << 20 {
        return Err("InterPro entry list exceeds 64 MiB".into());
    }
    let mut r = csv::ReaderBuilder::new()
        .quoting(false)
        .delimiter(b'\t')
        .from_reader(raw.as_slice());
    if !r
        .headers()?
        .iter()
        .eq(["ENTRY_AC", "ENTRY_TYPE", "ENTRY_NAME"])
    {
        return Err("Expected ENTRY_AC, ENTRY_TYPE, ENTRY_NAME in entry.list".into());
    }
    let mut dict = BTreeMap::new();
    for (i, row) in r.records().enumerate() {
        let row = row?;
        let acc = &row[0];
        let kind = row[1].to_ascii_lowercase();
        let name = row[2].trim();
        if dict.len() >= 500000
            || !acc
                .strip_prefix("IPR")
                .is_some_and(|n| n.len() == 6 && n.bytes().all(|b| b.is_ascii_digit()))
            || !valid_type(&kind)
            || name.is_empty()
            || name.len() > 4096
            || name.chars().any(char::is_control)
            || dict
                .insert(acc.to_owned(), (kind, name.to_owned()))
                .is_some()
        {
            return Err(format!("Invalid or duplicate entry.list record {}", i + 2).into());
        }
    }
    if dict.is_empty() {
        return Err("Empty InterPro entry list".into());
    }
    Ok(dict)
}

pub(super) fn resolve(batch: &Batch, path: &str) -> Result<Projection> {
    batch.validate()?;
    let external = if path.is_empty() {
        None
    } else {
        Some(dictionary(path)?)
    };
    resolve_with(batch, external.as_ref())
}
fn resolve_with(batch: &Batch, external: Option<&Dictionary>) -> Result<Projection> {
    let dict = external.unwrap_or(&batch.embedded);
    for (acc, (kind, _)) in &batch.embedded {
        if dict.get(acc).is_some_and(|(k, _)| k != kind) {
            return Err(format!("Conflicting entry type for {acc}").into());
        }
    }
    let mut table = writer();
    let mut links = writer();
    let mut inventory = Inventory::new();
    table.write_record(["id", "entry", "type", "name"])?;
    links.write_record([
        "id",
        "database",
        "source_entry",
        "interpro",
        "type",
        "status",
    ])?;
    for (id, p) in &batch.proteins {
        if id.trim() != id {
            return Err("Unexpected whitespace in annotation ID".into());
        }
        let mut known = BTreeSet::new();
        let mut sources = BTreeSet::new();
        for (db, t) in &p.tracks {
            let direct = db == "interpro";
            if !direct {
                sources.insert(db.clone());
            }
            if t.entries.is_empty() {
                links.serialize((id, db, "", "", "", "no_match"))?;
                if links.get_ref().len() > 64 << 20 {
                    return Err("InterPro mapping exceeds 64 MiB".into());
                }
            }
            for (entry, (kind, _, ipr)) in &t.entries {
                if direct && !ipr.is_empty() && ipr != "-" && ipr != entry {
                    return Err(format!("Conflicting InterPro accession for {entry}").into());
                }
                let acc = if direct { entry } else { ipr };
                if acc.is_empty() || acc == "-" {
                    links.serialize((id, db, entry, "", "", "unintegrated"))?;
                    if links.get_ref().len() > 64 << 20 {
                        return Err("InterPro mapping exceeds 64 MiB".into());
                    }
                    continue;
                }
                let (category, name) = dict
                    .get(acc)
                    .ok_or_else(|| format!("Missing InterPro entry in entry.list: {acc} (provide --entry-list if JSON lacks type)"))?;
                if direct && kind != "signature" && !kind.eq_ignore_ascii_case(category) {
                    return Err(format!("Conflicting entry type for {acc}").into());
                }
                links.serialize((
                    id,
                    db,
                    entry,
                    acc,
                    category,
                    if direct { "direct" } else { "linked" },
                ))?;
                if known.insert(acc) {
                    table.serialize((id, acc, category, name))?;
                }
                if table.get_ref().len() > 64 << 20 || links.get_ref().len() > 64 << 20 {
                    return Err("InterPro mapping exceeds 64 MiB".into());
                }
            }
        }
        let present = !known.is_empty() || p.tracks.contains_key("interpro");
        inventory.insert(id.clone(), (present.then_some(known.len()), sources));
    }
    Ok(Projection {
        inventory,
        table: table.into_inner()?,
        links: links.into_inner()?,
    })
}
pub(in crate::local) fn load_report(v: &Value, path: &str, list: &str) -> Result<Projection> {
    resolve(&load(v, path)?, list)
}

pub(super) fn valid_type(kind: &str) -> bool {
    matches!(
        kind,
        "active_site"
            | "binding_site"
            | "conserved_site"
            | "domain"
            | "family"
            | "homologous_superfamily"
            | "ptm"
            | "repeat"
    )
}

// A saved projection is a type dictionary, not a replacement for the evidence.
// Rebuild both tables from the source tracks and require an exact round trip.
pub(in crate::local) struct Replay {
    pub projection: Projection,
    pub omitted: BTreeMap<String, String>,
    pub selection: Option<Vec<u8>>,
    pub ids: Option<Vec<u8>>,
}

fn restore_types(batch: &mut Batch, raw: &[u8]) -> Result<()> {
    let mut r = table(raw);
    if !r.headers()?.iter().eq(["id", "entry", "type", "name"]) {
        return Err("Invalid integrated.tsv header".into());
    }
    for row in r.records() {
        let row = row?;
        let (acc, kind, name) = (&row[1], &row[2], &row[3]);
        if !acc
            .strip_prefix("IPR")
            .is_some_and(|s| s.len() == 6 && s.bytes().all(|c| c.is_ascii_digit()))
            || !valid_type(kind)
            || name.trim().is_empty()
            || name.len() > 4096
            || name.chars().any(char::is_control)
        {
            return Err("Invalid embedded InterPro metadata".into());
        }
        let value = (kind.to_string(), name.to_string());
        if batch
            .embedded
            .entry(acc.to_owned())
            .or_insert_with(|| value.clone())
            != &value
        {
            return Err("Inconsistent embedded InterPro metadata".into());
        }
    }
    Ok(())
}

fn omissions(batch: &Batch, raw: &[u8]) -> Result<BTreeMap<String, String>> {
    let mut r = table(raw);
    if !r.headers()?.iter().eq([
        "id",
        "view",
        "status",
        "original_entries",
        "selected_entries",
    ]) {
        return Err("Invalid selection.tsv header".into());
    }
    let mut seen = BTreeSet::new();
    let mut omitted = BTreeMap::new();
    let mut view = None;
    for row in r.records() {
        let row = row?;
        let (id, mode, state) = (key(&row[0])?, &row[1], &row[2]);
        let before = row[3].parse::<usize>()?;
        let after = row[4].parse::<usize>()?;
        if !matches!(mode, "smart" | "ipr")
            || view.get_or_insert_with(|| mode.to_string()) != mode
            || seen.len() >= 10000
            || !seen.insert(id.to_string())
            || id.trim() != id
            || before < after
            || before > 100000
        {
            return Err("Invalid annotation selection".into());
        }
        if let Some(p) = batch.proteins.get(id) {
            let actual: usize = p.tracks.values().map(|t| t.entries.len()).sum();
            if actual != after
                || state
                    != if after == 0 {
                        "reported_no_match"
                    } else {
                        "selected"
                    }
                || (mode == "smart" && p.tracks.keys().any(|k| !k.eq_ignore_ascii_case("smart")))
                || (mode == "ipr"
                    && p.tracks.iter().any(|(db, t)| {
                        db != "interpro"
                            && (t.entries.is_empty()
                                || t.entries
                                    .values()
                                    .any(|(_, _, acc)| matches!(acc.as_str(), "" | "-")))
                    }))
            {
                return Err("Selection disagrees with annotation tracks".into());
            }
        } else {
            if after != 0
                || !matches!(
                    (mode, state),
                    ("smart", "source_absent") | ("ipr", "no_explicit_link")
                )
            {
                return Err("Absent protein in annotation selection".into());
            }
            omitted.insert(id.to_owned(), state.to_owned());
        }
    }
    if seen.is_empty() || seen.len() != batch.proteins.len() + omitted.len() {
        return Err("Incomplete annotation selection".into());
    }
    Ok(omitted)
}

pub(in crate::local) fn replay(
    v: &Value,
    path: &str,
    list: Option<&str>,
) -> Result<Option<Replay>> {
    if !path.to_ascii_lowercase().ends_with(".zip") {
        return Ok(None);
    }
    let mut z = zip::ZipArchive::new(File::open(path)?)?;
    if v["entry-count"].as_u64() != Some(z.len() as u64) {
        return Err("Ambiguous annotation archive".into());
    }
    let mut limit = 256u64 << 20;
    if z.index_for_name("reports.tsv").is_some() {
        return Ok(Some(collection::read(&mut z, list, &mut limit)?));
    }
    if z.index_for_name("integrated.tsv").is_none()
        && z.index_for_name("links.tsv").is_none()
        && z.index_for_name("selection.tsv").is_none()
    {
        return Ok(None);
    }
    let dict = list.map(dictionary).transpose()?;
    Ok(Some(one(&mut z, "", dict.as_ref(), &mut limit, None)?))
}
fn one(
    z: &mut zip::ZipArchive<File>,
    prefix: &str,
    dict: Option<&Dictionary>,
    limit: &mut u64,
    manifest: Option<&csv::StringRecord>,
) -> Result<Replay> {
    let has = |name: &str| z.index_for_name(&format!("{prefix}{name}")).is_some();
    let embedded = has("integrated.tsv");
    let filtered = has("selection.tsv");
    if embedded != has("links.tsv") {
        return Err("Incomplete embedded annotation tables".into());
    }
    let mut read = |name: &str| archive_text(z, &format!("{prefix}{name}"), limit);
    let summary = read("summary.tsv")?;
    let matches = read("matches.tsv")?;
    let mut batch = Batch::default();
    batch.read_checked(summary.as_bytes(), matches.as_bytes(), filtered)?;
    batch.validate()?;
    let mut omitted = BTreeMap::new();
    let selection = if filtered {
        let raw = read("selection.tsv")?.into_bytes();
        omitted = omissions(&batch, &raw)?;
        Some(raw)
    } else {
        None
    };
    if let Some(row) = manifest {
        collection::check(row, &batch, selection.as_deref(), omitted.len())?;
    }
    let projection = if embedded {
        let raw = read("integrated.tsv")?;
        let links = read("links.tsv")?;
        restore_types(&mut batch, raw.as_bytes())?;
        let saved = resolve(&batch, "")?;
        if saved.table != raw.as_bytes() || saved.links != links.as_bytes() {
            return Err("Embedded tables disagree with source annotations".into());
        }
        if dict.is_some() {
            resolve_with(&batch, dict)?
        } else {
            saved
        }
    } else {
        // A filtered direct InterPro export may already carry entry types
        // in matches.tsv. Never infer them from a signature or title.
        for protein in batch.proteins.values() {
            if let Some(track) = protein.tracks.get("interpro") {
                for (acc, (kind, name, _)) in &track.entries {
                    if kind == "signature" {
                        continue;
                    }
                    let kind = kind.to_ascii_lowercase();
                    if !valid_type(&kind) || name.trim().is_empty() {
                        return Err("Invalid direct InterPro metadata".into());
                    }
                    let pair = (kind, name.clone());
                    if batch
                        .embedded
                        .entry(acc.clone())
                        .or_insert_with(|| pair.clone())
                        != &pair
                    {
                        return Err("Conflicting direct InterPro metadata".into());
                    }
                }
            }
        }
        resolve_with(&batch, dict)?
    };
    Ok(Replay {
        projection,
        omitted,
        selection,
        ids: None,
    })
}
