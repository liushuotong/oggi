use super::{writer, BTreeMap, Result, Span};
use std::collections::BTreeSet;

type Genes = BTreeMap<String, Span>;

// End events sort first: adjacent half-open intervals never intersect.
pub(super) fn overlap_candidates(old: &Genes, new: &Genes) -> Result<Vec<u8>> {
    let mut events = Vec::new();
    for (side, source, other) in [(0, old, new), (1, new, old)] {
        for g in source.values() {
            if other.contains_key(&g.id) || !matches!(g.strand.as_str(), "+" | "-") {
                continue;
            }
            for (pos, start) in [(g.start, true), (g.end, false)] {
                events.push((&g.chrom, &g.strand, pos, start, side, &g.id));
            }
        }
    }
    events.sort_unstable();
    let mut active = [BTreeSet::new(), BTreeSet::new()];
    let mut degree = BTreeMap::new();
    let mut pairs = Vec::new();
    for (_, _, _, start, side, id) in events {
        if !start {
            active[side].remove(id);
            continue;
        }
        for &peer in &active[1 - side] {
            for key in [id, peer] {
                *degree.entry(key).or_insert(0usize) += 1;
            }
            pairs.push(if side == 0 { (id, peer) } else { (peer, id) });
        }
        active[side].insert(id);
    }
    let mut w = writer();
    w.write_record([
        "old_id",
        "new_id",
        "pattern",
        "overlap_bp",
        "old_bp",
        "new_bp",
        "old_hits",
        "new_hits",
    ])?;
    for (a, b) in pairs {
        let (x, y) = (&old[a], &new[b]);
        let pattern = match (degree[a], degree[b]) {
            (1, 1) if x.start == y.start && x.end == y.end => "same_bounds",
            (1, 1) => "one_to_one",
            (1, _) => "many_to_one",
            (_, 1) => "one_to_many",
            _ => "many_to_many",
        };
        w.serialize((
            a,
            b,
            pattern,
            x.end.min(y.end) - x.start.max(y.start),
            x.end - x.start,
            y.end - y.start,
            degree[a],
            degree[b],
        ))?;
    }
    Ok(w.into_inner()?)
}
