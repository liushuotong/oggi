// WGDI retain and pindex use different window grids. Both preserve the input
// row order within each chromosome, with a right-exclusive upper bound.
use super::*;
pub(super) const COLORS: [&str; 12] = [
    "#006b73", "#c54632", "#514fa3", "#a66a00", "#2b69b1", "#953460", "#49822e", "#76442a",
    "#397eaa", "#9053ae", "#4e525e", "#b43075",
];
struct Row {
    id: String,
    order: u64,
    bits: u16,
}
pub(super) fn present(s: &str) -> Result<bool> {
    match s.trim() {
        "" | "." | "NA" | "NaN" | "N/A" | "NULL" | "null" | "nan" | "<NA>" | "None" | "#N/A"
        | "#NA" | "-NaN" | "-nan" | "n/a" => Ok(false),
        x if x.chars().any(|c| c.is_alphanumeric() || c == '_') => Ok(true),
        _ => Err("Expected alignment identifiers or '.' gaps".into()),
    }
}
type Counts = [usize; 3];
fn fraction(sum: &[usize], i: usize, width: usize) -> f64 {
    let l = i.saturating_sub(width);
    let r = (i + width).min(sum.len() - 1);
    (sum[r] - sum[l]) as f64 / (r - l) as f64
}
pub(in crate::local::imports) fn retention(
    v: &Value,
    path: &str,
    lens: &Lens,
    gff: &str,
    out: &mut impl Write,
) -> Result<()> {
    archive(analyze(v, crate::input(path)?, lens, gff)?, out)
}
pub(super) fn analyze(
    v: &Value,
    source: impl std::io::Read,
    lens: &Lens,
    gff: &str,
) -> Result<Vec<(String, Vec<u8>)>> {
    let genes = genes(gff, lens, false)?;
    let width = |key: &str| {
        v[key]
            .as_u64()
            .filter(|n| (1..=1000000).contains(n))
            .map(|n| n as usize)
            .ok_or("Invalid WGDI window size")
    };
    let step = width("retain-step")?;
    let gap = width("index-gap")?;
    let floor = v["index-retention"]
        .as_f64()
        .filter(|x| (0.0..=1.).contains(x))
        .ok_or("Invalid retention threshold")?;
    let diff = v["index-diff"]
        .as_f64()
        .filter(|x| (0.0..=0.5).contains(x))
        .ok_or("Invalid difference threshold")?;
    let neutral = v["include-neutral"] == true;
    let mut reader = csv::ReaderBuilder::new()
        .has_headers(false)
        .from_reader(source);
    let mut rows = vec![];
    let mut by_chr: BTreeMap<&str, Vec<usize>> = BTreeMap::new();
    let mut ids = BTreeSet::new();
    let mut cols = 0;
    let mut bytes = 0;
    for result in reader.records() {
        let rec = result?;
        bytes += rec.as_slice().len();
        if !(2..=13).contains(&rec.len()) || bytes > 64 << 20 || rows.len() >= 250000 {
            return Err("Expected 1–12 alignment columns, at most 250000 rows and 64 MiB".into());
        }
        cols = rec.len() - 1;
        let id = rec[0].trim();
        let g = genes.get(id).ok_or("Unknown reference ID in alignment")?;
        if !ids.insert(id.to_owned()) {
            return Err("Duplicate alignment reference ID".into());
        }
        let mut bits = 0u16;
        for (j, x) in rec.iter().skip(1).enumerate() {
            bits |= u16::from(present(x)?) << j;
        }
        by_chr.entry(g.chr).or_default().push(rows.len());
        rows.push(Row {
            id: id.into(),
            order: g.order,
            bits,
        });
    }
    if rows.is_empty() || by_chr.len() > 200 || rows.len() * cols > 2000000 {
        return Err(
            "Expected nonempty alignment, at most 200 chromosomes and 2000000 cells".into(),
        );
    }
    let mut matrix = vec![vec![0.; cols]; rows.len()];
    let mut grouped = vec![];
    let mut window_table = writer();
    let mut head = vec![
        "chromosome".to_owned(),
        "center_row".into(),
        "first_row".into(),
        "last_row".into(),
    ];
    head.extend((1..=cols).map(|i| format!("Sub_{i}")));
    window_table.write_record(head)?;
    let mut fig = svg(
        "WGDI · Retention by reference order",
        1000,
        110 + by_chr.len() * 156,
    );
    for (j, color) in COLORS.iter().take(cols).enumerate() {
        let x = 88 + 143 * (j % 6);
        let y = 64 + 22 * (j / 6);
        write!(
            fig,
            r#"<path d="M{x} {y}h24" stroke="{color}" stroke-width="3"/><text x="{}" y="{}">Sub_{}</text>"#,
            x + 31,
            y + 4,
            j + 1
        )?;
    }
    let mut ordered: Vec<_> = by_chr.iter().collect();
    ordered.sort_by_key(|(chr, _)| lens[**chr].2);
    let longest = by_chr.keys().map(|c| lens[*c].1).max().unwrap().max(2);
    for (panel, (&chr, indices)) in ordered.into_iter().enumerate() {
        let n = indices.len();
        let y = 110 + panel * 156;
        write!(
            fig,
            r##"<rect x="89" y="{y}" width="871" height="106" fill="#f2f6f8"/><path d="M89 {}h871" stroke="#cadbe0"/><text x="78" y="{}" text-anchor="end">1</text><text x="78" y="{}" text-anchor="end">0</text><text x="89" y="{}">{} · {n} rows</text><text x="960" y="{}" text-anchor="end">Order 1–{longest}</text>"##,
            y + 53,
            y + 5,
            y + 106,
            y + 128,
            xml(chr),
            y + 128
        )?;
        let mut windows = vec![vec![0.; cols]; n.div_ceil(2 * gap)];
        for j in 0..cols {
            let mut prefix = vec![0usize; n + 1];
            for (i, &idx) in indices.iter().enumerate() {
                prefix[i + 1] = prefix[i] + usize::from((rows[idx].bits >> j) & 1);
            }
            for (k, r) in windows.iter_mut().enumerate() {
                r[j] = fraction(&prefix, k * 2 * gap, gap)
            }
            let c = COLORS[j];
            write!(
                fig,
                r#"<polyline fill="none" stroke="{c}" stroke-width="1.7" points=""#
            )?;
            for (i, &idx) in indices.iter().enumerate() {
                let val = fraction(&prefix, i, step);
                matrix[idx][j] = val;
                let x = 89. + 871. * (rows[idx].order - 1) as f64 / (longest - 1) as f64;
                let py = y as f64 + 106. * (1. - val);
                write!(fig, "{x:.2},{py:.2} ")?;
                if n == 1 {
                    write!(fig, "{:.2},{py:.2} ", x + 1.)?;
                }
            }
            fig.push_str("\"/>");
        }
        for (k, r) in windows.iter().enumerate() {
            let i = k * 2 * gap;
            window_table.serialize((chr, i + 1, i.saturating_sub(gap) + 1, (i + gap).min(n), r))?;
        }
        grouped.push((chr, windows));
    }
    grouped.sort_by_key(|x| x.0);
    let mut retain = writer();
    for (r, values) in rows.iter().zip(&matrix) {
        retain.serialize((&r.id, values))?;
    }
    let mut pairs = writer();
    pairs.write_record(["sub1", "sub2", "divergence", "denominator", "pindex"])?;
    let mut detail = writer();
    detail.write_record([
        "sub1",
        "sub2",
        "chromosome",
        "first_high",
        "second_high",
        "no_difference",
        "total",
    ])?;
    let mut legacy = csv::Writer::from_writer(Vec::new());
    let mut total = 0.;
    let mut npairs = 0;
    for a in 0..cols {
        for b in a + 1..cols {
            let mut records = Vec::new();
            let mut sums: Counts = [0; 3];
            let mut diver = 0;
            for (chr, windows) in &grouped {
                let mut counts: Counts = [0; 3];
                for row in windows {
                    let (x, y) = (row[a], row[b]);
                    let delta = if x < floor || y < floor || x + y == 0. {
                        0.
                    } else {
                        (x - y) / (x + y) * 0.5
                    };
                    counts[if delta > diff {
                        0
                    } else if -delta > diff {
                        1
                    } else {
                        2
                    }] += 1;
                }
                for j in 0..3 {
                    sums[j] += counts[j];
                }
                diver += counts[0].abs_diff(counts[1]);
                detail.serialize((a + 1, b + 1, chr, counts, windows.len()))?;
                records.push((*chr, counts));
            }
            let denominator = sums[0] + sums[1] + if neutral { sums[2] } else { 0 };
            let ratio = if denominator == 0 {
                0.
            } else {
                diver as f64 / denominator as f64
            };
            pairs.serialize((a + 1, b + 1, diver, denominator, ratio))?;
            total += ratio;
            npairs += 1;
            records.insert(0, ("Total", sums));
            legacy
                .write_record(std::iter::once("Chromosome").chain(records.iter().map(|r| r.0)))?;
            for (j, label) in [
                format!("Sub_{}", a + 1),
                format!("Sub_{}", b + 1),
                "No_diff".into(),
                "Total".into(),
            ]
            .iter()
            .enumerate()
            {
                let mut line = vec![label.clone()];
                for (_, counts) in &records {
                    let n = counts.iter().sum::<usize>();
                    let (num, den) = if j == 3 {
                        (n, sums.iter().sum::<usize>())
                    } else {
                        (counts[j], n)
                    };
                    line.push(format!("{num}({:.2}%)", num as f64 / den as f64 * 100.));
                }
                legacy.write_record(line)?;
            }
        }
    }
    let mut summary = writer();
    summary.write_record([
        "rows",
        "chromosomes",
        "columns",
        "pairs",
        "include_neutral",
        "pindex",
    ])?;
    summary.serialize((
        rows.len(),
        by_chr.len(),
        cols,
        npairs,
        neutral,
        (npairs > 0).then(|| total / npairs as f64),
    ))?;
    Ok(vec![
        ("retain.tsv".into(), retain.into_inner()?),
        ("retain.svg".into(), finish(fig)),
        ("windows.tsv".into(), window_table.into_inner()?),
        ("pindex.csv".into(), legacy.into_inner()?),
        ("chromosomes.tsv".into(), detail.into_inner()?),
        ("pairs.tsv".into(), pairs.into_inner()?),
        ("summary.tsv".into(), summary.into_inner()?),
    ])
}
