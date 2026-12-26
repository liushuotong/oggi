use super::{writer, xml, DMatrix, Result, Table, Value, Write};

fn matrix(ids: &[String], m: &DMatrix<f64>) -> Result<Vec<u8>> {
    let mut w = writer();
    w.write_record(std::iter::once("id").chain(ids.iter().map(String::as_str)))?;
    for (i, id) in ids.iter().enumerate() {
        w.write_field(id)?;
        for x in m.row(i).iter() {
            w.write_field(x.to_string())?;
        }
        w.write_record(None::<&[u8]>)?;
    }
    Ok(w.into_inner()?)
}

// Average linkage. Keep the lower slot on ties, record every merge even above the cut.
fn cluster(mut d: DMatrix<f64>, cut: f64) -> Result<(Vec<Vec<usize>>, Vec<u8>)> {
    let n = d.nrows();
    let mut sets: Vec<_> = (0..n).map(|i| vec![i]).collect();
    let mut nodes: Vec<_> = (1..=n).collect();
    let mut merges = writer();
    merges.write_record(["node", "left", "right", "height", "size"])?;
    let mut snapshot = None;
    for node in n + 1..2 * n {
        let mut best = (f64::INFINITY, 0, 0);
        for i in 0..n {
            if sets[i].is_empty() {
                continue;
            }
            for j in i + 1..n {
                if !sets[j].is_empty() && d[(i, j)] < best.0 {
                    best = (d[(i, j)], i, j);
                }
            }
        }
        let (height, i, j) = best;
        if height > cut && snapshot.is_none() {
            snapshot = Some(sets.clone());
        }
        let (a, b) = (sets[i].len(), sets[j].len());
        merges.write_record([
            node.to_string(),
            nodes[i].to_string(),
            nodes[j].to_string(),
            height.to_string(),
            (a + b).to_string(),
        ])?;
        for k in 0..n {
            if k != i && k != j && !sets[k].is_empty() {
                let distance = (a as f64 * d[(i, k)] + b as f64 * d[(j, k)]) / (a + b) as f64;
                d[(i, k)] = distance;
                d[(k, i)] = distance;
            }
        }
        nodes[i] = node;
        let rest = std::mem::take(&mut sets[j]);
        sets[i].extend(rest);
    }
    Ok((snapshot.unwrap_or(sets), merges.into_inner()?))
}

