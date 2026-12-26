use super::*;
use crate::analysis::{finish, num, svg};
#[derive(Default)]
struct Track {
    parts: BTreeMap<String, (u64, u64, usize)>,
    total: u64,
}
impl Track {
    fn push(&mut self, id: String, len: u64) -> Result<()> {
        if len == 0 || self.parts.contains_key(&id) {
            return Err("Layout needs distinct IDs and positive lengths per track".into());
        }
        self.parts.insert(id, (self.total, len, self.parts.len()));
        self.total = self
            .total
            .checked_add(len)
            .filter(|v| *v <= 1 << 52)
            .ok_or("Track too long")?;
        Ok(())
    }
    fn interval(&self, id: &str, a: u64, b: u64, scale: f64) -> Result<(f64, f64)> {
        let &(offset, len, i) = self
            .parts
            .get(id)
            .ok_or_else(|| format!("Missing layout ID: {id}"))?;
        if a.min(b) == 0 || a.max(b) > len {
            return Err(format!("Interval outside {id}").into());
        }
        let pos = |x| 120. + (offset + x) as f64 * scale + i as f64 * 10.;
        // Coordinates are one-based inclusive; preserve direction at the edges.
        Ok(if a <= b {
            (pos(a - 1), pos(b))
        } else {
            (pos(a), pos(b - 1))
        })
    }
}
pub(super) fn records(data: &str) -> impl Iterator<Item = (usize, Vec<&str>)> {
    data.lines().enumerate().filter_map(move |(i, line)| {
        let line = line.trim();
        if line.is_empty()
            || line.starts_with('#')
            || line.starts_with("[S1]")
            || line.starts_with("====")
            || line == "NUCMER"
        {
            return None;
        }
        let f: Vec<_> = line.split_whitespace().filter(|x| *x != "|").collect();
        if i == 0 && f.len() == 2 && data.lines().nth(1).is_some_and(|x| x.trim() == "NUCMER") {
            return None;
        }
        Some((i, f))
    })
}
fn infer(path: &str, k: usize, tracks: &mut [Track; 3]) -> Result<()> {
    let data = text(path)?;
    for (i, f) in records(&data) {
        if f.len() != 13 {
            return Err(format!("Auto layout requires 13 columns at line {}", i + 1).into());
        }
        for (idx, id, len) in [(0, f[11], f[7]), (k, f[12], f[8])] {
            let len = len.parse::<u64>()?;
            let axis = &mut tracks[idx];
            if let Some(&(_, known, _)) = axis.parts.get(id) {
                if known != len {
                    return Err(format!("Conflicting length for {id}").into());
                }
            } else {
                axis.push(id.to_owned(), len)?;
            }
        }
    }
    Ok(())
}
fn links(s: &mut String, path: &str, tracks: &[Track; 3], k: usize, scale: f64) -> Result<usize> {
    let mut count = 0;
    let (y, z) = if k == 1 { (317., 111.) } else { (333., 539.) };
    let mid = (y + z) / 2.;
    let data = text(path)?;
    for (i, f) in records(&data) {
        if !matches!(f.len(), 9 | 11 | 13) {
            return Err(
                format!("Expected 9, 11 or 13 coordinate columns at line {}", i + 1).into(),
            );
        }
        let (a, b, c, d) = (
            f[0].parse::<u64>()?,
            f[1].parse::<u64>()?,
            f[2].parse::<u64>()?,
            f[3].parse::<u64>()?,
        );
        let (left, right) = (f[f.len() - 2], f[f.len() - 1]);
        let pct = num(f[6])?;
        if !(0.0..=100.).contains(&pct)
            || f[4].parse::<u64>()? != a.abs_diff(b).saturating_add(1)
            || f[5].parse::<u64>()? != c.abs_diff(d).saturating_add(1)
        {
            return Err(format!("Invalid span or identity at line {}", i + 1).into());
        }
        let (x1, x2) = tracks[0].interval(left, a, b, scale)?;
        let (x3, x4) = tracks[k].interval(right, c, d, scale)?;
        let (direction, color) = if (a > b) == (c > d) {
            ("forward", "#07827a")
        } else {
            ("reverse", "#ca5e36")
        };
        let caption = xml(&format!(
            "ref {left}:{a}–{b} ↔ q{k} {right}:{c}–{d} · {direction} · {pct}%"
        ));
        write!(
            s,
            r#"<path data-track="q{k}" data-ref="{}" data-query="{}" data-dir="{direction}" data-pct="{pct}" data-loc="{a},{b},{c},{d}" d="M{x1} {y}H{x2}C{x2} {mid} {x4} {mid} {x4} {z}H{x3}C{x3} {mid} {x1} {mid} {x1} {y}Z" fill="{color}" fill-opacity=".48"><title>{caption}</title></path>"#,
            xml(left),
            xml(right)
        )?;
        count += 1;
    }
    if count == 0 {
        return Err("No coordinate blocks".into());
    }
    Ok(count)
}
pub(super) fn render(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let mut tracks: [Track; 3] = Default::default();
    let second = field(v, "second")?;
    let marks = field(v, "marks")?;
    let n = if second.is_empty() { 2 } else { 3 };
    let names = ["ref", "q1", "q2"];
    let track = |id: &str| {
        names[..n]
            .iter()
            .position(|&x| x == id)
            .ok_or("Expected ref, q1 and optionally q2")
    };
    if v["auto-layout"] == true {
        infer(path, 1, &mut tracks)?;
        if n == 3 {
            infer(second, 2, &mut tracks)?;
        }
    } else {
        for row in rows(field(v, "layout")?, &["track", "id", "length"])? {
            tracks[track(&row[0])?].push(row[1].clone(), row[2].parse()?)?;
        }
    }
    let mut scale = 140.0_f64;
    for t in &tracks[..n] {
        if t.parts.is_empty() || t.parts.len() > 80 {
            return Err("Each active track needs 1..80 layout records".into());
        }
        scale = scale.min((1000. - 10. * (t.parts.len() - 1) as f64) / t.total as f64);
    }
    let mut s = svg("Block comparison", 1180, if n == 2 { 430 } else { 650 });
    let mut count = links(&mut s, path, &tracks, 1, scale)?;
    if n == 3 {
        count += links(&mut s, second, &tracks, 2, scale)?;
    }
    let ys = [325, 103, 547];
    for (k, t) in tracks[..n].iter().enumerate() {
        let y = ys[k];
        write!(
            s,
            r#"<text x="32" y="{}" font-size="16" font-weight="bold">{}</text>"#,
            y + 5,
            names[k]
        )?;
        for (id, &(_, len, _)) in &t.parts {
            let (x, end) = t.interval(id, 1, len, scale)?;
            let w = end - x;
            let label = xml(id);
            write!(
                s,
                r##"<rect x="{x}" y="{}" width="{w}" height="16" rx="3" fill="#244659"><title>{label} · {len}</title></rect>"##,
                y - 8
            )?;
            if w >= id.chars().count() as f64 * 12. + 6. {
                write!(
                    s,
                    r#"<text x="{}" y="{}" text-anchor="middle">{label}</text>"#,
                    (x + end) / 2.,
                    if k == 1 { y - 17 } else { y + 27 }
                )?;
            }
        }
    }
    if !marks.is_empty() {
        for row in rows(marks, &["track", "id", "start", "end", "label"])? {
            let k = track(&row[0])?;
            let (a, b) = (row[2].parse::<u64>()?, row[3].parse::<u64>()?);
            if a > b || row[4].is_empty() {
                return Err("Invalid mark label or range".into());
            }
            let (x, end) = tracks[k].interval(&row[1], a, b, scale)?;
            write!(
                s,
                r##"<rect class="mark" x="{x}" y="{}" width="{}" height="16" fill="#efb94c"><title>{} · {}:{a}–{b}</title></rect>"##,
                ys[k] - 8,
                end - x,
                xml(&row[4]),
                xml(&row[1])
            )?;
        }
    }
    let foot = if n == 2 { 398 } else { 620 };
    let unit = 10f64.powf((140. / scale).log10().floor()).max(1.);
    let bar = unit * scale;
    write!(
        s,
        r##"<g transform="translate(0,{foot})"><text x="120" fill="#087d78">● Forward</text><text x="240" fill="#bc5431">● Reverse</text><text x="365" fill="#916100">● Marks</text><text x="500" id="count">{count} blocks</text><path stroke="#244659" stroke-width="2" d="M850 -5h{bar}"/><text x="{}">{unit} bp</text></g>"##,
        862. + bar
    )?;
    let plot = finish(s);
    if v["interactive"] == true {
        let body = format!(
            r#"<div id="controls"></div><div id="chart">{}</div><p id="detail" aria-live="polite">点击区块查看端点与方向，悬停金色区间查看标注。</p>"#,
            std::str::from_utf8(&plot)?
        );
        out.write_all(&page("区块连线图", &body, include_str!("ribbons.js")))?;
    } else {
        out.write_all(&plot)?;
    }
    Ok(())
}
