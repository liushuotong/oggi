use crate::{
    analysis::writer,
    suite::{archive, field, text},
    Result,
};
use serde_json::Value;
use std::{
    collections::{BTreeMap, HashSet},
    fmt::Write as _,
    io::Write,
};
pub(crate) fn fasta(path: &str) -> Result<Vec<(String, String)>> {
    read_fasta(path, false)
}
pub(crate) fn read_fasta(path: &str, full_header: bool) -> Result<Vec<(String, String)>> {
    let mut records: Vec<(String, String)> = vec![];
    let mut seen = HashSet::new();
    for l in text(path)?.lines() {
        let l = l.trim();
        if l.is_empty() {
            continue;
        }
        if let Some(h) = l.strip_prefix('>') {
            let id = h.split_whitespace().next().ok_or("Missing ID")?;
            if !seen.insert(id.to_owned()) {
                return Err("Duplicate FASTA ID".into());
            }
            records.push((
                (if full_header { h.trim() } else { id }).into(),
                String::new(),
            ));
        } else {
            if !l.is_ascii() || l.contains(char::is_whitespace) {
                return Err("Invalid record characters".into());
            }
            records
                .last_mut()
                .ok_or("Missing FASTA header")?
                .1
                .push_str(l);
        }
    }
    if records.is_empty() || records.iter().any(|r| r.1.is_empty()) {
        return Err("Empty file or record".into());
    }
    Ok(records)
}
mod properties;
const PROTEIN: &[u8; 20] = b"ACDEFGHIKLMNPQRSTVWY";
fn stats(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let records = fasta(field(v, "input")?)?;
    let protein = op == "protein-summary" || v["kind"] == "protein";
    let mut w = writer();
    let mut lengths = vec![];
    let (mut total, mut gc, mut acgt, mut ns) = (0usize, 0usize, 0usize, 0usize);
    let alphabet = PROTEIN;
    if op == "protein-summary" {
        let mut header = vec![
            "id".to_owned(),
            "length".into(),
            "average_mass_Da".into(),
            "gravy".into(),
        ];
        if v["composition"] == true {
            for &a in alphabet {
                header.extend([format!("{}_count", a as char), format!("{}_pct", a as char)])
            }
        }
        if v["diversity"] == true {
            header.extend(["residue_types".into(), "entropy_bits".into()]);
        }
        if v["properties"] == true {
            header.extend(properties::HEADER.map(str::to_string));
        }
        w.write_record(header)?
    } else {
        w.write_record(["id", "length", "gc_fraction", "n_fraction"])?
    }
    let ratio = |a: usize, b: usize| {
        if b == 0 {
            "NA".into()
        } else {
            (a as f64 / b as f64).to_string()
        }
    };
    for (id, s) in records {
        if op == "protein-summary"
            && v["properties"] == true
            && s.strip_suffix('*').unwrap_or(&s).contains('*')
        {
            return Err(format!("Internal or repeated stop in {id}").into());
        }
        let s = s.to_ascii_uppercase().replace('*', "");
        let len = s.len();
        if len == 0 {
            return Err("Empty sequence after removing stops".into());
        }
        if op == "protein-summary" {
            let mut counts = [0usize; 20];
            let mut mass = 18.0153;
            let mut hydro = 0.;
            for aa in s.bytes() {
                let i = PROTEIN
                    .iter()
                    .position(|x| *x == aa)
                    .ok_or("Expected standard amino-acid symbols")?;
                counts[i] += 1;
                mass += [
                    89.0932, 121.1582, 133.1027, 147.1293, 165.1891, 75.0666, 155.1546, 131.1729,
                    146.1876, 131.1729, 149.2113, 132.1179, 115.1305, 146.1445, 174.201, 105.0926,
                    119.1192, 117.1463, 204.2252, 181.1885,
                ][i] - 18.0153;
                hydro += [
                    1.8, 2.5, -3.5, -3.5, 2.8, -0.4, -3.2, 4.5, -3.9, 3.8, 1.9, -3.5, -1.6, -3.5,
                    -4.5, -0.8, -0.7, 4.2, -0.9, -1.3,
                ][i];
            }
            let mut row = vec![
                id,
                len.to_string(),
                format!("{mass:.4}"),
                format!("{:.6}", hydro / len as f64),
            ];
            if v["composition"] == true {
                for count in counts {
                    row.extend([
                        count.to_string(),
                        (100. * count as f64 / len as f64).to_string(),
                    ])
                }
            }
            if v["diversity"] == true {
                let mut entropy = 0.;
                let mut types = 0;
                for count in counts.into_iter().filter(|&c| c > 0) {
                    let p = count as f64 / len as f64;
                    entropy -= p * p.log2();
                    types += 1;
                }
                row.extend([types.to_string(), entropy.to_string()]);
            }
            if v["properties"] == true {
                row.extend(properties::values(s.as_bytes(), &counts));
            }
            w.write_record(row)?;
            continue;
        }
        let count = |set: &[u8]| s.bytes().filter(|c| set.contains(c)).count();
        let (g, a, n) = (count(b"GC"), count(b"ACGT"), count(b"N"));
        gc += g;
        acgt += a;
        ns += n;
        total += len;
        lengths.push(len);
        w.write_record([
            id,
            len.to_string(),
            if protein { "NA".into() } else { ratio(g, a) },
            if protein { "NA".into() } else { ratio(n, len) },
        ])?;
    }
    if op == "protein-summary" {
        out.write_all(&w.into_inner()?)?;
        return Ok(());
    }
    lengths.sort_unstable_by(|a, b| b.cmp(a));
    let mut cum = 0;
    let l50 = lengths
        .iter()
        .position(|x| {
            cum += x;
            cum >= total.div_ceil(2)
        })
        .unwrap();
    let mut summary = writer();
    let extended = v["extended"] == true;
    let mut header = vec![
        "records",
        "total",
        "min",
        "max",
        "mean",
        "N50",
        "L50",
        "gc_fraction",
        "n_fraction",
    ];
    if extended {
        header.extend(["N90", "L90", "auN"])
    }
    summary.write_record(header)?;
    let mut row = vec![
        lengths.len().to_string(),
        total.to_string(),
        lengths.last().unwrap().to_string(),
        lengths[0].to_string(),
        ratio(total, lengths.len()),
        lengths[l50].to_string(),
        (l50 + 1).to_string(),
        if protein {
            "NA".into()
        } else {
            ratio(gc, acgt)
        },
        if protein {
            "NA".into()
        } else {
            ratio(ns, total)
        },
    ];
    if extended {
        let mut acc = 0;
        let l = lengths
            .iter()
            .position(|x| {
                acc += x;
                acc >= total - total / 10
            })
            .unwrap();
        row.extend([
            lengths[l].to_string(),
            (l + 1).to_string(),
            (lengths.iter().map(|&x| (x as f64).powi(2)).sum::<f64>() / total as f64).to_string(),
        ]);
    }
    summary.write_record(row)?;
    if op == "genome-summary" && v["distribution"] == true {
        let mut curve = writer();
        curve.write_record(["percent", "Nx", "Lx", "cumulative_length"])?;
        let mut index = 0;
        let mut covered = 0;
        for percent in 1..=100usize {
            let target = (total as u128 * percent as u128).div_ceil(100) as usize;
            while covered < target {
                covered += lengths[index];
                index += 1;
            }
            curve.write_record(
                [percent, lengths[index - 1], index, covered].map(|n| n.to_string()),
            )?;
        }
        return archive(
            vec![
                ("records.tsv".into(), w.into_inner()?),
                ("summary.tsv".into(), summary.into_inner()?),
                ("distribution.tsv".into(), curve.into_inner()?),
            ],
            out,
        );
    }
    if op == "genome-summary" {
        out.write_all(&summary.into_inner()?)?
    } else {
        archive(
            vec![
                ("records.tsv".into(), w.into_inner()?),
                ("summary.tsv".into(), summary.into_inner()?),
            ],
            out,
        )?
    }
    Ok(())
}
fn clean(v: &Value, out: &mut impl Write) -> Result<()> {
    let s = text(field(v, "input")?)?;
    let mut buf = String::new();
    let mut count = 0;
    let comp = field(v, "complement")?;
    let convert = field(v, "convert")?;
    let reverse = v["reverse"] == true;
    let flush = |buf: &mut String, out: &mut dyn Write| -> Result<()> {
        if !buf.is_empty() {
            if comp != "none" {
                *buf = crate::records::rev(buf, comp == "rna")?
            }
            if reverse != (comp != "none") {
                *buf = buf.chars().rev().collect()
            }
            writeln!(out, "{buf}")?;
            buf.clear()
        }
        Ok(())
    };
    for l in s.lines() {
        if l.starts_with('>') {
            flush(&mut buf, out)?;
            if v["strip-headers"] != true {
                writeln!(out, "{l}")?
            }
            continue;
        }
        for c in l.chars() {
            if (v["remove-digits"] == true && c.is_ascii_digit())
                || (v["compact"] == true && c.is_whitespace())
            {
                continue;
            }
            let c = match field(v, "case")? {
                "upper" => c.to_ascii_uppercase(),
                "lower" => c.to_ascii_lowercase(),
                _ => c,
            };
            let c = match (convert, c) {
                ("rna-to-dna", 'U') => 'T',
                ("rna-to-dna", 'u') => 't',
                ("dna-to-rna", 'T') => 'U',
                ("dna-to-rna", 't') => 'u',
                _ => c,
            };
            if v["only-atgc"] == true && !"ATGC".contains(c.to_ascii_uppercase()) {
                continue;
            }
            buf.push(c);
            count += 1;
        }
        if v["unwrap"] != true && !reverse && comp == "none" {
            flush(&mut buf, out)?
        }
    }
    if count == 0 {
        return Err("No text after cleaning".into());
    }
    flush(&mut buf, out)
}
#[derive(Clone)]
struct Span {
    chrom: String,
    start: usize,
    end: usize,
    id: String,
    strand: String,
}
fn number(x: &str) -> Result<usize> {
    let n = x.parse::<usize>()?;
    if n > i64::MAX as usize {
        return Err("Coordinate overflow".into());
    }
    Ok(n)
}
fn intervals(path: &str, gff: bool) -> Result<Vec<Span>> {
    let mut spans = Vec::new();
    for l in text(path)?.lines() {
        if l == "##FASTA" {
            break;
        }
        if l.trim().is_empty() || l.starts_with('#') {
            continue;
        }
        let f: Vec<_> = l.split('\t').collect();
        let span = if gff {
            if f.len() != 9 {
                return Err("Expected nine GFF3 columns".into());
            }
            if f[2] != "gene" {
                continue;
            }
            let id = f[8]
                .split(';')
                .find_map(|a| a.trim().strip_prefix("ID="))
                .filter(|x| !x.is_empty())
                .ok_or("Gene missing ID")?;
            Span {
                chrom: f[0].into(),
                start: number(f[3])?.checked_sub(1).ok_or("GFF starts at one")?,
                end: number(f[4])?,
                id: id.into(),
                strand: f[6].into(),
            }
        } else {
            if f.len() < 3 {
                return Err("Expected BED3 or BED4".into());
            }
            Span {
                chrom: f[0].into(),
                start: number(f[1])?,
                end: number(f[2])?,
                id: f
                    .get(3)
                    .filter(|s| !s.is_empty())
                    .map_or_else(|| format!("{}:{}-{}", f[0], f[1], f[2]), |s| s.to_string()),
                strand: f.get(5).unwrap_or(&".").to_string(),
            }
        };
        if span.start >= span.end || span.chrom.is_empty() {
            return Err("Invalid interval".into());
        }
        spans.push(span);
    }
    if spans.is_empty() {
        return Err("No matching intervals".into());
    }
    Ok(spans)
}
fn lengths(v: &Value, genes: &[Span]) -> Result<BTreeMap<String, usize>> {
    let mut r = crate::tsv(field(v, "lengths")?)?;
    if r.headers()?.iter().ne(["chrom", "length"]) {
        return Err("Expected chrom and length".into());
    }
    let mut sizes = BTreeMap::new();
    for x in r.records() {
        let x = x?;
        let size = number(&x[1])?;
        if x[0].trim().is_empty() || size == 0 || sizes.insert(x[0].to_owned(), size).is_some() {
            return Err("Missing or duplicate length".into());
        }
    }
    if genes
        .iter()
        .any(|g| sizes.get(&g.chrom).is_none_or(|n| *n < g.end))
    {
        return Err("Missing or short chromosome length".into());
    }
    Ok(sizes)
}
fn overlap(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let mut genes = intervals(field(v, "input")?, true)?;
    genes.sort_by_key(|x| x.start);
    let mut w = writer();
    if op == "gene-windows" {
        let width = v["width"]
            .as_u64()
            .filter(|x| *x > 0)
            .ok_or("Invalid width")? as usize;
        let step = v["step"]
            .as_u64()
            .filter(|x| *x > 0)
            .ok_or("Invalid step")? as usize;
        let sizes = lengths(v, &genes)?;
        w.write_record(["chrom", "start", "end", "genes", "per_kb"])?;
        for (chrom, len) in sizes {
            let starts: Vec<_> = genes
                .iter()
                .filter(|g| g.chrom == chrom)
                .map(|g| g.start)
                .collect();
            let mut ends: Vec<_> = genes
                .iter()
                .filter(|g| g.chrom == chrom)
                .map(|g| g.end)
                .collect();
            ends.sort_unstable();
            for start in (0..len).step_by(step) {
                let end = start.saturating_add(width).min(len);
                let n =
                    starts.partition_point(|&p| p < end) - ends.partition_point(|&p| p <= start);
                w.write_record([
                    chrom.clone(),
                    start.to_string(),
                    end.to_string(),
                    n.to_string(),
                    (1000. * n as f64 / (end - start) as f64).to_string(),
                ])?;
            }
        }
    } else {
        let regions = intervals(field(v, "regions")?, false)?;
        let mut seen = HashSet::new();
        let detailed = op == "interval-annotate";
        if detailed {
            w.write_record(["interval", "gene", "chrom", "overlap_bp", "strand"])?
        } else {
            w.write_record(["gene"])?
        }
        for r in regions {
            let mut found = false;
            for g in genes
                .iter()
                .take_while(|g| g.start < r.end)
                .filter(|g| g.chrom == r.chrom && g.end > r.start)
            {
                found = true;
                if detailed {
                    w.write_record([
                        &r.id,
                        &g.id,
                        &g.chrom,
                        &(g.end.min(r.end) - g.start.max(r.start)).to_string(),
                        &g.strand,
                    ])?
                } else if seen.insert(&g.id) {
                    w.write_record([&g.id])?
                }
            }
            if detailed && !found {
                w.write_record([r.id.as_str(), "", r.chrom.as_str(), "0", "."])?
            }
        }
    }
    out.write_all(&w.into_inner()?)?;
    Ok(())
}
fn regions(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let mut records: BTreeMap<_, _> = fasta(field(v, "input")?)?.into_iter().collect();
    let ranges = intervals(field(v, "regions")?, false)?;
    let mut by = BTreeMap::<String, Vec<(usize, usize)>>::new();
    for r in ranges {
        let seq = records.get(&r.chrom).ok_or("Unknown sequence ID")?;
        if r.end > seq.len() {
            return Err("Interval outside sequence".into());
        }
        if op == "bed-extract" {
            let part = &seq[r.start..r.end];
            let text = if v["stranded"] == true {
                match r.strand.as_str() {
                    "+" => part.to_owned(),
                    "-" => crate::records::rev(part, false)?,
                    _ => return Err("Expected BED6 + or -".into()),
                }
            } else {
                part.to_owned()
            };
            writeln!(out, ">{}\n{}", r.id, text)?
        } else {
            by.entry(r.chrom).or_default().push((r.start, r.end))
        }
    }
    if op == "bed-extract" {
        return Ok(());
    }
    let mut masked = String::new();
    let mut w = writer();
    w.write_record(["id", "length", "masked"])?;
    for (id, seq) in &mut records {
        let mut bytes = seq.as_bytes().to_vec();
        let mut total = 0;
        let mut last = 0;
        if let Some(rs) = by.get_mut(id) {
            rs.sort_unstable();
            for &(a, b) in rs.iter() {
                let a = a.max(last);
                if a < b {
                    bytes[a..b].fill(b'N');
                    total += b - a;
                    last = b
                }
            }
        }
        w.write_record([id, &seq.len().to_string(), &total.to_string()])?;
        writeln!(masked, ">{id}\n{}", String::from_utf8(bytes)?)?;
    }
    archive(
        vec![
            ("masked.fa".into(), masked.into_bytes()),
            ("summary.tsv".into(), w.into_inner()?),
        ],
        out,
    )
}
fn introns(append: bool, path: &str, out: &mut impl Write) -> Result<()> {
    let mut groups = BTreeMap::<(String, String, String), Vec<(usize, usize)>>::new();
    let mut gtf = None;
    let input = text(path)?;
    let mut gene_ids = BTreeMap::new();
    let mut tail = false;
    for l in input.lines() {
        if l == "##FASTA" {
            break;
        }
        if l.trim().is_empty() || l.starts_with('#') {
            continue;
        }
        let x: Vec<_> = l.split('\t').collect();
        if x.len() != 9 {
            return Err("Expected nine columns".into());
        }
        if append && x[2] == "intron" {
            return Err("Input already contains introns".into());
        }
        if x[2] != "exon" {
            continue;
        }
        let mut parent = None;
        for a in x[8].split(';').map(str::trim) {
            if let Some(p) = a.strip_prefix("Parent=") {
                parent = Some((p, false))
            }
            if let Some(p) = a.strip_prefix("transcript_id ") {
                parent = Some((p.trim().trim_matches('"'), true))
            }
        }
        let (ids, is_gtf) = parent.ok_or("Exon requires Parent or transcript_id")?;
        if gtf.replace(is_gtf).is_some_and(|old| old != is_gtf) {
            return Err("Mixed GFF and GTF".into());
        }
        let (a, b) = (number(x[3])?, number(x[4])?);
        if a == 0 || a > b {
            return Err("Invalid exon coordinates".into());
        }
        for id in ids.split(',') {
            if id.is_empty() {
                return Err("Empty parent".into());
            }
            if is_gtf {
                if let Some(g) = x[8]
                    .split(';')
                    .filter_map(|a| a.trim().strip_prefix("gene_id "))
                    .next()
                {
                    if gene_ids.insert(id, g).is_some_and(|prev| prev != g) {
                        return Err("Conflicting GTF gene IDs".into());
                    }
                }
            }
            groups
                .entry((x[0].into(), id.into(), x[6].into()))
                .or_default()
                .push((a, b))
        }
    }
    if groups.is_empty() {
        return Err("No exons".into());
    }
    if append {
        for line in input.lines() {
            if line == "##FASTA" {
                tail = true;
                break;
            }
            if line == "###" {
                return Err("Cannot append across closed GFF3 groups".into());
            }
            writeln!(out, "{line}")?;
        }
    } else if gtf == Some(false) {
        writeln!(out, "##gff-version 3")?
    }
    for ((chrom, id, strand), mut spans) in groups {
        spans.sort_unstable();
        let mut end = 0;
        for (a, b) in spans {
            if end > 0 && a > end + 1 {
                let attr = if gtf == Some(true) {
                    let prefix = gene_ids
                        .get(id.as_str())
                        .map(|g| format!("gene_id {g}; "))
                        .unwrap_or_default();
                    format!("{prefix}transcript_id \"{id}\";")
                } else {
                    format!("Parent={id}")
                };
                writeln!(
                    out,
                    "{chrom}\toggi\tintron\t{}\t{}\t.\t{strand}\t.\t{attr}",
                    end + 1,
                    a - 1
                )?;
            }
            end = end.max(b);
        }
    }
    if tail {
        for line in input.lines().skip_while(|s| *s != "##FASTA") {
            writeln!(out, "{line}")?
        }
    }
    Ok(())
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    match op {
        "genome-summary" if v["report"] == true => assembly::run(v, out),
        "wgdi-export" => export(v, out),
        "annotation-diff" => diff(v, out),
        "split-records" => split::run(v, out),
        "sequence-clean" => clean(v, out),
        "gene-windows" | "interval-annotate" | "interval-genes" => overlap(op, v, out),
        "bed-extract" | "repeat-mask" => regions(op, v, out),
        "intron-gxf" => introns(v["append"] == true, field(v, "input")?, out),
        _ => stats(op, v, out),
    }
}

