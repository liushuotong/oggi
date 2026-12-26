// A closed set of local filenames keeps BLAT's list-file and URL modes unreachable.
use super::*;
use crate::local::comparisons::stage;
use std::{
    path::Path,
    process::{Command, Stdio},
};

type Axis = BTreeMap<String, u64>;

fn blocks(s: &str, n: usize) -> Result<Vec<u64>> {
    let values = s
        .strip_suffix(',')
        .unwrap_or(s)
        .split(',')
        .map(str::parse)
        .collect::<std::result::Result<Vec<_>, _>>()?;
    if values.len() != n {
        return Err("Incorrect PSL block count".into());
    }
    Ok(values)
}

fn check(r: &[&str], query: &Axis, target: &Axis) -> Result<u64> {
    if r.len() != 21 || !matches!(r[8], "+" | "-") {
        return Err("Expected nucleotide PSL".into());
    }
    let count = r[17].parse::<usize>()?;
    let (qs, qe) = interval(r[11], r[12])?;
    let (ts, te) = interval(r[15], r[16])?;
    let q = r[10].parse::<u64>()?;
    let t = r[14].parse::<u64>()?;
    if count == 0
        || query.get(r[9]) != Some(&q)
        || target.get(r[13]) != Some(&t)
        || qe > q
        || te > t
    {
        return Err("Invalid BLAT identity or range".into());
    }
    let sizes = blocks(r[18], count)?;
    let a = blocks(r[19], count)?;
    let b = blocks(r[20], count)?;
    let (start, end) = if r[8] == "+" {
        (qs, qe)
    } else {
        (q - qe, q - qs)
    };
    let mut gaps = [0u64; 4];
    let (mut x, mut y, mut aligned) = (start, ts, 0u64);
    for i in 0..count {
        if sizes[i] == 0
            || a[i] < x
            || b[i] < y
            || a[i] > end
            || b[i] > te
            || sizes[i] > end - a[i]
            || sizes[i] > te - b[i]
            || (i == 0 && (a[i] != x || b[i] != y))
        {
            return Err("Invalid BLAT block bounds".into());
        }
        if a[i] > x {
            gaps[0] += 1;
            gaps[1] += a[i] - x
        }
        if b[i] > y {
            gaps[2] += 1;
            gaps[3] += b[i] - y
        }
        x = a[i] + sizes[i];
        y = b[i] + sizes[i];
        aligned += sizes[i];
    }
    let stats = r[..8]
        .iter()
        .map(|s| s.parse::<u64>())
        .collect::<std::result::Result<Vec<_>, _>>()?;
    if x != end
        || y != te
        || stats[4..] != gaps
        || stats[..4].iter().map(|&n| n as u128).sum::<u128>() != aligned as u128
    {
        return Err("Inconsistent BLAT statistics".into());
    }
    Ok(stats[0])
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let mut budget = 8u64 << 30;
    let query = stage(crate::input(path)?, &dir.join("query.fa"), &mut budget)?;
    let target = stage(
        crate::input(field(v, "reference")?)?,
        &dir.join("target.fa"),
        &mut budget,
    )?;
    let result = Command::new(field(v, "blat")?)
        .current_dir(dir)
        .args(["target.fa", "query.fa", "-noHead", "-out=psl", "hits.psl"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .output()?;
    if !result.status.success() {
        return Err(format!(
            "BLAT failed: {}",
            String::from_utf8_lossy(&result.stderr)
                .chars()
                .take(500)
                .collect::<String>()
        )
        .into());
    }
    let file = dir.join("hits.psl");
    let report = v["report"] == true;
    if report && file.metadata()?.len() > 256 << 20 {
        return Err("BLAT report exceeds 256 MiB, use direct PSL".into());
    }
    let mut data = BTreeMap::new();
    for (i, line) in BufReader::new(File::open(&file)?).lines().enumerate() {
        let line = line?;
        let r = line.split('\t').collect::<Vec<_>>();
        let matches = check(&r, &query, &target).map_err(|e| format!("BLAT row {}: {e}", i + 1))?;
        if report {
            let item = data.entry(query.get_key_value(r[9]).unwrap().0).or_insert((
                0usize,
                BTreeSet::new(),
                0u64,
            ));
            item.0 += 1;
            item.1.insert(target.get_key_value(r[13]).unwrap().0);
            item.2 = item.2.max(matches);
        }
    }
    if !report {
        std::io::copy(&mut File::open(file)?, out)?;
        return Ok(());
    }
    let mut w = writer();
    w.write_record(["query", "rows", "distinct_targets", "max_matches"])?;
    for id in query.keys() {
        let (n, targets, best) = data.remove(id).unwrap_or_default();
        w.write_record([
            id.clone(),
            n.to_string(),
            targets.len().to_string(),
            best.to_string(),
        ])?;
    }
    archive(
        vec![
            ("hits.psl".into(), std::fs::read(file)?),
            ("summary.tsv".into(), w.into_inner()?),
        ],
        out,
    )
}
