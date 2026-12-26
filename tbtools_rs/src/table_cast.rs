use crate::{table_transpose::read, Result};
use csv::WriterBuilder;
use std::collections::{HashMap, HashSet};
pub fn run(data: &str, header: bool) -> Result<Vec<u8>> {
    let rows = read(data)?;
    let data_rows = &rows[usize::from(header)..];
    if data_rows.is_empty() {
        return Err("Expected at least one value".into());
    }
    let mut w = WriterBuilder::new()
        .delimiter(b'\t')
        .from_writer(Vec::new());
    if rows[0].len() != 3 {
        return Err("Cast requires exactly three columns".into());
    }
    let mut keys = Vec::new();
    let mut cols = Vec::new();
    let mut seen = HashSet::new();
    let mut fields = HashSet::new();
    let mut cells = HashMap::new();
    for row in data_rows {
        let (x, y) = (&row[0], &row[1]);
        if x.trim().is_empty() || y.trim().is_empty() || cells.insert((x, y), &row[2]).is_some() {
            return Err("Missing key or duplicate cell".into());
        }
        if seen.insert(x) {
            keys.push(x)
        }
        if fields.insert(y) {
            cols.push(y)
        }
    }
    if keys.len().saturating_mul(cols.len()) > 10_000_000 {
        return Err("Pivot exceeds 10 million cells".into());
    }
    let key_label = if header { &rows[0][0] } else { "" };
    w.write_record(std::iter::once(key_label).chain(cols.iter().copied()))?;
    for x in keys {
        w.write_record(
            std::iter::once(x).chain(
                cols.iter()
                    .map(|&y| cells.get(&(x, y)).copied().unwrap_or("")),
            ),
        )?
    }

    Ok(w.into_inner()?)
}
#[test]
fn round_trip() {
    let wide = "id\tx\ty\na\t1\t2\nb\t\t4\n";
    let long = crate::table_melt::run(wide).unwrap();
    assert_eq!(
        run(std::str::from_utf8(&long).unwrap(), true).unwrap(),
        wide.as_bytes()
    );
}