mod assembly;
pub(crate) mod landmarks;
mod split;
fn unique_genes(path: &str) -> Result<BTreeMap<String, Span>> {
    let mut genes = BTreeMap::new();
    for gene in intervals(path, true)? {
        if gene.id.trim().is_empty()
            || !matches!(gene.strand.as_str(), "+" | "-" | "." | "?")
            || genes.insert(gene.id.clone(), gene).is_some()
        {
            return Err("Expected unique nonempty gene IDs and a valid strand".into());
        }
    }
    Ok(genes)
}
fn export(v: &Value, out: &mut impl Write) -> Result<()> {
    let mut genes: Vec<_> = unique_genes(field(v, "input")?)?.into_values().collect();
    let sizes = lengths(v, &genes)?;
    genes.sort_by(|a, b| (&a.chrom, a.start, a.end, &a.id).cmp(&(&b.chrom, b.start, b.end, &b.id)));
    let mut counts = BTreeMap::new();
    let (mut gff, mut lens) = (String::new(), String::new());
    let prefix = field(v, "prefix")?;
    if prefix.contains(char::is_whitespace) {
        return Err("No whitespace in prefix".into());
    }
    for (i, g) in genes.into_iter().enumerate() {
        let output_id = if prefix.is_empty() {
            g.id.clone()
        } else {
            format!("{prefix}{:06}", i + 1)
        };
        if !matches!(g.strand.as_str(), "+" | "-")
            || g.chrom.contains(char::is_whitespace)
            || g.id.contains(char::is_whitespace)
        {
            return Err("WGDI requires +/- and single-token identifiers".into());
        }
        let n = counts.entry(g.chrom.clone()).or_insert(0usize);
        *n += 1;
        writeln!(
            gff,
            "{}\t{}\t{}\t{}\t{}\t{}\t{}",
            g.chrom,
            output_id,
            g.start + 1,
            g.end,
            g.strand,
            n,
            g.id
        )?;
    }
    for (chrom, len) in sizes {
        if chrom.contains(char::is_whitespace) {
            return Err("Whitespace in chromosome ID".into());
        }
        writeln!(lens, "{chrom}\t{len}\t{}", counts.get(&chrom).unwrap_or(&0))?;
    }
    archive(
        vec![
            ("genes.gff".into(), gff.into_bytes()),
            ("genome.lens".into(), lens.into_bytes()),
        ],
        out,
    )
}
fn diff(v: &Value, out: &mut impl Write) -> Result<()> {
    let old = unique_genes(field(v, "input")?)?;
    let new = unique_genes(field(v, "revised")?)?;
    let mut children = transcripts::Changes::default();
    let (before, after) = if v["transcripts"] == true {
        let a = transcripts::read(field(v, "input")?, &old)?;
        let b = transcripts::read(field(v, "revised")?, &new)?;
        children = transcripts::compare(&a, &b)?;
        (a.exons, b.exons)
    } else if v["exons"] == true {
        (
            exon_sets(field(v, "input")?, &old)?,
            exon_sets(field(v, "revised")?, &new)?,
        )
    } else {
        (BTreeMap::new(), BTreeMap::new())
    };
    let mut w = writer();
    w.write_record([
        "id",
        "status",
        "old_chrom",
        "old_start",
        "old_end",
        "old_strand",
        "new_chrom",
        "new_start",
        "new_end",
        "new_strand",
    ])?;
    let labels = ["added", "removed", "changed", "unchanged"];
    let mut details = writer();
    details.write_record(["id", "field", "old", "new"])?;
    let mut counts = [0usize; 4];
    for id in old
        .keys()
        .chain(new.keys())
        .collect::<std::collections::BTreeSet<_>>()
    {
        let a = old.get(id);
        let b = new.get(id);
        let i = match (a, b) {
            (None, _) => 0,
            (_, None) => 1,
            (Some(x), Some(y))
                if x.chrom != y.chrom
                    || x.start != y.start
                    || x.end != y.end
                    || x.strand != y.strand
                    || before.get(id) != after.get(id)
                    || children.affected.contains_key(id) =>
            {
                2
            }
            _ => 3,
        };
        counts[i] += 1;
        let mut row = vec![id.clone(), labels[i].into()];
        for gene in [a, b] {
            if let Some(g) = gene {
                row.extend([
                    g.chrom.clone(),
                    (g.start + 1).to_string(),
                    g.end.to_string(),
                    g.strand.clone(),
                ])
            } else {
                row.extend([String::new(), String::new(), String::new(), String::new()])
            }
        }
        if v["details"] == true {
            for (j, name) in ["chrom", "start", "end", "strand"].iter().enumerate() {
                if row[j + 2] != row[j + 6] {
                    details.write_record([id.as_str(), name, &row[j + 2], &row[j + 6]])?;
                }
            }
            if let Some(ids) = children.affected.get(id) {
                for tx in ids {
                    let (was, is) = children.membership(tx, id);
                    details.write_record([
                        id.as_str(),
                        if was && is {
                            "transcript_changed"
                        } else {
                            "transcript_membership"
                        },
                        if was { tx } else { "" },
                        if is { tx } else { "" },
                    ])?;
                }
            }
            if v["exons"] == true || v["transcripts"] == true {
                let empty = std::collections::BTreeSet::new();
                let prev = before.get(id).unwrap_or(&empty);
                let next = after.get(id).unwrap_or(&empty);
                for (x, y) in prev.difference(next) {
                    details.write_record([id.as_str(), "exon", &format!("{x}-{y}"), ""])?;
                }
                for (x, y) in next.difference(prev) {
                    details.write_record([id.as_str(), "exon", "", &format!("{x}-{y}")])?;
                }
            }
        }
        w.write_record(row)?;
    }
    let mut summary = writer();
    summary.write_record(["status", "count"])?;
    for (label, count) in labels.into_iter().zip(counts) {
        summary.write_record([label, &count.to_string()])?
    }
    let mut files = vec![
        ("changes.tsv".into(), w.into_inner()?),
        ("summary.tsv".into(), summary.into_inner()?),
    ];
    if v["details"] == true {
        files.push(("details.tsv".into(), details.into_inner()?));
    }
    files.extend(children.files);
    if v["overlaps"] == true {
        files.push(("overlaps.tsv".into(), overlap_candidates(&old, &new)?));
    }
    archive(files, out)
}

