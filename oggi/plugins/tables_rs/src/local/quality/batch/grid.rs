// Comparisons use ordinal positions, never inferred correspondence between traces.
use super::*;

type Cell = (usize, u64, usize, u8, u8);

#[derive(Default)]
pub(super) struct Grid {
    rows: Vec<(String, Vec<Cell>)>,
    count: usize,
}

impl Grid {
    pub(super) fn record(
        &mut self,
        id: &str,
        scores: &[u8],
        width: usize,
        cutoff: u8,
    ) -> Result<()> {
        let n = scores.len().div_ceil(width);
        if n > 10000 || self.count + n > 250_000 {
            return Err(
                "Quality grid exceeds 10000 columns or 250000 cells. Increase --profile-width"
                    .into(),
            );
        }
        self.count += n;
        let cells = scores
            .chunks(width)
            .map(|slice| {
                let mut stats = Stats::default();
                let (mut lo, mut hi) = (u8::MAX, 0);
                for &score in slice {
                    stats.record(score, cutoff);
                    lo = lo.min(score);
                    hi = hi.max(score);
                }
                (stats.positions, stats.total, stats.passing, lo, hi)
            })
            .collect();
        self.rows.push((id.to_owned(), cells));
        Ok(())
    }

    pub(super) fn export(
        self,
        width: usize,
        cutoff: u8,
        files: &mut Files,
        budget: usize,
    ) -> Result<()> {
        let mut t = writer();
        t.write_record([
            "sample",
            "status",
            "start",
            "end",
            "positions",
            "mean_q",
            "min_q",
            "max_q",
            "cutoff",
            "passing",
            "passing_percent",
        ])?;
        for (id, cells) in &self.rows {
            if cells.is_empty() {
                t.write_record([
                    id.as_str(),
                    "unreadable",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                ])?;
            }
            for (index, &(n, total, passed, lo, hi)) in cells.iter().enumerate() {
                t.serialize((
                    id,
                    "measured",
                    index * width + 1,
                    index * width + n,
                    n,
                    format!("{:.6}", total as f64 / n as f64),
                    lo,
                    hi,
                    cutoff,
                    passed,
                    format!("{:.6}", 100.0 * passed as f64 / n as f64),
                ))?;
            }
        }
        let table = t.into_inner()?;
        let data = serde_json::to_string(&(width, cutoff, self.rows))?;
        let html = include_str!("grid.html").replacen("@GRID@", &data, 1);
        if table.len() + html.len() > budget {
            return Err("ABIF report exceeds 256 MiB".into());
        }
        files.push(("grid.tsv".into(), table));
        files.push(("grid.html".into(), html.into_bytes()));
        Ok(())
    }
}
