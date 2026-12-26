use super::*;
use crate::local::comparisons::stage;
use std::{
    io::BufWriter,
    path::Path,
    process::{Command, Stdio},
};
type Axis = BTreeMap<String, u64>;

fn safe(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 240
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._:|-".contains(&b))
}

fn proteins(path: &str, dir: &Path) -> Result<Axis> {
    let mut w = BufWriter::new(File::create(dir.join("query.fa"))?);
    let mut lengths = Axis::new();
    let mut id = String::new();
    let mut budget = 1u64 << 30;
    for line in BufReader::new(crate::input(path)?).lines() {
        let line = line?;
        budget = budget
            .checked_sub(line.len() as u64 + 1)
            .ok_or("Protein FASTA exceeds 1 GiB")?;
        let s = line.trim();
        if s.is_empty() {
            continue;
        }
        if let Some(header) = s.strip_prefix('>') {
            id = header
                .split_whitespace()
                .next()
                .ok_or("Missing protein name")?
                .to_owned();
            if !safe(&id) || lengths.insert(id.clone(), 0).is_some() {
                return Err("Invalid or duplicate protein name".into());
            }
            writeln!(w, ">{id}")?;
        } else {
            let n = lengths.get_mut(&id).ok_or("Expected protein FASTA")?;
            if !s.bytes().all(|b| b.is_ascii_alphabetic() || b == b'*') {
                return Err("Invalid protein FASTA".into());
            }
            *n += s.len() as u64;
            writeln!(w, "{}", s.to_ascii_uppercase())?;
        }
    }
    if lengths.is_empty() || lengths.values().any(|n| *n == 0) {
        return Err("Empty protein record".into());
    }
    w.flush()?;
    Ok(lengths)
}

fn validate_paf(r: &[&str], q: &Axis, t: &Axis, seen: &mut BTreeMap<String, bool>) -> Result<bool> {
    if r.len() < 12 || q.get(r[0]) != Some(&r[1].parse::<u64>()?) {
        return Err("Invalid Miniprot query or length".into());
    }
    let mapped = r[5] != "*";
    if seen
        .insert(r[0].into(), mapped)
        .is_some_and(|prev| !prev || !mapped)
    {
        return Err("Conflicting Miniprot records".into());
    }
    if !mapped {
        if r[2..12] != ["0", "0", "*", "*", "0", "0", "0", "0", "0", "0"] {
            return Err("Invalid unmapped PAF".into());
        }
        return Ok(false);
    }
    let n = |i: usize| r[i].parse::<u64>();
    if !matches!(r[4], "+" | "-")
        || t.get(r[5]) != Some(&n(6)?)
        || n(2)? >= n(3)?
        || n(3)? > n(1)?
        || n(7)? >= n(8)?
        || n(8)? > n(6)?
        || n(9)? > n(10)?
        || n(11)? > 255
    {
        return Err("Invalid Miniprot PAF bounds".into());
    }
    Ok(true)
}

