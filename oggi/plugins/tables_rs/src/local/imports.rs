use super::*;
use crate::analysis::{finish, num, svg};
mod bwa;
mod cpc;
mod crosswalk;
mod gfa;
mod hisat;
mod magic;
pub(crate) mod mcscan;
mod qtl;
mod ranbow;
pub(super) mod restore;
mod wgdi;
type Table = csv::Writer<Vec<u8>>;

type Lens = BTreeMap<String, (u64, u64, usize)>;
fn lens(contents: &str) -> Result<Lens> {
    let mut data = BTreeMap::new();
    for line in contents
        .lines()
        .filter(|s| !s.trim().is_empty() && !s.starts_with('#'))
    {
        let x: Vec<_> = line.split_whitespace().collect();
        if x.len() != 3 {
            return Err("Expected three lens columns".into());
        }
        let len = x[1].parse::<u64>()?;
        if len == 0
            || data
                .insert(x[0].into(), (len, x[2].parse()?, data.len()))
                .is_some()
        {
            return Err("Duplicate label or zero length".into());
        }
    }
    if data.is_empty() {
        return Err("No lens records".into());
    }
    Ok(data)
}
fn compare(a: &Lens, b: &Lens, w: &mut Table) -> Result<()> {
    w.write_record([
        "chrom",
        "length_a",
        "length_b",
        "length_delta",
        "count_a",
        "count_b",
        "count_delta",
    ])?;
    for id in a.keys().chain(b.keys()).collect::<BTreeSet<_>>() {
        let x = a.get(id);
        let y = b.get(id);
        let mut row = vec![id.clone()];
        for second in [false, true] {
            let select = |p: &(u64, u64, usize)| if second { p.1 } else { p.0 };
            for p in [x, y] {
                row.push(p.map_or("NA".into(), |p| select(p).to_string()))
            }
            row.push(x.zip(y).map_or("NA".into(), |(x, y)| {
                (i128::from(select(y)) - i128::from(select(x))).to_string()
            }))
        }
        w.write_record(row)?;
    }
    Ok(())
}
fn blocks(data: &str, w: &mut Table) -> Result<()> {
    w.write_record(["block", "pair", "orientation", "anchors"])?;
    visit_blocks(data, |id, pair, orientation, anchors| {
        w.write_record([id, pair, orientation, &anchors.len().to_string()])?;
        Ok(())
    })
}
pub(crate) fn visit_blocks<'a>(
    data: &'a str,
    mut visit: impl FnMut(&'a str, &'a str, &'a str, &[&'a str]) -> Result<()>,
) -> Result<()> {
    let mut block: Option<(&str, &str, &str, usize)> = None;
    let mut anchors = Vec::new();
    let mut ids = BTreeSet::new();
    for line in data.lines().map(str::trim).chain(["## Alignment END"]) {
        if let Some(rest) = line.strip_prefix("## Alignment ") {
            if let Some((id, pair, orientation, n)) = block.take() {
                if anchors.len() != n {
                    return Err("Anchor count mismatch".into());
                }
                visit(id, pair, orientation, &anchors)?;
            }
            if rest == "END" {
                continue;
            }
            let tokens: Vec<_> = rest.split_whitespace().collect();
            let id = tokens
                .first()
                .ok_or("No block label")?
                .trim_end_matches(':');
            let n = tokens
                .iter()
                .find_map(|t| t.strip_prefix("N="))
                .ok_or("No N")?
                .parse::<usize>()?;
            let pair = *tokens
                .iter()
                .find(|t| t.contains('&'))
                .ok_or("Missing pair")?;
            let sign = *tokens.last().ok_or("Missing orientation")?;
            if !matches!(sign, "plus" | "minus") || !ids.insert(id) || n == 0 {
                return Err("Invalid block".into());
            }
            block = Some((id, pair, sign, n));
            anchors.clear();
        } else if !line.is_empty() && !line.starts_with('#') {
            if block.is_none() || !line.contains(':') {
                return Err("Invalid anchor row".into());
            }
            anchors.push(line);
        }
    }
    if ids.is_empty() {
        return Err("No collinearity blocks".into());
    }
    Ok(())
}
fn coords(data: &str, w: &mut Table) -> Result<()> {
    let mut pairs = BTreeMap::new();
    for line in data.lines().filter(|x| !x.trim().is_empty()) {
        let r: Vec<_> = line.split('\t').collect();
        if r.len() < 9 {
            return Err("Expected tab-delimited show-coords data".into());
        }
        let (a, b, c, d) = (
            r[0].parse::<u64>()?,
            r[1].parse::<u64>()?,
            r[2].parse::<u64>()?,
            r[3].parse::<u64>()?,
        );
        if a.min(b).min(c).min(d) == 0 || !(0.0..=100.).contains(&num(r[6])?) {
            return Err("Invalid endpoints or identity".into());
        }
        let row = pairs
            .entry((r[r.len() - 2], r[r.len() - 1]))
            .or_insert([0u128; 4]);
        row[0] += 1;
        row[1] += u128::from((a < b) != (c < d));
        row[2] += u128::from(a.abs_diff(b)) + 1;
        row[3] += u128::from(c.abs_diff(d)) + 1;
    }
    if pairs.is_empty() {
        return Err("Empty coordinates".into());
    }
    w.write_record([
        "reference",
        "query",
        "rows",
        "reverse",
        "reference_span_sum",
        "query_span_sum",
    ])?;
    for ((a, b), r) in pairs {
        w.write_record(
            [a.to_string(), b.to_string()]
                .into_iter()
                .chain(r.map(|k| k.to_string())),
        )?
    }
    Ok(())
}
fn scores(data: &str, w: &mut Table) -> Result<()> {
    let mut groups = BTreeMap::new();
    for line in data
        .lines()
        .map(str::trim)
        .filter(|s| !s.is_empty() && !s.starts_with('#'))
    {
        let r: Vec<_> = line.split_whitespace().collect();
        let (key, x) = {
            if !matches!(r.len(), 8 | 9) {
                return Err("Expected CPC2 table".into());
            }
            (r[r.len() - 1], r[1].parse::<u64>()? as f64)
        };
        let row = groups.entry(key).or_insert((0usize, 0., x, x));
        row.0 += 1;
        row.1 += x;
        row.2 = row.2.min(x);
        row.3 = row.3.max(x);
    }
    if groups.is_empty() {
        return Err("No report rows".into());
    }
    w.write_record(["label", "rows", "mean_length", "min", "max"])?;
    for (k, (n, sum, min, max)) in groups {
        if !sum.is_finite() {
            return Err("Overflow".into());
        }
        w.write_record([
            k,
            &n.to_string(),
            &(sum / n as f64).to_string(),
            &min.to_string(),
            &max.to_string(),
        ])?
    }
    Ok(())
}
fn delta(path: &str, out: &mut impl Write) -> Result<()> {
    let mut data = BTreeMap::new();
    for r in rows(path, &["chrom", "position", "delta"])? {
        let x = num(&r[1])?;
        let y = num(&r[2])?;
        if x < 0. || y.abs() > 1. {
            return Err("Expected position >= 0 and -1 <= delta <= 1".into());
        }
        data.entry(r[0].clone())
            .or_insert_with(Vec::new)
            .push((x, y));
    }
    let mut s = svg(
        "Delta by group · independent x scales",
        1000,
        95 + data.len() * 185,
    );
    for (i, (id, points)) in data.iter().enumerate() {
        let y0 = 140. + i as f64 * 185.;
        let xmax = points.iter().map(|p| p.0).fold(1., f64::max);
        write!(
            s,
            r##"<text x="30" y="{y0}">{}</text><path d="M120 {y0}H950" stroke="#738589"/><text x="950" y="{}" text-anchor="end">0 – {xmax}</text>"##,
            xml(id),
            y0 + 81.
        )?;
        for &(x, y) in points {
            write!(
                s,
                r##"<circle cx="{}" cy="{}" r="4" fill="{}"><title>{x} · {y}</title></circle>"##,
                120. + 830. * (x / xmax),
                y0 - 62. * y,
                if y >= 0. { "#007968" } else { "#b55233" }
            )?;
        }
    }
    out.write_all(&finish(s))?;
    Ok(())
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    let mut w = writer();
    match op {
        "family-members" => return super::families::run(v, path, out),
        "ena-transfer" => return super::ena::run(v, path, out),
        "lens-compare" => {
            if matches!(v["fusion-mode"].as_str(), Some("shared" | "counts")) {
                return wgdi::fusion::run(v, path, out);
            }
            if v["classify-blocks"] == true {
                return wgdi::classify::run(v, path, out);
            }
            if v["karyotype"] == true {
                return wgdi::karyotype(v, path, out);
            }
            if v["peak-fit"] == "figure" {
                return wgdi::figure::run(v, path, out);
            }
            if matches!(v["peak-fit"].as_str(), Some("histogram" | "gaussian")) {
                return wgdi::fit::run(v, path, out);
            }
            let (a, ga) = wgdi::source(v, path, "a")?;
            if v["circos"] == true {
                return wgdi::circos(v, &a, &ga, out);
            }
            if let Some(matrix) = v["alignment"].as_str().filter(|s| !s.is_empty()) {
                return wgdi::retention(v, matrix, &a, &ga, out);
            }
            let (b, gb) = wgdi::source(v, field(v, "other")?, "b")?;
            compare(&a, &b, &mut w)?;
            if let Some(hits) = v["hits"].as_str().filter(|x| !x.is_empty()) {
                return wgdi::ranked(v, hits, (&a, &ga), (&b, &gb), w.into_inner()?, out);
            }
            if let Some(file) = v["blocks"].as_str().filter(|s| !s.is_empty()) {
                return wgdi::plot(v, file, (&a, &ga), (&b, &gb), w.into_inner()?, out);
            }
        }
        "collinearity-table" if v["positions"].as_str().is_some_and(|s| !s.is_empty()) => {
            return mcscan::run(v, path, true, out)
        }
        "collinearity-table" => blocks(&text(path)?, &mut w)?,
        "bwa-map" => return magic::run(op, v, path, None, out),
        "restore-sam" | "restore-gff" => return restore::run(op, v, path, out),
        "motif-crosswalk" => return crosswalk::run(v, path, out),
        "ranbow-eval" => return ranbow::run(v, path, out),
        "gfa-view" => return gfa::run(path, v, out),
        "coords-summary" if v["other"].as_str().is_some_and(|x| !x.is_empty()) => {
            return super::comparisons::compute(v, path, false, out)
        }
        "coords-summary" => coords(&text(path)?, &mut w)?,
        "coding-summary" if v["predict"] == true => return cpc::run(v, path, out),
        "coding-summary" => scores(&text(path)?, &mut w)?,
        "delta-view" if v["mode"].as_str().is_some_and(|s| s != "delta") => {
            return qtl::report(v, path, out)
        }
        "delta-view" => return delta(path, out),
        _ => return Err("Unknown import".into()),
    }
    out.write_all(&w.into_inner()?)?;
    Ok(())
}
