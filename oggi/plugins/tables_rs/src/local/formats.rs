// Format readers and explicit local backend modes.
use super::*;
use crate::analysis::num;
use std::io::{BufRead, BufReader};
type Table = csv::Writer<Vec<u8>>;
fn raw(path: &str, min: usize, consume: impl FnMut(&[&str]) -> Result<()>) -> Result<()> {
    records(path, min, false, consume)
}
fn records(
    path: &str,
    min: usize,
    psl: bool,
    mut consume: impl FnMut(&[&str]) -> Result<()>,
) -> Result<()> {
    numbered(path, min, psl, |_, _, fields| consume(fields))
}
fn numbered(
    path: &str,
    min: usize,
    psl: bool,
    mut consume: impl FnMut(usize, &str, &[&str]) -> Result<()>,
) -> Result<()> {
    let mut header = false;
    let mut n = 0;
    for (i, line) in BufReader::new(crate::input(path)?).lines().enumerate() {
        let line = line?;
        if psl && i == 0 && line.trim() == "psLayout version 3" {
            header = true;
            continue;
        }
        if header && i <= 4 {
            let valid = match i {
                1 => line.trim().is_empty(),
                2 => line.starts_with("match\t") && line.contains("blockSizes"),
                3 => line.trim_start().starts_with("match\t") && line.contains("count"),
                _ => line.len() >= 20 && line.bytes().all(|c| c == b'-'),
            };
            if !valid {
                return Err("Invalid PSL header".into());
            }
            continue;
        }
        if line.starts_with('#') || line.trim().is_empty() {
            continue;
        }
        let fields: Vec<_> = line.split('\t').collect();
        if fields.len() < min || fields[0].trim().is_empty() {
            return Err(format!("Invalid row {}", i + 1).into());
        }
        consume(i + 1, &line, &fields).map_err(|e| format!("Row {}: {e}", i + 1))?;
        n += 1;
    }
    if n == 0 {
        return Err("Empty input".into());
    }
    Ok(())
}
fn interval(start: &str, end: &str) -> Result<(u64, u64)> {
    let (a, b) = (start.parse()?, end.parse()?);
    if a >= b {
        return Err("Expected nonempty half-open interval".into());
    }
    Ok((a, b))
}
mod blat;
mod differences;
mod domains;
mod fastani;
fn ani_values(r: &[&str]) -> Result<(u64, u64)> {
    let value = num(r[2])?;
    let (covered, total) = (r[3].parse::<u64>()?, r[4].parse::<u64>()?);
    if r.len() != 5
        || r[1].is_empty()
        || !(0.0..=100.).contains(&value)
        || total == 0
        || covered > total
    {
        return Err("Invalid ANI fields".into());
    }
    Ok((covered, total))
}
fn ani(path: &str, w: &mut Table) -> Result<()> {
    let mut names = BTreeSet::new();
    let mut matrix = BTreeMap::new();
    raw(path, 5, |r| {
        ani_values(r)?;
        names.insert(r[0].to_owned());
        names.insert(r[1].to_owned());
        if matrix
            .entry(r[0].to_string())
            .or_insert_with(BTreeMap::new)
            .insert(r[1].to_string(), r[2].to_string())
            .is_some()
        {
            return Err("Repeated pair".into());
        }
        Ok(())
    })?;
    if names.len() > 5000 {
        return Err("Matrix exceeds 5000 labels".into());
    }
    w.write_record(std::iter::once("query").chain(names.iter().map(String::as_str)))?;
    for name in &names {
        let row = matrix.get(name);
        w.write_record(
            std::iter::once(name.as_str()).chain(
                names
                    .iter()
                    .map(|id| row.and_then(|r| r.get(id)).map_or("NA", String::as_str)),
            ),
        )?;
    }
    Ok(())
}
fn interpro(path: &str, w: &mut Table) -> Result<()> {
    w.write_record([
        "id",
        "source",
        "signature",
        "start",
        "end",
        "interpro",
        "description",
    ])?;
    if super::interpro::architecture::json::accepts(path) {
        return super::interpro::architecture::json::flat(path, w);
    }
    let mut seen = BTreeSet::new();
    raw(path, 11, |r| {
        let (len, a, b) = (
            r[2].parse::<u64>()?,
            r[6].parse::<u64>()?,
            r[7].parse::<u64>()?,
        );
        if a == 0 || a > b || b > len || r[3].is_empty() || r[4].is_empty() {
            return Err("Invalid InterPro fields".into());
        }
        let row = [
            r[0],
            r[3],
            r[4],
            r[6],
            r[7],
            r.get(11).copied().unwrap_or("-"),
            r.get(12).copied().unwrap_or("-"),
        ];
        if seen.insert(row.map(String::from)) {
            w.write_record(row)?
        }
        Ok(())
    })
}
mod annotation;
fn read_annotations(mapping: &str) -> Result<BTreeMap<String, BTreeSet<String>>> {
    let mut map = BTreeMap::new();
    // A blank annotation encodes a known no-match in a downloaded table.
    let mut reader = tsv(mapping)?;
    let id = crate::columns(reader.headers()?, "id")?;
    let annotation = crate::columns(reader.headers()?, "annotation")?;
    let mut any = false;
    for row in reader.records() {
        let row = row?;
        let key = row[id].trim();
        if key.is_empty() {
            return Err("Missing annotation ID".into());
        }
        any = true;
        let note = row[annotation].trim();
        if !note.is_empty() {
            map.entry(key.to_owned())
                .or_insert_with(BTreeSet::new)
                .insert(note.to_owned());
        }
    }
    if !any {
        return Err("Empty annotation table".into());
    }
    Ok(map)
}
fn lookup(path: &str, mapping: &str, w: &mut Table) -> Result<()> {
    let map = read_annotations(mapping)?;
    w.write_record(["id", "annotation"])?;
    for id in lines(path)? {
        if let Some(values) = map.get(&id) {
            for value in values {
                w.write_record([&id, value])?
            }
        } else {
            w.write_record([id.as_str(), ""])?
        }
    }
    Ok(())
}
pub(super) fn alignment(data: &[(String, String)], w: &mut Table) -> Result<()> {
    let size = data[0].1.len();
    if data.len() < 2 || data.iter().any(|x| x.1.len() != size) {
        return Err("Need at least two equal-width records".into());
    }
    let mut gaps = 0;
    let mut same = 0;
    for i in 0..size {
        let reference = data[0].1.as_bytes()[i].to_ascii_uppercase();
        let mut equal = true;
        for (_, s) in data {
            let c = s.as_bytes()[i].to_ascii_uppercase();
            if matches!(c, b'.' | b'-') {
                gaps += 1;
                equal = false
            }
            if c != reference {
                equal = false
            }
        }
        same += usize::from(equal);
    }
    w.write_record([
        "records",
        "columns",
        "gaps",
        "gap_fraction",
        "invariant_non_gap",
    ])?;
    w.write_record([
        data.len().to_string(),
        size.to_string(),
        gaps.to_string(),
        (gaps as f64 / (data.len() * size) as f64).to_string(),
        same.to_string(),
    ])?;
    Ok(())
}
fn sam(path: &str, w: &mut Table) -> Result<()> {
    let mut bins = [[0usize; 2]; 10];
    let mut started = false;
    for line in BufReader::new(crate::input(path)?).lines() {
        let line = line?;
        if line.starts_with('@') && !started {
            continue;
        }
        if line.is_empty() {
            continue;
        }
        started = true;
        let r: Vec<_> = line.split('\t').collect();
        if r.len() < 11 || r[0].is_empty() {
            return Err("Expected SAM fields".into());
        }
        let f = r[1].parse::<u16>()?;
        let primary = f & 0x900 == 0;
        let paired = primary && f & 1 != 0;
        for (i, flag) in [
            true,
            primary,
            f & 256 != 0,
            f & 256 == 0 && f & 2048 != 0,
            f & 1024 != 0,
            f & 4 == 0,
            paired,
            paired && f & 2 != 0 && f & 4 == 0,
            paired && f & 8 != 0 && f & 4 == 0,
            primary && f & 4 == 0,
        ]
        .iter()
        .enumerate()
        {
            bins[i][usize::from(f & 512 != 0)] += usize::from(*flag);
        }
    }
    if !started {
        return Err("No SAM records".into());
    }
    w.write_record(["category", "pass", "fail"])?;
    for (label, b) in [
        "total",
        "primary",
        "secondary",
        "supplementary",
        "duplicates",
        "mapped",
        "paired",
        "properly_paired",
        "singletons",
        "primary_mapped",
    ]
    .iter()
    .zip(bins)
    {
        w.write_record([*label, &b[0].to_string(), &b[1].to_string()])?;
    }
    Ok(())
}
fn vcf(path: &str, w: &mut Table) -> Result<()> {
    let mut bins = BTreeMap::new();
    raw(path, 8, |r| {
        if r[1].parse::<u64>()? == 0 || r[3].is_empty() || r[4].is_empty() {
            return Err("Invalid VCF fields".into());
        }
        let counts = bins.entry(r[0].to_owned()).or_insert([0usize; 7]);
        counts[0] += 1;
        counts[match r[6] {
            "PASS" => 1,
            "." => 2,
            _ => 3,
        }] += 1;
        if r[4] == "." {
            return Ok(());
        }
        let alts: Vec<_> = r[4].split(',').collect();
        if alts.iter().any(|s| s.is_empty() || *s == ".") {
            return Err("Missing alternate allele".into());
        }
        let simple = |s: &str| s.bytes().all(|c| c.is_ascii_alphabetic()) && !s.is_empty();
        let category = if !simple(r[3]) || !alts.iter().all(|s| simple(s)) {
            6
        } else if r[3].len() == 1 && alts.iter().all(|s| s.len() == 1) {
            4
        } else if alts.iter().all(|s| s.len() != r[3].len()) {
            5
        } else {
            6
        };
        counts[category] += 1;
        Ok(())
    })?;
    w.write_record([
        "chrom",
        "records",
        "pass",
        "unfiltered",
        "filtered",
        "snv",
        "length_change",
        "other",
    ])?;
    for (id, c) in bins {
        w.write_record(std::iter::once(id).chain(c.map(|x| x.to_string())))?
    }
    Ok(())
}
fn hits(path: &str, w: &mut Table, psl: bool) -> Result<()> {
    let mut stats = BTreeMap::new();
    records(path, if psl { 21 } else { 12 }, psl, |r| {
        let (query, target, score) = if psl {
            let (_, qe) = interval(r[11], r[12])?;
            let (_, te) = interval(r[15], r[16])?;
            if r.len() != 21 || qe > r[10].parse()? || te > r[14].parse()? {
                return Err("Invalid PSL bounds".into());
            }
            (r[9], r[13], r[0].parse::<u64>()? as f64)
        } else {
            if r.len() != 12
                || !(0.0..=100.).contains(&num(r[2])?)
                || r[3].parse::<u64>()? == 0
                || num(r[10])? < 0.
            {
                return Err("Invalid 12-column hit".into());
            }
            (r[0], r[1], num(r[11])?)
        };
        if query.trim().is_empty() || target.trim().is_empty() {
            return Err("Blank hit ID".into());
        }
        let row = stats
            .entry(query.to_string())
            .or_insert((0usize, BTreeSet::new(), score));
        row.0 += 1;
        row.1.insert(target.to_owned());
        row.2 = row.2.max(score);
        Ok(())
    })?;
    w.write_record([
        "query",
        "rows",
        "distinct_targets",
        if psl { "max_matches" } else { "max_bitscore" },
    ])?;
    for (id, (n, targets, best)) in stats {
        w.write_record([
            id,
            n.to_string(),
            targets.len().to_string(),
            best.to_string(),
        ])?
    }
    Ok(())
}
fn paf(path: &str, w: &mut Table) -> Result<()> {
    let mut data = BTreeMap::new();
    raw(path, 12, |r| {
        if r[4] == "*"
            && r[5] == "*"
            && r[1].parse::<u64>()? > 0
            && r[2..4] == ["0", "0"]
            && r[6..12].iter().all(|x| *x == "0")
        {
            return Ok(());
        }
        let (a, b) = interval(r[7], r[8])?;
        let size = r[6].parse::<u64>()?;
        let (_, q) = interval(r[2], r[3])?;
        if r[5].is_empty() || b > size || q > r[1].parse()? || !matches!(r[4], "+" | "-") {
            return Err("Invalid PAF coordinates".into());
        }
        let entry = data
            .entry(r[5].to_string())
            .or_insert((size, 0usize, vec![]));
        if entry.0 != size {
            return Err("Inconsistent target size".into());
        }
        entry.1 += usize::from(r[4] == "-");
        entry.2.push((a, b));
        Ok(())
    })?;
    w.write_record(["target", "length", "rows", "reverse", "covered"])?;
    for (id, (size, neg, mut spans)) in data {
        spans.sort_unstable();
        let (mut end, mut sum) = (0, 0);
        for &(a, b) in &spans {
            sum += b.saturating_sub(a.max(end));
            end = end.max(b)
        }
        w.write_record([
            id,
            size.to_string(),
            spans.len().to_string(),
            neg.to_string(),
            sum.to_string(),
        ])?;
    }
    Ok(())
}
mod macs;
fn peaks(path: &str, w: &mut Table, expected: Option<usize>) -> Result<()> {
    let mut width = expected;
    let mut data = BTreeMap::new();
    raw(path, 9, |r| {
        let (a, b) = interval(r[1], r[2])?;
        let signal = num(r[6])?;
        if !matches!(r.len(), 9 | 10) || *width.get_or_insert(r.len()) != r.len() {
            return Err("Expected consistent narrowPeak or broadPeak rows".into());
        }
        let row = data.entry(r[0].to_owned()).or_insert((0u64, 0u128, 0.));
        row.0 += 1;
        row.1 += (b - a) as u128;
        row.2 += signal;
        Ok(())
    })?;
    w.write_record(["chrom", "count", "mean_width", "mean_signal"])?;
    for (id, (n, sum, signal)) in data {
        if !signal.is_finite() {
            return Err("Signal overflow".into());
        }
        w.write_record([
            id,
            n.to_string(),
            (sum as f64 / n as f64).to_string(),
            (signal / n as f64).to_string(),
        ])?
    }
    Ok(())
}
mod fimo;
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    let mut w = writer();
    match op {
        "freebayes-call" => return super::hts::variants::run(v, true, out),
        "vcf-summary" if v["mode"] == "normalize" || v["mode"] == "call" => {
            return super::hts::variants::run(v, false, out)
        }
        "sam-flags" | "vcf-summary" if v["mode"].as_str().is_some_and(|m| m != "summary") => {
            return super::hts::run(op, v, out)
        }
        "annotation-lookup"
            if v["diamond"] == true
                || v["hits"].as_str().is_some_and(|s| !s.is_empty())
                || v["reference"].as_str().is_some_and(|s| !s.is_empty()) =>
        {
            return annotation::report(v, path, out)
        }
        "interpro-table" | "annotation-lookup"
            if v["fetch"] == true || v["resume-report"].as_str().is_some_and(|p| !p.is_empty()) =>
        {
            return super::interpro::run(op, v, path, out)
        }
        "ani-matrix" if v["mode"].as_str().is_some_and(|m| m != "summary") => {
            return fastani::run(v, path, out)
        }
        "domain-extract" => return domains::run(v, path, out),
        "ani-matrix" => ani(path, &mut w),
        "interpro-table" if v["architecture"] == true => {
            return super::interpro::architecture::local(v, path, out)
        }
        "interpro-table" => interpro(path, &mut w),
        "annotation-lookup" => lookup(path, field(v, "mapping")?, &mut w),
        "alignment-summary" if v["strategy"].as_str().is_some_and(|s| s != "summary") => {
            return super::mafft::run(v, path, out)
        }
        "alignment-summary" => alignment(&crate::files::fasta(path)?, &mut w),
        "sam-flags" => sam(path, &mut w),
        "vcf-summary" => vcf(path, &mut w),
        "paf-differences" => return differences::run(v, path, out),
        "psl-summary" if v["reference"].as_str().is_some_and(|s| !s.is_empty()) => {
            return blat::run(v, path, out)
        }
        "paf-summary" if v["reference"].as_str().is_some_and(|s| !s.is_empty()) => {
            return super::imports::restore::miniprot::run(v, path, out)
        }
        "paf-summary" => paf(path, &mut w),
        "peak-summary" if v["mode"].as_str().is_some_and(|s| s != "summary") => {
            return macs::run(v, path, out)
        }
        "peak-summary" => peaks(path, &mut w, None),
        "fimo-summary" => return fimo::run(v, path, out),
        "tabular-hits" if v["diamond"] == true => return super::diamond::report(v, path, out),
        _ => hits(path, &mut w, op == "psl-summary"),
    }?;
    out.write_all(&w.into_inner()?)?;
    Ok(())
}
