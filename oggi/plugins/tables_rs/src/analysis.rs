use crate::{
    suite::{archive, field},
    tsv, Result,
};
use nalgebra::DMatrix;
use serde_json::Value;
use statrs::distribution::{ContinuousCDF, StudentsT};
use std::{collections::HashSet, fmt::Write as _, io::Write};

pub fn xml(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}
pub fn svg(title: &str, w: usize, h: usize) -> String {
    format!(
        r##"<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><title>{}</title><rect width="100%" height="100%" fill="white"/><g font-family="Arial, PingFang SC, sans-serif" font-size="13" fill="#193744"><rect x="24" y="20" width="5" height="26" fill="#008577"/><text x="44" y="40" font-size="21" font-weight="bold">{}</text>"##,
        xml(title),
        xml(title)
    )
}
pub fn finish(mut s: String) -> Vec<u8> {
    s.push_str("</g></svg>");
    s.into_bytes()
}
pub fn num(x: &str) -> Result<f64> {
    let n: f64 = x.trim().parse()?;
    if !n.is_finite() {
        return Err("Expected a finite number".into());
    }
    Ok(n)
}
pub fn writer() -> csv::Writer<Vec<u8>> {
    csv::WriterBuilder::new()
        .delimiter(b'\t')
        .from_writer(vec![])
}
type Grid = Vec<Vec<f64>>;
struct Table {
    ids: Vec<String>,
    names: Vec<String>,
    rows: Grid,
}
fn read(path: &str) -> Result<Table> {
    let mut r = tsv(path)?;
    let names: Vec<String> = r.headers()?.iter().skip(1).map(String::from).collect();
    if names.is_empty()
        || names.iter().any(|x| x.trim().is_empty())
        || names.iter().collect::<HashSet<_>>().len() != names.len()
    {
        return Err("Need distinct named numeric columns".into());
    }
    let mut ids = Vec::new();
    let mut rows = Vec::new();
    let mut seen = HashSet::new();
    for row in r.records() {
        let row = row?;
        if row[0].trim().is_empty() || !seen.insert(row[0].to_owned()) {
            return Err("Missing or repeated row ID".into());
        }
        ids.push(row[0].to_owned());
        rows.push(row.iter().skip(1).map(num).collect::<Result<_>>()?);
    }
    if rows.is_empty() {
        return Err("No numeric rows".into());
    }
    Ok(Table { ids, names, rows })
}
fn matrix(names: &[String], a: &Grid) -> Result<Vec<u8>> {
    let mut w = writer();
    w.write_record(std::iter::once("id").chain(names.iter().map(String::as_str)))?;
    for (id, row) in names.iter().zip(a) {
        w.write_record(std::iter::once(id.clone()).chain(row.iter().map(|x| x.to_string())))?
    }
    Ok(w.into_inner()?)
}
fn heat(
    spearman: bool,
    bh: bool,
    names: &[String],
    a: &Grid,
    p: Option<&Grid>,
    distance: bool,
) -> Result<Vec<u8>> {
    let n = names.len();
    let side = if n < 25 { 62 } else { 25 };
    let pad = 180;
    let mut fig = svg(
        if distance {
            "Euclidean distance"
        } else {
            if spearman {
                "Spearman correlation"
            } else {
                "Pearson correlation"
            }
        },
        pad + n * side + 70,
        pad + n * side + 85,
    );
    let scale = if distance {
        a.iter()
            .flatten()
            .copied()
            .fold(0., f64::max)
            .max(f64::MIN_POSITIVE)
    } else {
        1.
    };
    for (i, name) in names.iter().enumerate() {
        let center = pad + i * side + side / 2;
        let short = xml(&name.chars().take(17).collect::<String>());
        write!(
            fig,
            r#"<text x="165" y="{}" text-anchor="end">{short}</text><text transform="translate({center},165) rotate(-60)">{short}</text>"#,
            center + 4
        )?;
        for (j, v) in a[i].iter().enumerate() {
            let q = (v.abs() / scale).min(1.);
            let (r, g, b) = if *v >= 0. {
                (9., 111., 112.)
            } else {
                (180., 66., 44.)
            };
            let mix = |c: f64| (248. - (248. - c) * q) as u8;
            let x = pad + j * side;
            let y = pad + i * side;
            let tag = if let Some(ps) = p {
                if i == j {
                    ""
                } else if ps[i][j] < 0.001 {
                    "***"
                } else if ps[i][j] < 0.01 {
                    "**"
                } else if ps[i][j] < 0.05 {
                    "*"
                } else {
                    ""
                }
            } else {
                ""
            };
            write!(
                fig,
                r#"<g><title>{} × {} = {v}</title><rect x="{x}" y="{y}" width="{}" height="{}" rx="3" fill="rgb({},{},{})"/>"#,
                xml(name),
                xml(&names[j]),
                side - 1,
                side - 1,
                mix(r),
                mix(g),
                mix(b)
            )?;
            if n < 25 {
                write!(
                    fig,
                    r##"<text x="{}" y="{}" font-size="11" text-anchor="middle" fill="{}">{v:.2}</text><text x="{}" y="{}" text-anchor="middle" fill="{}">{tag}</text>"##,
                    x + side / 2,
                    center + 3,
                    if q > 0.6 { "white" } else { "#122e39" },
                    x + side / 2,
                    center + 19,
                    if q > 0.6 { "white" } else { "#122e39" }
                )?
            }
            fig.push_str("</g>");
        }
    }
    let statistic = if spearman { "ρ" } else { "r" };
    let legend = if distance {
        format!("0 to {scale:.4} · darker = farther")
    } else if bh {
        format!("{statistic}: −1 to 1 · * p &lt; .05   ** .01   *** .001 · BH adjusted")
    } else if p.is_some() {
        format!("{statistic}: −1 to 1 · * p &lt; .05   ** .01   *** .001 · unadjusted")
    } else {
        format!("{statistic}: −1 to 1 · red negative / teal positive")
    };
    write!(
        fig,
        r#"<text x="24" y="{}">{legend}</text>"#,
        pad + n * side + 42
    )?;
    Ok(finish(fig))
}
// Assign the mean of the one-based ranks to each group of tied observations.
fn midranks(row: &mut [f64]) {
    let mut order: Vec<_> = (0..row.len()).collect();
    order.sort_by(|&i, &j| row[i].total_cmp(&row[j]));
    let mut start = 0;
    while start < order.len() {
        let mut end = start + 1;
        while end < order.len() && row[order[end]] == row[order[start]] {
            end += 1;
        }
        for &i in &order[start..end] {
            row[i] = (start + 1 + end) as f64 / 2.;
        }
        start = end;
    }
}
fn pairwise(spearman: bool, bh: bool, op: &str, t: Table, out: &mut impl Write) -> Result<()> {
    let dist = op == "sample-distance";
    let n = t.rows.len();
    let m = t.names.len();
    if n < 2 || (!dist && m < 3) {
        return Err("Need two rows and at least three observations for correlation".into());
    }
    let mut x = t.rows;
    if !dist {
        for (i, row) in x.iter_mut().enumerate() {
            if spearman {
                midranks(row);
            }
            let mean = row.iter().sum::<f64>() / m as f64;
            let norm = row.iter().map(|u| (u - mean).powi(2)).sum::<f64>().sqrt();
            if !norm.is_finite() || norm == 0. {
                return Err(format!("Constant or invalid row: {}", t.ids[i]).into());
            }
            for u in row {
                *u = (*u - mean) / norm
            }
        }
    }
    let mut a = vec![vec![0.; n]; n];
    let mut p = if dist { vec![] } else { a.clone() };
    let df = m.saturating_sub(2).max(1) as f64;
    let law = StudentsT::new(0., 1., df)?;
    for i in 0..n {
        for j in i..n {
            let pairs = x[i].iter().zip(&x[j]);
            let v = if dist {
                pairs.map(|(u, v)| (u - v).powi(2)).sum::<f64>().sqrt()
            } else if i == j {
                1.
            } else {
                pairs.map(|(u, v)| u * v).sum::<f64>().clamp(-1., 1.)
            };
            if !v.is_finite() {
                return Err("Numeric overflow".into());
            }
            a[i][j] = v;
            a[j][i] = v;
            if !dist {
                let prob = if v.abs() == 1. {
                    0.
                } else {
                    2. * law.sf(v.abs() * (df / (1. - v * v)).sqrt())
                };
                p[i][j] = prob;
                p[j][i] = prob;
            }
        }
    }
    let mut files = vec![(
        if dist {
            "distance.tsv"
        } else {
            "correlation.tsv"
        }
        .into(),
        matrix(&t.ids, &a)?,
    )];
    if !dist {
        files.push(("pvalues.tsv".into(), matrix(&t.ids, &p)?))
    }
    if bh {
        let mut pairs: Vec<_> = (0..n)
            .flat_map(|i| (i + 1..n).map(move |j| (i, j)))
            .collect();
        pairs.sort_by(|&(i, j), &(k, l)| p[i][j].total_cmp(&p[k][l]));
        let mut bound = 1f64;
        for (rank, &(i, j)) in pairs.iter().enumerate().rev() {
            bound = bound.min(p[i][j] * pairs.len() as f64 / (rank + 1) as f64);
            p[i][j] = bound;
            p[j][i] = bound;
        }
        files.push(("adjusted.tsv".into(), matrix(&t.ids, &p)?));
    }
    if op != "correlation-matrix" {
        files.push((
            "heatmap.svg".into(),
            heat(
                spearman,
                bh,
                &t.ids,
                &a,
                if op == "super-corrplot" {
                    Some(&p)
                } else {
                    None
                },
                dist,
            )?,
        ))
    }
    if op == "super-corrplot" {
        let mut w = writer();
        w.write_record([
            "left",
            "right",
            if spearman { "rho" } else { "r" },
            if bh { "p_bh" } else { "p" },
        ])?;
        for i in 0..n {
            for j in i + 1..n {
                w.write_record([
                    &t.ids[i],
                    &t.ids[j],
                    &a[i][j].to_string(),
                    &p[i][j].to_string(),
                ])?
            }
        }
        files.push(("pairs.tsv".into(), w.into_inner()?))
    }
    archive(files, out)
}
fn score_plot(ids: &[String], scores: &DMatrix<f64>, fractions: [f64; 2]) -> Vec<u8> {
    // Both axes use the same scale so distances and angles remain comparable.
    let extent = scores.columns(0, 2).amax();
    let mut s = svg("PCA  /  Sample scores", 780, 550);
    for tick in -2..=2 {
        let offset = f64::from(tick) * 98.;
        let x = 380. + offset;
        let y = 280. - offset;
        let value = extent * (f64::from(tick) / 2.);
        let color = if tick == 0 { "#789399" } else { "#dfe8e9" };
        write!(s, r#"<path d="M{x},72V488 M172,{y}H588" stroke="{color}" fill="none"/><text x="{x}" y="507" text-anchor="middle">{value:.3e}</text><text x="155" y="{}" text-anchor="end">{value:.3e}</text>"#,y+4.).unwrap();
    }
    write!(s, r#"<text x="380" y="536" text-anchor="middle">PC1 ({:.1}%)</text><text transform="translate(42 280) rotate(-90)" text-anchor="middle">PC2 ({:.1}%)</text>"#, fractions[0]*100., fractions[1]*100.).unwrap();
    let mut labels = Vec::<(f64, f64, f64)>::new();
    for (i, id) in ids.iter().enumerate() {
        let (a, b) = (scores[(i, 0)], scores[(i, 1)]);
        let x = 380. + a / extent * 196.;
        let y = 280. - b / extent * 196.;
        let text = xml(id);
        write!(s, r##"<circle cx="{x}" cy="{y}" r="4.5" fill="#00796e" fill-opacity=".78" stroke="white"><title>{text} · PC1 {a:.5} · PC2 {b:.5}</title></circle>"##).unwrap();
        let width = id.chars().count() as f64 * 14.;
        if ids.len() <= 60
            && width <= 168.
            && labels.iter().all(|&(left, top, right)| {
                (y - top).abs() >= 17. || x > right || x + width + 12. < left
            })
        {
            write!(s, r#"<text x="{}" y="{}">{text}</text>"#, x + 8., y + 4.).unwrap();
            labels.push((x, y, x + width + 12.));
        }
    }
    finish(s)
}

fn pca(t: Table, standardize: bool, report: bool, out: &mut impl Write) -> Result<()> {
    let n = t.rows.len();
    let m = t.names.len();
    if n < 2 || m < 2 {
        return Err("PCA needs at least 2 rows and columns".into());
    }
    let mut x = DMatrix::from_fn(n, m, |i, j| t.rows[i][j]);
    let mut preprocessing = writer();
    preprocessing.write_record(["variable", "mean", "scale"])?;
    for (name, mut col) in t.names.iter().zip(x.column_iter_mut()) {
        // Repeated decimal values can leave a nonzero rounding residual after summing.
        let constant = col.iter().all(|&v| v == col[0]);
        let mean = if constant {
            col[0]
        } else {
            col.sum() / n as f64
        };
        let mut scale = 1.;
        col.add_scalar_mut(-mean);
        if standardize {
            let sd = col.norm() / ((n - 1) as f64).sqrt();
            if sd == 0. {
                return Err("Cannot standardize a constant column".into());
            }
            if !sd.is_finite() {
                return Err("Non-finite sample SD".into());
            }
            scale = sd;
            col /= sd;
        }
        if report {
            preprocessing.serialize((name, mean, scale))?;
        }
    }
    if !x.iter().all(|u| u.is_finite()) {
        return Err("Non-finite centered data".into());
    }
    let svd = x
        .try_svd(true, true, 1e-12, 10000)
        .ok_or("SVD did not converge")?;
    let (u, vt, d) = (svd.u.unwrap(), svd.v_t.unwrap(), svd.singular_values);
    let total = d.norm_squared();
    if total == 0. || !total.is_finite() {
        return Err("No usable variance".into());
    }
    let mut files = vec![];
    let mut var = writer();
    var.write_record(["component", "variance", "fraction"])?;
    for (i, s) in d.iter().enumerate() {
        var.write_record([
            format!("PC{}", i + 1),
            (s * s / (n - 1) as f64).to_string(),
            (s * s / total).to_string(),
        ])?
    }
    files.push(("variance.tsv".into(), var.into_inner()?));
    let scores = u * DMatrix::from_diagonal(&d);
    if report {
        files.push(("preprocessing.tsv".into(), preprocessing.into_inner()?));
        files.push((
            "scores.svg".into(),
            score_plot(
                &t.ids,
                &scores,
                [d[0].powi(2) / total, d[1].powi(2) / total],
            ),
        ));
    }
    for (file, ids, mat) in [
        ("scores.tsv", t.ids, scores),
        ("loadings.tsv", t.names, vt.transpose()),
    ] {
        let mut w = writer();
        w.write_record(
            std::iter::once("id".to_owned()).chain((1..=d.len()).map(|i| format!("PC{i}"))),
        )?;
        for (i, id) in ids.into_iter().enumerate() {
            w.write_record(std::iter::once(id).chain(mat.row(i).iter().map(|v| v.to_string())))?
        }
        files.push((file.into(), w.into_inner()?));
    }
    archive(files, out)
}
fn pan(v: &Value, t: Table, out: &mut impl Write) -> Result<()> {
    let n = t.names.len();
    let mut freq = vec![0u64; n + 1];
    for row in &t.rows {
        if row.iter().any(|x| *x < 0.) {
            return Err("Negative count".into());
        }
        freq[row.iter().copied().filter(|x| *x > 0.).count()] += 1;
    }
    let mut w = writer();
    w.write_record(["samples", "pan", "core", "dispensable"])?;
    let mut prob = vec![1.; n + 1];
    for k in 0..n {
        let (mut pan, mut core) = (0., 0.);
        for (r, q) in prob.iter_mut().enumerate() {
            *q *= r.saturating_sub(k) as f64 / (n - k) as f64;
        }
        for (r, f) in freq.iter().enumerate() {
            pan += *f as f64 * (1. - prob[n - r]);
            core += *f as f64 * prob[r];
        }
        w.write_record([
            (k + 1).to_string(),
            pan.to_string(),
            core.to_string(),
            (pan - core).to_string(),
        ])?;
    }
    let expected = w.into_inner()?;
    let repeats = v["repeats"].as_u64().unwrap_or(0) as usize;
    if repeats == 0 {
        out.write_all(&expected)?;
        return Ok(());
    }
    if repeats.saturating_mul(n).saturating_mul(t.rows.len()) > 100_000_000
        || repeats.saturating_mul(n) > 1_000_000
    {
        return Err("Too many sample permutations".into());
    }
    use rand::{seq::SliceRandom, SeedableRng};
    let mut rng = rand::rngs::StdRng::seed_from_u64(field(v, "seed")?.parse()?);
    let mut draws = writer();
    draws.write_record(["repeat", "samples", "pan", "core", "dispensable"])?;
    let mut order: Vec<_> = (0..n).collect();
    for rep in 1..=repeats {
        order.shuffle(&mut rng);
        let mut seen = vec![0usize; t.rows.len()];
        for (i, &col) in order.iter().enumerate() {
            let mut union = 0;
            let mut core = 0;
            for (count, row) in seen.iter_mut().zip(&t.rows) {
                *count += usize::from(row[col] > 0.);
                union += usize::from(*count > 0);
                core += usize::from(*count == i + 1);
            }
            draws.write_record([rep, i + 1, union, core, union - core].map(|x| x.to_string()))?;
        }
    }
    let mut fig = svg("Expected counts by sample size", 900, 540);
    let mut paths = [String::new(), String::new(), String::new()];
    let mut r = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(expected.as_slice());
    for (i, row) in r.records().enumerate() {
        let row = row?;
        let x = 80. + 750. * i as f64 / n.saturating_sub(1).max(1) as f64;
        if i == 0 || i == n - 1 || i.is_multiple_of(n.div_ceil(10)) {
            write!(
                fig,
                r#"<text x="{x}" y="478" text-anchor="middle">{}</text>"#,
                i + 1
            )?
        }
        for (j, path) in paths.iter_mut().enumerate() {
            let y = 450. - 340. * num(&row[j + 1])? / t.rows.len() as f64;
            write!(path, "{x},{y} ")?;
        }
    }
    for i in 0..=4 {
        let y = 450 - 85 * i;
        write!(
            fig,
            r##"<path d="M80 {y}H830" stroke="#dfe7e9"/><text x="66" y="{y}" text-anchor="end">{:.2}</text>"##,
            i as f64 * t.rows.len() as f64 / 4.
        )?;
    }
    for (j, (label, color)) in [
        ("Pan", "#007b78"),
        ("Core", "#6355bd"),
        ("Dispensable", "#b5532d"),
    ]
    .iter()
    .enumerate()
    {
        write!(
            fig,
            r#"<text x="{}" y="78" fill="{color}">{label}</text><polyline points="{}" fill="none" stroke="{color}" stroke-linecap="round" stroke-width="3"/>"#,
            80 + j * 175,
            paths[j]
        )?;
    }
    fig.push_str(r#"<text x="450" y="515">Samples</text>"#);
    archive(
        vec![
            ("expected.tsv".into(), expected),
            ("draws.tsv".into(), draws.into_inner()?),
            ("trend.svg".into(), finish(fig)),
        ],
        out,
    )?;
    Ok(())
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let t = read(field(v, "input")?)?;
    match op {
        "matrix-pca" => pca(t, v["standardize"] == true, v["pca-report"] == true, out),
        "pan-core-table" => pan(v, t, out),
        _ => pairwise(
            op == "super-corrplot" && v["method"] == "spearman",
            v["bh"] == true,
            op,
            t,
            out,
        ),
    }
}

pub fn summary(config: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(config, "input")?;
    let lower = path.to_ascii_lowercase();
    let sheet = config["sheet"].as_str().unwrap_or("");
    let first = config["header-row"].as_u64().unwrap_or(1);
    if !(1..=1_048_576).contains(&first) {
        return Err("Header row must be between 1 and 1048576".into());
    }
    let source: Box<dyn std::io::Read> = if lower.ends_with(".xlsx") {
        let mut bytes = Vec::new();
        crate::excel(path, sheet, &mut bytes)?;
        Box::new(std::io::Cursor::new(bytes))
    } else {
        if !sheet.is_empty() {
            return Err("Sheet selection requires XLSX".into());
        }
        crate::input(path)?
    };
    let sep = if lower.trim_end_matches(".gz").ends_with(".csv") {
        b','
    } else {
        b'\t'
    };
    // Export metadata may have a different width from the data table.
    let mut input = csv::ReaderBuilder::new()
        .has_headers(false)
        .flexible(true)
        .delimiter(sep)
        .from_reader(source);
    let mut rows = input.records();
    let header = rows
        .nth(first as usize - 1)
        .ok_or("Header row not found")??;
    let h = &header;
    let g = crate::columns(h, field(config, "group-col")?)?;
    let wide = config["wide-cols"].as_str().unwrap_or("").trim();
    let mut measures = Vec::new();
    let mut used = HashSet::from([g]);
    if wide.is_empty() {
        let m = crate::columns(h, field(config, "metric-col")?)?;
        let v = crate::columns(h, field(config, "value-col")?)?;
        if !used.insert(m) || !used.insert(v) {
            return Err("Choose three distinct columns".into());
        }
        measures.push((Some(m), v));
    } else {
        for key in wide.split('|').map(str::trim) {
            let v = crate::columns(h, key)?;
            if !used.insert(v) {
                return Err("Duplicate or overlapping wide columns".into());
            }
            measures.push((None, v));
        }
    }
    let marker = config["missing-label"].as_str().unwrap_or("").trim();
    if marker.parse::<f64>().is_ok() {
        return Err("Missing label must not be numeric".into());
    }
    let mut groups = std::collections::BTreeMap::new();
    for (idx, row) in rows.enumerate() {
        let row = row?;
        let line = first + idx as u64 + 1;
        if row.iter().all(|x| x.trim().is_empty()) {
            continue;
        }
        if row.len() != h.len() {
            return Err(format!("Unexpected column count in record {line}").into());
        }
        for &(metric, v) in &measures {
            let name = metric.map_or(&h[v], |m| &row[m]).trim();
            let key = (row[g].trim().to_string(), name.to_string());
            if key.0.is_empty() || name.is_empty() {
                return Err(format!("Missing group or metric in record {line}").into());
            }
            let (values, missing) = groups.entry(key).or_insert((Vec::new(), 0usize));
            let x = row[v].trim();
            if x.is_empty() || x == "NA" || x == marker {
                *missing += 1;
            } else {
                values.push(
                    num(x).map_err(|_| {
                        format!("Invalid number in record {line}, column {}", &h[v])
                    })?,
                );
            }
        }
    }
    if groups.is_empty() {
        return Err("No results".into());
    }
    let mut w = writer();
    w.write_record([
        "group",
        "metric",
        "n",
        "missing",
        "mean",
        "sample_sd",
        "median",
    ])?;
    for ((group, metric), (mut values, missing)) in groups {
        values.sort_by(f64::total_cmp);
        let n = values.len();
        let mut stats = ["NA".to_string(), "NA".into(), "NA".into()];
        if n > 0 {
            let mut mean = 0.;
            let mut ss = 0.;
            for (i, x) in values.iter().enumerate() {
                let delta = x - mean;
                mean += delta / (i + 1) as f64;
                ss += delta * (x - mean);
            }
            if !mean.is_finite() || !ss.is_finite() {
                return Err("Summary overflow".into());
            }
            stats[0] = mean.to_string();
            if n > 1 {
                stats[1] = (ss / (n - 1) as f64).sqrt().to_string()
            }
            stats[2] = values[n / 2].midpoint(values[(n - 1) / 2]).to_string();
        }
        let [mean, sd, median] = stats;
        w.write_record([
            group,
            metric,
            n.to_string(),
            missing.to_string(),
            mean,
            sd,
            median,
        ])?;
    }
    let bytes = w.into_inner()?;
    if config["interactive"] == true {
        let mut reader = csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .from_reader(bytes.as_slice());
        let columns = reader
            .headers()?
            .iter()
            .map(String::from)
            .collect::<Vec<_>>();
        let rows = reader
            .records()
            .map(|r| r.map(|row| row.iter().map(String::from).collect::<Vec<_>>()))
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let data = serde_json::json!({"columns":columns,"rows":rows});
        let body = format!(
            r#"<div id="data" data-json="{}"></div>"#,
            xml(&data.to_string())
        );
        out.write_all(&crate::local::page(
            "分组统计查询",
            &body,
            concat!(
                include_str!("local/explorer.js"),
                "\n",
                include_str!("local/grouped.js")
            ),
        ))?;
    } else {
        out.write_all(&bytes)?;
    }
    Ok(())
}

mod cells;
mod network;
mod selection;
pub fn overview(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let t = read(field(v, "input")?)?;
    if op == "cell-counts" {
        let mut w = writer();
        w.write_record(["cell", "total", "detected", "zero_fraction"])?;
        let mut metrics = Vec::new();
        for (i, name) in t.names.iter().enumerate() {
            let (mut sum, mut count) = (0u64, 0usize);
            for row in &t.rows {
                let x = row[i];
                if !(0.0..=9_007_199_254_740_991.).contains(&x) || x.fract() != 0. {
                    return Err("Counts must be nonnegative integers".into());
                }
                sum = sum.checked_add(x as u64).ok_or("Count overflow")?;
                count += usize::from(x > 0.);
            }
            metrics.push((sum, count));
            w.write_record([
                name,
                &sum.to_string(),
                &count.to_string(),
                &(1. - count as f64 / t.rows.len() as f64).to_string(),
            ])?;
        }
        if v["seurat"] == true {
            return cells::report(&t, v, &metrics, w.into_inner()?, out);
        }
        out.write_all(&w.into_inner()?)?;
    } else {
        if t.names.len() < 3 || t.ids.len() < 2 {
            return Err("Need two variables and three observations".into());
        }
        let mut t = t;
        for row in &mut t.rows {
            let mean = row.iter().sum::<f64>() / row.len() as f64;
            let norm = row.iter().map(|x| (x - mean).powi(2)).sum::<f64>().sqrt();
            if !norm.is_finite() || norm == 0. {
                return Err("Invalid or constant variable".into());
            }
            for x in row {
                *x = (*x - mean) / norm
            }
        }
        let power = v["power"]
            .as_i64()
            .filter(|x| (1..=100).contains(x))
            .ok_or("Invalid power")? as i32;
        let similarity = |i: usize, j: usize| {
            if i == j {
                return 1.;
            }
            let r = t.rows[i]
                .iter()
                .zip(&t.rows[j])
                .map(|(x, y)| x * y)
                .sum::<f64>()
                .clamp(-1., 1.);
            if v["signed"] == true {
                (1. + r) / 2.
            } else {
                r.abs()
            }
        };
        if v["modules"] == true {
            return network::report(&t, v, similarity, out);
        }
        let mut w = csv::WriterBuilder::new().delimiter(b'\t').from_writer(out);
        w.write_record(std::iter::once("id").chain(t.ids.iter().map(String::as_str)))?;
        for (i, id) in t.ids.iter().enumerate() {
            w.write_field(id)?;
            for j in 0..t.ids.len() {
                w.write_field(similarity(i, j).powi(power).to_string())?;
            }
            w.write_record(None::<&[u8]>)?;
        }
        w.flush()?;
    }
    Ok(())
}
