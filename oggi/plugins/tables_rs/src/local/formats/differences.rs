// Decode the alignment already recorded in a PAF cs tag. No sequence data
// are retained. Coordinates in both axes are 0-based and forward-oriented.
use super::*;
use crate::local::paf_source::{self, Filters, Records, Source};

fn span(s: &mut &[u8], digits: bool) -> Result<u64> {
    let n = s
        .iter()
        .take_while(|&&b| {
            if digits {
                b.is_ascii_digit()
            } else {
                b"acgtnACGTN".contains(&b)
            }
        })
        .count();
    if n == 0 {
        return Err("Missing cs operand".into());
    }
    let value = if digits {
        std::str::from_utf8(&s[..n])?.parse()?
    } else {
        n as u64
    };
    if value == 0 {
        return Err("Zero cs length".into());
    }
    *s = &s[n..];
    Ok(value)
}
fn dinucleotide(s: &mut &[u8]) -> Result<()> {
    if s.len() < 2 || !s[..2].iter().all(|b| b"acgtnACGTN".contains(b)) {
        return Err("Expected two cs bases".into());
    }
    *s = &s[2..];
    Ok(())
}
fn checked_id<'a>(ids: &mut BTreeMap<String, u64>, id: &'a str, length: &str) -> Result<&'a str> {
    let n = length.parse::<u64>()?;
    if id.is_empty()
        || id.len() > 512
        || id.chars().any(char::is_control)
        || ids.insert(id.to_string(), n).is_some_and(|prev| prev != n)
    {
        return Err("Invalid PAF identifier or inconsistent size".into());
    }
    Ok(id)
}
struct Selection {
    source: Option<Source>,
    filters: Option<Filters>,
    lengths: [BTreeMap<String, u64>; 2],
    rows: csv::StringRecordsIntoIter<std::io::Cursor<String>>,
}
fn table(text: String, header: &str) -> Result<csv::Reader<std::io::Cursor<String>>> {
    let mut reader = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(std::io::Cursor::new(text));
    if !reader.headers()?.iter().eq(header.split_whitespace()) {
        return Err("Unexpected graph report columns".into());
    }
    Ok(reader)
}
impl Selection {
    fn open(path: &str, v: &Value) -> Result<Self> {
        if v["report"] != true {
            return Err("--graph-report requires --report".into());
        }
        let mut zip = zip::ZipArchive::new(File::open(path)?)?;
        if v["entry-count"].as_u64() != Some(zip.len() as u64) {
            return Err("Ambiguous graph report".into());
        }
        let mut budget = 64u64 << 20;
        let mut lengths = [BTreeMap::new(), BTreeMap::new()];
        let coverage = crate::local::archive_text(&mut zip, "coverage.tsv", &mut budget)?;
        for record in table(
            coverage,
            "side segment component length length_source alignments covered fraction",
        )?
        .records()
        {
            let r = record?;
            let side = match &r[0] {
                "query" => 0,
                "reference" => 1,
                _ => return Err("Invalid graph side".into()),
            };
            let length = if r[3].is_empty() { 0 } else { r[3].parse()? };
            if lengths[side].insert(r[1].to_string(), length).is_some() {
                return Err("Duplicate graph segment".into());
            }
        }
        let audit = crate::local::archive_text(&mut zip, "alignment-audit.tsv", &mut budget)?;
        let rows=table(audit,"line query q_start q_end strand reference r_start r_end matches columns identity mapq status")?.into_records();
        let source = if zip.file_names().any(|s| s == "paf-source.json") {
            Some(Source::read(&crate::local::archive_text(
                &mut zip,
                "paf-source.json",
                &mut 4096,
            )?)?)
        } else {
            None
        };
        let filters = source.as_ref().map(Source::filters).transpose()?;
        Ok(Self {
            lengths,
            rows,
            source,
            filters,
        })
    }
    fn check(&mut self, line: usize, r: &[&str]) -> Result<String> {
        let a = self.rows.next().ok_or("Missing graph audit row")??;
        if a[0].parse::<usize>()? != line
            || a[1] != *r[0]
            || a[4] != *r[4]
            || a[5] != *r[5]
            || self.lengths[0].get(r[0]) != Some(&r[1].parse()?)
            || self.lengths[1].get(r[5]) != Some(&r[6].parse()?)
            || a[10].parse::<f64>()? != r[9].parse::<u64>()? as f64 / r[10].parse::<u64>()? as f64
            || !matches!(
                &a[12],
                "kept" | "short" | "identity" | "mapq" | "unknown_mapq"
            )
        {
            return Err("Graph report does not match PAF".into());
        }
        for (i, j) in [(2, 2), (3, 3), (6, 7), (7, 8), (8, 9), (9, 10), (11, 11)] {
            if a[i].parse::<u64>()? != r[j].parse::<u64>()? {
                return Err("Graph report does not match PAF".into());
            }
        }
        if let Some(filters) = self.filters {
            if filters.status(r[10].parse()?, a[10].parse()?, r[11].parse()?) != &a[12] {
                return Err("Graph selection status disagrees with recorded filters".into());
            }
        }
        Ok(a[12].to_owned())
    }
}
#[derive(Default)]
struct Group {
    spans: Vec<(u64, u64, bool)>,
    reverse: usize,
    exact: usize,
    counts: [usize; 4],
}

