// Read-only ABIF and Phred QUAL quality report. Never export called bases or instrument metadata.
use super::*;
use std::io::{Seek, SeekFrom};

fn number(input: &[u8], i: usize) -> u32 {
    u32::from_be_bytes(input[i..i + 4].try_into().unwrap())
}
mod signals;
struct Report {
    scores: Vec<u8>,
    viewer: Option<signals::Viewer>,
}

struct Directory<'a> {
    data: &'a [u8],
    start: u64,
    length: u64,
}
impl Directory<'_> {
    fn shorts(&self, file: &mut File, name: &[u8; 4], index: u32) -> Result<Vec<i16>> {
        let mut fields = self
            .data
            .as_chunks::<28>()
            .0
            .iter()
            .filter(|t| &t[..4] == name && number(*t, 4) == index);
        let tag = fields
            .next()
            .ok_or("Missing ABIF peak positions or analyzed trace channels")?;
        let n = number(tag, 12) as usize;
        if fields.next().is_some()
            || tag[8..12] != [0, 4, 0, 2]
            || n == 0
            || n > 2_000_000
            || number(tag, 16) as usize != 2 * n
        {
            return Err("Invalid or duplicate ABIF trace tag".into());
        }
        let mut buf = vec![0; 2 * n];
        if n <= 2 {
            buf.copy_from_slice(&tag[20..20 + n * 2]);
        } else {
            let offset = u64::from(number(tag, 20));
            let end = offset + (n * 2) as u64;
            if offset < 34
                || end > self.length
                || (offset < self.start + self.data.len() as u64 && end > self.start)
            {
                return Err("Invalid ABIF trace offset".into());
            }
            file.seek(SeekFrom::Start(offset))?;
            file.read_exact(&mut buf)?;
        }
        Ok(buf
            .as_chunks::<2>()
            .0
            .iter()
            .copied()
            .map(i16::from_be_bytes)
            .collect())
    }
    fn peaks(&self, file: &mut File, revision: u32, n: usize) -> Result<Vec<i16>> {
        let peaks = self.shorts(file, b"PLOC", revision)?;
        if peaks.len() != n || peaks[0] < 0 || peaks.windows(2).any(|p| p[0] >= p[1]) {
            return Err("Invalid ABIF peak positions".into());
        }
        Ok(peaks)
    }
    fn viewer(&self, file: &mut File, revision: u32, scores: &[u8]) -> Result<signals::Viewer> {
        let peaks = self.peaks(file, revision, scores.len())?;
        let channels = (9..=12)
            .map(|i| self.shorts(file, b"DATA", i))
            .collect::<Result<Vec<_>>>()?;
        if channels
            .iter()
            .any(|c| c.len() != channels[0].len() || *peaks.last().unwrap() as usize >= c.len())
        {
            return Err("Inconsistent trace lengths or peak outside trace".into());
        }
        let rows = channels
            .iter()
            .enumerate()
            .map(|(i, v)| signals::Row::measure(i, v))
            .collect();
        let data = serde_json::to_string(&(scores, peaks, channels))?;
        Ok(signals::Viewer {
            rows,
            html: include_str!("traces.html")
                .replace("@DATA@", &data)
                .into_bytes(),
        })
    }
}

fn directory(file: &mut File) -> Result<(Vec<u8>, u64, u64)> {
    let mut head = [0; 34];
    file.read_exact(&mut head)?;
    if &head[..4] != b"ABIF" || &head[6..10] != b"tdir" || head[16..18] != 28u16.to_be_bytes() {
        return Err("Expected ABIF directory".into());
    }
    let count = number(&head, 18);
    let start = number(&head, 26) as u64;
    let length = file.metadata()?.len();
    if count == 0 || count > 65536 || start < 34 || start + 28 * u64::from(count) > length {
        return Err("Invalid ABIF directory limits".into());
    }
    file.seek(SeekFrom::Start(start))?;
    let mut directory = vec![0; 28 * count as usize];
    file.read_exact(&mut directory)?;
    Ok((directory, start, length))
}
impl Directory<'_> {
    fn scores(&self, file: &mut File, revision: u32) -> Result<Option<Vec<u8>>> {
        let Self {
            data: directory,
            start,
            length,
        } = *self;
        let mut calls = None;
        let mut scores = None;
        for tag in directory
            .as_chunks::<28>()
            .0
            .iter()
            .map(|a| a.as_slice())
            .filter(|t| number(t, 4) == revision)
        {
            let slot = match &tag[..4] {
                b"PCON" => &mut scores,
                b"PBAS" => &mut calls,
                _ => continue,
            };
            if slot.replace(tag).is_some() {
                return Err("Duplicate ABIF quality or call tag".into());
            }
            let n = number(tag, 12);
            let pos = u64::from(number(tag, 20));
            if tag[10..12] != 1u16.to_be_bytes()
                || !matches!(u16::from_be_bytes([tag[8], tag[9]]), 1 | 2)
                || n == 0
                || n > 1_000_000
                || number(tag, 16) != n
                || (n > 4
                    && (pos < 34
                        || pos + u64::from(n) > length
                        || (pos < start + directory.len() as u64 && pos + u64::from(n) > start)))
            {
                return Err("Invalid ABIF quality or call field".into());
            }
        }
        if calls.is_none() && scores.is_none() {
            return Ok(None);
        }
        let (Some(c), Some(q)) = (calls, scores) else {
            return Err("Incomplete ABIF quality and call pair".into());
        };
        let n = number(q, 12) as usize;
        if number(c, 12) as usize != n {
            return Err("ABIF call and quality counts differ".into());
        }
        let scores = if n <= 4 {
            q[20..20 + n].to_vec()
        } else {
            file.seek(SeekFrom::Start(number(q, 20) as u64))?;
            let mut data = vec![0; n];
            file.read_exact(&mut data)?;
            data
        };
        Ok(Some(scores))
    }
}

