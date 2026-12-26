use super::*;
use std::fmt::Write as _;
#[derive(Default)]
pub(super) struct Node {
    pub(super) label: String,
    pub(super) edges: Vec<(usize, Option<f64>)>,
}
fn render(
    nodes: &[Node],
    i: usize,
    prev: usize,
    length: f64,
    s: &mut String,
    depth: usize,
) -> Result<()> {
    if depth > 512 {
        return Err("Tree depth exceeds 512".into());
    }
    let children: Vec<_> = nodes[i].edges.iter().filter(|x| x.0 != prev).collect();
    match children.len() {
        0 => s.push_str(&quote(&nodes[i].label)),
        1 => {
            let (j, d) = *children[0];
            return render(
                nodes,
                j,
                i,
                length + d.ok_or("Missing length")?,
                s,
                depth + 1,
            );
        }
        _ => {
            s.push('(');
            for (k, &&(j, d)) in children.iter().enumerate() {
                if k > 0 {
                    s.push(',')
                }
                render(nodes, j, i, d.ok_or("Missing length")?, s, depth + 1)?;
            }
            s.push(')');
        }
    }
    if !length.is_finite() {
        return Err("Distance overflow".into());
    }
    write!(s, ":{length}")?;
    Ok(())
}
pub(super) fn read_nodes(op: &str, path: &str, out: &mut impl Write) -> Result<Vec<Node>> {
    parse_nodes(op, &text(path)?, out)
}
pub(super) fn parse_nodes(op: &str, input: &str, out: &mut impl Write) -> Result<Vec<Node>> {
    let tips = parse(input)?;
    if tips.len() < 2 || input.contains(['[', ']']) {
        return Err("Expected a tree with multiple tips and no comments".into());
    }
    let mut nodes = Vec::new();
    let mut parents: Vec<usize> = vec![];
    let mut tip_iter = tips.iter();
    let mut seen = HashSet::new();
    let mut i = 0;
    let mut support = crate::analysis::writer();
    support.write_record(["node", "support"])?;
    let mut n = 0;
    while i < input.len() {
        let b = input.as_bytes()[i];
        if b.is_ascii_whitespace() || b == b',' {
            i += 1;
            continue;
        }
        if b == b';' {
            break;
        }
        if b == b'(' {
            parents.push(nodes.len());
            nodes.push(Node::default());
            i += 1;
            continue;
        }
        let idx = if b == b')' {
            let j = parents.pop().ok_or("Unbalanced tree")?;
            if nodes[j].edges.len() < 2 {
                return Err("Unary internal node".into());
            }
            i += 1;
            let end = input[i..]
                .find([':', ',', ')', ';'])
                .ok_or("Missing delimiter")?
                + i;
            let label = input[i..end].trim();
            i = end;
            if op == "reconcile" {
                nodes[j].label = label.to_string();
            } else if !label.is_empty() {
                if op == "tree-root" {
                    return Err("Remove internal labels before rerooting".into());
                }
                let x = crate::analysis::num(label)?;
                if !(0.0..=1.).contains(&x) {
                    return Err("Expected support in [0,1]".into());
                }
                n += 1;
                support.write_record([(j + 1).to_string(), x.to_string()])?;
            }
            j
        } else {
            let t = tip_iter.next().ok_or("Missing tip")?;
            if i != t.span.start || !seen.insert(&t.name) {
                return Err("Duplicate or invalid tip".into());
            }
            i = t.span.end;
            nodes.push(Node {
                label: t.name.clone(),
                edges: vec![],
            });
            nodes.len() - 1
        };
        while input.as_bytes().get(i).is_some_and(u8::is_ascii_whitespace) {
            i += 1
        }
        let length = if input.as_bytes().get(i) == Some(&b':') {
            i += 1;
            let end = input[i..]
                .find([',', ')', ';'])
                .ok_or("Missing terminator")?
                + i;
            let value = crate::analysis::num(input[i..end].trim())?;
            if value < 0. {
                return Err("Negative length".into());
            }
            i = end;
            Some(value)
        } else {
            None
        };
        if let Some(&p) = parents.last() {
            nodes[p].edges.push((idx, length));
            nodes[idx].edges.push((p, length));
        }
    }
    if matches!(op, "tree-support" | "inferred") {
        if n == 0 && op == "tree-support" {
            return Err("No support labels".into());
        }
        out.write_all(&support.into_inner()?)?;
    }
    Ok(nodes)
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    if op == "tree-support" && v["model"].as_str().is_some_and(|m| m != "summary") {
        return super::fasttree::infer(v, out);
    }
    let nodes = read_nodes(op, field(v, "input")?, out)?;
    if op == "tree-support" {
        return Ok(());
    }
    if v["mad"] == true {
        return mad(&nodes, out);
    }
    let name = field(v, "outgroup")?;
    let leaf = nodes
        .iter()
        .position(|x| x.edges.len() == 1 && x.label == name)
        .ok_or("Unknown outgroup")?;
    let (parent, branch) = nodes[leaf].edges[0];
    let d = branch.ok_or("Missing outgroup branch length")? / 2.;
    let mut s = format!("({}:{d},", quote(name));
    render(&nodes, parent, leaf, d, &mut s, 0)?;
    writeln!(out, "{s});")?;
    Ok(())
}

