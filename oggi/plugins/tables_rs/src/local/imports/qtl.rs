//! QTLseqr summaries and optional local constant regression.
mod estimate;
mod simulate;
mod smooth;
use super::*;
struct Point {
    pos: u64,
    delta: f64,
    high: f64,
    p: f64,
    q: f64,
    pass: bool,
}
type Groups = BTreeMap<String, Vec<Point>>;

// The plot cutoff is BH-adjusted P < alpha, whereas the region rule uses
// the supplied q-value <= alpha. Keep the two decisions independent.
fn cutoff(groups: &Groups, alpha: f64) -> Option<(f64, Option<f64>)> {
    let mut all: Vec<_> = groups.values().flatten().collect();
    all.sort_by(|a, b| a.p.total_cmp(&b.p));
    let n = all.len() as f64;
    let (_, hit) = all
        .iter()
        .enumerate()
        .rev()
        .find(|(i, r)| r.p * (n / (*i + 1) as f64) < alpha)?;
    let unique = all
        .iter()
        .filter(|r| r.p == hit.p)
        .all(|r| r.high == hit.high);
    Some((hit.p, unique.then_some(hit.high)))
}
fn opt(x: Option<f64>) -> String {
    x.map_or_else(|| "NA".into(), |v| v.to_string())
}
fn region(
    chr: &str,
    id: usize,
    rows: &[Point],
    g: bool,
    threshold: Option<f64>,
    w: &mut Table,
) -> Result<()> {
    let start = rows[0].pos;
    let end = rows[rows.len() - 1].pos;
    let len = end - start;
    let n = rows.len() as f64;
    let mean = |f: fn(&Point) -> f64| rows.iter().map(f).sum::<f64>() / n;
    let avg = mean(|r| r.delta);
    let mut peak = &rows[0];
    let mut absolute = peak;
    let mut maxg = peak;
    for r in rows {
        if (avg >= 0. && r.delta > peak.delta) || (avg < 0. && r.delta < peak.delta) {
            peak = r
        }
        if r.delta.abs() > absolute.delta.abs() {
            absolute = r
        }
        if r.high > maxg.high {
            maxg = r
        }
    }
    let mut fields = vec![
        chr.to_owned(),
        id.to_string(),
        start.to_string(),
        end.to_string(),
        len.to_string(),
        rows.len().to_string(),
        if len == 0 {
            "Inf".into()
        } else {
            (n / len as f64 * 1e6).round_ties_even().to_string()
        },
        peak.delta.to_string(),
        absolute.pos.to_string(),
        avg.to_string(),
    ];
    if g {
        let m = mean(|r| r.high);
        let sd = (rows.len() > 1)
            .then(|| (rows.iter().map(|r| (r.high - m).powi(2)).sum::<f64>() / (n - 1.)).sqrt());
        let area = threshold.map(|t| {
            rows.windows(2)
                .map(|pair| {
                    (pair[1].pos - pair[0].pos) as f64 * ((pair[0].high + pair[1].high) / 2. - t)
                })
                .sum::<f64>()
        });
        fields.extend([
            maxg.high.to_string(),
            maxg.pos.to_string(),
            m.to_string(),
            opt(sd),
            opt(area),
            mean(|r| r.p).to_string(),
            mean(|r| r.q).to_string(),
        ]);
    }
    w.write_record(fields)?;
    Ok(())
}
fn plot(groups: &Groups, g: bool, limit: Option<f64>) -> Result<Vec<u8>> {
    let mut s = svg(
        if g {
            "G′ by chromosome"
        } else {
            "Smoothed Δ and confidence bounds"
        },
        1080,
        96 + groups.len() * 216,
    );
    let max = if g {
        groups.values().flatten().map(|r| r.high).fold(1., f64::max)
    } else {
        1.
    };
    write!(
        s,
        r##"<text x="45" y="64" fill="#536878">Position (bp) · orange dots pass the region rule · {}</text>"##,
        if !g {
            "dashed lines show ±CI".into()
        } else {
            limit.map_or("no unique BH threshold".into(), |x| {
                format!("dashed G′ threshold {x}")
            })
        }
    )?;
    for (i, (chr, rows)) in groups.iter().enumerate() {
        let top = 92. + 216. * i as f64;
        let end = rows.last().unwrap().pos;
        let x = |r: &Point| 144. + 890. * (r.pos as f64 / end as f64);
        let y = |z: f64| {
            top + if g {
                154. * (1. - z / max)
            } else {
                77. * (1. - z)
            }
        };
        write!(
            s,
            r##"<text x="18" y="{}">{}</text><path d="M144 {top}v154h890" fill="none" stroke="#a4b5bf"/><text x="136" y="{}" text-anchor="end">{max}</text><text x="136" y="{}" text-anchor="end">{}</text><text x="144" y="{}">0</text><text x="1034" y="{}" text-anchor="end">{end}</text>"##,
            top + 77.,
            xml(chr),
            top + 4.,
            top + 154.,
            if g { "0" } else { "−1" },
            top + 175.,
            top + 175.
        )?;
        if let Some(t) = if g { limit } else { Some(0.) } {
            write!(
                s,
                r##"<path d="M144 {}h890" stroke="#9a6462" stroke-dasharray="6 4"/>"##,
                y(t)
            )?;
        }
        for line in if g { 0..1 } else { 0..3 } {
            let attr = if line == 0 {
                r##"stroke="#007c81" stroke-width="2""##
            } else {
                r##"stroke="#986665" stroke-dasharray="6 4""##
            };
            write!(s, r#"<polyline fill="none" {attr} points=""#)?;
            for r in rows {
                let z = if g || line == 1 {
                    r.high
                } else if line == 2 {
                    -r.high
                } else {
                    r.delta
                };
                write!(s, "{:.3},{:.3} ", x(r), y(z))?;
            }
            s.push_str("\"/>");
        }
        for r in rows {
            let z = if g { r.high } else { r.delta };
            write!(
                s,
                r#"<circle cx="{:.3}" cy="{:.3}" r="3" fill="{}"><title>{} · {} · {z}</title></circle>"#,
                x(r),
                y(z),
                if r.pass { "#d76226" } else { "#007c81" },
                xml(chr),
                r.pos
            )?;
        }
    }
    Ok(finish(s))
}
pub(super) fn report(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let mode = field(v, "mode")?;
    let radius = v["window-bp"].as_u64().unwrap_or(0);
    let ci = format!("CI_{}", v["interval"].as_u64().ok_or("Bad interval")?);
    if matches!(mode, "smooth" | "estimate" | "simulate") || (mode == "qtlseq" && radius > 0) {
        let h = match (radius, mode) {
            (0, "simulate") => 1_000_000,
            (0, _) => 2_000_000,
            _ => radius,
        };
        return smooth::run(path, h, v, &ci, out);
    }
    let g = match mode {
        "gprime" => true,
        "qtlseq" => false,
        _ => return Err("Invalid report mode".into()),
    };
    let alpha = v["alpha"]
        .as_f64()
        .filter(|x| *x > 0. && *x <= 1.)
        .ok_or("Bad alpha")?;
    let mut reader = tsv(path)?;
    let h = reader.headers()?;
    let col = |s: &str| crate::columns(h, s);
    let (chrom, pos, delta, value) = (
        col("CHROM")?,
        col("POS")?,
        col("tricubeDeltaSNP")?,
        col(if g { "Gprime" } else { &ci })?,
    );
    let stats = if g {
        Some((col("pvalue")?, col("qvalue")?))
    } else {
        None
    };
    let mut groups = Groups::new();
    for row in reader.records() {
        let row = row?;
        let name = crate::checked_key(&row, chrom)?;
        let pos = row[pos].parse::<u64>()?;
        let delta = num(&row[delta])?;
        let high = num(&row[value])?;
        let (p, q) = if let Some((ip, iq)) = stats {
            (num(&row[ip])?, num(&row[iq])?)
        } else {
            (0., 0.)
        };
        if pos == 0
            || delta.abs() > 1.
            || high < 0.
            || (!g && high > 1.)
            || !(0.0..=1.).contains(&p)
            || !(0.0..=1.).contains(&q)
        {
            return Err("Invalid position, statistic or probability".into());
        }
        groups.entry(name.into()).or_default().push(Point {
            pos,
            delta,
            high,
            p,
            q,
            pass: if g { q <= alpha } else { delta.abs() > high },
        });
    }
    emit(groups, g, alpha, &ci, Vec::new(), out)
}
fn emit(
    mut groups: Groups,
    g: bool,
    alpha: f64,
    ci: &str,
    mut files: Vec<(String, Vec<u8>)>,
    out: &mut impl Write,
) -> Result<()> {
    if groups.is_empty() {
        return Err("No statistics".into());
    }
    let cutoff = if g { cutoff(&groups, alpha) } else { None };
    let threshold = cutoff.and_then(|x| x.1);
    let mut summary = writer();
    let mut header = vec![
        "CHROM",
        "qtl",
        "start",
        "end",
        "length",
        "nSNPs",
        "avgSNPs_Mb",
        "peakDeltaSNP",
        "posPeakDeltaSNP",
        "avgDeltaSNP",
    ];
    if g {
        header.extend([
            "maxGprime",
            "posMaxGprime",
            "meanGprime",
            "sdGprime",
            "AUCaT",
            "meanPval",
            "meanQval",
        ])
    }
    summary.write_record(header)?;
    let mut points = writer();
    points.write_record([
        "CHROM",
        "POS",
        "tricubeDeltaSNP",
        if g { "Gprime" } else { ci },
        "pvalue",
        "qvalue",
        "pass",
        "qtl",
    ])?;
    let mut id = 0;
    for (chr, rows) in &mut groups {
        rows.sort_by_key(|r| r.pos);
        if rows.windows(2).any(|p| p[0].pos == p[1].pos) {
            return Err(format!("Duplicate position in {chr}").into());
        }
        for run in rows.chunk_by(|a, b| a.pass == b.pass) {
            if run[0].pass {
                id += 1;
                region(chr, id, run, g, threshold, &mut summary)?
            }
            for r in run {
                points.serialize((
                    chr,
                    r.pos,
                    r.delta,
                    r.high,
                    g.then_some(r.p),
                    g.then_some(r.q),
                    r.pass,
                    r.pass.then_some(id),
                ))?
            }
        }
    }
    let mut spec = writer();
    spec.write_record(["mode", "rule", "BH_p", "Gprime_threshold"])?;
    spec.serialize((
        if g { "gprime" } else { "qtlseq" },
        if g {
            format!("qvalue <= {alpha}")
        } else {
            format!("abs(tricubeDeltaSNP) > {ci}")
        },
        opt(cutoff.map(|x| x.0)),
        opt(threshold),
    ))?;
    files.extend([
        ("regions.tsv".into(), summary.into_inner()?),
        ("points.tsv".into(), points.into_inner()?),
        ("settings.tsv".into(), spec.into_inner()?),
        ("plot.svg".into(), plot(&groups, g, threshold)?),
    ]);
    archive(files, out)
}
