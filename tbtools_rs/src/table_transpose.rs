use crate::Result;
use csv::{ReaderBuilder, StringRecord, WriterBuilder};

pub(crate) fn read(data: &str) -> Result<Vec<StringRecord>> {
    let rows = ReaderBuilder::new()
        .delimiter(b'\t')
        .has_headers(false)
        .from_reader(data.as_bytes())
        .records()
        .collect::<std::result::Result<Vec<_>, _>>()?;
    if rows.is_empty() {
        return Err("Empty TSV".into());
    }
    Ok(rows)
}
pub fn run(data: &str) -> Result<Vec<u8>> {
    let rows = read(data)?;
    let mut w = WriterBuilder::new()
        .delimiter(b'\t')
        .from_writer(Vec::new());
    for i in 0..rows[0].len() {
        w.write_record(rows.iter().map(|r| &r[i]))?;
    }
    Ok(w.into_inner()?)
}
#[test]
fn quoted_cell() {
    let data = "id\tx\na\t\"b\tc\"\n";
    assert_eq!(
        run(std::str::from_utf8(&run(data).unwrap()).unwrap()).unwrap(),
        data.as_bytes()
    );
}
