//! Review candidate labels among the best *reported* local matches.
use super::*;
use crate::local::diamond;

#[derive(Default)]
struct Best {
    bits: f64,
    evalue: f64,
    targets: BTreeSet<String>,
}
impl Best {
    fn consider(&mut self, target: &str, bits: f64, evalue: f64) {
        if self.targets.is_empty()
            || bits > self.bits
            || (bits == self.bits && evalue < self.evalue)
        {
            self.targets.clear();
            self.bits = bits;
            self.evalue = evalue;
        }
        if bits == self.bits && evalue == self.evalue {
            self.targets.insert(target.into());
        }
    }
}

pub(super) fn report(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let reference = field(v, "reference")?;
    let hits = v["hits"].as_str().filter(|s| !s.is_empty());
    if reference.is_empty() || v["fetch"] == true || (v["diamond"] == true) == hits.is_some() {
        return Err("Expected local reference and exactly one of diamond or hits".into());
    }
    let comparison = match hits {
        Some(src) => diamond::replay(v, path, src)?,
        None => diamond::compare(v, path, None)?,
    };
    let labels = if let Some(mapping) = v["mapping"].as_str().filter(|s| !s.is_empty()) {
        read_annotations(mapping)?
    } else {
        let mut labels = BTreeMap::new();
        for (header, _) in crate::files::read_fasta(reference, true)? {
            if let Some((id, desc)) = header.split_once(char::is_whitespace) {
                let desc = desc.trim();
                if !desc.is_empty() {
                    labels.insert(id.to_owned(), BTreeSet::from([desc.to_owned()]));
                }
            }
        }
        labels
    };
    let mut queries = BTreeMap::new();
    let mut summary = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(comparison.summary.as_slice());
    for row in summary.records() {
        queries.insert(row?[0].to_owned(), Best::default());
    }
    // Both paths have already checked IDs, coordinates and finite scores.
    for row in BufReader::new(File::open(&comparison.path)?).lines() {
        let row = row?;
        let fields: Vec<_> = row.split('\t').collect();
        if fields.len() != 12 {
            return Err("Invalid hit".into());
        }
        queries.get_mut(fields[0]).ok_or("Unknown query")?.consider(
            fields[1],
            num(fields[11])?,
            num(fields[10])?,
        );
    }
    let (mut annotations, mut review, mut evidence) = (writer(), writer(), writer());
    annotations.write_record(["id", "annotation"])?;
    review.write_record(["query", "status", "best_targets", "assigned_labels"])?;
    evidence.write_record([
        "query",
        "target",
        "bitscore",
        "evalue",
        "annotations_json",
        "status",
    ])?;
    for (id, best) in queries {
        let n = best.targets.len();
        let mut known = best.targets.iter().filter_map(|t| labels.get(t));
        let first = known.next();
        let status = if n == 0 {
            "no_hit"
        } else if first.is_none() {
            "unannotated"
        } else if known.any(|l| Some(l) != first) {
            "conflict"
        } else if best.targets.iter().any(|t| !labels.contains_key(t)) {
            "incomplete"
        } else if n == 1 {
            "matched"
        } else {
            "consensus"
        };
        let assigned = first.filter(|_| matches!(status, "matched" | "consensus"));
        review.write_record([
            &id,
            status,
            &n.to_string(),
            &assigned.map_or(0, BTreeSet::len).to_string(),
        ])?;
        if let Some(values) = assigned {
            for label in values {
                annotations.write_record([&id, label])?;
            }
        } else {
            annotations.write_record([id.as_str(), ""])?;
        }
        for target in best.targets {
            let notes = serde_json::to_string(&labels.get(&target).cloned().unwrap_or_default())?;
            evidence.write_record([
                &id,
                target.as_str(),
                &best.bits.to_string(),
                &best.evalue.to_string(),
                &notes,
                status,
            ])?;
            if evidence.get_ref().len() > 128 * 1024 * 1024 {
                return Err("Annotation evidence exceeds 128 MiB".into());
            }
        }
    }
    let mut files = comparison.files()?;
    files.extend([
        ("annotations.tsv".into(), annotations.into_inner()?),
        ("review.tsv".into(), review.into_inner()?),
        ("evidence.tsv".into(), evidence.into_inner()?),
    ]);
    archive(files, out)
}
