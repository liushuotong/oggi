// WGDI ancestor_posion: endpoints are gene orders, even on physical axes.
use super::*;

type Side<'a> = (&'a BTreeMap<&'a str, Gene<'a>>, &'a Axis<'a>);

pub(super) fn color(s: &str) -> Result<&str> {
    if s.strip_prefix('#')
        .is_some_and(|hex| matches!(hex.len(), 3 | 6) && hex.bytes().all(|b| b.is_ascii_hexdigit()))
    {
        return Ok(s);
    }
    Ok(match s {
        "b" => "#0000ff",
        "g" => "#008000",
        "r" => "#ff0000",
        "c" => "#00bfbf",
        "m" => "#bf00bf",
        "y" => "#bfbf00",
        "k" => "black",
        "w" => "white",
        "red" | "green" | "blue" | "cyan" | "magenta" | "yellow" | "black" | "white" | "grey"
        | "gray" | "orange" | "pink" | "purple" | "brown" | "teal" | "gold" | "navy" | "lime"
        | "violet" | "salmon" | "skyblue" | "coral" | "olive" => s,
        _ => return Err("Unsupported segment color. Use #RGB or #RRGGBB".into()),
    })
}

pub(super) fn render(
    v: &Value,
    left: Side<'_>,
    top: Side<'_>,
) -> Result<(String, Option<Vec<u8>>)> {
    let mut svg = String::new();
    let mut table = writer();
    table.write_record([
        "axis",
        "line",
        "chromosome",
        "start_order",
        "end_exclusive",
        "color",
        "weight",
        "opacity",
        "from",
        "to",
        "status",
    ])?;
    let mut enabled = false;
    for (side, (genes, axis)) in [("left", left), ("top", top)] {
        let Some(path) = v[format!("ancestor-{side}")]
            .as_str()
            .filter(|p| !p.is_empty())
        else {
            continue;
        };
        enabled = true;
        let data = text(path)?;
        let (rows, peak) = parse(&data, side)?;
        let positions: BTreeMap<_, _> = genes.values().map(|g| ((g.chr, g.order), g.pos)).collect();
        for (line, chr, lo, hi, fill, w) in rows {
            let opacity = w as f64 / peak as f64;
            if !axis.spans.contains_key(chr) {
                table.serialize((
                    side,
                    line,
                    chr,
                    lo,
                    hi,
                    fill,
                    w,
                    opacity,
                    "",
                    "",
                    "unknown_chromosome",
                ))?;
                continue;
            }
            let locate = |rank| -> Result<f64> {
                let pos = positions
                    .get(&(chr, rank))
                    .ok_or_else(|| format!("{side} line {line}: missing order {rank} on {chr}"))?;
                axis.coord(chr, *pos)
            };
            let (a, b) = (locate(lo)?, locate(hi - 1)?);
            let (from, to) = (a.min(b), a.max(b));
            let start = 100. + 720. * from;
            let size = 720. * (to - from);
            let (x, y, width, height) = if side == "left" {
                (85.6, start, 14.4, size)
            } else {
                (start, 85.6, size, 14.4)
            };
            write!(
                svg,
                r#"<rect class="ancestor-{side}" x="{x}" y="{y}" width="{width}" height="{height}" fill="{fill}" fill-opacity="{opacity}"><title>{} [{lo}, {hi}) · {w}</title></rect>"#,
                xml(chr)
            )?;
            table.serialize((
                side,
                line,
                chr,
                lo,
                hi,
                fill,
                w,
                opacity,
                from,
                to,
                if size == 0. { "zero_span" } else { "drawn" },
            ))?;
        }
    }
    Ok((
        svg,
        if enabled {
            Some(table.into_inner()?)
        } else {
            None
        },
    ))
}

type Segment<'a> = (usize, &'a str, u64, u64, &'a str, u64);
fn parse<'a>(data: &'a str, side: &str) -> Result<(Vec<Segment<'a>>, u64)> {
    let mut rows = Vec::new();
    let mut peak = 0;
    for (i, line) in data.lines().enumerate() {
        if line.trim().is_empty() {
            continue;
        }
        let mut fields = line.split('\t');
        let (Some(chr), Some(lo), Some(hi), Some(fill), Some(w), None) = (
            fields.next(),
            fields.next(),
            fields.next(),
            fields.next(),
            fields.next(),
            fields.next(),
        ) else {
            return Err(
                format!("{side} line {}: expected five tab-separated columns", i + 1).into(),
            );
        };
        let (lo, hi, w) = (lo.parse::<u64>()?, hi.parse::<u64>()?, w.parse::<u64>()?);
        if chr.trim().is_empty()
            || chr.chars().any(char::is_control)
            || chr.len() > 256
            || (lo == 0 && side != "karyotype")
            || hi <= lo
            || rows.len() >= 50000
        {
            return Err(format!(
                "{side} line {}: invalid interval or over 50000 segments",
                i + 1
            )
            .into());
        }
        // Matplotlib single-letter aliases are exact fractions, unlike their
        // rounded 8-bit equivalents. Preserve the existing dotplot palette.
        let fill = match (side, fill) {
            ("karyotype", "g") => "rgb(0%,50%,0%)",
            ("karyotype", "c") => "rgb(0%,75%,75%)",
            ("karyotype", "m") => "rgb(75%,0%,75%)",
            ("karyotype", "y") => "rgb(75%,75%,0%)",
            _ => color(fill)?,
        };
        rows.push((i + 1, chr, lo, hi, fill, w));
        peak = peak.max(w);
    }
    if peak == 0 {
        return Err("At least one positive segment weight required per axis".into());
    }
    Ok((rows, peak))
}

