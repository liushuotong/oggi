use crate::{
    suite::{archive, field},
    tsv, Result,
};
use serde_json::Value;
use std::{collections::BTreeMap, fmt::Write as _, io::Write};

struct Point {
    label: String,
    x: f64,
    n: f64,
    p: f64,
}
fn esc(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}
fn number(n: f64) -> String {
    if n != 0.0 && !(0.001..100000.).contains(&n.abs()) {
        format!("{n:.2e}")
    } else {
        format!("{n:.4}")
            .trim_end_matches('0')
            .trim_end_matches('.')
            .to_string()
    }
}
fn color(p: f64) -> String {
    let k = (-p.max(1e-10).log10() / 10.).clamp(0., 1.);
    let blend = |a: f64, b: f64| (a + (b - a) * k).round() as u8;
    format!(
        "rgb({},{},{})",
        blend(30., 199.),
        blend(125., 49.),
        blend(145., 80.)
    )
}
fn wrap(s: &str, width: usize) -> Vec<String> {
    let mut lines = vec![];
    let mut line = String::new();
    let mut n = 0;
    for c in s.chars() {
        let w = if c.is_ascii() { 1 } else { 2 };
        if n + w > width {
            lines.push(std::mem::take(&mut line));
            n = 0;
        }
        line.push(c);
        n += w;
    }
    lines.push(line);
    lines
}
#[derive(Clone, Copy)]
struct Scale {
    lo: f64,
    span: f64,
    max: f64,
}
impl Scale {
    fn from_points<'a>(points: impl Iterator<Item = &'a Point>) -> Result<Self> {
        let (mut lo, mut hi, mut max) = (0f64, 0f64, 0f64);
        for row in points {
            lo = lo.min(row.x);
            hi = hi.max(row.x);
            max = max.max(row.n);
        }
        let span = if hi == lo { 1. } else { hi - lo };
        if !span.is_finite() {
            return Err("Values exceed chart scale".into());
        }
        Ok(Self { lo, span, max })
    }
}

