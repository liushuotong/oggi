// Offline file-only wrapper. Neither accessions nor user-supplied arguments
// are passed to either program. All backend file names are scratch-relative.
use super::*;
use crate::local::comparisons::stage;
use std::{
    collections::HashMap,
    io::{BufRead, BufReader, BufWriter},
    path::Path,
    process::Command,
};
pub(super) fn execute(c: &mut Command, tool: &str) -> Result<()> {
    let status = c.output()?;
    if !status.status.success() {
        return Err(format!(
            "{tool} failed: {}",
            String::from_utf8_lossy(&status.stderr)
                .chars()
                .take(500)
                .collect::<String>()
        )
        .into());
    }
    Ok(())
}
fn reads(path: &str, dest: &Path, fastq: bool, budget: &mut u64) -> Result<Vec<String>> {
    let mut names = Vec::new();
    let mut w = BufWriter::new(File::create(dest)?);
    let mut name = |header: &str| -> Result<String> {
        let id = header.split_whitespace().next().ok_or("Missing read ID")?;
        if id.is_empty()
            || id.len() > 240
            || id == "*"
            || !id
                .bytes()
                .all(|b| b.is_ascii_graphic() && !b"@|".contains(&b))
        {
            return Err("Invalid SAM read name".into());
        }
        if names.len() >= 2_000_000 {
            return Err("Over two million reads per file".into());
        }
        names.push(id.to_owned());
        Ok(id.to_owned())
    };
    if fastq {
        crate::records::visit_fastq(path, |h, s, q| {
            *budget = budget
                .checked_sub((h.len() + s.len() + q.len() + 6) as u64)
                .ok_or("Reads exceed staging budget")?;
            if !s
                .bytes()
                .all(|b| b"ACGTRYSWKMBDHVN".contains(&b.to_ascii_uppercase()))
            {
                return Err("Invalid FASTQ bases".into());
            }
            writeln!(w, "@{}\n{s}\n+\n{q}", name(h)?)?;
            Ok(())
        })?;
    } else {
        let tmp = dest.with_extension("staged");
        stage(crate::input(path)?, &tmp, budget)?;
        for line in BufReader::new(File::open(tmp)?).lines() {
            let line = line?;
            if let Some(id) = line.strip_prefix('>') {
                writeln!(w, ">{}", name(id)?)?
            } else {
                writeln!(w, "{line}")?
            }
        }
    }
    w.flush()?;
    Ok(names)
}
pub(super) fn prepare(
    dir: &Path,
    file: &str,
    names: &[String],
    fastq: bool,
    end: u8,
    suffix: &str,
) -> Result<()> {
    let mut w = BufWriter::new(File::create(dir.join(format!("{file}.{suffix}")))?);
    let mut ids = names.iter();
    for (i, line) in BufReader::new(File::open(dir.join(file))?)
        .lines()
        .enumerate()
    {
        let line = line?;
        if if fastq {
            i % 4 == 0
        } else {
            line.starts_with('>')
        } {
            let name = ids.next().ok_or("Unexpected read in staged file")?;
            let marker = if fastq { '@' } else { '>' };
            writeln!(w, "{marker}{name}/{end}")?;
        } else {
            writeln!(w, "{line}")?;
        }
    }
    if ids.next().is_some() {
        return Err("Truncated staged reads".into());
    }
    w.flush()?;
    Ok(())
}

