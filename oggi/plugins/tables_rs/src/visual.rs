use crate::{
    analysis::{finish, num, svg, writer, xml},
    suite::{archive, field, text},
    tsv, Result,
};
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    fmt::Write as _,
    io::Write,
};
const INK: &str = "#007b78";
const PALETTE: [&str; 6] = [
    "#007b78", "#6256a0", "#b45a31", "#b83a60", "#406797", "#797322",
];
pub(crate) mod anchors;
fn scatter(v: &Value, path: &str, manhattan: bool, out: &mut impl Write) -> Result<()> {
    if !manhattan {
        if v["mcscanx"] == true || v["diamond"] == true {
            return crate::local::imports::mcscan::run(v, path, false, out);
        }
        if let Some(bed) = v["positions"].as_str().filter(|s| !s.is_empty()) {
            let plot =
                anchors::render(path, bed, v["id-second"] == true, v["interactive"] == true)?;
            return publish_plot(plot, false, v["interactive"] == true, out);
        }
    }
    let mut r = if !manhattan && path.to_ascii_lowercase().ends_with(".zip") {
        let mut zip = zip::ZipArchive::new(std::fs::File::open(path)?)?;
        let mut budget = 128u64 << 20;
        let points = crate::local::archive_text(&mut zip, "points.tsv", &mut budget)?;
        let source: Box<dyn std::io::Read> = Box::new(std::io::Cursor::new(points));
        csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .from_reader(source)
    } else {
        tsv(path)?
    };
    let h = r.headers()?.clone();
    let a = crate::columns(
        &h,
        if manhattan {
            "position"
        } else {
            field(v, "x-col")?
        },
    )?;
    let b = crate::columns(&h, if manhattan { "p" } else { field(v, "y-col")? })?;
    if a == b {
        return Err("Choose distinct coordinate columns".into());
    }
    let group = if manhattan {
        Some(crate::columns(&h, "chrom")?)
    } else {
        None
    };
    let key = field(v, "label-col")?;
    let label = if key.is_empty() {
        None
    } else {
        Some(crate::columns(&h, key)?)
    };
    let threshold = v["threshold"]
        .as_f64()
        .filter(|x| *x > 0.)
        .map(|x| -x.log10());
    let mut points = Vec::new();
    let mut bounds: Vec<(String, f64)> = Vec::new();
    for rec in r.records() {
        let rec = rec?;
        let x = num(&rec[a])?;
        let y = num(&rec[b])?;
        if x < 0. || y < 0. || (manhattan && (y == 0. || y > 1.)) {
            return Err("Expected nonnegative coordinates and 0 < p <= 1".into());
        }
        let g = group.map(|i| &rec[i]).unwrap_or("x");
        if g.trim().is_empty() {
            return Err("Missing chromosome".into());
        }
        let j = if let Some(i) = bounds.iter().position(|(k, _)| k == g) {
            i
        } else {
            bounds.push((g.into(), 0.));
            bounds.len() - 1
        };
        bounds[j].1 = bounds[j].1.max(x);
        points.push((
            j,
            x,
            if manhattan { -y.log10() } else { y },
            label.map(|k| rec[k].to_string()).unwrap_or_default(),
        ));
    }
    if points.is_empty() {
        return Err("No data".into());
    }
    let mut offsets = Vec::new();
    let mut width = 0.;
    for (_, m) in &bounds {
        offsets.push(width);
        width += m.max(1.)
    }
    if !width.is_finite() {
        return Err("Invalid range".into());
    }
    let height = points
        .iter()
        .map(|x| x.2)
        .fold(0., f64::max)
        .max(threshold.unwrap_or(0.))
        .max(f64::MIN_POSITIVE);
    let mut s = svg(
        if manhattan {
            "Manhattan · −log₁₀(p)"
        } else {
            "Coordinate dot plot · y"
        },
        1040,
        560,
    );
    if !manhattan {
        write!(
            s,
            r#"<text x="540" y="539" text-anchor="middle">{} (x) · {} (y)</text>"#,
            xml(&h[a]),
            xml(&h[b])
        )?;
    }
    for i in 0..=5 {
        let y = 470 - i * 78;
        write!(
            s,
            r##"<path d="M85 {y}H995" stroke="#e1e9ea"/><text x="75" y="{}" text-anchor="end">{:.3}</text>"##,
            y + 4,
            height * (i as f64 / 5.)
        )?;
        if !manhattan {
            write!(
                s,
                r#"<text x="{}" y="502" text-anchor="middle">{:.2}</text>"#,
                85 + i * 182,
                width * (i as f64 / 5.)
            )?
        }
    }
    if manhattan {
        for (i, (name, m)) in bounds.iter().enumerate() {
            let x = 85. + 910. * ((offsets[i] + m.max(1.) / 2.) / width);
            write!(
                s,
                r#"<text transform="translate({x},498) rotate(35)" text-anchor="middle">{}</text>"#,
                xml(name)
            )?;
        }
    }
    if let Some(t) = threshold {
        let y = 470. - 390. * (t / height);
        write!(
            s,
            r##"<path d="M85 {y}H995" stroke="#af4637" stroke-dasharray="6 4"><title>p = {}</title></path>"##,
            v["threshold"]
        )?;
    }
    if v["diagonal"] == true {
        let m = width.min(height);
        write!(
            s,
            r##"<path d="M85 470L{} {}" stroke="#667985" stroke-dasharray="6 4"><title>y=x</title></path>"##,
            85. + 910. * (m / width),
            470. - 390. * (m / height)
        )?;
    }
    s.push_str(r##"<style>circle:hover{stroke:#162f43;stroke-width:3;opacity:1}</style>"##);
    // Fixed rows bound the label search even for very dense scatter plots.
    let mut lanes = vec![Vec::<(f64, f64)>::new(); 21];
    let interactive = v["interactive"] == true;
    for (idx, (i, x, y, label)) in points.into_iter().enumerate() {
        let tag = if interactive {
            format!(r#" data-point="{idx}""#)
        } else {
            String::new()
        };
        let cx = 85. + 910. * ((offsets[i] + x) / width);
        let cy = 470. - 390. * (y / height);
        let w = label.chars().count() as f64 * 15. + 6.;
        let label = xml(&label);
        if !label.is_empty() && y >= threshold.unwrap_or(0.) && w <= 910. {
            let left = cx.min(995. - w);
            let preferred = ((cy - 75.) / 20.).round() as i32;
            for offset in [0, -1, 1, -2, 2, -3, 3] {
                let index = preferred + offset;
                let Some(lane) = lanes.get_mut(index as usize) else {
                    continue;
                };
                let baseline = 64. + f64::from(index) * 20.;
                if (cy - baseline).abs() < 7. || lane.iter().any(|&(a, b)| left < b && left + w > a)
                {
                    continue;
                }
                lane.push((left, left + w));
                if (cy - baseline).abs() > 21. || left + w * 0.5 < cx - 40. {
                    write!(
                        s,
                        r##"<path{tag} d="M{cx} {cy} L{} {}" stroke="#92a7ad" fill="none"/>"##,
                        cx.min(left + w - 6.),
                        baseline - 4.
                    )?;
                }
                write!(
                    s,
                    r#"<text{tag} x="{left}" y="{baseline}" font-size="13">{label}</text>"#
                )?;
                break;
            }
        }
        let attrs = if interactive {
            format!(r#"{tag} data-name="{label}""#)
        } else {
            String::new()
        };
        write!(
            s,
            r#"<circle{attrs} cx="{cx}" cy="{cy}" r="3.5" opacity=".8" fill="{}"><title>{label} {} · {x} · {y:.5}</title></circle>"#,
            PALETTE[i % 6],
            xml(&bounds[i].0)
        )?;
    }
    publish_plot(finish(s), manhattan, interactive, out)
}
pub(crate) fn publish_plot(
    plot: Vec<u8>,
    manhattan: bool,
    interactive: bool,
    out: &mut impl Write,
) -> Result<()> {
    if interactive {
        let body = format!(
            r#"<style>main{{max-width:1280px}}svg{{width:100%;height:auto;margin:18px 0}}circle{{cursor:pointer}}text[data-point]{{cursor:move;touch-action:none;user-select:none}}circle:hover{{r:6px}}</style><p>点击数据点添加或移除标注，拖动文字调整位置。还原和导出不会修改原始数据。</p><button id="save">导出 SVG</button> <button id="restore">还原标注</button><section>{}</section><p id="detail" aria-live="polite">点击数据点查看数值</p>"#,
            std::str::from_utf8(&plot)?
        );
        out.write_all(&crate::local::page(
            if manhattan {
                "曼哈顿图"
            } else {
                "坐标点阵图"
            },
            &body,
            include_str!("local/plot.js"),
        ))?;
    } else {
        out.write_all(&plot)?;
    }
    Ok(())
}
fn flow(multi: bool, path: &str, out: &mut impl Write) -> Result<()> {
    let mut r = tsv(path)?;
    let h = r.headers()?.clone();
    let (a, b, c) = (
        crate::columns(&h, "source")?,
        crate::columns(&h, "target")?,
        crate::columns(&h, "value")?,
    );
    let mut edges: BTreeMap<(String, String), f64> = BTreeMap::new();
    let mut left = BTreeMap::new();
    let mut right = BTreeMap::new();
    let mut total = 0.;
    for rec in r.records() {
        let x = rec?;
        let value = num(&x[c])?;
        if value <= 0. || x[a].trim().is_empty() || x[b].trim().is_empty() {
            return Err("Flow requires named endpoints and positive weights".into());
        }
        *edges.entry((x[a].into(), x[b].into())).or_default() += value;
        *left.entry(x[a].to_owned()).or_insert(0.) += value;
        *right.entry(x[b].to_owned()).or_insert(0.) += value;
        total += value;
    }
    if total <= 0. || !total.is_finite() {
        return Err("Invalid flow totals".into());
    }
    if multi {
        return layered(edges, out);
    }
    let n = left.len().max(right.len());
    let height = 480 + 32 * n;
    let mut fig = svg("Flow · source → target", 1100, height);
    let mut pos = BTreeMap::new();
    for (side, nodes) in [(0, &left), (1, &right)] {
        let mut y = 86.;
        let gap = (height as f64 - 490.) / (nodes.len().max(2) - 1) as f64;
        for (i, (name, v)) in nodes.iter().enumerate() {
            let h = v / total * 360.;
            let x = if side == 0 { 240 } else { 848 };
            pos.insert((side, name.clone()), (y, PALETTE[i % 6]));
            write!(
                fig,
                r#"<rect x="{x}" y="{y}" width="12" height="{h}" fill="{}"/><text x="{}" y="{}" text-anchor="{}">{} · {v:.3}</text>"#,
                PALETTE[i % 6],
                if side == 0 { 227 } else { 873 },
                y + h / 2. + 4.,
                if side == 0 { "end" } else { "start" },
                xml(name)
            )?;
            y += h + gap;
        }
    }
    for ((a, b), value) in edges {
        let h = value / total * 360.;
        let l = pos.get_mut(&(0, a.clone())).unwrap();
        let (y, color) = *l;
        l.0 += h;
        let r = pos.get_mut(&(1, b.clone())).unwrap();
        let z = r.0;
        r.0 += h;
        write!(
            fig,
            r#"<path d="M252 {y} C540 {y} 560 {z} 848 {z} v{h} C560 {} 540 {} 252 {} Z" fill="{color}" opacity=".46"><title>{} → {} · {value}</title></path>"#,
            z + h,
            y + h,
            y + h,
            xml(&a),
            xml(&b)
        )?;
    }
    out.write_all(&finish(fig))?;
    Ok(())
}
fn sets(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let interactive = v["interactive"] == true;
    let mut groups = BTreeSet::new();
    let mut items: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let bundle = path.to_ascii_lowercase().ends_with(".zip");
    let minimum = v["min-copies"].as_u64().unwrap_or(1);
    if !(1..=u32::MAX as u64).contains(&minimum) || (minimum != 1 && v["copy-counts"] != true) {
        return Err("Invalid minimum for count matrix".into());
    }
    let matrix = if v["copy-counts"] == true {
        Some(crate::local::extra::counts::read(v, path)?)
    } else {
        None
    };
    if let Some(raw) = &matrix {
        for (group, values) in raw {
            groups.insert(group.clone());
            for (item, n) in values {
                if u64::from(*n) >= minimum {
                    items.entry(item.clone()).or_default().insert(group.clone());
                }
            }
        }
        if items.is_empty() {
            return Err("No members meet the minimum count".into());
        }
    } else if bundle {
        for (g, xs) in crate::memberships::read(v, path)? {
            groups.insert(g.clone());
            for x in xs {
                items.entry(x).or_default().insert(g.clone());
            }
        }
    } else {
        let mut r = tsv(path)?;
        let h = r.headers()?.clone();
        let a = crate::columns(&h, "set")?;
        let b = crate::columns(&h, "item")?;
        for rec in r.records() {
            let x = rec?;
            if x[a].trim().is_empty() || x[b].trim().is_empty() {
                return Err("Empty set or item".into());
            }
            groups.insert(x[a].to_owned());
            items.entry(x[b].into()).or_default().insert(x[a].into());
        }
    }
    if groups.len() < 2 {
        return Err("Need two or more sets".into());
    }
    let mut counts = BTreeMap::new();
    for g in items.values() {
        *counts.entry(g.clone()).or_insert(0usize) += 1;
    }
    if (bundle || matrix.is_some()) && counts.len() * groups.len() > 500_000 {
        return Err(
            "Too many intersection cells for SVG. Select fewer groups before plotting.".into(),
        );
    }
    let mut counts: Vec<_> = counts.into_iter().collect();
    counts.sort_by_key(|x| std::cmp::Reverse(x.1));
    let mut table = writer();
    table.write_record(groups.iter().map(String::as_str).chain(["count"]))?;
    let mut s = svg(
        "Exclusive intersections",
        (300 + groups.len() * 64 + 345).max(800),
        135 + counts.len() * 34,
    );
    for (i, name) in groups.iter().enumerate() {
        write!(
            s,
            r#"<text x="{}" y="84" text-anchor="middle">{}</text>"#,
            68 + 64 * i,
            xml(name)
        )?
    }
    let mut files = vec![];
    if groups.len() == 4 {
        let mut fig = svg("Four sets · exclusive counts", 900, 710);
        let mut regions = [0usize; 16];
        for (members, count) in &counts {
            let mask = groups
                .iter()
                .enumerate()
                .fold(0, |m, (i, k)| m | (usize::from(members.contains(k)) << i));
            regions[mask] = *count;
        }
        for (i, (name, (x, y, angle))) in groups
            .iter()
            .zip([
                (330, 450, 35),
                (415, 370, 35),
                (485, 370, -35),
                (570, 450, -35),
            ])
            .enumerate()
        {
            let color = PALETTE[i];
            let lx = 32 + i * 220;
            write!(
                fig,
                r#"<ellipse cx="{x}" cy="{y}" rx="300" ry="145" transform="rotate({angle} {x} {y})" fill="{color}" fill-opacity=".19" stroke="{color}" stroke-width="2"><title>{}</title></ellipse><rect x="{lx}" y="75" width="15" height="15" fill="{color}"/><text x="{}" y="88">{}</text>"#,
                xml(name),
                lx + 22,
                xml(name)
            )?;
        }
        // Each anchor lies inside exactly the ellipses specified by its mask.
        for (i, (x, y)) in [
            (170, 415),
            (345, 235),
            (250, 315),
            (555, 235),
            (285, 495),
            (450, 290),
            (360, 365),
            (730, 415),
            (450, 600),
            (615, 495),
            (540, 540),
            (650, 315),
            (360, 540),
            (540, 365),
            (450, 470),
        ]
        .into_iter()
        .enumerate()
        {
            let mask = i + 1;
            let names = groups
                .iter()
                .enumerate()
                .filter(|(j, _)| mask & (1 << j) != 0)
                .map(|(_, k)| xml(k))
                .collect::<Vec<_>>()
                .join(" ∩ ");
            write!(
                fig,
                r#"<g><title>{names} · exclusive</title><text x="{x}" y="{y}" data-mask="{mask}" text-anchor="middle" dominant-baseline="middle" font-size="16">{}</text></g>"#,
                regions[mask]
            )?;
        }
        files.push(("venn.svg".into(), finish(fig)));
    }
    if groups.len() == 3 {
        let mut venn = svg("Three sets · exclusive counts", 720, 555);
        let mut regions = [0usize; 8];
        for (set, count) in &counts {
            let mask = groups
                .iter()
                .enumerate()
                .map(|(i, k)| usize::from(set.contains(k)) << i)
                .sum::<usize>();
            regions[mask] = *count;
        }
        for (i, (name, (x, y, ty))) in groups
            .iter()
            .zip([(268, 220, 76), (452, 220, 76), (360, 373, 530)])
            .enumerate()
        {
            write!(
                venn,
                r#"<circle cx="{x}" cy="{y}" r="130" fill="{}" fill-opacity=".34"/><text x="{x}" y="{ty}" text-anchor="middle">{}</text>"#,
                PALETTE[i],
                xml(name)
            )?;
        }
        for (i, (x, y)) in [
            (210, 202),
            (510, 202),
            (360, 205),
            (360, 425),
            (283, 317),
            (437, 317),
            (360, 283),
        ]
        .iter()
        .enumerate()
        {
            write!(
                venn,
                r#"<text x="{x}" y="{y}" text-anchor="middle" font-size="21">{}</text>"#,
                regions[i + 1]
            )?;
        }
        files.push(("venn.svg".into(), finish(venn)));
    }
    if groups.len() == 2 {
        let mut venn = svg("Set overlap", 720, 410);
        for (i, g) in groups.iter().enumerate() {
            let x = 270 + i * 180;
            write!(
                venn,
                r#"<circle cx="{x}" cy="218" r="130" fill="{}" fill-opacity=".36"/><text x="{x}" y="76" text-anchor="middle">{}</text>"#,
                PALETTE[i],
                xml(g)
            )?;
        }
        for (i, x) in [213, 360, 507].iter().enumerate() {
            let count = items
                .values()
                .filter(|set| {
                    if i == 1 {
                        set.len() == 2
                    } else {
                        set.len() == 1 && set.contains(groups.iter().nth(i / 2).unwrap())
                    }
                })
                .count();
            write!(
                venn,
                r#"<text x="{x}" y="226" text-anchor="middle" font-size="24">{count}</text>"#
            )?
        }
        files.push(("venn.svg".into(), finish(venn)));
    }
    for (j, (g, count)) in counts.iter().enumerate() {
        table.write_record(
            groups
                .iter()
                .map(|k| usize::from(g.contains(k)).to_string())
                .chain([count.to_string()]),
        )?;
        let y = 119 + j * 34;
        for (i, k) in groups.iter().enumerate() {
            write!(
                s,
                r#"<circle cx="{}" cy="{y}" r="7" fill="{}"/>"#,
                68 + 64 * i,
                if g.contains(k) { INK } else { "#e0eaec" }
            )?
        }
        let x = 100 + 64 * groups.len();
        let w = 440 * count / counts[0].1;
        write!(
            s,
            r#"<rect x="{x}" y="{}" width="{w}" height="18" fill="{INK}"/><text x="{}" y="{}">{count}</text>"#,
            y - 9,
            x + w + 10,
            y + 4
        )?;
    }
    files.push(("intersections.tsv".into(), table.into_inner()?));
    files.push(("upset.svg".into(), finish(s)));
    if let Some(raw) = &matrix {
        files.push((
            "copy-counts.tsv".into(),
            crate::local::extra::counts::normalized(raw)?,
        ));
        files.push((
            "threshold.tsv".into(),
            format!("min_copies\tretained_items\n{minimum}\t{}\n", items.len()).into_bytes(),
        ));
    }
    if interactive {
        let mut members = writer();
        members.write_record(["set", "item"])?;
        for (item, sets) in &items {
            for name in sets {
                members.write_record([name, item])?;
            }
        }
        let mut data = serde_json::json!({"groups":groups,"rows":items.iter().collect::<Vec<_>>()});
        if let Some(raw) = &matrix {
            data["copies"] = serde_json::to_value(raw)?;
            data["minimum"] = minimum.into();
        }
        let mut body = format!(
            r#"<div id="data" data-json="{}"></div><h2>全部互斥交集（固定总览）</h2>"#,
            xml(&data.to_string())
        );
        for (name, bytes) in &files {
            if name == "upset.svg" || name == "venn.svg" {
                body.push_str(std::str::from_utf8(bytes)?);
            }
        }
        files.push(("members.tsv".into(), members.into_inner()?));
        files.push((
            "index.html".into(),
            crate::local::page(
                "集合交集查询",
                &body,
                concat!(
                    include_str!("local/explorer.js"),
                    "\n",
                    include_str!("local/sets.js")
                ),
            ),
        ));
    }
    archive(files, out)
}
fn words(path: &str, out: &mut impl Write) -> Result<()> {
    use std::io::Read;
    use unicode_segmentation::UnicodeSegmentation;
    let mut counts = BTreeMap::new();
    let mut add = |content: String| -> Result<()> {
        let mut tokens = content.unicode_words().peekable();
        if tokens.peek().is_none() {
            return Err("No searchable PDF text. OCR is not included.".into());
        }
        for tok in tokens {
            *counts.entry(tok.to_lowercase()).or_insert(0u64) += 1
        }
        Ok(())
    };
    if path.to_ascii_lowercase().ends_with(".zip") {
        let mut zip = zip::ZipArchive::new(std::fs::File::open(path)?)?;
        let mut remaining = 512_u64 << 20;
        for i in 0..zip.len() {
            let entry = zip.by_index(i)?;
            if !entry.name().to_ascii_lowercase().ends_with(".pdf") {
                continue;
            }
            let name = entry.name().to_string();
            let mut buf = Vec::new();
            entry.take(remaining + 1).read_to_end(&mut buf)?;
            remaining = remaining
                .checked_sub(buf.len() as u64)
                .ok_or("PDF batch exceeds 512 MiB")?;
            let content =
                pdf_extract::extract_text_from_mem(&buf).map_err(|e| format!("{name}: {e}"))?;
            add(content).map_err(|e| format!("{name}: {e}"))?;
        }
        if counts.is_empty() {
            return Err("ZIP contains no PDFs".into());
        }
    } else {
        add(pdf_extract::extract_text(path)?)?;
    }
    let mut pairs: Vec<_> = counts.into_iter().collect();
    pairs.sort_by_key(|x| std::cmp::Reverse(x.1));
    let mut w = writer();
    w.write_record(["word", "count"])?;
    for (k, n) in pairs {
        w.write_record([k, n.to_string()])?
    }
    out.write_all(&w.into_inner()?)?;
    Ok(())
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    match op {
        "sankey-plot" => flow(v["multilevel"] == true, path, out),
        "set-overlap" => sets(v, path, out),
        "pdf-words" => words(path, out),
        _ => scatter(v, path, op == "manhattan-plot", out),
    }
}

// Longest-path ranks keep every directed edge going left to right.
fn layered(edges: BTreeMap<(String, String), f64>, out: &mut impl Write) -> Result<()> {
    let mut nodes = BTreeMap::new();
    for (a, b) in edges.keys() {
        for id in [a, b] {
            let i = nodes.len();
            nodes.entry(id.clone()).or_insert(i);
        }
    }
    let n = nodes.len();
    let mut children = vec![vec![]; n];
    let mut degree = vec![0usize; n];
    let mut incoming = vec![0.; n];
    let mut outgoing = vec![0.; n];
    for ((a, b), weight) in &edges {
        let (x, y) = (nodes[a], nodes[b]);
        children[x].push(y);
        degree[y] += 1;
        incoming[y] += weight;
        outgoing[x] += weight;
    }
    let mut queue: Vec<_> = (0..n).filter(|&i| degree[i] == 0).collect();
    let mut rank = vec![0usize; n];
    while let Some(i) = queue.pop() {
        for &j in &children[i] {
            rank[j] = rank[j].max(rank[i] + 1);
            degree[j] -= 1;
            if degree[j] == 0 {
                queue.push(j)
            }
        }
    }
    if degree.iter().any(|d| *d != 0) {
        return Err("Multilevel flow requires an acyclic graph".into());
    }
    let columns = 1 + rank.iter().max().unwrap();
    let mut sums = vec![0.; columns];
    let mut counts = vec![0; columns];
    let sizes: Vec<_> = (0..n).map(|i| f64::max(incoming[i], outgoing[i])).collect();
    for i in 0..n {
        sums[rank[i]] += sizes[i];
        counts[rank[i]] += 1
    }
    let maximum = sums.into_iter().fold(0., f64::max);
    let mut fig = svg(
        "Flow by stage",
        columns * 335,
        510 + counts.iter().max().unwrap() * 40,
    );
    let mut tops = vec![100.; columns];
    let mut xy = vec![(0., 0.); n];
    let mut labels = String::new();
    for (id, &i) in &nodes {
        let r = rank[i];
        let x = 135. + 335. * r as f64;
        let y = tops[r];
        let h = 360. * (sizes[i] / maximum);
        xy[i] = (x, y);
        tops[r] += h + 40.;
        write!(
            labels,
            r#"<rect x="{x}" y="{y}" width="15" height="{h}" fill="{}"/><text x="{x}" y="{}" font-weight="bold">{}</text>"#,
            PALETTE[r % 6],
            y - 9.,
            xml(id)
        )?;
    }
    let mut start = vec![0.; n];
    let mut end = vec![0.; n];
    for ((a, b), v) in edges {
        let (i, j) = (nodes[&a], nodes[&b]);
        let h = 360. * (v / maximum);
        let (x, y) = (xy[i].0 + 15., xy[i].1 + start[i] + h / 2.);
        let (u, w) = (xy[j].0, xy[j].1 + end[j] + h / 2.);
        let m = (x + u) / 2.;
        start[i] += h;
        end[j] += h;
        write!(
            fig,
            r#"<path d="M{x} {y} C{m} {y} {m} {w} {u} {w}" fill="none" stroke="{}" stroke-width="{h}" stroke-opacity=".35"><title>{} → {} · {v}</title></path>"#,
            PALETTE[rank[i] % 6],
            xml(&a),
            xml(&b)
        )?;
    }
    fig.push_str(&labels);
    out.write_all(&finish(fig))?;
    Ok(())
}
