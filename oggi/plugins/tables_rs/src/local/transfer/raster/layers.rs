// A bounded renderer for pictures and explicit solid shapes. Unhandled drawing elements are errors:
// silently dropping them would make the exported PDF look complete.
use super::*;
mod group;
pub(super) mod text;

mod geometry;
use geometry::Geometry;

fn color(a: &Attr) -> Result<[u8; 3]> {
    let hex = attr(a, "val")?;
    if hex.len() != 6 || !hex.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Err(ERR.into());
    }
    let n = u32::from_str_radix(hex, 16)?;
    Ok([(n >> 16) as u8, (n >> 8) as u8, n as u8])
}

#[derive(Default)]
struct Picture {
    id: String,
    shape: bool,
    text: text::Body,
    geometry: Geometry,
    preset: String,
    adjustments: std::collections::BTreeMap<String, f64>,
    fill: Option<[u8; 3]>,
    opacity: Option<u32>,
    groups: Vec<group::Map>,
    offset: (i64, i64),
    size: (u64, u64),
    crop: [u32; 4],
    flip: [bool; 2],
    rotation: i32,
    seen: BTreeSet<String>,
}

const ERR: &str = "Unsupported picture layer or background. Use image-pdf for complex slides";
fn flag(a: &Attr, k: &str) -> Result<bool> {
    match a.get(k).map(String::as_str) {
        None | Some("0" | "false") => Ok(false),
        Some("1" | "true") => Ok(true),
        _ => Err(ERR.into()),
    }
}
fn parse(xml: &str) -> Result<([u8; 3], Vec<Picture>)> {
    let mut layers = Vec::new();
    let mut bg = None;
    let mut has_bg = false;
    let mut pic = None;
    let mut groups: Vec<group::Group> = Vec::new();
    let mut stack: Vec<String> = vec![];
    walk(xml, |tag, a, opening| {
        if !opening {
            if stack.pop().as_deref() != Some(tag) {
                return Err(ERR.into());
            }
            if tag == "p:grpSp" {
                let g = groups.pop().ok_or(ERR)?;
                if g.map.is_none() || g.start == layers.len() {
                    return Err(ERR.into());
                }
            } else if tag == "p:grpSpPr" && pic.is_none() {
                if let Some(g) = groups.last_mut() {
                    g.finish()?;
                }
            }
            if matches!(tag, "p:pic" | "p:sp") {
                let mut p: Picture = pic.take().ok_or(ERR)?;
                let required: &[&str] = if p.shape {
                    if p.seen.contains("shape-none") {
                        if p.seen.contains("a:solidFill") || !p.text.has_text() {
                            return Err(ERR.into());
                        }
                        &["a:noFill"]
                    } else {
                        &["a:solidFill", "a:srgbClr", "a:noFill"]
                    }
                } else {
                    &["a:blip", "a:stretch", "a:fillRect", "p:blipFill"]
                };
                if ["a:xfrm", "a:off", "a:ext", "a:prstGeom", "p:spPr"]
                    .iter()
                    .chain(required)
                    .any(|k| !p.seen.contains(*k))
                {
                    return Err(ERR.into());
                }
                p.resolve()?;
                layers.push(p);
            }
            return Ok(());
        }
        let parent = stack.last().map(String::as_str).unwrap_or("");
        if tag == "p:cNvPr" && flag(a, "hidden")? {
            return Err(ERR.into());
        }
        if let Some(p) = pic.as_mut() {
            if stack.iter().any(|v| v == "p:txBody") {
                p.text.element(parent, tag, a)?;
                stack.push(tag.into());
                return Ok(());
            }
            let key = if parent == "p:spPr" && tag == "a:noFill" {
                "shape-none"
            } else {
                tag
            };
            if tag != "a:gd" && !p.seen.insert(key.into()) {
                return Err(ERR.into());
            }
            match (parent, tag) {
                ("p:sp", "p:nvSpPr" | "p:spPr" | "p:txBody")
                | ("p:nvSpPr", "p:cNvPr" | "p:cNvSpPr" | "p:nvPr")
                | ("p:cNvSpPr", "a:spLocks")
                | ("p:txBody", "a:bodyPr" | "a:lstStyle" | "a:p")
                | ("a:p", "a:pPr" | "a:endParaRPr")
                | ("a:pPr", "a:buNone")
                | ("p:spPr", "a:effectLst" | "a:ln")
                | ("a:ln", "a:noFill") => {}
                ("p:spPr", "a:solidFill" | "a:noFill") if p.shape => {}
                ("a:solidFill", "a:srgbClr") if p.shape => p.fill = Some(color(a)?),
                ("a:srgbClr", "a:alpha") if p.shape => {
                    let n = attr(a, "val")?.parse::<u32>()?;
                    if n > 100000 {
                        return Err(ERR.into());
                    }
                    p.opacity = Some(n);
                }
                ("p:pic", "p:nvPicPr" | "p:blipFill" | "p:spPr")
                | ("p:nvPicPr", "p:cNvPr" | "p:cNvPicPr" | "p:nvPr")
                | ("p:cNvPicPr", "a:picLocks")
                | ("a:prstGeom", "a:avLst")
                | ("p:blipFill", "a:stretch") => {}
                ("p:blipFill", "a:blip") if !a.contains_key("r:link") => {
                    p.id = attr(a, "r:embed")?.into()
                }
                ("p:blipFill", "a:srcRect") => {
                    for (i, k) in ["l", "t", "r", "b"].iter().enumerate() {
                        if let Some(s) = a.get(*k) {
                            p.crop[i] = s.parse()?;
                        }
                    }
                    if p.crop.iter().any(|&n| n > 100000)
                        || p.crop[0] + p.crop[2] >= 100000
                        || p.crop[1] + p.crop[3] >= 100000
                    {
                        return Err(ERR.into());
                    }
                }
                ("a:stretch", "a:fillRect") if a.is_empty() => {}
                ("p:spPr", "a:xfrm")
                    if a.keys().all(|k| k == "flipH" || k == "flipV" || k == "rot") =>
                {
                    if let Some(rot) = a.get("rot") {
                        p.rotation = rot.parse::<i32>()?.rem_euclid(21_600_000);
                    }
                    p.flip = [flag(a, "flipH")?, flag(a, "flipV")?];
                }
                ("a:xfrm", "a:off") => {
                    p.offset = (attr(a, "x")?.parse()?, attr(a, "y")?.parse()?);
                    if p.offset.0.unsigned_abs() > 51206400 || p.offset.1.unsigned_abs() > 51206400
                    {
                        return Err(ERR.into());
                    }
                }
                ("a:xfrm", "a:ext") => {
                    p.size = dims(a)?;
                    if ![p.size.0, p.size.1]
                        .iter()
                        .all(|n| (1..=51206400).contains(n))
                    {
                        return Err(ERR.into());
                    }
                }
                ("p:spPr", "a:prstGeom") => {
                    p.preset = attr(a, "prst")?.to_owned();
                }
                ("a:avLst", "a:gd") if p.shape && a.len() == 2 => {
                    let name = attr(a, "name")?;
                    let value = attr(a, "fmla")?
                        .strip_prefix("val ")
                        .ok_or(ERR)?
                        .parse::<i32>()?;
                    if !matches!(name, "adj" | "adj1" | "adj2")
                        || p.adjustments
                            .insert(name.to_owned(), f64::from(value) / 100000.)
                            .is_some()
                    {
                        return Err(ERR.into());
                    }
                }
                _ => return Err(ERR.into()),
            }
        } else if matches!(parent, "p:spTree" | "p:grpSp")
            && matches!(tag, "p:grpSp" | "p:pic" | "p:sp")
        {
            if layers.len() >= 256 || groups.last().is_some_and(|g| g.map.is_none()) {
                return Err(ERR.into());
            }
            if tag == "p:grpSp" {
                if groups.len() >= 16 {
                    return Err(ERR.into());
                }
                groups.push(group::Group::new(layers.len()))
            } else {
                pic = Some(Picture {
                    shape: tag == "p:sp",
                    groups: groups
                        .iter()
                        .map(|g| g.map.ok_or(ERR))
                        .collect::<std::result::Result<_, _>>()?,
                    ..Picture::default()
                });
            }
        } else if let Some(g) = groups.last_mut() {
            g.element(parent, tag, a)?;
        } else {
            match (parent, tag) {
                ("", "p:sld") if !a.contains_key("show") || flag(a, "show")? => {}
                ("p:sld", "p:cSld" | "p:clrMapOvr")
                | ("p:clrMapOvr", "a:masterClrMapping")
                | ("p:cSld", "p:spTree")
                | ("p:spTree", "p:nvGrpSpPr" | "p:grpSpPr")
                | ("p:nvGrpSpPr", "p:cNvPr" | "p:cNvGrpSpPr" | "p:nvPr") => {}
                ("p:cSld", "p:bg") if !has_bg => has_bg = true,
                ("p:bg", "p:bgPr") | ("p:bgPr", "a:solidFill" | "a:effectLst") => {}
                ("a:solidFill", "a:srgbClr") if bg.is_none() => {
                    bg = Some(color(a)?);
                }
                _ => return Err(ERR.into()),
            }
        }
        stack.push(tag.into());
        Ok(())
    })?;
    if layers.is_empty() || (has_bg && bg.is_none()) {
        return Err(ERR.into());
    }
    Ok((bg.unwrap_or([255; 3]), layers))
}

