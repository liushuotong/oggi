// Read the installed DESCRIPTION files only. Do not source R profiles or package code.
use super::*;
use std::{io::ErrorKind, path::Path};

const FIELDS: [&str; 5] = ["Package", "Version", "Depends", "Imports", "LinkingTo"];

fn description(path: &Path, remaining: &mut usize) -> Result<[String; 5]> {
    let meta = path.symlink_metadata()?;
    if !meta.is_file() || meta.len() > 1 << 20 {
        return Err("Expected regular DESCRIPTION up to 1 MiB".into());
    }
    let mut bytes = Vec::new();
    File::open(path)?
        .take((1 << 20) + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() > 1 << 20 || bytes.contains(&0) {
        return Err("Invalid DESCRIPTION".into());
    }
    *remaining = remaining
        .checked_sub(bytes.len())
        .ok_or("R metadata exceeds 64 MiB")?;
    let mut fields: [String; 5] = Default::default();
    let mut seen = [false; 5];
    let mut current = None;
    let mut started = false;
    let mut ended = false;
    // Non-UTF8 author and description text is irrelevant to dependency checks.
    for line in String::from_utf8_lossy(&bytes)
        .trim_start_matches('\u{feff}')
        .lines()
    {
        if line.trim().is_empty() {
            ended = started;
            continue;
        }
        if ended {
            return Err("Multiple DESCRIPTION records".into());
        }
        let value = if line.starts_with([' ', '\t']) {
            if !started {
                return Err("Orphan DESCRIPTION continuation".into());
            }
            line
        } else {
            let (key, value) = line.split_once(':').ok_or("Malformed DESCRIPTION field")?;
            if key.is_empty() || key.contains(char::is_whitespace) {
                return Err("Invalid DESCRIPTION tag".into());
            }
            started = true;
            current = FIELDS.iter().position(|&k| k == key);
            if let Some(i) = current {
                if seen[i] {
                    return Err("Duplicate package metadata field".into());
                }
                seen[i] = true;
            }
            value
        };
        if let Some(i) = current {
            for word in value.split_whitespace() {
                if !fields[i].is_empty() {
                    fields[i].push(' ')
                }
                fields[i].push_str(word);
            }
        }
    }
    Ok(fields)
}

pub(super) fn scan(profile: &str, skipped: &mut BTreeSet<(String, String)>) -> Result<String> {
    let home = std::env::var_os("HOME")
        .filter(|s| !s.is_empty())
        .ok_or("Missing home directory")?;
    let folder = match profile {
        "default" => "r-runtime",
        "seurat" => "seurat-runtime",
        _ => return Err("Unknown runtime".into()),
    };
    let root = Path::new(&home).join(".local/share/oggi").join(folder);
    let library = root.join("lib/R/library");
    let entries = match library.read_dir() {
        Ok(r) => r,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(HEADER.to_owned()),
        Err(e) => return Err(e.into()),
    };
    let mut remaining = 64 << 20;
    let mut packages = BTreeMap::new();
    let mut size = 0;
    for (i, entry) in entries.enumerate() {
        if i >= 20000 {
            return Err("Too many R library entries".into());
        }
        let entry = entry?;
        let id = entry
            .file_name()
            .into_string()
            .map_err(|_| "Non-UTF8 R directory name")?;
        if id.starts_with('.') {
            continue;
        }
        let ty = entry.file_type()?;
        if ty.is_symlink() || id.starts_with("00LOCK") {
            return Err(format!("{profile}: symlink or unfinished R installation").into());
        }
        if !ty.is_dir() {
            continue;
        }
        name(&id)?;
        let meta = entry.path().join("Meta");
        if meta.is_symlink() {
            return Err("Unexpected R metadata symlink".into());
        }
        match meta.join("package.rds").symlink_metadata() {
            Ok(m) if m.is_file() && m.len() > 0 => {}
            Err(e) if e.kind() == ErrorKind::NotFound => {
                skipped.insert((profile.to_owned(), id));
                continue;
            }
            _ => return Err("Invalid R package installation marker".into()),
        }
        if packages.len() >= 9999 {
            return Err("Too many installed R packages".into());
        }
        let fields = description(&entry.path().join("DESCRIPTION"), &mut remaining)
            .map_err(|e| format!("{profile}/{id}: {e}"))?;
        if fields[0] != id || id == "R" {
            return Err(format!("{profile}/{id}: package name mismatch").into());
        }
        version(&fields[1])?;
        size += fields.iter().map(String::len).sum::<usize>() + 5;
        if size > 8 << 20 {
            return Err("R library snapshot exceeds 8 MiB".into());
        }
        packages.insert(id, fields);
    }
    if packages.is_empty() {
        return Ok(HEADER.to_owned());
    }
    let base = packages
        .get("base")
        .ok_or("Managed library lacks base/DESCRIPTION")?;
    let mut raw = format!("{HEADER}R\t{}\t\t\t\n", base[1]);
    for row in packages.values() {
        raw.push_str(&row.join("\t"));
        raw.push('\n')
    }
    Ok(raw)
}
