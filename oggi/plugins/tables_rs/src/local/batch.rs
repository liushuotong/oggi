use super::*;
use std::{fs, path::Path};

pub(super) fn run(
    v: &Value,
    path: &str,
    map: BTreeMap<String, String>,
    mut names: BTreeSet<String>,
    out: &mut impl Write,
) -> Result<()> {
    let mode = field(v, "batch")?;
    let engines: &[&str] = match mode {
        "DESeq2" => &["DESeq2"],
        "edgeR" => &["edgeR"],
        "both" => &["DESeq2", "edgeR"],
        _ => return Err("Unknown batch engine".into()),
    };
    let reference = field(v, "reference")?;
    if !names.remove(reference) || names.is_empty() {
        return Err("Expected reference plus comparison groups".into());
    }
    let groups: Vec<_> = std::iter::once(reference.to_owned()).chain(names).collect();
    let mut input = tsv(path)?;
    let h = input.headers()?.clone();
    if crate::columns(&h, "id")? != 0 || h.len() != map.len() + 1 {
        return Err("Expected id followed by every sample once".into());
    }
    let dir = Path::new(field(v, "scratch")?);
    let mut design = writer();
    design.write_record(["sample_key", "sample", "group_key", "group"])?;
    let mut d = writer();
    d.write_record(["sample", "condition"])?;
    let mut sizes = vec![0; groups.len()];
    let mut sums = vec![0u64; map.len()];
    for (i, name) in h.iter().skip(1).enumerate() {
        let group = map.get(name).ok_or("Unknown sample")?;
        let k = groups
            .iter()
            .position(|s| s == group)
            .ok_or("Unknown group")?;
        sizes[k] += 1;
        let key = format!("S{i}");
        d.serialize((&key, k + 1))?;
        design.serialize((key, name, k + 1, group))?;
    }
    if sizes.iter().any(|&n| n < 2) {
        return Err("Each group needs at least two samples".into());
    }
    let mut matrix = writer();
    matrix.write_record(
        std::iter::once("id".to_owned()).chain((0..map.len()).map(|i| format!("S{i}"))),
    )?;
    let mut ids = Vec::new();
    let mut seen = BTreeSet::new();
    for rec in input.records() {
        let rec = rec?;
        if rec[0].trim().is_empty() || !seen.insert(rec[0].to_owned()) {
            return Err("Missing or duplicate ID".into());
        }
        for (sum, x) in sums.iter_mut().zip(rec.iter().skip(1)) {
            let n = x.parse::<i32>()?;
            if n < 0 {
                return Err("Negative count".into());
            }
            *sum += n as u64;
        }
        let key = format!("R{}", ids.len());
        matrix.write_record(std::iter::once(key.as_str()).chain(rec.iter().skip(1)))?;
        ids.push(rec[0].to_owned());
    }
    if sums.contains(&0) {
        return Err("Empty table or zero-total sample".into());
    }
    fs::write(dir.join("matrix.tsv"), matrix.into_inner()?)?;
    fs::write(dir.join("groups.tsv"), d.into_inner()?)?;
    fs::write(dir.join("batch.R"), include_bytes!("batch.R"))?;
    let result = crate::r_runtime::run(v, "rscript", &["batch.R", mode])?;
    let mut files = vec![
        ("design.tsv".into(), design.into_inner()?),
        ("run.log".into(), result.stderr),
    ];
    let mut merged = writer();
    merged.write_record([
        "contrast",
        "id",
        "log2FoldChange",
        "padj",
        "engine",
        "comparison",
        "reference",
    ])?;
    for &engine in engines {
        let factor = format!("{engine}-factors.tsv");
        files.push((factor.clone(), fs::read(dir.join(factor))?));
        for (i, group) in groups.iter().enumerate().skip(1) {
            let name = format!("{engine}-{}.tsv", i + 1);
            let mut reader = tsv(dir.join(&name).to_str().ok_or("Invalid path")?)?;
            let header = reader.headers()?.clone();
            let (fc, p) = if engine == "edgeR" {
                ("logFC", "FDR")
            } else {
                ("log2FoldChange", "padj")
            };
            let fc = crate::columns(&header, fc)?;
            let p = crate::columns(&header, p)?;
            if header.get(0) != Some("key") {
                return Err("Missing row keys".into());
            }
            let mut full = writer();
            full.write_record(std::iter::once("id").chain(header.iter().skip(1)))?;
            let label = format!("{engine} · {group} vs {reference}");
            let mut n = 0;
            for rec in reader.records() {
                let rec = rec?;
                if n >= ids.len() || rec[0] != format!("R{n}") {
                    return Err("Unexpected model row order".into());
                }
                full.write_record(std::iter::once(ids[n].as_str()).chain(rec.iter().skip(1)))?;
                merged.write_record([
                    label.as_str(),
                    &ids[n],
                    &rec[fc],
                    &rec[p],
                    engine,
                    group,
                    reference,
                ])?;
                n += 1;
            }
            if n != ids.len() {
                return Err("Incomplete model output".into());
            }
            files.push((name, full.into_inner()?));
        }
    }
    let bytes = merged.into_inner()?;
    let merged_path = dir.join("results.tsv");
    fs::write(&merged_path, &bytes)?;
    let mut report = Vec::new();
    super::reports::contrasts(
        merged_path.to_str().ok_or("Invalid path")?,
        &serde_json::json!({"max-p":0.05,"effect":1.0,"interactive":true}),
        false,
        &mut report,
    )?;
    files.push(("results.tsv".into(), bytes));
    files.push(("index.html".into(), report));
    files.push(("versions.tsv".into(), fs::read(dir.join("versions.tsv"))?));
    crate::r_runtime::finish(v, files, out)
}