fn phred(file: impl Read) -> Result<Report> {
    // A batch row represents a single sample. Never join separate QUAL records.
    const MAX_BYTES: u64 = 8 * 1024 * 1024;
    let mut text = String::new();
    file.take(MAX_BYTES + 1).read_to_string(&mut text)?;
    if text.len() as u64 > MAX_BYTES {
        return Err("QUAL file exceeds 8 MiB".into());
    }
    parse_qual(&text)
}

fn parse_qual(text: &str) -> Result<Report> {
    let mut lines = text.trim_start_matches('\u{feff}').lines();
    if !lines
        .next()
        .and_then(|h| h.strip_prefix('>'))
        .is_some_and(|h| !h.trim().is_empty())
    {
        return Err("Expected a QUAL header".into());
    }
    let mut scores = Vec::new();
    for token in lines.flat_map(str::split_ascii_whitespace) {
        if token.starts_with('>') {
            return Err(
                "Expected one QUAL record per file (use --qual-batch for multi-record QUAL)".into(),
            );
        }
        if scores.len() == 1_000_000 {
            return Err("Too many QUAL positions".into());
        }
        if !token.bytes().all(|c| c.is_ascii_digit()) {
            return Err("Expected integer QUAL scores in 0..255".into());
        }
        scores.push(token.parse::<u8>().map_err(|_| "QUAL score exceeds 255")?);
    }
    if scores.is_empty() {
        return Err("Missing QUAL scores".into());
    }
    Ok(Report {
        scores,
        viewer: None,
    })
}

fn qualities(mut file: File, traces: bool, qual: bool) -> Result<Report> {
    if qual {
        if traces {
            return Err("QUAL has no trace channels".into());
        }
        return phred(file);
    }
    let (data, start, length) = directory(&mut file)?;
    let d = Directory {
        data: &data,
        start,
        length,
    };
    for revision in [2, 1] {
        let Some(scores) = d.scores(&mut file, revision)? else {
            continue;
        };
        let viewer = if traces {
            Some(d.viewer(&mut file, revision, &scores)?)
        } else {
            None
        };
        return Ok(Report { scores, viewer });
    }
    Err("No ABIF quality scores".into())
}

