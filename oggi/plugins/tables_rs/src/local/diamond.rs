//! Local protein comparisons shared by the hit table and both collinearity tools.
use super::*;
use crate::analysis::num;
use std::{
    io::{BufRead, BufReader, BufWriter},
    path::{Path, PathBuf},
    process::Command,
};

pub(super) struct Comparison {
    pub path: PathBuf,
    pub(super) summary: Vec<u8>,
    log: Vec<u8>,
}
impl Comparison {
    pub fn files(self) -> Result<Vec<(String, Vec<u8>)>> {
        Ok(vec![
            ("hits.tsv".into(), std::fs::read(self.path)?),
            ("summary.tsv".into(), self.summary),
            ("diamond.log".into(), self.log),
        ])
    }
}
pub(super) fn stage(
    src: &str,
    dest: &Path,
    genes: Option<&BTreeSet<String>>,
) -> Result<BTreeMap<String, usize>> {
    let mut ids = BTreeMap::new();
    let mut w = BufWriter::new(File::create(dest)?);
    for (id, seq) in crate::files::fasta(src)? {
        if !id.bytes().all(|b| b.is_ascii_graphic())
            || id.starts_with('#')
            || genes.is_some_and(|g| !g.contains(&id))
        {
            return Err(format!("Invalid protein ID or missing position: {id}").into());
        }
        let sequence = seq.strip_suffix('*').unwrap_or(&seq);
        if sequence.is_empty() || !sequence.bytes().all(|b| b.is_ascii_alphabetic()) {
            return Err(format!("Invalid protein sequence: {id}").into());
        }
        writeln!(w, ">{id}\n{}", sequence.to_ascii_uppercase())?;
        ids.insert(id, sequence.len());
    }
    w.flush()?;
    Ok(ids)
}
fn summarize(
    path: &Path,
    queries: &BTreeMap<String, usize>,
    references: &BTreeMap<String, usize>,
) -> Result<Vec<u8>> {
    let mut counts = BTreeMap::new();
    for (i, row) in BufReader::new(File::open(path)?).lines().enumerate() {
        let row = row?;
        let f: Vec<_> = row.split('\t').collect();
        if f.len() != 12
            || !(0.0..=100.).contains(&num(f[2])?)
            || num(f[10])? < 0.
            || num(f[11])? < 0.
        {
            return Err(format!("Invalid DIAMOND hit at row {}", i + 1).into());
        }
        let len = f[3].parse::<usize>()?;
        if len == 0 || f[4].parse::<usize>()? > len || f[5].parse::<usize>()? > len {
            return Err("Invalid DIAMOND lengths".into());
        }
        for (id, db, idx) in [(f[0], queries, 6), (f[1], references, 8)] {
            let limit = db.get(id).ok_or("Unknown DIAMOND ID")?;
            let (start, end) = (f[idx].parse::<usize>()?, f[idx + 1].parse::<usize>()?);
            if start == 0 || start > end || end > *limit {
                return Err("Invalid DIAMOND coordinates".into());
            }
        }
        let stats = counts
            .entry(f[0].to_owned())
            .or_insert((0usize, BTreeSet::new(), 0f64));
        stats.0 += 1;
        stats.1.insert(f[1].to_owned());
        stats.2 = stats.2.max(num(f[11])?);
    }
    let mut w = writer();
    w.write_record(["query", "rows", "distinct_targets", "max_bitscore"])?;
    for q in queries.keys() {
        if let Some((rows, targets, best)) = counts.get(q) {
            w.write_record([
                q,
                &rows.to_string(),
                &targets.len().to_string(),
                &best.to_string(),
            ])?;
        } else {
            w.write_record([q.as_str(), "0", "0", "NA"])?;
        }
    }
    Ok(w.into_inner()?)
}
pub(super) fn compare(
    v: &Value,
    path: &str,
    genes: Option<&BTreeSet<String>>,
) -> Result<Comparison> {
    let dir = Path::new(field(v, "scratch")?);
    let threads = v["threads"]
        .as_u64()
        .filter(|n| (1..=64).contains(n))
        .ok_or("Invalid thread count")?
        .to_string();
    let queries = stage(path, &dir.join("query.fa"), genes)?;
    let reference = v["reference"].as_str().filter(|x| !x.is_empty());
    let refs = reference
        .map(|p| stage(p, &dir.join("reference.fa"), None))
        .transpose()?;
    let db = if refs.is_some() {
        "reference.fa"
    } else {
        "query.fa"
    };
    let mut log = Vec::new();
    let exe = field(v, "diamond-bin")?;
    for args in [
        vec!["makedb", "--in", db, "--db", "local", "--threads", &threads],
        vec![
            "blastp",
            "--query",
            "query.fa",
            "--db",
            "local",
            "--out",
            "hits.tsv",
            "--outfmt",
            "6",
            "--threads",
            &threads,
        ],
    ] {
        let result = Command::new(exe).current_dir(dir).args(&args).output()?;
        if !result.status.success() {
            return Err(format!(
                "DIAMOND {} failed: {}",
                args[0],
                String::from_utf8_lossy(&result.stderr)
            )
            .into());
        }
        writeln!(log, "diamond {}", args.join(" "))?;
        log.extend(result.stdout);
        log.extend(result.stderr);
    }
    let path = dir.join("hits.tsv");
    let summary = summarize(&path, &queries, refs.as_ref().unwrap_or(&queries))?;
    Ok(Comparison { path, summary, log })
}
pub(super) fn report(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    archive(compare(v, path, None)?.files()?, out)
}

pub(super) fn replay(v: &Value, path: &str, hits: &str) -> Result<Comparison> {
    let dir = Path::new(field(v, "scratch")?);
    let queries = stage(path, &dir.join("query.fa"), None)?;
    let references = stage(field(v, "reference")?, &dir.join("reference.fa"), None)?;
    let path = dir.join("hits.tsv");
    std::io::copy(&mut crate::input(hits)?, &mut File::create(&path)?)?;
    let summary = summarize(&path, &queries, &references)?;
    Ok(Comparison {
        path,
        summary,
        log: b"Reused supplied hits. DIAMOND was not invoked.\n".to_vec(),
    })
}
