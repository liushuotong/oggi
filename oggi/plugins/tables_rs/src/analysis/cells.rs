use super::{writer, xml, Result, Table, Value, Write};
use crate::suite::field;
use std::{
    collections::{BTreeMap, HashSet},
    fs,
    path::Path,
};

pub(super) fn report(
    t: &Table,
    v: &Value,
    metrics: &[(u64, usize)],
    qc: Vec<u8>,
    out: &mut impl Write,
) -> Result<()> {
    let min = v["min-features"].as_u64().ok_or("Missing minimum")? as usize;
    let pcs = v["pcs"].as_u64().ok_or("Missing PC count")? as usize;
    let res = v["resolution"].as_f64().ok_or("Missing resolution")?;
    let dir = Path::new(field(v, "scratch")?);
    let keep: Vec<_> = metrics
        .iter()
        .enumerate()
        .filter_map(|(i, m)| (m.1 >= min).then_some(i))
        .collect();
    if keep.len() < 20 || keep.len() <= pcs || t.ids.len() < 50 || t.ids.len() <= pcs {
        return Err(
            "Seurat report needs at least 20 retained columns and 50 rows, both greater than PCs"
                .into(),
        );
    }
    if keep.len().saturating_mul(t.ids.len()) > 20_000_000 {
        return Err("Dense Seurat report exceeds 20 million retained entries".into());
    }
    // Pass only surrogate keys and validated numeric data to R.
    let mut input = csv::WriterBuilder::new()
        .delimiter(b'\t')
        .from_path(dir.join("input.tsv"))?;
    input.write_record(std::iter::once("id".into()).chain(keep.iter().map(|i| format!("C{i}"))))?;
    for (i, row) in t.rows.iter().enumerate() {
        input.write_record(
            std::iter::once(format!("F{i}")).chain(keep.iter().map(|&j| row[j].to_string())),
        )?;
    }
    input.flush()?;
    drop(input);
    fs::write(dir.join("cells.R"), include_bytes!("../local/cells.R"))?;
    crate::r_runtime::run(
        v,
        "rscript",
        &["cells.R", &pcs.to_string(), &res.to_string()],
    )?;
    let mut r = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_path(dir.join("points.tsv"))?;
    let mut points = writer();
    points.write_record(
        ["cell", "cluster", "UMAP_1", "UMAP_2"]
            .into_iter()
            .map(String::from)
            .chain((1..=pcs).map(|k| format!("PC_{k}"))),
    )?;
    let mut counts = BTreeMap::new();
    let mut data = vec![];
    for (idx, record) in r.records().enumerate() {
        let record = record?;
        let &i = keep.get(idx).ok_or("Unexpected Seurat row")?;
        if record.len() != 4 + pcs || record[0] != format!("C{i}") {
            return Err("Seurat ID or component mismatch".into());
        }
        let cluster = record[1].parse::<usize>()?;
        *counts.entry(cluster).or_insert(0usize) += 1;
        let values = record
            .iter()
            .skip(2)
            .map(super::num)
            .collect::<Result<Vec<_>>>()?;
        data.push(serde_json::json!([
            t.names[i],
            cluster,
            metrics[i].0.to_string(),
            metrics[i].1,
            values[0],
            values[1],
            values[2],
            values[3]
        ]));
        points.write_record(std::iter::once(t.names[i].as_str()).chain(record.iter().skip(1)))?;
    }
    if data.len() != keep.len() {
        return Err("Missing cells in Seurat result".into());
    }
    let mut features = writer();
    features.write_record(["rank", "feature"])?;
    let mut seen = HashSet::new();
    for (rank, key) in fs::read_to_string(dir.join("features.txt"))?
        .lines()
        .enumerate()
    {
        let i = key
            .strip_prefix('F')
            .ok_or("Invalid Seurat feature key")?
            .parse::<usize>()?;
        if !seen.insert(i) || i >= t.ids.len() {
            return Err("Unknown or duplicate feature".into());
        }
        features.write_record([&(rank + 1).to_string(), &t.ids[i]])?;
    }
    if seen.len() <= pcs {
        return Err("Too few variable features".into());
    }
    let mut sizes = writer();
    sizes.write_record(["cluster", "cells"])?;
    for (key, count) in &counts {
        sizes.serialize((key, count))?;
    }
    let mut settings = writer();
    settings.write_record([
        "input_cells",
        "retained",
        "min_features",
        "pcs",
        "resolution",
        "seed",
    ])?;
    settings.serialize((metrics.len(), keep.len(), min, pcs, res, 41))?;
    let json = serde_json::json!({"rows":data});
    let body = format!(
        r#"<p>保留 {} / {} 列 · {} 个分组 · {} 个主成分 · 分辨率 {res}</p><div id="data" data-json="{}"></div>"#,
        keep.len(),
        metrics.len(),
        counts.len(),
        pcs,
        xml(&json.to_string())
    );
    let page = crate::local::page(
        "Seurat · 计数矩阵浏览",
        &body,
        concat!(
            include_str!("../local/explorer.js"),
            "\n",
            include_str!("../local/cells.js")
        ),
    );
    crate::r_runtime::finish(
        v,
        vec![
            ("qc.tsv".into(), qc),
            ("coordinates.tsv".into(), points.into_inner()?),
            ("clusters.tsv".into(), sizes.into_inner()?),
            ("features.tsv".into(), features.into_inner()?),
            ("settings.tsv".into(), settings.into_inner()?),
            ("versions.tsv".into(), fs::read(dir.join("versions.tsv"))?),
            ("index.html".into(), page),
        ],
        out,
    )
}
