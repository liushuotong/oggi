// Only lengths and identifiers enter the report. A FASTA record has no implied
// neighbours. Its component number is an independent display index.
use super::*;
use std::io::{BufRead, BufReader};

fn add(
    points: &mut Vec<(String, Option<u64>, usize)>,
    ids: &mut BTreeSet<String>,
    id: &str,
) -> Result<()> {
    if id.is_empty()
        || id.len() > 256
        || !id.bytes().all(|c| c.is_ascii_graphic())
        || !ids.insert(id.to_owned())
    {
        return Err("Expected unique printable record IDs (1–256 bytes)".into());
    }
    if points.len() >= 5000 {
        return Err("Maximum 5000 records".into());
    }
    points.push((id.into(), Some(0), points.len() + 1));
    Ok(())
}
pub(super) fn read(path: &str, index: bool, comparing: Option<&str>) -> Result<Graph> {
    let mut reader = BufReader::new(crate::input(path)?).take((128 << 20) + 1);
    let mut points = Vec::new();
    let mut ids = BTreeSet::new();
    let mut buf = Vec::new();
    let mut last_end = 0u64;
    loop {
        buf.clear();
        if reader.read_until(b'\n', &mut buf)? == 0 {
            break;
        }
        if reader.limit() == 0 {
            return Err("Length input exceeds 128 MiB".into());
        }
        let line = std::str::from_utf8(&buf)?.trim_end_matches(['\n', '\r']);
        if line.is_empty() {
            continue;
        }
        if index {
            let mut fields = line.split('\t');
            let id = fields.next().ok_or("Missing FAI ID")?;
            let mut number = || -> Result<u64> {
                let s = fields.next().ok_or("Expected five FASTA index columns")?;
                if !s.bytes().all(|c| c.is_ascii_digit()) {
                    return Err("Non-numeric FAI field".into());
                }
                Ok(s.parse()?)
            };
            let (len, offset, bases, width) = (number()?, number()?, number()?, number()?);
            if fields.next().is_some()
                || len == 0
                || len > u32::MAX as u64
                || offset <= last_end
                || bases == 0
                || bases > len
                || width < bases
                || width - bases > 2
                || (len > bases && width == bases)
            {
                return Err("Invalid five-column FASTA index".into());
            }
            last_end = offset
                .checked_add(len + (len - 1) / bases * (width - bases))
                .ok_or("FAI offset overflow")?;
            add(&mut points, &mut ids, id)?;
            points.last_mut().unwrap().1 = Some(len);
        } else if let Some(header) = line.trim_start_matches('\u{feff}').strip_prefix('>') {
            let id = header
                .split_ascii_whitespace()
                .next()
                .ok_or("Missing FASTA ID")?;
            add(&mut points, &mut ids, id)?;
        } else {
            let row = points
                .last_mut()
                .ok_or("Expected FASTA header before data")?;
            if !line.bytes().all(|c| c.is_ascii_alphabetic()) {
                return Err("Expected ungapped FASTA letters".into());
            }
            *row.1.as_mut().unwrap() += line.len() as u64;
        }
    }
    if points.is_empty() || points.iter().any(|p| p.1 == Some(0)) {
        return Err("Empty FASTA input or record".into());
    }
    let source = if index { "fai" } else { "fasta" };
    let total: u64 = points.iter().filter_map(|p| p.1).sum();
    let mut order: Vec<_> = (0..points.len()).collect();
    order.sort_by_key(|&i| std::cmp::Reverse(points[i].1));
    let mut summary = writer();
    summary.write_record([
        "source", "records", "total_bp", "min_bp", "max_bp", "n50", "l50", "n90", "l90",
    ])?;
    let mut segments = writer();
    segments.write_record(["id", "length_bp", "degree", "component"])?;
    for (id, len, i) in &points {
        segments.serialize((id, len, 0, i))?;
    }
    let mut ranked = writer();
    ranked.write_record(["rank", "id", "length_bp", "cumulative_bp", "input_order"])?;
    let mut n50 = None;
    let mut n90 = None;
    let mut cumulative = 0;
    let mut rows = vec![];
    for (pos, &i) in order.iter().enumerate() {
        let (id, len, num) = &points[i];
        let len = len.unwrap();
        cumulative += len;
        if 2 * cumulative >= total {
            n50.get_or_insert((len, pos + 1));
        }
        if 10 * cumulative >= 9 * total {
            n90.get_or_insert((len, pos + 1));
        }
        ranked.serialize((pos + 1, id, len, cumulative, num))?;
        rows.push((i, id, len, cumulative));
    }
    let (n50, l50) = n50.unwrap();
    let (n90, l90) = n90.unwrap();
    summary.serialize((
        source,
        points.len(),
        total,
        rows.last().unwrap().2,
        rows[0].2,
        n50,
        l50,
        n90,
        l90,
    ))?;
    let json =
        serde_json::to_string(&(source, rows, total, n50, l50, n90, l90))?.replace('<', "\\u003c");
    let link = comparing
        .map(|p| format!(r#"<a href="{p}">双图比较 →</a>"#))
        .unwrap_or_default();
    let html = include_str!("lengths.html")
        .replace("@LINK@", &link)
        .replace("@DATA@", &json);
    Ok(Graph {
        source,
        points,
        files: vec![
            ("index.html".into(), html.into_bytes()),
            ("segments.tsv".into(), segments.into_inner()?),
            ("lengths.tsv".into(), ranked.into_inner()?),
            ("length-summary.tsv".into(), summary.into_inner()?),
        ],
    })
}
