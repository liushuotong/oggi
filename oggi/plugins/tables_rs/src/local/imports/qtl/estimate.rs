// The background model and BH correction both span the entire input.
use super::*;
use libm::erfc;

fn median(sorted: &[f64]) -> f64 {
    let mid = sorted.len() / 2;
    if sorted.len() % 2 == 1 {
        sorted[mid]
    } else {
        (sorted[mid - 1] + sorted[mid]) * 0.5
    }
}

// Repeatedly retain the shortest interval containing half the sample.
// Use the mean starting index (rounded down) for tied widths.
fn half_sample(mut sorted: &[f64]) -> (f64, usize) {
    let mut ties = 0;
    while sorted.len() > 3 {
        let len = sorted.len().div_ceil(2);
        let mut width = f64::INFINITY;
        let (mut sum, mut count) = (0u64, 0u64);
        for (i, w) in sorted.windows(len).enumerate() {
            let d = w[len - 1] - w[0];
            if d < width {
                width = d;
                sum = 0;
                count = 0;
            }
            if d == width {
                sum += i as u64;
                count += 1;
            }
        }
        ties += usize::from(count > 1);
        let start = (sum / count) as usize;
        sorted = &sorted[start..start + len];
        if sorted[0] == sorted[len - 1] {
            break;
        }
    }
    let mode = if let [a, b, c] = sorted {
        let diff = 2. * b - a - c;
        if diff < 0. {
            (a + b) * 0.5
        } else if diff > 0. {
            (b + c) * 0.5
        } else {
            *b
        }
    } else {
        median(sorted)
    };
    (mode, ties)
}

fn adjusted(p: &[f64]) -> Vec<f64> {
    let mut order: Vec<_> = (0..p.len()).collect();
    order.sort_by(|&a, &b| p[a].total_cmp(&p[b]));
    let mut q = vec![1.; p.len()];
    let mut limit = 1f64;
    for (i, &j) in order.iter().enumerate().rev() {
        limit = limit.min(p[j] * (p.len() as f64 / (i + 1) as f64));
        q[j] = limit;
    }
    q
}

pub(super) fn apply(
    v: &Value,
    groups: &mut Groups,
    raw: &[f64],
    files: &mut Vec<(String, Vec<u8>)>,
) -> Result<f64> {
    let alpha = v["alpha"]
        .as_f64()
        .filter(|a| *a > 0. && *a <= 1.)
        .ok_or("Invalid alpha")?;
    let filter = field(v, "outlier-filter")?;
    let threshold = v["filter-threshold"]
        .as_f64()
        .filter(|x| *x > 0. && *x < 0.5)
        .ok_or("Invalid background threshold")?;
    let g: Vec<_> = groups.values().flatten().map(|r| r.high).collect();
    if g.len() != raw.len() {
        return Err("Mismatched background data".into());
    }
    let mut log_cut = None;
    let keep: Vec<_> = match filter {
        "deltaSNP" => raw.iter().map(|x| x.abs() < threshold).collect(),
        "Hampel" => {
            if g.contains(&0.) {
                return Err("Hampel requires positive Gprime values".into());
            }
            let mut logs: Vec<_> = g.iter().map(|x| x.ln()).collect();
            logs.sort_by(f64::total_cmp);
            let center = median(&logs);
            let deviations: Vec<_> = logs
                .iter()
                .rev()
                .filter(|&&x| x <= center)
                .map(|x| center - x)
                .collect();
            let cutoff = center + 5.2 * median(&deviations);
            log_cut = Some(cutoff);
            g.iter().map(|x| x.ln() <= cutoff).collect()
        }
        _ => return Err("Unknown background filter".into()),
    };
    let mut background: Vec<_> = g
        .iter()
        .zip(&keep)
        .filter_map(|(&x, &k)| k.then_some(x))
        .collect();
    if background.len() < 2 {
        return Err("Insufficient background for Gprime estimation".into());
    }
    background.sort_by(f64::total_cmp);
    let middle = median(&background);
    let (mode, ties) = half_sample(&background);
    if middle <= 0. || mode <= 0. {
        return Err("Background median and mode must be positive".into());
    }
    let mu = middle.ln();
    let sd = (mu - mode.ln()).abs().sqrt();
    if sd == 0. {
        return Err("Degenerate Gprime background: zero log variance".into());
    }
    // Use the upper tail directly to avoid cancellation for small probabilities.
    let p: Vec<_> = g
        .iter()
        .map(|&x| {
            if x == 0. {
                1.
            } else {
                0.5 * erfc((x.ln() - mu) / (sd * std::f64::consts::SQRT_2))
            }
        })
        .collect();
    let q = adjusted(&p);
    let mut model = writer();
    model.write_record([
        "filter",
        "delta_cutoff",
        "log_cutoff",
        "observations",
        "background",
        "median",
        "mode",
        "meanlog",
        "sdlog",
        "tied_steps",
        "alpha",
    ])?;
    model.serialize((
        filter,
        (filter == "deltaSNP").then_some(threshold),
        log_cut,
        g.len(),
        background.len(),
        middle,
        mode,
        mu,
        sd,
        ties,
        alpha,
    ))?;
    let mut table = writer();
    table.write_record([
        "CHROM",
        "POS",
        "deltaSNP",
        "tricubeDeltaSNP",
        "Gprime",
        "background",
        "pvalue",
        "qvalue",
    ])?;
    for (i, (name, r)) in groups
        .iter_mut()
        .flat_map(|(name, rows)| rows.iter_mut().map(move |r| (name, r)))
        .enumerate()
    {
        r.p = p[i];
        r.q = q[i];
        r.pass = r.q <= alpha;
        table.serialize((name, r.pos, raw[i], r.delta, r.high, keep[i], r.p, r.q))?;
    }
    files.push(("model.tsv".into(), model.into_inner()?));
    files.push(("inference.tsv".into(), table.into_inner()?));
    Ok(alpha)
}