// Map destination pixel centres onto the uncropped source, clipping to
// the page without rescaling the visible portion of an off-page picture.
fn axis(
    dst: u32,
    page: u64,
    offset: i64,
    extent: u64,
    src: u32,
    crop: (u32, u32),
    flip: bool,
) -> Vec<(usize, usize)> {
    let scale = 2 * i128::from(dst);
    let length = scale * i128::from(extent);
    (0..dst)
        .filter_map(|x| {
            let pos = i128::from(2 * x + 1) * i128::from(page) - i128::from(offset) * scale;
            if pos < 0 || pos >= length {
                return None;
            }
            let span = 100000 - crop.0 - crop.1;
            let num = i128::from(crop.0) * length
                + i128::from(span) * if flip { length - pos } else { pos };
            let sx = (num * i128::from(src) / (100000 * length)).min(i128::from(src - 1));
            Some((x as usize, sx as usize))
        })
        .collect()
}

pub(super) struct Budget {
    pub decoded: u64,
    pub painted: u64,
    pub fonts: text::Fonts,
}
pub(super) fn render(
    xml: &str,
    z: &mut Zip,
    rels: &Attr,
    page: (u64, u64),
    output: (u32, u32),
    budget: &mut Budget,
) -> Result<Vec<u8>> {
    let (bg, layers) = parse(xml)?;
    let (w, h) = output;
    let mut rgb = bg.repeat(w as usize * h as usize);
    for layer in layers {
        if layer.shape {
            if let Some([r, g, b]) = layer.fill {
                let a = ((layer.opacity.unwrap_or(100000) * 255 + 50000) / 100000) as u8;
                rotate(
                    &layer,
                    page,
                    output,
                    (1, 1),
                    &[r, g, b, a],
                    &mut rgb,
                    budget,
                )?;
            }
            if layer.text.has_text() {
                text::paint(&layer, page, output, &mut rgb, budget)?;
            }
            continue;
        }
        let (sw, sh, src) = media(z, rels, &layer.id, true)?;
        budget.decoded = budget
            .decoded
            .checked_sub(u64::from(sw) * u64::from(sh))
            .ok_or("Excessive layer decoding")?;
        if layer.rotation != 0 || !layer.groups.is_empty() {
            rotate(&layer, page, output, (sw, sh), &src, &mut rgb, budget)?;
            continue;
        }
        let [l, t, r, b] = layer.crop;
        let xs = axis(
            w,
            page.0,
            layer.offset.0,
            layer.size.0,
            sw,
            (l, r),
            layer.flip[0],
        );
        let ys = axis(
            h,
            page.1,
            layer.offset.1,
            layer.size.1,
            sh,
            (t, b),
            layer.flip[1],
        );
        budget.painted = budget
            .painted
            .checked_sub(xs.len() as u64 * ys.len() as u64)
            .ok_or("Excessive layer overdraw")?;
        for (y, sy) in ys {
            for &(x, sx) in &xs {
                let i = (sy * sw as usize + sx) * 4;
                let j = (y * w as usize + x) * 3;
                blend(&mut rgb[j..j + 3], &src[i..i + 4]);
            }
        }
    }
    Ok(rgb)
}

