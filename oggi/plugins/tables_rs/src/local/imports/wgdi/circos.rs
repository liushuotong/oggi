// Render a supplied correspondence table, without inferring new links.
use super::*;
use std::f64::consts::{PI, TAU};
use std::io::Read;

fn point(angle: f64, r: f64) -> (f64, f64) {
    (450. + r * angle.cos(), 478. - r * angle.sin())
}
fn safe(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 256
        && !s.trim_start().starts_with(['=', '-', '+', '@'])
        && !s
            .chars()
            .any(|c| c.is_control() || matches!(c, '\u{ffff}' | '\u{fffe}'))
}
fn bounded(path: &str) -> Result<String> {
    let mut data = String::new();
    crate::input(path)?
        .take((32 << 20) + 1)
        .read_to_string(&mut data)?;
    if data.len() > 32 << 20 {
        return Err("Circos input exceeds 32 MiB".into());
    }
    if data.starts_with('\u{feff}') {
        data.remove(0);
    }
    Ok(data)
}
struct Matrix {
    rows: Vec<csv::StringRecord>,
    refs: BTreeSet<String>,
}
fn read_matrix(path: &str, genes: &BTreeMap<&str, Gene<'_>>) -> Result<Matrix> {
    let data = bounded(path)?;
    let mut reader = csv::ReaderBuilder::new()
        .has_headers(false)
        .from_reader(data.as_bytes());
    let mut rows = Vec::new();
    let mut refs = BTreeSet::new();
    for rec in reader.records() {
        let rec = rec?;
        if !(2..=13).contains(&rec.len()) || (rows.len() + 1) * (rec.len() - 1) > 100000 {
            return Err("Expected 1–12 rings and at most 100000 cells".into());
        }
        let id = rec[0].trim();
        if !safe(id) || !genes.contains_key(id) || !refs.insert(id.to_owned()) {
            return Err("Unknown or repeated circos reference ID".into());
        }
        rows.push(rec);
    }
    if rows.is_empty() {
        return Err("Empty alignment matrix".into());
    }
    Ok(Matrix { rows, refs })
}
pub(in crate::local::imports) fn circos(
    v: &Value,
    lens: &Lens,
    gff: &str,
    out: &mut impl Write,
) -> Result<()> {
    let end = v["position"] == "end";
    let genes = genes(gff, lens, end)?;
    let gap = v["circle-gap"]
        .as_f64()
        .filter(|x| *x > 0. && *x <= 1.)
        .ok_or("Invalid circle gap")?;
    let available = TAU - (lens.len() as f64 + 1.5) * gap;
    if lens.len() > 48 || available <= 0. {
        return Err("Expected at most 48 chromosomes and enough space between gaps".into());
    }
    let mut axes: Vec<_> = lens
        .iter()
        .map(|(name, &(bp, n, i))| (i, name.as_str(), if end { bp } else { n }))
        .collect();
    axes.sort_unstable();
    let total = axes
        .iter()
        .try_fold(0u64, |sum, r| sum.checked_add(r.2))
        .ok_or("Circos length overflow")?;
    if total == 0 {
        return Err("No positive lengths".into());
    }
    let angle = available / total as f64;
    let mut stop = 0.2 * gap;
    let mut sectors = BTreeMap::new();
    let mut axis = writer();
    axis.write_record(["chromosome", "length", "start_rad", "end_rad", "color"])?;
    for &(i, name, len) in &axes {
        if !safe(name) || len == 0 {
            return Err("Invalid chromosome label or empty sector".into());
        }
        let start = stop + gap;
        stop = start + len as f64 * angle;
        let color = if i < 12 {
            retention::COLORS[i].to_owned()
        } else {
            format!("hsl({},55%,42%)", (i * 137) % 360)
        };
        axis.serialize((name, len, start, stop, &color))?;
        sectors.insert(name, (start, stop, color));
    }
    let mut regions: BTreeMap<String, BTreeMap<u64, (u64, String)>> = BTreeMap::new();
    if let Some(file) = v["circle-regions"].as_str().filter(|s| !s.is_empty()) {
        for (i, line) in bounded(file)?.lines().enumerate() {
            if line.trim().is_empty() {
                continue;
            }
            let f: Vec<_> = line.split('\t').collect();
            if !(4..=5).contains(&f.len()) || i >= 50000 {
                return Err("Expected up to 50000 link regions with 4 or 5 columns".into());
            }
            let (_, n, _) = lens.get(f[0]).ok_or("Unknown link chromosome")?;
            let (lo, hi) = (f[1].parse::<u64>()?, f[2].parse::<u64>()?);
            let ranges = regions.entry(f[0].to_string()).or_default();
            if lo == 0
                || hi < lo
                || hi > *n
                || ranges
                    .range(..=hi)
                    .next_back()
                    .is_some_and(|(_, r)| r.0 >= lo)
            {
                return Err("Invalid or overlapping inclusive link regions".into());
            }
            ranges.insert(lo, (hi, bands::color(f[3])?.to_string()));
        }
        if regions.is_empty() {
            return Err("Empty link regions".into());
        }
    }
    let load = |key: &str| {
        v[key]
            .as_str()
            .filter(|p| !p.is_empty())
            .map(|path| read_matrix(path, &genes))
            .transpose()
    };
    let tracks = load("alignment")?;
    let independent = load("circle-links")?;
    if independent.is_some() && regions.is_empty() {
        return Err("Separate links require regions".into());
    }
    if tracks.is_none() && independent.is_none() {
        return Err("No circos matrices".into());
    }
    let count = tracks.as_ref().map_or(0, |m| m.rows[0].len() - 1);
    let ratio =
        v["ring-width"].as_f64().unwrap_or(0.015) / v["circle-radius"].as_f64().unwrap_or(0.2);
    if !(0.001..=1.).contains(&ratio) {
        return Err("Invalid circos ring width ratio".into());
    }
    let inner = if count == 0 {
        385.
    } else {
        385. / (1. + ratio * (count + 1) as f64)
    };
    let step = inner * ratio;
    let mut plot = svg("WGDI · Circos", 1160, 930);
    let mut files = vec![];
    let mut chords = String::new();
    let mut bars = String::new();
    let mut links = 0;
    let mut unknown = 0;
    let mut references = BTreeSet::new();
    for (is_link, matrix) in [(false, tracks.as_ref()), (true, independent.as_ref())] {
        let Some(Matrix { rows, refs }) = matrix else {
            continue;
        };
        references.extend(refs.iter());
        let use_regions = is_link || independent.is_none();
        let mut cells = writer();
        cells.write_record([
            "row",
            if is_link { "column" } else { "ring" },
            "reference",
            "chromosome",
            "position",
            "angle_rad",
            "target",
            "target_chr",
            "status",
            "link",
            "target_rad",
        ])?;
        for (i, rec) in rows.iter().enumerate() {
            let id = rec[0].trim();
            let g = &genes[id];
            let rad = sectors[g.chr].0 + angle * g.pos as f64;
            let region = regions
                .get(g.chr)
                .and_then(|r| r.range(..=g.order).next_back())
                .filter(|(_, r)| use_regions && g.order <= r.0);
            for (k, raw) in rec.iter().skip(1).enumerate() {
                let target = raw.trim();
                let mut status = "gap";
                let mut chr = "";
                let mut link = if !use_regions {
                    "separate_matrix"
                } else if region.is_some() {
                    "gap"
                } else {
                    "outside"
                };
                let mut target_angle = None;
                if retention::present(target)? {
                    if !safe(target) {
                        return Err("Invalid circos target label".into());
                    }
                    if let Some(other) = genes.get(target) {
                        chr = other.chr;
                        status = "mapped";
                        if !is_link {
                            let r = inner + step * (k as f64 + 1.15);
                            let (x, y) = point(rad, r);
                            let (u, w) = point(rad, r + step * 0.7);
                            write!(
                                bars,
                                r#"<path class="bar" d="M{x} {y}L{u} {w}" stroke="{}" stroke-width="2"><title>{} → {} · {}</title></path>"#,
                                sectors[chr].2,
                                xml(id),
                                xml(target),
                                k + 1
                            )?;
                        }
                        if let Some((_, (_, fill))) = region {
                            if refs.contains(target) {
                                let t = sectors[chr].0 + angle * other.pos as f64;
                                let (x, y) = point(rad, inner);
                                let (a, b) = point(t, inner);
                                let (cx, cy) = point(
                                    (rad + t) / 2.,
                                    0.5 * inner * (1. - (rad - t).abs() / PI),
                                );
                                write!(
                                    chords,
                                    r#"<path class="link" d="M{x} {y}Q{cx} {cy} {a} {b}" stroke="{fill}"><title>{} → {}</title></path>"#,
                                    xml(id),
                                    xml(target)
                                )?;
                                target_angle = Some(t);
                                links += 1;
                                link = "drawn";
                            } else {
                                link = "not_reference"
                            }
                        }
                    } else {
                        status = "unknown_target";
                        unknown += 1;
                        if region.is_some() {
                            link = "unknown_target"
                        }
                    }
                }
                cells.serialize((
                    i + 1,
                    k + 1,
                    id,
                    g.chr,
                    g.pos,
                    rad,
                    if status == "gap" { "" } else { target },
                    chr,
                    status,
                    link,
                    target_angle,
                ))?;
            }
        }
        files.push((
            (if is_link { "links.tsv" } else { "cells.tsv" }).to_string(),
            cells.into_inner()?,
        ));
    }
    write!(
        plot,
        r#"<text x="44" y="66">{} references · {count} rings · {links} links · {unknown} unknown targets</text><g fill="none" stroke-width="0.85" stroke-opacity="0.62">{chords}</g>"#,
        references.len()
    )?;
    for &(i, name, _) in &axes {
        let (lo, hi, color) = &sectors[name];
        for k in 0..=count {
            let r = inner + step * k as f64;
            let (x, y) = point(*lo, r);
            let (a, b) = point(*hi, r);
            let ink = if k == 0 { color.as_str() } else { "#cdd6dd" };
            write!(
                plot,
                r#"<path class="arc" d="M{x} {y}A{r} {r} 0 {} 0 {a} {b}" fill="none" stroke="{ink}" stroke-width="{}"/>"#,
                u8::from(hi - lo > PI),
                if k == 0 { 5 } else { 1 }
            )?;
        }
        let (x, y) = point((lo + hi) / 2., inner - 16.);
        if (hi - lo) * (inner - 16.) > 22. {
            write!(
                plot,
                r#"<text x="{x}" y="{y}" text-anchor="middle" font-weight="bold">{}</text>"#,
                i + 1
            )?;
        }
        let x = 890 + (i / 24) * 130;
        let y = 174 + (i % 24) * 28;
        let mut short: String = name.chars().take(6).collect();
        if short.len() != name.len() {
            short.push('…')
        }
        write!(
            plot,
            r#"<rect x="{x}" y="{}" width="12" height="12" fill="{color}"/><text x="{}" y="{y}"><title>{}</title>{} · {}</text>"#,
            y - 11,
            x + 18,
            xml(name),
            i + 1,
            xml(&short)
        )?;
    }
    if count > 0 {
        write!(
            plot,
            r#"<g fill="none">{bars}</g><text x="890" y="112" font-size="17" font-weight="bold">Target chromosomes</text><text x="890" y="137">Rings 1–{count} · inside to outside</text>"#
        )?;
    } else {
        plot.push_str(r#"<text x="890" y="112" font-size="17" font-weight="bold">Chromosomes</text><text x="890" y="137">Links only · region colors</text>"#);
    }
    files.push(("circos.svg".into(), finish(plot)));
    files.push(("sectors.tsv".into(), axis.into_inner()?));
    archive(files, out)
}
