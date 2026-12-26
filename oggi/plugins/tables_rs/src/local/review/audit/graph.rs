// Reconcile the tables exported by the viewer, without reading sequence data.
use super::*;

#[derive(Default)]
struct Totals {
    nodes: usize,
    degree: usize,
    edges: usize,
    loops: usize,
    parallel: usize,
    missing: usize,
    length: u128,
}
pub(super) fn reconcile(files: &mut Files) -> Result<()> {
    let mut w = writer();
    w.write_record([
        "graph",
        "component",
        "segments",
        "links",
        "degree_sum",
        "self_loops",
        "extra_parallel_links",
        "cycle_rank",
        "degree_ok",
        "component_ok",
        "topology_ok",
        "all_ok",
    ])?;
    for (side, prefix) in [("input", ""), ("reference", "reference/")] {
        let path = |name: &str| format!("{prefix}{name}.tsv");
        if !files.iter().any(|f| f.0 == path("topology")) {
            continue;
        }
        let mut groups = BTreeMap::<usize, Totals>::new();
        let mut nodes = BTreeMap::new();
        for (index, row) in table(files, &path("segments"))?.records().enumerate() {
            let r = row?;
            let id = r[3].parse::<usize>()?;
            nodes.insert(r[0].to_owned(), (id, index));
            let t = groups.entry(id).or_default();
            t.nodes += 1;
            t.degree += r[2].parse::<usize>()?;
            if r[1].is_empty() {
                t.missing += 1;
            } else {
                t.length += r[1].parse::<u128>()?;
            }
        }
        let mut seen = BTreeSet::new();
        for row in table(files, &path("links"))?.records() {
            let r = row?;
            let &(id, a) = nodes.get(&r[0]).ok_or("Missing source in segment table")?;
            let &(other, b) = nodes.get(&r[2]).ok_or("Missing target in segment table")?;
            if id != other {
                return Err("Link spans distinct components".into());
            }
            let t = groups.get_mut(&id).ok_or("Missing link component")?;
            t.edges += 1;
            t.loops += usize::from(a == b);
            t.parallel += usize::from(!seen.insert((a.min(b), a.max(b))));
        }
        let mut topology = BTreeMap::new();
        for row in table(files, &path("topology"))?.records() {
            let r = row?;
            topology.insert(
                r[0].parse::<usize>()?,
                (
                    r[1].parse::<usize>()?,
                    r[2].parse::<usize>()?,
                    r[5].parse::<usize>()?,
                ),
            );
        }
        for row in table(files, &path("components"))?.records() {
            let r = row?;
            let id = r[0].parse::<usize>()?;
            let t = groups
                .remove(&id)
                .ok_or("Missing component in segment table")?;
            let rank = (t.edges + 1).checked_sub(t.nodes);
            let degree_ok = t.degree == 2 * t.edges;
            let component_ok = (t.nodes, t.edges, t.length, t.missing)
                == (r[1].parse()?, r[2].parse()?, r[3].parse()?, r[4].parse()?);
            let topology_ok =
                rank.is_some_and(|k| topology.remove(&id) == Some((t.nodes, t.edges, k)));
            w.serialize((
                side,
                id,
                t.nodes,
                t.edges,
                t.degree,
                t.loops,
                t.parallel,
                rank,
                degree_ok,
                component_ok,
                topology_ok,
                degree_ok && component_ok && topology_ok,
            ))?;
        }
        if !groups.is_empty() || !topology.is_empty() {
            return Err("Component tables have inconsistent identifiers".into());
        }
    }
    publish_named(files,"图表一致性核对","按无向端点对统计，忽略方向。自环计两次度数，同一端点对的第二条及以后计作额外平行边。两类可以重叠。仅核对已导出的表格。",w.into_inner()?,"graph-audit")
}