mod overlaps;
mod transcripts;
use overlaps::overlap_candidates;

type Exons = BTreeMap<String, std::collections::BTreeSet<(usize, usize)>>;
fn exon_sets(path: &str, genes: &BTreeMap<String, Span>) -> Result<Exons> {
    let input = text(path)?;
    let mut parents = BTreeMap::new();
    let mut exons = vec![];
    for line in input.lines().take_while(|s| *s != "##FASTA") {
        if line.starts_with('#') || line.trim().is_empty() {
            continue;
        }
        let x: Vec<_> = line.split('\t').collect();
        if x.len() != 9 {
            return Err("Expected GFF3".into());
        }
        let attr = |k: &str| {
            x[8].split(';')
                .find_map(|s| s.trim().strip_prefix(k))
                .filter(|s| !s.is_empty())
        };
        match x[2] {
            "mRNA" | "transcript" => {
                let id = attr("ID=").ok_or("Missing transcript ID")?;
                if genes.contains_key(id)
                    || parents
                        .insert(id, attr("Parent=").ok_or("Missing gene parent")?)
                        .is_some()
                {
                    return Err("Duplicate transcript".into());
                }
            }
            "exon" => exons.push((
                x[0],
                number(x[3])?,
                number(x[4])?,
                attr("Parent=").ok_or("Missing exon parent")?,
            )),
            _ => {}
        }
    }
    let mut sets = Exons::new();
    for (chrom, a, b, ids) in exons {
        for id in ids.split(',') {
            for gene in parents.get(id).copied().unwrap_or(id).split(',') {
                let g = genes.get(gene).ok_or("Unknown exon parent")?;
                if chrom != g.chrom || a <= g.start || a > b || b > g.end {
                    return Err("Exon outside gene".into());
                }
                sets.entry(gene.into()).or_default().insert((a, b));
            }
        }
    }
    Ok(sets)
}

