use super::*;

pub(super) type Directions = BTreeMap<String, BTreeMap<String, (String, bool, usize, bool)>>;
type Files = Vec<(String, Vec<u8>)>;
type Run = (u64, u64, u64);

// Events at one coordinate are simultaneous. Counts, not toggles, handle
// multiple overlapping blocks from the same group and touching intervals.
fn partition(length: u64, mut events: Vec<(u64, usize, i32)>) -> Vec<Run> {
    events.sort_unstable();
    let mut counts = [0i32; 40];
    let mut mask = 0u64;
    let mut start = 0;
    let mut runs = Vec::new();
    let mut it = events.into_iter().peekable();
    while let Some(&(pos, _, _)) = it.peek() {
        let before = mask;
        while let Some((_, i, delta)) = it.next_if(|x| x.0 == pos) {
            counts[i] += delta;
            if counts[i] > 0 {
                mask |= 1 << i;
            } else {
                mask &= !(1 << i);
            }
        }
        if before != mask {
            if start < pos {
                runs.push((start, pos, before));
            }
            start = pos;
        }
    }
    if start < length {
        runs.push((start, length, mask));
    }
    runs
}

#[derive(Default, Clone, Copy)]
struct Overlap {
    both: u64,
    opposite: u64,
    tied: u64,
}

// The mask describes disjoint reference spans, so duplicate input blocks never
// count twice. A tie takes precedence over the chosen candidate's orientation.
fn accumulate(rows: &mut [Vec<Overlap>], runs: &[Run], reverse: u64, tied: u64) {
    for &(a, b, mask) in runs {
        let mut left = mask;
        while left != 0 {
            let i = left.trailing_zeros() as usize;
            left &= left - 1;
            let mut right = left;
            while right != 0 {
                let j = right.trailing_zeros() as usize;
                right &= right - 1;
                let entry = &mut rows[i][j];
                let pair = (1u64 << i) | (1u64 << j);
                entry.both += b - a;
                if tied & pair != 0 {
                    entry.tied += b - a
                } else if (reverse & pair).count_ones() == 1 {
                    entry.opposite += b - a
                }
            }
        }
    }
}

fn matrix(
    names: &[String],
    covered: &[u64],
    rows: &[Vec<Overlap>],
    ordered: bool,
) -> Result<(Vec<u8>, String)> {
    let mut table = writer();
    table.write_record([
        "left",
        "right",
        "left_only_bp",
        "right_only_bp",
        "both_bp",
        "union_bp",
        "jaccard",
        "same_bp",
        "opposite_bp",
        "tied_bp",
    ])?;
    let mut cells = Vec::new();
    for (i, left) in names.iter().enumerate() {
        for (j, right) in names.iter().enumerate().skip(i + 1) {
            let Overlap {
                both,
                opposite,
                tied,
            } = rows[i][j];
            let l = covered[i] - both;
            let r = covered[j] - both;
            let union = l + r + both;
            let score = (union > 0).then(|| both as f64 / union as f64);
            let same = ordered.then_some(both - opposite - tied);
            let opp = ordered.then_some(opposite);
            let tie = ordered.then_some(tied);
            table.serialize((
                left,
                right,
                l,
                r,
                both,
                union,
                score.map(|s| format!("{s:.9}")),
                same,
                opp,
                tie,
            ))?;
            cells.push((i, j, l, r, both, union, score, same, opp, tie));
        }
    }
    Ok((table.into_inner()?, serde_json::to_string(&cells)?))
}

