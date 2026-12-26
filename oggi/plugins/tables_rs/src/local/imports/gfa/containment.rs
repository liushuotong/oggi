// A GFA1 C record is a declaration, never an L edge. Preserve forward positions.
use super::*;

pub(super) fn review(
    records: &[(usize, &str)],
    ids: &HashMap<&str, usize>,
    nodes: &[(&str, Option<u64>)],
    components: &[usize],
) -> Result<Files> {
    let mut table = writer();
    table.write_record([
        "line",
        "container",
        "container_orientation",
        "contained",
        "contained_orientation",
        "position",
        "overlap",
        "container_component",
        "contained_component",
        "status",
    ])?;
    let mut rows = Vec::with_capacity(records.len());
    for &(line, text) in records {
        let f: Vec<_> = text.split('\t').take(7).collect();
        if f.len() != 7
            || !orientation(f[2])
            || !orientation(f[4])
            || [f[1], f[3]].iter().any(|id| {
                id.is_empty()
                    || id.len() > 256
                    || id.starts_with(['*', '='])
                    || !id.bytes().all(|x| x.is_ascii_graphic())
            })
            || !f[5].bytes().all(|b| b.is_ascii_digit())
            || f[6].len() > 1024
            || !cigar(f[6])
        {
            return Err(format!("Invalid GFA containment at line {line}").into());
        }
        let pos = f[5]
            .parse::<u64>()
            .map_err(|_| format!("Invalid containment position at line {line}"))?;
        let a = ids.get(f[1]).copied();
        let b = ids.get(f[3]).copied();
        let mut issues = Vec::new();
        if let Some(i) = a {
            match nodes[i].1 {
                None => issues.push("unknown_length"),
                Some(n) if pos >= n => issues.push("outside_container"),
                _ => {}
            }
        } else {
            issues.push("missing_container")
        }
        if b.is_none() {
            issues.push("missing_contained")
        }
        if issues.is_empty() {
            issues.push("ok")
        }
        let status = issues.join(",");
        let fields = (
            line,
            f[1],
            f[2],
            f[3],
            f[4],
            pos.to_string(),
            f[6],
            a.map(|i| components[i]),
            b.map(|i| components[i]),
            status,
        );
        table.serialize(&fields)?;
        rows.push((fields, a, b));
    }
    let data = serde_json::to_string(&rows)?.replace('<', "\\u003c");
    let page = include_str!("containment.html").replacen("__ROWS__", &data, 1);
    Ok(vec![
        ("containment.tsv".into(), table.into_inner()?),
        ("containment.html".into(), page.into_bytes()),
    ])
}
