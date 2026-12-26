// Numeric summaries of processed channels only. A constant trace is an
// observation, not a diagnosis of saturation or a change to quality rules.
use super::*;

pub(super) struct Viewer {
    pub html: Vec<u8>,
    pub rows: Vec<Row>,
}

#[derive(serde::Serialize)]
pub(super) struct Row {
    sample: String,
    channel: String,
    points: usize,
    min: i16,
    max: i16,
    range: i32,
    mean: String,
    zeros: usize,
    negative: usize,
    longest_run: usize,
    start: usize,
    end: usize,
    value: i16,
    state: &'static str,
}
impl Row {
    pub fn measure(index: usize, values: &[i16]) -> Self {
        let mut min = values[0];
        let mut max = min;
        let (mut sum, mut zeros, mut negative) = (0i64, 0, 0);
        let (mut start, mut best, mut longest) = (0, 0, 0);
        for (i, &v) in values.iter().enumerate() {
            min = min.min(v);
            max = max.max(v);
            sum += i64::from(v);
            zeros += usize::from(v == 0);
            negative += usize::from(v < 0);
            if v != values[start] {
                start = i;
            }
            if i + 1 - start > longest {
                longest = i + 1 - start;
                best = start;
            }
        }
        Self {
            sample: String::new(),
            channel: format!("DATA{}", 9 + index),
            points: values.len(),
            min,
            max,
            range: i32::from(max) - i32::from(min),
            mean: format!("{:.6}", sum as f64 / values.len() as f64),
            zeros,
            negative,
            longest_run: longest,
            start: best,
            end: best + longest - 1,
            value: values[best],
            state: if min != max {
                "varying"
            } else if min == 0 {
                "all_zero"
            } else {
                "constant"
            },
        }
    }
}
pub(super) fn export(rows: &[Row], batch: bool, files: &mut Files) -> Result<()> {
    let mut out = writer();
    for row in rows {
        out.serialize(row)?;
    }
    files.push(("channels.tsv".into(), out.into_inner()?));
    files.push((
        "channels.html".into(),
        include_str!("signals.html")
            .replace("@ROWS@", &serde_json::to_string(&(batch, rows))?)
            .into_bytes(),
    ));
    Ok(())
}
pub(super) fn collect(report: &mut Report, id: &str, rows: &mut Vec<Row>) {
    if let Some(v) = &mut report.viewer {
        for mut row in v.rows.drain(..) {
            row.sample = id.to_owned();
            rows.push(row);
        }
    }
}
