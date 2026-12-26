use crate::{table_transpose::read, Result};
use ab_glyph::FontArc;
use ab_glyph::{point, Font, ScaleFont};
use csv::StringRecord;
use lopdf::{dictionary, Document, Object, Stream};
use std::collections::{BTreeMap, HashSet};

use std::io::Write;

struct Canvas {
    w: usize,
    h: usize,
    svg: Vec<u8>,
    rgb: Vec<u8>,
    fonts: Fonts,
}
impl Canvas {
    fn rect(&mut self, x: usize, y: usize, w: usize, h: usize, color: [u8; 3]) -> Result<()> {
        if self.rgb.is_empty() {
            let [r, g, b] = color;
            writeln!(
                self.svg,
                r##"<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#{r:02x}{g:02x}{b:02x}"/>"##
            )?;
        } else {
            for j in y..y + h {
                let a = (j * self.w + x) * 3;
                for p in self.rgb[a..a + w * 3].as_chunks_mut::<3>().0 {
                    p.copy_from_slice(&color)
                }
            }
        }
        Ok(())
    }
    fn label(&mut self, x: usize, y: usize, s: &str) -> Result<()> {
        if self.rgb.is_empty() {
            writeln!(
                self.svg,
                r#"<text x="{x}" y="{y}" font-family="sans-serif" font-size="14">{}</text>"#,
                xml(s)
            )?;
        } else {
            let mut pos = x as f32;
            for c in s.chars() {
                let f = self.fonts.get(!c.is_ascii(), false)?;
                let scaled = f.as_scaled(16.);
                let id = scaled.glyph_id(c);
                if id.0 == 0 {
                    return Err("Missing font glyph; choose SVG output".into());
                }
                if let Some(shape) =
                    f.outline_glyph(id.with_scale_and_position(16., point(pos, y as f32)))
                {
                    let bb = shape.px_bounds();
                    shape.draw(|dx, dy, a| {
                        let col = bb.min.x as i32 + dx as i32;
                        let row = bb.min.y as i32 + dy as i32;
                        if (0..self.w as i32).contains(&col) && (0..self.h as i32).contains(&row) {
                            let idx = (row as usize * self.w + col as usize) * 3;
                            self.rgb[idx..idx + 3].fill((255. * (1. - a)) as u8);
                        }
                    });
                }
                pos += scaled.h_advance(id);
            }
        }
        Ok(())
    }
}
pub fn run(data: &str, fmt: &str, title: &str) -> Result<Vec<u8>> {
    let rows = read(data)?;
    if rows.len() < 2 || rows[0].len() < 2 {
        return Err("Expected a labeled matrix".into());
    }
    for keys in [
        rows[0].iter().skip(1).collect::<Vec<_>>(),
        rows.iter().skip(1).map(|r| &r[0]).collect(),
    ] {
        let mut seen = HashSet::new();
        if keys.iter().any(|k| k.trim().is_empty() || !seen.insert(*k)) {
            return Err("Expected unique nonempty labels".into());
        }
    }
    let mut out = Vec::new();
    render(&rows, fmt, title, &mut out)?;
    Ok(out)
}
fn render(rows: &[StringRecord], fmt: &str, title: &str, out: &mut impl Write) -> Result<()> {
    let width = |s: &str| {
        s.chars()
            .map(|c| if c.is_ascii() { 15 } else { 19 })
            .sum::<usize>()
    };
    let left = rows[1..]
        .iter()
        .map(|r| width(&r[0]))
        .max()
        .unwrap_or_default()
        + 28;
    let step = rows[0]
        .iter()
        .skip(1)
        .map(width)
        .max()
        .unwrap_or_default()
        .max(36)
        + 14;
    let w = (left + step * (rows[0].len() - 1) + 18)
        .max(520)
        .max(width(title) + 30);
    let h = 100 + 32 * (rows.len() - 1) + 54;
    if w > 16384 || h > 16384 || w * h > 24_000_000 {
        return Err("Heatmap exceeds 24 million pixels or 16384 per side".into());
    }
    if rows
        .iter()
        .flat_map(|r| r.iter())
        .chain([title])
        .any(|s| s.chars().any(char::is_control))
    {
        return Err("Control characters in matrix".into());
    }
    let mut cells = Vec::new();
    let (mut lo, mut hi) = (f64::INFINITY, f64::NEG_INFINITY);
    for s in rows[1..].iter().flat_map(|r| r.iter().skip(1)) {
        if matches!(s.trim(), "" | "NA") {
            cells.push(None);
            continue;
        }
        let n = s.trim().parse::<f64>()?;
        if !n.is_finite() {
            return Err("Expected finite matrix values".into());
        }
        lo = lo.min(n);
        hi = hi.max(n);
        cells.push(Some(n))
    }
    if !lo.is_finite() || !(hi - lo).is_finite() {
        return Err("No finite heatmap range".into());
    }
    let mut canvas = Canvas {
        w,
        h,
        rgb: if fmt == "svg" {
            vec![]
        } else {
            vec![255; w * h * 3]
        },
        svg: vec![],
        fonts: Fonts::default(),
    };
    if fmt == "svg" {
        writeln!(
            canvas.svg,
            r#"<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">"#
        )?;
        canvas.rect(0, 0, w, h, [255; 3])?;
    }
    canvas.label(
        14,
        26,
        if title.is_empty() {
            "Matrix heatmap"
        } else {
            title
        },
    )?;
    let ramp = |t: f64| {
        let end = if t < 0.5 {
            [31., 94., 151.]
        } else {
            [182., 49., 46.]
        };
        end.map(|x| (247. + (x - 247.) * (2. * t - 1.).abs()) as u8)
    };
    for (j, s) in rows[0].iter().skip(1).enumerate() {
        canvas.label(left + j * step + 3, 84, s)?
    }
    for (i, row) in rows[1..].iter().enumerate() {
        canvas.label(12, 121 + i * 32, &row[0])?;
        for j in 0..row.len() - 1 {
            let color = cells[i * (row.len() - 1) + j].map_or([173, 181, 185], |x| {
                ramp(if lo == hi { 0.5 } else { (x - lo) / (hi - lo) })
            });
            canvas.rect(left + j * step, 100 + i * 32, step - 2, 30, color)?;
        }
    }
    for i in 0..128 {
        canvas.rect(
            16 + i * 2,
            h - 40,
            2,
            10,
            ramp(if hi == lo { 0.5 } else { i as f64 / 127. }),
        )?
    }
    canvas.label(16, h - 10, &format!("{lo:.4e}"))?;
    canvas.label(166, h - 10, &format!("{hi:.4e}"))?;
    canvas.rect(320, h - 40, 18, 18, [173, 181, 185])?;
    canvas.label(350, h - 26, "NA")?;
    match fmt {
        "svg" => {
            canvas.svg.extend(b"</svg>");
            out.write_all(&canvas.svg)?
        }
        "png" => {
            let mut enc = png::Encoder::new(out, w as u32, h as u32);
            enc.set_color(png::ColorType::Rgb);
            enc.set_depth(png::BitDepth::Eight);
            enc.write_header()?.write_image_data(&canvas.rgb)?;
        }
        "pdf" => {
            let mut pdf = Pdf::new();
            pdf.add(
                w as u32,
                h as u32,
                canvas.rgb,
                w as f64 * 0.75,
                h as f64 * 0.75,
            )?;
            pdf.write(out)?;
        }
        _ => return Err("Choose SVG, PNG or PDF".into()),
    }
    Ok(())
}
fn xml(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}
#[derive(Default)]
struct Fonts(BTreeMap<(bool, bool), FontArc>);
impl Fonts {
    fn get(&mut self, cjk: bool, bold: bool) -> Result<&FontArc> {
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
                    .ok_or("Missing local sans-serif font. Choose SVG")?;
                Ok(e.insert(font))
            }
        }
    }
}
struct Pdf {
    doc: Document,
    pages: lopdf::ObjectId,
    kids: Vec<Object>,
    pixels: u64,
}
impl Pdf {
    fn new() -> Self {
        let mut doc = Document::with_version("1.5");
        let pages = doc.new_object_id();
        Self {
            doc,
            pages,
            kids: vec![],
            pixels: 0,
        }
    }
    fn add(&mut self, w: u32, h: u32, rgb: Vec<u8>, width: f64, height: f64) -> Result<()> {
        self.pixels += u64::from(w) * u64::from(h);
        if self.pixels > 24_000_000 || self.kids.len() >= 500 {
            return Err("Image PDF exceeds 500 pages or 24 million pixels".into());
        }
        let mut stream = Stream::new(
            dictionary! {"Type"=>"XObject","Subtype"=>"Image","Width"=>w,"Height"=>h,"ColorSpace"=>"DeviceRGB","BitsPerComponent"=>8},
            rgb,
        );
        stream.compress()?;
        let image = self.doc.add_object(stream);
        let content = self.doc.add_object(Stream::new(
            dictionary! {},
            format!("q {width:.6} 0 0 {height:.6} 0 0 cm /Im0 Do Q").into_bytes(),
        ));
        let page=self.doc.add_object(dictionary!{"Type"=>"Page","Parent"=>self.pages,"MediaBox"=>vec![0.into(),0.into(),width.into(),height.into()],"Resources"=>dictionary!{"XObject"=>dictionary!{"Im0"=>image}},"Contents"=>content});
        self.kids.push(page.into());
        Ok(())
    }
    fn write(mut self, mut output: impl Write) -> Result<()> {
        let count = self.kids.len() as i64;
        self.doc.objects.insert(
            self.pages,
            dictionary! {"Type"=>"Pages","Kids"=>self.kids,"Count"=>count}.into(),
        );
        let root = self
            .doc
            .add_object(dictionary! {"Type"=>"Catalog","Pages"=>self.pages});
        self.doc.trailer.set("Root", root);
        self.doc.save_to(&mut output)?;
        Ok(())
    }
}
#[test]
fn escapes_title_and_rejects_duplicate_labels() {
    let svg = run("id\tx\na\t1\n", "svg", "a & <b>").unwrap();
    assert!(String::from_utf8(svg)
        .unwrap()
        .contains("a &amp; &lt;b&gt;"));
    assert!(run("id\tx\tx\na\t1\t2", "svg", "").is_err());
}