fn blend(rgb: &mut [u8], src: &[u8]) {
    let a = u32::from(src[3]);
    for k in 0..3 {
        rgb[k] = ((u32::from(src[k]) * a + u32::from(rgb[k]) * (255 - a) + 127) / 255) as u8;
    }
}

// DrawingML angles are clockwise in 1/60000 degree units. Invert the
// rotation in physical page coordinates, then undo flips and cropping.
fn angle(rotation: i32) -> (f64, f64) {
    match rotation {
        0 => (0., 1.),
        5_400_000 => (1., 0.),
        10_800_000 => (0., -1.),
        16_200_000 => (-1., 0.),
        n => (f64::from(n) / 60000.).to_radians().sin_cos(),
    }
}
fn rotate(
    layer: &Picture,
    page: (u64, u64),
    output: (u32, u32),
    source: (u32, u32),
    src: &[u8],
    rgb: &mut [u8],
    budget: &mut Budget,
) -> Result<()> {
    let group::Frame {
        centre: [cx, cy],
        x: ax,
        y: ay,
        det,
    } = group::Frame::new(layer)?;
    let dx = page.0 as f64 / f64::from(output.0);
    let dy = page.1 as f64 / f64::from(output.1);
    let bounds = |centre: f64, span: f64, step: f64, limit: u32| {
        let lo = ((centre - span / 2.) / step).floor() as u32;
        let hi = ((centre + span / 2.) / step).ceil() as u32;
        lo.min(limit)..hi.min(limit)
    };
    let xs = bounds(cx, ax[0].abs() + ay[0].abs(), dx, output.0);
    let ys = bounds(cy, ax[1].abs() + ay[1].abs(), dy, output.1);
    budget.painted = budget
        .painted
        .checked_sub(xs.len() as u64 * ys.len() as u64 * if layer.shape { 16 } else { 1 })
        .ok_or("Excessive layer overdraw")?;
    let sample = |pos: f64, axis: usize, n: u32| {
        let u = if layer.flip[axis] { 1. - pos } else { pos };
        let left = layer.crop[axis];
        let span = 100000 - left - layer.crop[axis + 2];
        let coord = (f64::from(left) + u * f64::from(span)) * f64::from(n) / 100000.;
        // Stabilize exact pixel boundaries after the inverse transform.
        ((coord + 1e-9).floor() as u32).min(n - 1) as usize
    };
    for y in ys {
        let py = (f64::from(y) + 0.5) * dy - cy;
        for x in xs.clone() {
            let px = (f64::from(x) + 0.5) * dx - cx;
            let u = (ay[1] * px - ay[0] * py) / det + 0.5;
            let v = (-ax[1] * px + ax[0] * py) / det + 0.5;
            if layer.shape {
                // Antialias in output space, including nonuniform group scales.
                let mut hits = 0u32;
                for sy in [-0.375, -0.125, 0.125, 0.375] {
                    for sx in [-0.375, -0.125, 0.125, 0.375] {
                        let x = u + (ay[1] * dx * sx - ay[0] * dy * sy) / det;
                        let y = v + (ax[0] * dy * sy - ax[1] * dx * sx) / det;
                        hits += u32::from(layer.contains(x, y));
                    }
                }
                if hits != 0 {
                    let alpha = (hits * u32::from(src[3]) + 8) / 16;
                    let j = 3 * (y as usize * output.0 as usize + x as usize);
                    blend(&mut rgb[j..j + 3], &[src[0], src[1], src[2], alpha as u8]);
                }
                continue;
            }
            if !(0.0..1.0).contains(&u) || !(0.0..1.0).contains(&v) {
                continue;
            }
            let i = 4 * (sample(v, 1, source.1) * source.0 as usize + sample(u, 0, source.0));
            let j = 3 * (y as usize * output.0 as usize + x as usize);
            blend(&mut rgb[j..j + 3], &src[i..i + 4]);
        }
    }
    Ok(())
}
