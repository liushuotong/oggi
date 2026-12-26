use crate::{table_transpose::read, Result};
use csv::WriterBuilder;
use std::collections::HashSet;
fn unique<'a>(mut iter: impl Iterator<Item = &'a str>) -> bool {
    let mut seen = HashSet::new();
    iter.all(|s| !s.trim().is_empty() && seen.insert(s))
}
pub fn run(data: &str) -> Result<Vec<u8>> {
    let rows = read(data)?;
    let head = &rows[0];
    if rows.len() < 2
        || head.len() < 2
        || !unique(head.iter().skip(1))
        || !unique(rows[1..].iter().map(|r| &r[0]))
    {
        return Err("Expected unique row and column labels and at least one value".into());
    }
    let mut w = WriterBuilder::new()
        .delimiter(b'\t')
        .from_writer(Vec::new());
    w.write_record([&head[0], "variable", "value"])?;
    for row in &rows[1..] {
        for i in 1..head.len() {
            w.write_record([&row[0], &head[i], &row[i]])?;
        }
    }
    Ok(w.into_inner()?)
}
#[test]
fn duplicate_id() {
    assert!(run("id\tx\na\t1\na\t2").is_err());
}