fn align(v: &Value, path: &str, regions: Option<&Map>, out: &mut impl Write) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let threads = v["threads"]
        .as_u64()
        .filter(|n| (1..=64).contains(n))
        .ok_or("Invalid thread count")?;
    let gff = regions.is_some() || v["gff"] == true;
    let query = proteins(path, dir)?;
    let genome = stage(
        crate::input(field(v, "reference")?)?,
        &dir.join("genome.fa"),
        &mut (8u64 << 30),
    )?;
    let (target, filename) = if let Some(m) = regions {
        (extract(dir, &genome, m)?, "target.fa")
    } else {
        (genome, "genome.fa")
    };
    if target.keys().any(|s| !safe(s)) {
        return Err("Invalid reference identifier".into());
    }
    let dest = dir.join("result");
    let mut cmd = Command::new(field(v, "miniprot")?);
    cmd.current_dir(dir)
        .args(["-u", "-t", &threads.to_string()])
        .stdin(Stdio::null())
        .stdout(File::create(&dest)?);
    if gff {
        cmd.arg("--gff");
    }
    super::super::magic::execute(cmd.args([filename, "query.fa"]), "Miniprot")?;
    let mut seen = BTreeMap::new();
    let mut current = None;
    let mut mrna: Option<(String, u64, u64)> = None;
    let mut cds = false;
    for (i, line) in BufReader::new(File::open(&dest)?).lines().enumerate() {
        let line = line?;
        if gff && i == 0 {
            if line != "##gff-version 3" {
                return Err("Expected Miniprot GFF3".into());
            }
            writeln!(out, "{line}")?;
            if let Some(m) = regions {
                for (name, len) in &m.lengths {
                    writeln!(out, "##sequence-region {name} 1 {len}")?;
                }
            }
            continue;
        }
        if !gff || line.starts_with("##PAF\t") {
            if current.is_some() && (mrna.is_none() || !cds) {
                return Err("Incomplete Miniprot features".into());
            }
            let r = line
                .strip_prefix("##PAF\t")
                .unwrap_or(&line)
                .split('\t')
                .collect::<Vec<_>>();
            let mapped = validate_paf(&r, &query, &target, &mut seen)?;
            current = if gff && mapped {
                Some((
                    r[0].to_string(),
                    r[5].to_string(),
                    r[4].to_string(),
                    r[7].parse::<u64>()? + 1,
                    r[8].parse::<u64>()?,
                ))
            } else {
                None
            };
            mrna = None;
            cds = false;
        } else {
            let (qid, tid, strand, first, last) =
                current.as_ref().ok_or("Feature without mapped PAF")?;
            let f = line.split('\t').collect::<Vec<_>>();
            if f.len() != 9
                || f[0] != tid
                || f[6] != strand
                || f[1] != "miniprot"
                || !matches!(f[7], "0" | "1" | "2" | ".")
            {
                return Err("Invalid Miniprot feature".into());
            }
            let (a, b) = (f[3].parse::<u64>()?, f[4].parse::<u64>()?);
            if a == 0 || a > b || b > target[tid] {
                return Err("Miniprot feature out of range".into());
            }
            let attr = |key: &str| {
                f[8].split(';')
                    .find_map(|x| x.strip_prefix(key))
                    .filter(|s| !s.is_empty())
            };
            match f[2] {
                "mRNA" if mrna.is_none() => {
                    // A terminal stop may extend the transcript by three bases.
                    if !(a == *first && b == *last
                        || (strand == "+" && a == *first && b == *last + 3)
                        || (strand == "-" && a + 3 == *first && b == *last))
                    {
                        return Err("Inconsistent Miniprot transcript bounds".into());
                    }
                    mrna = Some((attr("ID=").ok_or("Missing Miniprot ID")?.to_string(), a, b));
                }
                "CDS" | "stop_codon" => {
                    let (parent, start, end) =
                        mrna.as_ref().ok_or("Missing Miniprot transcript")?;
                    if a < *start || b > *end || attr("Parent=") != Some(parent.as_str()) {
                        return Err("Inconsistent Miniprot child".into());
                    }
                    cds |= f[2] == "CDS";
                }
                _ => return Err("Unexpected Miniprot feature".into()),
            }
            if f[2] != "stop_codon" {
                let items = attr("Target=")
                    .ok_or("Missing Miniprot Target")?
                    .split_whitespace()
                    .collect::<Vec<_>>();
                if items.len() != 3 || items[0] != qid {
                    return Err("Inconsistent Miniprot Target".into());
                }
                let (start, end) = (items[1].parse::<u64>()?, items[2].parse::<u64>()?);
                if start == 0 || start > end || end > query[qid] {
                    return Err("Invalid Miniprot Target bounds".into());
                }
            }
        }
        if let Some(m) = regions {
            m.gff(&line, out)?;
        } else {
            writeln!(out, "{line}")?;
        }
    }
    if seen.len() != query.len() || (current.is_some() && (mrna.is_none() || !cds)) {
        return Err("Incomplete Miniprot output".into());
    }
    Ok(())
}
pub(in crate::local) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    align(v, path, None, out)
}
pub(super) fn regional(v: &Value, path: &str, m: &Map, out: &mut impl Write) -> Result<()> {
    align(v, path, Some(m), out)
}
