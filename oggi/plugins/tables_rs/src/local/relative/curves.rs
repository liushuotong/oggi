// Ordinary least squares on tabulated observations. Each row has equal weight.
use super::*;
struct Point {
    row: usize,
    x: f64,
    y: f64,
}
struct Fit {
    mx: f64,
    my: f64,
    slope: f64,
    intercept: f64,
    r2: f64,
    se: f64,
    efficiency: f64,
    levels: usize,
}
impl Fit {
    fn predict(&self, x: f64) -> f64 {
        self.slope.mul_add(x - self.mx, self.my)
    }
    fn new(points: &[Point]) -> Result<Self> {
        let mut xs: Vec<_> = points.iter().map(|p| p.x).collect();
        xs.sort_by(f64::total_cmp);
        xs.dedup();
        if xs.len() < 3 {
            return Err("Expected at least three distinct quantity levels".into());
        }
        let mut x = Moments::default();
        let mut y = Moments::default();
        for p in points {
            x.add(p.x)?;
            y.add(p.y)?;
        }
        let mut xx = 0.;
        let mut xy = 0.;
        let mut yy = 0.;
        for p in points {
            let (dx, dy) = (p.x - x.mean, p.y - y.mean);
            xx += dx * dx;
            xy += dx * dy;
            yy += dy * dy;
        }
        let slope = xy / xx;
        if !slope.is_finite() || slope >= 0. || yy <= 0. {
            return Err("Efficiency requires a finite negative slope".into());
        }
        let intercept = (-slope).mul_add(x.mean, y.mean);
        let efficiency = (-std::f64::consts::LN_10 / slope).exp_m1() * 100.;
        let mut fit = Self {
            mx: x.mean,
            my: y.mean,
            slope,
            intercept,
            r2: 0.,
            se: 0.,
            efficiency,
            levels: xs.len(),
        };
        let rss: f64 = points
            .iter()
            .map(|p| (p.y - fit.predict(p.x)).powi(2))
            .sum();
        fit.r2 = (1. - rss / yy).clamp(0., 1.);
        fit.se = (rss / (points.len() - 2) as f64 / xx).sqrt();
        if ![xx, yy, rss, fit.se, fit.r2, efficiency, intercept]
            .iter()
            .all(|n| n.is_finite())
            || efficiency <= 0.
        {
            return Err("Curve exceeds numeric range".into());
        }
        Ok(fit)
    }
}

fn panel(svg: &mut String, index: usize, key: &str, pts: &[Point], fit: &Fit) -> Result<()> {
    let mut xmin = f64::INFINITY;
    let mut xmax = f64::NEG_INFINITY;
    let mut ymin = f64::INFINITY;
    let mut ymax = f64::NEG_INFINITY;
    for p in pts {
        xmin = xmin.min(p.x);
        xmax = xmax.max(p.x);
        ymin = ymin.min(p.y).min(fit.predict(p.x));
        ymax = ymax.max(p.y).max(fit.predict(p.x));
    }
    let x = |v: f64| 100. + 640. * ((v - xmin) / (xmax - xmin));
    let y = |v: f64| 260. - 164. * ((v - ymin) / (ymax - ymin));
    let short: String = key.chars().take(45).collect();
    write!(
        svg,
        r##"<g transform="translate(0,{})"><title>{}</title>
    <rect x="16" y="8" width="792" height="320" rx="14" fill="white"/>
    <text x="38" y="40" font-size="19" font-weight="bold">{}</text>
    <text x="38" y="67">n = {}   ·   slope = {:.5}   ·   R² = {:.5}   ·   efficiency = {:.3}%</text>
    <text x="38" y="89">Ct</text><text x="420" y="314" text-anchor="middle">log10(quantity)</text>"##,
        index * 336,
        xml(key),
        xml(&short),
        pts.len(),
        fit.slope,
        fit.r2,
        fit.efficiency
    )?;
    for i in 0..=4 {
        let t = i as f64 / 4.;
        let (px, py) = (100. + 640. * t, 260. - 164. * t);
        write!(
            svg,
            r##"<path d="M100 {py}H740 M{px} 96V260" stroke="#e1e9f0"/><text x="90" y="{}" text-anchor="end">{:.3}</text><text x="{px}" y="283" text-anchor="middle">{:.3}</text>"##,
            py + 5.,
            ymin + t * (ymax - ymin),
            xmin + t * (xmax - xmin)
        )?;
    }
    write!(
        svg,
        r##"<path d="M100 {:.4}L740 {:.4}" stroke="#126d77" stroke-width="2.5"/>"##,
        y(fit.predict(xmin)),
        y(fit.predict(xmax))
    )?;
    for p in pts {
        write!(
            svg,
            r##"<circle cx="{:.4}" cy="{:.4}" r="4" fill="#d15c29" fill-opacity=".78"><title>row {} · x={} · Ct={}</title></circle>"##,
            x(p.x),
            y(p.y),
            p.row,
            p.x,
            p.y
        )?;
    }
    svg.push_str("</g>");
    Ok(())
}