pub fn intersect(v: &Value, out: &mut impl Write) -> Result<()> {
    let mut left = intervals(field(v, "input")?, false)?;
    let right = intervals(field(v, "regions")?, false)?;
    let mut by = BTreeMap::<_, Vec<_>>::new();
    for r in right {
        by.entry(r.chrom.clone()).or_default().push(r)
    }
    for rows in by.values_mut() {
        rows.sort_by_key(|x| x.start)
    }
    left.sort_by(|a, b| (&a.chrom, a.start).cmp(&(&b.chrom, b.start)));
    let mut w = csv::WriterBuilder::new().delimiter(b'\t').from_writer(out);
    w.write_record(["chrom", "start", "end", "left", "right", "overlap_bp"])?;
    let mut current = String::new();
    let mut first = 0;
    for a in left {
        let mut found = false;
        if current != a.chrom {
            current.clone_from(&a.chrom);
            first = 0
        }
        if let Some(rows) = by.get(&current) {
            while first < rows.len() && rows[first].end <= a.start {
                first += 1
            }
            for b in rows[first..].iter().take_while(|b| b.start < a.end) {
                let (l, r) = (a.start.max(b.start), a.end.min(b.end));
                if l < r {
                    w.write_record([
                        &a.chrom,
                        &l.to_string(),
                        &r.to_string(),
                        &a.id,
                        &b.id,
                        &(r - l).to_string(),
                    ])?;
                    found = true;
                }
            }
        }
        if !found && v["unmatched"] == true {
            w.write_record([
                &a.chrom,
                &a.start.to_string(),
                &a.end.to_string(),
                &a.id,
                "",
                "0",
            ])?
        }
    }
    w.flush()?;
    Ok(())
}

