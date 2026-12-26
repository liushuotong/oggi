// Descriptive comparison of pre-normalized observations, one value per sample/metric.
use super::*;
mod curves;
use crate::analysis::num;

#[derive(Default)]
struct Moments {
    n: u64,
    mean: f64,
    m2: f64,
}
impl Moments {
    fn add(&mut self, x: f64) -> Result<()> {
        self.n += 1;
        let d = x - self.mean;
        self.mean += d / self.n as f64;
        self.m2 += d * (x - self.mean);
        if !self.mean.is_finite() || !self.m2.is_finite() {
            return Err("Nonfinite summary".into());
        }
        Ok(())
    }
    fn sd(&self) -> String {
        if self.n < 2 {
            "NA".into()
        } else {
            (self.m2 / (self.n - 1) as f64).sqrt().to_string()
        }
    }
}

fn relative(value: f64, baseline: f64) -> Result<[String; 3]> {
    let difference = value - baseline;
    let fold = (-difference).exp2();
    if !fold.is_finite() || fold == 0. {
        return Err("Relative value exceeds numeric range".into());
    }
    let log = if difference == 0. { 0. } else { -difference };
    Ok([difference.to_string(), log.to_string(), fold.to_string()])
}

pub fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    match v["mode"].as_str().unwrap_or("relative") {
        "relative" => (),
        "curve" | "log-curve" => return curves::run(v, out),
        _ => return Err("Unknown expression mode".into()),
    }
    let reference = field(v, "reference")?.trim();
    if reference.is_empty() {
        return Err("Missing reference group".into());
    }
    let data = rows(
        field(v, "input")?,
        &["sample", "group", "metric", "delta_ct"],
    )?;
    let mut groups = BTreeMap::<&str, BTreeMap<&str, Moments>>::new();
    let mut by_sample = BTreeMap::new();
    let mut seen = BTreeSet::new();
    for row in &data {
        let (id, group, key) = (row[0].as_str(), row[1].as_str(), row[2].as_str());
        if key.is_empty() || !seen.insert((id, key)) {
            return Err("Missing metric or repeated sample/metric pair".into());
        }
        if by_sample
            .insert(id, group)
            .is_some_and(|previous| previous != group)
        {
            return Err("Sample belongs to multiple groups".into());
        }
        groups
            .entry(key)
            .or_default()
            .entry(group)
            .or_default()
            .add(num(&row[3])?)?;
    }
    let mut summary = writer();
    summary.write_record([
        "metric",
        "group",
        "reference",
        "n",
        "mean_delta_ct",
        "sd_delta_ct",
        "reference_mean",
        "delta_delta_ct",
        "log2_ratio",
        "geometric_ratio",
    ])?;
    let mut samples = writer();
    samples.write_record([
        "sample",
        "group",
        "metric",
        "delta_ct",
        "reference",
        "reference_mean",
        "delta_delta_ct",
        "log2_ratio",
        "ratio",
    ])?;
    for (key, levels) in &groups {
        let baseline = levels
            .get(reference)
            .ok_or_else(|| format!("No reference observations for {key}"))?
            .mean;
        if levels.len() < 2 {
            return Err(format!("No comparison observations for {key}").into());
        }
        for (name, x) in levels {
            let [diff, log, fold] = relative(x.mean, baseline)?;
            summary.write_record([
                *key,
                *name,
                reference,
                &x.n.to_string(),
                &x.mean.to_string(),
                &x.sd(),
                &baseline.to_string(),
                &diff,
                &log,
                &fold,
            ])?;
        }
    }
    for row in &data {
        let baseline = groups[row[2].as_str()][reference].mean;
        let [diff, log, fold] = relative(num(&row[3])?, baseline)?;
        samples.write_record([
            row[0].as_str(),
            &row[1],
            &row[2],
            &row[3],
            reference,
            &baseline.to_string(),
            &diff,
            &log,
            &fold,
        ])?;
    }
    archive(
        vec![
            ("samples.tsv".into(), samples.into_inner()?),
            ("groups.tsv".into(), summary.into_inner()?),
        ],
        out,
    )
}
