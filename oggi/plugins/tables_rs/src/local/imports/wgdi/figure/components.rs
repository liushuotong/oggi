use super::*;

// Integrate A exp(-((x-c)/w)^2). Subtract complementary tails on
// either side of the center, avoiding 1 - 1 for distant components.
fn area([a, c, w]: [f64; 3], lo: f64, hi: f64) -> Option<f64> {
    let l = (lo - c) / w;
    let r = (hi - c) / w;
    let span = (hi - lo) / w;
    if a == 0. {
        return Some(0.);
    }
    let value = if span < 1e-8 {
        let mid = l + span / 2.;
        a * (-mid.powi(2)).exp() * (hi - lo)
    } else {
        let diff = if l > 0.5 {
            libm::erfc(l) - libm::erfc(r)
        } else if r < -0.5 {
            libm::erfc(-r) - libm::erfc(-l)
        } else {
            libm::erf(r) - libm::erf(l)
        };
        let factor = diff * (std::f64::consts::PI.sqrt() / 2.);
        if factor <= 1. {
            (a * factor) * w
        } else {
            (a * w) * factor
        }
    };
    value.is_finite().then_some(value.max(0.))
}

pub(super) fn report(
    lines: &[Line],
    lo: f64,
    hi: f64,
    title: &str,
    shadow: bool,
) -> Result<(Vec<u8>, Vec<u8>)> {
    let mut table = writer();
    table.write_record([
        "series",
        "component",
        "amplitude",
        "center",
        "width",
        "ks_start",
        "ks_end",
        "area",
        "series_area",
        "area_fraction",
    ])?;
    let mut data = Vec::new();
    for line in lines {
        let areas: Vec<_> = line.components.iter().map(|&p| area(p, lo, hi)).collect();
        let total = areas
            .iter()
            .copied()
            .sum::<Option<f64>>()
            .filter(|v| v.is_finite());
        let mut parts = Vec::new();
        for (i, (&[a, c, w], &mass)) in line.components.iter().zip(&areas).enumerate() {
            let share = mass.zip(total).filter(|(_, t)| *t > 0.).map(|(m, t)| m / t);
            table.serialize((&line.name, i + 1, a, c, w, lo, hi, mass, total, share))?;
            parts.push((a, c, w, mass, share));
        }
        data.push((
            &line.name,
            &line.color,
            dash(&line.style)?,
            line.stroke,
            parts,
            total,
        ));
    }
    let json = serde_json::to_string(&(lo, hi, title, shadow, data))?.replace('<', "\\u003c");
    let html = include_str!("components.html").replace("@DATA@", &json);
    Ok((table.into_inner()?, html.into_bytes()))
}
