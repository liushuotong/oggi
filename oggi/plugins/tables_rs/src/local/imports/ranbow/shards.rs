// Reparse result.sing first. The side tables may supply only the partition
// boundaries, never the selected counts, scores or aggregate statistics.
use super::*;

fn rows(data: &[u8]) -> csv::Reader<&[u8]> {
    csv::ReaderBuilder::new().delimiter(b'\t').from_reader(data)
}
pub(super) fn restore(raw: Report, summary: &str, selected: &str) -> Result<Report> {
    let mut rebuilt = new_report()?;
    let mut selections = rows(raw.chosen.get_ref());
    let mut records = selections.records();
    let mut previous = String::new();
    for (i, row) in rows(summary.as_bytes()).records().enumerate() {
        let row = row?;
        if row.len() != 8 || i > 4096 {
            return Err("Invalid Ranbow summary".into());
        }
        let id = &row[0];
        if id == "all" {
            break;
        }
        if i == 4096
            || id <= previous.as_str()
            || (id == "input" && i != 0)
            || (id != "input" && id.parse::<u32>()?.to_string() != id)
        {
            return Err("Invalid stored Ranbow processor order".into());
        }
        previous = id.to_owned();
        let n = row[2].parse::<u64>()?;
        let mut stats = Stats::default();
        for k in 0..n {
            let item = records
                .next()
                .ok_or("More stored records than selections")??;
            let counts = pair(&item[2], &item[3])?;
            let ties = if item[4].is_empty() {
                None
            } else {
                Some(item[4].parse::<usize>()?)
            };
            stats.add(counts, ties.unwrap_or(0));
            rebuilt
                .chosen
                .serialize((id, k + 1, counts.0, counts.1, ties))?;
        }
        let kind = if n == 0 {
            "empty"
        } else {
            raw.format.ok_or("Missing Ranbow format")?
        };
        stats.write(&mut rebuilt.summary, id, kind)?;
    }
    raw.total.write(&mut rebuilt.summary, "all", "total")?;
    rebuilt.chosen.flush()?;
    rebuilt.summary.flush()?;
    if records.next().is_some()
        || rebuilt.chosen.get_ref() != selected.as_bytes()
        || rebuilt.summary.get_ref() != summary.as_bytes()
    {
        return Err("Ranbow side tables disagree with the merged evaluation".into());
    }
    rebuilt.total = raw.total;
    rebuilt.format = raw.format;
    rebuilt.merged = raw.merged;
    Ok(rebuilt)
}

fn partitions(r: &Report) -> Result<BTreeMap<u32, Stats>> {
    let mut result = BTreeMap::new();
    for row in rows(r.summary.get_ref()).records() {
        let row = row?;
        if matches!(&row[0], "all" | "input") {
            continue;
        }
        result.insert(
            row[0].parse()?,
            Stats {
                records: row[2].parse()?,
                matches: row[3].parse()?,
                mismatches: row[4].parse()?,
                perfect: row[5].parse()?,
                ties: row[6].parse()?,
            },
        );
    }
    Ok(result)
}

pub(super) fn contrast(a: &Report, b: &Report, html: &mut String) -> Result<Option<Vec<u8>>> {
    let (left, right) = (partitions(a)?, partitions(b)?);
    if left.is_empty() || right.is_empty() {
        return Ok(None);
    }
    let mut table = writer();
    table.write_record([
        "processor",
        "presence",
        "metric",
        "first",
        "second",
        "second_minus_first",
    ])?;
    html.push_str("<h2>分片汇总变化</h2><p>仅当两次分片规则一致时才适合按编号比较。空分片计为 0，缺失分片显示为 —。<a href='shards.tsv'>下载全部指标</a></p><table><tr><th>分片<th>第一份记录<th>第二份记录<th>匹配变化<th>不匹配变化</tr>");
    for id in left.keys().chain(right.keys()).collect::<BTreeSet<_>>() {
        let (x, y) = (left.get(id), right.get(id));
        let state = match (x, y) {
            (None, _) => "second_only",
            (_, None) => "first_only",
            _ => "both",
        };
        let show = |n: Option<u64>| n.map_or("—".into(), |k| k.to_string());
        let mut deltas = Vec::new();
        for (metric, l, r) in [
            ("records", x.map(|s| s.records), y.map(|s| s.records)),
            ("matches", x.map(|s| s.matches), y.map(|s| s.matches)),
            (
                "mismatches",
                x.map(|s| s.mismatches),
                y.map(|s| s.mismatches),
            ),
            ("perfect", x.map(|s| s.perfect), y.map(|s| s.perfect)),
            ("tied_best", x.map(|s| s.ties), y.map(|s| s.ties)),
        ] {
            let delta = l.zip(r).map(|(l, r)| i128::from(r) - i128::from(l));
            table.serialize((id, state, metric, l, r, delta))?;
            deltas.push(delta.map_or("—".into(), |n| format!("{n:+}")));
        }
        write!(
            html,
            "<tr><td>{id}<td>{}<td>{}<td>{}<td>{}</tr>",
            show(x.map(|s| s.records)),
            show(y.map(|s| s.records)),
            deltas[1],
            deltas[2]
        )?;
    }
    html.push_str("</table>");
    Ok(Some(table.into_inner()?))
}