pub(super) fn report(
    t: &Table,
    v: &Value,
    weight: impl Fn(usize, usize) -> f64,
    out: &mut impl Write,
) -> Result<()> {
    let n = t.ids.len();
    if n > 500 {
        return Err("Module mode supports up to 500 variables".into());
    }
    let cut = v["cut-height"]
        .as_f64()
        .filter(|x| (0.0..=1.).contains(x))
        .ok_or("Invalid cut height")?;
    let min = v["min-size"]
        .as_u64()
        .filter(|x| (2..=500).contains(x))
        .ok_or("Invalid minimum size")? as usize;
    let mut files = Vec::new();
    let mut power = v["power"].as_i64().ok_or("Missing power")? as i32;
    let mut a = DMatrix::from_fn(n, n, weight);
    let mut source = "手动";
    if v["auto-power"] == true {
        let threshold = v["fit-cutoff"]
            .as_f64()
            .filter(|r| (0.0..=1.).contains(r))
            .ok_or("Invalid fit cutoff")?;
        let (selected, table) = super::selection::choose(&a, threshold)?;
        files.push(("powers.tsv".into(), table));
        if let Some(p) = selected {
            power = p;
            source = "自动";
        } else {
            source = "无候选达标，沿用手动值";
        }
    }
    a.apply(|x| *x = x.powi(power));
    let adjacency = matrix(&t.ids, &a)?;
    a.fill_diagonal(0.);
    let degree = a.column_sum();
    let shared = &a * &a;
    let tom = DMatrix::from_fn(n, n, |i, j| {
        if i == j {
            1.
        } else {
            ((shared[(i, j)] + a[(i, j)]) / (degree[i].min(degree[j]) + 1. - a[(i, j)]))
                .clamp(0., 1.)
        }
    });
    let (mut sets, merges) = cluster(tom.map(|x| 1. - x), cut)?;
    let mut method = format!("剪枝高度 {cut}");
    if v["dynamic"] == true {
        let (groups, versions) = super::selection::dynamic(v, &tom, &merges, min)?;
        sets = groups;
        method = format!("动态剪枝 · deepSplit {}", v["deep-split"]);
        files.push((
            "versions.txt".into(),
            format!("R / dynamicTreeCut\n{versions}").into_bytes(),
        ));
    }
    if v["dynamic"] == true || v["auto-power"] == true {
        let mut settings = writer();
        settings.write_record([
            "power",
            "source",
            "signed",
            "fit_cutoff",
            "method",
            "min_size",
        ])?;
        settings.write_record([
            power.to_string(),
            source.into(),
            v["signed"].to_string(),
            v["fit-cutoff"].to_string(),
            method.clone(),
            min.to_string(),
        ])?;
        files.push(("settings.tsv".into(), settings.into_inner()?));
    }
    let mut members = writer();
    members.write_record([
        "id",
        "module",
        "connectivity",
        "within_module",
        "correlation_PC1",
    ])?;
    let mut summary = writer();
    summary.write_record(["module", "size", "PC1_variance_fraction"])?;
    let mut scores = writer();
    let mut modules = vec![];
    let mut labels = vec![("unassigned".to_owned(), "NA".to_owned(), "NA".to_owned()); n];
    for set in sets.iter().filter(|s| s.len() >= min) {
        let name = format!("M{:03}", modules.len() + 1);
        let z = DMatrix::from_fn(t.names.len(), set.len(), |i, j| t.rows[set[j]][i]);
        let svd = z
            .try_svd(true, false, 1e-12, 10000)
            .ok_or("Module SVD failed")?;
        let mut pc = svd.u.unwrap().column(0).into_owned();
        let dot = |i: usize| pc.iter().zip(&t.rows[i]).map(|(x, y)| x * y).sum::<f64>();
        let alignment = set.iter().map(|&i| dot(i)).sum::<f64>();
        if alignment < -1e-12 || (alignment.abs() <= 1e-12 && dot(set[0]) < 0.) {
            pc *= -1.;
        }
        for &i in set {
            let within = set.iter().map(|&j| a[(i, j)]).sum::<f64>();
            let corr = pc
                .iter()
                .zip(&t.rows[i])
                .map(|(x, y)| x * y)
                .sum::<f64>()
                .clamp(-1., 1.);
            labels[i] = (name.clone(), within.to_string(), corr.to_string());
        }
        summary.write_record([
            name.clone(),
            set.len().to_string(),
            (svd.singular_values[0].powi(2) / svd.singular_values.norm_squared()).to_string(),
        ])?;
        modules.push((name, pc));
    }
    scores.write_record(std::iter::once("sample").chain(modules.iter().map(|m| m.0.as_str())))?;
    for (i, s) in t.names.iter().enumerate() {
        scores.write_field(s)?;
        for (_, pc) in &modules {
            scores.write_field(pc[i].to_string())?;
        }
        scores.write_record(None::<&[u8]>)?;
    }
    let mut rows = vec![];
    for (i, (name, within, corr)) in labels.into_iter().enumerate() {
        let row = [t.ids[i].clone(), name, degree[i].to_string(), within, corr];
        members.write_record(&row)?;
        rows.push(row);
    }
    let data = serde_json::json!({"rows":rows,"tom":(0..n).map(|i|tom.row(i).iter().map(|x|(x*10000.).round() as u32).collect::<Vec<_>>()).collect::<Vec<_>>()});
    let power_label = if v["auto-power"] == true {
        format!("{power}（{source}）")
    } else {
        power.to_string()
    };
    let body = format!(
        r#"<p>{n} 行 · {} 个模块 · {} · 幂 {} · {method} · 最少 {min} 行</p><div id="data" data-json="{}"></div>"#,
        modules.len(),
        if v["signed"] == true {
            "有符号"
        } else {
            "无符号"
        },
        power_label,
        xml(&data.to_string())
    );
    let page = crate::local::page(
        "加权网络模块",
        &body,
        concat!(
            include_str!("../local/explorer.js"),
            "\n",
            include_str!("../local/network.js")
        ),
    );
    files.extend([
        ("adjacency.tsv".into(), adjacency),
        ("tom.tsv".into(), matrix(&t.ids, &tom)?),
        ("merges.tsv".into(), merges),
        ("members.tsv".into(), members.into_inner()?),
        ("modules.tsv".into(), summary.into_inner()?),
        ("eigengenes.tsv".into(), scores.into_inner()?),
        ("index.html".into(), page),
    ]);
    crate::r_runtime::finish(v, files, out)
}
