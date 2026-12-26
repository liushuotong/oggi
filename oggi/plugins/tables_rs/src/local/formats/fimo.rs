// Compare existing report rows only. Never retain matched sequence strings.
use super::*;
#[derive(Default)]
struct Counts {
    rows: usize,
    names: BTreeSet<String>,
    p: Option<f64>,
    q: Option<f64>,
    q_rows: usize,
}
type Summary = BTreeMap<String, Counts>;

fn probability(s: &str) -> Result<f64> {
    let n = num(s)?;
    if !(0.0..=1.).contains(&n) {
        return Err("Invalid FIMO probability".into());
    }
    Ok(n)
}
fn read(path: &str, report: bool) -> Result<Summary> {
    parse(crate::input(path)?, report)
}
fn parse(input: impl Read, report: bool) -> Result<Summary> {
    let mut data = Summary::new();
    let mut reader = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .comment(Some(b'#'))
        .from_reader(input);
    let h = reader.headers()?;
    let [id, name, p] = ["motif_id", "sequence_name", "p-value"].map(|c| crate::columns(h, c));
    let (id, name, p) = (id?, name?, p?);
    let q = h.iter().position(|s| s == "q-value").filter(|_| report);
    for rec in reader.records() {
        let row = rec?;
        let prob = probability(&row[p])?;
        if row[id].trim().is_empty() || row[name].trim().is_empty() {
            return Err("Invalid FIMO record".into());
        }
        let x = data.entry(row[id].to_owned()).or_default();
        x.rows += 1;
        x.names.insert(row[name].to_owned());
        x.p = Some(x.p.unwrap_or(1.).min(prob));
        if let Some(v) = q
            .map(|i| row[i].trim())
            .filter(|v| !matches!(*v, "" | "." | "NA"))
        {
            x.q = Some(x.q.unwrap_or(1.).min(probability(v)?));
            x.q_rows += 1;
        }
    }
    Ok(data)
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let report = v["report"] == true;
    let other = v["other"].as_str().filter(|s| !s.is_empty());
    if v["collection"] == true {
        if report || other.is_some() {
            return Err("Conflicting FIMO modes".into());
        }
        return collection(v, path, out);
    }
    if other.is_some() && !report {
        return Err("--other requires --report".into());
    }
    let a = read(path, report)?;
    let mut summary = writer();
    summary.write_record(["motif", "rows", "distinct_sequences", "min_p"])?;
    for (id, x) in &a {
        summary.write_record([
            id,
            &x.rows.to_string(),
            &x.names.len().to_string(),
            &x.p.unwrap().to_string(),
        ])?;
    }
    if !report {
        out.write_all(&summary.into_inner()?)?;
        return Ok(());
    }
    let b = other
        .map(|p| read(p, true))
        .transpose()?
        .unwrap_or_default();
    let ids: BTreeSet<_> = a.keys().chain(b.keys()).collect();
    if ids.len() > 100000 {
        return Err("Report exceeds 100000 motifs".into());
    }
    let mut counts = writer();
    counts.write_record([
        "motif",
        "source",
        "rows",
        "distinct_sequences",
        "min_p",
        "q_rows",
        "min_q",
    ])?;
    let mut comparison = writer();
    comparison.write_record([
        "motif",
        "status",
        "rows_a",
        "rows_b",
        "shared_names",
        "a_only_names",
        "b_only_names",
        "delta_b_minus_a",
    ])?;
    let mut bubbles = writer();
    bubbles.write_record(["label", "value", "count", "p"])?;
    let mut plot = Vec::new();
    let empty = Counts::default();
    for id in ids {
        let x = a.get(id).unwrap_or(&empty);
        let y = b.get(id).unwrap_or(&empty);
        let shared = x.names.intersection(&y.names).count();
        let status = if other.is_none() {
            "single"
        } else if x.rows == 0 {
            "B_only"
        } else if y.rows == 0 {
            "A_only"
        } else {
            "both"
        };
        if other.is_some() {
            comparison.serialize((
                id,
                status,
                x.rows,
                y.rows,
                shared,
                x.names.len() - shared,
                y.names.len() - shared,
                y.rows as i64 - x.rows as i64,
            ))?;
        }
        for (source, c) in [("A", x), ("B", y)] {
            if let Some(p) = c.p {
                counts.serialize((id, source, c.rows, c.names.len(), p, c.q_rows, c.q))?;
                let label = if other.is_some() {
                    format!("{source} · {id}")
                } else {
                    id.clone()
                };
                bubbles.serialize((label, c.names.len(), c.rows, p))?;
            }
        }
        plot.push((
            id,
            status,
            x.rows,
            y.rows,
            x.names.len(),
            y.names.len(),
            shared,
            x.p,
            y.p,
            x.q,
            y.q,
        ));
    }
    let json = serde_json::to_string(&(other.is_some(), plot))?.replace('<', "\\u003c");
    let html = include_str!("fimo.html").replacen("__DATA__", &json, 1);
    let mut files = vec![
        ("summary.tsv".into(), summary.into_inner()?),
        ("counts.tsv".into(), counts.into_inner()?),
        ("bubbles.tsv".into(), bubbles.into_inner()?),
        ("index.html".into(), html.into_bytes()),
    ];
    if other.is_some() {
        files.push(("comparison.tsv".into(), comparison.into_inner()?))
    }
    archive(files, out)
}