pub(super) fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    let logged = v["mode"] == "log-curve";
    let col = if logged { "log10_quantity" } else { "quantity" };
    let mut reader = tsv(field(v, "input")?)?;
    let h = reader.headers()?;
    let (k, x, y) = (
        crate::columns(h, "metric")?,
        crate::columns(h, col)?,
        crate::columns(h, "ct")?,
    );
    let mut groups = BTreeMap::<String, Vec<Point>>::new();
    for (i, r) in reader.records().enumerate() {
        let r = r?;
        let key = r[k].trim();
        if key.is_empty() || key.chars().any(char::is_control) || key.len() > 256 {
            return Err("Invalid metric".into());
        }
        let a = num(r[x].trim())?;
        let b = num(r[y].trim())?;
        if (!logged && a <= 0.) || b < 0. {
            return Err(format!("Invalid quantity or Ct at row {}", i + 2).into());
        }
        groups.entry(key.into()).or_default().push(Point {
            row: i + 2,
            x: if logged { a } else { a.log10() },
            y: b,
        });
        if groups.len() > 100 || i >= 100_000 {
            return Err("Report limited to 100 metrics and 100000 observations".into());
        }
    }
    if groups.is_empty() {
        return Err("Empty curve table".into());
    }
    let mut fits = writer();
    let mut obs = writer();
    fits.write_record([
        "metric",
        "n",
        "levels",
        "slope",
        "intercept",
        "r_squared",
        "slope_se",
        "efficiency_percent",
    ])?;
    obs.write_record([
        "input_row",
        "metric",
        "log10_quantity",
        "ct",
        "fitted_ct",
        "residual",
    ])?;
    let height = groups.len() * 336;
    let mut svg = format!(
        r##"<svg xmlns="http://www.w3.org/2000/svg" width="824" height="{height}" viewBox="0 0 824 {height}" font-family="system-ui,sans-serif" font-size="13" fill="#17364c"><rect width="100%" height="100%" fill="#edf3f7"/>"##
    );
    for (i, (key, pts)) in groups.iter().enumerate() {
        let f = Fit::new(pts).map_err(|e| format!("{key}: {e}"))?;
        fits.write_record([
            key,
            &pts.len().to_string(),
            &f.levels.to_string(),
            &f.slope.to_string(),
            &f.intercept.to_string(),
            &f.r2.to_string(),
            &f.se.to_string(),
            &f.efficiency.to_string(),
        ])?;
        for p in pts {
            let estimate = f.predict(p.x);
            obs.write_record([
                &p.row.to_string(),
                key,
                &p.x.to_string(),
                &p.y.to_string(),
                &estimate.to_string(),
                &(p.y - estimate).to_string(),
            ])?;
        }
        panel(&mut svg, i, key, pts, &f)?;
    }
    svg.push_str("</svg>");
    archive(
        vec![
            ("curves.tsv".into(), fits.into_inner()?),
            ("observations.tsv".into(), obs.into_inner()?),
            ("curves.svg".into(), svg.into_bytes()),
        ],
        out,
    )
}
