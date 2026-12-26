use super::*;

struct Observation {
    pos: u64,
    delta: f64,
    g: Option<f64>,
    bound: Option<f64>,
    depth: u64,
}

// Column order is reference LOW/HIGH followed by alternate LOW/HIGH.
fn from_counts(x: [u32; 4]) -> Result<(f64, Option<f64>)> {
    let [a, b, c, d] = x.map(f64::from);
    let (low, high) = (a + c, b + d);
    if low == 0. || high == 0. {
        return Err("Both groups require a positive total".into());
    }
    let total = low + high;
    let expected = [
        (a + b) * low / total,
        (a + b) * high / total,
        (c + d) * low / total,
        (c + d) * high / total,
    ];
    let mut g = 0.;
    for (v, e) in [a, b, c, d].into_iter().zip(expected) {
        // Subtract the linear term (zero across the table) to limit cancellation.
        g += if v == 0. {
            2. * e
        } else {
            let diff = v - e;
            2. * (v * (diff / e).ln_1p() - diff)
        };
    }
    Ok((d / high - c / low, Some(g.max(0.))))
}
struct Fit {
    delta: f64,
    g: Option<f64>,
    weight: f64,
    depth: f64,
}
fn fit(rows: &[Observation], distance: impl Fn(u64) -> f64) -> Fit {
    let (mut delta, mut g, mut weight) = (0., 0., 0.);
    let base = rows[0].depth;
    let mut depth = 0.;
    for r in rows {
        let distance = distance(r.pos);
        let w = (1. - distance.powi(3)).powi(3);
        weight += w;
        depth += (r.depth as f64 - base as f64) * w;
        delta += r.delta * w;
        g += r.g.unwrap_or_default() * w;
    }
    Fit {
        delta: (delta / weight).clamp(-1., 1.),
        g: rows[0].g.map(|_| g / weight),
        weight,
        depth: base as f64 + depth / weight,
    }
}

// One-dimensional fixed bandwidth, degree zero. Bisect until a cell
// spans at most 0.8 bandwidths, then interpolate the endpoint estimates.
struct Grid {
    fits: Vec<Fit>,
    step: f64,
    origin: u64,
}
impl Grid {
    fn build(rows: &[Observation], h: u64, budget: &mut usize) -> Result<Self> {
        let origin = rows[0].pos;
        let span = rows.last().unwrap().pos - origin;
        if span == 0 || span > 9_007_199_254_740_991 {
            return Err("Grid requires at least two positions and a span below 2^53".into());
        }
        let mut cells = 1usize;
        while span as f64 / cells as f64 > 0.8 * h as f64 {
            cells *= 2;
            if cells > 1_048_576 {
                return Err("Interpolation grid too large, increase radius".into());
            }
        }
        let step = span as f64 / cells as f64;
        let offset = |r: &Observation| (r.pos - origin) as f64;
        let (mut a, mut b) = (0, 0);
        let mut fits = Vec::new();
        for i in 0..=cells {
            let center = i as f64 * step;
            while a < rows.len() && center - offset(&rows[a]) >= h as f64 {
                a += 1;
            }
            while b < rows.len() && offset(&rows[b]) - center < h as f64 {
                b += 1;
            }
            if a >= b {
                return Err(
                    "Empty interpolation neighborhood, increase radius or use pointwise smoothing"
                        .into(),
                );
            }
            *budget = budget
                .checked_sub(b - a)
                .ok_or("Too many grid evaluations")?;
            let f = fit(&rows[a..b], |p| {
                ((p - origin) as f64 - center).abs() / h as f64
            });
            if f.weight == 0. {
                return Err("Zero interpolation weight".into());
            }
            fits.push(f);
        }
        Ok(Self { fits, step, origin })
    }
    fn evaluate(&self, pos: u64) -> Fit {
        let index = (pos - self.origin) as f64 / self.step;
        let i = (index as usize).min(self.fits.len() - 2);
        let frac = (index - i as f64).clamp(0., 1.);
        let (a, b) = (&self.fits[i], &self.fits[i + 1]);
        let blend = |x: f64, y: f64| x + (y - x) * frac;
        Fit {
            delta: blend(a.delta, b.delta),
            g: a.g.zip(b.g).map(|(x, y)| blend(x, y)),
            weight: blend(a.weight, b.weight),
            depth: blend(a.depth, b.depth),
        }
    }
}

