// Count only recorded identifiers, independently in each report.
// "source" keys retain the database. "linked" keys use explicit IPR links.
use super::*;
type Key = (&'static str, String, String);
pub(super) struct Counts {
    width: usize,
    rows: BTreeMap<Key, Vec<u32>>,
}
impl Counts {
    pub(super) fn new(width: usize) -> Self {
        Self {
            width,
            rows: BTreeMap::new(),
        }
    }
    pub(super) fn add(&mut self, column: usize, bytes: &[u8]) -> Result<()> {
        // Batch::report emits rows grouped by ID in sorted order. Reset on each
        // new ID so repeated locations, fragments and links count just once.
        let mut current = String::new();
        let mut seen = BTreeSet::new();
        for record in table(bytes).records() {
            let row = record?;
            if current != row[0] {
                if current.as_str() > &row[0] {
                    return Err("Unsorted batch identifiers".into());
                }
                current = row[0].to_owned();
                seen.clear();
            }
            let mut count = |key: Key| -> Result<()> {
                if seen.insert(key.clone()) {
                    self.rows.entry(key).or_insert_with(|| vec![0; self.width])[column] += 1;
                    if self.rows.len() > 100_000 || self.rows.len() * self.width > 2_000_000 {
                        return Err("Entry matrix too large; split input reports".into());
                    }
                }
                Ok(())
            };
            count(("source", row[1].into(), row[2].into()))?;
            if !row[5].is_empty() {
                count(("linked", "interpro".into(), row[5].into()))?;
            }
        }
        Ok(())
    }
    pub(super) fn export(self) -> Result<Files> {
        let mut w = writer();
        let tags: Vec<_> = (1..=self.width).map(|n| format!("R{n:04}")).collect();
        w.write_record(
            ["basis", "database", "entry", "reports", "identifiers"]
                .into_iter()
                .chain(tags.iter().map(String::as_str)),
        )?;
        let mut data = Vec::new();
        for ((basis, db, entry), values) in self.rows {
            let n = values.iter().filter(|&&x| x > 0).count();
            let total = values.iter().map(|&x| x as u64).sum::<u64>();
            w.write_record(
                [
                    basis.to_string(),
                    db.clone(),
                    entry.clone(),
                    n.to_string(),
                    total.to_string(),
                ]
                .into_iter()
                .chain(values.iter().map(u32::to_string)),
            )?;
            data.push((basis, db, entry, n, total, values));
        }
        let json = serde_json::to_string(&(tags, data))?.replace('<', "\\u003c");
        let html = include_str!("matrix.html").replace("@DATA@", &json);
        Ok(vec![
            ("entry-matrix.tsv".into(), w.into_inner()?),
            ("matrix.html".into(), html.into_bytes()),
        ])
    }
}
