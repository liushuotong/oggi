use super::*;

#[derive(Clone, Copy)]
pub(super) struct Options {
    pub sliding: bool,
    pub width: usize,
    pub step: usize,
    pub low: usize,
    pub high: usize,
    pub span: usize,
}
impl Options {
    pub(super) fn parse(v: &Value) -> Result<Self> {
        let get = |k: &str, d: usize| -> Result<usize> {
            if v[k].is_null() {
                return Ok(d);
            }
            Ok(usize::try_from(
                v[k].as_u64().ok_or("Expected an unsigned integer")?,
            )?)
        };
        let (width, step, low, high, span) = (
            get("scan-window", 5000)?,
            get("scan-step", 1000)?,
            get("min-period", 100)?,
            get("max-period", 200)?,
            get("min-array", MIN_ARRAY)?,
        );
        if v["sliding"] != true {
            if (width, step, low, high, span) != (5000, 1000, 100, 200, MIN_ARRAY) {
                return Err("Custom settings require sliding mode".into());
            }
            return Ok(Self {
                sliding: false,
                width: WINDOW,
                step: WINDOW,
                low,
                high,
                span,
            });
        }
        if !(1000..=100000).contains(&width)
            || !(width.div_ceil(50)..=width).contains(&step)
            || !(8..=high).contains(&low)
            || high > 1000.min(width / 2)
            || !(width..=1_000_000_000).contains(&span)
        {
            return Err("Invalid sliding window, step, period range or span".into());
        }
        Ok(Self {
            sliding: true,
            width,
            step,
            low,
            high,
            span,
        })
    }
}
pub(super) struct Evidence {
    pub start: usize,
    pub period: usize,
    pub votes: usize,
    pub hits: usize,
    pub total: usize,
    pub pass: bool,
}
type Files = Vec<(String, Vec<u8>)>;
pub(super) fn output(
    opt: Options,
    records: &[assembly::Record],
    reports: &[Report],
    ends: bool,
) -> Result<Files> {
    let (mut windows, mut review, mut settings) = (writer(), writer(), writer());
    settings.write_record([
        "window_bp",
        "step_bp",
        "min_period_bp",
        "max_period_bp",
        "min_span_bp",
        "ends",
    ])?;
    settings.serialize((opt.width, opt.step, opt.low, opt.high, opt.span, ends))?;
    windows.write_record([
        "chromosome",
        "start0",
        "end0",
        "mode_bp",
        "votes",
        "matches",
        "comparisons",
        "pass",
    ])?;
    review.write_record([
        "chromosome",
        "windows",
        "passing",
        "candidate_count",
        "candidate_union_bp",
        "longest_start0",
        "longest_end0",
        "n_runs",
        "n_bp",
        "longest_n_run",
        "terminal_pattern",
    ])?;
    let mut graph = svg(
        "Plant assembly · sliding window evidence",
        1100,
        128 + records.len() * 112,
    );
    write!(
        graph,
        r##"<text x="44" y="70">{} bp windows · {} bp step · {}–{} bp period · each row scaled to its own length</text><text x="44" y="93" fill="#00796f">Passing fraction by window center</text><text x="355" y="93" fill="#965015">Candidate span</text><text x="560" y="93" fill="#5943a0">Terminal signal</text>"##,
        opt.width, opt.step, opt.low, opt.high
    )?;
    for (i, (r, p)) in records.iter().zip(reports).enumerate() {
        let len = r.length() as usize;
        let id = &r.id;
        let mut bins = [(0usize, 0usize); 800];
        let mut passed = 0usize;
        for w in &p.evidence {
            windows.serialize((
                id,
                w.start,
                w.start + opt.width,
                (w.votes != 0).then_some(w.period),
                w.votes,
                (w.votes != 0).then_some(w.hits),
                (w.votes != 0).then_some(w.total),
                w.pass,
            ))?;
            if windows.get_ref().len() > 128 << 20 {
                return Err("Window report exceeds 128 MiB".into());
            }
            let bin = &mut bins[(w.start + opt.width / 2) * 800 / len];
            bin.0 += usize::from(w.pass);
            bin.1 += 1;
            passed += usize::from(w.pass);
        }
        let mut union = 0;
        let mut edge = 0;
        let mut longest: Option<&Array> = None;
        for a in &p.arrays {
            union += a.end.saturating_sub(edge.max(a.start));
            edge = edge.max(a.end);
            if longest.is_none_or(|best| a.end - a.start > best.end - best.start) {
                longest = Some(a);
            }
        }
        let pattern = match (ends, p.left, p.right) {
            (false, _, _) => "not_checked",
            (_, Some(_), Some(_)) => "both",
            (_, Some(_), None) => "left",
            (_, None, Some(_)) => "right",
            _ => "neither",
        };
        let (runs, n, max) = r.n_runs();
        review.serialize((
            id,
            p.evidence.len(),
            passed,
            p.arrays.len(),
            union,
            longest.map(|a| a.start),
            longest.map(|a| a.end),
            runs,
            n,
            max,
            pattern,
        ))?;
        let scale = 800. / len as f64;
        let name = if id.chars().count() > 18 {
            format!("{}…", id.chars().take(16).collect::<String>())
        } else {
            id.clone()
        };
        write!(
            graph,
            r##"<g transform="translate(0,{})"><title>{}</title><text x="36" y="22" font-weight="bold">{}</text><text x="36" y="43">{} bp</text><text x="36" y="64">N runs: {runs}</text><rect x="194" width="800" height="52" fill="#edf3f5"/><path d="M194 26H994" stroke="#c2d5da" stroke-dasharray="3 4"/><text x="1006" y="12">100%</text><text x="1006" y="52">0%</text><text x="194" y="94">{} / {} windows pass · {} candidates · ends: {pattern}</text>"##,
            118 + i * 112,
            xml(id),
            xml(&name),
            len,
            passed,
            p.evidence.len(),
            p.arrays.len()
        )?;
        let mut path = String::new();
        for (k, (a, b)) in bins.into_iter().enumerate() {
            if a > 0 {
                write!(path, "M{}.5 52v-{:.3}", 194 + k, 52. * a as f64 / b as f64)?;
            }
        }
        if !path.is_empty() {
            write!(graph, r##"<path d="{path}" stroke="#008577"/>"##)?;
        }
        if p.evidence.is_empty() {
            graph.push_str(r#"<text x="212" y="32">No complete window</text>"#);
        }
        for a in &p.arrays {
            write!(
                graph,
                r##"<rect x="{}" y="59" width="{}" height="9" fill="#c17223"><title>[{}, {}) · {} bp</title></rect>"##,
                194. + a.start as f64 * scale,
                ((a.end - a.start) as f64 * scale).max(1.),
                a.start,
                a.end,
                a.period
            )?;
        }
        for (a, b) in [p.left, p.right].into_iter().flatten() {
            write!(
                graph,
                r##"<circle cx="{}" cy="63" r="5" fill="#5943a0"><title>[{a}, {b})</title></circle>"##,
                194. + (a + b) as f64 * scale / 2.
            )?;
        }
        graph.push_str("</g>");
        if graph.len() > 32 << 20 {
            return Err("Density plot exceeds 32 MiB".into());
        }
    }
    Ok(vec![
        ("settings.tsv".into(), settings.into_inner()?),
        ("windows.tsv".into(), windows.into_inner()?),
        ("review.tsv".into(), review.into_inner()?),
        ("density.svg".into(), finish(graph)),
    ])
}
