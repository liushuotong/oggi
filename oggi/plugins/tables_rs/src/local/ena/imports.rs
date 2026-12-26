// Use only the current catalog for identity, size and checksum. A file from an
// external client need not have a generated OGGI manifest or numeric prefix.
use super::*;

pub(super) fn open(
    path: &str,
    count: &Value,
    paths: &BTreeMap<String, Expected>,
    auditing: bool,
) -> Result<Previous> {
    let mut zip = zip::ZipArchive::new(File::open(path)?)?;
    if count.as_u64() != Some(zip.len() as u64) || zip.len() > 100_000 {
        return Err("Ambiguous or oversized downloads ZIP".into());
    }
    let mut unique = BTreeMap::new();
    for (remote, expected) in paths {
        if expected.bytes.is_none() || expected.md5.is_none() {
            return Err("Import requires size and MD5 for every source".into());
        }
        let base = remote.rsplit('/').next().unwrap();
        unique
            .entry(base)
            .and_modify(|entry| *entry = None)
            .or_insert(Some(remote));
    }
    let mut names = BTreeMap::new();
    for i in 0..zip.len() {
        let entry = zip.by_index(i)?;
        let name = entry.name();
        let clean = name.strip_suffix('/').unwrap_or(name);
        if entry.is_symlink()
            || entry.enclosed_name().is_none()
            || name.len() > 4096
            || name.contains('\\')
            || name.chars().any(char::is_control)
            || clean.split('/').any(|x| matches!(x, "" | "." | ".."))
        {
            return Err("Unsafe downloads ZIP member".into());
        }
        let base = clean.rsplit('/').next().unwrap();
        if entry.is_dir()
            || name.starts_with("__MACOSX/")
            || base == ".DS_Store"
            || base.starts_with("._")
        {
            continue;
        }
        // Preserve the first archive root even when the client prepends a directory.
        let suffixes = name.match_indices('/').map(|(i, _)| &name[i + 1..]);
        let explicit = std::iter::once(name)
            .chain(suffixes)
            .find(|p| p.starts_with("vol1/") || p.starts_with("databases/ena/"));
        let remote =
            match explicit {
                Some(p) => {
                    paths
                        .get_key_value(p)
                        .ok_or("Unknown ENA path in downloads ZIP")?
                        .0
                }
                None => unique.get(base).copied().flatten().ok_or(
                    "Unknown or ambiguous download filename; retain the complete ENA path",
                )?,
            };
        if !auditing && Some(entry.size()) != paths[remote].bytes {
            return Err("Wrong downloaded file size".into());
        }
        if names.insert(remote.clone(), name.to_string()).is_some() {
            return Err("Multiple files for one ENA path".into());
        }
    }
    if !auditing && names.is_empty() {
        return Err("No downloaded files to import".into());
    }
    Ok(Previous { zip, names })
}

// Stream only entries with matching declared length. Bound reads even if
// compressed data expands beyond the ZIP directory's stated size.
fn inspect(file: impl Read, size: u64, expected: &str) -> (&'static str, String) {
    let mut input = file.take(size.saturating_add(1));
    let mut hash = Md5::new();
    let mut buf = [0u8; 65536];
    let mut total = 0;
    loop {
        match input.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                total += n as u64;
                hash.update(&buf[..n]);
            }
            Err(_) => return ("read_error", String::new()),
        }
    }
    if total != size {
        return ("size_mismatch", String::new());
    }
    let actual = format!("{:x}", hash.finalize());
    (
        if actual == expected {
            "verified"
        } else {
            "md5_mismatch"
        },
        actual,
    )
}

pub(super) fn audit(
    mut source: Previous,
    paths: &BTreeMap<String, Expected>,
    group: &str,
    out: &mut impl Write,
) -> Result<()> {
    let mut report = writer();
    let mut retry = writer();
    let mut summary = writer();
    report.write_record([
        "remote",
        "status",
        "expected_bytes",
        "zip_bytes",
        "expected_md5",
        "actual_md5",
    ])?;
    retry.write_record([
        format!("{group}_ftp"),
        format!("{group}_bytes"),
        format!("{group}_md5"),
    ])?;
    summary.write_record(["status", "files", "expected_bytes"])?;
    let mut counts = BTreeMap::<&str, (usize, u128)>::new();
    let mut pending = false;
    for (remote, expected) in paths {
        let size = expected.bytes.ok_or("Missing size")?;
        let digest = expected.md5.as_deref().ok_or("Missing MD5")?;
        let mut declared = String::new();
        let (status, actual) = match source.names.get(remote) {
            None => ("missing", String::new()),
            Some(name) => {
                let file = source.zip.by_name(name)?;
                declared = file.size().to_string();
                if file.size() != size {
                    ("size_mismatch", String::new())
                } else {
                    inspect(file, size, digest)
                }
            }
        };
        report.serialize((remote, status, size, declared, digest, actual))?;
        let entry = counts.entry(status).or_default();
        entry.0 += 1;
        entry.1 += size as u128;
        if status != "verified" {
            pending = true;
            retry.serialize((ftp_location(remote), size, digest))?;
        }
    }
    for (status, (count, bytes)) in counts {
        summary.serialize((status, count, bytes.to_string()))?;
    }
    let mut files = vec![
        ("audit.tsv".into(), report.into_inner()?),
        ("summary.tsv".into(), summary.into_inner()?),
    ];
    if pending {
        files.push(("retry.tsv".into(), retry.into_inner()?));
    }
    archive(files, out)
}
