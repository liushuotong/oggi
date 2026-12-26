use crate::{input, tsv, Result};
use rand::{rngs::StdRng, seq::SliceRandom, SeedableRng};
use serde_json::Value;
use std::{
    collections::{HashMap, HashSet},
    io::{Cursor, Read, Write},
};
pub fn field<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v[key]
        .as_str()
        .ok_or_else(|| format!("Missing {key}").into())
}
pub fn text(path: &str) -> Result<String> {
    let mut s = String::new();
    input(path)?.read_to_string(&mut s)?;
    if s.starts_with('\u{feff}') {
        s.remove(0);
    }
    Ok(s)
}
pub fn archive(files: Vec<(String, Vec<u8>)>, out: &mut impl Write) -> Result<()> {
    let mut zip = zip::ZipWriter::new(Cursor::new(Vec::new()));
    for (name, bytes) in files {
        zip.start_file(name, zip::write::SimpleFileOptions::default())?;
        zip.write_all(&bytes)?;
    }
    out.write_all(&zip.finish()?.into_inner())?;
    Ok(())
}
fn random(v: &Value, out: &mut impl Write) -> Result<()> {
    let s = text(field(v, "input")?)?;
    let mut items: Vec<_> = s.lines().filter(|x| !x.trim().is_empty()).collect();
    if v["unique"] == true {
        let mut set = HashSet::new();
        items.retain(|x| set.insert(*x));
    }
    let count = v["count"]
        .as_u64()
        .filter(|n| (1..=1000000).contains(n))
        .ok_or("Invalid sample size")? as usize;
    let mut rng = match field(v, "seed")? {
        "" => StdRng::from_entropy(),
        s => StdRng::seed_from_u64(s.parse()?),
    };
    if items.is_empty() {
        return Err("No items".into());
    }
    if v["replace"] == true {
        for _ in 0..count {
            writeln!(out, "{}", items.choose(&mut rng).unwrap())?;
        }
    } else {
        if count > items.len() {
            return Err("Sample exceeds available items without replacement".into());
        }
        for item in items.choose_multiple(&mut rng, count) {
            writeln!(out, "{item}")?;
        }
    }
    Ok(())
}
fn qr(v: &Value, out: &mut impl Write) -> Result<()> {
    use qrcode::{Color, EcLevel, QrCode};
    let mut s = text(field(v, "input")?)?;
    if s.ends_with('\n') {
        s.pop();
        if s.ends_with('\r') {
            s.pop();
        }
    }
    if s.is_empty() {
        return Err("Empty QR payload".into());
    }
    let ec = match field(v, "ecc")? {
        "L" => EcLevel::L,
        "M" => EcLevel::M,
        "Q" => EcLevel::Q,
        "H" => EcLevel::H,
        _ => return Err("Invalid error correction level".into()),
    };
    let code = QrCode::with_error_correction_level(s.as_bytes(), ec)?;
    let scale = v["scale"]
        .as_u64()
        .filter(|n| (1..=32).contains(n))
        .ok_or("Invalid scale")? as usize;
    if field(v, "output")?.to_lowercase().ends_with(".svg") {
        let svg = code
            .render::<qrcode::render::svg::Color>()
            .module_dimensions(scale as u32, scale as u32)
            .build();
        out.write_all(svg.as_bytes())?;
    } else {
        let side = (code.width() + 8) * scale;
        let mut pixels = vec![255; side * side];
        for y in 0..code.width() {
            for x in 0..code.width() {
                if code[(x, y)] == Color::Dark {
                    for dy in 0..scale {
                        let i = ((y + 4) * scale + dy) * side + (x + 4) * scale;
                        pixels[i..i + scale].fill(0);
                    }
                }
            }
        }
        let mut encoder = png::Encoder::new(out, side as u32, side as u32);
        encoder.set_color(png::ColorType::Grayscale);
        encoder.set_depth(png::BitDepth::Eight);
        let mut writer = encoder.write_header()?;
        writer.write_image_data(&pixels)?;
        writer.finish()?;
    }
    Ok(())
}
struct Matrix {
    ids: Vec<String>,
    rows: HashMap<String, Vec<f64>>,
}
fn matrix(path: &str, minimum: f64) -> Result<Matrix> {
    let mut reader = tsv(path)?;
    let ids: Vec<String> = reader.headers()?.iter().skip(1).map(String::from).collect();
    if ids.is_empty()
        || ids.iter().any(|x| x.trim().is_empty())
        || ids.iter().collect::<HashSet<_>>().len() != ids.len()
    {
        return Err("Matrix requires unique nonempty column IDs".into());
    }
    let mut rows = HashMap::new();
    for rec in reader.records() {
        let rec = rec?;
        let mut row = Vec::new();
        for (i, x) in rec.iter().skip(1).enumerate() {
            if ids[i] == rec[0] && (x.is_empty() || x == "NA") {
                row.push(0.0);
                continue;
            }
            let n: f64 = x.parse()?;
            if !(minimum..=1.).contains(&n) {
                return Err(format!("Matrix value out of range: {x}").into());
            }
            row.push(n);
        }
        if rows.insert(rec[0].to_string(), row).is_some() {
            return Err("Duplicate matrix row".into());
        }
    }
    if rows.len() != ids.len() || !ids.iter().all(|id| rows.contains_key(id)) {
        return Err("Matrix must have matching row and column IDs".into());
    }
    for (i, a) in ids.iter().enumerate() {
        for (j, b) in ids.iter().enumerate().skip(i + 1) {
            if (rows[a][j] - rows[b][i]).abs() > 1e-9 {
                return Err(format!("Asymmetric matrix: {a} and {b}").into());
            }
        }
    }
    Ok(Matrix { ids, rows })
}
fn network(v: &Value, out: &mut impl Write) -> Result<()> {
    let r = matrix(field(v, "input")?, -1.)?;
    let p = matrix(field(v, "pvalues")?, 0.)?;
    let index: HashMap<_, _> = p.ids.iter().enumerate().map(|(i, id)| (id, i)).collect();
    if r.ids.len() != p.ids.len() || !r.ids.iter().all(|x| index.contains_key(x)) {
        return Err("Matrix IDs differ".into());
    }
    let min = v["min-abs"]
        .as_f64()
        .ok_or("Missing correlation threshold")?;
    let max = v["max-p"].as_f64().ok_or("Missing p-value threshold")?;
    let mut nodes = csv::WriterBuilder::new()
        .delimiter(b'\t')
        .from_writer(Vec::new());
    let mut edges = csv::WriterBuilder::new()
        .delimiter(b'\t')
        .from_writer(Vec::new());
    nodes.write_record(["id"])?;
    edges.write_record(["source", "target", "correlation", "p_value"])?;
    for (i, a) in r.ids.iter().enumerate() {
        nodes.write_record([a])?;
        for (j, b) in r.ids.iter().enumerate().skip(i + 1) {
            let corr = r.rows[a][j];
            let prob = p.rows[a][index[b]];
            if corr.abs() >= min && prob <= max {
                edges.write_record([a, b, &corr.to_string(), &prob.to_string()])?
            }
        }
    }
    archive(
        vec![
            ("nodes.tsv".into(), nodes.into_inner()?),
            ("edges.tsv".into(), edges.into_inner()?),
        ],
        out,
    )
}
pub fn run(op: &str, json: &str, out: &mut impl Write) -> Result<()> {
    let mut v: Value = serde_json::from_str(json)?;
    if matches!(op, "cell-counts" | "weighted-adjacency" | "count-contrast") {
        crate::r_runtime::select(op, &mut v)?;
    }
    match op {
        "trim-polya" => crate::polya::run(&v, out),
        "plant-landmarks" => crate::files::landmarks::run(&v, out),
        "valley-post" => crate::local::runner::run(&v, out),
        "relative-expression" => crate::local::relative::run(&v, out),
        "abif-quality" => crate::local::quality::run(&v, out),
        "bwa-map" | "family-members" | "ena-transfer" | "collinearity-table" | "restore-sam"
        | "restore-gff" | "motif-crosswalk" | "ranbow-eval" | "gfa-view" | "coords-summary"
        | "lens-compare" | "coding-summary" | "delta-view" => {
            crate::local::imports::run(op, &v, out)
        }
        "tree-root" | "tree-support" => crate::tree::rooting::run(op, &v, out),
        "set-similarity" | "r-packages" | "count-contrast" | "tile-survey" => {
            crate::local::extra::run(op, &v, out)
        }
        "domain-extract" | "ani-matrix" | "interpro-table" | "annotation-lookup"
        | "alignment-summary" | "sam-flags" | "freebayes-call" | "vcf-summary" | "tabular-hits"
        | "paf-differences" | "paf-summary" | "psl-summary" | "peak-summary" | "fimo-summary" => {
            crate::local::formats::run(op, &v, out)
        }
        "plugin-status" | "slides-export" | "paper-fetch" | "video-fetch" => {
            crate::local::transfer::run(op, &v, out)
        }
        "cell-counts" | "weighted-adjacency" => crate::analysis::overview(op, &v, out),
        "contrast-summary" | "volcano-plot" | "ranked-sets" | "block-ribbons" => {
            crate::local::reports::run(op, &v, out)
        }
        "interval-view" => crate::files::tracks(&v, out),
        "tree-diagram" => crate::tree::diagram(&v, out),
        "bed-intersect" => crate::files::intersect(&v, out),
        "form-builder" | "web-directory" | "pubmed-summary" | "rolling-draw"
        | "local-dictionary" | "random-player" | "draw-overlay" | "set-enrichment" => {
            crate::local::run(op, &v, out)
        }
        "qpcr-summary" => crate::analysis::summary(&v, out),
        "sample-distance" | "pan-core-table" | "matrix-pca" | "corrplot" | "super-corrplot"
        | "correlation-matrix" => crate::analysis::run(op, &v, out),
        "sankey-plot" | "set-overlap" | "manhattan-plot" | "genome-dotplot" | "pdf-words" => {
            crate::visual::run(op, &v, out)
        }
        "genome-summary" | "fasta-summary" | "protein-summary" | "sequence-clean"
        | "bed-extract" | "gene-windows" | "interval-annotate" | "repeat-mask"
        | "interval-genes" | "intron-gxf" | "annotation-diff" | "wgdi-export" | "split-records" => {
            crate::files::run(op, &v, out)
        }
        "qr-code" => qr(&v, out),
        "random-select" => random(&v, out),
        "cytoscape-export" => network(&v, out),
        "newick-tips" => crate::tree::run(op, &v, out),
        "bubble-filter" | "barplot" | "go-bubble" | "batch-bubble" => {
            crate::charts::run(op, &v, out)
        }
        "sequence-sort" | "fasta-sort-length" | "fasta-revcomp" | "fastq-to-fasta" => {
            crate::records::run(op, &v, out)
        }
        _ => Err("Unknown Rust utility".into()),
    }
}
