use super::*;
use crate::analysis::{finish, num, svg};

fn ranked(path: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let mut ranks = vec![];
    let mut ids = BTreeSet::new();
    for r in rows(path, &["item", "score"])? {
        if !ids.insert(r[0].clone()) {
            return Err("Duplicate ranked item".into());
        }
        ranks.push((r[0].clone(), num(&r[1])?));
    }
    ranks.sort_by(|a, b| b.1.total_cmp(&a.1));
    let mut terms = BTreeMap::new();
    for r in rows(field(v, "sets")?, &["term", "item"])? {
        if ids.contains(&r[1]) {
            terms
                .entry(r[0].clone())
                .or_insert_with(BTreeSet::new)
                .insert(r[1].clone());
        }
    }
    if terms.is_empty() {
        return Err("No overlapping items".into());
    }
    let mut w = writer();
    w.write_record(["term", "hits", "score", "peak_rank"])?;
    for (name, set) in &terms {
        let mass = ranks
            .iter()
            .filter(|x| set.contains(&x.0))
            .map(|x| x.1.abs())
            .sum::<f64>();
        if !mass.is_finite() || mass == 0. || set.len() == ranks.len() {
            return Err(format!("Undefined score for {name}").into());
        }
        let (mut running, mut best, mut peak) = (0f64, 0f64, 0);
        for (i, (id, x)) in ranks.iter().enumerate() {
            running += if set.contains(id) {
                x.abs() / mass
            } else {
                -1. / (ranks.len() - set.len()) as f64
            };
            if running.abs() > best.abs() {
                best = running;
                peak = i + 1
            }
        }
        w.write_record([
            name.clone(),
            set.len().to_string(),
            best.to_string(),
            peak.to_string(),
        ])?;
    }
    out.write_all(&w.into_inner()?)?;
    Ok(())
}
pub(super) fn contrasts(path: &str, v: &Value, plot: bool, out: &mut impl Write) -> Result<()> {
    let mut r = tsv(path)?;
    let h = r.headers()?;
    let (id, f, p) = (
        crate::columns(h, "id")?,
        crate::columns(h, "log2FoldChange")?,
        crate::columns(h, "padj")?,
    );
    let compare = plot && v["compare"] == true;
    let interactive = v["interactive"] == true || compare;
    let mut records = Vec::new();
    let contrast = if compare || (plot && interactive && h.iter().any(|name| name == "contrast")) {
        Some(crate::columns(h, "contrast")?)
    } else if plot {
        None
    } else {
        Some(crate::columns(h, "contrast")?)
    };
    let alpha = v["max-p"].as_f64().ok_or("Missing cutoff")?;
    let effect = v["effect"].as_f64().ok_or("Missing effect")?;
    let mut seen = BTreeSet::new();
    let mut counts = BTreeMap::new();
    let mut points = vec![];
    for rec in r.records() {
        let x = rec?;
        let group = contrast.map(|i| &x[i]).unwrap_or("all");
        if group.trim().is_empty()
            || x[id].trim().is_empty()
            || !seen.insert((group.to_string(), x[id].to_string()))
        {
            return Err("Missing or duplicate contrast/ID".into());
        }
        counts.entry(group.to_string()).or_insert([0usize; 4]);
        if compare && (seen.len() > 1_000_000 || counts.len() > 40) {
            return Err("Comparison limit: 40 groups and one million rows".into());
        }
        let bins = counts.get_mut(group).ok_or("Unknown group")?;
        let optional = |s: &str| match s.trim() {
            "NA" | "" => Ok(None),
            _ => num(s).map(Some),
        };
        let fc = optional(&x[f])?;
        let prob = optional(&x[p])?;
        if prob.is_some_and(|value| !(0.0..=1.).contains(&value)) {
            return Err("Adjusted p outside [0,1]".into());
        }
        if interactive {
            records.push((group.to_owned(), x[id].to_owned(), fc, prob));
        }
        let (Some(fc), Some(prob)) = (fc, prob) else {
            bins[3] += 1;
            continue;
        };
        let category = super::concordance::class(fc, prob, alpha, effect);
        bins[category] += 1;
        if plot && !interactive {
            points.push((x[id].to_owned(), fc, prob, category))
        }
    }
    if counts.is_empty() {
        return Err("Empty table".into());
    }
    if interactive {
        let data =
            serde_json::to_string(&(alpha, effect, &counts, &records))?.replace('<', "\\u003c");
        let html = include_str!("contrasts.html")
            .replace("@CODE@", include_str!("contrasts.js"))
            .replace("@DATA@", &data);
        if compare {
            return super::concordance::report(alpha, effect, counts, records, html, out);
        }
        out.write_all(html.as_bytes())?;
        return Ok(());
    }
    if !plot {
        let mut w = writer();
        w.write_record(["contrast", "up", "down", "other", "missing"])?;
        for (name, bins) in counts {
            w.write_record(std::iter::once(name).chain(bins.map(|x| x.to_string())))?
        }
        out.write_all(&w.into_inner()?)?;
        return Ok(());
    }
    if points.is_empty() {
        return Err("No complete points".into());
    }
    let xmax = points
        .iter()
        .map(|p| p.1.abs())
        .fold(effect.max(1.), f64::max);
    let floor = points
        .iter()
        .map(|p| p.2)
        .filter(|p| *p > 0.)
        .fold(1., f64::min);
    let zero = (-floor.log10() + 1.).max(2.);
    let ymax = if alpha > 0. {
        zero.max(-alpha.log10())
    } else {
        zero
    };
    let mut s = svg("Volcano · adjusted p", 940, 590);
    for j in 0..=4 {
        let y = 480 - 100 * j;
        let x = 90 + j * 190;
        write!(
            s,
            r##"<path d="M90 {y}H850" stroke="#dbe4e7"/><text x="78" y="{y}" text-anchor="end">{:.2}</text><text x="{x}" y="508" text-anchor="middle">{:.2}</text>"##,
            ymax * (j as f64 / 4.),
            xmax * (j as f64 / 2. - 1.)
        )?;
    }
    for sign in [-1., 1.] {
        let x = 470. + sign * 380. * (effect / xmax);
        write!(
            s,
            r##"<path d="M{x} 80V480" stroke="#72838b" stroke-dasharray="4 4"/>"##
        )?
    }
    if alpha > 0. {
        let y = 480. + 400. * (alpha.log10() / ymax);
        write!(
            s,
            r##"<path d="M90 {y}H850" stroke="#72838b" stroke-dasharray="4 4"/>"##
        )?
    }
    for (name, x, p, k) in points {
        let y = if p == 0. { zero } else { -p.log10() };
        write!(
            s,
            r#"<circle cx="{}" cy="{}" r="4" fill="{}"><title>{} · log2FC {x} · padj {p}</title></circle>"#,
            470. + 380. * (x / xmax),
            480. - 400. * (y / ymax),
            ["#bd4c32", "#146aa2", "#929ea4"][k],
            xml(&name)
        )?;
    }
    write!(
        s,
        r#"<text x="90" y="548">x = log₂ fold change · y = −log₁₀ adjusted p · p = 0 shown at {zero:.2} · {} omitted</text>"#,
        counts["all"][3]
    )?;
    out.write_all(&finish(s))?;
    Ok(())
}
fn ribbons(path: &str, out: &mut impl Write) -> Result<()> {
    let mut blocks = vec![];
    let (mut ma, mut mb) = (0f64, 0f64);
    for r in rows(path, &["start1", "end1", "start2", "end2"])? {
        let (a, b, c, d) = (num(&r[0])?, num(&r[1])?, num(&r[2])?, num(&r[3])?);
        if a.min(b).min(c).min(d) < 0. || a == b || c == d {
            return Err("Expected distinct nonnegative endpoints".into());
        }
        ma = ma.max(a).max(b);
        mb = mb.max(c).max(d);
        blocks.push((a, b, c, d));
    }
    let mut s = svg("Block correspondence", 980, 470);
    for (a, b, c, d) in blocks {
        let [x, y, z, w] = [a / ma, b / ma, c / mb, d / mb].map(|x| 70. + 840. * x);
        let color = if (a < b) == (c < d) {
            "#087d78"
        } else {
            "#bc5431"
        };
        write!(
            s,
            r#"<path d="M{x} 107H{y} C{y} 230 {w} 230 {w} 373H{z} C{z} 230 {x} 230 {x} 107Z" fill="{color}" fill-opacity=".5"><title>{a}–{b} ↔ {c}–{d}</title></path>"#
        )?;
    }
    for (max, y, ty) in [(ma, 100, 86), (mb, 373, 410)] {
        write!(
            s,
            r##"<rect x="70" y="{y}" width="840" height="7" fill="#213f46"/><text x="70" y="{ty}">0</text><text x="910" y="{ty}" text-anchor="end">{max}</text>"##
        )?
    }
    out.write_all(&finish(s))?;
    Ok(())
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    match op {
        "ranked-sets" => ranked(path, v, out),
        "block-ribbons"
            if v["auto-layout"] == true || v["layout"].as_str().is_some_and(|s| !s.is_empty()) =>
        {
            super::ribbons::render(v, path, out)
        }
        "block-ribbons" => ribbons(path, out),
        _ => contrasts(path, v, op == "volcano-plot", out),
    }
}
