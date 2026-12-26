// WGDI 0.75 peaksfit: the supplied block means are distinct from recomputed means.
use super::*;

mod empirical;
mod mixture;
struct Fit {
    parts: Vec<[f64; 3]>,
    r2: f64,
    curve: Vec<f64>,
}

// Profile out the linear amplitude. Search center and log(width) on a unit
// interval from several starting widths, then refine the best neighborhood.
fn gaussian(y: &[f64], lo: f64, hi: f64) -> Option<Fit> {
    let n = y.len() as f64;
    let scale = y.iter().copied().fold(0., f64::max);
    if scale == 0. || y.iter().filter(|&&v| v > scale * 1e-12).count() < 3 {
        return None;
    }
    let values: Vec<_> = y.iter().map(|v| v / scale).collect();
    let dx = 1. / (n - 1.);
    let profile = |center: f64, log_w: f64| {
        let w = log_w.exp();
        let mut dot = 0.;
        let mut norm = 0.;
        for (i, t) in values.iter().enumerate() {
            let a = (-((dx * i as f64 - center) / w).powi(2)).exp();
            dot += t * a;
            norm += a * a;
        }
        (dot * dot / norm, dot / norm)
    };
    let mut best = (0., 0., 0.);
    let min_log = (dx * 0.25).ln();
    for i in 0..=32 {
        let c = i as f64 / 32.;
        for j in 0..=12 {
            let l = min_log * (1. - j as f64 / 12.);
            let score = profile(c, l).0;
            if score > best.0 {
                best = (score, c, l)
            }
        }
    }
    let mut step = 1. / 32.;
    for _ in 0..300 {
        let (old, c, l) = best;
        for a in [-step, 0., step] {
            for b in [-step * 8., 0., step * 8.] {
                let center = (c + a).clamp(0., 1.);
                let log_w = (l + b).clamp(min_log, 2.);
                let score = profile(center, log_w).0;
                if score > best.0 {
                    best = (score, center, log_w)
                }
            }
        }
        if best.0 == old {
            step *= 0.5;
        }
        if step < 1e-10 {
            break;
        }
    }
    let (_, c, l) = best;
    if step >= 1e-10 || l <= min_log || l >= 2. {
        return None;
    }
    let amp = profile(c, l).1;
    let pred: Vec<_> = (0..y.len())
        .map(|i| amp * (-((i as f64 * dx - c) / l.exp()).powi(2)).exp())
        .collect();
    let mean = values.iter().sum::<f64>() / n;
    let fitted = pred.iter().sum::<f64>() / n;
    let var = |v: &[f64], m: f64| v.iter().map(|x| (x - m).powi(2)).sum::<f64>();
    let cov = values
        .iter()
        .zip(&pred)
        .map(|(a, b)| (a - mean) * (b - fitted))
        .sum::<f64>();
    let r2 = cov.powi(2) / (var(&values, mean) * var(&pred, fitted));
    if !r2.is_finite() || !(amp * scale).is_finite() {
        return None;
    }
    Some(Fit {
        parts: vec![[amp * scale, lo + c * (hi - lo), l.exp() * (hi - lo)]],
        r2: r2.min(1.),
        curve: pred.iter().map(|t| t * scale).collect(),
    })
}

