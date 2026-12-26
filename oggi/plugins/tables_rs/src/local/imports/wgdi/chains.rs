//! Order-based WGDI 0.75 genome comparison on the retained hit pairs.
//! Store one predecessor per point instead of copying each partial path.
use super::*;

pub(super) struct Anchor<'a> {
    pub hit: &'a Hit<'a>,
    pub a: &'a Gene<'a>,
    pub b: &'a Gene<'a>,
    pub grade: u64,
    pub x: f64,
    pub y: f64,
}
struct Block {
    score: u64,
    estimate: f64,
    indices: Vec<usize>,
}
struct Search {
    stable: bool,
    gap: u64,
    minimum: usize,
    cutoff: f64,
    remaining: usize,
}
impl Search {
    fn visit(&mut self) -> Result<()> {
        self.remaining = self.remaining.checked_sub(1).ok_or(
            "Chain search exceeds 100 million point visits; reduce ranks or split chromosome pairs",
        )?;
        Ok(())
    }
    fn find(&mut self, points: &[Anchor], times: &mut [u64], reverse: bool) -> Result<Vec<Block>> {
        let n = points.len();
        let mut order: Vec<_> = (0..n).collect();
        if reverse {
            order.sort_by_key(|&i| (std::cmp::Reverse(points[i].a.pos), points[i].b.pos));
        }
        let mut scores: Vec<_> = points.iter().map(|p| p.grade).collect();
        let mut prev = vec![None; n];
        let mut active = vec![false; n];
        for (k, &i) in order.iter().enumerate() {
            let p = &points[i];
            let (mut bound, mut last) = (self.gap, 0);
            for &j in &order[k + 1..] {
                self.visit()?;
                let q = &points[j];
                let da = p.a.pos.abs_diff(q.a.pos);
                if da >= self.gap {
                    break;
                }
                if da == 0 || q.b.pos <= p.b.pos {
                    continue;
                }
                let db = q.b.pos - p.b.pos;
                if db >= self.gap {
                    continue;
                }
                if db > bound && da > last {
                    break;
                }
                let gain = q.grade.saturating_sub(da + db);
                if gain > 0 && scores[i] + gain > scores[j] {
                    scores[j] = scores[i] + gain;
                    prev[j] = Some(i);
                    active[i] = true;
                    active[j] = true;
                    bound = bound.min(db);
                    last = da;
                }
            }
        }
        let mut ends: Vec<_> = (0..n).filter(|&i| active[i]).collect();
        if self.stable {
            ends.sort_by_key(|&i| std::cmp::Reverse(scores[i]));
        } else {
            // WGDI sorts the full frame descending, then drops unused endpoints.
            ends = (0..n).rev().collect();
            partition_order(&mut ends, &scores, 2 * n.ilog2());
            ends.reverse();
            ends.retain(|&i| active[i]);
        }
        let mut left = ends.len();
        let mut previous_len = 0;
        let mut results = Vec::new();
        for i in ends {
            if !active[i] {
                continue;
            }
            // The reference engine extracts paths of length >=3 first,
            // then filters final output by the requested minimum.
            if previous_len < 3 && left < 3 {
                break;
            }
            let mut path = Vec::new();
            let mut cursor = Some(i);
            let mut full = 0;
            while let Some(k) = cursor {
                self.visit()?;
                if active[k] {
                    path.push(k);
                }
                full += 1;
                cursor = prev[k];
            }
            previous_len = full;
            let m = path.len();
            if full < 3 || m * 5 <= full * 4 {
                active[i] = false;
                left -= 1;
                continue;
            }
            for &j in &path {
                active[j] = false;
            }
            left -= m;
            if !reverse {
                path.reverse();
            }
            let first = &points[path[0]];
            let last = &points[path[m - 1]];
            let (lo, hi) = (first.a.pos, last.a.pos);
            let (bottom, top) = (first.b.pos.min(last.b.pos), first.b.pos.max(last.b.pos));
            let mut count = 0usize;
            let mut weighted = 0u64;
            for k in points.partition_point(|p| p.a.pos < lo)..n {
                self.visit()?;
                let p = &points[k];
                if p.a.pos > hi {
                    break;
                }
                if (bottom..=top).contains(&p.b.pos) {
                    count += 1;
                    weighted += times[k];
                    times[k] += 1;
                }
            }
            let (a, b) = ((hi - lo + 1) as f64, (top - bottom + 1) as f64);
            let size = m as f64;
            let estimate = (1. - scores[i] as f64 / size / 50.) * (weighted as f64 - size + 1.)
                / count as f64
                * (a - size + 1.)
                * (b - size + 1.)
                / a
                / b;
            let estimate = (estimate * 10000.).round_ties_even() / 10000.;
            if m >= self.minimum && estimate <= self.cutoff {
                results.push(Block {
                    score: scores[i],
                    estimate,
                    indices: path,
                });
            }
        }
        Ok(results)
    }
}
type Files = Vec<(String, Vec<u8>)>;
pub(super) fn report(
    v: &Value,
    anchors: Vec<Anchor>,
    a: &Lens,
    b: &Lens,
    overlay: &str,
    mut stats: Option<info::Info>,
) -> Result<Files> {
    let mut search = Search {
        stable: v["stable-chains"] == true,
        gap: v["chain-gap"]
            .as_u64()
            .filter(|n| (2..=10000).contains(n))
            .ok_or("Invalid chain gap")?,
        minimum: v["chain-min"]
            .as_u64()
            .filter(|n| (3..=250000).contains(n))
            .ok_or("Invalid chain minimum")? as usize,
        cutoff: v["chain-p"]
            .as_f64()
            .filter(|x| (0.0..=1.).contains(x))
            .ok_or("Invalid chain estimate cutoff")?,
        remaining: 100_000_000,
    };
    let mut pairs = BTreeMap::new();
    for p in anchors {
        if [p.a.chr, p.b.chr, p.hit.query, p.hit.target]
            .iter()
            .any(|x| x.contains(char::is_whitespace))
            || p.a.chr.contains('&')
            || p.b.chr.contains('&')
        {
            return Err(
                "WGDI text requires whitespace-free IDs and chromosome names without &".into(),
            );
        }
        pairs
            .entry((p.a.chr, p.b.chr))
            .or_insert_with(Vec::new)
            .push(p);
    }
    let (mut blocks, mut members) = (writer(), writer());
    blocks.write_record([
        "block",
        "chr1",
        "chr2",
        "direction",
        "score",
        "estimated_p",
        "anchors",
        "start1",
        "end1",
        "start2",
        "end2",
    ])?;
    members.write_record([
        "block",
        "query",
        "order1",
        "target",
        "order2",
        "strand_product",
        "grade",
        "record",
    ])?;
    let mut raw = String::new();
    let mut fig = svg("WGDI · collinear blocks by gene order", 1030, 880);
    fig.push_str(r##"<text x="100" y="65">B →</text><text x="24" y="95">A ↓</text><rect x="100" y="100" width="720" height="720" fill="#f8fafc" stroke="#cbd5df"/><text x="845" y="156" fill="#00796b">● Plus</text><text x="845" y="184" fill="#be4a36">● Minus</text>"##);
    Axis::draw(a, false, false, &mut fig)?;
    Axis::draw(
        b,
        true,
        v["ancestor-top"].as_str().is_some_and(|s| !s.is_empty()),
        &mut fig,
    )?;
    fig.push_str(overlay);
    let mut id = 0;
    for ((ca, cb), mut points) in pairs {
        points.sort_by_key(|p| (p.a.pos, p.b.pos));
        let mut times = vec![1; points.len()];
        for reverse in [false, true] {
            let (direction, color) = if reverse {
                ("minus", "#be4a36")
            } else {
                ("plus", "#00796b")
            };
            for block in search.find(&points, &mut times, reverse)? {
                id += 1;
                let n = block.indices.len();
                let first = &points[block.indices[0]];
                let last = &points[block.indices[n - 1]];
                if let Some(info) = &mut stats {
                    info.add(
                        id,
                        block.estimate,
                        block.indices.iter().map(|&i| &points[i]).collect(),
                    )?;
                }
                blocks.serialize((
                    id,
                    ca,
                    cb,
                    direction,
                    block.score,
                    block.estimate,
                    n,
                    first.a.pos,
                    last.a.pos,
                    first.b.pos,
                    last.b.pos,
                ))?;
                writeln!(
                    raw,
                    "# Alignment {id}: score={} pvalue={} N={n} {ca}&{cb} {direction}",
                    block.score, block.estimate
                )?;
                write!(
                    fig,
                    r#"<g fill="{color}"><title>Block {id} · {} &amp; {} · {direction} · {n} anchors</title>"#,
                    xml(ca),
                    xml(cb)
                )?;
                let mut line = String::new();
                for k in block.indices {
                    let p = &points[k];
                    let strand = if p.a.forward == p.b.forward { 1 } else { -1 };
                    members.serialize((
                        id,
                        p.hit.query,
                        p.a.pos,
                        p.hit.target,
                        p.b.pos,
                        strand,
                        p.grade,
                        p.hit.row,
                    ))?;
                    writeln!(
                        raw,
                        "{} {} {} {} {strand}",
                        p.hit.query, p.a.pos, p.hit.target, p.b.pos
                    )?;
                    let (x, y) = (100. + 720. * p.x, 100. + 720. * p.y);
                    write!(line, "{x:.3},{y:.3} ")?;
                    write!(
                        fig,
                        r#"<circle cx="{x:.3}" cy="{y:.3}" r="2.5"><title>{} → {}</title></circle>"#,
                        xml(p.hit.query),
                        xml(p.hit.target)
                    )?;
                }
                write!(
                    fig,
                    r#"<polyline points="{line}" fill="none" stroke="{color}" stroke-width="1.5"/></g>"#
                )?;
                if raw.len() + fig.len() + members.get_ref().len() > 160 << 20 {
                    return Err("Chain report exceeds 160 MiB".into());
                }
            }
        }
    }
    write!(fig, r#"<text x="845" y="125">Blocks: {id}</text>"#)?;
    let mut files = vec![
        ("chains.tsv".into(), blocks.into_inner()?),
        ("anchors.tsv".into(), members.into_inner()?),
        ("collinearity.txt".into(), raw.into_bytes()),
        ("chains.svg".into(), finish(fig)),
    ];
    if let Some(info) = stats {
        let data = info.finish()?;
        if v["pair-ks"].as_str().is_some_and(|s| !s.is_empty()) {
            files.extend(ks_files(v, data.as_slice(), a, b, true)?);
        }
        if v["correspondence"] == true {
            files.extend(correspondence::select(
                v,
                data.as_slice(),
                a,
                b,
                v["pair-ks"].as_str().is_some_and(|s| !s.is_empty()),
            )?);
        }
        if v["ks-peaks"] == true && v["correspondence"] != true {
            files.extend(peaks::report(v, data.as_slice())?);
        }
        files.push(("blockinfo.csv".into(), data));
    }
    Ok(files)
}

// Median-of-three indirect quicksort with a small stable insertion-sort
// base case. This reproduces the scalar tie order observed in the reference
// environment. Other NumPy builds can use different vectorized partitions.
pub(in crate::local::imports::wgdi) fn partition_order(
    ids: &mut [usize],
    scores: &[u64],
    depth: u32,
) {
    if ids.len() <= 16 {
        ids.sort_by_key(|&i| scores[i]);
        return;
    }
    if depth == 0 {
        ids.sort_unstable_by_key(|&i| scores[i]);
        return;
    }
    let hi = ids.len() - 1;
    let mid = hi / 2;
    for (a, b) in [(0, mid), (mid, hi), (0, mid)] {
        if scores[ids[a]] > scores[ids[b]] {
            ids.swap(a, b);
        }
    }
    let pivot = scores[ids[mid]];
    ids.swap(mid, hi - 1);
    let (mut left, mut right) = (0, hi - 1);
    loop {
        left += 1;
        while scores[ids[left]] < pivot {
            left += 1;
        }
        right -= 1;
        while scores[ids[right]] > pivot {
            right -= 1;
        }
        if left >= right {
            break;
        }
        ids.swap(left, right);
    }
    ids.swap(left, hi - 1);
    partition_order(&mut ids[..left], scores, depth - 1);
    partition_order(&mut ids[left + 1..], scores, depth - 1);
}
