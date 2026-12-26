use super::{writer, DMatrix, Result, Value};
use crate::suite::field;
use std::{collections::BTreeMap, fs, path::Path};

// Ten equal-width, right-closed bins as in WGCNA scaleFreeFitIndex.
fn fit(k: &[f64]) -> Option<(f64, f64)> {
    let lo = k[0];
    let hi = k[k.len() - 1];
    let span = hi - lo;
    if span <= f64::EPSILON * hi.max(1.) * 32. {
        return None;
    }
    let mut bins = [(0., 0usize); 10];
    for x in k {
        let i = (1..10)
            .position(|b| *x <= lo + span * (b as f64 / 10.))
            .unwrap_or(9);
        bins[i].0 += x;
        bins[i].1 += 1;
    }
    let mut xy = [(0., 0.); 10];
    for (i, (sum, count)) in bins.into_iter().enumerate() {
        let center = if sum == 0. {
            lo + span * (i as f64 + 0.5) / 10.
        } else {
            sum / count as f64
        };
        xy[i] = (
            center.log10(),
            (count as f64 / k.len() as f64 + 1e-9).log10(),
        );
    }
    let mx = xy.iter().map(|p| p.0).sum::<f64>() / 10.;
    let my = xy.iter().map(|p| p.1).sum::<f64>() / 10.;
    let (mut xx, mut yy, mut xy_sum) = (0., 0., 0.);
    for (x, y) in xy {
        xx += (x - mx).powi(2);
        yy += (y - my).powi(2);
        xy_sum += (x - mx) * (y - my);
    }
    if xx <= 1e-25 || yy <= 1e-25 {
        return None;
    }
    Some(((xy_sum * xy_sum / (xx * yy)).clamp(0., 1.), xy_sum / xx))
}

pub(super) fn choose(sim: &DMatrix<f64>, cut: f64) -> Result<(Option<i32>, Vec<u8>)> {
    let mut w = writer();
    w.write_record([
        "power", "R2", "slope", "mean_k", "median_k", "max_k", "selected",
    ])?;
    let mut chosen = None;
    for power in (1..=10).chain((12..=20).step_by(2)) {
        let mut k: Vec<f64> = (0..sim.nrows())
            .map(|i| {
                sim.column(i)
                    .iter()
                    .enumerate()
                    .filter(|(j, _)| *j != i)
                    .map(|(_, x)| x.powi(power))
                    .sum()
            })
            .collect();
        k.sort_by(f64::total_cmp);
        let n = k.len();
        let fit = fit(&k);
        if chosen.is_none() && fit.is_some_and(|(r, _)| r > cut) {
            chosen = Some(power);
        }
        w.write_record([
            power.to_string(),
            fit.map_or("NA".into(), |f| f.0.to_string()),
            fit.map_or("NA".into(), |f| f.1.to_string()),
            (k.iter().sum::<f64>() / n as f64).to_string(),
            k[n / 2].midpoint(k[(n - 1) / 2]).to_string(),
            k[n - 1].to_string(),
            (chosen == Some(power)).to_string(),
        ])?;
    }
    Ok((chosen, w.into_inner()?))
}

pub(super) fn dynamic(
    v: &Value,
    tom: &DMatrix<f64>,
    merges: &[u8],
    min: usize,
) -> Result<(Vec<Vec<usize>>, String)> {
    let dir = Path::new(field(v, "scratch")?);
    let deep = v["deep-split"]
        .as_u64()
        .filter(|&x| x <= 4)
        .ok_or("Invalid deep split")?;
    fs::write(dir.join("merges.tsv"), merges)?;
    fs::write(
        dir.join("dist.bin"),
        tom.iter()
            .flat_map(|x| (1. - x).to_le_bytes())
            .collect::<Vec<_>>(),
    )?;
    fs::write(dir.join("dynamic.R"), include_bytes!("../local/dynamic.R"))?;
    crate::r_runtime::run(
        v,
        "rscript",
        &["dynamic.R", &min.to_string(), &deep.to_string()],
    )?;
    let labels = fs::read_to_string(dir.join("labels.txt"))?;
    let versions = fs::read_to_string(dir.join("versions.txt"))?;
    let mut groups = BTreeMap::new();
    if labels.lines().count() != tom.nrows() {
        return Err("Incorrect dynamic label count".into());
    }
    for (i, line) in labels.lines().enumerate() {
        let label = line.parse::<usize>()?;
        if label > 0 {
            groups.entry(label).or_insert_with(Vec::new).push(i);
        }
    }
    Ok((groups.into_values().collect(), versions))
}