// Standalone WGDI karyotype uses raw endpoints and first-seen chromosome
// order, unlike dotplot bands which first look up gene orders in a GFF.
pub(in crate::local::imports) fn karyotype(
    v: &Value,
    path: &str,
    out: &mut impl Write,
) -> Result<()> {
    let width = v["karyotype-width"]
        .as_f64()
        .filter(|w| *w > 0. && *w <= 1.)
        .ok_or("Invalid karyotype width")?;
    use std::io::Read;
    let mut data = String::new();
    crate::input(path)?
        .take((32 << 20) + 1)
        .read_to_string(&mut data)?;
    if data.len() > 32 << 20 {
        return Err("Karyotype TSV exceeds 32 MiB".into());
    }
    let (rows, peak) = parse(data.trim_start_matches('\u{feff}'), "karyotype")?;
    let mut columns = BTreeMap::new();
    let mut height = 10;
    for &(_, chr, _, hi, _, _) in &rows {
        if hi > 9_007_199_254_740_991
            || chr.trim_start().starts_with(['=', '+', '-', '@'])
            || chr.contains(['\u{fffe}', '\u{ffff}'])
        {
            return Err("Invalid karyotype label or coordinate".into());
        }
        let idx = columns.len();
        columns.entry(chr).or_insert(idx);
        height = height.max(hi);
    }
    if columns.len() > 200 {
        return Err("At most 200 chromosomes per karyotype".into());
    }
    let canvas = (192 + columns.len() * 88).max(860);
    let stride = (canvas - 192) as f64 / columns.len().max(8) as f64;
    let offset = 32. + (canvas as f64 - stride * columns.len() as f64) / 2.;
    let mut plot = svg("WGDI · Karyotype", canvas, 690);
    let scale = 500. / height as f64;
    let mut table = writer();
    table.write_record([
        "line",
        "chromosome",
        "column_0",
        "start",
        "end",
        "height",
        "color",
        "weight",
        "opacity",
        "left",
        "width",
    ])?;
    write!(
        plot,
        r##"<text x="44" y="66" fill="#536b78">{} chromosomes · {} segments · maximum weight {peak}</text>"##,
        columns.len(),
        rows.len()
    )?;
    for i in 0..=5 {
        let y = 590 - i * 100;
        let tick = height as f64 * i as f64 / 5.;
        write!(
            plot,
            r##"<path d="M92 {y}H{}" stroke="#dce6eb" stroke-dasharray="4 4"/><text x="82" y="{}" text-anchor="end" fill="#516674">{}</text>"##,
            canvas - 30,
            y + 4,
            if tick >= 1e8 {
                format!("{tick:.2e}")
            } else {
                format!("{}", (tick * 10.).round() / 10.)
            }
        )?;
    }
    for (&chr, &idx) in &columns {
        let x = offset + (idx as f64 + 0.5) * stride;
        let mut label: String = chr.chars().take(7).collect();
        if label.len() != chr.len() {
            label.push('…')
        }
        write!(
            plot,
            r#"<text transform="translate({x} 610) rotate(-30)" text-anchor="end"><title>{}</title>{}</text>"#,
            xml(chr),
            xml(&label)
        )?;
    }
    for (line, chr, lo, hi, fill, w) in rows {
        let idx = columns[chr];
        let left = idx as f64 - width / 2.;
        let alpha = w as f64 / peak as f64;
        let x = offset + (left + 0.5) * stride;
        let y = 590. - hi as f64 * scale;
        let h = (hi - lo) as f64 * scale;
        write!(
            plot,
            r#"<rect class="segment" data-line="{line}" x="{x}" y="{y}" width="{}" height="{h}" fill="{fill}" fill-opacity="{alpha}"><title>{} · {lo}–{hi} · {w}</title></rect>"#,
            width * stride,
            xml(chr)
        )?;
        table.serialize((line, chr, idx, lo, hi, hi - lo, fill, w, alpha, left, width))?;
    }
    archive(
        vec![
            ("karyotype.svg".into(), finish(plot)),
            ("karyotype.tsv".into(), table.into_inner()?),
        ],
        out,
    )
}
