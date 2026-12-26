// The full-table baseline is independent of pagination and browser filters.
// Encode extrema as strings to keep integer identifiers exact across JSON.
use super::*;
#[derive(Default, serde::Serialize, Clone)]
struct Stats(usize, Option<usize>, Option<String>, Option<String>);

impl Stats {
    fn number<T: PartialOrd + Default + std::str::FromStr>(&mut self, s: &str) -> Result<()> {
        let parse = |s: &str| s.parse::<T>().map_err(|_| "Invalid numeric review field");
        let x = parse(s)?;
        *self.1.get_or_insert(0) += usize::from(x == T::default());
        if self
            .2
            .as_deref()
            .map(parse)
            .transpose()?
            .is_none_or(|v| x < v)
        {
            self.2 = Some(s.into());
        }
        if self
            .3
            .as_deref()
            .map(parse)
            .transpose()?
            .is_none_or(|v| x > v)
        {
            self.3 = Some(s.into());
        }
        Ok(())
    }
}
pub(super) fn baseline(data: &[u8], kinds: &str) -> Result<String> {
    let mut stats = vec![Stats::default(); kinds.len()];
    let mut table = csv::ReaderBuilder::new().delimiter(b'\t').from_reader(data);
    for record in table.records() {
        for ((stat, k), s) in stats.iter_mut().zip(kinds.bytes()).zip(&record?) {
            if s.is_empty() {
                continue;
            }
            stat.0 += 1;
            match k {
                b'i' => stat.number::<i128>(s)?,
                b'f' => stat.number::<f64>(s)?,
                _ => {}
            }
        }
    }
    Ok(crate::local::base64(&serde_json::to_vec(&stats)?))
}
