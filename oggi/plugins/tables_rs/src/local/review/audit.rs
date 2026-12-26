// Audit only tables just produced by the local readers. Missing evidence is
// distinct from a reported zero. No external service or sequence data needed.
use super::*;
fn output(files: &mut Files, title: &str, note: &str, w: csv::Writer<Vec<u8>>) -> Result<()> {
    publish_named(files, title, note, w.into_inner()?, "report-audit")
}
fn ratio(a: u64, b: u64) -> Option<f64> {
    (b != 0).then(|| a as f64 / b as f64)
}
pub(crate) fn scores(files: &mut Files) -> Result<()> {
    let mut groups = BTreeMap::<String, [u64; 7]>::new();
    for r in table(files, "selected.tsv")?.records() {
        let r = r?;
        let a = r[2].parse::<u64>()?;
        let b = r[3].parse::<u64>()?;
        let g = groups.entry(r[0].into()).or_default();
        g[0] += 1;
        g[1] += a;
        g[2] += b;
        g[3] += u64::from(a > 0 && b == 0);
        g[4] += u64::from(a + b == 0);
        if !r[4].is_empty() {
            let k = r[4].parse::<u64>()?;
            g[5] += u64::from(k > 0);
            g[6] += u64::from(k > 1);
        }
    }
    let mut w = writer();
    w.write_record([
        "source",
        "format",
        "records",
        "perfect",
        "mixed_or_mismatch",
        "zero_total",
        "candidate_counts_known",
        "tied",
        "tie_fraction_known",
        "mismatch_fraction",
        "totals_match",
    ])?;
    for r in table(files, "summary.tsv")?.records() {
        let r = r?;
        if &r[0] == "all" {
            continue;
        }
        let [n, a, b, p, z, k, t] = groups.remove(&r[0]).unwrap_or_default();
        let ok = [n, a, b, p, t]
            .iter()
            .enumerate()
            .all(|(i, x)| r[i + 2].parse::<u64>() == Ok(*x));
        w.serialize((
            &r[0],
            &r[1],
            n,
            p,
            n - p - z,
            z,
            k,
            t,
            ratio(t, k),
            ratio(b, a + b),
            ok,
        ))?;
    }
    output(
        files,
        "分片计数勾稽",
        "从选中记录重算总数、两类计数、完全匹配及并列数。只有明确记载候选数的记录进入并列率分母。",
        w,
    )
}
pub(crate) fn selection(files: &mut Files) -> Result<()> {
    let mut groups = BTreeMap::<(String, String), [u64; 6]>::new();
    // Each local selection log contains one row per identifier. A report
    // with no row for that identifier carries no verdict for it.
    let mut reports = BTreeMap::<String, usize>::new();
    for r in table(files, "reports.tsv")?.records() {
        let r = r?;
        *reports.entry(r[2].to_owned()).or_default() += 1;
    }
    let mut identifiers = BTreeMap::<(String, String), Vec<(u8, usize)>>::new();
    for r in table(files, "all-selection.tsv")?.records() {
        let r = r?;
        let g = groups.entry((r[0].into(), r[2].into())).or_default();
        let idx = match &r[3] {
            "selected" => 0,
            "reported_no_match" => 1,
            "source_absent" => 2,
            "no_explicit_link" => 3,
            _ => return Err("Unknown selection status".into()),
        };
        let number = r[0]
            .strip_prefix('R')
            .ok_or("Invalid report tag")?
            .parse::<u8>()?;
        identifiers
            .entry((r[2].into(), r[1].into()))
            .or_default()
            .push((number, idx));
        g[idx] += 1;
        g[4] += r[4].parse::<u64>()?;
        g[5] += r[5].parse::<u64>()?;
    }
    let mut w = writer();
    w.write_record([
        "report",
        "view",
        "identifiers",
        "selected",
        "reported_no_match",
        "source_absent",
        "no_explicit_link",
        "original_entries",
        "selected_entries",
        "selected_fraction_known",
    ])?;
    for ((id, view), [a, b, c, d, e, f]) in groups {
        w.serialize((id, view, a + b + c + d, a, b, c, d, e, f, ratio(a, a + b)))?;
    }
    let mut ids = writer();
    ids.write_record([
        "view",
        "id",
        "reports",
        "present",
        "not_listed",
        "selected",
        "reported_no_match",
        "source_absent",
        "no_explicit_link",
        "known",
        "selected_fraction_known",
        "status_varies",
        "selected_reports",
        "no_match_reports",
        "source_absent_reports",
        "unlinked_reports",
    ])?;
    for ((view, id), entries) in identifiers {
        let mut counts = [0usize; 4];
        let mut tags = [String::new(), String::new(), String::new(), String::new()];
        for (number, idx) in entries {
            if counts[idx] > 0 {
                tags[idx].push(',');
            }
            write!(tags[idx], "R{number:04}")?;
            counts[idx] += 1;
        }
        let total = reports.get(&view).copied().ok_or("Missing report view")?;
        let present = counts.iter().sum::<usize>();
        let absent = total
            .checked_sub(present)
            .ok_or("Duplicate report identifier")?;
        let known = counts[0] + counts[1];
        let varies = counts.iter().filter(|&&n| n > 0).count() > 1;
        ids.serialize((
            view,
            id,
            total,
            present,
            absent,
            counts,
            known,
            ratio(counts[0] as u64, known as u64),
            varies,
            tags,
        ))?;
    }
    let data = ids.into_inner()?;
    if data.len() <= 32 << 20 {
        publish_named(files, "跨报告标识符核对",
            "仅检查同名标识符。各报告独立，同名不代表同一对象。not_listed 表示报告未列出该标识符。status_varies 只比较已列出的状态。入选比例仅计入选和明确无匹配，分母为零时留空。",
            data, "identifier-audit")?;
    } else {
        files.push(("identifier-audit.tsv".into(), data));
    }
    output(files,"注释证据完整性","按报告和视图分开统计。仅入选或明确报告无匹配的记录进入入选率分母。缺少来源或明确关联另列。",w)
}
pub(crate) fn family(files: &mut Files) -> Result<()> {
    let mut groups = BTreeMap::<String, (u64, u64, u64, BTreeSet<String>)>::new();
    for r in table(files, "members.tsv")?.records() {
        let r = r?;
        let g = groups.entry(r[0].into()).or_default();
        g.0 += 1;
        g.1 += r[3].parse::<u64>()?;
        if r[2].is_empty() {
            g.2 += 1;
        } else {
            g.3.insert(r[2].into());
        }
    }
    let mut w = writer();
    w.write_record([
        "entry",
        "members",
        "evidence_rows",
        "extra_rows",
        "unmapped_members",
        "distinct_genes",
        "additional_members_per_gene",
        "mapped_fraction",
    ])?;
    for r in table(files, "families.tsv")?.records() {
        let r = r?;
        let (n, k, m, genes) = groups.remove(&r[0]).unwrap_or_default();
        let count = genes.len() as u64;
        w.serialize((&r[0], n, k, k - n, m, count, n - m - count, ratio(n - m, n)))?;
    }
    output(
        files,
        "家族记录与映射核对",
        "按入选家族统计成员和来源行。多出的证据行不增加成员数。缺失映射不作为一个共同基因。",
        w,
    )
}
pub(crate) fn aliases(files: &mut Files) -> Result<()> {
    #[derive(Default)]
    struct Source {
        targets: BTreeSet<String>,
        entries: BTreeSet<String>,
        shared: BTreeSet<String>,
    }
    let mut groups = BTreeMap::<String, Source>::new();
    for r in table(files, "annotations.tsv")?.records() {
        let r = r?;
        let g = groups.entry(r[0].into()).or_default();
        g.targets.insert(r[1].into());
        g.entries.insert(r[2].into());
        if r[6].parse::<usize>()? > 1 {
            g.shared.insert(r[1].into());
        }
    }
    for r in table(files, "unmatched.tsv")?.records() {
        let r = r?;
        groups
            .entry(r[0].into())
            .or_default()
            .targets
            .insert(r[1].into());
    }
    let mut w = writer();
    w.write_record([
        "source",
        "targets",
        "distinct_catalog_ids",
        "shared_matched_targets",
        "multiple_targets",
        "catalog_state",
    ])?;
    for (id, g) in groups {
        let n = g.entries.len();
        let k = g.targets.len();
        w.serialize((
            id,
            k,
            n,
            g.shared.len(),
            k > 1,
            match n {
                0 => "absent",
                1 => "unique",
                _ => "ambiguous",
            },
        ))?;
    }
    output(
        files,
        "来源名称歧义核对",
        "按来源去重目录编号。区分一名多编号与一名多目标，仅统计已有对应关系，不自动选择条目。",
        w,
    )
}
pub(crate) fn logs(files: &mut Files) -> Result<()> {
    let mut groups = BTreeMap::<String, [u64; 5]>::new();
    for r in table(files, "counts.tsv")?.records() {
        let r = r?;
        let n = r[2].parse::<u64>()?;
        let missing = r[4].parse::<u64>()?;
        let g = groups.entry(r[0].into()).or_default();
        g[0] += n;
        g[1] += missing;
        g[2] += n - r[3].parse::<u64>()?;
        g[3] += u64::from(n == missing);
        g[4] += 1;
    }
    let mut w = writer();
    w.write_record([
        "report",
        "rows",
        "q_recorded",
        "q_missing",
        "q_fraction",
        "items_without_q",
        "repeated_name_rows",
        "totals_match",
    ])?;
    for r in table(files, "sources.tsv")?.records() {
        let r = r?;
        let [n, m, k, empty, items] = groups.remove(&r[0]).unwrap_or_default();
        let ok = n == r[2].parse::<u64>()?
            && items == r[3].parse::<u64>()?
            && m == r[4].parse::<u64>()?;
        w.serialize((&r[0], n, n - m, m, ratio(n - m, n), empty, k, ok))?;
    }
    output(files,"表格缺失值与重复记录","按报告重算 q 值完整率。同一条目下同名记录只将首行以外的次数计为重复，不判定这些行错误。空表保留空比例。",w)
}
pub(crate) fn quality(files: &mut Files) -> Result<()> {
    let mut groups = BTreeMap::<String, [u64; 6]>::new();
    for r in table(files, "alignments.tsv")?.records() {
        let r = r?;
        let g = groups.entry(r[7].into()).or_default();
        let q = r[8].parse::<u8>()?;
        g[0] += 1;
        if q == 255 {
            g[1] += 1;
        } else {
            g[2] += u64::from(q);
            g[3] += u64::from(q == 0);
        }
        if r[14].is_empty() {
            g[4] += 1;
        } else if &r[14] == "0" {
            g[5] += 1;
        }
    }
    let mut w = writer();
    w.write_record([
        "strand",
        "records",
        "mapq_known",
        "mapq_unavailable",
        "mapq_zero",
        "mean_known_mapq",
        "missing_cs",
        "reported_zero_events",
        "with_events",
    ])?;
    for (strand, [n, na, sum, z, missing, zero]) in groups {
        w.serialize((
            strand,
            n,
            n - na,
            na,
            z,
            ratio(sum, n - na),
            missing,
            zero,
            n - missing - zero,
        ))?;
    }
    output(
        files,
        "记录质量字段核对",
        "按方向统计。MAPQ 255 表示未知，0 为有效记录。缺少差异标签与明确报告零事件分开统计。",
        w,
    )
}
mod graph;
pub(crate) fn components(files: &mut Files) -> Result<()> {
    graph::reconcile(files)?;
    let mut w = writer();
    w.write_record([
        "graph",
        "component",
        "segments",
        "known",
        "unknown",
        "known_fraction",
        "min_bp",
        "median_bp",
        "max_bp",
        "known_bp",
    ])?;
    for (side, name) in [
        ("input", "segments.tsv"),
        ("reference", "reference/segments.tsv"),
    ] {
        if !files.iter().any(|x| x.0 == name) {
            continue;
        }
        let mut groups = BTreeMap::<usize, (u64, Vec<u64>)>::new();
        for r in table(files, name)?.records() {
            let r = r?;
            let g = groups.entry(r[3].parse()?).or_default();
            g.0 += 1;
            if !r[1].is_empty() {
                g.1.push(r[1].parse()?);
            }
        }
        for (id, (n, mut lens)) in groups {
            lens.sort_unstable();
            let k = lens.len();
            let median = (k > 0).then(|| (lens[(k - 1) / 2] as f64 + lens[k / 2] as f64) / 2.);
            w.serialize((
                side,
                id,
                n,
                k,
                n - k as u64,
                ratio(k as u64, n),
                lens.first(),
                median,
                lens.last(),
                lens.iter().map(|&x| u128::from(x)).sum::<u128>(),
            ))?;
        }
    }
    output(files,"图分量长度完整性","按图和连通分量统计已知长度，缺失值不按零计入中位数。合计未扣除重叠，不能解释为完整组装长度。",w)
}
