// Join only validated selected rows. Row order is not a cross-report identifier.
use super::*;
#[path = "groups.rs"]
mod groups;
type Key<'a> = (String, &'a str);
struct Choice<'a> {
    label: &'a str,
    counts: Pair,
    ties: usize,
    ordinal: usize,
}
fn visit<'a>(
    r: &'a Report,
    mut accept: impl FnMut(&str, &'a str, Choice<'a>) -> Result<()>,
) -> Result<()> {
    if r.total.records > 200_000 {
        return Err("At most 200000 records per comparison; use --summary-only".into());
    }
    let mut count = 0;
    let mut table = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(r.chosen.get_ref().as_slice());
    let mut selected = table.records();
    for (i, line) in r
        .merged
        .lines()
        .map(str::trim)
        .filter(|s| s.starts_with("++++\t"))
        .enumerate()
    {
        let row = selected.next().ok_or("Missing selection")??;
        let fields: Vec<_> = line.split('\t').collect();
        let choice = Choice {
            label: fields[2],
            counts: pair(&row[2], &row[3])?,
            ties: row[4].parse()?,
            ordinal: i + 1,
        };
        accept(&row[0], fields[1], choice)?;
        count += 1;
    }
    if count != r.total.records || selected.next().is_some() {
        return Err("Inconsistent selection count".into());
    }
    Ok(())
}
fn index(r: &Report, shards: bool) -> Result<BTreeMap<Key<'_>, Choice<'_>>> {
    let mut map = BTreeMap::new();
    visit(r, |processor, id, choice| {
        if shards && processor == "input" {
            return Err("Matching by processor requires two sharded ZIPs".into());
        }
        let key = (
            if shards {
                processor.to_owned()
            } else {
                String::new()
            },
            id,
        );
        if map.insert(key, choice).is_some() {
            return Err(
                "Duplicate selected ID; use --by-shard for stable processors or --summary-only"
                    .into(),
            );
        }
        Ok(())
    })?;
    Ok(map)
}
fn ratio(s: &Stats) -> Option<f64> {
    let n = s.matches + s.mismatches;
    (n != 0).then(|| s.matches as f64 / n as f64)
}
pub(super) fn run(a: Report, b: Report, v: &Value, out: &mut impl Write) -> Result<()> {
    let shards = v["by-shard"] == true;
    let paired = v["summary-only"] != true
        && a.format == Some("candidates")
        && b.format == Some("candidates");
    if shards && !paired {
        return Err("Processor matching requires candidate reports".into());
    }
    let mut files = vec![];
    let mut totals = writer();
    totals.write_record(["metric", "first", "second", "second_minus_first"])?;
    let mut html = String::from(
        r#"<!doctype html><html lang="zh"><meta charset="utf-8"><title>Ranbow 评估对照</title><style>body{max-width:850px;margin:4vh auto;padding:18px;font:16px/1.6 system-ui;color:#193746}table{border-collapse:collapse;width:100%}th,td{padding:8px;text-align:right;border-bottom:1px solid #d9e6ed}th:first-child,td:first-child{text-align:left}th{background:#e4f4f0}a{color:#086859}</style><h1>Ranbow 评估对照</h1><p>差值为第二份减第一份。匹配率以全部匹配与不匹配次数之和为分母。</p><table><tr><th>指标<th>第一份<th>第二份<th>差值</tr>"#,
    );
    let (x, y) = (&a.total, &b.total);
    for (name, title, l, r) in [
        ("records", "选中记录", x.records, y.records),
        ("matches", "匹配", x.matches, y.matches),
        ("mismatches", "不匹配", x.mismatches, y.mismatches),
        ("perfect", "完全匹配", x.perfect, y.perfect),
    ] {
        let delta = i128::from(r) - i128::from(l);
        totals.serialize((name, l, r, delta))?;
        html.push_str(&format!("<tr><td>{title}<td>{l}<td>{r}<td>{delta:+}</tr>"));
    }
    let (l, r) = (ratio(x), ratio(y));
    let diff = l.zip(r).map(|(l, r)| r - l);
    totals.serialize(("match_fraction", l, r, diff))?;
    let fmt = |val: Option<f64>| val.map_or("—".into(), |f| format!("{:.4}", f));
    html.push_str(&format!("<tr><td>匹配率<td>{}<td>{}<td>{}</tr></table><p><a href='comparison.tsv'>下载对照表</a></p>",fmt(l),fmt(r),fmt(diff)));
    if v["group-ids"] == true {
        if !paired || shards {
            return Err(
                "Grouped comparison requires two candidate reports without shard or summary mode"
                    .into(),
            );
        }
        files.extend(groups::report(&a, &b, &mut html)?);
    } else if paired {
        let (left, right) = (index(&a, shards)?, index(&b, shards)?);
        let mut rows = writer();
        rows.write_record([
            "processor",
            "read_id",
            "status",
            "first_row",
            "second_row",
            "first_label",
            "second_label",
            "first_matches",
            "second_matches",
            "first_mismatches",
            "second_mismatches",
            "first_best_count",
            "second_best_count",
        ])?;
        let mut counts = [0usize; 5];
        for key in left.keys().chain(right.keys()).collect::<BTreeSet<_>>() {
            let (first, second) = (left.get(key), right.get(key));
            let state = match (first, second) {
                (Some(l), Some(r)) if l.label != r.label => 1,
                (Some(l), Some(r)) if l.counts != r.counts || l.ties != r.ties => 2,
                (Some(_), Some(_)) => 0,
                (Some(_), None) => 3,
                _ => 4,
            };
            counts[state] += 1;
            rows.serialize((
                &key.0,
                key.1,
                [
                    "same",
                    "label_changed",
                    "metrics_changed",
                    "first_only",
                    "second_only",
                ][state],
                first.map(|c| c.ordinal),
                second.map(|c| c.ordinal),
                first.map(|c| c.label),
                second.map(|c| c.label),
                first.map(|c| c.counts.0),
                second.map(|c| c.counts.0),
                first.map(|c| c.counts.1),
                second.map(|c| c.counts.1),
                first.map(|c| c.ties),
                second.map(|c| c.ties),
            ))?;
        }
        html.push_str(if shards {
            "<h2>按分片号和标识对照</h2>"
        } else {
            "<h2>按标识对照</h2>"
        });
        let mut summary = writer();
        summary.write_record(["status", "records"])?;
        for ((code, label), n) in [
            ("same", "一致"),
            ("label_changed", "选中标签改变"),
            ("metrics_changed", "仅计数或并列数改变"),
            ("first_only", "仅第一份"),
            ("second_only", "仅第二份"),
        ]
        .into_iter()
        .zip(counts)
        {
            summary.serialize((code, n))?;
            html.push_str(&format!("<p>{label}　<b>{n}</b></p>"));
        }
        html.push_str("<p>标签只按原文比较。明细含原始标识，请谨慎分享。</p><a href='changes.tsv'>逐条明细</a> · <a href='states.tsv'>分类统计</a>");
        files.push(("changes.tsv".into(), rows.into_inner()?));
        files.push(("states.tsv".into(), summary.into_inner()?));
    } else {
        html.push_str(
            "<p>仅比较汇总，未按行配对。逐条对照要求两份六列候选报告和可唯一匹配的标识。</p>",
        );
    }
    if v["group-ids"] != true && (shards || !paired) {
        if let Some(table) = super::shards::contrast(&a, &b, &mut html)? {
            files.push(("shards.tsv".into(), table));
        }
    }
    html.push_str("</html>");
    files.extend([
        ("comparison.tsv".into(), totals.into_inner()?),
        ("index.html".into(), html.into_bytes()),
        ("first.tsv".into(), a.summary.into_inner()?),
        ("second.tsv".into(), b.summary.into_inner()?),
    ]);
    archive(files, out)
}
