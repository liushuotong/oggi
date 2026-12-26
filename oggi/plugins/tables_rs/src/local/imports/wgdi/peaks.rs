// WGDI 0.75 ks_peaks: separate Scott bandwidths divided by three.
// Unlike the dot plot, the pooled series keeps multiplicity and out-of-view samples.
use super::*;
const N: usize = 500;
pub(super) fn density(samples: &[f64], grid: &[f64]) -> Result<Option<(f64, Vec<f64>)>> {
    if samples.len() < 2 || samples.iter().all(|x| *x == samples[0]) {
        return Ok(None);
    }
    let n = samples.len() as f64;
    let mean = samples.iter().sum::<f64>() / n;
    let variance = samples.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / (n - 1.);
    let h = variance.sqrt() * n.powf(-0.2) / 3.;
    if !h.is_finite() || h <= 0. || !(1. / h).is_finite() {
        return Err("Unrepresentable Ks bandwidth".into());
    }
    let mut y = Vec::with_capacity(grid.len());
    for x in grid {
        let sum = samples
            .iter()
            .map(|t| (-0.5 * ((x - t) / h).powi(2)).exp())
            .sum::<f64>();
        y.push(sum / n / h / std::f64::consts::TAU.sqrt());
    }
    Ok(Some((h, y)))
}
pub(super) fn report(v: &Value, source: impl std::io::Read) -> Result<Vec<(String, Vec<u8>)>> {
    let f = |k: &str| v[k].as_f64().ok_or_else(|| format!("Missing {k}"));
    let u = |k: &str| v[k].as_u64().ok_or_else(|| format!("Missing {k}"));
    let (lo, hi) = (f("peak-start")?, f("peak-end")?);
    if !(0. <= lo && lo < hi && hi <= 1e6) {
        return Err("Invalid Ks density axis".into());
    }
    let length = u("peak-length")?;
    let p = f("max-p")?;
    let homo = f("homo-low")?..=f("homo-high")?;
    let ks = f("ks-low")?..=f("ks-high")?;
    let mut csv = csv::ReaderBuilder::new()
        .trim(csv::Trim::All)
        .from_reader(source);
    let header = csv.headers()?.clone();
    if header.iter().collect::<BTreeSet<_>>().len() != header.len() {
        return Err("Duplicate blockinfo columns".into());
    }
    let col = |key: &str| crate::columns(&header, key);
    let (len, pv, h, m, k) = (
        col("length")?,
        col("pvalue")?,
        col(&format!("homo{}", u("homo-index")?))?,
        col("ks_median")?,
        col("ks")?,
    );
    let tandem = if v["exclude-tandem"] == true {
        Some((
            col("chr1")?,
            col("chr2")?,
            col("start1")?,
            col("start2")?,
            col("end1")?,
            col("end2")?,
            u("tandem-distance")?,
        ))
    } else {
        None
    };
    let mut selected = csv::Writer::from_writer(Vec::new());
    selected.write_record(&header)?;
    let mut audit = writer();
    audit.write_record(["record", "status", "median", "valid_pairs", "pair_mean"])?;
    let mut samples: [Vec<f64>; 3] = Default::default();
    let mut bytes = 0;
    for (i, row) in csv.records().enumerate() {
        let row = row?;
        bytes += row.as_slice().len();
        if bytes > 128 << 20 || i >= 250000 {
            return Err("Ks density block table exceeds limit".into());
        }
        let median = num(&row[m])?;
        let near = if let Some((a, b, s1, s2, e1, e2, d)) = tandem {
            let pos = |j: usize| row[j].parse::<u64>();
            row[a] == row[b]
                && (pos(s1)?.abs_diff(pos(s2)?) <= d || pos(e1)?.abs_diff(pos(e2)?) <= d)
        } else {
            false
        };
        let state = if row[len].parse::<u64>()? <= length {
            "length"
        } else if num(&row[pv])? >= p {
            "pvalue"
        } else if near {
            "tandem"
        } else if !homo.contains(&num(&row[h])?) {
            "homology"
        } else if !ks.contains(&median) {
            "median"
        } else {
            "selected"
        };
        let mut count = 0;
        let mut avg = None;
        if state == "selected" {
            selected.write_record(&row)?;
            samples[0].push(median);
            let mut sum = 0.;
            for token in row[k].strip_prefix('_').unwrap_or(&row[k]).split('_') {
                let value = num(token)?;
                if value >= 0. {
                    if samples[2].len() >= 1_000_000 {
                        return Err("Ks density exceeds one million valid pairs".into());
                    }
                    samples[2].push(value);
                    sum += value;
                    count += 1;
                }
            }
            if count > 0 {
                let mean = sum / count as f64;
                if !mean.is_finite() {
                    return Err("Invalid Ks mean".into());
                }
                samples[1].push(mean);
                avg = Some(mean);
            }
        }
        audit.serialize((i + 1, state, median, count, avg))?;
    }
    let grid: Vec<_> = (0..N)
        .map(|i| {
            if i == N - 1 {
                hi
            } else {
                lo + (hi - lo) * i as f64 / (N - 1) as f64
            }
        })
        .collect();
    let mut stats = writer();
    stats.write_record([
        "series",
        "samples",
        "status",
        "bandwidth",
        "grid_max_ks",
        "grid_max_density",
    ])?;
    let labels = ["block_median", "block_average", "all_pairs"];
    let mut curves = vec![];
    let mut max = 0f64;
    for (label, values) in labels.iter().zip(&samples) {
        let curve = density(values, &grid)?;
        if let Some((width, ys)) = &curve {
            let idx = (1..N).fold(0, |best, i| if ys[i] > ys[best] { i } else { best });
            max = max.max(ys[idx]);
            let peak = (ys[idx] > 0.).then_some(grid[idx]);
            stats.serialize((
                label,
                values.len(),
                if peak.is_some() { "ok" } else { "outside_grid" },
                width,
                peak,
                ys[idx],
            ))?;
        } else {
            stats.serialize((
                label,
                values.len(),
                if values.len() < 2 {
                    "insufficient"
                } else {
                    "constant"
                },
                "",
                "",
                "",
            ))?;
        }
        curves.push(curve);
    }
    let mut data = writer();
    data.write_record(["ks", labels[0], labels[1], labels[2]])?;
    for (i, x) in grid.iter().enumerate() {
        let at = |j: usize| curves[j].as_ref().map(|(_, y)| y[i]);
        data.serialize((x, at(0), at(1), at(2)))?;
    }
    let mut fig = svg("WGDI · Ks density", 940, 596);
    fig.push_str(r##"<rect x="94" y="112" width="794" height="410" fill="#f5f8fa"/><text x="95" y="100" font-size="13">Density</text><text x="491" y="576" text-anchor="middle">Ks</text>"##);
    for i in 0..=5 {
        let t = i as f64 / 5.;
        let x = 94. + 794. * t;
        let y = 522. - 410. * t;
        write!(
            fig,
            r##"<path d="M94 {y}h794" stroke="#d9e3eb"/><text x="85" y="{}" text-anchor="end" font-size="12">{:.4}</text><text x="{x}" y="545" text-anchor="middle" font-size="13">{:.3}</text>"##,
            y + 4.,
            t * max,
            lo + (hi - lo) * t
        )?;
    }
    for (j, color) in ["#bd3c47", "#233648", "#1266c4"].iter().enumerate() {
        let x = 95 + 268 * j;
        let label = ["Block median", "Block average", "All pairs"][j];
        let note = if curves[j].is_none() {
            " · no fit"
        } else {
            ""
        };
        write!(
            fig,
            r#"<path d="M{x} 65h25" stroke="{color}" stroke-width="3"/><text x="{}" y="70" font-size="14">{label} · {}{note}</text>"#,
            x + 33,
            samples[j].len()
        )?;
        if let Some((_, ys)) = &curves[j] {
            write!(
                fig,
                r#"<polyline fill="none" stroke="{color}" stroke-width="2.3" points=""#
            )?;
            for (i, y) in ys.iter().enumerate() {
                write!(
                    fig,
                    "{:.3},{:.3} ",
                    94. + 794. * i as f64 / (N - 1) as f64,
                    522. - if max > 0. { 410. * (y / max) } else { 0. }
                )?;
            }
            fig.push_str("\"/>");
        }
    }
    if max == 0. {
        fig.push_str(r#"<text x="491" y="320" text-anchor="middle">No density on this grid · see peak-summary.tsv</text>"#);
    }
    Ok(vec![
        ("peak-blocks.csv".into(), selected.into_inner()?),
        ("peak-filter.tsv".into(), audit.into_inner()?),
        ("peak-summary.tsv".into(), stats.into_inner()?),
        ("ks-density.tsv".into(), data.into_inner()?),
        ("ks-density.svg".into(), finish(fig)),
    ])
}