pub(super) fn run(
    op: &str,
    v: &Value,
    path: &str,
    regions: Option<&super::restore::Map>,
    out: &mut impl Write,
) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let threads = v["threads"]
        .as_u64()
        .filter(|t| (1..=64).contains(t))
        .ok_or("Invalid thread count")?;
    let fmt = field(v, "format")?;
    if !matches!(fmt, "fastq" | "fasta") {
        return Err("Invalid read format or reference type".into());
    }
    let mut budget = 8u64 << 30;
    let axis = stage(
        crate::input(field(v, "reference")?)?,
        &dir.join(if regions.is_some() {
            "genome.fa"
        } else {
            "ref.fa"
        }),
        &mut budget,
    )?;
    let axis = if let Some(m) = regions {
        super::restore::extract(dir, &axis, m)?
    } else {
        axis
    };
    if axis
        .keys()
        .any(|k| k.starts_with(['*', '=', '@']) || k.contains('|'))
    {
        return Err("Use simple reference IDs without pipes".into());
    }
    let mate = v["mate"].as_str().filter(|s| !s.is_empty());
    let mut names = reads(path, &dir.join("reads"), fmt == "fastq", &mut budget)?;
    if let Some(other) = mate {
        let second = reads(other, &dir.join("mate"), fmt == "fastq", &mut budget)?;
        if names != second {
            if names.len() != second.len() {
                return Err("Mate record counts differ".into());
            }
            for (a, b) in names.iter_mut().zip(second) {
                let id = [("/1", "/2"), (".1", ".2")]
                    .iter()
                    .find_map(|(x, y)| {
                        let base = a.strip_suffix(x)?;
                        (!base.is_empty() && b.strip_suffix(y) == Some(base)).then_some(base)
                    })
                    .ok_or("Mate IDs or record order do not match")?;
                a.truncate(id.len());
            }
        }
    }
    let mut seen: HashMap<&str, u8> = names.iter().map(|n| (n.as_str(), 0)).collect();
    if seen.len() != names.len() {
        return Err("Duplicate read name".into());
    }
    if regions.is_some() {
        super::hisat::map(
            v,
            dir,
            &names,
            mate.is_some(),
            fmt == "fastq",
            threads,
            &axis,
        )?;
    } else if op == "bwa-map" {
        super::bwa::map(v, dir, &names, mate.is_some(), fmt == "fastq", threads)?;
    }
    let sam = dir.join("result.sam");
    let report = v["report"] == true;
    if report && sam.metadata()?.len() > 256 << 20 {
        return Err("Report exceeds 256 MiB; choose direct SAM output".into());
    }
    let mut dictionary = BTreeMap::new();
    let mut mapped = [0u64; 2];
    let mut unmapped = [0u64; 2];
    let mut extra = [0u64; 2];
    let mut started = false;
    for line in BufReader::new(File::open(&sam)?).lines() {
        let line = line?;
        let f: Vec<_> = line.split('\t').collect();
        if line.starts_with('@') {
            if started {
                return Err("Late SAM header".into());
            }
            if f[0] == "@SQ" {
                let id = f
                    .iter()
                    .find_map(|x| x.strip_prefix("SN:"))
                    .ok_or("Missing SN")?;
                let len = f
                    .iter()
                    .find_map(|x| x.strip_prefix("LN:"))
                    .ok_or("Missing LN")?
                    .parse::<u64>()?;
                if dictionary.insert(id.to_string(), len).is_some() {
                    return Err("Duplicate SAM reference".into());
                }
            }
            continue;
        }
        started = true;
        if f.len() < 11 {
            return Err("Malformed SAM output".into());
        }
        let flag = f[1].parse::<u16>()?;
        let end = match (mate.is_some(), flag & 0xc1) {
            (false, 0) | (true, 65) => 0,
            (true, 129) => 1,
            _ => return Err("Unexpected SAM mate flags".into()),
        };
        let bits = seen.get_mut(f[0]).ok_or("Unknown SAM read")?;
        let pos = f[3].parse::<u64>()?;
        f[4].parse::<u8>()?;
        if flag & 4 == 0 {
            let size = *axis.get(f[2]).ok_or("Unknown SAM reference")?;
            let span = super::restore::cigar(f[5])?;
            if pos == 0 || pos > size || span > size - pos + 1 {
                return Err("SAM record outside reference".into());
            }
        }
        if flag & 0x900 != 0 {
            extra[end] += 1;
            continue;
        }
        if *bits & (1 << end) != 0 {
            return Err("Duplicate primary record".into());
        }
        *bits |= 1 << end;
        if flag & 4 != 0 {
            unmapped[end] += 1
        } else {
            mapped[end] += 1
        }
    }
    if dictionary != axis
        || seen
            .values()
            .any(|&bits| bits != if mate.is_some() { 3 } else { 1 })
    {
        return Err("Incomplete SAM dictionary or missing primary records".into());
    }
    if let Some(m) = regions {
        return super::restore::rewrite(
            m,
            true,
            sam.to_str().ok_or("Invalid workspace path")?,
            out,
        );
    }
    if !report {
        std::io::copy(&mut File::open(sam)?, out)?;
        return Ok(());
    }
    let mut w = writer();
    w.write_record([
        "end",
        "reads",
        "mapped",
        "unmapped",
        "secondary_or_supplementary",
    ])?;
    for i in 0..=usize::from(mate.is_some()) {
        w.serialize((i + 1, names.len(), mapped[i], unmapped[i], extra[i]))?
    }
    archive(
        vec![
            ("alignments.sam".into(), std::fs::read(sam)?),
            ("summary.tsv".into(), w.into_inner()?),
        ],
        out,
    )
}
