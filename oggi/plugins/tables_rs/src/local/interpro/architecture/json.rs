// Import existing protein annotations. Sequence text is used only for length.
use super::*;

pub(in crate::local) fn accepts(path: &str) -> bool {
    let p = path.to_ascii_lowercase();
    p.ends_with(".json") || p.ends_with(".json.gz") || super::xml::accepts(path)
}
fn list<'a>(obj: &'a Value, k: &str) -> Result<&'a [Value]> {
    Ok(obj[k]
        .as_array()
        .ok_or_else(|| format!("Expected InterProScan array: {k}"))?)
}
fn label<'a>(obj: &'a Value, k: &str) -> Result<&'a str> {
    let s = key(field(obj, k)?)?;
    if s.trim() != s {
        return Err("Unexpected whitespace in annotation identifier".into());
    }
    Ok(s)
}
fn title(obj: &Value) -> Result<&str> {
    let s = obj["description"]
        .as_str()
        .filter(|t| !t.trim().is_empty())
        .or_else(|| obj["name"].as_str())
        .unwrap_or("-");
    if s.len() > 4096 || s.chars().any(char::is_control) {
        return Err("Invalid InterProScan label".into());
    }
    Ok(s)
}
fn coord(obj: &Value) -> Result<Span> {
    let n = |k: &str| {
        obj[k]
            .as_u64()
            .filter(|n| *n > 0)
            .ok_or("Invalid InterProScan coordinate")
    };
    let (a, b) = (n("start")?, n("end")?);
    if a > b {
        return Err("Reversed InterProScan interval".into());
    }
    Ok((a, b))
}
fn spans(loc: &Value) -> Result<Vec<Span>> {
    let outer = coord(loc)?;
    let mut parts = None;
    for k in ["location-fragments", "locationFragments", "fragments"] {
        if !loc[k].is_null() && parts.replace(list(loc, k)?).is_some() {
            return Err("Ambiguous InterProScan fragments".into());
        }
    }
    let Some(parts) = parts.filter(|x| !x.is_empty()) else {
        return Ok(vec![outer]);
    };
    let mut spans = parts.iter().map(coord).collect::<Result<Vec<_>>>()?;
    spans.sort_unstable();
    if spans[0].0 != outer.0
        || spans.last().unwrap().1 != outer.1
        || spans.windows(2).any(|p| p[0].1 >= p[1].0)
    {
        return Err("Inconsistent InterProScan fragments".into());
    }
    Ok(spans)
}

