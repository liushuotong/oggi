use super::{finish, svg, text, xml, Result};
use std::{
    collections::{HashMap, HashSet},
    fmt::Write,
};

#[derive(Default)]
struct Axis<'a> {
    offsets: HashMap<&'a str, u64>,
    segments: Vec<(&'a str, u64, u64)>,
    total: u64,
}
impl<'a> Axis<'a> {
    fn add(&mut self, name: &'a str, ends: &HashMap<&str, u64>) -> Result<()> {
        if !self.offsets.contains_key(name) {
            let size = *ends
                .get(name)
                .ok_or_else(|| format!("Missing chromosome {name}"))?;
            self.offsets.insert(name, self.total);
            self.segments.push((name, self.total, size));
            self.total = self
                .total
                .checked_add(size)
                .filter(|n| *n <= 1 << 52)
                .ok_or("Coordinate range too large")?;
        }
        Ok(())
    }
    fn draw(&self, s: &mut String, horizontal: bool) -> Result<()> {
        let mut last = -1000.;
        for &(name, offset, size) in &self.segments {
            let scale = if horizontal { 910. } else { 390. } / self.total as f64;
            let start = scale * offset as f64;
            let center = start + scale * size as f64 / 2.;
            let label = xml(name);
            let path = if horizontal {
                format!("M{} 80V470", 85. + start)
            } else {
                format!("M85 {}H995", 470. - start)
            };
            write!(
                s,
                r##"<path d="{path}" stroke="#c9d8de"><title>{label} · 0–{size}</title></path>"##
            )?;
            let short = if name.chars().count() > 8 {
                format!("{}…", name.chars().take(7).collect::<String>())
            } else {
                name.to_owned()
            };
            if center - last >= if horizontal { 84. } else { 18. } {
                let (x, y, align) = if horizontal {
                    (85. + center, 492., "middle")
                } else {
                    (77., 475. - center, "end")
                };
                write!(
                    s,
                    r#"<text x="{x}" y="{y}" text-anchor="{align}" font-size="11"><title>{label} · 0–{size}</title>{}</text>"#,
                    xml(&short)
                )?;
                last = center;
            }
        }
        Ok(())
    }
}

pub(crate) fn render(
    report: &str,
    bed: &str,
    id_second: bool,
    interactive: bool,
) -> Result<Vec<u8>> {
    let positions = text(bed)?;
    let mut genes = HashMap::new();
    let mut ends = HashMap::<&str, u64>::new();
    for (i, line) in positions.lines().enumerate() {
        if line.trim().is_empty() || line.starts_with('#') {
            continue;
        }
        let fields: Vec<_> = line.split('\t').collect();
        let [chr, b, c, d] = fields.as_slice() else {
            return Err(format!("Expected four columns at line {}", i + 1).into());
        };
        let (id, start, end) = if id_second {
            (
                b,
                c.parse::<u64>()?
                    .checked_sub(1)
                    .ok_or("Expected a positive 1-based start")?,
                d.parse::<u64>()?,
            )
        } else {
            (d, b.parse::<u64>()?, c.parse::<u64>()?)
        };
        if start >= end
            || chr.trim().is_empty()
            || id.trim().is_empty()
            || genes.insert(*id, (*chr, start, end)).is_some()
        {
            return Err(format!("Invalid interval or duplicate ID at line {}", i + 1).into());
        }
        ends.entry(chr)
            .and_modify(|v| *v = (*v).max(end))
            .or_insert(end);
    }
    let data = text(report)?;
    let (mut x, mut y) = (Axis::default(), Axis::default());
    let mut points = Vec::new();
    let mut block_count = 0;
    crate::local::imports::visit_blocks(&data, |id, pair, sign, rows| {
        let (left, right) = pair.split_once('&').ok_or("Missing chromosome pair")?;
        x.add(left, &ends)?;
        y.add(right, &ends)?;
        block_count += 1;
        let mut seen = HashSet::new();
        for line in rows {
            let (prefix, body) = line.split_once(':').ok_or("Missing anchor label")?;
            let (bid, index) = prefix.split_once('-').ok_or("Expected block-index")?;
            if bid.trim() != id || !seen.insert(index.trim().parse::<usize>()?) {
                return Err(format!("Repeated or mismatched anchor in block {id}").into());
            }
            let mut fields = body.split_whitespace();
            let mut read = |chr: &str| -> Result<_> {
                let gene = fields.next().ok_or("Incomplete anchor pair")?;
                let &(c, start, end) = genes
                    .get(gene)
                    .ok_or_else(|| format!("Missing position ID {gene}"))?;
                if c != chr {
                    return Err(format!("Chromosome mismatch for {gene}").into());
                }
                Ok((gene, (start + end) as f64 / 2.))
            };
            let (a, u) = read(left)?;
            let (b, v) = read(right)?;
            points.push((id, sign, left, right, a, b, u, v));
        }
        Ok(())
    })?;
    let mut s = svg(
        if id_second {
            "Collinearity · ID second (1-based)"
        } else {
            "Collinearity · BED4"
        },
        1040,
        560,
    );
    write!(
        s,
        r##"<text x="994" y="41" text-anchor="end">{block_count} blocks · {} anchors</text><rect x="85" y="80" width="910" height="390" fill="#f6fafb" stroke="#c9d8de"/>"##,
        points.len()
    )?;
    x.draw(&mut s, true)?;
    y.draw(&mut s, false)?;
    for (i, (id, sign, left, right, a, b, u, v)) in points.iter().enumerate() {
        let cx = 85. + 910. * ((x.offsets[left] as f64 + u) / x.total as f64);
        let cy = 470. - 390. * ((y.offsets[right] as f64 + v) / y.total as f64);
        let name = xml(&format!("{a} ↔ {b}"));
        let tag = if interactive {
            format!(r#" data-point="{i}" data-name="{name}""#)
        } else {
            String::new()
        };
        let color = if *sign == "plus" {
            "#007b78"
        } else {
            "#b45a31"
        };
        let detail = xml(&format!("Block {id} · {sign} · {left}:{u} ↔ {right}:{v}"));
        write!(
            s,
            r#"<circle{tag} cx="{cx}" cy="{cy}" r="3.5" fill="{color}" opacity=".85"><title>{name} · {detail}</title></circle>"#
        )?;
    }
    s.push_str(r##"<text x="85" y="535" fill="#007b78">● plus</text><text x="170" y="535" fill="#b45a31">● minus</text><text x="995" y="535" text-anchor="end">BED4 midpoint · axis spans use maximum annotated ends</text>"##);
    Ok(finish(s))
}
