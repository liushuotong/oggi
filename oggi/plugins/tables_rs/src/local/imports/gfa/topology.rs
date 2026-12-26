// L records form an undirected multigraph. Parent *edge* identity matters
// for parallel links. Iterative DFS avoids recursion on long chains.
use super::*;
type Edge<'a> = (usize, &'a str, usize, &'a str, &'a str);

pub(super) fn analyze(
    nodes: &[(&str, Option<u64>)],
    edges: &[Edge],
    group: &[usize],
    count: usize,
) -> Result<(Files, String)> {
    let n = nodes.len();
    let mut adj = vec![Vec::new(); n];
    // vertices, edges, cut vertices, bridges, cycle rank
    let mut totals = vec![[0usize; 5]; count];
    for &c in group {
        totals[c - 1][0] += 1;
    }
    for (id, &(u, _, v, _, _)) in edges.iter().enumerate() {
        totals[group[u] - 1][1] += 1;
        adj[u].push((v, id));
        adj[v].push((u, id));
    }
    let mut seen = vec![0; n];
    let mut low = vec![0; n];
    let mut parent = vec![None; n];
    let mut size = vec![1; n];
    let mut split = vec![0; n];
    let mut bridge = vec![0; edges.len()];
    let mut clock = 0;
    for root in 0..n {
        if seen[root] != 0 {
            continue;
        }
        clock += 1;
        seen[root] = clock;
        low[root] = clock;
        let mut stack = vec![(root, 0usize)];
        while let Some((u, next)) = stack.pop() {
            if let Some(&(v, e)) = adj[u].get(next) {
                stack.push((u, next + 1));
                if parent[u] == Some((v, e)) {
                    continue;
                }
                if seen[v] == 0 {
                    clock += 1;
                    seen[v] = clock;
                    low[v] = clock;
                    parent[v] = Some((u, e));
                    // Non-roots always retain one fragment toward their parent.
                    split[v] = 1;
                    stack.push((v, 0));
                } else {
                    low[u] = low[u].min(seen[v]);
                }
            } else if let Some((p, e)) = parent[u] {
                low[p] = low[p].min(low[u]);
                size[p] += size[u];
                if low[u] >= seen[p] {
                    split[p] += 1;
                }
                if low[u] > seen[p] {
                    bridge[e] = size[u];
                }
            }
        }
    }
    let mut points = writer();
    points.write_record([
        "component",
        "segment",
        "degree",
        "articulation",
        "parts_after_removal",
    ])?;
    for (i, &(name, _)) in nodes.iter().enumerate() {
        let cut = split[i] > 1;
        totals[group[i] - 1][2] += usize::from(cut);
        points.serialize((group[i], name, adj[i].len(), cut, split[i]))?;
    }
    let mut links = writer();
    links.write_record([
        "component",
        "link",
        "from",
        "to",
        "bridge",
        "smaller_side",
        "larger_side",
    ])?;
    for (i, &(a, _, b, _, _)) in edges.iter().enumerate() {
        let t = &mut totals[group[a] - 1];
        let cut = bridge[i] != 0;
        t[3] += usize::from(cut);
        let x = bridge[i];
        let y = t[0] - x;
        links.serialize((
            group[a],
            i + 1,
            nodes[a].0,
            nodes[b].0,
            cut,
            cut.then_some(x.min(y)),
            cut.then_some(x.max(y)),
        ))?;
    }
    let mut groups = writer();
    groups.write_record([
        "component",
        "segments",
        "links",
        "articulations",
        "bridges",
        "cycle_rank",
    ])?;
    for (i, t) in totals.iter_mut().enumerate() {
        t[4] = t[1] + 1 - t[0];
        groups.serialize((i + 1, t[0], t[1], t[2], t[3], t[4]))?;
    }
    let state = serde_json::to_string(
        &serde_json::json!({"parts":split,"bridges":bridge,"groups":totals}),
    )?;
    Ok((
        vec![
            ("topology.tsv".into(), groups.into_inner()?),
            ("topology-nodes.tsv".into(), points.into_inner()?),
            ("topology-links.tsv".into(), links.into_inner()?),
        ],
        state,
    ))
}