pub(super) fn parse(path: &str) -> Result<Batch> {
    let mut buf = Vec::new();
    crate::input(path)?
        .take((32 << 20) + 1)
        .read_to_end(&mut buf)?;
    if buf.len() > 32 << 20 {
        return Err("InterProScan report exceeds 32 MiB".into());
    }
    let bytes = buf.strip_prefix(&[239, 187, 191]).unwrap_or(&buf);
    let mut batch = Batch::default();
    let mut expanded = 0usize;
    let mut record = |protein: &Value| -> Result<()> {
        // Identifiers are unique across records. Drop record-local counters immediately.
        let mut counters = BTreeMap::new();
        let seq = protein
            .get("sequence")
            .filter(|s| !s.is_null())
            .map(|s| {
                s.as_str()
                    .filter(|x| {
                        x.is_ascii()
                            && !x
                                .bytes()
                                .any(|b| b.is_ascii_whitespace() || b.is_ascii_control())
                    })
                    .map(|x| x.len() as u64)
                    .ok_or("Invalid sequence length")
            })
            .transpose()?;
        let len = match protein.get("length") {
            Some(n) => n.as_u64().filter(|&n| seq.is_none_or(|x| x == n)),
            None => seq,
        }
        .filter(|n| (1..=1_000_000_000).contains(n))
        .ok_or("Missing or inconsistent InterProScan length")?;
        let ids = list(protein, "xref")?;
        let matches = list(protein, "matches")?;
        if ids.is_empty() || ids.len() + batch.proteins.len() > 10000 {
            return Err("Missing or excessive InterProScan identifiers".into());
        }
        for x in ids {
            let id = label(x, "id")?;
            let mut p = Protein {
                length: Some(len),
                ..Protein::default()
            };
            if matches.is_empty() {
                p.tracks.entry("interproscan".into()).or_default();
            }
            if batch.proteins.insert(id.to_string(), p).is_some() {
                return Err("Duplicate InterProScan identifier".into());
            }
        }
        for m in matches {
            let sig = &m["signature"];
            let db = label(&sig["signatureLibraryRelease"], "library")?.to_ascii_lowercase();
            if db == "interpro" || db == "interproscan" {
                return Err("Reserved signature library".into());
            }
            let acc = label(sig, "accession")?;
            let name = title(sig)?;
            let entry = &sig["entry"];
            let ipr = if entry.is_null() {
                ""
            } else {
                let ipr = label(entry, "accession")?;
                if !ipr
                    .strip_prefix("IPR")
                    .is_some_and(|s| s.len() == 6 && s.bytes().all(|b| b.is_ascii_digit()))
                {
                    return Err("Invalid integrated accession".into());
                }
                if !entry["type"].is_null() {
                    let kind = label(entry, "type")?
                        .to_ascii_lowercase()
                        .replace([' ', '-'], "_");
                    if !catalog::valid_type(&kind) {
                        return Err("Unknown integrated entry type".into());
                    }
                    let desc = title(entry)?;
                    let meta = (kind, desc.to_owned());
                    if batch
                        .embedded
                        .entry(ipr.into())
                        .or_insert_with(|| meta.clone())
                        != &meta
                    {
                        return Err("Conflicting integrated entry metadata".into());
                    }
                }
                ipr
            };
            let locations = list(m, "locations")?;
            if locations.is_empty() {
                return Err("InterProScan match without locations".into());
            }
            for loc in locations {
                let fragments = spans(loc)?;
                if fragments.len() * ids.len() > 100000 - batch.count {
                    return Err("Too many expanded annotation fragments".into());
                }
                for x in ids {
                    let id = label(x, "id")?;
                    let n = counters.entry((id, db.clone(), acc)).or_insert(0);
                    *n += 1;
                    for (j, &span) in fragments.iter().enumerate() {
                        expanded += id.len() + db.len() + acc.len() + name.len() + ipr.len() + 80;
                        if expanded > 64 << 20 {
                            return Err("Expanded annotations exceed 64 MiB".into());
                        }
                        batch.insert(
                            [id, &db, acc, "signature", name, ipr],
                            (*n, j + 1),
                            span,
                            len,
                        )?;
                    }
                }
            }
        }
        Ok(())
    };
    if super::xml::accepts(path) {
        super::xml::read(std::str::from_utf8(bytes)?, record)?;
    } else {
        let root: Value = serde_json::from_slice(bytes)?;
        for protein in list(&root, "results")? {
            record(protein)?;
        }
    }
    if batch.proteins.is_empty() {
        return Err("Empty InterProScan report".into());
    }
    Ok(batch)
}

pub(in crate::local) fn flat(path: &str, w: &mut Table) -> Result<()> {
    let batch = parse(path)?;
    for (id, p) in batch.proteins {
        for (db, t) in p.tracks {
            for ((e, _, _), (a, b)) in t.fragments {
                let ipr = &t.entries[&e].2;
                let desc = batch.embedded.get(ipr).map_or("-", |x| &x.1);
                w.serialize((
                    &id,
                    &db,
                    &e,
                    a,
                    b,
                    if ipr.is_empty() { "-" } else { ipr },
                    desc,
                ))?;
                if w.get_ref().len() > 64 << 20 {
                    return Err("Annotation table exceeds 64 MiB".into());
                }
            }
        }
    }
    Ok(())
}
