// An endpoint sweep plus a Fenwick prefix maximum solves weighted chaining
// in O(n log n). Internal coordinates are zero-based half-open on both axes.
use super::*;
use std::cmp::Reverse;

pub(super) struct Block {
    line: usize,
    reference: String,
    other: String,
    start: u64,
    end: u64,
    lo: u64,
    hi: u64,
    reverse: bool,
}
impl Block {
    pub(super) fn new(line: usize, ids: [&str; 2], coords: [u64; 4], swap: bool) -> Self {
        let j = usize::from(swap);
        let (a, b) = (coords[j * 2], coords[j * 2 + 1]);
        let (c, d) = (coords[2 - 2 * j], coords[3 - 2 * j]);
        Self {
            line,
            reference: ids[j].into(),
            other: ids[1 - j].into(),
            start: a.min(b) - 1,
            end: a.max(b),
            lo: c.min(d) - 1,
            hi: c.max(d),
            reverse: (a > b) != (c > d),
        }
    }
    fn oriented(&self) -> (u64, u64) {
        if self.reverse {
            (u64::MAX - self.hi, u64::MAX - self.lo)
        } else {
            (self.lo, self.hi)
        }
    }
}

type Score = (u64, Reverse<usize>, Reverse<usize>, usize);
fn best(blocks: &[&Block]) -> (u64, Vec<usize>) {
    let mut ends: Vec<_> = (0..blocks.len()).collect();
    ends.sort_by_key(|&i| blocks[i].end);
    let mut coords: Vec<_> = blocks.iter().map(|b| b.oriented().1).collect();
    coords.sort_unstable();
    coords.dedup();
    let mut tree = vec![None::<Score>; coords.len() + 1];
    let mut scores = Vec::<Score>::new();
    let mut prev = Vec::new();
    let mut cursor = 0;
    for (i, b) in blocks.iter().enumerate() {
        while cursor < ends.len() && blocks[ends[cursor]].end <= b.start {
            let k = ends[cursor];
            cursor += 1;
            let mut p = coords.partition_point(|&x| x <= blocks[k].oriented().1);
            while p < tree.len() {
                tree[p] = tree[p].max(Some(scores[k]));
                p += p.isolate_lowest_one();
            }
        }
        let mut p = coords.partition_point(|&x| x <= b.oriented().0);
        let mut parent = None;
        while p > 0 {
            parent = parent.max(tree[p]);
            p &= p - 1;
        }
        let (bp, n) = parent.map_or((0, 0), |(bp, Reverse(n), _, _)| (bp, n));
        prev.push(parent.map(|x| x.3));
        scores.push((bp + (b.end - b.start), Reverse(n + 1), Reverse(b.line), i));
    }
    let (bp, _, _, last) = scores.into_iter().max().unwrap();
    let mut path = Vec::new();
    let mut i = Some(last);
    while let Some(k) = i {
        path.push(blocks[k].line);
        i = prev[k];
    }
    path.reverse();
    (bp, path)
}
// Keep both axes in their original increasing coordinates. Strings preserve
// exact endpoints when the browser displays positions above 2^53.
type Ribbon = (usize, String, String, String, String);
struct Lane {
    group: String,
    file: String,
    other: String,
    reverse: bool,
    selected: bool,
    tied: bool,
    blocks: Vec<Ribbon>,
}