mod viewer;
pub fn tracks(v: &Value, out: &mut impl Write) -> Result<()> {
    if v["interactive"] == true {
        return viewer::run(intervals(field(v, "input")?, false)?, out);
    }
    use crate::analysis::{finish, svg, xml};
    let mut groups = BTreeMap::new();
    for span in intervals(field(v, "input")?, false)? {
        groups
            .entry(span.chrom.clone())
            .or_insert_with(Vec::new)
            .push(span)
    }
    let mut body = String::new();
    let mut top = 86;
    for (name, mut group) in groups {
        group.sort_by_key(|s| s.start);
        let size = group.iter().map(|s| s.end).max().unwrap();
        writeln!(
            body,
            r##"<text x="40" y="{top}" font-weight="bold">{}</text><text x="970" y="{top}" text-anchor="end">0 – {size}</text>"##,
            xml(&name)
        )?;
        top += 16;
        let mut ends = vec![];
        for span in group {
            let lane = ends
                .iter()
                .position(|&x| x <= span.start)
                .unwrap_or(ends.len());
            if lane == ends.len() {
                ends.push(0)
            }
            ends[lane] = span.end;
            let x = 40. + 930. * span.start as f64 / size as f64;
            let width = (930. * (span.end - span.start) as f64 / size as f64).max(1.);
            let y = top + lane * 28;
            write!(
                body,
                r##"<rect x="{x}" y="{y}" width="{width}" height="22" fill="#05796d" rx="3"><title>{} [{}, {})</title></rect>"##,
                xml(&span.id),
                span.start,
                span.end
            )?;
            if width > 10. + span.id.chars().count() as f64 * 14. {
                write!(
                    body,
                    r#"<text x="{}" y="{}" fill="white">{}</text>"#,
                    x + 5.,
                    y + 16,
                    xml(&span.id)
                )?
            }
        }
        top += ends.len() * 28 + 44;
    }
    let mut s = svg("Intervals · independent scales", 1010, top);
    s.push_str(&body);
    out.write_all(&finish(s))?;
    Ok(())
}
