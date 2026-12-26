use super::*;

struct Node {
    id: usize,
    order: Vec<usize>,
    tree: String,
    height: f64,
}

// Average linkage. Slots stay in order of smallest original leaf, including ties.
fn linkage(names: &[&String], scores: &[Vec<f64>]) -> Result<(Node, Vec<u8>)> {
    let mut nodes: Vec<_> = names
        .iter()
        .enumerate()
        .map(|(id, name)| Node {
            id,
            order: vec![id],
            tree: format!("'{}'", name.replace('\'', "''")),
            height: 0.,
        })
        .collect();
    let mut distances: Vec<Vec<_>> = scores
        .iter()
        .map(|r| r.iter().map(|x| 1. - x).collect())
        .collect();
    let mut merges = writer();
    merges.write_record(["node", "left", "right", "distance", "size"])?;
    while nodes.len() > 1 {
        let mut best = (0, 1, f64::INFINITY);
        for (i, row) in distances.iter().enumerate() {
            for (j, &d) in row.iter().enumerate().skip(i + 1) {
                if d < best.2 - 1e-14 {
                    best = (i, j, d)
                }
            }
        }
        let (i, j, d) = best;
        let right = nodes.remove(j);
        let id = 2 * names.len() - nodes.len() - 1;
        let left = &mut nodes[i];
        let (a, b) = (left.order.len(), right.order.len());
        merges.serialize((id + 1, left.id + 1, right.id + 1, format!("{d:.12}"), a + b))?;
        let h = d / 2.;
        left.tree = format!(
            "({}:{:.12},{}:{:.12})",
            left.tree,
            (h - left.height).max(0.),
            right.tree,
            (h - right.height).max(0.)
        );
        left.order.extend(right.order);
        left.id = id;
        left.height = h;
        for k in 0..distances.len() {
            let v = (distances[i][k] * a as f64 + distances[j][k] * b as f64) / (a + b) as f64;
            distances[i][k] = v;
            distances[k][i] = v;
        }
        distances.remove(j);
        for row in &mut distances {
            row.remove(j);
        }
    }
    Ok((nodes.remove(0), merges.into_inner()?))
}

pub(super) fn export(
    sets: BTreeMap<String, BTreeSet<String>>,
    scores: Vec<Vec<f64>>,
    pairs: Vec<u8>,
    copies: Option<(Vec<u8>, String)>,
    details: bool,
    out: &mut impl Write,
) -> Result<()> {
    let names: Vec<_> = sets.keys().collect();
    let (root, merges) = linkage(&names, &scores)?;
    let mut matrix = writer();
    let mut labels = writer();
    labels.write_record(["leaf", "set", "members", "rank"])?;
    matrix.write_record(
        std::iter::once("set").chain(root.order.iter().map(|&i| names[i].as_str())),
    )?;
    for (rank, &i) in root.order.iter().enumerate() {
        labels.serialize((i + 1, names[i], sets[names[i]].len(), rank + 1))?;
        matrix.write_field(names[i])?;
        for &j in &root.order {
            matrix.write_field(format!("{:.12}", scores[i][j]))?;
        }
        matrix.write_record(std::iter::empty::<&str>())?;
    }
    // Leaf numbers are stable even when the dendrogram order changes.
    let mut by_item = BTreeMap::new();
    for (i, group) in sets.values().enumerate() {
        for item in group {
            *by_item.entry(item).or_insert(0u128) |= 1u128 << i;
        }
    }
    let mut exclusive = BTreeMap::<u128, Vec<&String>>::new();
    for (item, mask) in by_item {
        exclusive.entry(mask).or_default().push(item);
    }
    let mut ranked: Vec<_> = exclusive.into_iter().collect();
    ranked.sort_by_key(|(mask, group)| (std::cmp::Reverse(group.len()), *mask));
    let mut patterns = writer();
    let mut members = writer();
    let mut spectrum = writer();
    patterns.write_record(["pattern", "group_count", "leaf_ids", "members"])?;
    members.write_record(["pattern", "item"])?;
    spectrum.write_record(["group_count", "exact_members", "at_least_members"])?;
    let mut counts = vec![0usize; names.len() + 1];
    let mut regions = Vec::with_capacity(ranked.len());
    for (i, (mask, group)) in ranked.into_iter().enumerate() {
        let leaves: Vec<_> = (0..names.len())
            .filter(|k| mask & (1u128 << k) != 0)
            .collect();
        counts[leaves.len()] += group.len();
        let ids = leaves
            .iter()
            .map(|k| (k + 1).to_string())
            .collect::<Vec<_>>()
            .join(",");
        patterns.serialize((i + 1, leaves.len(), ids, group.len()))?;
        for item in &group {
            members.serialize((i + 1, item))?;
        }
        regions.push((leaves, group));
    }
    let mut remaining: usize = counts.iter().sum();
    for (degree, exact) in counts.iter().enumerate().skip(1) {
        spectrum.serialize((degree, exact, remaining))?;
        remaining -= exact;
    }
    let curve = crate::memberships::accumulation(&counts);
    let data = serde_json::to_string(&(
        &names,
        regions,
        scores,
        root.order,
        std::str::from_utf8(&merges)?,
        &curve,
    ))?
    .replace('<', "\\u003c");
    let mut html = include_str!("cluster.html").to_owned();
    let mut files = vec![
        ("patterns.tsv".into(), patterns.into_inner()?),
        ("members.tsv".into(), members.into_inner()?),
        (
            "accumulation.tsv".into(),
            crate::memberships::curve_table(&curve).into_bytes(),
        ),
        ("spectrum.tsv".into(), spectrum.into_inner()?),
        ("pairs.tsv".into(), pairs),
        ("matrix.tsv".into(), matrix.into_inner()?),
        ("groups.tsv".into(), labels.into_inner()?),
        ("merges.tsv".into(), merges),
        ("tree.nwk".into(), format!("{};\n", root.tree).into_bytes()),
    ];
    let sparse = if let Some((raw, sparse)) = copies {
        files.push(("copy-counts.tsv".into(), raw));
        html=html.replace("成员集合聚类","成员计数聚类")
          .replace("<nav><a href=\"matrix.tsv", "<nav><a href=\"copy-counts.tsv\" download>计数矩阵</a><a href=\"matrix.tsv")
          .replace("Jaccard 相似度，颜色越深，共有成员占并集的比例越高","加权 Jaccard 相似度，取各成员两组计数的较小值之和除以较大值之和。成员列表括号内依次为行组和列组计数，交集与曲线仍按是否出现统计");
        let json = serde_json::to_string(&sparse)?;
        format!("JSON.parse({json})")
    } else {
        "null".to_owned()
    };
    let (before, after) = html.split_once("@DATA@").unwrap();
    let html = format!("{before}{data}{}", after.replacen("@COUNTS@", &sparse, 1));
    files.push(("index.html".into(), html.into_bytes()));
    if details {
        crate::local::review::dispersion(&mut files)?;
    }
    archive(files, out)
}