pub(in crate::local::imports) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let cfg = v["fit-config"]
        .as_str()
        .filter(|s| !s.is_empty())
        .map(|path| config::Settings::load(v, path))
        .transpose()?;
    let v = cfg.as_ref().map_or(v, |c| &c.options);
    let mode = field(v, "fit-series")?;
    let key = match mode {
        "median" => "ks_median",
        "average" => "ks_average",
        "total" => "ks",
        _ => return Err("Unknown fit series".into()),
    };
    let fit = v["peak-fit"] == "gaussian";
    let bins = v["fit-bins"].as_u64().ok_or("Missing bins")? as usize;
    let k = v["fit-components"].as_u64().unwrap_or(1) as usize;
    if !(1..=6).contains(&k) || (k > 1 && (!fit || bins < k * 8)) {
        return Err(
            "Use 1–6 Gaussian components with at least 8 grid points per component for mixtures"
                .into(),
        );
    }
    let lo = v["peak-start"].as_f64().ok_or("Missing start")?;
    let hi = v["peak-end"].as_f64().ok_or("Missing end")?;
    if !(4..=2000).contains(&bins)
        || !(0. <= lo && lo < hi && hi <= 1e6)
        || lo + (hi - lo) / bins as f64 == lo
        || hi - (hi - lo) / bins as f64 == hi
    {
        return Err("Invalid or indistinguishable histogram bounds".into());
    }
    let mut reader = csv::ReaderBuilder::new()
        .trim(csv::Trim::All)
        .from_reader(crate::input(path)?);
    let header = reader.headers()?;
    if header.iter().collect::<BTreeSet<_>>().len() != header.len() {
        return Err("Duplicate blockinfo columns".into());
    }
    let col = crate::columns(header, key)?;
    let mut values = Vec::new();
    let mut total = 0;
    let mut bytes = 0;
    for row in reader.records() {
        let row = row?;
        bytes += row.as_slice().len();
        if bytes > 128 << 20 {
            return Err("Blockinfo table exceeds 128 MiB".into());
        }
        let raw = &row[col];
        let raw = if mode == "total" {
            raw.strip_prefix('_').unwrap_or(raw)
        } else {
            raw
        };
        for token in raw.split(|ch| mode == "total" && ch == '_') {
            total += 1;
            if total > 1_000_000 {
                return Err("Too many Ks observations".into());
            }
            let x = num(token)?;
            if (lo..=hi).contains(&x) {
                values.push(x)
            }
        }
    }
    if values.is_empty() {
        return Err("No Ks values in the requested interval".into());
    }
    let mut left = values.iter().copied().fold(hi, f64::min);
    let mut right = values.iter().copied().fold(lo, f64::max);
    if left == right {
        left -= 0.5;
        right += 0.5;
    }
    let n = values.len();
    let width = (right - left) / bins as f64;
    if left + width == left || right - width == right || !width.recip().is_finite() {
        return Err("Histogram bins too narrow".into());
    }
    let mut counts = vec![0usize; bins];
    let edge = |i: usize| {
        if i == bins {
            right
        } else {
            left + i as f64 * width
        }
    };
    for x in &values {
        let mut i = (((x - left) / width) as usize).min(bins - 1);
        if i > 0 && *x < edge(i) {
            i -= 1
        }
        if i + 1 < bins && *x >= edge(i + 1) {
            i += 1
        }
        counts[i] += 1;
    }
    let mut hist = writer();
    hist.write_record(["left", "right", "count", "density"])?;
    let mut max = 0f64;
    let densities: Vec<_> = counts
        .iter()
        .map(|&k| k as f64 / n as f64 / width)
        .collect();
    for (i, &d) in densities.iter().enumerate() {
        max = max.max(d);
        hist.serialize((edge(i), edge(i + 1), counts[i], d))?;
    }
    let grid: Vec<_> = (0..bins)
        .map(|i| {
            if i == bins - 1 {
                hi
            } else {
                lo + (hi - lo) * i as f64 / (bins - 1) as f64
            }
        })
        .collect();
    if fit && bins * n > 150_000_000 {
        return Err("Reduce fit bins or selected observations".into());
    }
    let kde = if fit {
        peaks::density(&values, &grid)?
    } else {
        None
    };
    let model = kde.as_ref().and_then(|(_, ys)| {
        if k == 1 {
            gaussian(ys, lo, hi)
        } else {
            mixture::solve(ys, lo, hi, k)
        }
    });
    let status = match (fit, kde.is_some(), model.is_some()) {
        (false, _, _) => "histogram_only",
        (_, false, _) => "constant_or_single",
        (_, _, false) => "unresolved_fit",
        _ => "ok",
    };
    let mut summary = writer();
    let m = model.as_ref();
    let mut header = vec![
        "series",
        "samples",
        "excluded",
        "bins",
        "start",
        "end",
        "status",
        "bandwidth",
        "amplitude",
        "center",
        "width",
        "correlation_squared",
    ]
    .into_iter()
    .map(String::from)
    .collect::<Vec<_>>();
    let mut row = vec![
        mode.to_owned(),
        n.to_string(),
        (total - n).to_string(),
        bins.to_string(),
        lo.to_string(),
        hi.to_string(),
        status.to_owned(),
        kde.as_ref().map(|x| x.0.to_string()).unwrap_or_default(),
    ];
    for j in 0..k {
        for (i, key) in ["amplitude", "center", "width"].iter().enumerate() {
            if j > 0 {
                header.push(format!("{key}_{}", j + 1))
            }
            row.push(m.map(|a| a.parts[j][i].to_string()).unwrap_or_default());
        }
        if j == 0 {
            row.push(m.map(|a| a.r2.to_string()).unwrap_or_default())
        }
    }
    summary.write_record(header)?;
    summary.write_record(row)?;
    let mut files = vec![
        ("histogram.tsv".into(), hist.into_inner()?),
        ("fit-summary.tsv".into(), summary.into_inner()?),
    ];
    if let Some((_, ys)) = kde {
        let mut data = writer();
        data.write_record(["ks", "kde", "gaussian"])?;
        for i in 0..bins {
            data.serialize((grid[i], ys[i], m.map(|a| a.curve[i])))?;
        }
        files.push(("fit-curve.tsv".into(), data.into_inner()?));
    }
    if let Some(a) = m {
        max = max
            .max(a.curve.iter().copied().fold(0., f64::max))
            .max(a.parts[0][0]);
        if k > 1 {
            let mut csv = csv::Writer::from_writer(Vec::new());
            let mut keys = vec!["name", "color", "linestyle", "linewidth"];
            keys.resize(4 + 3 * k, "");
            csv.write_record(keys)?;
            let mut values = vec![mode.to_owned(), "#a73343".into(), "-".into(), "2.5".into()];
            values.extend(a.parts.iter().flatten().map(f64::to_string));
            csv.write_record(values)?;
            files.push(("ksfit.csv".into(), csv.into_inner()?));
            let mut parts = writer();
            parts.write_record(["component", "ks", "density"])?;
            for (j, &[amp, c, w]) in a.parts.iter().enumerate() {
                for &x in &grid {
                    parts.serialize((j + 1, x, amp * (-((x - c) / w).powi(2)).exp()))?;
                }
            }
            files.push(("fit-components.tsv".into(), parts.into_inner()?));
        }
    }
    let mut fig = svg("Ks distribution", 960, 590);
    let x = |t: f64| 100. + 810. * ((t - lo) / (hi - lo)).clamp(0., 1.);
    let y = |t: f64| 515. - 400. * (t / max);
    let note = m.map_or_else(
        || status.replace('_', " "),
        |a| {
            if k > 1 {
                return format!("{k} Gaussian components   ·   r² {:.4}", a.r2);
            }
            format!(
                "Gaussian center {:.5}   ·   width {:.5}   ·   r² {:.4}",
                a.parts[0][1], a.parts[0][2], a.r2
            )
        },
    );
    write!(
        fig,
        r#"<text x="44" y="77">{mode}   ·   n = {n}   ·   {bins} bins   ·   {note}</text><text x="100" y="100">Density</text><text x="505" y="573" text-anchor="middle">Ks</text>"#
    )?;
    for i in 0..=5 {
        let t = i as f64 / 5.;
        let px = 100. + 810. * t;
        let py = 515. - 400. * t;
        write!(
            fig,
            r##"<path d="M100 {py}h810" stroke="#d5e1ec"/><text x="93" y="{}" text-anchor="end">{:.3e}</text><text x="{px}" y="539" text-anchor="middle">{:.4}</text>"##,
            py + 4.,
            t * max,
            lo + t * (hi - lo)
        )?;
    }
    for (i, &d) in densities.iter().enumerate() {
        let (a, b) = (x(edge(i)), x(edge(i + 1)));
        if b > a && d > 0. {
            write!(
                fig,
                r##"<rect x="{a}" y="{}" width="{}" height="{}" fill="#67b6c1"><title>{} observations</title></rect>"##,
                y(d),
                b - a,
                515. - y(d),
                counts[i]
            )?
        }
    }
    if let Some(a) = m {
        if k > 1 {
            let colors = [
                "#085379", "#7e4299", "#995306", "#226638", "#933153", "#313487",
            ];
            for (i, &[amp, c, w]) in a.parts.iter().enumerate() {
                let color = colors[i];
                let tx = 100 + i * 135;
                write!(
                    fig,
                    r#"<text x="{tx}" y="57" fill="{color}">P{} · {:.4}</text><polyline fill="none" stroke="{color}" stroke-width="2" stroke-dasharray="5 3" points=""#,
                    i + 1,
                    c
                )?;
                for &t in &grid {
                    write!(
                        fig,
                        "{:.3},{:.3} ",
                        x(t),
                        y(amp * (-((t - c) / w).powi(2)).exp())
                    )?;
                }
                fig.push_str("\"/>");
            }
        }
        fig.push_str(r##"<polyline fill="none" stroke="#a73343" stroke-width="2.6" points=""##);
        for (t, z) in grid.iter().zip(&a.curve) {
            write!(fig, "{:.3},{:.3} ", x(*t), y(*z))?;
        }
        fig.push_str("\"/>");
    }
    if cfg.is_some() || v["review-details"] == true {
        values.sort_by(f64::total_cmp);
    }
    if let Some(c) = &cfg {
        empirical::export(&values, lo, hi, c, &mut files)?;
        let mut cumulative = writer();
        cumulative.write_record([
            "bin",
            "left",
            "right",
            "right_inclusive",
            "count",
            "fraction",
            "cumulative_count",
            "cumulative_fraction",
        ])?;
        let mut running = 0;
        for (i, &count) in counts.iter().enumerate() {
            running += count;
            cumulative.serialize((
                i + 1,
                edge(i),
                edge(i + 1),
                i + 1 == bins,
                count,
                count as f64 / n as f64,
                running,
                running as f64 / n as f64,
            ))?;
        }
        crate::local::review::publish_named(
            &mut files,
            "分箱累计分布",
            "仅统计配置区间内已有数值，空箱保留。各箱左闭右开，末箱包含右端点。",
            cumulative.into_inner()?,
            "fit-cumulative",
        )?;
        fig = c.chart(fig);
        files.push(("peaksfit.conf".into(),format!("[peaksfit]\nmode = {mode}\nbins_number = {bins}\narea = {lo},{hi}\nfigsize = {},{}\nfontsize = {}\n# Ignored keys: {}\n",c.size.0,c.size.1,c.font,c.ignored.join(",")).into_bytes()));
    }
    files.push(("ks-fit.svg".into(), finish(fig)));
    if cfg.is_some() {
        crate::local::review::figures(
            &mut files,
            &[
                ("ks-fit.svg", "分布与拟合"),
                ("fit-ecdf.svg", "经验累计分布"),
            ],
        )?;
    } else if v["review-details"] == true {
        crate::local::review::figures(&mut files, &[("ks-fit.svg", "分布与拟合")])?;
    }
    if v["review-details"] == true {
        let q = |p: f64| {
            let i = p * (n - 1) as f64;
            let x = values[i.floor() as usize];
            x + (values[i.ceil() as usize] - x) * i.fract()
        };
        let mut w = writer();
        w.write_record([
            "series", "retained", "excluded", "min", "p05", "q1", "median", "q3", "p95", "max",
            "iqr", "mean",
        ])?;
        w.serialize((
            mode,
            n,
            total - n,
            values[0],
            q(0.05),
            q(0.25),
            q(0.5),
            q(0.75),
            q(0.95),
            values[n - 1],
            q(0.75) - q(0.25),
            values.iter().sum::<f64>() / n as f64,
        ))?;
        crate::local::review::publish(
            &mut files,
            "分布与分位数",
            "只统计区间内已有数值。按 (n−1)p 线性插值，四分位距为 Q3 减 Q1。",
            w.into_inner()?,
        )?;
    }
    archive(files, out)
}

mod config;
