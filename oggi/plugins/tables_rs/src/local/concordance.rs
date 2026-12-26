use super::*;

type Record = (String, String, Option<f64>, Option<f64>);
pub(super) fn class(fc: f64, p: f64, alpha: f64, effect: f64) -> usize {
    if p > alpha || fc.abs() < effect || fc == 0. {
        2
    } else {
        usize::from(fc < 0.)
    }
}
pub(super) fn report(
    alpha: f64,
    effect: f64,
    counts: BTreeMap<String, [usize; 4]>,
    records: Vec<Record>,
    volcano: String,
    out: &mut impl Write,
) -> Result<()> {
    let keys: Vec<_> = counts.keys().collect();
    if keys.len() < 2 {
        return Err("Provide at least two contrasts".into());
    }
    let mut matrix = BTreeMap::new();
    for (name, id, fc, p) in records {
        let i = keys.binary_search(&&name).map_err(|_| "Unknown contrast")?;
        let value = match (fc, p) {
            (Some(f), Some(prob)) => b"UD."[class(f, prob, alpha, effect)],
            _ => b'?',
        };
        matrix.entry(id).or_insert_with(|| vec![b'-'; keys.len()])[i] = value;
        if matrix.len() * keys.len() > 4_000_000 {
            return Err("Comparison matrix exceeds four million cells".into());
        }
    }
    let mut summary = writer();
    summary.write_record(["contrast", "up", "down", "other", "missing", "absent"])?;
    for (key, bins) in &counts {
        summary.serialize((
            key,
            bins[0],
            bins[1],
            bins[2],
            bins[3],
            matrix.len() - bins.iter().sum::<usize>(),
        ))?;
    }
    let mut states = writer();
    states.write_record(std::iter::once("id").chain(keys.iter().map(|s| s.as_str())))?;
    let mut patterns = BTreeMap::new();
    let mut rows = Vec::new();
    for (id, codes) in matrix {
        states.write_record(
            std::iter::once(id.as_str()).chain(codes.iter().map(|c| match c {
                b'U' => "up",
                b'D' => "down",
                b'.' => "other",
                b'?' => "missing",
                _ => "absent",
            })),
        )?;
        let code = String::from_utf8(codes)?;
        *patterns.entry(code.clone()).or_insert(0usize) += 1;
        rows.push((id, code));
    }
    let mut signatures = writer();
    signatures.write_record(["pattern", "count"])?;
    for item in patterns {
        signatures.serialize(item)?
    }
    let mut pairs = writer();
    pairs.write_record([
        "left",
        "right",
        "eligible",
        "excluded",
        "same",
        "opposite",
        "left_only",
        "right_only",
        "neither",
        "jaccard",
    ])?;
    let mut result = Vec::new();
    for (i, a) in keys.iter().enumerate() {
        for (j, b) in keys.iter().enumerate().skip(i + 1) {
            let mut n = [0usize; 6];
            for (_, code) in &rows {
                let (x, y) = (code.as_bytes()[i], code.as_bytes()[j]);
                n[match (x, y) {
                    (b'?' | b'-', _) | (_, b'?' | b'-') => 5,
                    (b'.', b'.') => 4,
                    (b'.', _) => 3,
                    (_, b'.') => 2,
                    _ if x == y => 0,
                    _ => 1,
                }] += 1;
            }
            let eligible = rows.len() - n[5];
            let union = eligible - n[4];
            let score = (union != 0).then(|| (n[0] + n[1]) as f64 / union as f64);
            pairs.serialize((a, b, eligible, n[5], n[0], n[1], n[2], n[3], n[4], score))?;
            result.push((i, j, n, score));
        }
    }
    let json = serde_json::to_string(&(keys, result, rows))?.replace('<', "\\u003c");
    let html = include_str!("concordance.html")
        .replace(
            "@LIMITS@",
            &format!("padj ≤ {alpha} · |log₂FC| ≥ {effect} · 零效应不计入上调或下调"),
        )
        .replace("@DATA@", &json);
    archive(
        vec![
            ("index.html".into(), html.into_bytes()),
            ("volcano.html".into(), volcano.into_bytes()),
            ("groups.tsv".into(), summary.into_inner()?),
            ("states.tsv".into(), states.into_inner()?),
            ("patterns.tsv".into(), signatures.into_inner()?),
            ("pairs.tsv".into(), pairs.into_inner()?),
        ],
        out,
    )
}
