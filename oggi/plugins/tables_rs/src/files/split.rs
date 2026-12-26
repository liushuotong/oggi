// Keep sequence data out of memory. The host publishes the archive only on success.
use super::{field, number, Result, Value};
use std::{
    collections::BTreeMap,
    io::{BufRead, BufReader, Write},
};
pub fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    let width = v["width"]
        .as_u64()
        .filter(|&n| n > 0)
        .ok_or("Missing part length")? as usize;
    let spans = if v["avoid-genes"] == true {
        protected(field(v, "annotations")?)?
    } else {
        BTreeMap::new()
    };
    let mut starts = BTreeMap::<String, Vec<usize>>::new();
    let mut limit = 0;
    let mut zip = zip::ZipWriter::new_stream(out);
    let options = zip::write::SimpleFileOptions::default().large_file(true);
    zip.start_file("parts.fa", options)?;
    let mut lengths = BTreeMap::new();
    let mut id = String::new();
    let mut length = 0usize;
    for line in BufReader::new(crate::input(field(v, "input")?)?).lines() {
        let line = line?;
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        if let Some(h) = line.strip_prefix('>') {
            if !id.is_empty() && (length == 0 || lengths.insert(id, length).is_some()) {
                return Err("Empty or duplicate record".into());
            }
            id = h
                .split_whitespace()
                .next()
                .ok_or("Missing record ID")?
                .to_owned();
            length = 0;
            limit = 0;
            starts.insert(id.clone(), Vec::new());
            continue;
        }
        if id.is_empty() || !line.is_ascii() || line.contains(char::is_whitespace) {
            return Err("Invalid FASTA".into());
        }
        let mut data = line.as_bytes();
        while !data.is_empty() {
            if length == limit {
                limit = length.saturating_add(width);
                if let Some(ranges) = spans.get(&id) {
                    let k = ranges.partition_point(|&(a, _)| a < limit);
                    if k > 0 && ranges[k - 1].1 > limit {
                        limit = ranges[k - 1].0
                    }
                }
                if limit <= length {
                    return Err("Protected gene span exceeds requested width".into());
                }
                let cuts = starts.get_mut(&id).ok_or("Missing FASTA header")?;
                cuts.push(length);
                writeln!(zip, ">{id}.part{}", cuts.len())?;
            }
            let n = data.len().min(limit - length);
            zip.write_all(&data[..n])?;
            writeln!(zip)?;
            length += n;
            data = &data[n..];
        }
    }
    if length == 0 || lengths.insert(id, length).is_some() {
        return Err("Empty or duplicate record".into());
    }
    zip.start_file("map.tsv", options)?;
    writeln!(zip, "original\tpart\tstart\tend")?;
    for (name, size) in &lengths {
        let cuts = &starts[name];
        for (i, &start) in cuts.iter().enumerate() {
            writeln!(
                zip,
                "{name}\t{name}.part{}\t{}\t{}",
                i + 1,
                start + 1,
                cuts.get(i + 1).unwrap_or(size)
            )?;
        }
    }
    zip.start_file("parts.gtf", options)?;
    let mut genes = BTreeMap::new();
    for line in BufReader::new(crate::input(field(v, "annotations")?)?).lines() {
        let line = line?;
        if line.starts_with('#') || line.trim().is_empty() {
            continue;
        }
        let f: Vec<_> = line.split('\t').collect();
        if f.len() != 9 {
            return Err("Expected nine GTF fields".into());
        }
        let (a, b) = (number(f[3])?, number(f[4])?);
        if a == 0 || a > b || lengths.get(f[0]).is_none_or(|n| b > *n) {
            return Err("GTF outside record".into());
        }
        let cuts = &starts[f[0]];
        let part = cuts.partition_point(|&x| x < a) - 1;
        if part != cuts.partition_point(|&x| x < b) - 1 {
            return Err("Feature crosses split boundary".into());
        }
        let gene = gene_id(f[8])?;
        let target = format!("{}.part{}", f[0], part + 1);
        if genes
            .entry(gene.to_owned())
            .or_insert_with(|| target.clone())
            != &target
        {
            return Err("Gene spans multiple parts".into());
        }
        writeln!(
            zip,
            "{target}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
            f[1],
            f[2],
            a - cuts[part],
            b - cuts[part],
            f[5],
            f[6],
            f[7],
            f[8]
        )?;
    }
    if genes.is_empty() {
        return Err("No GTF features".into());
    }
    zip.finish()?;
    Ok(())
}

fn gene_id(attr: &str) -> Result<&str> {
    attr.split(';')
        .map(str::trim)
        .find_map(|x| x.strip_prefix("gene_id "))
        .map(|s| s.trim().trim_matches('"'))
        .filter(|s| !s.is_empty())
        .ok_or_else(|| "Missing GTF gene_id".into())
}
type Protected = BTreeMap<String, Vec<(usize, usize)>>;
fn protected(path: &str) -> Result<Protected> {
    let mut genes = BTreeMap::new();
    for line in BufReader::new(crate::input(path)?).lines() {
        let line = line?;
        if line.starts_with('#') || line.trim().is_empty() {
            continue;
        }
        let f: Vec<_> = line.split('\t').collect();
        if f.len() != 9 {
            return Err("Expected nine GTF fields".into());
        }
        let a = number(f[3])?.checked_sub(1).ok_or("Invalid start")?;
        let b = number(f[4])?;
        if a >= b {
            return Err("Invalid GTF interval".into());
        }
        let span = genes
            .entry((f[0].to_owned(), gene_id(f[8])?.to_owned()))
            .or_insert((a, b));
        span.0 = span.0.min(a);
        span.1 = span.1.max(b);
    }
    let mut merged = Protected::new();
    for ((chrom, _), span) in genes {
        merged.entry(chrom).or_default().push(span)
    }
    for ranges in merged.values_mut() {
        ranges.sort_unstable();
        let mut union: Vec<(usize, usize)> = vec![];
        for &(a, b) in ranges.iter() {
            if let Some(last) = union.last_mut().filter(|s| s.1 > a) {
                last.1 = last.1.max(b)
            } else {
                union.push((a, b))
            }
        }
        *ranges = union;
    }
    Ok(merged)
}
