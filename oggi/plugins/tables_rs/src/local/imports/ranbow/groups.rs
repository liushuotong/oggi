// A group is a multiset. Never assign identities to repeated observations.
use super::*;
type Signature<'a> = (&'a str, Pair, usize);
type Counts<'a> = BTreeMap<Signature<'a>, [usize; 2]>;
type Files = Vec<(String, Vec<u8>)>;

pub(super) fn report<'a>(
    first: &'a Report,
    second: &'a Report,
    html: &mut String,
) -> Result<Files> {
    let mut groups: BTreeMap<&str, Counts<'a>> = BTreeMap::new();
    for (side, r) in [first, second].into_iter().enumerate() {
        visit(r, |_, id, c| {
            groups
                .entry(id)
                .or_default()
                .entry((c.label, c.counts, c.ties))
                .or_default()[side] += 1;
            Ok(())
        })?;
    }
    let mut rows = writer();
    rows.write_record([
        "read_id",
        "status",
        "first",
        "second",
        "shared_exact",
        "first_excess",
        "second_excess",
        "shared_label",
    ])?;
    let mut detail = writer();
    detail.write_record([
        "read_id",
        "label",
        "matches",
        "mismatches",
        "best_count",
        "first",
        "second",
        "second_minus_first",
    ])?;
    let mut totals = [0usize; 6];
    let mut preview = Vec::new();
    let mut size = 0;
    let mut shared = 0;
    for (id, values) in groups {
        let mut labels: BTreeMap<&str, [usize; 2]> = BTreeMap::new();
        let (mut a, mut b, mut exact) = (0, 0, 0);
        for ((label, (m, n), ties), [x, y]) in values {
            let entry = labels.entry(label).or_default();
            entry[0] += x;
            entry[1] += y;
            a += x;
            b += y;
            exact += x.min(y);
            detail.serialize((id, label, m, n, ties, x, y, y as i64 - x as i64))?;
        }
        let common: usize = labels.values().map(|[x, y]| *x.min(y)).sum();
        let state = if a == 0 {
            5
        } else if b == 0 {
            4
        } else if a != b {
            3
        } else if common < a {
            2
        } else if exact < a {
            1
        } else {
            0
        };
        totals[state] += 1;
        shared += exact;
        let code = [
            "same",
            "metrics_changed",
            "labels_changed",
            "multiplicity_changed",
            "first_only",
            "second_only",
        ][state];
        rows.serialize((id, code, a, b, exact, a - exact, b - exact, common))?;
        size += id.len();
        if size <= 8 << 20 && preview.len() < 50000 {
            preview.push((id, state, a, b, exact, common));
        }
    }
    let mut stats = writer();
    stats.write_record(["status", "identifiers"])?;
    let mut list = String::new();
    for ((code, label), number) in [
        ("same", "一致"),
        ("metrics_changed", "仅指标变化"),
        ("labels_changed", "标签分布变化"),
        ("multiplicity_changed", "次数变化"),
        ("first_only", "仅第一份"),
        ("second_only", "仅第二份"),
    ]
    .into_iter()
    .zip(totals)
    {
        stats.serialize((code, number))?;
        write!(list, "<option value=\"{code}\">{label} · {number}</option>")?;
    }
    let total = totals.iter().sum::<usize>();
    write!(html,"<h2>按标识分组对照</h2><p>共 {total} 个标识，两份评估完全重合 {shared} 条记录。按标识、标签、匹配次数、不匹配次数与并列数统计，忽略分片与行序，不推断逐行对应关系。</p>")?;
    let data = if preview.len() == total {
        serde_json::to_string(&preview)?.replace('<', "\\u003c")
    } else {
        "[]".to_string()
    };
    html.push_str(
        &include_str!("groups.html")
            .replace("@FILTERS@", &list)
            .replace("@DATA@", &data),
    );
    Ok(vec![
        ("groups.tsv".into(), rows.into_inner()?),
        ("frequencies.tsv".into(), detail.into_inner()?),
        ("group-states.tsv".into(), stats.into_inner()?),
    ])
}