// Minimal ancestor deviation, Tria et al. (2017), doi:10.1038/s41559-017-0193.
// On a parent->child edge only pairs separated by this cut change score.
// For each source tip on the parent side, accumulate over opposite tips j
// the coefficients of ((2*(d(source,parent)+x)/d(source,j))-1)^2.
// Each ordered traversal contributes only in the forward direction of a cut,
// so every crossing pair is counted once. O(tips * nodes) time, O(nodes) space.
fn mad(nodes: &[Node], out: &mut impl Write) -> Result<()> {
    let size = nodes.len();
    let mut parent = vec![0; size];
    let mut length = vec![0.; size];
    for (i, node) in nodes.iter().enumerate() {
        for &(j, d) in &node.edges {
            if i < j {
                parent[j] = i;
                length[j] = d.ok_or("MAD needs all branch lengths")?;
            }
        }
    }
    let scale = length.iter().copied().fold(0., f64::max);
    if scale == 0. {
        return Err("MAD needs positive pairwise distances".into());
    }
    let mut linear = vec![0.; size];
    let mut quadratic = vec![0.; size];
    let mut prev = vec![0; size];
    let mut dist = vec![0.; size];
    let mut order = Vec::with_capacity(size);
    let mut inv = vec![0.; size];
    let mut inv2 = vec![0.; size];
    for (source, node) in nodes.iter().enumerate() {
        if node.edges.len() != 1 {
            continue;
        }
        order.clear();
        order.push(source);
        prev[source] = source;
        dist[source] = 0.;
        inv.fill(0.);
        inv2.fill(0.);
        for k in 0..size {
            let i = order[k];
            for &(j, _) in &nodes[i].edges {
                if j == prev[i] {
                    continue;
                }
                prev[j] = i;
                dist[j] = dist[i] + length[i.max(j)] / scale;
                order.push(j);
            }
        }
        for &i in order[1..].iter().rev() {
            let p = prev[i];
            if nodes[i].edges.len() == 1 {
                if dist[i] == 0. {
                    return Err("Distinct tips with zero distance are not supported by MAD".into());
                }
                inv[i] = 1. / dist[i];
                inv2[i] = inv[i] * inv[i];
            }
            if p == parent[i] {
                linear[i] += 4. * (2. * dist[p] * inv2[i] - inv[i]);
                quadratic[i] += 4. * inv2[i];
            }
            inv[p] += inv[i];
            inv2[p] += inv2[i];
        }
    }
    // Scores are relative to node zero. The omitted constant is the same for every edge.
    let mut score = vec![0.; size];
    let mut best = f64::INFINITY;
    let mut root = None;
    for i in 1..size {
        let p = parent[i];
        let d = length[i] / scale;
        let a = quadratic[i];
        let b = linear[i];
        if !a.is_finite() || !b.is_finite() || a <= 0. {
            return Err("MAD numeric range exceeded".into());
        }
        let cost = |x: f64| score[p] + x * (b + a * x);
        let x = (-b / (2. * a)).clamp(0., d);
        let candidate = cost(x);
        let end = cost(d);
        if !candidate.is_finite() || !end.is_finite() {
            return Err("MAD score overflow".into());
        }
        score[i] = end;
        if d > 0. && candidate < best {
            best = candidate;
            root = Some((i, (x * scale).min(length[i])));
        }
    }
    let (i, x) = root.ok_or("No candidate root")?;
    let p = parent[i];
    let mut s = String::from("(");
    render(nodes, p, i, x, &mut s, 0)?;
    s.push(',');
    render(nodes, i, p, length[i] - x, &mut s, 0)?;
    writeln!(out, "{s});")?;
    Ok(())
}