// Retain only aggregate counts. Ordinal labels avoid disclosing archive paths.
#[derive(Default)]
struct Aggregate {
    rows: Vec<usize>,
    names: BTreeSet<String>,
    occurrences: usize,
    missing: usize,
}
fn collection(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let mut z = zip::ZipArchive::new(File::open(path)?)?;
    if v["entry-count"].as_u64() != Some(z.len() as u64) || z.len() > 1024 {
        return Err("Invalid FIMO archive directory".into());
    }
    let mut remaining = 64 * 1024 * 1024u64;
    let mut packed = remaining;
    let mut totals = BTreeMap::<String, Aggregate>::new();
    let mut sources = Vec::new();
    let mut detail = writer();
    detail.write_record([
        "source",
        "motif",
        "rows",
        "distinct_sequences",
        "missing_q",
        "min_p",
        "min_q",
    ])?;
    for i in 0..z.len() {
        let f = z.by_index(i)?;
        if f.enclosed_name().is_none()
            || f.is_symlink()
            || f.name().contains('\\')
            || f.name().split('/').any(|c| c == "..")
        {
            return Err("Unsafe FIMO archive entry".into());
        }
        if f.is_dir() {
            continue;
        }
        let ext = f.name().to_ascii_lowercase();
        if !ext.ends_with(".tsv") && !ext.ends_with(".tsv.gz") {
            return Err("Expected only TSV or TSV.GZ in FIMO archive".into());
        }
        if sources.len() >= 128 {
            return Err("At most 128 FIMO tables".into());
        }
        packed = packed
            .checked_sub(f.size())
            .ok_or("FIMO archive too large")?;
        let source = format!("T{:03}", sources.len() + 1);
        let mut buf = Vec::new();
        if ext.ends_with(".gz") {
            flate2::read::MultiGzDecoder::new(f)
                .take(remaining + 1)
                .read_to_end(&mut buf)?;
        } else {
            f.take(remaining + 1).read_to_end(&mut buf)?;
        }
        remaining = remaining
            .checked_sub(buf.len() as u64)
            .ok_or("Expanded FIMO files exceed 64 MiB")?;
        let data = parse(buf.as_slice(), true).map_err(|e| format!("{source}: {e}"))?;
        let mut rows = 0;
        let mut missing = 0;
        let motifs = data.len();
        for (id, c) in data {
            rows += c.rows;
            missing += c.rows - c.q_rows;
            detail.serialize((
                &source,
                &id,
                c.rows,
                c.names.len(),
                c.rows - c.q_rows,
                c.p,
                c.q,
            ))?;
            let a = totals.entry(id).or_default();
            a.rows.resize(sources.len(), 0);
            a.rows.push(c.rows);
            a.occurrences += c.names.len();
            a.names.extend(c.names);
            a.missing += c.rows - c.q_rows;
        }
        sources.push((source, i + 1, rows, motifs, missing));
        if totals.len() > 100000 || totals.len() * sources.len() > 1_000_000 {
            return Err("FIMO matrix too large".into());
        }
    }
    if sources.is_empty() {
        return Err("No FIMO tables".into());
    }
    let mut inventory = writer();
    inventory.write_record(["source", "archive_index", "rows", "motifs", "missing_q"])?;
    for row in &sources {
        inventory.serialize(row)?;
    }
    let mut matrix = writer();
    matrix.write_record(
        [
            "motif",
            "tables",
            "total_rows",
            "distinct_names",
            "repeated_memberships",
            "missing_q",
        ]
        .into_iter()
        .chain(sources.iter().map(|s| s.0.as_str())),
    )?;
    let mut grid = Vec::new();
    for (id, mut a) in totals {
        a.rows.resize(sources.len(), 0);
        let values = [
            a.rows.iter().filter(|n| **n > 0).count(),
            a.rows.iter().sum(),
            a.names.len(),
            a.occurrences - a.names.len(),
            a.missing,
        ];
        matrix.write_field(&id)?;
        matrix.write_record(values.iter().chain(&a.rows).map(usize::to_string))?;
        grid.push((id, values, a.rows));
    }
    let json = serde_json::to_string(&(sources, grid))?.replace('<', "\\u003c");
    let html = include_str!("collection.html").replacen("__DATA__", &json, 1);
    let mut files = vec![
        ("sources.tsv".into(), inventory.into_inner()?),
        ("counts.tsv".into(), detail.into_inner()?),
        ("matrix.tsv".into(), matrix.into_inner()?),
        ("index.html".into(), html.into_bytes()),
    ];
    if v["review-details"] == true {
        crate::local::review::pairs(&mut files, "fimo")?;
    }
    if v["report-audit"] == true {
        crate::local::review::audit::logs(&mut files)?;
    }
    archive(files, out)
}
