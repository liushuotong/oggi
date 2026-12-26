// Render explicit, horizontal DrawingML text runs without executing any
// application or opening paths supplied by the presentation.
use super::*;
use ab_glyph::{point, Font, FontArc, ScaleFont};

const UNSUP: &str = "Unsupported slide text or layout. Use image-pdf";
#[derive(Default)]
struct Run {
    text: Option<String>,
    size: Option<u32>,
    bold: bool,
    ink: Option<[u8; 3]>,
}
#[derive(Default)]
struct Line {
    align: String,
    runs: Vec<Run>,
}
#[derive(Default)]
pub(super) struct Body {
    body: Option<Attr>,
    lines: Vec<Line>,
    chars: usize,
}
impl Body {
    pub(super) fn has_text(&self) -> bool {
        self.lines.iter().any(|l| !l.runs.is_empty())
    }
    pub(super) fn element(&mut self, parent: &str, tag: &str, a: &Attr) -> Result<()> {
        match (parent, tag) {
            ("p:txBody", "a:bodyPr") if self.body.is_none() => self.body = Some(a.clone()),
            ("p:txBody", "a:lstStyle")
            | ("a:bodyPr", "a:noAutofit")
            | ("a:p", "a:endParaRPr")
            | ("a:pPr", "a:buNone") => {}
            ("p:txBody", "a:p") if self.lines.len() < 256 => self.lines.push(Line::default()),
            ("a:p", "a:pPr") => {
                if a.keys().any(|k| k != "algn") {
                    return Err(UNSUP.into());
                }
                let line = self.lines.last_mut().ok_or(UNSUP)?;
                line.align = a.get("algn").cloned().unwrap_or_default();
            }
            ("a:p", "a:r") => {
                let line = self.lines.last_mut().ok_or(UNSUP)?;
                if line.runs.len() >= 512 {
                    return Err(UNSUP.into());
                }
                line.runs.push(Run::default());
            }
            _ => {
                let run = self
                    .lines
                    .last_mut()
                    .and_then(|l| l.runs.last_mut())
                    .ok_or(UNSUP)?;
                match (parent, tag) {
                    ("a:r", "a:rPr") if run.size.is_none() => {
                        if a.keys().any(|k| {
                            !matches!(
                                k.as_str(),
                                "sz" | "b" | "lang" | "altLang" | "dirty" | "smtClean"
                            )
                        }) {
                            return Err(UNSUP.into());
                        }
                        let size = attr(a, "sz")?.parse()?;
                        if !(100..=40000).contains(&size) {
                            return Err(UNSUP.into());
                        }
                        run.size = Some(size);
                        run.bold = flag(a, "b")?;
                    }
                    ("a:rPr", "a:solidFill") => {}
                    ("a:solidFill", "a:srgbClr") if run.ink.is_none() => run.ink = Some(color(a)?),
                    ("a:rPr", "a:latin" | "a:ea")
                        if matches!(
                            attr(a, "typeface")?,
                            "Arial"
                                | "Liberation Sans"
                                | "STHeiti"
                                | "Heiti SC"
                                | "Noto Sans CJK SC"
                        ) => {}
                    ("a:r", "a:t") if run.text.is_none() => {
                        let s = a.get("#text").cloned().unwrap_or_default();
                        self.chars += s.chars().count();
                        if self.chars>8192 || s.chars().any(|c|!matches!(c,' '..='~'|'\u{a0}'..='\u{024f}'|'\u{2000}'..='\u{206f}'|'\u{3000}'..='\u{303f}'|'\u{3400}'..='\u{9fff}'|'\u{ff01}'..='\u{ff60}')||c.is_control()){return Err(UNSUP.into())}
                        run.text = Some(s)
                    }
                    _ => return Err(UNSUP.into()),
                }
            }
        }
        Ok(())
    }
}
#[derive(Default)]
pub(in crate::local::transfer::raster) struct Fonts(BTreeMap<(bool, bool), FontArc>);
impl Fonts {
    pub(in crate::local::transfer::raster) fn get(
        &mut self,
        cjk: bool,
        bold: bool,
    ) -> Result<&FontArc> {
        let entry = self.0.entry((cjk, bold));
        use std::collections::btree_map::Entry;
        match entry {
            Entry::Occupied(e) => Ok(e.into_mut()),
            Entry::Vacant(e) => {
                let choices: &[&str] = match (cjk, bold) {
                    (false, false) => &[
                        "/System/Library/Fonts/Supplemental/Arial.ttf",
                        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                        r"C:\Windows\Fonts\arial.ttf",
                    ],
                    (false, true) => &[
                        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                        r"C:\Windows\Fonts\arialbd.ttf",
                    ],
                    (true, false) => &[
                        "/System/Library/Fonts/STHeiti Light.ttc",
                        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                        r"C:\Windows\Fonts\msyh.ttc",
                    ],
                    (true, true) => &[
                        "/System/Library/Fonts/STHeiti Medium.ttc",
                        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                        r"C:\Windows\Fonts\msyhbd.ttc",
                    ],
                };
                let font = choices
                    .iter()
                    .find_map(|p| {
                        // TTC index zero is traditional Chinese for STHeiti
                        // and Japanese for Noto. Use the simplified face.
                        let index = if p.contains("STHeiti") {
                            1
                        } else if p.contains("NotoSansCJK") {
                            2
                        } else {
                            0
                        };
                        ab_glyph::FontVec::try_from_vec_and_index(std::fs::read(p).ok()?, index)
                            .ok()
                            .map(FontArc::from)
                    })
                    .ok_or("Missing local sans-serif font. Use image-pdf")?;
                Ok(e.insert(font))
            }
        }
    }
}
pub(super) fn paint(
    p: &Picture,
    page: (u64, u64),
    output: (u32, u32),
    rgb: &mut [u8],
    budget: &mut Budget,
) -> Result<()> {
    if p.rotation != 0
        || !p.groups.is_empty()
        || p.flip != [false, false]
        || !matches!(p.preset.as_str(), "rect" | "roundRect" | "flowChartProcess")
    {
        return Err(UNSUP.into());
    }
    let body = p.text.body.as_ref().ok_or(UNSUP)?;
    if body.keys().any(|k| {
        !matches!(
            k.as_str(),
            "lIns" | "rIns" | "tIns" | "bIns" | "anchor" | "wrap" | "rtlCol"
        )
    }) || flag(body, "rtlCol")?
    {
        return Err(UNSUP.into());
    }
    let margin = |key: &str, default: u32| -> Result<f32> {
        Ok(body
            .get(key)
            .map(|v| v.parse::<u32>())
            .transpose()?
            .unwrap_or(default) as f32)
    };
    let sx = output.0 as f32 / page.0 as f32;
    let sy = output.1 as f32 / page.1 as f32;
    let left = margin("lIns", 91440)?;
    let top = margin("tIns", 45720)?;
    let x0 = (p.offset.0 as f32 + left) * sx;
    let y0 = (p.offset.1 as f32 + top) * sy;
    let w = (p.size.0 as f32 - left - margin("rIns", 91440)?) * sx;
    let h = (p.size.1 as f32 - top - margin("bIns", 45720)?) * sy;
    let mut glyphs = Vec::new();
    let mut height = 0f32;
    for line in &p.text.lines {
        let start = glyphs.len();
        let (mut pen, mut up, mut down) = (0f32, 0f32, 0f32);
        for run in &line.runs {
            let em = run.size.ok_or(UNSUP)? as f32 * 127. * sy;
            let ink = run.ink.ok_or(UNSUP)?;
            for ch in run.text.as_ref().ok_or(UNSUP)?.chars() {
                let f = budget.fonts.get(ch >= '\u{3000}', run.bold)?;
                let scale = em * f.height_unscaled() / f.units_per_em().ok_or(UNSUP)?;
                if !(0.1..=2048.).contains(&scale) {
                    return Err(UNSUP.into());
                }
                let scaled = f.as_scaled(scale);
                let id = f.glyph_id(ch);
                if id.0 == 0 {
                    return Err("Missing slide glyph. Use image-pdf".into());
                }
                up = up.max(scaled.ascent());
                down = down.max(-scaled.descent() + scaled.line_gap().max(0.));
                glyphs.push((
                    f.clone(),
                    id.with_scale_and_position(scale, point(pen, 0.)),
                    ink,
                ));
                pen += scaled.h_advance(id);
            }
        }
        if pen > w + 0.01 || start == glyphs.len() {
            return Err("Text needs wrapping or blank lines. Use image-pdf".into());
        }
        let shift = match line.align.as_str() {
            "" | "l" => 0.,
            "ctr" => (w - pen) / 2.,
            "r" => w - pen,
            _ => return Err(UNSUP.into()),
        };
        for (_, g, _) in &mut glyphs[start..] {
            g.position += point(x0 + shift, height + up);
        }
        height += up + down;
    }
    if height > h + 0.01 {
        return Err("Slide text exceeds box height. Use image-pdf".into());
    }
    let y = y0
        + match body.get("anchor").map(String::as_str) {
            None | Some("t") => 0.,
            Some("ctr") => (h - height) / 2.,
            Some("b") => h - height,
            _ => return Err(UNSUP.into()),
        };
    for (font, mut glyph, [r, g, b]) in glyphs {
        glyph.position.y += y;
        if let Some(outline) = font.outline_glyph(glyph) {
            let bounds = outline.px_bounds();
            budget.painted = budget
                .painted
                .checked_sub(1 + bounds.width() as u64 * bounds.height() as u64)
                .ok_or("Excessive slide text")?;
            outline.draw(|dx, dy, a| {
                let col = bounds.min.x as i32 + dx as i32;
                let row = bounds.min.y as i32 + dy as i32;
                if (0..output.0 as i32).contains(&col) && (0..output.1 as i32).contains(&row) {
                    let i = (row as usize * output.0 as usize + col as usize) * 3;
                    blend(&mut rgb[i..i + 3], &[r, g, b, (a * 255.).round() as u8]);
                }
            });
        }
    }
    Ok(())
}