// Half-open intervals in the original orientation. Coverage includes skipped spans.
fn union(spans: &[(u64, u64, bool)], tagged_only: bool) -> u64 {
    let (mut end, mut covered) = (0, 0);
    for &(a, b, known) in spans {
        if tagged_only && !known {
            continue;
        }
        covered += b.saturating_sub(end.max(a));
        end = end.max(b);
    }
    covered
}

type Groups = BTreeMap<(bool, String), Group>;
fn overview(groups: Groups) -> Result<(Vec<u8>, String)> {
    let mut table = writer();
    table.write_record([
        "axis",
        "name",
        "alignments",
        "reverse",
        "missing_cs",
        "zero_events",
        "span_union_bp",
        "tagged_union_bp",
        "substitutions",
        "insertions",
        "deletions",
        "skips",
    ])?;
    let mut data = Vec::with_capacity(groups.len());
    for ((query, name), mut g) in groups {
        g.spans.sort_unstable();
        let missing = g.spans.iter().filter(|s| !s.2).count();
        let counts = if missing == g.spans.len() {
            [None; 4]
        } else {
            g.counts.map(Some)
        };
        let row = (
            if query { "query" } else { "target" },
            name,
            g.spans.len(),
            g.reverse,
            missing,
            g.exact,
            union(&g.spans, false),
            union(&g.spans, true),
            counts[0],
            counts[1],
            counts[2],
            counts[3],
        );
        table.serialize(&row)?;
        data.push(row);
    }
    Ok((
        table.into_inner()?,
        serde_json::to_string(&data)?.replace('<', "\\u003c"),
    ))
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let report = v["report"] == true;
    let mut events = writer();
    let mut summary = writer();
    events.write_record([
        "alignment",
        "target",
        "target_start",
        "target_end",
        "query",
        "query_start",
        "query_end",
        "strand",
        "type",
        "length",
    ])?;
    summary.write_record([
        "alignment",
        "target",
        "target_start",
        "target_end",
        "query",
        "query_start",
        "query_end",
        "strand",
        "mapq",
        "identical_bp",
        "substitutions",
        "inserted_bp",
        "deleted_bp",
        "skipped_bp",
        "events",
    ])?;
    let mut plots = Vec::new();
    let mut groups = Groups::new();
    let (mut targets, mut queries) = (BTreeMap::new(), BTreeMap::new());
    let (mut rows, mut total) = (0usize, 0usize);
    let mut selection = v["graph-report"]
        .as_str()
        .filter(|s| !s.is_empty())
        .map(|s| Selection::open(s, v))
        .transpose()?;
    let mut audit = writer();
    audit.write_record([
        "line",
        "query",
        "reference",
        "status",
        "alignment",
        "detail",
    ])?;
    let mut records = Records::default();
    numbered(path, 12, false, |line, raw, r| {
        let tagged = r[12..].iter().any(|s| s.starts_with("cs:"));
        if let Some(sel) = selection.as_mut() {
            records.add(line, raw);
            let status = sel.check(line, r)?;
            let kept = status == "kept";
            audit.serialize((
                line,
                r[0],
                r[5],
                status,
                kept.then_some(rows + 1),
                if !kept {
                    "filtered"
                } else if tagged {
                    "decoded"
                } else {
                    "missing_cs"
                },
            ))?;
            if !kept {
                return Ok(());
            }
        }
        rows += 1;
        if rows > 100000 {
            return Err("Report exceeds 100000 alignments".into());
        }
        let q = checked_id(&mut queries, r[0], r[1])?;
        let t = checked_id(&mut targets, r[5], r[6])?;
        let (qa, qb) = interval(r[2], r[3])?;
        let (ta, tb) = interval(r[7], r[8])?;
        let mapq = r[11].parse::<u8>()?;
        let matches = r[9].parse::<u64>()?;
        let block = r[10].parse::<u64>()?;
        if qb > queries[q]
            || tb > targets[t]
            || !matches!(r[4], "+" | "-")
            || matches > block
            || block == 0
        {
            return Err("Invalid PAF alignment".into());
        }
        if report && (tb > 9007199254740991 || qb > 9007199254740991) {
            return Err("Coordinates exceed exact browser precision".into());
        }
        let mut record = |counts: [usize; 4]| {
            for (axis, id, a, b) in [(false, t, ta, tb), (true, q, qa, qb)] {
                let g = groups.entry((axis, id.to_owned())).or_default();
                g.spans.push((a, b, tagged));
                g.reverse += usize::from(r[4] == "-");
                g.exact += usize::from(tagged && counts == [0; 4]);
                for (sum, n) in g.counts.iter_mut().zip(counts) {
                    *sum += n;
                }
            }
        };
        if selection.is_some() && !tagged {
            record([0; 4]);
            summary.serialize((
                rows, t, ta, tb, q, qa, qb, r[4], mapq, "", "", "", "", "", "",
            ))?;
            plots.push((
                t.to_owned(),
                ta,
                tb,
                q.to_owned(),
                qa,
                qb,
                r[4] == "-",
                vec![],
                Some(line),
                false,
            ));
            return Ok(());
        }
        let mut tags = r[12..].iter().filter(|s| s.starts_with("cs:"));
        let mut cs = tags
            .next()
            .and_then(|s| s.strip_prefix("cs:Z:"))
            .ok_or("Expected a cs:Z tag")?
            .as_bytes();
        if cs.is_empty() || tags.next().is_some() {
            return Err("Empty or repeated cs tag".into());
        }
        let (mut x, mut consumed) = (ta, 0u64);
        let mut sizes = [0u64; 5];
        let mut marks = vec![];
        let mut counts = [0; 4];
        let before = total;
        while let Some((&op, rest)) = cs.split_first() {
            cs = rest;
            let (kind, n) = match op {
                b':' => (0, span(&mut cs, true)?),
                b'=' => (0, span(&mut cs, false)?),
                b'*' => {
                    dinucleotide(&mut cs)?;
                    (1, 1)
                }
                b'+' => (2, span(&mut cs, false)?),
                b'-' => (3, span(&mut cs, false)?),
                b'~' => {
                    dinucleotide(&mut cs)?;
                    let n = span(&mut cs, true)?;
                    dinucleotide(&mut cs)?;
                    (4, n)
                }
                _ => return Err("Unknown cs operation".into()),
            };
            let dx = if kind == 2 { 0 } else { n };
            let dq = if kind >= 3 { 0 } else { n };
            if dx > tb - x || dq > qb - qa - consumed {
                return Err("cs exceeds PAF span".into());
            }
            sizes[kind] += n;
            if kind != 0 {
                total += 1;
                if total > 500000 || events.get_ref().len() > 96 << 20 {
                    return Err("Difference report exceeds size limit".into());
                }
                let start = if r[4] == "+" {
                    qa + consumed
                } else {
                    qb - consumed - dq
                };
                let name = ["", "substitution", "insertion", "deletion", "skip"][kind];
                events.serialize((rows, t, x, x + dx, q, start, start + dq, r[4], name, n))?;
                if report {
                    counts[kind - 1] += 1;
                    marks.push((kind, x, x + dx, start, start + dq, n))
                }
            }
            x += dx;
            consumed += dq;
        }
        if x != tb || consumed != qb - qa {
            return Err("cs does not cover both PAF spans".into());
        }
        let [same, sub, ins, del, skip] = sizes;
        summary.serialize((
            rows,
            t,
            ta,
            tb,
            q,
            qa,
            qb,
            r[4],
            mapq,
            same,
            sub,
            ins,
            del,
            skip,
            total - before,
        ))?;
        if report {
            record(counts);
            plots.push((
                t.to_string(),
                ta,
                tb,
                q.to_string(),
                qa,
                qb,
                r[4] == "-",
                marks,
                selection.as_ref().map(|_| line),
                true,
            ));
        }
        Ok(())
    })?;
    if selection.as_mut().is_some_and(|s| s.rows.next().is_some()) {
        return Err("Extra graph audit rows".into());
    }
    if !report {
        out.write_all(&events.into_inner()?)?;
        return Ok(());
    }
    let data = serde_json::to_string(&plots)?.replace('<', "\\u003c");
    let mut files = Vec::new();
    if v["review-details"] == true {
        let mut w = writer();
        w.write_record([
            "axis",
            "name",
            "union_bp",
            "single_bp",
            "multi_bp",
            "max_depth",
            "span_bp",
        ])?;
        for ((query, name), g) in &groups {
            let mut events = BTreeMap::<u64, i64>::new();
            for &(a, b, _) in &g.spans {
                *events.entry(a).or_default() += 1;
                *events.entry(b).or_default() -= 1;
            }
            let (mut prev, mut depth, mut one, mut multi, mut peak, mut span) =
                (0, 0i64, 0, 0, 0, 0u128);
            for (at, change) in events {
                let width = at - prev;
                if depth == 1 {
                    one += width;
                } else if depth > 1 {
                    multi += width;
                }
                if width > 0 {
                    peak = peak.max(depth);
                }
                span += width as u128 * depth as u128;
                prev = at;
                depth += change;
            }
            w.serialize((
                if *query { "query" } else { "target" },
                name,
                one + multi,
                one,
                multi,
                peak,
                span,
            ))?;
        }
        crate::local::review::publish(
            &mut files,
            "记录区间重叠",
            "按两轴分别统计已有半开区间，包含跳过的跨度。相邻区间不算重叠，累计跨度重复计数。",
            w.into_inner()?,
        )?;
    }
    let (table, groups) = overview(groups)?;
    let html = include_str!("differences.html").replacen(
        "__DATA__",
        &format!("{data}, groups={groups}"),
        1,
    );

    let html = if let Some(sel) = &selection {
        let (notice, table) = paf_source::check(
            sel.source.as_ref(),
            records,
            v["allow-unverified-tags"] == true,
        )?;
        files.push(("source-check.tsv".into(), table));
        html.replacen("</header>", &format!("</header>{notice}"), 1)
    } else {
        html
    };
    files.extend([
        ("differences.tsv".into(), events.into_inner()?),
        ("overview.tsv".into(), table),
        ("alignments.tsv".into(), summary.into_inner()?),
        ("index.html".into(), html.into_bytes()),
    ]);
    if selection.is_some() {
        files.push(("selection.tsv".into(), audit.into_inner()?))
    }
    if v["report-audit"] == true {
        crate::local::review::audit::quality(&mut files)?;
    }
    archive(files, out)
}
