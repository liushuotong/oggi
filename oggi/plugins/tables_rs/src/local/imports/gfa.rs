use super::*;
mod compare;
mod containment;
mod lengths;
mod routes;
mod topology;
mod version2;
use std::collections::HashMap;

fn orientation(s: &str) -> bool {
    matches!(s, "+" | "-")
}
fn cigar(s: &str) -> bool {
    if s == "*" {
        return true;
    }
    let mut digits = false;
    for b in s.bytes() {
        if b.is_ascii_digit() {
            digits = true
        } else if digits && b"MIDNSHPX=".contains(&b) {
            digits = false
        } else {
            return false;
        }
    }
    !s.is_empty() && !digits
}
fn length(fields: &[&str]) -> Result<Option<u64>> {
    let mut tag = None;
    for t in &fields[3..] {
        if t.starts_with("LN:") {
            if tag.is_some() {
                return Err("Duplicate LN".into());
            }
            tag = Some(
                t.strip_prefix("LN:i:")
                    .ok_or("Expected integer LN")?
                    .parse::<u32>()? as u64,
            );
        }
    }
    if fields[2] == "*" {
        return Ok(tag);
    }
    let seq = fields[2];
    if seq.is_empty()
        || !seq
            .bytes()
            .all(|b| b.is_ascii_alphabetic() || matches!(b, b'.' | b'='))
    {
        return Err("Invalid segment sequence".into());
    }
    let n = seq.len() as u64;
    if tag.is_some_and(|l| l != n) {
        return Err("LN conflicts with sequence length".into());
    }
    Ok(Some(n))
}

