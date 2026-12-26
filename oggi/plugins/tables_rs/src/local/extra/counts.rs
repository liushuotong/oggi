use super::*;
pub(crate) type Counts = BTreeMap<String, BTreeMap<String, u32>>;
const LIMIT: u64 = 16 << 20;

pub(crate) fn read(v: &Value, path: &str) -> Result<Counts> {
    let input = if path.to_ascii_lowercase().ends_with(".zip") {
        let mut z = zip::ZipArchive::new(std::fs::File::open(path)?)?;
        let reports = z.file_names().any(|n| n == "report-counts.tsv");
        if reports && z.file_names().any(|n| n == "copy-counts.tsv") {
            return Err("Ambiguous count archive".into());
        }
        if v["membership-entries"].as_u64() != Some(z.len() as u64)
            || z.file_names()
                .filter(|n| !matches!(*n, "review-details.html" | "review-details.tsv"))
                .count()
                > if reports { 20 } else { 11 }
        {
            return Err("Invalid count archive directory".into());
        }
        let mut budget = LIMIT;
        crate::local::archive_text(
            &mut z,
            if reports {
                "report-counts.tsv"
            } else {
                "copy-counts.tsv"
            },
            &mut budget,
        )?
    } else {
        if fs::metadata(path)?.len() > LIMIT {
            return Err("Count matrix exceeds 16 MiB".into());
        }
        fs::read_to_string(path)?
    };
    let mut r = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(input.as_bytes());
    let h = r.headers()?.clone();
    let total = h.iter().next_back() == Some("Total");
    let n = h.len().saturating_sub(1 + usize::from(total));
    if !matches!(h.get(0), Some("Orthogroup" | "item")) || !(2..=128).contains(&n) {
        return Err("Expected item or Orthogroup, 2–128 group columns and optional Total".into());
    }
    let names: Vec<_> = h.iter().skip(1).take(n).collect();
    let mut counts = Counts::new();
    let valid = |s: &str| !s.is_empty() && s.trim() == s && !s.chars().any(char::is_control);
    for &g in &names {
        if !valid(g)
            || g.len() > 256
            || g == "Total"
            || counts.insert(g.into(), BTreeMap::new()).is_some()
        {
            return Err("Invalid or duplicate count group".into());
        }
    }
    let mut seen = BTreeSet::new();
    let mut budget = 16usize << 20;
    let mut nonzero = 0;
    for row in r.records() {
        let row = row?;
        let item = &row[0];
        if !valid(item) || !seen.insert(item.to_owned()) {
            return Err("Invalid or duplicate count item".into());
        }
        if seen.len() * n > 3_000_000 {
            return Err("Count matrix exceeds 3000000 cells".into());
        }
        let mut sum = 0u64;
        for (&g, s) in names.iter().zip(row.iter().skip(1)) {
            if s == "NA" {
                return Err("Incomplete report counts (NA). Check report-coverage.tsv before comparing groups".into());
            }
            if !s.bytes().all(|c| c.is_ascii_digit()) {
                return Err("Expected unsigned integer counts".into());
            }
            let x = s.parse::<u32>()?;
            if x > 0 {
                nonzero += 1;
                if nonzero > 250_000 {
                    return Err("Too many nonzero counts".into());
                }
                budget = budget
                    .checked_sub(item.len() + g.len() + 2)
                    .ok_or("Expanded counts exceed 16 MiB")?;
                counts.get_mut(g).unwrap().insert(item.to_owned(), x);
                sum += u64::from(x);
            }
        }
        if sum == 0 || (total && row[n + 1] != sum.to_string()) {
            return Err("Empty count row or incorrect Total".into());
        }
    }
    if counts.values().any(BTreeMap::is_empty) {
        return Err("Each count group needs at least one positive count".into());
    }
    Ok(counts)
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let mut counts = read(v, path)?;
    let mut sets: BTreeMap<String, BTreeSet<String>> = counts
        .iter()
        .map(|(g, x)| (g.clone(), x.keys().cloned().collect()))
        .collect();
    if let Some(list) = v["project-groups"].as_str().filter(|s| !s.is_empty()) {
        crate::memberships::subset(&mut sets, list)?;
        counts.retain(|g, _| sets.contains_key(g));
    }
    let mut pairs = writer();
    pairs.write_record([
        "left",
        "right",
        "shared_items",
        "union_items",
        "sum_min",
        "sum_max",
        "weighted_jaccard",
    ])?;
    let totals: Vec<u64> = counts
        .values()
        .map(|x| x.values().map(|&v| u64::from(v)).sum())
        .collect();
    let mut scores = vec![vec![1.; counts.len()]; counts.len()];
    for (i, (a, x)) in counts.iter().enumerate() {
        for (j, (b, y)) in counts.iter().enumerate().skip(i + 1) {
            let (small, large) = if x.len() < y.len() { (x, y) } else { (y, x) };
            let mut common = 0;
            let mut min = 0u64;
            for (k, u) in small {
                if let Some(w) = large.get(k) {
                    common += 1;
                    min += u64::from(*u.min(w));
                }
            }
            let max = totals[i] + totals[j] - min;
            let score = min as f64 / max as f64;
            scores[i][j] = score;
            scores[j][i] = score;
            pairs.serialize((a, b, common, x.len() + y.len() - common, min, max, score))?;
        }
    }
    if v["cluster-sets"] != true {
        out.write_all(&pairs.into_inner()?)?;
        return Ok(());
    }
    let data = normalized(&counts)?;
    let sparse =
        serde_json::to_string(&counts.values().collect::<Vec<_>>())?.replace('<', "\\u003c");
    cluster::export(
        sets,
        scores,
        pairs.into_inner()?,
        Some((data, sparse)),
        v["review-details"] == true,
        out,
    )
}

pub(crate) fn normalized(counts: &Counts) -> Result<Vec<u8>> {
    let mut table = writer();
    table.write_record(std::iter::once("item").chain(counts.keys().map(String::as_str)))?;
    for item in counts
        .values()
        .flat_map(|g| g.keys())
        .collect::<BTreeSet<_>>()
    {
        table.write_field(item)?;
        for group in counts.values() {
            table.write_field(group.get(item).unwrap_or(&0).to_string())?;
        }
        table.write_record(std::iter::empty::<&str>())?;
    }
    let data = table.into_inner()?;
    if data.len() as u64 > LIMIT {
        return Err("Normalized count matrix exceeds 16 MiB".into());
    }
    Ok(data)
}
