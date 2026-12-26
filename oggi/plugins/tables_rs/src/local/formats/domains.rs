//! Project precomputed domain locations onto a local protein collection.
use super::*;
use std::io::Cursor;

type Span = (usize, usize);
type Locations = BTreeMap<String, BTreeSet<Vec<Span>>>;
fn matches(v: &Value, seqs: &BTreeMap<String, String>) -> Result<Locations> {
    let path = field(v, "matches")?;
    let domain = field(v, "domain")?;
    let mut r = if path.to_ascii_lowercase().ends_with(".zip") {
        let mut z = zip::ZipArchive::new(File::open(path)?)?;
        if v["entry-count"].as_u64() != Some(z.len() as u64) {
            return Err("Ambiguous annotation ZIP".into());
        }
        let data = crate::local::archive_text(&mut z, "matches.tsv", &mut (128u64 << 20))?;
        let input: Box<dyn Read> = Box::new(Cursor::new(data.into_bytes()));
        csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .from_reader(input)
    } else {
        tsv(path)?
    };
    let h = r.headers()?.clone();
    let col = |s: &str| crate::columns(&h, s);
    let idx = |s: &str| h.iter().position(|k| k == s);
    let (id, a, b) = (col("id")?, col("start")?, col("end")?);
    let key = match field(v, "by")? {
        "signature" if idx("signature").is_none() => col("entry")?,
        "signature" => col("signature")?,
        "interpro" => col("interpro")?,
        _ => return Err("Unknown domain column".into()),
    };
    let parts = match (idx("location"), idx("fragment")) {
        (Some(l), Some(f)) => Some((l, f, col("entry")?)),
        (None, None) => None,
        _ => return Err("Expected both location and fragment".into()),
    };
    let mut ranges = Locations::new();
    let mut split = BTreeMap::new();
    for row in r.records() {
        let row = row?;
        if &row[key] != domain {
            continue;
        }
        let label = &row[id];
        let seq = seqs
            .get(label)
            .ok_or_else(|| format!("Missing protein ID {label}"))?;
        if let Some(k) = idx("length") {
            if row[k].parse::<usize>()? != seq.len() {
                return Err(format!("Protein length mismatch for {label}").into());
            }
        }
        let span = (row[a].parse::<usize>()?, row[b].parse::<usize>()?);
        if span.0 == 0 || span.1 < span.0 || span.1 > seq.len() {
            return Err(format!("Invalid domain coordinates for {label}").into());
        }
        if let Some((l, f, e)) = parts {
            let loc = row[l].parse::<usize>()?;
            let frag = row[f].parse::<usize>()?;
            if loc == 0 || frag == 0 || row[e].trim().is_empty() {
                return Err("Invalid fragment identity".into());
            }
            let group = split
                .entry((label.to_owned(), row[e].to_owned(), loc))
                .or_insert_with(BTreeMap::new);
            if group.insert(frag, span).is_some_and(|prior| prior != span) {
                return Err("Conflicting fragment coordinates".into());
            }
        } else {
            ranges
                .entry(label.to_owned())
                .or_default()
                .insert(vec![span]);
        }
    }
    for ((id, _, _), group) in split {
        if group.keys().copied().ne(1..=group.len()) {
            return Err("Missing fragment index".into());
        }
        let mut spans: Vec<_> = group.into_values().collect();
        spans.sort_unstable();
        if spans.windows(2).any(|w| w[0].1 >= w[1].0) {
            return Err("Overlapping domain fragments".into());
        }
        ranges.entry(id).or_default().insert(spans);
    }
    if ranges.is_empty() {
        return Err("No matching domain locations".into());
    }
    Ok(ranges)
}
fn length(spans: &[Span]) -> usize {
    spans.iter().map(|(a, b)| b - a + 1).sum()
}
pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let records = crate::files::fasta(path)?;
    let mut order = Vec::new();
    let mut seqs = BTreeMap::new();
    for (id, mut s) in records {
        if s.ends_with('*') {
            s.pop();
        }
        if s.is_empty() || !s.bytes().all(|b| b.is_ascii_alphabetic()) {
            return Err(format!("Expected unaligned protein sequence for {id}").into());
        }
        order.push(id.clone());
        seqs.insert(id, s);
    }
    let mut ranges = matches(v, &seqs)?;
    let policy = field(v, "copies")?;
    let mut audit = writer();
    audit.write_record([
        "protein",
        "domain",
        "copy",
        "segments",
        "residues",
        "status",
        "output_id",
    ])?;
    let domain = field(v, "domain")?;
    let mut fa = Vec::new();
    let mut labels = BTreeSet::new();
    for id in order {
        let Some(group) = ranges.remove(&id) else {
            audit.write_record([&id, domain, "0", "", "0", "not_found", ""])?;
            continue;
        };
        if policy == "strict" && group.len() > 1 {
            return Err(format!("Multiple locations for {id}").into());
        }
        let longest = group.iter().map(|x| length(x)).max().unwrap_or_default();
        let mut emitted = false;
        let multiple = group.len() > 1 && policy == "all";
        for (i, spans) in group.iter().enumerate() {
            let len = length(spans);
            let keep = policy != "longest" || (!emitted && len == longest);
            let name = if !keep {
                String::new()
            } else if multiple {
                format!("{id}__copy{}", i + 1)
            } else {
                id.clone()
            };
            let intervals = spans
                .iter()
                .map(|(a, b)| format!("{a}-{b}"))
                .collect::<Vec<_>>()
                .join(",");
            audit.write_record([
                id.as_str(),
                domain,
                &(i + 1).to_string(),
                &intervals,
                &len.to_string(),
                if keep { "selected" } else { "skipped" },
                &name,
            ])?;
            if keep {
                if !labels.insert(name.clone()) {
                    return Err("Output ID collision".into());
                }
                emitted = true;
                writeln!(fa, ">{name}")?;
                let mut seq = Vec::with_capacity(len);
                for &(a, b) in spans {
                    seq.extend_from_slice(&seqs[&id].as_bytes()[a - 1..b]);
                }
                for line in seq.chunks(60) {
                    fa.write_all(line)?;
                    fa.push(b'\n');
                }
            }
        }
    }
    if v["report"] == true {
        return archive(
            vec![
                ("domains.faa".into(), fa),
                ("locations.tsv".into(), audit.into_inner()?),
            ],
            out,
        );
    }
    out.write_all(&fa)?;
    Ok(())
}
