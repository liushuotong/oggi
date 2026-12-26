// Read only canonical per-report tables. Never trust cached matrix totals or UI.
use super::*;
pub(super) fn check(
    row: &csv::StringRecord,
    batch: &Batch,
    selection: Option<&[u8]>,
    omitted: usize,
) -> Result<()> {
    if let Some(data) = selection {
        for record in table(data).records() {
            if record?[1] != row[2] {
                return Err("Inconsistent report view".into());
            }
        }
    } else if &row[2] != "all" {
        return Err("Missing report selection".into());
    }
    let mut counts = [batch.proteins.len() + omitted, 0, 0, 0, 0];
    for p in batch.proteins.values() {
        counts[1] += usize::from(p.tracks.values().any(|t| !t.entries.is_empty()));
        for t in p.tracks.values() {
            counts[2] += t.entries.len();
            counts[3] += t.locations.len();
            counts[4] += t.fragments.len();
        }
    }
    if counts[0] == 0 || !row.iter().skip(3).eq(counts.iter().map(usize::to_string)) {
        return Err("Report totals disagree with source tables".into());
    }
    Ok(())
}
fn append(dst: &mut csv::Writer<Vec<u8>>, data: &[u8], tag: &str) -> Result<()> {
    let mut r = table(data);
    if dst.get_ref().is_empty() {
        dst.write_record(r.headers()?)?;
        dst.flush()?;
    }
    for record in r.records() {
        let row = record?;
        let id = format!("{tag}:{}", &row[0]);
        dst.write_record(std::iter::once(id.as_str()).chain(row.iter().skip(1)))?;
        if dst.get_ref().len() > 64 << 20 {
            return Err("Combined annotation table exceeds 64 MiB".into());
        }
    }
    Ok(())
}
pub(super) fn read(
    z: &mut zip::ZipArchive<File>,
    list: Option<&str>,
    limit: &mut u64,
) -> Result<Replay> {
    if z.len() > 4096 {
        return Err("Too many annotation archive entries".into());
    }
    let mut folders = BTreeSet::new();
    for i in 0..z.len() {
        let f = z.by_index(i)?;
        let name = f.name();
        if f.is_symlink()
            || f.enclosed_name().is_none()
            || name.contains('\\')
            || name.chars().any(char::is_control)
            || name.split('/').any(|p| matches!(p, "." | ".."))
        {
            return Err("Unsafe annotation batch member".into());
        }
        if let Some((folder, _)) = name.split_once('/') {
            folders.insert(folder.to_owned());
        } else if matches!(
            name,
            "summary.tsv" | "matches.tsv" | "integrated.tsv" | "links.tsv" | "selection.tsv"
        ) {
            return Err("Mixed single and batch annotation ZIP".into());
        }
    }
    let index = archive_text(z, "reports.tsv", limit)?;
    let mut r = table(index.as_bytes());
    if !r.headers()?.iter().eq([
        "report",
        "source",
        "view",
        "identifiers",
        "matched",
        "entries",
        "locations",
        "fragments",
    ]) {
        return Err("Invalid reports.tsv".into());
    }
    let dict = list.map(dictionary).transpose()?;
    let (mut integrated, mut links, mut selected, mut ids) =
        (writer(), writer(), writer(), writer());
    ids.write_record(["id", "report", "original_id"])?;
    let mut inventory = Inventory::new();
    let mut omitted = BTreeMap::new();
    let mut seen = BTreeSet::new();
    let mut view = None;
    for (i, record) in r.records().enumerate() {
        let row = record?;
        let tag = &row[0];
        if i >= 128
            || tag != format!("R{:04}", i + 1)
            || !folders.remove(tag)
            || !seen.insert(key(&row[1])?.to_owned())
            || view.get_or_insert_with(|| row[2].to_string()) != &row[2]
        {
            return Err("Invalid annotation report index".into());
        }
        let saved = one(z, &format!("{tag}/"), dict.as_ref(), limit, Some(&row))
            .map_err(|e| format!("{tag}: {e}"))?;
        if inventory.len() + omitted.len() + saved.projection.inventory.len() + saved.omitted.len()
            > 100_000
        {
            return Err("Batch exceeds 100000 identifiers".into());
        }
        for id in saved
            .projection
            .inventory
            .keys()
            .chain(saved.omitted.keys())
        {
            ids.serialize((format!("{tag}:{id}"), tag, id))?;
            if ids.get_ref().len() > 64 << 20 {
                return Err("Report IDs exceed 64 MiB".into());
            }
        }
        append(&mut integrated, &saved.projection.table, tag)?;
        append(&mut links, &saved.projection.links, tag)?;
        if let Some(data) = saved.selection {
            append(&mut selected, &data, tag)?;
        }
        inventory.extend(
            saved
                .projection
                .inventory
                .into_iter()
                .map(|(id, v)| (format!("{tag}:{id}"), v)),
        );
        omitted.extend(
            saved
                .omitted
                .into_iter()
                .map(|(id, v)| (format!("{tag}:{id}"), v)),
        );
    }
    if seen.is_empty() || !folders.is_empty() {
        return Err("Empty or incomplete report index".into());
    }
    Ok(Replay {
        projection: Projection {
            inventory,
            table: integrated.into_inner()?,
            links: links.into_inner()?,
        },
        omitted,
        selection: if selected.get_ref().is_empty() {
            None
        } else {
            Some(selected.into_inner()?)
        },
        ids: Some(ids.into_inner()?),
    })
}
