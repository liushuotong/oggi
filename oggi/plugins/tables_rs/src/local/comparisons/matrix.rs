use super::*;
type Files = Vec<(String, Vec<u8>)>;
// Row denominators are distinct. Missing comparisons must stay missing.
#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct View {
    version: u8,
    groups: Vec<String>,
    visible: Vec<String>,
    highlighted: Vec<String>,
}
impl View {
    fn read(path: &str, names: &[&String]) -> Result<Self> {
        let input = std::fs::File::open(path)?;
        if input.metadata()?.len() > 1048576 {
            return Err("Coverage view exceeds 1 MiB".into());
        }
        let view: Self = serde_json::from_reader(input)?;
        let expected = names
            .iter()
            .copied()
            .collect::<std::collections::BTreeSet<_>>();
        if view.version != 1 || view.groups.len() != names.len() || view.visible.is_empty() {
            return Err("Expected a version 1 coverage view with visible groups".into());
        }
        for values in [&view.groups, &view.visible, &view.highlighted] {
            let keys = values.iter().collect::<std::collections::BTreeSet<_>>();
            if keys.len() != values.len() || !keys.is_subset(&expected) {
                return Err("Coverage view has duplicate or unknown groups".into());
            }
        }
        Ok(view)
    }
}
fn selected_svg(view: &View, indices: &[usize], m: &[Vec<Option<f64>>]) -> Result<Vec<u8>> {
    let labels = &view.visible;
    let highlights: std::collections::BTreeSet<_> = view.highlighted.iter().collect();
    let marked: Vec<_> = labels
        .iter()
        .map(|name| highlights.contains(name))
        .collect();
    let extent = labels
        .iter()
        .map(|s| {
            s.chars()
                .map(|c| if c.is_ascii() { 9 } else { 16 })
                .sum::<usize>()
        })
        .max()
        .unwrap_or(0);
    let left = 60 + extent.max(56);
    let top = 85 + extent.max(48);
    let width = (left + 98 * labels.len() + 34).max(540);
    let bottom = top + 54 * labels.len();
    let mut svg = crate::analysis::svg("组间覆盖矩阵", width, bottom + 76);
    svg.push_str(
        r##"<text x="44" y="65" fill="#46636a">按行计算覆盖比例 · 保留保存视图的行列顺序</text>"##,
    );
    for (k, name) in labels.iter().enumerate() {
        let x = left + 98 * k + 49;
        let y = top + 54 * k + 32;
        let color = if marked[k] { "#9e470a" } else { "#153e47" };
        let name = xml(name);
        write!(
            svg,
            r#"<text data-axis="row" x="{}" y="{y}" text-anchor="end" font-weight="bold" fill="{color}">{name}</text><text data-axis="column" transform="translate({x} {}) rotate(-90)" font-weight="bold" fill="{color}">{name}</text>"#,
            left - 14,
            top - 10
        )?;
    }
    for (r, &i) in indices.iter().enumerate() {
        for (c, &j) in indices.iter().enumerate() {
            let (value, caption, fill, ink) = match m[i][j] {
                Some(x) => (
                    x.to_string(),
                    format!("{:.1}%", x * 100.),
                    format!("hsl(170,48%,{}%)", 97. - x * 71.),
                    if x > 0.68 { "white" } else { "#112829" },
                ),
                None if i == j => ("-".into(), "—".into(), "#fafbfb".into(), "#5d7072"),
                None => ("NA".into(), "NA".into(), "#e1e7eb".into(), "#485e67"),
            };
            let focus = marked[r] || marked[c];
            let stroke = if focus { "#c56b1c" } else { "#cedcde" };
            write!(
                svg,
                r#"<g transform="translate({} {})" data-value="{value}" data-marked="{focus}"><rect x="2" y="2" width="94" height="50" rx="4" fill="{fill}" stroke="{stroke}" stroke-width="{}"/><text x="49" y="32" text-anchor="middle" fill="{ink}">{caption}</text></g>"#,
                left + 98 * c,
                top + 54 * r,
                if focus { 2 } else { 1 }
            )?;
        }
    }
    write!(
        svg,
        r##"<text x="44" y="{}" fill="#46636a">灰色 NA 表示未比较　·　横线表示自身　·　橙框表示高亮行或列</text>"##,
        bottom + 43
    )?;
    Ok(crate::analysis::finish(svg))
}