type Files = Vec<(String, Vec<u8>)>;
struct Graph {
    source: &'static str,
    files: Files,
    points: Vec<(String, Option<u64>, usize)>,
}
pub(super) fn run(path: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let audit = v["topology"] == true;
    let review = v["paths"] == true;
    let other = v["reference"].as_str().filter(|s| !s.is_empty());
    let mut query = read(path, review, audit, other.map(|_| "compare.html"))?;
    if let Some(reference) = other {
        let mut target = read(reference, review, audit, Some("../compare.html"))?;
        if (review || audit) && query.source != "gfa" && target.source != "gfa" {
            return Err("Path and topology checks require at least one GFA graph".into());
        }
        query.files.extend(compare::report(
            v,
            &mut query.points,
            &mut target.points,
            query.source,
            target.source,
        )?);
        query.files.extend(
            target
                .files
                .drain(..)
                .map(|(name, data)| (format!("reference/{name}"), data)),
        );
    }
    if (review || audit) && other.is_none() && query.source != "gfa" {
        return Err("Path and topology checks require a GFA graph".into());
    }
    if v["review-details"] == true {
        crate::local::review::graphs(&mut query.files)?;
    }
    if v["report-audit"] == true {
        crate::local::review::audit::components(&mut query.files)?;
    }
    archive(query.files, out)
}
fn read(path: &str, review: bool, audit: bool, comparing: Option<&str>) -> Result<Graph> {
    const LIMIT: u64 = 128 << 20;
    let lower = path.to_ascii_lowercase();
    let name = lower.strip_suffix(".gz").unwrap_or(&lower);
    if name.ends_with(".fai") {
        return lengths::read(path, true, comparing);
    }
    if [".fa", ".fas", ".fna", ".fasta"]
        .iter()
        .any(|suffix| name.ends_with(suffix))
    {
        return lengths::read(path, false, comparing);
    }
    let mut data = String::new();
    crate::input(path)?
        .take(LIMIT + 1)
        .read_to_string(&mut data)?;
    if data.len() as u64 > LIMIT {
        return Err("GFA exceeds 128 MiB".into());
    }
    let data = data.trim_start_matches('\u{feff}');
    let v2 = name.ends_with(".gfa2")
        || data
            .lines()
            .any(|line| line.starts_with("H\t") && line.split('\t').any(|f| f == "VN:Z:2.0"));
    let mut ids = HashMap::new();
    let mut nodes = Vec::new();
    let mut links = Vec::new();
    let mut skipped = 0usize;
    let mut extra = Vec::new();
    let mut contained = Vec::new();
    let mut v2_reports = Vec::new();
    if v2 {
        v2_reports = version2::read(data, &mut ids, &mut nodes, &mut links, review)?;
    } else {
        for (i, line) in data.lines().enumerate() {
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let f: Vec<_> = line.split('\t').take(1025).collect();
            if f.len() > 1024 {
                return Err("Too many GFA fields".into());
            }
            match f[0] {
                "H" if !f
                    .iter()
                    .any(|v| v.starts_with("VN:") && !v.starts_with("VN:Z:1.")) => {}
                "C" if review => {
                    if contained.len() >= 20000 {
                        return Err("Too many GFA containment records".into());
                    }
                    contained.push((i + 1, line));
                }
                "P" | "W" | "J" if review => {
                    if extra.len() >= 20000 {
                        return Err("Too many path and jump records".into());
                    }
                    extra.push((i + 1, line));
                }
                "P" | "W" | "J" | "C" => skipped += 1,
                "S" if f.len() >= 3
                    && !f[1].is_empty()
                    && f[1].len() <= 256
                    && !f[1].starts_with(['*', '='])
                    && f[1].bytes().all(|c| c.is_ascii_graphic()) =>
                {
                    if nodes.len() >= 5000 {
                        return Err("Maximum 5000 segments".into());
                    }
                    if ids.insert(f[1], nodes.len()).is_some() {
                        return Err(format!("Duplicate segment at line {}", i + 1).into());
                    }
                    nodes.push((f[1], length(&f)?));
                }
                "L" if f.len() >= 6
                    && orientation(f[2])
                    && orientation(f[4])
                    && f[5].len() <= 1024
                    && cigar(f[5]) =>
                {
                    if links.len() >= 10000 {
                        return Err("Maximum 10000 links".into());
                    }
                    links.push((f[1], f[2], f[3], f[4], f[5]));
                }
                _ => {
                    return Err(
                        format!("Invalid or unsupported GFA1 record at line {}", i + 1).into(),
                    )
                }
            }
        }
    }
    if nodes.is_empty() {
        return Err("No GFA segments".into());
    }
    let mut adj = vec![vec![]; nodes.len()];
    let mut edges = Vec::new();
    let mut table = writer();
    table.write_record([
        "from",
        "from_orientation",
        "to",
        "to_orientation",
        "overlap",
    ])?;
    for (a, x, b, y, c) in links {
        let u = *ids.get(a).ok_or("Unknown link source")?;
        let v = *ids.get(b).ok_or("Unknown link target")?;
        adj[u].push(v);
        adj[v].push(u);
        edges.push((u, x, v, y, c));
        table.write_record([a, x, b, y, c])?;
    }
    let mut component = vec![0; nodes.len()];
    let mut groups = writer();
    groups.write_record([
        "component",
        "segments",
        "links",
        "known_bp",
        "unknown_lengths",
    ])?;
    let mut count = 0;
    for i in 0..nodes.len() {
        if component[i] != 0 {
            continue;
        }
        count += 1;
        component[i] = count;
        let mut todo = vec![i];
        let (mut size, mut degree, mut bp, mut unknown) = (0, 0, 0, 0);
        while let Some(u) = todo.pop() {
            size += 1;
            degree += adj[u].len();
            match nodes[u].1 {
                Some(n) => bp += n,
                None => unknown += 1,
            }
            for &v in &adj[u] {
                if component[v] == 0 {
                    component[v] = count;
                    todo.push(v)
                }
            }
        }
        groups.serialize((count, size, degree / 2, bp, unknown))?;
    }
    let mut segments = writer();
    segments.write_record(["id", "length_bp", "degree", "component"])?;
    let mut points = Vec::new();
    for (i, (id, len)) in nodes.iter().enumerate() {
        let row = (id, len, adj[i].len(), component[i]);
        segments.serialize(row)?;
        points.push(row);
    }
    let json = serde_json::to_string(&(&points, &edges, count, skipped))?.replace('<', "\\u003c");
    let mut page = include_str!("gfa.html").to_owned();
    let mut files = vec![
        ("segments.tsv".into(), segments.into_inner()?),
        ("links.tsv".into(), table.into_inner()?),
        ("components.tsv".into(), groups.into_inner()?),
    ];
    if audit {
        let (reports, state) = topology::analyze(&nodes, &edges, &component, count)?;
        files.extend(reports);
        page = page.replace("const audit=null;", &format!("const audit={state};"));
    }
    if v2 {
        files.extend(v2_reports);
        page = page
            .replace("组装图浏览", "GFA2 图浏览")
            .replace("无向 L 连接", "无向 E 边")
            .replace("方向和重叠", "方向和比对字段")
            .replace(
                "已略过 '+ignored+' 条路径、跳跃或包含记录。",
                "仅 E 边参与分量计算。间隙与其他记录见 GFA2 明细。",
            )
            .replacen("</nav>", r#"<a href="gfa2.html">GFA2 明细 →</a></nav>"#, 1);
    }
    let mut page = if review && !v2 {
        let mut reports = routes::review(&extra, &ids, &edges, &component)?;
        if !contained.is_empty() {
            files.extend(containment::review(&contained, &ids, &nodes, &component)?);
            let link = r#"<a href="containment.html" style="color:#146a67;font-weight:700">包含记录 →</a>"#;
            page = page.replacen("</nav>", &format!("{link}</nav>"), 1);
            for (name, content) in &mut reports {
                if name == "paths.html" {
                    *content = std::str::from_utf8(content)?
                        .replacen("</nav>", &format!("{link}</nav>"), 1)
                        .into_bytes();
                }
            }
        }
        files.extend(reports);
        page.replace(
            "<nav>",
            r#"<nav><a href="paths.html" style="color:#146a67;font-weight:700">查看路径检查 →</a>"#,
        )
        .replace(
            "条路径、跳跃或包含记录",
            "条记录。分量只按 L 连接计算，路径、跳跃和包含关系另行检查",
        )
    } else {
        page
    };
    if comparing.is_some() || review || v2 {
        page = page.replace(
            "draw()\n</script>",
            r#"draw()
function jumpToSegment(){
 const m=/^#segment-(\d+)$/.exec(location.hash);
 if(m&&nodes[+m[1]])focusNode(+m[1])
}
window.addEventListener('hashchange',jumpToSegment);jumpToSegment()
</script>"#,
        );
    }
    if let Some(link) = comparing {
        page = page.replacen(
            "<nav>",
            &format!(
                r#"<nav><a href="{link}" style="color:#146a67;font-weight:700">双图比较 →</a>"#
            ),
            1,
        );
    }
    files.insert(
        0,
        (
            "index.html".into(),
            page.replacen("__GRAPH__", &json, 1).into_bytes(),
        ),
    );
    Ok(Graph {
        source: "gfa",
        files,
        points: points
            .into_iter()
            .map(|(id, len, _, c)| (id.to_string(), *len, c))
            .collect(),
    })
}