pub(super) fn report(
    reference: &str,
    axes: &BTreeMap<String, Axis>,
    mut tracks: BTreeMap<String, Intervals>,
    complete: bool,
    directions: Option<Directions>,
) -> Result<Files> {
    let axis = axes
        .get(reference)
        .ok_or("Unknown shared reference group")?;
    if tracks.is_empty() {
        return Err("No comparison involving the reference".into());
    }
    let names: Vec<_> = tracks.keys().cloned().collect();
    let missing: Vec<_> = axes
        .keys()
        .filter(|x| x.as_str() != reference && !tracks.contains_key(*x))
        .collect();
    let mut groups = writer();
    groups.write_record(["group", "bit_index", "covered_bp", "status"])?;
    let mut table = writer();
    table.write_record([
        "segment",
        "start_0",
        "end_exclusive",
        "length",
        "group_count",
        "group_mask",
    ])?;
    let mut histogram = vec![0u64; names.len() + 1];
    let mut covered = vec![0u64; names.len()];
    let mut overlaps = vec![vec![Overlap::default(); names.len()]; names.len()];
    let mut segments = Vec::new();
    let mut n = 0;
    for (id, &len) in axis {
        let mut events = Vec::new();
        for (i, spans) in tracks.values_mut().enumerate() {
            if let Some(list) = spans.remove(id) {
                for (a, b) in list {
                    events.push((a, i, 1));
                    events.push((b, i, -1));
                }
            }
        }
        let runs = partition(len, events);
        n += runs.len();
        if n > 500_000 {
            return Err("Shared coverage exceeds 500000 intervals".into());
        }
        for &(a, b, mask) in &runs {
            let k = mask.count_ones() as usize;
            histogram[k] += b - a;
            let mut bits = mask;
            while bits != 0 {
                covered[bits.trailing_zeros() as usize] += b - a;
                bits &= bits - 1;
            }
            table.serialize((id, a, b, b - a, k, mask))?;
            if table.get_ref().len() > 128 << 20 {
                return Err("Shared interval table exceeds 128 MiB".into());
            }
        }
        let (mut reverse, mut tied) = (0, 0);
        if let Some(d) = &directions {
            for (i, name) in names.iter().enumerate() {
                if let Some((_, rev, _, tie)) = d.get(name).and_then(|m| m.get(id)) {
                    if *rev {
                        reverse |= 1u64 << i;
                    }
                    if *tie {
                        tied |= 1u64 << i;
                    }
                }
            }
        }
        accumulate(&mut overlaps, &runs, reverse, tied);
        segments.push((id, len, runs));
    }
    for (i, name) in names.iter().enumerate() {
        groups.serialize((name, i, covered[i], "compared"))?;
    }
    for name in &missing {
        groups.serialize((name, "", "", "missing"))?;
    }
    let mut distribution = writer();
    distribution.write_record(["group_count", "exact_bp", "at_least_bp", "reference_bp"])?;
    let total = axis.values().sum::<u64>();
    let mut remaining = total;
    for (i, bp) in histogram.iter().enumerate() {
        distribution.serialize((i, bp, remaining, total))?;
        remaining -= bp;
    }
    let ordered = directions.is_some();
    let (pairs, cells) = matrix(&names, &covered, &overlaps, ordered)?;
    let data = if let Some(d) = directions {
        let rows: Vec<_> = names.iter().map(|name| d.get(name)).collect();
        serde_json::to_string(&(reference, &names, missing, segments, complete, rows))?
    } else {
        serde_json::to_string(&(reference, names, missing, segments, complete))?
    }
    .replace('<', "\\u003c");
    let template = include_str!("shared.html");
    let template = if ordered {
        template.replace("segments,complete]","segments,complete,details]")
        .replace("const left=170",include_str!("directions.js").trim_end())
        .replace("row(y,names[i])","const d=direction(i);row(y,names[i]+(d?(d[1]?' ←':' →')+(d[3]?' *':''):''))")
        .replace("bar(y,a,b,'#397cb4')","bar(y,a,b,d&&d[1]?'#bc5826':'#397cb4')")
        .replace("map(i=>names[i])","map(i=>directionText(i))")
        .replace("蓝色表示单组覆盖。","蓝色向右表示正向，橙色向左表示反向，星号标出多个候选并列最大。")
        .replace("shared-","ordered-").replace("多组共同覆盖","有序区块共同覆盖").replace("</nav>",r#"<a href="macro.html">双轴连带图</a><a href="chains.tsv">候选链</a><a href="block-order.tsv">逐块核对</a><a href="shared.html">全部覆盖</a></nav>"#)
        .replace("只统计坐标覆盖，不能据此判定同源关系或共线顺序。","每组在每个参考分段只取一条参考覆盖长度最大的有序链。正反方向分别计算，两轴均不允许重叠。单块也可入选，不能据此判断同源关系。")
    } else {
        template.to_owned()
    };
    let html = template
        .replacen("__PAIRS__", &cells, 1)
        .replacen("__SHARED__", &data, 1);
    let prefix = if ordered { "ordered" } else { "shared" };
    Ok(vec![
        (format!("{prefix}.html"), html.into_bytes()),
        (format!("{prefix}-pairs.tsv"), pairs),
        (format!("{prefix}-groups.tsv"), groups.into_inner()?),
        (format!("{prefix}-intervals.tsv"), table.into_inner()?),
        (format!("{prefix}-depth.tsv"), distribution.into_inner()?),
    ])
}