#[derive(Default)]
pub(super) struct Report {
    directions: shared::Directions,
    tracks: BTreeMap<String, Intervals>,
    chains: Vec<u8>,
    audit: Vec<u8>,
    lanes: BTreeMap<String, Vec<Lane>>,
}
impl Report {
    pub(super) fn add(&mut self, group: &str, file: &str, mut data: Vec<Block>) -> Result<()> {
        if group.len() > 1024 || file.len() > 1024 {
            return Err("Group or filename exceeds 1024 bytes".into());
        }
        let tracks = self.tracks.entry(group.to_owned()).or_default();
        let mut chains = writer();
        let mut audit = writer();
        if self.chains.is_empty() {
            chains.write_record([
                "group",
                "file",
                "reference_segment",
                "other_segment",
                "strand",
                "candidates",
                "chain_blocks",
                "reference_bp",
                "selected",
                "tied_best",
            ])?;
            audit.write_record([
                "group",
                "file",
                "line",
                "reference_segment",
                "start_0",
                "end_exclusive",
                "other_segment",
                "other_start_0",
                "other_end_exclusive",
                "strand",
                "chain_rank",
                "status",
            ])?;
        }
        data.sort_by(|a, b| {
            (&a.reference, a.start, a.end, a.line).cmp(&(&b.reference, b.start, b.end, b.line))
        });
        for slice in data.chunk_by(|a, b| a.reference == b.reference) {
            let id = &slice[0].reference;
            let mut buckets = BTreeMap::new();
            let mut ranks = BTreeMap::new();
            for b in slice {
                if b.end - b.start > 1 && b.hi - b.lo > 1 {
                    buckets
                        .entry((&b.other, b.reverse))
                        .or_insert_with(Vec::new)
                        .push(b);
                }
            }
            let by_line: BTreeMap<_, _> = slice.iter().map(|b| (b.line, b)).collect();
            let mut candidates = Vec::new();
            for ((name, rev), blocks) in buckets {
                let (bp, path) = best(&blocks);
                candidates.push((Reverse(bp), path.len(), name, rev, blocks.len(), path));
            }
            candidates.sort_unstable();
            let tied = candidates.len() > 1 && candidates[0].0 == candidates[1].0;
            for (index, (Reverse(bp), n, name, rev, count, path)) in candidates.iter().enumerate() {
                if index == 0 {
                    self.directions
                        .entry(group.to_owned())
                        .or_default()
                        .insert(id.clone(), ((*name).clone(), *rev, *n, tied));
                }
                for (rank, line) in path.iter().enumerate() {
                    ranks.insert(*line, (rank + 1, index == 0));
                }
                let blocks = path
                    .iter()
                    .map(|line| {
                        let b = by_line[line];
                        (
                            b.line,
                            b.start.to_string(),
                            b.end.to_string(),
                            b.lo.to_string(),
                            b.hi.to_string(),
                        )
                    })
                    .collect();
                self.lanes.entry(id.clone()).or_default().push(Lane {
                    group: group.to_owned(),
                    file: file.to_owned(),
                    other: (*name).clone(),
                    reverse: *rev,
                    selected: index == 0,
                    tied: tied && Reverse(*bp) == candidates[0].0,
                    blocks,
                });
                chains.serialize((
                    group,
                    file,
                    id,
                    name,
                    if *rev { "-" } else { "+" },
                    count,
                    n,
                    bp,
                    index == 0,
                    tied && Reverse(*bp) == candidates[0].0,
                ))?;
            }
            for b in slice {
                let rank = ranks.get(&b.line);
                let ambiguous = b.end - b.start == 1 || b.hi - b.lo == 1;
                let status = match rank {
                    Some((_, true)) => {
                        tracks
                            .entry(id.to_owned())
                            .or_default()
                            .push((b.start, b.end));
                        "selected"
                    }
                    Some((_, false)) => "alternative",
                    None if ambiguous => "unoriented",
                    None => "excluded",
                };
                audit.serialize((
                    group,
                    file,
                    b.line,
                    id,
                    b.start,
                    b.end,
                    &b.other,
                    b.lo,
                    b.hi,
                    if ambiguous {
                        "."
                    } else if b.reverse {
                        "-"
                    } else {
                        "+"
                    },
                    rank.map(|r| r.0),
                    status,
                ))?;
                if self.audit.len()
                    + audit.get_ref().len()
                    + self.chains.len()
                    + chains.get_ref().len()
                    > 128 << 20
                {
                    return Err("Ordered block report exceeds 128 MiB".into());
                }
            }
        }
        self.chains.extend(chains.into_inner()?);
        self.audit.extend(audit.into_inner()?);
        Ok(())
    }
    pub(super) fn finish(
        self,
        reference: &str,
        axes: &BTreeMap<String, Axis>,
        complete: bool,
    ) -> Result<Vec<(String, Vec<u8>)>> {
        let mut segments = Vec::new();
        for (id, len) in &axes[reference] {
            let rows: Vec<_> = self
                .lanes
                .get(id)
                .into_iter()
                .flatten()
                .map(|lane| {
                    (
                        &lane.group,
                        &lane.file,
                        &lane.other,
                        axes[&lane.group][&lane.other].to_string(),
                        lane.reverse,
                        lane.selected,
                        lane.tied,
                        &lane.blocks,
                    )
                })
                .collect();
            segments.push((id, len.to_string(), rows));
        }
        let compared: Vec<_> = self.tracks.keys().collect();
        let missing: Vec<_> = axes
            .keys()
            .filter(|g| g.as_str() != reference && !self.tracks.contains_key(*g))
            .collect();
        let payload = serde_json::to_string(&(reference, segments, compared, missing, complete))?
            .replace('<', "\\u003c");
        let page = include_str!("macro.html").replacen("__TRACKS__", &payload, 1);
        let mut files = shared::report(
            reference,
            axes,
            self.tracks,
            complete,
            Some(self.directions),
        )?;
        files.push(("macro.html".into(), page.into_bytes()));
        files.push(("chains.tsv".into(), self.chains));
        files.push(("block-order.tsv".into(), self.audit));
        Ok(files)
    }
}
