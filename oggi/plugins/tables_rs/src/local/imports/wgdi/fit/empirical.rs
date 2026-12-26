// Keep exact ranks separate from both histogram bins and the fitted curve.
use super::*;

pub(super) fn export(
    sorted: &[f64],
    lo: f64,
    hi: f64,
    cfg: &config::Settings,
    files: &mut Vec<(String, Vec<u8>)>,
) -> Result<()> {
    let n = sorted.len();
    let mut t = writer();
    t.write_record([
        "value",
        "count",
        "below",
        "at_or_below",
        "above",
        "fraction_below",
        "fraction_at_or_below",
    ])?;
    // A vertical segment represents all jumps rounded to the same SVG column.
    let mut columns = [0usize; 811];
    let mut i = 0;
    let mut distinct = 0;
    while i < n {
        let x = sorted[i];
        let mut j = i + 1;
        while j < n && sorted[j] == x {
            j += 1;
        }
        t.serialize((
            x,
            j - i,
            i,
            j,
            n - j,
            i as f64 / n as f64,
            j as f64 / n as f64,
        ))?;
        columns[((x - lo) / (hi - lo) * 810.).round() as usize] = j;
        distinct += 1;
        i = j;
    }
    let bytes = t.into_inner()?;
    if bytes.len() <= 32 << 20 {
        crate::local::review::publish_named(files,
            "经验累计分布",
            "每个不同数值一行。below 不含当前值，at_or_below 包含所有相等值。分母为区间内记录数，筛选只改变显示行。",
            bytes, "fit-ecdf")?;
    } else {
        files.push(("fit-ecdf.tsv".into(), bytes));
    }
    let narrow = hi - lo < 0.001;
    let axis = if narrow {
        format!("Ks − {lo}")
    } else {
        "Ks".into()
    };
    let mut fig = svg("Empirical cumulative distribution", 960, 590);
    write!(
        fig,
        r#"<text x="44" y="77">n = {n} · {distinct} distinct values · P(X ≤ x) · exact ranks in fit-ecdf.tsv</text><text x="505" y="573" text-anchor="middle">{axis}</text>"#
    )?;
    for k in 0..=5 {
        let x = 100 + k * 162;
        let y = 515 - k * 80;
        let offset = (hi - lo) * (k as f64 / 5.);
        let label = if narrow {
            format!("{offset:.3e}")
        } else {
            format!("{:.5}", lo + offset)
        };
        write!(
            fig,
            r##"<path d="M100 {y}h810" stroke="#d6e3e8"/><text x="91" y="{}" text-anchor="end">{}%</text><text x="{x}" y="540" text-anchor="middle">{label}</text>"##,
            y + 4,
            k * 20
        )?;
    }
    fig.push_str(r##"<path fill="none" stroke="#106c64" stroke-width="2.5" d="M100 515"##);
    for (col, rank) in columns.into_iter().enumerate() {
        if rank > 0 {
            write!(
                fig,
                "H{}V{:.4}",
                100 + col,
                515. - 400. * rank as f64 / n as f64
            )?;
        }
    }
    fig.push_str("H910\"/>");
    files.push(("fit-ecdf.svg".into(), finish(cfg.chart(fig))));
    Ok(())
}
