// Resolve only public run accessions. Neither user input nor catalog data selects a host.
use super::*;
mod expansion;
type Paths = BTreeMap<String, Expected>;
fn valid(id: &str) -> bool {
    matches!(id.get(..3), Some("ERR" | "SRR" | "DRR"))
        && (9..=15).contains(&id.len())
        && id[3..].bytes().all(|c| c.is_ascii_digit())
}
fn read_report(
    data: &str,
    group: &str,
    requested: &BTreeSet<String>,
    online: Option<&str>,
    rows: &mut BTreeMap<String, Paths>,
) -> Result<()> {
    let mut lines = data.lines().filter(|s| !s.trim().is_empty());
    let header = lines.next().ok_or("Empty ENA catalog")?;
    let h: Vec<_> = header.split('\t').collect();
    let index = crate::columns(&csv::StringRecord::from(h.clone()), "run_accession")?;
    if !h.contains(&format!("{group}_bytes").as_str())
        || !h.contains(&format!("{group}_md5").as_str())
        || h.iter().collect::<BTreeSet<_>>().len() != h.len()
        || (!h.contains(&format!("{group}_ftp").as_str())
            && !h.contains(&format!("{group}_aspera").as_str()))
    {
        return Err(format!("Expected unique ENA {group} path, bytes and MD5 columns").into());
    }
    for line in lines {
        let fields: Vec<_> = line.split('\t').collect();
        if fields.len() != h.len() {
            return Err("Malformed ENA catalog row".into());
        }
        let id = fields[index];
        if !valid(id) || online.is_some_and(|run| run != id) {
            return Err("Unexpected ENA run accession".into());
        }
        if !requested.contains(id) {
            continue;
        }
        let paths =
            parse_data(&format!("{header}\n{line}"), group).map_err(|e| format!("{id}: {e}"))?;
        if let Some(old) = rows.get(id) {
            if old != &paths {
                return Err(format!("Conflicting ENA catalog rows for {id}").into());
            }
        } else {
            rows.insert(id.into(), paths);
        }
    }
    Ok(())
}
fn query(v: &Value, dir: &Path, id: &str, group: &str) -> Result<String> {
    let expanded = v["expand-accessions"] == true;
    let fields = if expanded {
        expansion::FIELDS.join(",")
    } else {
        "run_accession".into()
    };
    let limit = if expanded { 32u64 << 20 } else { 1 << 20 };
    let url=format!("https://www.ebi.ac.uk/ena/portal/api/filereport?accession={id}&result=read_run&fields={fields},{group}_ftp,{group}_bytes,{group}_md5&format=tsv");
    let filename = "lookup.tsv";
    transfer(
        Command::new(field(v, "curl")?).args([
            "-q",
            "--fail",
            "--silent",
            "--show-error",
            "--proto",
            "=https",
            "--connect-timeout",
            "15",
            "--max-time",
            "30",
            "--max-filesize",
            &limit.to_string(),
            "--retry",
            "1",
            "--output",
            filename,
            &url,
        ]),
        dir,
        65,
    )
    .map_err(|e| format!("ENA lookup {id}: {e}"))?;
    let path = dir.join(filename);
    let info = fs::symlink_metadata(&path)?;
    if !info.is_file() || info.len() > limit {
        return Err("Invalid ENA API response size".into());
    }
    let data = fs::read_to_string(&path)?;
    fs::remove_file(&path)?;
    Ok(data)
}
pub(super) fn resolve(v: &Value, input: &str, group: &str, dir: &Path) -> Result<Paths> {
    if !matches!(group, "fastq" | "sra" | "submitted") {
        return Err("Invalid ENA file group".into());
    }
    if v["expand-accessions"] == true {
        return expansion::resolve(v, input, group, dir);
    }
    let raw = text(input)?;
    let mut requested = BTreeSet::new();
    for line in raw.lines().map(str::trim).filter(|s| !s.is_empty()) {
        let id = line.to_ascii_uppercase();
        if !valid(&id) {
            return Err("Expected one ERR, SRR or DRR run accession per line".into());
        }
        requested.insert(id);
    }
    if requested.is_empty() || requested.len() > 10000 {
        return Err("Expected 1 to 10000 distinct ENA runs".into());
    }
    let mut rows = BTreeMap::new();
    if let Some(path) = v["run-catalog"].as_str().filter(|s| !s.is_empty()) {
        let mut data = String::new();
        File::open(path)?
            .take((32 << 20) + 1)
            .read_to_string(&mut data)?;
        if data.len() > 32 << 20 {
            return Err("ENA catalog exceeds 32 MiB".into());
        }
        read_report(&data, group, &requested, None, &mut rows)?;
    }
    let missing: BTreeSet<_> = requested
        .iter()
        .filter(|id| !rows.contains_key(*id))
        .cloned()
        .collect();
    if !missing.is_empty() && v["resolve-runs"] != true {
        return Err(format!(
            "Missing {} runs in offline catalog, including {}",
            missing.len(),
            missing.first().unwrap()
        )
        .into());
    }
    if missing.len() > 100 {
        return Err("At most 100 uncached runs per online lookup".into());
    }
    let mut size = 0;
    for id in &missing {
        let data = query(v, dir, id, group)?;
        size += data.len();
        if size > 32 << 20 {
            return Err("ENA responses exceed 32 MiB".into());
        }
        read_report(&data, group, &requested, Some(id), &mut rows)?;
        if !rows.contains_key(id) {
            return Err(format!("No public ENA {group} report for {id}").into());
        }
    }
    write_reports(dir, group, &rows, &missing)
}
fn write_reports(
    dir: &Path,
    group: &str,
    rows: &BTreeMap<String, Paths>,
    missing: &BTreeSet<String>,
) -> Result<Paths> {
    let mut catalog = writer();
    catalog.write_record([
        "run_accession",
        &format!("{group}_ftp"),
        &format!("{group}_bytes"),
        &format!("{group}_md5"),
    ])?;
    let mut runs = writer();
    runs.write_record(["run_accession", "source", "file_group", "files", "bytes"])?;
    let mut files = writer();
    files.write_record(["run_accession", "remote", "local", "bytes", "md5"])?;
    let mut paths = Paths::new();
    for (id, items) in rows {
        let mut urls = vec![];
        let mut sizes = vec![];
        let mut hashes = vec![];
        let mut total = 0u64;
        for (p, e) in items {
            let bytes = e.bytes.ok_or("Missing ENA size")?;
            let hash = e.md5.as_deref().ok_or("Missing ENA MD5")?;
            total = total.checked_add(bytes).ok_or("ENA size overflow")?;
            urls.push(format!("ftp.sra.ebi.ac.uk/{p}"));
            sizes.push(bytes.to_string());
            hashes.push(hash);
            if let Some(old) = paths.get(p) {
                if old != e {
                    return Err("Conflicting file metadata across ENA runs".into());
                }
            } else {
                paths.insert(
                    p.clone(),
                    Expected {
                        bytes: e.bytes,
                        md5: e.md5.clone(),
                    },
                );
            }
        }
        catalog.serialize((id, urls.join(";"), sizes.join(";"), hashes.join(";")))?;
        runs.serialize((
            id,
            if missing.contains(id) {
                "ena"
            } else {
                "catalog"
            },
            group,
            items.len(),
            total,
        ))?;
    }
    let names: BTreeMap<_, _> = paths
        .keys()
        .enumerate()
        .map(|(i, p)| (p, local_name(i, p)))
        .collect();
    for (id, items) in rows {
        for (p, e) in items {
            files.serialize((id, p, &names[p], e.bytes, &e.md5))?;
        }
    }
    let data = catalog.into_inner()?;
    if data.len() > 32 << 20 {
        return Err("Generated ENA catalog exceeds 32 MiB".into());
    }
    fs::write(dir.join("catalog.tsv"), data)?;
    fs::write(dir.join("runs.tsv"), runs.into_inner()?)?;
    fs::write(dir.join("run-files.tsv"), files.into_inner()?)?;
    Ok(paths)
}