pub(super) fn run(path: &str, h: u64, v: &Value, label: &str, out: &mut impl Write) -> Result<()> {
    let counts = v["counts"] == true;
    let interpolate = v["interpolate"] == true;
    let mode = field(v, "mode")?;
    let ci = (mode == "qtlseq").then_some(label);
    let estimation = (mode == "estimate").then_some(v);
    let simulation = mode == "simulate";
    let mut depths = Vec::new();
    if !(1..=9_007_199_254_740_991).contains(&h) {
        return Err("Invalid smoothing radius".into());
    }
    let mut reader = tsv(path)?;
    let header = reader.headers()?;
    let col = |k: &str| crate::columns(header, k);
    let (chrom, pos) = (col("CHROM")?, col("POS")?);
    let bound = ci.map(col).transpose()?;
    let depth_cols =
        if simulation && (!counts || header.iter().any(|k| matches!(k, "DP.LOW" | "DP.HIGH"))) {
            Some((col("DP.LOW")?, col("DP.HIGH")?))
        } else {
            None
        };
    let indices = if counts {
        vec![
            col("AD_REF.LOW")?,
            col("AD_REF.HIGH")?,
            col("AD_ALT.LOW")?,
            col("AD_ALT.HIGH")?,
        ]
    } else {
        vec![col("deltaSNP")?]
    };
    let gcol = if !counts && header.iter().any(|x| x == "G") {
        Some(col("G")?)
    } else {
        None
    };
    if estimation.is_some() && !counts && gcol.is_none() {
        return Err("Estimation requires G and deltaSNP or --counts".into());
    }
    let mut raw = Vec::new();
    let mut input = BTreeMap::<String, Vec<Observation>>::new();
    for (n, record) in reader.records().enumerate() {
        if n >= 200_000 {
            return Err("Smoothing exceeds 200000 observations".into());
        }
        let row = record?;
        let name = crate::checked_key(&row, chrom)?;
        if name.len() > 256 {
            return Err("Group label exceeds 256 bytes".into());
        }
        let pos = row[pos].parse::<u64>()?;
        let mut depth = 0;
        let (delta, g) = if counts {
            let mut cells = [0; 4];
            for (cell, &i) in cells.iter_mut().zip(&indices) {
                *cell = row[i].parse::<u32>()?;
            }
            let [a, b, c, d] = cells.map(u64::from);
            depth = (a + c).min(b + d);
            from_counts(cells)?
        } else {
            (
                num(&row[indices[0]])?,
                gcol.map(|i| num(&row[i])).transpose()?,
            )
        };
        if let Some((a, b)) = depth_cols {
            depth = row[a].parse::<u64>()?.min(row[b].parse::<u64>()?);
        }
        if simulation && !(1..=1_000_000).contains(&depth) {
            return Err("Expected minDP between 1 and 1000000".into());
        }
        let bound = bound.map(|i| num(&row[i])).transpose()?;
        if pos == 0
            || delta.abs() > 1.
            || g.is_some_and(|x| !(0.0..=1e15).contains(&x))
            || bound.is_some_and(|x| !(0.0..=1.).contains(&x))
        {
            return Err("Invalid position, difference, G or confidence bound".into());
        }
        input.entry(name.to_owned()).or_default().push(Observation {
            pos,
            delta,
            g,
            bound,
            depth,
        });
        if input.len() > 500 {
            return Err("At most 500 groups for smoothing".into());
        }
    }
    if input.is_empty() {
        return Err("No observations".into());
    }
    let mut table = writer();
    let mut labels = vec!["CHROM", "POS", "deltaSNP", "tricubeDeltaSNP"];
    if counts || gcol.is_some() {
        labels.extend(["G", "Gprime"]);
    }
    labels.extend(["neighbors", "weight_sum"]);
    if interpolate {
        labels.push("pointwise_delta");
        if counts || gcol.is_some() {
            labels.push("pointwise_G");
        }
    }
    if let Some(key) = ci {
        labels.push(key);
    }
    table.write_record(labels)?;
    let mut groups = Groups::new();
    let mut budget = 100_000_000usize;
    let mut chart = svg(
        "Observed and smoothed differences",
        1080,
        96 + 216 * input.len(),
    );
    chart.push_str(r##"<text x="45" y="62" fill="#526876">Position (bp) · gray points: observed Δ · teal line: local constant fit</text>"##);
    for (index, (name, mut rows)) in input.into_iter().enumerate() {
        rows.sort_unstable_by_key(|x| x.pos);
        if rows.windows(2).any(|p| p[0].pos == p[1].pos) {
            return Err(format!("Duplicate position in {name}").into());
        }
        let top = 92. + index as f64 * 216.;
        let end = rows.last().unwrap().pos;
        let x = |pos: u64| 144. + 890. * (pos as f64 / end as f64);
        let y = |v: f64| top + 77. * (1. - v);
        write!(
            chart,
            r##"<text x="12" y="{}">{}</text><path d="M144 {top}v154h890M144 {}h890" stroke="#a4b5bf" fill="none"/><text x="136" y="{}" text-anchor="end">1</text><text x="136" y="{}" text-anchor="end">−1</text><text x="144" y="{}">0</text><text x="1034" y="{}" text-anchor="end">{end}</text>"##,
            top + 77.,
            xml(&name),
            y(0.),
            top + 4.,
            top + 154.,
            top + 175.,
            top + 175.
        )?;
        let grid = if interpolate {
            Some(Grid::build(&rows, h, &mut budget)?)
        } else {
            None
        };
        let mut points = Vec::with_capacity(rows.len());
        let (mut left, mut right) = (0, 0);
        for r in &rows {
            while r.pos - rows[left].pos >= h {
                left += 1;
            }
            while right < rows.len() && rows[right].pos.saturating_sub(r.pos) < h {
                right += 1;
            }
            budget = budget.checked_sub(right - left).ok_or(
                "Over 100 million neighbor evaluations, reduce window or split by chromosome",
            )?;
            let direct = fit(&rows[left..right], |p| p.abs_diff(r.pos) as f64 / h as f64);
            let interpolated = grid.as_ref().map(|g| g.evaluate(r.pos));
            let f = interpolated.as_ref().unwrap_or(&direct);
            let mut fields = vec![
                name.clone(),
                r.pos.to_string(),
                r.delta.to_string(),
                f.delta.to_string(),
            ];
            if let (Some(g), Some(smoothed)) = (r.g, f.g) {
                fields.extend([g.to_string(), smoothed.to_string()]);
            }
            fields.extend([(right - left).to_string(), direct.weight.to_string()]);
            if interpolate {
                fields.push(direct.delta.to_string());
                if let Some(g) = direct.g {
                    fields.push(g.to_string());
                }
            }
            if let Some(c) = r.bound {
                fields.push(c.to_string());
            }
            table.write_record(fields)?;
            write!(
                chart,
                r##"<circle cx="{:.3}" cy="{:.3}" r="2.8" fill="#8799a8"><title>{} · {} · Δ {} · fit {}</title></circle>"##,
                x(r.pos),
                y(r.delta),
                xml(&name),
                r.pos,
                r.delta,
                f.delta
            )?;
            if simulation {
                depths.push((r.depth, f.depth.floor() as u64));
            }
            let high = if estimation.is_some() {
                raw.push(r.delta);
                f.g.ok_or("Estimation requires G")?
            } else {
                r.bound.unwrap_or_default()
            };
            points.push(Point {
                pos: r.pos,
                delta: f.delta,
                high,
                p: 0.,
                q: 0.,
                pass: f.delta.abs() > high,
            });
        }
        write!(
            chart,
            r##"<polyline fill="none" stroke="#007c81" stroke-width="2.5" stroke-linecap="round" points=""##
        )?;
        for r in &points {
            write!(chart, "{:.3},{:.3} ", x(r.pos), y(r.delta))?;
        }
        chart.push_str("\"/>");
        groups.insert(name, points);
    }
    let mut spec = writer();
    spec.write_record(["radius_bp", "kernel", "evaluation", "source"])?;
    spec.serialize((
        h,
        "tricube",
        if interpolate {
            "grid_cut_0.8"
        } else {
            "each_position"
        },
        if counts { "counts" } else { "deltaSNP" },
    ))?;
    let mut files = vec![
        ("statistics.tsv".into(), table.into_inner()?),
        ("smoothing.tsv".into(), spec.into_inner()?),
        ("smooth.svg".into(), finish(chart)),
    ];
    if simulation {
        simulate::apply(v, &mut groups, &depths, label, &mut files)?;
        emit(groups, false, 0.05, label, files, out)
    } else if let Some(options) = estimation {
        let alpha = estimate::apply(options, &mut groups, &raw, &mut files)?;
        emit(groups, true, alpha, "", files, out)
    } else if let Some(ci) = ci {
        emit(groups, false, 0.05, ci, files, out)
    } else {
        archive(files, out)
    }
}
