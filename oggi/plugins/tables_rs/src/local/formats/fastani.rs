//! Keep directed FastANI observations separate from absent comparisons.
use super::*;
use std::{
    io::{BufWriter, Read},
    path::Path,
    process::Command,
};

fn stage(input: impl Read, target: &Path, remaining: &mut u64) -> Result<(usize, u64)> {
    let mut w = BufWriter::new(File::create(target)?);
    let mut n = 0;
    let mut size = 0;
    let mut empty = true;
    let mut reader = BufReader::new(input.take(*remaining + 1));
    let mut line = String::new();
    loop {
        line.clear();
        let bytes = reader
            .by_ref()
            .take(16 * 1024 * 1024 + 1)
            .read_line(&mut line)?;
        if bytes == 0 {
            break;
        }
        if bytes > 16 * 1024 * 1024 {
            return Err("FASTA line exceeds 16 MiB".into());
        }
        *remaining = remaining
            .checked_sub(bytes as u64)
            .ok_or("FASTA exceeds input budget")?;
        let s = line.trim();
        if s.is_empty() {
            continue;
        }
        if let Some(name) = s.strip_prefix('>') {
            if name.trim().is_empty() || n > 0 && empty {
                return Err("Empty FASTA record".into());
            }
            n += 1;
            empty = true;
            writeln!(w, ">record{n}")?;
        } else {
            if n == 0
                || !s
                    .bytes()
                    .all(|b| b"ACGTRYSWKMBDHVN".contains(&b.to_ascii_uppercase()))
            {
                return Err("Invalid FASTA input".into());
            }
            size += s.len() as u64;
            empty = false;
            writeln!(w, "{}", s.to_ascii_uppercase())?;
        }
    }
    if empty {
        return Err("Empty FASTA record".into());
    }
    w.flush()?;
    Ok((n, size))
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let threads = v["threads"]
        .as_u64()
        .filter(|x| (1..=64).contains(x))
        .ok_or("Invalid thread count")?;
    let mut manifest = writer();
    manifest.write_record(["id", "source", "records", "bases"])?;
    let mut ids = Vec::new();
    let mut remaining = 8u64 << 30;
    let mut add = |name: &str, reader: &mut dyn Read| -> Result<()> {
        if ids.len() >= 256 || name.chars().any(char::is_control) {
            return Err("Invalid filename or more than 256 inputs".into());
        }
        let id = format!("G{:04}.fa", ids.len() + 1);
        let (n, size) = stage(reader, &dir.join(&id), &mut remaining)?;
        manifest.write_record([&id, name, &n.to_string(), &size.to_string()])?;
        ids.push(id);
        Ok(())
    };
    match field(v, "mode")? {
        "pair" => {
            for p in [path, field(v, "other")?] {
                add(
                    Path::new(p)
                        .file_name()
                        .and_then(|n| n.to_str())
                        .ok_or("Invalid filename")?,
                    &mut crate::input(p)?,
                )?;
            }
        }
        "batch" => {
            let mut z = zip::ZipArchive::new(File::open(path)?)?;
            if Some(z.len() as u64) != v["entry-count"].as_u64() || z.len() > 1024 {
                return Err("Invalid ZIP directory".into());
            }
            for i in 0..z.len() {
                let mut f = z.by_index(i)?;
                let name = f.name().to_owned();
                if f.enclosed_name().is_none()
                    || name.contains(['\\', ':'])
                    || name.split('/').any(|x| matches!(x, ".." | "."))
                    || f.is_symlink()
                {
                    return Err("Unsafe ZIP path".into());
                }
                if f.is_dir() {
                    continue;
                }
                if ![".fa", ".fasta", ".fna"]
                    .iter()
                    .any(|ext| name.to_ascii_lowercase().ends_with(ext))
                {
                    return Err("Expected FASTA members only".into());
                }
                add(&name, &mut f)?;
            }
        }
        _ => return Err("Invalid comparison mode".into()),
    }
    if ids.len() < 2 {
        return Err("Expected at least two FASTA files".into());
    }
    std::fs::write(dir.join("list.txt"), ids.join("\n") + "\n")?;
    let result = Command::new(field(v, "fastani")?)
        .current_dir(dir)
        .args([
            "--ql",
            "list.txt",
            "--rl",
            "list.txt",
            "-t",
            &threads.to_string(),
            "-o",
            "hits.tsv",
        ])
        .output()?;
    if !result.status.success() {
        return Err(format!(
            "FastANI failed: {}",
            String::from_utf8_lossy(&result.stderr)
        )
        .into());
    }
    let hits = dir.join("hits.tsv");
    let mut rows = BTreeMap::new();
    if hits.metadata()?.len() > 0 {
        raw(hits.to_str().ok_or("Invalid scratch path")?, 5, |r| {
            let (a, b) = ani_values(r)?;
            let index = |s: &str| {
                ids.iter()
                    .position(|x| x == s)
                    .ok_or("Unknown FastANI label")
            };
            let key = (index(r[0])?, index(r[1])?);
            if rows
                .insert(
                    key,
                    (
                        r[2].to_owned(),
                        (a as f64 / b as f64).to_string(),
                        r.join("\t"),
                    ),
                )
                .is_some()
            {
                return Err("Repeated pair".into());
            }
            Ok(())
        })?;
    }
    let matrix = |fraction: bool| -> Result<Vec<u8>> {
        let mut w = writer();
        w.write_record(std::iter::once("query").chain(ids.iter().map(String::as_str)))?;
        for (i, id) in ids.iter().enumerate() {
            w.write_record(std::iter::once(id.as_str()).chain((0..ids.len()).map(|j| {
                rows.get(&(i, j)).map_or(
                    "NA",
                    |(value, ratio, _)| if fraction { ratio } else { value },
                )
            })))?;
        }
        Ok(w.into_inner()?)
    };
    let pairs = rows
        .values()
        .map(|(_, _, s)| format!("{s}\n"))
        .collect::<String>();
    archive(
        vec![
            ("ani.tsv".into(), matrix(false)?),
            ("fraction.tsv".into(), matrix(true)?),
            ("pairs.tsv".into(), pairs.into_bytes()),
            ("manifest.tsv".into(), manifest.into_inner()?),
            ("run.log".into(), [result.stdout, result.stderr].concat()),
        ],
        out,
    )
}
