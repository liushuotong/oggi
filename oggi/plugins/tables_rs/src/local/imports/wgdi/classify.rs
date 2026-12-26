// Classification of existing blockinfo intervals, using WGDI 0.75's
// half-open coordinates. Never infer new blocks or modify input tables.
use super::*;

pub(super) struct Segment {
    pub(super) start: u64,
    pub(super) end: u64,
    label: i64,
    color: String,
    line: usize,
}
pub(super) type Track = BTreeMap<String, Vec<Segment>>;
pub(super) fn track(path: &str) -> Result<Track> {
    let mut result = Track::new();
    for (i, line) in text(path)?.lines().enumerate() {
        if line.trim().is_empty() {
            continue;
        }
        let fields: Vec<_> = line.split('\t').map(str::trim).collect();
        let [chr, a, b, color, label] = fields.as_slice() else {
            return Err("Expected five columns per ancestor interval".into());
        };
        let (a, b) = (a.parse::<u64>()?, b.parse::<u64>()?);
        if a == b
            || chr.is_empty()
            || chr.len() > 256
            || color.is_empty()
            || color.len() > 80
            || !color
                .bytes()
                .all(|x| x.is_ascii_alphanumeric() || b"#_-. ".contains(&x))
            || i >= 50000
        {
            return Err(format!(
                "Invalid ancestor interval or limit exceeded at line {}",
                i + 1
            )
            .into());
        }
        result.entry(chr.to_string()).or_default().push(Segment {
            start: a.min(b),
            end: a.max(b),
            label: label.parse()?,
            color: color.to_string(),
            line: i + 1,
        });
    }
    if result.is_empty() {
        return Err("Empty ancestor intervals".into());
    }
    Ok(result)
}
#[derive(Default)]
struct Hit<'a> {
    label: i64,
    color: &'a str,
    line: usize,
    overlap: u64,
    fraction: f64,
    ties: usize,
}
fn assign<'a>(
    segments: Option<&'a Vec<Segment>>,
    a: &str,
    b: &str,
    budget: &mut usize,
) -> Result<Hit<'a>> {
    let (a, b) = (a.trim().parse::<u64>()?, b.trim().parse::<u64>()?);
    if a == b {
        return Err("Zero-length classification interval".into());
    }
    let mut best = Hit::default();
    if let Some(rows) = segments {
        *budget = budget
            .checked_sub(rows.len())
            .ok_or("Over 50000000 segment comparisons")?;
        for s in rows {
            let n = s.end.min(a.max(b)).saturating_sub(s.start.max(a.min(b)));
            if n > best.overlap {
                best = Hit {
                    label: s.label,
                    color: &s.color,
                    line: s.line,
                    overlap: n,
                    fraction: n as f64 / a.abs_diff(b) as f64,
                    ties: 1,
                };
            } else if n > 0 && n == best.overlap {
                best.ties += 1;
            }
        }
    }
    Ok(best)
}
pub(in super::super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let left = track(field(v, "ancestor-left")?)?;
    let top = track(field(v, "ancestor-top")?)?;
    let mut reader = csv::Reader::from_reader(crate::input(path)?);
    let mut header: Vec<String> = reader.headers()?.iter().map(String::from).collect();
    if header.iter().collect::<BTreeSet<_>>().len() != header.len()
        || header.iter().any(|h| h.trim().is_empty())
    {
        return Err("Duplicate or empty blockinfo column".into());
    }
    let required = ["chr1", "start1", "end1", "chr2", "start2", "end2"];
    let indices = required.map(|k| header.iter().position(|x| x == k));
    let [Some(c1), Some(a1), Some(b1), Some(c2), Some(a2), Some(b2)] = indices else {
        return Err("Missing blockinfo chromosome or interval columns".into());
    };
    let names = field(v, "class-columns")?
        .split(',')
        .map(str::trim)
        .collect::<Vec<_>>();
    let [x, y] = names.as_slice() else {
        return Err("Expected two class columns".into());
    };
    let targets = [
        x.to_string(),
        y.to_string(),
        format!("{x}_color"),
        format!("{y}_color"),
        "diff".into(),
    ];
    if targets.iter().collect::<BTreeSet<_>>().len() != 5
        || names.iter().any(|n| {
            n.is_empty() || n.len() > 64 || !n.chars().all(|c| c.is_alphanumeric() || c == '_')
        })
    {
        return Err("Invalid or conflicting class columns".into());
    }
    let mut slots = Vec::new();
    for key in targets {
        if let Some(i) = header.iter().position(|h| h == &key) {
            if !matches!(
                key.as_str(),
                "class1" | "class2" | "class1_color" | "class2_color" | "diff"
            ) {
                return Err("Custom class columns must not overwrite existing data".into());
            }
            slots.push(i)
        } else {
            slots.push(header.len());
            header.push(key);
        }
    }
    let mut csv = csv::Writer::from_writer(Vec::new());
    csv.write_record(&header)?;
    let mut audit = writer();
    audit.write_record("record status left_line left_overlap left_fraction left_ties top_line top_overlap top_fraction top_ties".split_whitespace())?;
    let mut budget = 50_000_000;
    let mut counts = BTreeMap::new();
    for (i, row) in reader.records().enumerate() {
        let row = row?;
        if i >= 500000 || row[c1].trim().is_empty() || row[c2].trim().is_empty() {
            return Err("Invalid chromosome or over 500000 blocks".into());
        }
        let l = left.get(&row[c1]);
        let t = top.get(&row[c2]);
        let u = assign(l, &row[a1], &row[b1], &mut budget)?;
        let w = assign(t, &row[a2], &row[b2], &mut budget)?;
        let status = if l.is_none() || t.is_none() {
            "unknown_chromosome"
        } else if v["same-protochromosome"] == true && u.color != w.color {
            "different_color"
        } else if v["same-subgenome"] == true && u.label != w.label {
            "different_class"
        } else {
            let mut values: Vec<_> = row.iter().map(String::from).collect();
            values.resize(header.len(), String::new());
            for (&slot, value) in slots.iter().zip([
                u.label.to_string(),
                w.label.to_string(),
                u.color.to_string(),
                w.color.to_string(),
                w.fraction.to_string(),
            ]) {
                values[slot] = value;
            }
            csv.write_record(values)?;
            if u.line == 0 || w.line == 0 {
                "kept_unassigned"
            } else {
                "kept"
            }
        };
        *counts.entry(status).or_insert(0usize) += 1;
        audit.serialize((
            i + 1,
            status,
            u.line,
            u.overlap,
            u.fraction,
            u.ties,
            w.line,
            w.overlap,
            w.fraction,
            w.ties,
        ))?;
    }
    if counts.is_empty() {
        return Err("Empty blockinfo table".into());
    }
    let mut summary = writer();
    summary.write_record(["status", "blocks"])?;
    for item in counts {
        summary.serialize(item)?
    }
    archive(
        vec![
            ("classified.csv".into(), csv.into_inner()?),
            ("classification.tsv".into(), audit.into_inner()?),
            ("summary.tsv".into(), summary.into_inner()?),
        ],
        out,
    )
}
