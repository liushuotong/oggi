// Derived from tables generated during this run, never from archived HTML.
use super::*;
type Files = Vec<(String, Vec<u8>)>;
fn table<'a>(files: &'a Files, name: &str) -> Result<csv::Reader<&'a [u8]>> {
    let bytes = &files
        .iter()
        .find(|x| x.0 == name)
        .ok_or("Required detail table is missing")?
        .1;
    Ok(csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(bytes.as_slice()))
}
pub(super) mod audit;
mod profile;
pub(super) fn publish(files: &mut Files, title: &str, note: &str, data: Vec<u8>) -> Result<()> {
    publish_named(files, title, note, data, "review-details")
}
pub(super) fn publish_named(
    files: &mut Files,
    title: &str,
    note: &str,
    data: Vec<u8>,
    stem: &str,
) -> Result<()> {
    if data.len() > 32 << 20 {
        return Err("Review table exceeds 32 MiB".into());
    }
    let mut t = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(data.as_slice());
    let headers = t.headers()?.clone();
    let mut body = format!(
        r#"<p>{}</p><a id="complete" download="{stem}.tsv" href="{stem}.tsv">下载完整 TSV</a><script id="source" type="application/octet-stream">{}</script>{}"#,
        xml(note),
        super::base64(&data),
        include_str!("review/toolbar.html")
    );
    for name in &headers {
        write!(body, "<th>{}</th>", xml(name))?;
    }
    body.push_str("</tr></thead><tbody>");
    // Infer from all records, including rows beyond the static preview.
    // Empty cells are missing, not zero. Keep integer keys exact in the browser.
    let mut kinds = vec![0u8; headers.len()];
    let (mut shown, mut total) = (0, 0);
    for record in t.records() {
        let row = record?;
        total += 1;
        for (kind, value) in kinds.iter_mut().zip(&row) {
            if value.is_empty() || *kind == 3 {
                continue;
            }
            let next = if value.parse::<i128>().is_ok() {
                1
            } else if value.parse::<f64>().is_ok_and(f64::is_finite) {
                2
            } else {
                3
            };
            *kind = (*kind).max(next);
        }
        if shown >= 500 || body.len() > 2 << 20 || row.as_slice().len() > 65536 {
            continue;
        }
        body.push_str("<tr>");
        for x in &row {
            write!(body, "<td>{}</td>", xml(x))?;
        }
        body.push_str("</tr>");
        shown += 1;
    }
    write!(body,"</tbody></table></div><noscript>共 {total} 行，静态预览 {shown} 行。启用脚本可搜索全部记录。</noscript>")?;
    let kinds: String = kinds
        .into_iter()
        .map(|k| match k {
            1 => 'i',
            2 => 'f',
            _ => 't',
        })
        .collect();
    write!(body, r#"<span id="kinds" hidden>{kinds}</span>"#)?;
    let baseline = profile::baseline(&data, &kinds)?;
    write!(body, r#"<span id="baseline" hidden>{baseline}</span>"#)?;
    let html = page(title, &body, include_str!("review/explorer.js"));
    files.push((format!("{stem}.tsv"), data));
    files.push((format!("{stem}.html"), html));
    Ok(())
}
pub(super) fn shards(files: &mut Files) -> Result<()> {
    let mut w = writer();
    w.write_record([
        "source",
        "records",
        "scored",
        "zero_total",
        "tied_best",
        "mean_match_fraction",
        "pooled_match_fraction",
    ])?;
    let mut by = BTreeMap::<String, (u64, u64, u64, u64, f64, u64)>::new();
    for row in table(files, "selected.tsv")?.records() {
        let r = row?;
        let a = r[2].parse::<u64>()?;
        let b = r[3].parse::<u64>()?;
        let d = by.entry(r[0].into()).or_default();
        d.0 += 1;
        d.1 += a;
        d.2 += a + b;
        d.3 += u64::from(r[4].parse::<usize>().unwrap_or(0) > 1);
        if a + b > 0 {
            d.4 += a as f64 / (a + b) as f64;
            d.5 += 1;
        }
    }
    for row in table(files, "summary.tsv")?.records() {
        let r = row?;
        if &r[0] == "all" {
            continue;
        }
        let (n, a, den, ties, sum, k) = by.get(&r[0]).copied().unwrap_or_default();
        w.serialize((
            &r[0],
            n,
            k,
            n - k,
            ties,
            (k > 0).then(|| sum / k as f64),
            (den > 0).then(|| a as f64 / den as f64),
        ))?;
    }
    publish(
        files,
        "分片得分复核",
        "逐条平均排除分母为零的记录。合并比例用全部匹配数除以匹配与不匹配总数。",
        w.into_inner()?,
    )
}
pub(super) fn instruments(files: &mut Files) -> Result<()> {
    let mut bins = BTreeMap::<(String, String, String), [usize; 3]>::new();
    for r in table(files, "triage.tsv")?.records() {
        let r = r?;
        let a = bins
            .entry((r[3].into(), r[4].into(), r[5].into()))
            .or_default();
        a[0] += 1;
        a[1] += usize::from(r[2].split(',').any(|x| x == "q20_mismatch"));
        a[2] += usize::from(&r[1] != "clear");
    }
    let mut w = writer();
    w.write_record([
        "instrument",
        "oggi",
        "agreement",
        "samples",
        "q20_mismatch",
        "open",
    ])?;
    for ((a, b, c), [n, m, k]) in bins {
        w.serialize((a, b, c, n, m, k))?;
    }
    publish(
        files,
        "仪器与 OGGI 判定交叉表",
        "按两套原始判定分组。open 为未归入未见异常的样本数，Q20 差异独立计数。",
        w.into_inner()?,
    )
}
pub(super) fn pairs(files: &mut Files, mode: &str) -> Result<()> {
    let fimo = mode == "fimo";
    let offset = if fimo { 6 } else { 5 };
    let mut t = table(
        files,
        if fimo {
            "matrix.tsv"
        } else {
            "entry-matrix.tsv"
        },
    )?;
    let names: Vec<_> = t
        .headers()?
        .iter()
        .skip(offset)
        .map(str::to_owned)
        .collect();
    let n = names.len();
    if !(2..=128).contains(&n) {
        return Err("Pairwise review requires 2 to 128 reports".into());
    }
    let mut present = vec![0u64; n];
    let mut shared = vec![vec![0u64; n]; n];
    for row in t.records() {
        let r = row?;
        if !fimo
            && !match mode {
                "smart" => &r[0] == "source" && &r[1] == "smart",
                "ipr" => &r[0] == "linked",
                _ => &r[0] == "source",
            }
        {
            continue;
        }
        let active: Vec<_> = r
            .iter()
            .skip(offset)
            .enumerate()
            .filter_map(|(i, x)| (x != "0").then_some(i))
            .collect();
        for (k, &i) in active.iter().enumerate() {
            present[i] += 1;
            for &j in &active[k + 1..] {
                shared[i][j] += 1;
            }
        }
    }
    drop(t);
    let mut w = writer();
    w.write_record([
        "basis",
        "left",
        "right",
        "left_only",
        "right_only",
        "shared",
        "union",
        "jaccard",
    ])?;
    for i in 0..n {
        for j in i + 1..n {
            let both = shared[i][j];
            let union = present[i] + present[j] - both;
            w.serialize((
                mode,
                &names[i],
                &names[j],
                present[i] - both,
                present[j] - both,
                both,
                union,
                (union > 0).then(|| both as f64 / union as f64),
            ))?;
        }
    }
    publish(files,"报告间条目重合","只比较表内出现的不同编号。smart 使用 SMART 来源，ipr 使用明确关联的 IPR，all 使用来源和条目组合，fimo 使用已记录的条目名。两表都为空时不计算相似度。",w.into_inner()?)
}
pub(super) fn families(files: &mut Files) -> Result<()> {
    let mut by = BTreeMap::<String, [usize; 5]>::new();
    let scoped = files.iter().any(|x| x.0 == "report-ids.tsv");
    for r in table(files, "proteins.tsv")?.records() {
        let r = r?;
        let tag = if scoped {
            r[0].split_once(':').ok_or("Missing report ID")?.0
        } else {
            "all"
        };
        let a = by.entry(tag.into()).or_default();
        a[0] += 1;
        match &r[2] {
            "selected" => {
                a[1] += 1;
                a[2] += usize::from(r[4].parse::<usize>()? > 1);
            }
            "no_family" | "no_match" => a[3] += 1,
            "not_selected" => (),
            _ => a[4] += 1,
        }
    }
    let mut w = writer();
    w.write_record([
        "report",
        "records",
        "unavailable",
        "no_family_or_match",
        "filtered_out",
        "single_family",
        "multiple_families",
        "selected_fraction_known",
    ])?;
    for (tag, [n, k, m, empty, na]) in by {
        let known = n - na;
        w.serialize((
            tag,
            n,
            na,
            empty,
            known - k - empty,
            k - m,
            m,
            (known > 0).then(|| k as f64 / known as f64),
        ))?;
    }
    publish(
        files,
        "家族归组核对",
        "按记录去重。入选率仅以有证据的记录为分母。多家族按入选的不同家族数统计。",
        w.into_inner()?,
    )
}
pub(super) fn mapping(files: &mut Files) -> Result<()> {
    let mut by = BTreeMap::<String, (BTreeSet<String>, BTreeSet<String>, usize, usize)>::new();
    for r in table(files, "annotations.tsv")?.records() {
        let r = r?;
        let a = by.entry(r[1].into()).or_default();
        a.0.insert(r[0].into());
        a.1.insert(r[2].into());
        a.2 += 1;
    }
    for r in table(files, "unmatched.tsv")?.records() {
        let r = r?;
        by.entry(r[1].into()).or_default().3 += 1;
    }
    let mut w = writer();
    w.write_record([
        "target",
        "matched_sources",
        "missing_sources",
        "unique_entries",
        "links",
        "duplicate_links",
        "state",
    ])?;
    for (t, (src, ids, k, missing)) in by {
        let state = if src.is_empty() {
            "unmatched"
        } else if missing > 0 {
            "partial"
        } else {
            "complete"
        };
        w.serialize((t, src.len(), missing, ids.len(), k, k - ids.len(), state))?;
    }
    publish(
        files,
        "目标编号映射完整性",
        "按目标汇总已匹配与缺失来源。多来源指向同一条目时，另计重复链接，不据此推断新关系。",
        w.into_inner()?,
    )
}
pub(super) fn graphs(files: &mut Files) -> Result<()> {
    let mut w = writer();
    w.write_record([
        "graph",
        "component",
        "isolated",
        "degree_one",
        "degree_two",
        "branching",
        "max_degree",
        "known_length_bp",
        "unknown_lengths",
    ])?;
    for (side, file) in [
        ("input", "segments.tsv"),
        ("reference", "reference/segments.tsv"),
    ] {
        if !files.iter().any(|x| x.0 == file) {
            continue;
        }
        let mut groups = BTreeMap::<usize, [u128; 7]>::new();
        for r in table(files, file)?.records() {
            let r = r?;
            let d = r[2].parse::<usize>()?;
            let t = groups.entry(r[3].parse()?).or_default();
            t[d.min(3)] += 1;
            t[4] = t[4].max(d as u128);
            if r[1].is_empty() {
                t[6] += 1
            } else {
                t[5] += r[1].parse::<u128>()?;
            }
        }
        for (i, [a, b, c, d, e, f, g]) in groups {
            w.serialize((side, i, a, b, c, d, e, f, g))?;
        }
    }
    publish(
        files,
        "连通分量结构统计",
        "按已有图的无向度数统计孤立点、端点、二度点和分支点。长度仅累加已知分段，未扣除重叠。",
        w.into_inner()?,
    )
}
pub(super) fn dispersion(files: &mut Files) -> Result<()> {
    let mut t = table(files, "copy-counts.tsv")?;
    let names = t.headers()?.clone();
    let mut w = writer();
    w.write_record([
        "item",
        "positive_groups",
        "copies",
        "min",
        "max",
        "range",
        "mean",
        "population_sd",
        "cv",
        "max_groups",
    ])?;
    for row in t.records() {
        let row = row?;
        let ns = row
            .iter()
            .skip(1)
            .map(str::parse::<u64>)
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let lo = *ns.iter().min().ok_or("No groups")?;
        let hi = *ns.iter().max().ok_or("No groups")?;
        let sum = ns.iter().sum::<u64>();
        let mean = sum as f64 / ns.len() as f64;
        let sd =
            (ns.iter().map(|&x| (x as f64 - mean).powi(2)).sum::<f64>() / ns.len() as f64).sqrt();
        let winners: Vec<_> = names
            .iter()
            .skip(1)
            .zip(&ns)
            .filter_map(|(s, &x)| (x == hi).then_some(s))
            .collect();
        w.serialize((
            &row[0],
            ns.iter().filter(|&&x| x > 0).count(),
            sum,
            lo,
            hi,
            hi - lo,
            mean,
            sd,
            (sum > 0).then(|| sd / mean),
            serde_json::to_string(&winners)?,
        ))?;
    }
    drop(t);
    publish(
        files,
        "组间计数离散度",
        "统计包括零计数组。标准差采用总体定义，变异系数等于标准差除以均值。最高计数组保留并列。",
        w.into_inner()?,
    )
}

// Only embed charts produced in this invocation. Never read an archive's HTML.
pub(super) fn figures(files: &mut Files, names: &[(&str, &str)]) -> Result<()> {
    let mut options = String::new();
    for &(name, label) in names {
        let bytes = &files
            .iter()
            .find(|f| f.0 == name)
            .ok_or("Missing generated chart")?
            .1;
        write!(
            options,
            r#"<option data-file="{}" value="data:image/svg+xml;base64,{}">{}</option>"#,
            xml(name),
            super::base64(bytes),
            xml(label)
        )?;
    }
    let body = include_str!("review/figures.html").replace("@OPTIONS@", &options);
    files.push((
        "figures.html".into(),
        page("图表导出", &body, include_str!("review/figures.js")),
    ));
    Ok(())
}
