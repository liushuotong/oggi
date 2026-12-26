// The histogram counts observations, not file means. A short final window
// contributes only its measured scores. Keep no per-file identifiers here.
use super::*;

pub(super) struct Bin {
    files: usize,
    span: usize,
    stats: Stats,
    hist: [u32; 256],
}

impl Bin {
    fn rank(&self, index: usize) -> usize {
        let mut count = 0;
        for (score, freq) in self.hist.iter().enumerate() {
            count += *freq as usize;
            if index < count {
                return score;
            }
        }
        unreachable!("rank is bounded by the nonempty histogram")
    }
    // Linear interpolation between zero-based order statistics.
    fn percentile(&self, pct: usize) -> f64 {
        let r = (self.stats.positions - 1) * pct;
        let rem = r % 100;
        let low = self.rank(r / 100);
        let high = self.rank(r.div_ceil(100));
        (low * (100 - rem) + high * rem) as f64 / 100.0
    }
}

pub(super) fn record(bins: &mut Vec<Bin>, scores: &[u8], width: usize, cutoff: u8) -> Result<()> {
    if scores.len().div_ceil(width) > 10000 {
        return Err("More than 10000 bins. Increase --profile-width".into());
    }
    for (i, chunk) in scores.chunks(width).enumerate() {
        if i == bins.len() {
            bins.push(Bin {
                files: 0,
                span: 0,
                stats: Stats::default(),
                hist: [0; 256],
            });
        }
        let bin = &mut bins[i];
        bin.files += 1;
        bin.span = bin.span.max(chunk.len());
        for &q in chunk {
            bin.stats.record(q, cutoff);
            bin.hist[q as usize] += 1;
        }
    }
    Ok(())
}

pub(super) fn export(
    bins: &[Bin],
    width: usize,
    cutoff: u8,
    samples: usize,
    files: &mut Files,
) -> Result<()> {
    let mut table = writer();
    table.write_record([
        "start",
        "end",
        "files",
        "positions",
        "mean_q",
        "p10",
        "p25",
        "median",
        "p75",
        "p90",
        "q20_count",
        "q30_count",
        "cutoff",
        "passing",
        "passing_percent",
    ])?;
    let mut points = Vec::new();
    for (i, b) in bins.iter().enumerate() {
        let s = &b.stats;
        let (start, end) = (i * width + 1, i * width + b.span);
        let [lo, q1, median, q3, hi] = [10, 25, 50, 75, 90].map(|p| b.percentile(p));
        let rate = s.passing as f64 * 100.0 / s.positions as f64;
        table.serialize((
            start,
            end,
            b.files,
            s.positions,
            format!("{:.6}", s.mean()),
            lo,
            q1,
            median,
            q3,
            hi,
            s.q20,
            s.q30,
            cutoff,
            s.passing,
            format!("{rate:.6}"),
        ))?;
        points.push(serde_json::json!([
            start,
            end,
            b.files,
            s.positions,
            s.mean(),
            lo,
            q1,
            median,
            q3,
            hi,
            rate
        ]));
    }
    let json = serde_json::to_string(&(samples, width, cutoff, points))?;
    files.push(("profile.tsv".into(), table.into_inner()?));
    files.push((
        "profile.html".into(),
        include_str!("profile.html")
            .replace("@DATA@", &json)
            .into_bytes(),
    ));
    Ok(())
}
