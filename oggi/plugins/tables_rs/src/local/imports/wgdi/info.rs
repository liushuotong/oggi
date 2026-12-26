// WGDI 0.75 block_info on the emitted chains. Never estimate missing Ks.
use super::*;
use chains::Anchor;

type Values = BTreeMap<String, BTreeMap<String, f64>>;
fn load(v: &Value) -> Result<Values> {
    let mut pairs = Values::new();
    let Some(path) = v["pair-ks"].as_str().filter(|s| !s.is_empty()) else {
        return Ok(pairs);
    };
    let mut reader = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(crate::input(path)?);
    let h = reader.headers()?;
    let key = field(v, "ks-column")?;
    if matches!(key, "id1" | "id2" | "") {
        return Err("Expected a distinct Ks column".into());
    }
    let column = |name: &str| -> Result<usize> {
        let mut ids = h.iter().enumerate().filter(|(_, s)| *s == name);
        let (idx, _) = ids.next().ok_or_else(|| format!("Missing column {name}"))?;
        if ids.next().is_some() {
            return Err(format!("Duplicate column {name}").into());
        }
        Ok(idx)
    };
    let (a, b, k) = (column("id1")?, column("id2")?, column(key)?);
    let mut bytes = 0;
    for (i, row) in reader.records().enumerate() {
        let r = row?;
        bytes += r.as_slice().len();
        if i >= 2_000_000 || bytes > 128 << 20 || r[a].is_empty() || r[b].is_empty() {
            return Err(format!("Missing pair ID or oversized Ks table at row {}", i + 2).into());
        }
        let targets = pairs.entry(r[a].to_owned()).or_default();
        if !targets.contains_key(&r[b]) {
            targets.insert(r[b].to_owned(), num(&r[k])?);
        }
    }
    Ok(pairs)
}
pub(super) struct Info<'a> {
    hits: BTreeMap<&'a str, Vec<&'a str>>,
    limit: usize,
    values: Values,
    out: csv::Writer<Vec<u8>>,
    visits: usize,
}
impl<'a> Info<'a> {
    pub(super) fn new(
        v: &Value,
        groups: &BTreeMap<&'a str, Vec<usize>>,
        all: &[Hit<'a>],
    ) -> Result<Self> {
        let limit = v["info-repeat"]
            .as_u64()
            .filter(|n| (1..=100000).contains(n))
            .ok_or("Invalid blockinfo repeat limit")? as usize;
        let hits = groups
            .iter()
            .map(|(&q, idx)| (q, idx.iter().take(limit).map(|&i| all[i].target).collect()))
            .collect();
        let mut out = csv::Writer::from_writer(Vec::new());
        out.write_record("id chr1 chr2 start1 end1 start2 end2 pvalue length ks_median ks_average homo1 homo2 homo3 homo4 homo5 block1 block2 ks tandem_ratio density1 density2 class1 class2".split_whitespace())?;
        Ok(Self {
            hits,
            limit,
            values: load(v)?,
            out,
            visits: 0,
        })
    }
    fn ks(&self, a: &str, b: &str) -> f64 {
        [(a, b), (b, a)]
            .into_iter()
            .find_map(|(x, y)| self.values.get(x)?.get(y).copied().filter(|n| *n >= 0.))
            .unwrap_or(-1.)
    }
    pub(super) fn add(&mut self, id: usize, p: f64, points: Vec<&Anchor>) -> Result<()> {
        let first = points[0];
        let last = points[points.len() - 1];
        let n = points.len() as f64;
        let targets: BTreeMap<_, _> = points.iter().map(|a| (a.hit.target, a.b.pos)).collect();
        let mut ks = Vec::new();
        let mut sums = [0i64; 5];
        let (mut matched, mut queries, mut neighbors) = (0, 0, 0);
        for a in &points {
            let (q, t) = (a.hit.query, a.hit.target);
            ks.push(self.ks(q, t));
            let mut any = false;
            let near = &self.hits[q];
            self.visits += near.len();
            if self.visits > 100_000_000 {
                return Err("Blockinfo exceeds 100 million hit visits".into());
            }
            for (rank, &other) in near.iter().enumerate() {
                if other == t {
                    matched += 1;
                    for (i, s) in sums.iter_mut().enumerate() {
                        *s += if rank <= i {
                            1
                        } else if rank <= i + 5 {
                            0
                        } else {
                            -1
                        };
                    }
                } else if targets
                    .get(other)
                    .is_some_and(|pos| pos.abs_diff(a.b.pos) <= self.limit as u64)
                {
                    neighbors += 1;
                    any = true;
                }
            }
            queries += usize::from(any);
        }
        let ratio = queries as f64 / n * neighbors as f64 / (n + neighbors as f64);
        let homo = sums.map(|s| {
            if matched == 0 {
                -1.
            } else {
                s as f64 / matched as f64
            }
        });
        let mut usable: Vec<_> = ks.iter().copied().filter(|k| *k >= 0.).collect();
        let m = usable.len();
        let (median, avg) = if m == 0 {
            (-1., -1.)
        } else {
            let avg = usable.iter().sum::<f64>() / m as f64;
            usable.sort_by(f64::total_cmp);
            let mid = usable[(m - 1) / 2] * 0.5 + usable[m / 2] * 0.5;
            if !avg.is_finite() {
                return Err("Ks average overflow".into());
            }
            (mid, avg)
        };
        let (a, b, c, d) = (first.a.pos, last.a.pos, first.b.pos, last.b.pos);
        let mut row = vec![
            id.to_string(),
            first.a.chr.into(),
            first.b.chr.into(),
            a.to_string(),
            b.to_string(),
            c.to_string(),
            d.to_string(),
            p.to_string(),
            points.len().to_string(),
            median.to_string(),
            avg.to_string(),
        ];
        row.extend(homo.map(|f| f.to_string()));
        for left in [true, false] {
            row.push(
                points
                    .iter()
                    .map(|r| if left { r.a.pos } else { r.b.pos }.to_string())
                    .collect::<Vec<_>>()
                    .join("_"),
            )
        }
        row.push(ks.iter().map(f64::to_string).collect::<Vec<_>>().join("_"));
        row.extend(
            [
                ratio,
                n / (a.abs_diff(b) + 1) as f64,
                n / (c.abs_diff(d) + 1) as f64,
                0.,
                0.,
            ]
            .map(|f| f.to_string()),
        );
        self.out.write_record(row)?;
        if self.out.get_ref().len() > 128 << 20 {
            return Err("Blockinfo exceeds 128 MiB".into());
        }
        Ok(())
    }
    pub(super) fn finish(self) -> Result<Vec<u8>> {
        Ok(self.out.into_inner()?)
    }
}