pub(super) fn export(
    names: Vec<&String>,
    pairs: &[u8],
    files: &mut Files,
    preset: Option<&str>,
) -> Result<()> {
    let view = preset.map(|p| View::read(p, &names)).transpose()?;
    let state = if let Some(v) = &view {
        let bytes = serde_json::to_vec_pretty(v)?;
        let encoded = crate::local::base64(&bytes);
        files.push(("coverage-view.json".into(), bytes));
        encoded
    } else {
        String::new()
    };
    let n = names.len();
    let positions: BTreeMap<_, _> = names
        .iter()
        .enumerate()
        .map(|(i, name)| (name.as_str(), i))
        .collect();
    let mut m = vec![vec![None; n]; n];
    for row in csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(pairs)
        .records()
    {
        let row = row?;
        let find = |s: &str| positions.get(s).copied().ok_or("Missing group");
        let (i, j) = (find(&row[0])?, find(&row[1])?);
        m[i][j] = Some(row[7].parse::<f64>()?);
        m[j][i] = Some(row[8].parse::<f64>()?);
    }
    if let Some(view) = &view {
        let indices = view
            .visible
            .iter()
            .map(|name| {
                positions
                    .get(name.as_str())
                    .copied()
                    .ok_or("Unknown visible group")
            })
            .collect::<std::result::Result<Vec<_>, _>>()?;
        files.push((
            "coverage-selected.svg".into(),
            selected_svg(view, &indices, &m)?,
        ));
        let mut selected = writer();
        selected.write_record(
            std::iter::once("group").chain(view.visible.iter().map(String::as_str)),
        )?;
        for &i in &indices {
            selected.write_field(names[i])?;
            for &j in &indices {
                match m[i][j] {
                    Some(x) => selected.write_field(x.to_string())?,
                    None => selected.write_field(if i == j { "-" } else { "NA" })?,
                }
            }
            selected.write_record(std::iter::empty::<&str>())?;
        }
        files.push(("coverage-selected.tsv".into(), selected.into_inner()?));
        crate::local::review::figures(files, &[("coverage-selected.svg", "已保存的组间覆盖矩阵")])?;
    }
    let mut matrix = writer();
    matrix.write_record(std::iter::once("group").chain(names.iter().map(|s| s.as_str())))?;
    let mut stats = writer();
    stats.write_record(["group", "observed", "missing", "mean", "min", "max"])?;
    let mut body = String::from(
        r#"<p>按行组长度计算覆盖比例。灰色表示未比较，横线表示自身。均值仅包括已有组对。</p><p><a href="coverage-matrix.tsv" download>下载矩阵</a> · <a href="coverage-groups.tsv" download>分组统计</a></p><style>main{max-width:1300px;padding-inline:4%}#choices{display:flex;gap:8px;flex-wrap:wrap;max-height:200px;overflow:auto}#choices label{background:white;border:1px solid #cad7d3;border-radius:7px;padding:6px 10px;overflow-wrap:anywhere}#choices input[type=checkbox]{width:auto;margin:0 6px 0 0;display:inline}#choices label[hidden]{display:none}thead button{background:transparent;padding:4px 7px;border:1px solid #89b7ae}thead button:hover{background:#265e59}th.mark,th.mark button{background:#884313;color:white}td.focus{box-shadow:inset 0 0 0 2px #d27a23}#summary{display:inline-block;margin:8px 12px 8px 0;font-weight:600}</style>
<p>勾选要显示的组，点击列标题可同时高亮对应行和列。筛选只影响本页，原始统计不变。</p><details open><summary>选择分组</summary><input type="search" id="groupfilter" aria-label="查找分组" placeholder="查找分组"><div id="choices"></div></details>
<p><label>调整行列顺序 <select id="moving" style="max-width:100%;width:auto;padding:8px"></select></label> <button id="earlier">前移</button> <button id="later">后移</button> <button id="natural">恢复原顺序</button></p>
<p><button id="saveView">保存视图</button> <button id="loadView">载入视图</button><input type="file" id="viewFile" accept=".json" style="display:none"> <span id="notice" role="status"></span></p>
<p><span id="summary" aria-live="polite"></span><button id="all">重置顺序、选择和高亮</button> <button id="exportView">导出所选矩阵</button></p><div style="overflow:auto;max-height:65vh"><table><thead><tr><th>行组</th>"#,
    );
    if view.is_some() {
        body = body.replacen(
            "</a></p>",
            r#"</a> · <a href="coverage-selected.svg" download>下载初始保存视图 SVG</a></p>"#,
            1,
        );
    }
    body = body.replacen(
        "id=\"summary\"",
        &format!(r#"id="summary" data-view="{state}""#),
        1,
    );
    for name in &names {
        write!(body, "<th>{}</th>", xml(name))?;
    }
    body.push_str("</tr></thead><tbody>");
    for (i, row) in m.iter().enumerate() {
        let values: Vec<_> = row.iter().flatten().copied().collect();
        let k = values.len();
        stats.serialize((
            names[i],
            k,
            n - 1 - k,
            (k > 0).then(|| values.iter().sum::<f64>() / k as f64),
            values.iter().copied().reduce(f64::min),
            values.iter().copied().reduce(f64::max),
        ))?;
        matrix.write_field(names[i])?;
        write!(body, "<tr><th>{}</th>", xml(names[i]))?;
        for (j, x) in row.iter().enumerate() {
            if let Some(x) = x {
                matrix.write_field(x.to_string())?;
                write!(
                    body,
                    r#"<td data-value="{x}" style="background:hsl(170,48%,{}%);color:{}">{:.2}%</td>"#,
                    97. - x * 71.,
                    if *x > 0.68 { "white" } else { "#112829" },
                    100. * x
                )?;
            } else {
                let value = if i == j { "-" } else { "NA" };
                matrix.write_field(value)?;
                write!(body, "<td>{value}</td>")?;
            }
        }
        matrix.write_record(std::iter::empty::<&str>())?;
        body.push_str("</tr>");
    }
    body.push_str("</tbody></table></div><style>td,th{padding:.65em;text-align:right;background:#e8eeec;white-space:nowrap}th{position:sticky;top:0;background:#163e42;color:white}tbody th{left:0}thead th:first-child{left:0;z-index:2}</style>");
    files.push((
        "coverage-matrix.html".into(),
        page("组间覆盖矩阵", &body, include_str!("picker.js")),
    ));
    files.push(("coverage-matrix.tsv".into(), matrix.into_inner()?));
    files.push(("coverage-groups.tsv".into(), stats.into_inner()?));
    Ok(())
}
