use crate::{input, suite::field, Result};
use rayon::prelude::*;
use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
struct Record {
    label: String,
    seq: String,
}
fn valid(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|c| c.is_ascii_graphic())
}
pub(crate) fn fastq(path: &str, out: &mut impl Write) -> Result<u64> {
    visit_fastq(path, |h, s, _| {
        writeln!(out, ">{h}\n{s}")?;
        Ok(())
    })
}
pub(crate) fn visit_fastq(
    path: &str,
    mut visit: impl FnMut(&str, &str, &str) -> Result<()>,
) -> Result<u64> {
    let mut lines = BufReader::new(input(path)?).lines();
    let mut n = 0;
    while let Some(line) = lines.next() {
        let h = line?;
        let h = h
            .trim_start_matches('\u{feff}')
            .strip_prefix('@')
            .filter(|s| !s.trim().is_empty())
            .ok_or("Expected @ header")?;
        let mut s = String::new();
        loop {
            let line = lines.next().ok_or("Missing + separator")??;
            if let Some(tag) = line.strip_prefix('+') {
                if !tag.is_empty() && tag != h && Some(tag) != h.split_whitespace().next() {
                    return Err("FASTQ titles differ".into());
                }
                break;
            }
            if !valid(&line) {
                return Err("Invalid FASTQ sequence line".into());
            }
            s += &line;
        }
        if s.is_empty() {
            return Err("Empty FASTQ record".into());
        }
        let mut quality = String::with_capacity(s.len());
        while quality.len() < s.len() {
            let q = lines.next().ok_or("Truncated FASTQ quality")??;
            if !valid(&q) {
                return Err("Invalid FASTQ quality line".into());
            }
            quality.push_str(&q);
        }
        if quality.len() != s.len() {
            return Err("FASTQ quality length mismatch".into());
        }
        visit(h, &s, &quality)?;
        n += 1;
    }
    if n == 0 {
        return Err("Empty FASTQ".into());
    }
    Ok(n)
}
pub(crate) fn rev(seq: &str, rna: bool) -> Result<String> {
    let mut dst = String::with_capacity(seq.len());
    for c in seq.bytes().rev() {
        let x = match c.to_ascii_uppercase() {
            b'A' if rna => b'U',
            b'A' => b'T',
            b'T' if !rna => b'A',
            b'U' if rna => b'A',
            b'C' => b'G',
            b'G' => b'C',
            b'R' => b'Y',
            b'Y' => b'R',
            b'K' => b'M',
            b'M' => b'K',
            b'B' => b'V',
            b'V' => b'B',
            b'D' => b'H',
            b'H' => b'D',
            x @ (b'N' | b'S' | b'W' | b'-' | b'.') => x,
            _ => return Err("Character outside selected alphabet".into()),
        };
        dst.push(if c.is_ascii_lowercase() {
            x.to_ascii_lowercase()
        } else {
            x
        } as char);
    }
    Ok(dst)
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    if op == "fastq-to-fasta" {
        return fastq(path, out).map(|_| ());
    }
    let mut records: Vec<Record> = Vec::new();
    for line in BufReader::new(input(path)?).lines() {
        let line = line?;
        let line = line.trim_start_matches('\u{feff}').trim();
        if line.is_empty() {
            continue;
        }
        if let Some(label) = line.strip_prefix('>') {
            if label.trim().is_empty() {
                return Err("Missing FASTA title".into());
            }
            records.push(Record {
                label: label.into(),
                seq: String::new(),
            });
        } else {
            if !valid(line) {
                return Err("Invalid sequence text".into());
            }
            records
                .last_mut()
                .ok_or("Expected FASTA header")?
                .seq
                .push_str(line);
        }
    }
    if records.is_empty() || records.iter().any(|r| r.seq.is_empty()) {
        return Err("Empty FASTA or record".into());
    }
    if op == "fasta-revcomp" {
        let rna = field(v, "alphabet")? == "rna";
        let threads = v["threads"]
            .as_u64()
            .filter(|n| (1..=64).contains(n))
            .ok_or("Invalid threads")? as usize;
        let pool = rayon::ThreadPoolBuilder::new()
            .num_threads(threads)
            .build()?;
        pool.install(|| {
            records.par_iter_mut().try_for_each(|r| {
                r.seq = rev(&r.seq, rna).map_err(|e| e.to_string())?;
                Ok::<(), String>(())
            })
        })?;
    } else {
        let by = if op == "fasta-sort-length" {
            "length"
        } else {
            field(v, "by")?
        };
        let desc = field(v, "order")? == "desc";
        let mut gc = Vec::new();
        if by == "gc" {
            for r in &records {
                let mut bases = 0;
                let mut count = 0;
                for c in r.seq.bytes() {
                    match c.to_ascii_uppercase() {
                        b'G' | b'C' => {
                            count += 1;
                            bases += 1
                        }
                        b'A' | b'T' | b'U' => bases += 1,
                        _ => {}
                    }
                }
                if bases == 0 {
                    return Err(format!("No unambiguous bases: {}", r.label).into());
                }
                gc.push(count as f64 / bases as f64);
            }
        }
        let mut order: Vec<_> = (0..records.len()).collect();
        order.sort_by(|&i, &j| {
            let (a, b) = (&records[i], &records[j]);
            let cmp = match by {
                "gc" => gc[i].total_cmp(&gc[j]),
                "id" => a
                    .label
                    .split_whitespace()
                    .next()
                    .cmp(&b.label.split_whitespace().next()),
                _ => a.seq.len().cmp(&b.seq.len()),
            };
            if desc {
                cmp.reverse()
            } else {
                cmp
            }
        });
        for i in order {
            writeln!(out, ">{}\n{}", records[i].label, records[i].seq)?
        }
        return Ok(());
    }
    for r in records {
        writeln!(out, ">{}\n{}", r.label, r.seq)?
    }
    Ok(())
}