// Limit expanded seekable ABIF data as well as the outer ZIP directory.
// The same staged bytes are used for quality, traces and both revisions.
fn stage(input: impl Read, scratch: &std::path::Path, remaining: &mut u64) -> Result<()> {
    let limit = (*remaining).min(32 << 20);
    let mut file = File::create(scratch)?;
    let count = std::io::copy(&mut input.take(limit + 1), &mut file)?;
    if count > limit {
        return Err("Expanded quality input exceeds 32 MiB per file or 256 MiB total".into());
    }
    *remaining -= count;
    Ok(())
}
mod batch;
mod instrument;
mod revisions;
type Files = Vec<(String, Vec<u8>)>;
pub fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    let lower = path.to_ascii_lowercase();
    let qual = lower
        .strip_suffix(".gz")
        .unwrap_or(&lower)
        .ends_with(".qual");
    if v["instrument-qc"] == true && (qual || v["recheck-report"] == true) {
        return Err("Instrument QC requires original ABIF files or a mixed ZIP".into());
    }
    if v["qual-batch"] == true && !qual && !lower.ends_with(".zip") {
        return Err("--qual-batch requires .qual, .qual.gz or .zip".into());
    }
    if v["single-review"] == true {
        let plain = lower.strip_suffix(".gz").unwrap_or(&lower);
        if !(qual || plain.ends_with(".ab1") || plain.ends_with(".abi"))
            || v["qual-batch"] == true
            || v["recheck-report"] == true
            || (qual && (v["traces"] == true || v["compare-revisions"] == true))
        {
            return Err("Invalid --single-review source or incompatible options".into());
        }
        return batch::run(v, path, out);
    }
    if lower.ends_with(".zip") || v["qual-batch"] == true {
        return batch::run(v, path, out);
    }
    if qual && v["compare-revisions"] == true {
        return Err("QUAL has no revisions".into());
    }
    if qual {
        if v["traces"] == true {
            return Err("QUAL has no trace channels".into());
        }
        return archive(render(phred(crate::input(path)?)?, false)?, out);
    }
    let staged;
    let path = if lower.ends_with(".ab1.gz") || lower.ends_with(".abi.gz") {
        staged = std::path::Path::new(field(v, "scratch")?).join("single.ab1");
        stage(crate::input(path)?, &staged, &mut (32u64 << 20))?;
        staged.as_path()
    } else {
        std::path::Path::new(path)
    };
    let mut report = qualities(File::open(path)?, v["traces"] == true, false)?;
    let mut rows = Vec::new();
    signals::collect(&mut report, "S0001", &mut rows);
    let qc = if v["instrument-qc"] == true {
        Some(instrument::Entry::read(
            path,
            "S0001",
            &report.scores,
            "not_requested",
        )?)
    } else {
        None
    };
    let mut files = render(report, false)?;
    if let Some(row) = qc {
        instrument::export(&[row], &mut files, v)?;
    }
    if !rows.is_empty() {
        signals::export(&rows, false, &mut files)?;
    }
    if v["compare-revisions"] == true {
        let cutoff = u8::try_from(
            v["quality-cutoff"]
                .as_u64()
                .ok_or("Invalid quality cutoff")?,
        )?;
        let mut t = revisions::table()?;
        let result = revisions::compare(&mut File::open(path)?, cutoff)?;
        if let Some(detail) = result.record("S0001", &mut t)? {
            files.push(("revisions.tsv".into(), detail));
        }
        files.push(("revision-summary.tsv".into(), t.into_inner()?));
    }
    if v["review-details"] == true {
        crate::local::review::instruments(&mut files)?;
        crate::local::review::figures(&mut files, &[("quality.svg", "质量分布")])?;
    }
    archive(files, out)
}

fn render(Report { scores: q, viewer }: Report, batch: bool) -> Result<Files> {
    let n = q.len();
    let total = q.iter().map(|&x| u64::from(x)).sum::<u64>();
    let mean = total as f64 / n as f64;
    let mut summary = writer();
    summary.write_record([
        "positions",
        "mean_q",
        "min_q",
        "max_q",
        "q20_count",
        "q30_count",
    ])?;
    let above = |t| q.iter().filter(|&&x| x >= t).count();
    let peak = *q.iter().max().unwrap();
    summary.write_record([
        n.to_string(),
        format!("{mean:.6}"),
        q.iter().min().unwrap().to_string(),
        peak.to_string(),
        above(20).to_string(),
        above(30).to_string(),
    ])?;
    let mut table = writer();
    table.write_record(["position", "quality"])?;
    for (i, x) in q.iter().enumerate() {
        table.serialize((i + 1, x))?;
    }
    let mut fig = crate::analysis::svg("Sanger · quality by position", 1040, 420);
    let scale = peak.max(40).div_ceil(10) as usize * 10;
    for tick in (0..=scale).step_by(if scale > 100 { 20 } else { 10 }) {
        let y = 356. - 280. * tick as f64 / scale as f64;
        write!(
            fig,
            r##"<path d="M68 {y}H996" stroke="#d7e2e2"/><text x="56" y="{}" text-anchor="end">{tick}</text>"##,
            y + 4.
        )?;
    }
    let bin = n.div_ceil(928);
    let width = 928. / n.div_ceil(bin) as f64;
    for (i, block) in q.chunks(bin).enumerate() {
        let avg = block.iter().map(|&x| f64::from(x)).sum::<f64>() / block.len() as f64;
        let h = avg * 280. / scale as f64;
        let fill = if avg >= 30. {
            "#14736c"
        } else if avg >= 20. {
            "#537ba4"
        } else {
            "#be632c"
        };
        write!(
            fig,
            r#"<rect x="{}" y="{}" width="{width}" height="{h}" fill="{fill}"><title>{}–{} · Q {avg:.2}</title></rect>"#,
            68. + width * i as f64,
            356. - h,
            i * bin + 1,
            i * bin + block.len()
        )?;
    }
    write!(
        fig,
        r#"<text x="68" y="388">1</text><text x="532" y="388" text-anchor="middle">Mean Q {mean:.2} · up to {bin} positions per bar</text><text x="996" y="388" text-anchor="end">{n}</text>"#
    )?;
    let mut files = vec![
        ("summary.tsv".into(), summary.into_inner()?),
        ("quality.tsv".into(), table.into_inner()?),
        ("quality.svg".into(), crate::analysis::finish(fig)),
    ];
    if let Some(html) = viewer {
        files.push((
            "index.html".into(),
            String::from_utf8(html.html)?
                .replace(
                    "@CHANNELS@",
                    if batch {
                        "../channels.html"
                    } else {
                        "channels.html"
                    },
                )
                .into_bytes(),
        ));
    }
    Ok(files)
}
