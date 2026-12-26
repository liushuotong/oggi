// WGDI 0.75 table-only shared_fusion and fusions_detection.
use super::*;
use classify::{track, Track};
type Rows = Vec<(String, Vec<u8>)>;

fn columns<const N: usize>(header: &csv::StringRecord, keys: [&str; N]) -> Result<[usize; N]> {
    let mut index = [0; N];
    for (slot, key) in index.iter_mut().zip(keys) {
        *slot = header
            .iter()
            .position(|x| x == key)
            .ok_or_else(|| format!("Missing blockinfo column {key}"))?;
    }
    Ok(index)
}
fn filtered(lens: Lens, keep: &BTreeSet<String>) -> Result<Vec<u8>> {
    let mut lines: Vec<_> = lens.into_iter().filter(|(k, _)| keep.contains(k)).collect();
    lines.sort_by_key(|(_, v)| v.2);
    let mut out = writer();
    for (chr, (length, count, _)) in lines {
        out.serialize((chr, length, count))?
    }
    Ok(out.into_inner()?)
}
fn span(track: &Track, chr: &str, a: &str, b: &str, budget: &mut usize) -> Result<(usize, u64)> {
    let a = a.parse::<u64>()?;
    let b = b.parse::<u64>()?;
    let (lo, hi) = (a.min(b), a.max(b));
    let Some(list) = track.get(chr) else {
        return Ok((0, 0));
    };
    *budget = budget
        .checked_sub(list.len())
        .ok_or("Over 50000000 comparisons")?;
    let mut hits = 0;
    let mut best = 0;
    // Endpoint contact counts as a candidate, but contributes zero overlap.
    for s in list.iter().filter(|s| s.start <= hi && s.end >= lo) {
        hits += 1;
        let inside = hi.min(s.end) - lo.max(s.start);
        best = best.max(inside.min(hi - lo - inside) + 1);
    }
    Ok((hits, if hits > 1 { best } else { 0 }))
}
fn positions(file: &str) -> Result<BTreeMap<String, u64>> {
    let mut points = BTreeMap::new();
    for (i, line) in text(file)?.lines().enumerate() {
        if line.trim().is_empty() {
            continue;
        }
        let v: Vec<_> = line.split('\t').collect();
        if i >= 50000 || v.len() < 3 || v[0].trim().is_empty() {
            return Err(
                "Expected ancestor rows with at least three columns, up to 50000 rows".into(),
            );
        }
        v[1].parse::<u64>()?;
        // Upstream uses the first observed third-column value per chromosome.
        points.entry(v[0].to_owned()).or_insert(v[2].parse()?);
    }
    if points.is_empty() {
        return Err("Empty ancestor table".into());
    }
    Ok(points)
}
fn counts(
    v: &Value,
    rows: Vec<Vec<String>>,
    h: &csv::StringRecord,
    output: &mut Table,
) -> Result<Rows> {
    let [c, a, b, t, d, orders] =
        columns(h, ["chr1", "start1", "end1", "chr2", "density2", "block2"])?;
    let points = positions(field(v, "ancestor-top")?)?;
    let min = v["fusion-side"]
        .as_u64()
        .filter(|x| *x > 0)
        .ok_or("Invalid minimum side count")?;
    let density = v["fusion-density"]
        .as_f64()
        .filter(|x| (0.0..=1.0).contains(x))
        .ok_or("Invalid fusion density")?;
    let mut groups = BTreeMap::<String, Vec<(u64, u64, Vec<String>)>>::new();
    let mut audit = writer();
    audit.write_record(["record", "status", "position", "less", "equal", "greater"])?;
    for (i, mut r) in rows.into_iter().enumerate() {
        let value = r[d].parse::<f64>()?;
        if !(0.0..=1.0).contains(&value) {
            return Err("Invalid density2".into());
        }
        let Some(&pos) = points.get(&r[t]) else {
            audit.serialize((i + 1, "unknown_chromosome", "", "", "", ""))?;
            continue;
        };
        if value < density {
            audit.serialize((i + 1, "low_density", pos, "", "", ""))?;
            continue;
        }
        let mut sides = [0u64; 3];
        for part in r[orders].split('_') {
            let n = part.parse::<u64>()?;
            sides[if n < pos {
                0
            } else if n == pos {
                1
            } else {
                2
            }] += 1;
        }
        let [less, equal, greater] = sides;
        let keep = less >= min && greater >= min;
        audit.serialize((
            i + 1,
            if keep { "kept" } else { "short_side" },
            pos,
            less,
            equal,
            greater,
        ))?;
        if keep {
            r.extend([greater.to_string(), less.to_string()]);
            groups
                .entry(r[t].clone())
                .or_default()
                .push((r[a].parse()?, r[b].parse()?, r));
        }
    }
    let mut summary = writer();
    summary.write_record(["chr2", "position", "blocks", "non_overlapping"])?;
    for (chr, group) in groups {
        let mut by_left = BTreeMap::<&str, Vec<(u64, u64)>>::new();
        for (start, end, row) in &group {
            output.write_record(row)?;
            by_left.entry(&row[c]).or_default().push((*start, *end));
        }
        let mut count = 0;
        for intervals in by_left.values_mut() {
            intervals.sort_by_key(|p| p.0);
            let mut last = None;
            for &(start, end) in intervals.iter() {
                if last.is_none_or(|limit| start > limit) {
                    count += 1;
                    last = Some(end);
                }
            }
        }
        summary.serialize((&chr, points[&chr], group.len(), count))?;
    }
    Ok(vec![
        ("audit.tsv".into(), audit.into_inner()?),
        ("counts.tsv".into(), summary.into_inner()?),
    ])
}
fn shared(
    v: &Value,
    path: &str,
    rows: Vec<Vec<String>>,
    h: &csv::StringRecord,
    output: &mut Table,
) -> Result<Rows> {
    let [l, a, b, t, c, d] = columns(h, ["chr1", "start1", "end1", "chr2", "start2", "end2"])?;
    let left = track(field(v, "ancestor-left")?)?;
    let top = track(field(v, "ancestor-top")?)?;
    let lens1 = lens(&text(path)?)?;
    let lens2 = lens(&text(field(v, "other")?)?)?;
    let min = v["fusion-length"]
        .as_u64()
        .ok_or("Expected shared length")?;
    let (mut x, mut y) = (BTreeSet::new(), BTreeSet::new());
    let mut audit = writer();
    audit.write_record([
        "record",
        "status",
        "segments1",
        "segments2",
        "break_length1",
        "break_length2",
    ])?;
    let mut budget = 50_000_000;
    for (i, mut r) in rows.into_iter().enumerate() {
        let (n, u) = span(&left, &r[l], &r[a], &r[b], &mut budget)?;
        let (m, w) = span(&top, &r[t], &r[c], &r[d], &mut budget)?;
        let status = if !left.contains_key(&r[l]) || !top.contains_key(&r[t]) {
            "unknown_chromosome"
        } else if n < 2 || m < 2 {
            "single_or_no_segment"
        } else if u < min || w < min {
            "short_span"
        } else {
            x.insert(r[l].clone());
            y.insert(r[t].clone());
            r.extend(["1".into(), "1".into(), u.to_string(), w.to_string()]);
            output.write_record(r)?;
            "kept"
        };
        audit.serialize((i + 1, status, n, m, u, w))?;
    }
    Ok(vec![
        ("audit.tsv".into(), audit.into_inner()?),
        ("left.lens".into(), filtered(lens1, &x)?),
        ("top.lens".into(), filtered(lens2, &y)?),
    ])
}
pub(in super::super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let both = v["fusion-mode"] == "shared";
    let file = if both { field(v, "blocks")? } else { path };
    let mut reader = csv::Reader::from_reader(crate::input(file)?);
    let original = reader.headers()?.clone();
    let extra: &[&str] = if both {
        &[
            "breakpoints1",
            "breakpoints2",
            "break_length1",
            "break_length2",
        ]
    } else {
        &["greater", "less"]
    };
    if original.iter().any(|x| x.trim().is_empty())
        || original.iter().collect::<BTreeSet<_>>().len() != original.len()
    {
        return Err("Duplicate or empty blockinfo header".into());
    }
    let mut h = csv::StringRecord::new();
    let mut keep = Vec::new();
    for (i, key) in original.iter().enumerate() {
        if !extra.contains(&key) {
            keep.push(i);
            h.push_field(key)
        }
    }
    let [c, t] = columns(&h, ["chr1", "chr2"])?;
    let mut rows = Vec::new();
    let mut budget = 128usize << 20;
    for row in reader.records() {
        let row = row?;
        budget = budget
            .checked_sub(row.as_slice().len() + row.len() * 24)
            .ok_or("Block table exceeds memory limit")?;
        if rows.len() >= 500000 || row[keep[c]].trim().is_empty() || row[keep[t]].trim().is_empty()
        {
            return Err("Invalid chromosome or over 500000 blocks".into());
        }
        rows.push(keep.iter().map(|&i| row[i].to_owned()).collect());
    }
    if rows.is_empty() {
        return Err("Empty block table".into());
    }
    let mut csv = csv::Writer::from_writer(Vec::new());
    csv.write_record(h.iter().chain(extra.iter().copied()))?;
    let mut result = if both {
        shared(v, path, rows, &h, &mut csv)?
    } else {
        counts(v, rows, &h, &mut csv)?
    };
    result.push(("filtered.csv".into(), csv.into_inner()?));
    archive(result, out)
}
