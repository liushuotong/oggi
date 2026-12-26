// Fit the sum to the already sampled KDE. Normalize both axes to keep the
// damped least-squares problem well scaled. Width is WGDI w, not sigma.
use super::Fit;
use nalgebra::{DMatrix, DVector};

fn value(x: f64, p: &[f64]) -> f64 {
    p.as_chunks::<3>()
        .0
        .iter()
        .map(|t| t[0] * (-((x - t[1]) / t[2]).powi(2)).exp())
        .sum()
}

pub(super) fn solve(y: &[f64], lo: f64, hi: f64, k: usize) -> Option<Fit> {
    let n = y.len();
    let dx = 1. / (n - 1) as f64;
    let peak = y.iter().copied().fold(0., f64::max);
    if !peak.is_finite() || peak <= 0. {
        return None;
    }
    let z: Vec<_> = y.iter().map(|v| v / peak).collect();
    // Require distinct observed modes. Do not manufacture a second mode for
    // a single bell, or fit isolated tails below numerical noise.
    let mut modes: Vec<_> = (1..n - 1)
        .filter(|&i| z[i] >= 1e-6 && z[i] > z[i - 1] && z[i] >= z[i + 1])
        .collect();
    modes.sort_by(|&a, &b| z[b].total_cmp(&z[a]));
    if modes.len() < k {
        return None;
    }
    let mut p = Vec::new();
    for &i in &modes[..k] {
        let mut a = i;
        let mut b = i;
        while a > 0 && z[a - 1] > z[i] * 0.5 && z[a - 1] <= z[a] {
            a -= 1
        }
        while b + 1 < n && z[b + 1] > z[i] * 0.5 && z[b + 1] <= z[b] {
            b += 1
        }
        let width = dx * (b - a + 1) as f64 / (2. * std::f64::consts::LN_2.sqrt());
        p.extend([z[i], dx * i as f64, width.max(dx)]);
    }
    let loss = |p: &[f64]| {
        z.iter()
            .enumerate()
            .map(|(i, v)| (v - value(i as f64 * dx, p)).powi(2))
            .sum::<f64>()
    };
    let mut error = loss(&p);
    let mut damping = 1e-3;
    let mut converged = false;
    let m = p.len();
    let mut jac = DMatrix::zeros(n, m);
    let mut residual = DVector::zeros(n);
    for _ in 0..150 {
        for (i, &v) in z.iter().enumerate() {
            let x = i as f64 * dx;
            residual[i] = v;
            for j in (0..m).step_by(3) {
                let u = (x - p[j + 1]) / p[j + 2];
                let e = (-u * u).exp();
                residual[i] -= p[j] * e;
                jac[(i, j)] = e;
                jac[(i, j + 1)] = 2. * u * e * p[j] / p[j + 2];
                jac[(i, j + 2)] = u * jac[(i, j + 1)];
            }
        }
        let mut a = jac.tr_mul(&jac);
        let b = jac.tr_mul(&residual);
        if b.amax() < 1e-10 {
            converged = true;
            break;
        }
        for j in 0..m {
            a[(j, j)] += damping * (a[(j, j)] + 1e-10)
        }
        let delta = a.cholesky()?.solve(&b);
        let next: Vec<_> = p.iter().zip(delta.iter()).map(|(x, d)| x + d).collect();
        if next
            .as_chunks::<3>()
            .0
            .iter()
            .all(|t| t[0] > 0. && (0.0..=1.).contains(&t[1]) && t[2] > dx * 0.5 && t[2] < 2.)
        {
            let candidate = loss(&next);
            if candidate < error {
                converged = error - candidate < 1e-13 * (1. + error);
                error = candidate;
                p = next;
                if converged {
                    break;
                }
                damping = (damping * 0.3).max(1e-12);
                continue;
            }
        }
        damping *= 10.;
        if damping > 1e12 {
            return None;
        }
    }
    if !converged {
        return None;
    }
    let mut parts: Vec<_> = p
        .as_chunks::<3>()
        .0
        .iter()
        .map(|t| [t[0] * peak, lo + t[1] * (hi - lo), t[2] * (hi - lo)])
        .collect();
    parts.sort_by(|a, b| a[1].total_cmp(&b[1]));
    if parts.windows(2).any(|w| w[1][1] - w[0][1] < dx * (hi - lo))
        || parts
            .iter()
            .any(|t| t[0] < peak * 1e-6 || !t[0].is_finite() || t[2] <= 0.)
    {
        return None;
    }
    let pred: Vec<_> = (0..n).map(|i| value(dx * i as f64, &p)).collect();
    let mean = z.iter().sum::<f64>() / n as f64;
    let fitted = pred.iter().sum::<f64>() / n as f64;
    let (mut xy, mut xx, mut yy) = (0., 0., 0.);
    for (a, b) in z.iter().zip(&pred) {
        xy += (a - mean) * (b - fitted);
        xx += (a - mean).powi(2);
        yy += (b - fitted).powi(2);
    }
    let r2 = xy * xy / (xx * yy);
    let curve: Vec<_> = pred.iter().map(|v| v * peak).collect();
    if !r2.is_finite() || curve.iter().any(|v| !v.is_finite()) {
        return None;
    }
    Some(Fit {
        parts,
        r2: r2.min(1.),
        curve,
    })
}
