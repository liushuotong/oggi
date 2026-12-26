//! Streaming end trimming. Direct outputs retain only the current record in memory.
use crate::{input, records::visit_fastq, suite::field, Result};
use serde_json::Value;
use std::{
    fs::File,
    io::{self, BufRead, BufReader, BufWriter, Write},
    path::Path,
};

fn terminal(bytes: impl Iterator<Item = u8>, base: u8, exact: bool, min: usize) -> usize {
    let (mut errors, mut best, mut score, mut high) = (0, 0, 0i64, 0);
    for (i, b) in bytes.enumerate() {
        if b.to_ascii_uppercase() == base {
            score += 1
        } else if exact {
            break;
        } else {
            score -= 2;
            errors += 1
        }
        // A strict increase breaks ties in favour of the shorter end.
        if score > high && errors <= (i + 1) / 5 {
            best = i + 1;
            high = score;
        }
    }
    if best < min {
        0
    } else {
        best
    }
}
fn fasta(path: &str, mut visit: impl FnMut(&str, &str, &str) -> Result<()>) -> Result<()> {
    let mut header = String::new();
    let mut seq = String::new();
    for line in BufReader::new(input(path)?).lines() {
        let line = line?;
        let line = line.trim_start_matches('\u{feff}');
        if line.trim().is_empty() {
            continue;
        }
        if let Some(h) = line.strip_prefix('>') {
            if !header.is_empty() {
                visit(&header, &seq, "")?;
                seq.clear()
            }
            if h.trim().is_empty() {
                return Err("Missing FASTA title".into());
            }
            header = h.to_owned();
        } else if header.is_empty() {
            return Err("Expected FASTA header".into());
        } else {
            seq.push_str(line)
        }
    }
    if header.is_empty() {
        return Err("Empty FASTA".into());
    }
    visit(&header, &seq, "")
}
fn process(
    v: &Value,
    out: &mut impl Write,
    mut audit: Option<&mut csv::Writer<File>>,
) -> Result<[u64; 5]> {
    let path = field(v, "input")?;
    let end = field(v, "end")?;
    if !matches!(end, "tail-a" | "head-t" | "both") {
        return Err("Invalid end".into());
    }
    let exact = v["exact"] == true;
    let length = |key: &str| {
        v[key]
            .as_u64()
            .filter(|x| (1..=1_000_000_000).contains(x))
            .map(|x| x as usize)
            .ok_or("Invalid length")
    };
    let min = length("min-tail")?;
    let keep = length("min-keep")?;
    let mut counts = [0u64; 5];
    let visit = |title: &str, seq: &str, quality: &str| -> Result<()> {
        if seq.is_empty()
            || !seq
                .bytes()
                .all(|b| b"ACGTURYSWKMBDHVN".contains(&b.to_ascii_uppercase()))
        {
            return Err(format!("Invalid or empty sequence at {title}").into());
        }
        let left = if end == "tail-a" {
            0
        } else {
            terminal(seq.bytes(), b'T', exact, min)
        };
        let right = if end == "head-t" {
            0
        } else {
            terminal(seq[left..].bytes().rev(), b'A', exact, min)
        };
        let stop = seq.len() - right;
        let remaining = stop - left;
        let retained = remaining >= keep;
        counts[0] += 1;
        counts[1] += u64::from(retained);
        counts[2] += left as u64;
        counts[3] += right as u64;
        counts[4] += u64::from(left + right > 0);
        if let Some(w) = audit.as_mut() {
            w.serialize((
                counts[0],
                title,
                seq.len(),
                left,
                right,
                remaining,
                retained,
            ))?
        }
        if retained {
            let segment = &seq[left..stop];
            if quality.is_empty() {
                writeln!(out, ">{title}\n{segment}")?
            } else {
                writeln!(out, "@{title}\n{segment}\n+\n{}", &quality[left..stop])?
            }
        }
        Ok(())
    };
    if v["fastq"] == true {
        visit_fastq(path, visit)?;
    } else {
        fasta(path, visit)?
    }
    if counts[1] == 0 && audit.is_none() {
        return Err("No retained records. Choose ZIP to inspect rejected records.".into());
    }
    Ok(counts)
}
pub fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    if v["bundle"] == true {
        let dir = Path::new(field(v, "scratch")?);
        let target = dir.join("result.zip");
        let table = dir.join("reads.tsv");
        let mut audit = csv::WriterBuilder::new()
            .delimiter(b'\t')
            .from_path(&table)?;
        audit.write_record([
            "record",
            "title",
            "original",
            "left_T",
            "right_A",
            "remaining",
            "retained",
        ])?;
        let mut zip = zip::ZipWriter::new(File::create(&target)?);
        let opts = zip::write::SimpleFileOptions::default().large_file(true);
        zip.start_file(
            if v["fastq"] == true {
                "trimmed.fastq"
            } else {
                "trimmed.fasta"
            },
            opts,
        )?;
        let [total, kept, left, right, changed] = process(v, &mut zip, Some(&mut audit))?;
        audit.flush()?;
        drop(audit);
        zip.start_file("reads.tsv", opts)?;
        io::copy(&mut File::open(table)?, &mut zip)?;
        zip.start_file("summary.tsv", opts)?;
        writeln!(zip,"records\tretained\tdiscarded\ttrimmed\tleft_T\tright_A\n{total}\t{kept}\t{}\t{changed}\t{left}\t{right}",total-kept)?;
        zip.finish()?;
        io::copy(&mut File::open(target)?, out)?;
    } else if v["compressed"] == true {
        let mut encoder = flate2::write::GzEncoder::new(out, flate2::Compression::default());
        process(v, &mut encoder, None)?;
        encoder.finish()?;
    } else {
        let mut buffered = BufWriter::new(out);
        process(v, &mut buffered, None)?;
        buffered.flush()?;
    }
    Ok(())
}
