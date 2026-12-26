//! Plot existing WGDI blockinfo pairs in order coordinates, preserving lens order.
use super::*;

struct Axis<'a> {
    spans: BTreeMap<&'a str, (u64, u64)>,
    total: u64,
}
impl<'a> Axis<'a> {
    fn draw(lens: &'a Lens, horizontal: bool, top_band: bool, s: &mut String) -> Result<Self> {
        let mut rows: Vec<_> = lens.iter().collect();
        rows.sort_by_key(|(_, r)| r.2);
        let total = rows
            .iter()
            .try_fold(0u64, |n, (_, r)| n.checked_add(r.1))
            .ok_or("Order sum overflow")?;
        if total == 0 {
            return Err("No positive order counts".into());
        }
        let mut spans = BTreeMap::new();
        let mut offset = 0;
        for (name, &(_, size, _)) in rows {
            if size == 0 {
                continue;
            }
            spans.insert(name.as_str(), (offset, size));
            let width = 720. * size as f64 / total as f64;
            let start = 100. + 720. * offset as f64 / total as f64;
            let mid = start + width / 2.;
            let (x, y, dx, dy, tx, ty) = if horizontal {
                (start, 100., 0, 720, mid, if top_band { 80. } else { 89. })
            } else {
                (100., start, 720, 0, 62., mid + 4.)
            };
            write!(s, r##"<path d="M{x} {y}l{dx} {dy}" stroke="#cbd5df"/>"##)?;
            if width >= 16. {
                write!(
                    s,
                    r#"<text x="{tx}" y="{ty}" text-anchor="middle" font-size="11">{}</text>"#,
                    xml(name)
                )?;
            }
            offset += size;
        }
        Ok(Self { spans, total })
    }
    fn coord(&self, name: &str, i: u64) -> Result<f64> {
        let &(offset, count) = self
            .spans
            .get(name)
            .ok_or_else(|| format!("Unknown or empty chromosome {name}"))?;
        if i == 0 || i > count {
            return Err(format!("Order {i} outside {name}").into());
        }
        Ok((offset + i) as f64 / self.total as f64)
    }
}
pub(super) fn plot(
    v: &Value,
    path: &str,
    (a, ga): (&Lens, &str),
    (b, gb): (&Lens, &str),
    lengths: Vec<u8>,
    out: &mut impl Write,
) -> Result<()> {
    let mut files = if v["correspondence"] == true {
        correspondence::select(v, crate::input(path)?, a, b, true)?
    } else if v["make-alignment"] == true && v["ks-peaks"] != true {
        vec![]
    } else {
        ks_files(v, crate::input(path)?, a, b, false)?
    };
    if v["ks-peaks"] == true && v["correspondence"] != true {
        files.extend(peaks::report(v, crate::input(path)?)?);
    }
    if v["make-alignment"] == true {
        let extra =
            if let Some((_, bytes)) = files.iter().find(|(name, _)| name == "correspondence.csv") {
                ranked::matrix::build(v, bytes.as_slice(), (a, ga), (b, gb))?
            } else {
                ranked::matrix::build(v, crate::input(path)?, (a, ga), (b, gb))?
            };
        files.extend(extra);
    }
    files.insert(0, ("lengths.tsv".into(), lengths));
    archive(files, out)
}
fn ks_files(
    v: &Value,
    source: impl std::io::Read,
    a: &Lens,
    b: &Lens,
    inline: bool,
) -> Result<Vec<(String, Vec<u8>)>> {
    let min = v["min-pairs"]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or("Expected positive min-pairs")?;
    let p = v["max-p"]
        .as_f64()
        .filter(|p| *p > 0. && *p <= 1.)
        .ok_or("Expected max-p in (0,1]")?;
    let max = v["max-ks"]
        .as_f64()
        .filter(|n| n.is_finite() && *n > 0.)
        .ok_or("Expected positive max-ks")?;
    let mut s = svg("WGDI · Ks by gene order", 960, 880);
    s.push_str(r##"<text x="100" y="65">B →</text><text x="24" y="95">A ↓</text><rect x="100" y="100" width="720" height="720" fill="#f8fafc" stroke="#cbd5df"/><defs><linearGradient id="ks" x2="0%" y2="100%"><stop stop-color="#125aac"/><stop offset="100%" stop-color="#ef5a2a"/></linearGradient></defs><rect x="855" y="150" width="16" height="360" fill="url(#ks)"/><text x="855" y="132">Ks</text><text x="879" y="155">0</text>"##);
    write!(s, r#"<text x="879" y="510">{max}</text>"#)?;
    let y = Axis::draw(a, false, false, &mut s)?;
    let x = Axis::draw(b, true, false, &mut s)?;
    let mut csv = csv::ReaderBuilder::new()
        .trim(csv::Trim::All)
        .from_reader(source);
    let h = csv.headers()?;
    let mut idx = [0; 7];
    for (i, key) in ["chr1", "chr2", "length", "pvalue", "block1", "block2", "ks"]
        .iter()
        .enumerate()
    {
        if h.iter().filter(|t| t == key).count() != 1 {
            return Err(format!("Expected one {key} column").into());
        }
        idx[i] = h.iter().position(|t| t == *key).unwrap();
    }
    let [ca, cb, len, pv, aa, bb, ks] = idx;
    let mut points = writer();
    points.write_record(["record", "chr1", "order1", "chr2", "order2", "ks", "x", "y"])?;
    let mut audit = writer();
    audit.write_record([
        "record",
        "length",
        "pvalue",
        "filtered_block",
        "outside_ks",
        "duplicate",
        "plotted",
    ])?;
    let mut seen = BTreeSet::new();
    for (i, row) in csv.records().enumerate() {
        let r = row?;
        let n = r[len].parse::<u64>()?;
        let prob = r[pv].parse::<f64>()?;
        if n == 0 || !(0.0..=1.).contains(&prob) {
            return Err("Invalid block length or pvalue".into());
        }
        let lists = [&r[aa], &r[bb], r[ks].strip_prefix('_').unwrap_or(&r[ks])];
        if lists.iter().any(|l| l.split('_').count() as u64 != n) {
            return Err(format!("Mismatched block arrays in record {}", i + 1).into());
        }
        let skip = n < min || prob >= p;
        let (mut outside, mut duplicate, mut plotted) = (0u64, 0u64, 0u64);
        for ((ia, ib), k) in lists[0]
            .split('_')
            .zip(lists[1].split('_'))
            .zip(lists[2].split('_'))
        {
            let (ia, ib, k) = (ia.parse::<u64>()?, ib.parse::<u64>()?, k.parse::<f64>()?);
            let (u, t) = (x.coord(&r[cb], ib)?, y.coord(&r[ca], ia)?);
            if !k.is_finite() {
                return Err("Invalid Ks".into());
            }
            if skip {
                continue;
            }
            if k < 0. || k > max {
                outside += 1;
                continue;
            }
            if !seen.insert((
                r[ca].to_owned(),
                ia,
                r[cb].to_owned(),
                ib,
                k.abs().to_bits(),
            )) {
                duplicate += 1;
                continue;
            }
            plotted += 1;
            points.serialize((i + 1, &r[ca], ia, &r[cb], ib, k, u, t))?;
            let f = k / max;
            write!(
                s,
                r#"<circle cx="{:.3}" cy="{:.3}" r="2.5" fill="rgb({},90,{})"><title>{} {} · {} {} · Ks {k}</title></circle>"#,
                100. + 720. * u,
                100. + 720. * t,
                (18. + 221. * f).round(),
                (172. - 130. * f).round(),
                xml(&r[ca]),
                ia,
                xml(&r[cb]),
                ib
            )?;
        }
        audit.serialize((i + 1, n, prob, skip, outside, duplicate, plotted))?;
    }
    if !inline && seen.is_empty() && v["ks-peaks"] != true {
        return Err("No points after filtering".into());
    }
    write!(
        s,
        r#"<text x="100" y="852">{} unique points · length ≥ {min} · P &lt; {p} · 0 ≤ Ks ≤ {max}</text>"#,
        seen.len()
    )?;
    Ok(vec![
        (
            (if inline {
                "ks-points.tsv"
            } else {
                "points.tsv"
            })
            .into(),
            points.into_inner()?,
        ),
        (
            (if inline {
                "ks-blocks.tsv"
            } else {
                "blocks.tsv"
            })
            .into(),
            audit.into_inner()?,
        ),
        ("ks.svg".into(), finish(s)),
    ])
}
pub(super) mod classify;
mod correspondence;
pub(super) mod figure;
pub(super) mod fit;
pub(super) mod fusion;
mod peaks;
mod ranked;
pub(super) use ranked::{circos, karyotype, ranked, retention, source};