fn render(
    points: &[Point],
    title: &str,
    axis: &str,
    bubble: bool,
    shared: Option<Scale>,
) -> Result<Vec<u8>> {
    let Scale { lo, span, max } = match shared {
        Some(scale) => scale,
        None => Scale::from_points(points.iter())?,
    };
    let px = |x: f64| 330. + (x - lo) / span * 560.;
    let heading = wrap(title, 56);
    let top = 85 + 30 * heading.len().saturating_sub(1);
    let mut y = top + 15;
    let mut layout = Vec::new();
    for row in points {
        let lines = wrap(&row.label, 32);
        let h = 50.max(lines.len() * 19 + 14);
        layout.push((y + h / 2, lines));
        y += h
    }
    let bottom = y;
    let height = bottom + if bubble { 148 } else { 90 };
    let mut svg = format!(
        r##"<svg xmlns="http://www.w3.org/2000/svg" width="1030" height="{height}" viewBox="0 0 1030 {height}" role="img"><title>{}</title>
<rect width="100%" height="100%" fill="white"/>
<g font-family="Arial, PingFang SC, sans-serif" font-size="14" fill="#173947">
<rect x="34" y="29" width="5" height="35" fill="#007f79"/>
{}
<text x="986" y="53" text-anchor="end" font-size="13" fill="#607684">OGGI · {}</text>"##,
        esc(title),
        heading
            .iter()
            .enumerate()
            .map(|(i, line)| format!(
                r#"<text x="53" y="{}" font-size="23" font-weight="bold">{}</text>"#,
                53 + 30 * i,
                esc(line)
            ))
            .collect::<String>(),
        points.len()
    );
    if shared.is_some() {
        svg.push_str(r##"<text x="986" y="73" text-anchor="end" font-size="12" fill="#006859">Shared scale</text>"##);
    }
    for i in 0..=5 {
        let x = 330 + i * 112;
        let tick = number(lo + span * (i as f64 / 5.));
        write!(
            svg,
            r##"<path d="M{x} {top}V{bottom}" stroke="#dce6e8" stroke-dasharray="3 4"/><text x="{x}" y="{}" fill="#536973" text-anchor="middle">{tick}</text>"##,
            bottom + 23
        )?;
    }
    write!(
        svg,
        r##"<path d="M{} {top}V{bottom}" stroke="#789197"/><text x="610" y="{}" text-anchor="middle" font-weight="bold">{}</text>"##,
        px(0.),
        bottom + 53,
        esc(axis)
    )?;
    for (pt, (cy, lines)) in points.iter().zip(layout) {
        let x = px(pt.x);
        let num = number(pt.x);
        let label = esc(&pt.label);
        write!(svg, "<g><title>{label} · {num}")?;
        if bubble {
            write!(svg, " · n={} · p={}", pt.n, pt.p)?
        }
        svg.push_str("</title>");
        for (i, line) in lines.iter().enumerate() {
            write!(
                svg,
                r#"<text x="300" y="{}" text-anchor="end">{}</text>"#,
                cy + 5 + 19 * i - (lines.len() - 1) * 19 / 2,
                esc(line)
            )?;
        }
        if bubble {
            let radius = 17. * (pt.n / max).sqrt();
            write!(
                svg,
                r#"<circle cx="{x}" cy="{cy}" r="{radius}" fill="{}" fill-opacity=".9"/>"#,
                color(pt.p)
            )?;
        } else {
            let fill = if pt.x < 0. { "#b55242" } else { "#007f79" };
            write!(
                svg,
                r#"<rect x="{}" y="{}" width="{}" height="24" rx="3" fill="{fill}"/>"#,
                x.min(px(0.)),
                cy - 12,
                (x - px(0.)).abs()
            )?;
        }
        write!(
            svg,
            r#"<text x="988" y="{}" text-anchor="end">{num}</text></g>"#,
            cy + 5
        )?;
    }
    if bubble {
        let cy = bottom + 101;
        write!(svg, r#"<text x="36" y="{}">p</text>"#, cy + 5)?;
        for (i, p) in [1., 0.01, 1e-5, 1e-10].iter().enumerate() {
            let x = 69 + i * 117;
            write!(
                svg,
                r#"<circle cx="{x}" cy="{cy}" r="7" fill="{}"/><text x="{}" y="{}">{}</text>"#,
                color(*p),
                x + 13,
                cy + 5,
                number(*p)
            )?;
        }
        write!(
            svg,
            r##"<text x="595" y="{}">Area</text><circle cx="664" cy="{cy}" r="8.5" fill="#65808a"/><text x="682" y="{}">{}</text><circle cx="846" cy="{cy}" r="17" fill="#65808a"/><text x="873" y="{}">{}</text>"##,
            cy + 5,
            cy + 5,
            number(max / 4.),
            cy + 5,
            number(max)
        )?;
    }
    svg.push_str("</g></svg>");
    Ok(svg.into_bytes())
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    let mut r = if op == "bubble-filter" && path.to_ascii_lowercase().ends_with(".zip") {
        let mut z = zip::ZipArchive::new(std::fs::File::open(path)?)?;
        if v["entry-count"].as_u64() != Some(z.len() as u64) {
            return Err("Ambiguous bubble ZIP".into());
        }
        let data = crate::local::archive_text(&mut z, "bubbles.tsv", &mut (64u64 << 20))?;
        let input: Box<dyn std::io::Read> = Box::new(std::io::Cursor::new(data));
        csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .from_reader(input)
    } else {
        tsv(path)?
    };
    let h = r.headers()?.clone();
    let col = |k: &str| -> Result<usize> {
        let key = field(v, k)?;
        crate::columns(&h, key)
    };
    let (label, x) = (col("label")?, col("value")?);
    let bubble = op != "barplot";
    let interactive = op == "bubble-filter" && v["interactive"] == true;
    let batch = op == "batch-bubble";
    let group = if batch { Some(col("group")?) } else { None };
    let axes = if bubble {
        Some((col("size")?, col("prob")?))
    } else {
        None
    };
    let mut groups: BTreeMap<String, Vec<Point>> = BTreeMap::new();
    for row in r.records() {
        let row = row?;
        let n = |i: usize| -> Result<f64> {
            let x: f64 = row[i].trim().parse()?;
            if !x.is_finite() {
                return Err("Expected a finite value".into());
            }
            Ok(x)
        };
        let (size, p) = if let Some((a, b)) = axes {
            (n(a)?, n(b)?)
        } else {
            (1., 1.)
        };
        let key = group.map(|i| row[i].trim()).unwrap_or("");
        if row[label].trim().is_empty()
            || size <= 0.
            || !(0.0..=1.).contains(&p)
            || (batch && key.is_empty())
        {
            return Err("Need labels, groups, positive counts and p in [0,1]".into());
        }
        if op == "bubble-filter"
            && !interactive
            && p > v["max-p"].as_f64().ok_or("Expected max-p")?
        {
            continue;
        }
        groups.entry(key.to_owned()).or_default().push(Point {
            label: row[label].to_owned(),
            x: n(x)?,
            n: size,
            p,
        });
    }
    if groups.is_empty() {
        return Err("Empty chart input".into());
    }
    if interactive {
        let rows: Vec<_> = groups[""]
            .iter()
            .map(|p| serde_json::json!([p.label, p.x, p.n, p.p]))
            .collect();
        let data = serde_json::json!({"rows":rows,"title":v["title"],"axis":v["value"],"max":v["max-p"],"min":v["min-count"],"rank":v["rank-by"],"limit":v["limit"]});
        let body = format!(
            r#"<div id="data" data-json="{}"></div>"#,
            esc(&data.to_string())
        );
        out.write_all(&crate::local::page(
            "气泡图筛选",
            &body,
            concat!(
                include_str!("local/explorer.js"),
                "\n",
                include_str!("local/bubbles.js")
            ),
        ))?;
        return Ok(());
    }
    if op == "bubble-filter" {
        for points in groups.values_mut() {
            points.retain(|p| p.n >= v["min-count"].as_f64().unwrap_or(0.));
            if points.is_empty() {
                return Err("No matching bubbles".into());
            }
            match field(v, "rank-by")? {
                "count" => points.sort_by(|a, b| b.n.total_cmp(&a.n)),
                "magnitude" => points.sort_by(|a, b| b.x.abs().total_cmp(&a.x.abs())),
                _ => points.sort_by(|a, b| a.p.total_cmp(&b.p)),
            }
            points.truncate(v["limit"].as_u64().ok_or("Missing limit")? as usize);
        }
    }
    let title = field(v, "title")?;
    let axis = field(v, "value")?;
    let mut files = Vec::new();
    let mut index = csv::WriterBuilder::new()
        .delimiter(b'\t')
        .from_writer(Vec::new());
    index.write_record(["group", "file", "rows"])?;
    let shared = (batch && v["shared-scale"] == true)
        .then(|| Scale::from_points(groups.values().flatten()))
        .transpose()?;
    for (i, (key, points)) in groups.into_iter().enumerate() {
        let heading = match (title, batch) {
            ("", true) => key.clone(),
            ("", false) => if bubble { "Enrichment" } else { "Bar plot" }.into(),
            (_, true) => format!("{title} · {key}"),
            _ => title.into(),
        };
        let bytes = render(&points, &heading, axis, bubble, shared)?;
        if !batch {
            out.write_all(&bytes)?;
            return Ok(());
        }
        let name = format!("plot-{:04}.svg", i + 1);
        index.write_record([key, name.clone(), points.len().to_string()])?;
        files.push((name, bytes));
    }
    files.push(("index.tsv".into(), index.into_inner()?));
    archive(files, out)
}
