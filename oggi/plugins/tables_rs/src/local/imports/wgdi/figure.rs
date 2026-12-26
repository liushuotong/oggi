// WGDI ksfigure uses consecutive unnamed amplitude, center, width triples.
// Evaluate the sum directly so plotting the fill never modifies the parameters.
use super::*;
mod components;
const STEP: f64 = 0.0005;
struct Line {
    name: String,
    color: String,
    style: String,
    stroke: f64,
    components: Vec<[f64; 3]>,
}
fn dash(style: &str) -> Result<&'static str> {
    Ok(match style {
        "-" | "solid" => "none",
        "--" | "dashed" => "9 5",
        "-." | "dashdot" => "9 4 2 4",
        ":" | "dotted" => "2 4",
        _ => return Err("Unsupported line style".into()),
    })
}
fn color(raw: &str) -> Result<String> {
    let s = match raw {
        "r" => "red",
        "b" => "blue",
        "g" => "green",
        "c" => "cyan",
        "m" => "magenta",
        "y" => "yellow",
        "k" => "black",
        "w" => "white",
        x if x.starts_with('#')
            && matches!(x.len(), 4 | 7)
            && x[1..].bytes().all(|b| b.is_ascii_hexdigit()) =>
        {
            x
        }
        x if matches!(
            x,
            "red"
                | "blue"
                | "green"
                | "cyan"
                | "magenta"
                | "yellow"
                | "black"
                | "white"
                | "orange"
                | "purple"
                | "gray"
                | "grey"
                | "pink"
                | "brown"
                | "navy"
                | "teal"
                | "gold"
                | "darkgreen"
                | "steelblue"
                | "tomato"
                | "crimson"
                | "olive"
                | "coral"
                | "salmon"
                | "darkorange"
        ) =>
        {
            x
        }
        _ => return Err("Use a supported color name or #RGB / #RRGGBB".into()),
    };
    Ok(s.into())
}
fn read(v: &Value, path: &str, key: &str, lines: &mut Vec<Line>) -> Result<()> {
    let mut data = String::new();
    let limit = 2u64 << 20;
    if path.to_ascii_lowercase().ends_with(".zip") {
        let mut z = zip::ZipArchive::new(File::open(path)?)?;
        if z.len() > 32 || v[format!("entries-{key}")].as_u64() != Some(z.len() as u64) {
            return Err("Invalid fit ZIP directory".into());
        }
        // A fit report can contain both files. Preserve the strict status
        // check and the original series names for these reports.
        let name = if z.file_names().any(|f| f == "fit-summary.tsv") {
            "fit-summary.tsv"
        } else {
            "ksfit.csv"
        };
        data = crate::local::archive_text(&mut z, name, &mut { limit })?;
    } else {
        crate::input(path)?
            .take(limit + 1)
            .read_to_string(&mut data)?;
        if data.len() as u64 > limit {
            return Err("Fit table exceeds 2 MiB".into());
        }
    }
    let summary = data.lines().next().is_some_and(|s| s.contains('\t'));
    let mut r = csv::ReaderBuilder::new()
        .trim(csv::Trim::All)
        .delimiter(if summary { b'\t' } else { b',' })
        .from_reader(data.as_bytes());
    let h = r.headers()?.clone();
    let col = |k: &str| -> Result<usize> {
        if h.iter().filter(|x| *x == k).count() != 1 {
            return Err(format!("Expected one {k} column").into());
        }
        h.iter()
            .position(|x| x == k)
            .ok_or_else(|| format!("Missing {k}").into())
    };
    let mut triples = Vec::new();
    let mut style = None;
    let (name, status) = if summary {
        triples.push([col("amplitude")?, col("center")?, col("width")?]);
        for j in 2..=6 {
            let keys = ["amplitude", "center", "width"].map(|k| format!("{k}_{j}"));
            if keys.iter().any(|k| h.iter().any(|x| x == k)) {
                if triples.len() != j - 1 {
                    return Err("Nonconsecutive fit parameters".into());
                }
                triples.push([col(&keys[0])?, col(&keys[1])?, col(&keys[2])?]);
            }
        }
        (col("series")?, Some(col("status")?))
    } else {
        let indices: Vec<_> = h
            .iter()
            .enumerate()
            .skip(1)
            .filter(|(_, k)| k.is_empty() || k.starts_with("Unnamed:"))
            .map(|(i, _)| i)
            .collect();
        if indices.is_empty() || indices.len() > 96 || indices.len() % 3 != 0 {
            return Err("Use 1–32 unnamed ksfit parameter triples".into());
        }
        triples.extend_from_slice(indices.as_chunks::<3>().0);
        style = Some([col("color")?, col("linestyle")?, col("linewidth")?]);
        (0, None)
    };
    let before = lines.len();
    for record in r.records() {
        let row = record?;
        if lines.len() >= 24 {
            return Err("At most 24 curves".into());
        }
        if status.is_some_and(|i| &row[i] != "ok") {
            return Err("Expected a successful Gaussian fit".into());
        }
        let label = &row[name];
        if label.is_empty()
            || label.chars().count() > 80
            || label.chars().any(char::is_control)
            || label.starts_with(['=', '+', '-', '@'])
        {
            return Err("Invalid curve label".into());
        }
        let (paint, pattern, stroke) = if let Some([c, s, w]) = style {
            dash(&row[s])?;
            (color(&row[c])?, row[s].to_string(), num(&row[w])?)
        } else {
            let palette = [
                "#087e87", "#c64934", "#6553a5", "#b37b1e", "#4169ae", "#558338",
            ];
            (palette[lines.len() % palette.len()].into(), "-".into(), 2.5)
        };
        if !(0. < stroke && stroke <= 20.) {
            return Err("Line width outside (0,20]".into());
        }
        let mut components = Vec::new();
        for &[a, c, w] in &triples {
            if [a, c, w].iter().all(|&i| row[i].is_empty()) {
                if summary {
                    return Err("Missing fit component".into());
                }
                continue;
            }
            let values = [num(&row[a])?, num(&row[c])?, num(&row[w])?];
            if values[0] < 0. || values[2] <= 0. {
                return Err("Negative amplitude or nonpositive width".into());
            }
            components.push(values);
        }
        if components.is_empty() {
            return Err("Missing Gaussian parameters".into());
        }
        let mut name = label.to_owned();
        let mut i = 2;
        while name == "ks" || lines.iter().any(|l| l.name == name) {
            name = format!("{label} ({i})");
            i += 1;
        }
        lines.push(Line {
            name,
            color: paint,
            style: pattern,
            stroke,
            components,
        });
    }
    if lines.len() == before {
        return Err("Empty fit table".into());
    }
    Ok(())
}
pub(in crate::local::imports) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let lo = v["peak-start"].as_f64().ok_or("Missing start")?;
    let hi = v["peak-end"].as_f64().ok_or("Missing end")?;
    if !(0. <= lo && lo < hi && hi <= 1e6 && hi - lo <= 50.) {
        return Err("Invalid overlay interval".into());
    }
    let mut lines = Vec::new();
    read(v, path, "a", &mut lines)?;
    let other = field(v, "other")?;
    if !other.is_empty() {
        read(v, other, "b", &mut lines)?
    }
    let grid: Vec<_> = (0..100001)
        .map(|i| lo + i as f64 * STEP)
        .take_while(|&x| x < hi)
        .collect();
    let max_terms = lines.iter().map(|l| l.components.len()).max().unwrap();
    let mut csv = csv::Writer::from_writer(Vec::new());
    let mut header = vec!["name", "color", "linestyle", "linewidth"];
    header.resize(4 + 3 * max_terms, "");
    csv.write_record(header)?;
    let mut table = writer();
    table.write_record(std::iter::once("ks").chain(lines.iter().map(|l| l.name.as_str())))?;
    let mut curves = Vec::new();
    let mut peak = 0f64;
    for line in &lines {
        let mut row = vec![
            line.name.clone(),
            line.color.clone(),
            line.style.clone(),
            line.stroke.to_string(),
        ];
        row.extend(line.components.iter().flatten().map(ToString::to_string));
        row.resize(4 + 3 * max_terms, String::new());
        csv.write_record(row)?;
        let mut curve = Vec::with_capacity(grid.len());
        for &x in &grid {
            let y = line
                .components
                .iter()
                .map(|[a, c, w]| a * (-((x - c) / w).powi(2)).exp())
                .sum::<f64>();
            if !y.is_finite() {
                return Err("Non-finite overlay".into());
            }
            peak = peak.max(y);
            curve.push(y);
        }
        curves.push(curve);
    }
    for (i, x) in grid.iter().enumerate() {
        table.write_record(
            std::iter::once(x.to_string()).chain(curves.iter().map(|c| c[i].to_string())),
        )?;
    }
    let title = field(v, "figure-title")?.trim();
    let mut fig = svg(
        if title.is_empty() {
            "Ks distributions"
        } else {
            title
        },
        1200,
        620.max(100 + lines.len() * 27),
    );
    let shadow = v["no-shadow"] != true;
    let px = |x: f64| 105. + 780. * ((x - lo) / (hi - lo));
    let py = |y: f64| 535. - 420. * if peak > 0. { y / peak } else { 0. };
    write!(
        fig,
        r#"<text x="44" y="70">{} curves · {} grid points · step 0.0005</text><text x="105" y="99">Density</text><text x="495" y="593" text-anchor="middle">Ks</text>"#,
        lines.len(),
        grid.len()
    )?;
    for i in 0..=5 {
        let t = i as f64 / 5.;
        let y = 535. - 420. * t;
        write!(
            fig,
            r##"<path d="M105 {y}h780" stroke="#dde7ec"/><text x="95" y="{}" text-anchor="end">{:.3e}</text><text x="{}" y="560" text-anchor="middle">{:.5}</text>"##,
            y + 4.,
            t * peak,
            105. + 780. * t,
            lo + (hi - lo) * t
        )?;
    }
    for (j, (line, curve)) in lines.iter().zip(&curves).enumerate() {
        let (paint, stroke, pattern) = (&line.color, line.stroke, dash(&line.style)?);
        let mut d = String::new();
        for (i, (&x, &y)) in grid.iter().zip(curve).enumerate() {
            write!(
                d,
                "{}{:.3},{:.3}",
                if i == 0 { "M" } else { " " },
                px(x),
                py(y)
            )?;
        }
        write!(
            fig,
            r#"<path id="curve{j}" d="{d}" fill="none" stroke="{paint}" stroke-width="{stroke}" stroke-dasharray="{pattern}"/>"#
        )?;
        if shadow {
            write!(
                fig,
                r#"<path d="{d}V535H105Z" fill="{paint}" fill-opacity=".14"/>"#
            )?
        }
        let y = 110 + j * 27;
        let text = xml(&line.name);
        let display = if line.name.chars().count() > 16 {
            format!("{}…", xml(&line.name.chars().take(15).collect::<String>()))
        } else {
            text.clone()
        };
        write!(
            fig,
            r#"<path d="M910 {y}h35" stroke="{paint}" stroke-width="{stroke}" stroke-dasharray="{pattern}"/><text x="955" y="{}"><title>{text}</title>{display}</text>"#,
            y + 4
        )?;
    }
    let (components, html) = components::report(&lines, lo, hi, title, shadow)?;
    archive(
        vec![
            ("index.html".into(), html),
            ("components.tsv".into(), components),
            ("ksfit.csv".into(), csv.into_inner()?),
            ("curves.tsv".into(), table.into_inner()?),
            ("ks-figure.svg".into(), finish(fig)),
        ],
        out,
    )
}
