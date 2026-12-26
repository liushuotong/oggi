// Both sets must use the same trace coordinate. Never align by ordinal
// position, guess a missing peak, or infer changes to the called bases.
use super::*;

pub(super) struct Comparison {
    summary: Vec<String>,
    details: Option<Vec<u8>>,
}
impl Comparison {
    pub(super) fn missing(status: &str) -> Self {
        let mut summary = vec![String::new(); 10];
        summary[0] = status.into();
        Self {
            summary,
            details: None,
        }
    }
    pub(super) fn record(
        self,
        id: &str,
        table: &mut csv::Writer<Vec<u8>>,
    ) -> Result<Option<Vec<u8>>> {
        table.write_record(std::iter::once(id).chain(self.summary.iter().map(String::as_str)))?;
        Ok(self.details)
    }
}
pub(super) fn table() -> Result<csv::Writer<Vec<u8>>> {
    let mut t = writer();
    t.write_record([
        "sample",
        "status",
        "paired",
        "only_1",
        "only_2",
        "higher_2",
        "lower_2",
        "equal",
        "crossed_up",
        "crossed_down",
        "cutoff",
    ])?;
    Ok(t)
}

pub(super) fn compare(file: &mut File, cutoff: u8) -> Result<Comparison> {
    let (directory, start, length) = directory(file)?;
    let d = Directory {
        data: &directory,
        start,
        length,
    };
    let Some(x) = d.scores(file, 1)? else {
        return Ok(Comparison::missing("missing_1"));
    };
    let Some(y) = d.scores(file, 2)? else {
        return Ok(Comparison::missing("missing_2"));
    };
    let a = d.peaks(file, 1, x.len())?;
    let b = d.peaks(file, 2, y.len())?;
    let mut detail = writer();
    detail.write_record([
        "peak",
        "position_1",
        "position_2",
        "q_1",
        "q_2",
        "delta_2_minus_1",
        "change",
        "threshold",
    ])?;
    let (mut i, mut j) = (0, 0);
    let mut counts = [0usize; 8];
    while i < a.len() || j < b.len() {
        if j == b.len() || (i < a.len() && a[i] < b[j]) {
            counts[1] += 1;
            detail.serialize((a[i], i + 1, "", x[i], "", "", "only_1", ""))?;
            i += 1;
        } else if i == a.len() || b[j] < a[i] {
            counts[2] += 1;
            detail.serialize((b[j], "", j + 1, "", y[j], "", "only_2", ""))?;
            j += 1;
        } else {
            counts[0] += 1;
            let delta = i16::from(y[j]) - i16::from(x[i]);
            let idx = match delta.cmp(&0) {
                std::cmp::Ordering::Greater => 0,
                std::cmp::Ordering::Less => 1,
                std::cmp::Ordering::Equal => 2,
            };
            counts[3 + idx] += 1;
            let crossing = match (x[i] >= cutoff, y[j] >= cutoff) {
                (false, true) => {
                    counts[6] += 1;
                    "up"
                }
                (true, false) => {
                    counts[7] += 1;
                    "down"
                }
                _ => "same_side",
            };
            detail.serialize((
                a[i],
                i + 1,
                j + 1,
                x[i],
                y[j],
                delta,
                ["higher_2", "lower_2", "equal"][idx],
                crossing,
            ))?;
            i += 1;
            j += 1;
        }
    }
    let mut summary = vec![if counts[0] == 0 {
        "no_shared_peaks"
    } else {
        "compared"
    }
    .into()];
    summary.extend(counts.iter().map(usize::to_string));
    summary.push(cutoff.to_string());
    Ok(Comparison {
        summary,
        details: Some(detail.into_inner()?),
    })
}
