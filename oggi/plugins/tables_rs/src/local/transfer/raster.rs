// Flatten rendered pages or render supported picture-only layouts.
mod layers;
// Never extract archive paths or follow external OOXML relationships.
use super::*;
use lopdf::{dictionary, Document, Object, Stream};
use quick_xml::{events::Event, Reader};
type Zip = zip::ZipArchive<File>;
type Attr = BTreeMap<String, String>;
const LIMIT: u64 = 100_000_000;
const UNSUPPORTED: &str =
    "Native rendering needs one full-slide opaque PNG or JPEG per page. Use image-pdf for other layouts";

fn visit(xml: &str, mut f: impl FnMut(&str, &Attr) -> Result<()>) -> Result<()> {
    walk(
        xml,
        |tag, a, opening| if opening { f(tag, a) } else { Ok(()) },
    )
}
fn walk(xml: &str, mut f: impl FnMut(&str, &Attr, bool) -> Result<()>) -> Result<()> {
    let mut r = Reader::from_str(xml);
    let mut depth = 0usize;
    let mut roots = 0;
    loop {
        let e = r.read_event()?;
        let start = matches!(e, Event::Start(_));
        match e {
            Event::Start(t) | Event::Empty(t) => {
                if depth == 0 {
                    roots += 1
                }
                if start {
                    depth += 1
                }
                if depth > 64 || roots > 1 {
                    return Err("Invalid slide XML structure".into());
                }
                let mut a = Attr::new();
                for item in t.attributes() {
                    let item = item?;
                    let k = std::str::from_utf8(item.key.as_ref())?;
                    a.insert(
                        k.to_string(),
                        item.decode_and_unescape_value(r.decoder())?.into_owned(),
                    );
                }
                if start && t.name().as_ref() == b"a:t" {
                    let text = r.read_text(t.name())?;
                    if text.contains('<') {
                        return Err("Unsupported nested slide text".into());
                    }
                    a.insert(
                        "#text".into(),
                        quick_xml::escape::unescape(&text)?.into_owned(),
                    );
                    f("a:t", &a, true)?;
                    f("a:t", &a, false)?;
                    depth -= 1;
                    continue;
                }
                f(std::str::from_utf8(t.name().as_ref())?, &a, true)?;
                if !start {
                    f(std::str::from_utf8(t.name().as_ref())?, &a, false)?;
                }
            }
            Event::End(t) => {
                depth = depth.checked_sub(1).ok_or("Invalid slide XML")?;
                f(std::str::from_utf8(t.name().as_ref())?, &Attr::new(), false)?;
            }
            Event::DocType(_) => return Err("DTD not supported".into()),
            Event::Eof => break,
            _ => {}
        }
    }
    if roots != 1 || depth != 0 {
        return Err("Incomplete slide XML".into());
    }
    Ok(())
}
fn attr<'a>(a: &'a Attr, key: &str) -> Result<&'a str> {
    a.get(key)
        .map(String::as_str)
        .ok_or_else(|| format!("Missing slide attribute {key}").into())
}
fn dims(a: &Attr) -> Result<(u64, u64)> {
    Ok((attr(a, "cx")?.parse()?, attr(a, "cy")?.parse()?))
}
fn links(
    z: &mut Zip,
    path: &str,
    kind: &str,
    budget: &mut u64,
) -> Result<BTreeMap<String, String>> {
    let mut map = BTreeMap::new();
    visit(&crate::local::archive_text(z, path, budget)?, |tag, a| {
        if tag == "Relationship" && attr(a, "Type")?.rsplit('/').next() == Some(kind) {
            let target = attr(a, "Target")?;
            if a.get("TargetMode").is_some_and(|x| x != "Internal")
                || map
                    .insert(attr(a, "Id")?.to_string(), target.to_string())
                    .is_some()
            {
                return Err("External or ambiguous slide relationship".into());
            }
        }
        Ok(())
    })?;
    Ok(map)
}
fn part<'a>(path: &'a str, prefix: &str, ext: &str) -> Result<&'a str> {
    let name = path.strip_prefix(prefix).ok_or(UNSUPPORTED)?;
    if !name.to_ascii_lowercase().ends_with(ext)
        || name.contains(['/', '\\', ':'])
        || name.contains("..")
    {
        return Err(UNSUPPORTED.into());
    }
    Ok(name)
}
fn picture(xml: &str, size: (u64, u64)) -> Result<String> {
    let mut found = BTreeSet::new();
    let mut id = String::new();
    visit(xml, |tag, a| {
        match tag {
            "p:sld" | "p:pic" | "a:blip" | "a:xfrm" | "a:off" | "a:ext" | "a:stretch"
            | "a:fillRect" | "a:prstGeom" | "p:blipFill" => {
                if !found.insert(tag.to_owned()) {
                    return Err(UNSUPPORTED.into());
                }
                match tag {
                    "p:sld" if a.get("show").is_some_and(|s| s != "1" && s != "true") => {
                        return Err(UNSUPPORTED.into())
                    }
                    "a:blip" => id = attr(a, "r:embed")?.to_owned(),
                    "a:xfrm" | "a:fillRect" if !a.is_empty() => return Err(UNSUPPORTED.into()),
                    "a:off" if attr(a, "x")? != "0" || attr(a, "y")? != "0" => {
                        return Err(UNSUPPORTED.into())
                    }
                    "a:ext" if dims(a)? != size => return Err(UNSUPPORTED.into()),
                    "a:prstGeom" if attr(a, "prst")? != "rect" => return Err(UNSUPPORTED.into()),
                    _ => {}
                }
            }
            "p:cNvPr" if a.get("hidden").is_some_and(|v| v != "0" && v != "false") => {
                return Err(UNSUPPORTED.into())
            }
            "p:cSld" | "p:spTree" | "p:nvGrpSpPr" | "p:cNvPr" | "p:cNvGrpSpPr" | "p:nvPr"
            | "p:grpSpPr" | "p:nvPicPr" | "p:cNvPicPr" | "a:picLocks" | "p:spPr" | "a:avLst"
            | "p:clrMapOvr" | "a:masterClrMapping" => {}
            _ => return Err(UNSUPPORTED.into()),
        }
        Ok(())
    })?;
    if found.len() != 10 || id.is_empty() {
        return Err(UNSUPPORTED.into());
    }
    Ok(id)
}
// Embedded media only. DrawingML determines placement and orientation.
fn media(z: &mut Zip, rels: &Attr, id: &str, alpha: bool) -> Result<(u32, u32, Vec<u8>)> {
    let path = rels.get(id).ok_or("Missing picture relationship")?;
    let ext = path
        .rsplit_once('.')
        .ok_or(UNSUPPORTED)?
        .1
        .to_ascii_lowercase();
    if !matches!(ext.as_str(), "png" | "jpg" | "jpeg") {
        return Err(UNSUPPORTED.into());
    }
    let name = part(path, "../media/", &format!(".{ext}"))?;
    let file = z.by_name(&format!("ppt/media/{name}"))?;
    if file.is_symlink() || file.size() > 64 << 20 {
        return Err("Invalid slide media".into());
    }
    let reader = file.take(64 << 20);
    if ext == "png" {
        return decode_pixels(reader, alpha);
    }
    use jpeg_decoder::{Decoder, PixelFormat};
    let mut decoder = Decoder::new(std::io::BufReader::new(reader));
    decoder.set_max_decoding_buffer_size(75_000_000);
    decoder.read_info()?;
    let info = decoder.info().ok_or("Missing JPEG header")?;
    let (w, h) = (u32::from(info.width), u32::from(info.height));
    let pixels = u64::from(w) * u64::from(h);
    if !(1..=25_000_000).contains(&pixels) {
        return Err("Unsupported JPEG dimensions".into());
    }
    let channels = match info.pixel_format {
        PixelFormat::L8 => 1,
        PixelFormat::RGB24 => 3,
        _ => return Err("Unsupported JPEG colour model. Use image-pdf".into()),
    };
    let bytes = decoder.decode()?;
    if bytes.len() != pixels as usize * channels {
        return Err("Invalid JPEG sample count".into());
    }
    if channels == 3 && !alpha {
        return Ok((w, h, bytes));
    }
    let mut output = Vec::with_capacity(pixels as usize * if alpha { 4 } else { 3 });
    for sample in bytes.chunks_exact(channels) {
        if channels == 1 {
            output.extend_from_slice(&[sample[0]; 3]);
        } else {
            output.extend_from_slice(sample);
        }
        if alpha {
            output.push(255);
        }
    }
    Ok((w, h, output))
}
fn decode(r: impl Read) -> Result<(u32, u32, Vec<u8>)> {
    decode_pixels(r, false)
}
fn decode_pixels(r: impl Read, alpha: bool) -> Result<(u32, u32, Vec<u8>)> {
    let mut dec = png::Decoder::new(r);
    dec.set_transformations(png::Transformations::normalize_to_color8());
    let mut reader = dec.read_info()?;
    let info = reader.info();
    if info.animation_control.is_some()
        || u64::from(info.width) * u64::from(info.height) > 25_000_000
    {
        return Err("Unsupported PNG dimensions or animation".into());
    }
    let mut buf = vec![0; reader.output_buffer_size()];
    let frame = reader.next_frame(&mut buf)?;
    reader.finish()?;
    let mut rgb = Vec::new();
    for c in buf[..frame.buffer_size()].chunks_exact(frame.color_type.samples()) {
        use png::ColorType::*;
        match frame.color_type {
            Rgb => rgb.extend_from_slice(c),
            Rgba if alpha || c[3] == 255 => rgb.extend_from_slice(&c[..3]),
            Grayscale => rgb.extend_from_slice(&[c[0]; 3]),
            GrayscaleAlpha if alpha || c[1] == 255 => rgb.extend_from_slice(&[c[0]; 3]),
            _ => return Err(UNSUPPORTED.into()),
        }
        if alpha {
            rgb.push(match frame.color_type {
                Rgba => c[3],
                GrayscaleAlpha => c[1],
                _ => 255,
            });
        }
    }
    Ok((frame.width, frame.height, rgb))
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
        if self.pixels > LIMIT || self.kids.len() >= 500 {
            return Err("Image PDF exceeds 500 pages or 100 million pixels".into());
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
    fn save(self, dir: &Path) -> Result<()> {
        self.write(File::create(dir.join("slides.pdf"))?)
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
fn dpi(v: &Value) -> Result<u64> {
    v["dpi"]
        .as_u64()
        .filter(|n| (36..=300).contains(n))
        .ok_or_else(|| "Invalid slide DPI".into())
}
pub(super) fn native(v: &Value, z: &mut Zip, dir: &Path, out: &mut impl Write) -> Result<()> {
    let mut budget = 32u64 << 20;
    let mut ids = Vec::new();
    let mut size = None;
    visit(
        &crate::local::archive_text(z, "ppt/presentation.xml", &mut budget)?,
        |tag, a| {
            if tag == "p:sldId" {
                ids.push(attr(a, "r:id")?.to_string())
            }
            if tag == "p:sldSz" && size.replace(dims(a)?).is_some() {
                return Err("Repeated slide size".into());
            }
            Ok(())
        },
    )?;
    let (cx, cy) = size.ok_or("Missing slide size")?;
    let scale = dpi(v)?;
    let px = |n: u64| -> Result<u32> {
        if !(1..=51_206_400).contains(&n) {
            return Err("Invalid slide size".into());
        }
        Ok(((n * scale + 457200) / 914400).max(1) as u32)
    };
    let (w, h) = (px(cx)?, px(cy)?);
    let pixels = u64::from(w) * u64::from(h);
    if ids.is_empty()
        || ids.len() > 500
        || ids.iter().collect::<BTreeSet<_>>().len() != ids.len()
        || pixels > 25_000_000
        || pixels * ids.len() as u64 > LIMIT
    {
        return Err("Invalid slide count or excessive pixel budget".into());
    }
    let slides = links(z, "ppt/_rels/presentation.xml.rels", "slide", &mut budget)?;
    let mut pdf = Pdf::new();
    let mut files = vec!["slides.pdf".to_string()];
    let mut layer_budget = layers::Budget {
        decoded: LIMIT * 2,
        painted: LIMIT * 4,
        fonts: Default::default(),
    };
    for (n, id) in ids.iter().enumerate() {
        let name = part(
            slides.get(id).ok_or("Missing slide relationship")?,
            "slides/",
            ".xml",
        )?;
        let xml = crate::local::archive_text(z, &format!("ppt/slides/{name}"), &mut budget)?;

        let rel_path = format!("ppt/slides/_rels/{name}.rels");
        let rels = if v["render"] == "layers" && z.index_for_name(&rel_path).is_none() {
            Attr::new()
        } else {
            links(z, &rel_path, "image", &mut budget)?
        };
        let rgb = if v["render"] == "layers" {
            layers::render(&xml, z, &rels, (cx, cy), (w, h), &mut layer_budget)?
        } else {
            let rid = picture(&xml, (cx, cy))?;
            let (sw, sh, src) = media(z, &rels, &rid, false)?;
            let mut rgb = Vec::with_capacity(pixels as usize * 3);
            for y in 0..u64::from(h) {
                let row = (2 * y + 1) * u64::from(sh) / (2 * u64::from(h)) * u64::from(sw);
                for x in 0..u64::from(w) {
                    let i = (row + (2 * x + 1) * u64::from(sw) / (2 * u64::from(w))) as usize * 3;
                    rgb.extend_from_slice(&src[i..i + 3]);
                }
            }
            rgb
        };
        let page = format!("page-{:03}.png", n + 1);
        let mut enc = png::Encoder::new(File::create(dir.join(&page))?, w, h);
        enc.set_color(png::ColorType::Rgb);
        let mut writer = enc.write_header()?;
        writer.write_image_data(&rgb)?;
        writer.finish()?;
        pdf.add(w, h, rgb, cx as f64 / 12700., cy as f64 / 12700.)?;
        files.push(page);
    }
    pdf.save(dir)?;
    pack(dir, &files, out)
}
pub(super) fn flatten(
    v: &Value,
    dir: &Path,
    files: Vec<String>,
    out: &mut impl Write,
) -> Result<()> {
    let scale = 72. / dpi(v)? as f64;
    let mut pdf = Pdf::new();
    let mut pages = BTreeMap::new();
    for file in &files {
        if file == "slides.pdf" {
            continue;
        }
        let n = file[5..file.len() - 4].parse::<usize>()?;
        if pages.insert(n, file).is_some() {
            return Err("Duplicate rendered page".into());
        }
    }
    let source = Document::load(dir.join("slides.pdf"))?;
    if source.get_pages().len() != pages.len() {
        return Err("Incomplete PDF rendering".into());
    }
    drop(source);
    for i in 1..=pages.len() {
        let file = pages.get(&i).ok_or("Missing rendered page")?;
        let (w, h, rgb) = decode(File::open(dir.join(file))?)?;
        pdf.add(w, h, rgb, w as f64 * scale, h as f64 * scale)?;
    }
    pdf.save(dir)?;
    pack(dir, &files, out)
}
