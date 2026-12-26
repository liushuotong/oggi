// Display precomputed PAF intervals. No bases, aligner or path inference.
use super::*;
use crate::local::paf_source::{Filters, Records};
use std::io::{BufRead, BufReader};
type Node = (String, Option<u64>, usize);
type Span = (u64, u64);

struct Side<'a> {
    nodes: &'a mut [Node],
    ids: HashMap<String, usize>,
    spans: Vec<Vec<Span>>,
    supplied: Vec<bool>,
}
impl<'a> Side<'a> {
    fn new(nodes: &'a mut [Node]) -> Self {
        Self {
            ids: nodes
                .iter()
                .enumerate()
                .map(|(i, n)| (n.0.clone(), i))
                .collect(),
            spans: vec![Vec::new(); nodes.len()],
            supplied: nodes.iter().map(|n| n.1.is_some()).collect(),
            nodes,
        }
    }
    fn check(&mut self, id: &str, len: u64, start: u64, end: u64, line: usize) -> Result<usize> {
        let i = *self
            .ids
            .get(id)
            .ok_or_else(|| format!("Unknown segment {id} at PAF line {line}"))?;
        if len > u32::MAX as u64
            || start >= end
            || end > len
            || self.nodes[i].1.is_some_and(|v| v != len)
        {
            return Err(format!(
                "Invalid interval or conflicting length for {id} at PAF line {line}"
            )
            .into());
        }
        self.nodes[i].1 = Some(len);
        Ok(i)
    }
    fn coverage(&mut self, side: &str, input_source: &str, w: &mut Table) -> Result<()> {
        for (i, (id, len, component)) in self.nodes.iter().enumerate() {
            let spans = &mut self.spans[i];
            spans.sort_unstable();
            let (mut covered, mut last) = (0, 0);
            for &(a, b) in spans.iter() {
                covered += b.saturating_sub(a.max(last));
                last = last.max(b)
            }
            let source = if self.supplied[i] {
                input_source
            } else if len.is_some() {
                "paf"
            } else {
                "unknown"
            };
            w.serialize((
                side,
                id,
                component,
                len,
                source,
                spans.len(),
                covered,
                len.filter(|n| *n > 0).map(|n| covered as f64 / n as f64),
            ))?;
        }
        Ok(())
    }
}
pub(super) fn report(
    v: &Value,
    query: &mut [Node],
    reference: &mut [Node],
    query_source: &str,
    reference_source: &str,
) -> Result<Files> {
    let path = field(v, "alignments")?;
    let min = v["min-block"]
        .as_u64()
        .filter(|m| (1..=u32::MAX as u64).contains(m))
        .ok_or("Invalid minimum block size")?;
    let identity = v["min-identity"]
        .as_f64()
        .filter(|m| (0.0..=1.).contains(m))
        .ok_or("Invalid match fraction")?;
    let quality = v["min-mapq"]
        .as_u64()
        .filter(|m| *m <= 254)
        .ok_or("Invalid mapping quality")?;
    let mut q = Side::new(query);
    let mut r = Side::new(reference);
    let mut audit = writer();
    audit.write_record([
        "line",
        "query",
        "q_start",
        "q_end",
        "strand",
        "reference",
        "r_start",
        "r_end",
        "matches",
        "columns",
        "identity",
        "mapq",
        "status",
    ])?;
    let mut kept = Vec::new();
    let filters = Filters(min, identity, quality);
    let mut records = Records::default();
    let limit = 128u64 << 20;
    let mut input = BufReader::new(crate::input(path)?.take(limit + 1));
    let mut bytes = 0u64;
    let mut count = 0;
    let mut line = String::new();
    let mut i = 0;
    loop {
        line.clear();
        let n = input.read_line(&mut line)?;
        if n == 0 {
            break;
        }
        i += 1;
        bytes += n as u64;
        if bytes > limit {
            return Err("PAF exceeds 128 MiB".into());
        }
        let line = line
            .strip_suffix("\r\n")
            .or_else(|| line.strip_suffix('\n'))
            .unwrap_or(&line);
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        records.add(i, line);
        count += 1;
        if count > 100000 {
            return Err("Maximum 100000 PAF rows".into());
        }
        let f: Vec<_> = line.split('\t').take(12).collect();
        if f.len() != 12 || !orientation(f[4]) {
            return Err(format!("Expected oriented PAF at line {i}").into());
        }
        let number = |k: usize| {
            f[k].parse::<u32>()
                .map(u64::from)
                .map_err(|_| format!("Invalid PAF number at line {i}"))
        };
        let (a, b, c, d) = (number(2)?, number(3)?, number(7)?, number(8)?);
        let x = q.check(f[0], number(1)?, a, b, i)?;
        let y = r.check(f[5], number(6)?, c, d, i)?;
        let (m, n, mq) = (number(9)?, number(10)?, number(11)?);
        if n == 0 || m > n || m > (b - a).min(d - c) || mq > 255 {
            return Err(format!("Invalid PAF counts at line {i}").into());
        }
        let frac = m as f64 / n as f64;
        let status = filters.status(n, frac, mq);
        if status == "kept" {
            q.spans[x].push((a, b));
            r.spans[y].push((c, d));
            kept.push((i, x, a, b, f[4] == "+", y, c, d, frac, mq));
        }
        audit.serialize((i, f[0], a, b, f[4], f[5], c, d, m, n, frac, mq, status))?;
    }
    if count == 0 {
        return Err("Empty PAF".into());
    }
    let mut coverage = writer();
    coverage.write_record([
        "side",
        "segment",
        "component",
        "length",
        "length_source",
        "alignments",
        "covered",
        "fraction",
    ])?;
    q.coverage("query", query_source, &mut coverage)?;
    r.coverage("reference", reference_source, &mut coverage)?;
    let json = serde_json::to_string(&(&q.nodes, &r.nodes, kept, count))?.replace('<', "\\u003c");
    let mut template = include_str!("compare.html").to_owned();
    if query_source != "gfa" || reference_source != "gfa" {
        let label = format!(
            "{} × {}",
            query_source.to_ascii_uppercase(),
            reference_source.to_ascii_uppercase()
        );
        template = template
            .replace("OGGI　/　GFA", &format!("OGGI　/　{label}"))
            .replace("按 GFA 顺序", "按输入顺序");
    }
    let page = template.replace("/*DATA*/", &json);
    Ok(vec![
        ("paf-source.json".into(), filters.encode(records)?),
        ("alignment-audit.tsv".into(), audit.into_inner()?),
        ("coverage.tsv".into(), coverage.into_inner()?),
        ("compare.html".into(), page.into_bytes()),
    ])
}
