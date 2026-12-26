use super::{number, text, writer, BTreeMap, Exons, Result, Span};
use std::collections::BTreeSet;

#[derive(PartialEq)]
struct Transcript {
    chrom: String,
    start: usize,
    end: usize,
    strand: String,
    kind: String,
    parents: BTreeSet<String>,
    exons: BTreeSet<(usize, usize)>,
}

#[derive(Default)]
pub(super) struct Model {
    pub exons: Exons,
    direct: Exons,
    tx: BTreeMap<String, Transcript>,
}

fn attr<'a>(s: &'a str, key: &str) -> Result<&'a str> {
    let mut values = s.split(';').filter_map(|a| a.trim().strip_prefix(key));
    let value = values
        .next()
        .ok_or_else(|| format!("Missing {key} attribute"))?;
    if values.next().is_some() || value.is_empty() || value.contains(char::is_whitespace) {
        return Err(format!("Invalid or repeated {key} attribute").into());
    }
    Ok(value)
}
fn parents(s: &str) -> Result<BTreeSet<String>> {
    let mut ids = BTreeSet::new();
    for id in attr(s, "Parent=")?.split(',') {
        if id.is_empty() || !ids.insert(id.to_owned()) {
            return Err("Empty or repeated Parent ID".into());
        }
    }
    Ok(ids)
}
fn compatible(a: &str, b: &str) -> bool {
    a == b || matches!(a, "." | "?") || matches!(b, "." | "?")
}
pub(super) fn read(path: &str, genes: &BTreeMap<String, Span>) -> Result<Model> {
    let input = text(path)?;
    let mut model = Model::default();
    let mut pending = Vec::new();
    for line in input.lines().take_while(|s| *s != "##FASTA") {
        if line.starts_with('#') || line.trim().is_empty() {
            continue;
        }
        let f: Vec<_> = line.split('\t').collect();
        if f.len() != 9 {
            return Err("Expected nine GFF3 columns".into());
        }
        if f[2] == "gene" {
            if attr(f[8], "ID=")?.contains(',') {
                return Err("Invalid gene ID".into());
            }
            continue;
        }
        if !matches!(f[2], "mRNA" | "transcript" | "exon") {
            continue;
        }
        let (start, end) = (number(f[3])?, number(f[4])?);
        if start == 0 || start > end || !matches!(f[6], "+" | "-" | "." | "?") {
            return Err("Invalid feature interval or strand".into());
        }
        let ids = parents(f[8])?;
        if f[2] == "exon" {
            pending.push((f[0], start, end, f[6], ids));
            continue;
        }
        let id = attr(f[8], "ID=")?;
        if id.contains(',') || genes.contains_key(id) || model.tx.contains_key(id) {
            return Err("Duplicate or invalid transcript ID".into());
        }
        for parent in &ids {
            let g = genes.get(parent).ok_or("Unknown transcript parent")?;
            if g.chrom != f[0] || start <= g.start || end > g.end || !compatible(&g.strand, f[6]) {
                return Err(format!("Transcript outside parent or strand conflict: {id}").into());
            }
        }
        model.tx.insert(
            id.into(),
            Transcript {
                chrom: f[0].into(),
                start,
                end,
                strand: f[6].into(),
                kind: f[2].into(),
                parents: ids,
                exons: BTreeSet::new(),
            },
        );
    }
    for (chrom, start, end, strand, ids) in pending {
        for id in ids {
            let coords = (start, end);
            if let Some(tx) = model.tx.get_mut(&id) {
                if tx.chrom != chrom
                    || start < tx.start
                    || end > tx.end
                    || !compatible(&tx.strand, strand)
                {
                    return Err(format!("Exon outside transcript or strand conflict: {id}").into());
                }
                tx.exons.insert(coords);
                for parent in &tx.parents {
                    if !compatible(&genes[parent].strand, strand) {
                        return Err("Exon strand conflicts with gene".into());
                    }
                    model
                        .exons
                        .entry(parent.clone())
                        .or_default()
                        .insert(coords);
                }
            } else {
                let g = genes.get(&id).ok_or("Unknown exon parent")?;
                if g.chrom != chrom
                    || start <= g.start
                    || end > g.end
                    || !compatible(&g.strand, strand)
                {
                    return Err("Exon outside gene or strand conflict".into());
                }
                model.direct.entry(id.clone()).or_default().insert(coords);
                model.exons.entry(id).or_default().insert(coords);
            }
        }
    }
    Ok(model)
}

#[derive(Default)]
pub(super) struct Changes {
    pub files: Vec<(String, Vec<u8>)>,
    pub affected: BTreeMap<String, BTreeSet<String>>,
    old: BTreeSet<(String, String)>,
    new: BTreeSet<(String, String)>,
}
impl Changes {
    pub fn membership(&self, tx: &str, gene: &str) -> (bool, bool) {
        let key = (tx.to_owned(), gene.to_owned());
        (self.old.contains(&key), self.new.contains(&key))
    }
}

pub(super) fn compare(a: &Model, b: &Model) -> Result<Changes> {
    let mut changes = Changes::default();
    let mut table = writer();
    table.write_record([
        "id",
        "status",
        "old_parents",
        "new_parents",
        "old_type",
        "new_type",
        "old_chrom",
        "new_chrom",
        "old_start",
        "new_start",
        "old_end",
        "new_end",
        "old_strand",
        "new_strand",
        "old_exons",
        "new_exons",
        "removed_exons",
        "added_exons",
        "changed_fields",
    ])?;
    let mut exons = writer();
    exons.write_record(["parent_type", "parent_id", "status", "start", "end"])?;
    let empty = BTreeSet::new();
    let mut counts = [0usize; 4];
    let labels = ["added", "removed", "changed", "unchanged"];
    let mut reasons = BTreeMap::<&str, usize>::new();
    let mut links = BTreeMap::<(&str, &str), Vec<&str>>::new();
    for id in a.tx.keys().chain(b.tx.keys()).collect::<BTreeSet<_>>() {
        let (old, new) = (a.tx.get(id), b.tx.get(id));
        let status = match (old, new) {
            (None, _) => 0,
            (_, None) => 1,
            _ if old != new => 2,
            _ => 3,
        };
        counts[status] += 1;
        let mut row = vec![id.clone(), labels[status].into()];
        let fields = |t: &Transcript| {
            [
                t.parents.iter().cloned().collect::<Vec<_>>().join(","),
                t.kind.clone(),
                t.chrom.clone(),
                t.start.to_string(),
                t.end.to_string(),
                t.strand.clone(),
            ]
        };
        let left = old.map(fields).unwrap_or_default();
        let right = new.map(fields).unwrap_or_default();
        let mut changed = Vec::new();
        for (k, (x, y)) in ["parents", "type", "chrom", "start", "end", "strand"]
            .into_iter()
            .zip(left.into_iter().zip(right))
        {
            if status == 2 && x != y {
                changed.push(k);
            }
            row.extend([x, y]);
        }
        let prev = old.map_or(&empty, |t| &t.exons);
        let next = new.map_or(&empty, |t| &t.exons);
        if status == 2 && prev != next {
            changed.push("exons");
        }
        for &k in &changed {
            *reasons.entry(k).or_default() += 1;
        }
        let mut diff = [0usize; 2];
        for (k, (x, y)) in [(prev, next), (next, prev)].into_iter().enumerate() {
            for &(s, e) in x.difference(y) {
                exons.serialize(("transcript", id, ["removed", "added"][k], s, e))?;
                diff[k] += 1;
            }
        }
        row.extend([prev.len(), next.len(), diff[0], diff[1]].map(|x| x.to_string()));
        row.push(changed.join(","));
        table.write_record(row)?;
        if status != 3 {
            for (t, membership) in [(old, &mut changes.old), (new, &mut changes.new)] {
                if let Some(t) = t {
                    for g in &t.parents {
                        changes
                            .affected
                            .entry(g.clone())
                            .or_default()
                            .insert(id.clone());
                        membership.insert((id.clone(), g.clone()));
                    }
                }
            }
        }
        if let (Some(x), Some(y)) = (old, new) {
            if x.parents.len() == 1 && y.parents.len() == 1 {
                links
                    .entry((x.parents.first().unwrap(), y.parents.first().unwrap()))
                    .or_default()
                    .push(id);
            }
        }
    }
    for id in a
        .direct
        .keys()
        .chain(b.direct.keys())
        .collect::<BTreeSet<_>>()
    {
        let (x, y) = (
            a.direct.get(id).unwrap_or(&empty),
            b.direct.get(id).unwrap_or(&empty),
        );
        if x != y {
            changes.affected.entry(id.clone()).or_default();
        }
        for (old, new, label) in [(x, y, "removed"), (y, x, "added")] {
            for &(s, e) in old.difference(new) {
                exons.serialize(("gene", id, label, s, e))?;
            }
        }
    }
    let mut from = BTreeMap::new();
    let mut to = BTreeMap::new();
    for &(x, y) in links.keys() {
        *from.entry(x).or_insert(0usize) += 1;
        *to.entry(y).or_insert(0usize) += 1;
    }
    let mut edges = writer();
    edges.write_record([
        "old_gene",
        "new_gene",
        "pattern",
        "shared_transcripts",
        "transcript_ids",
    ])?;
    for ((x, y), ids) in links {
        let kind = match (from[x], to[y]) {
            (1, 1) if x == y => "retained",
            (1, 1) => "reassigned",
            (1, _) => "many_to_one",
            (_, 1) => "one_to_many",
            _ => "many_to_many",
        };
        edges.serialize((x, y, kind, ids.len(), ids.join(",")))?;
    }
    let mut summary = writer();
    summary.write_record(["metric", "count"])?;
    for (label, count) in labels.into_iter().zip(counts) {
        summary.serialize((label, count))?;
    }
    for (k, n) in reasons {
        summary.serialize((format!("changed_{k}"), n))?;
    }
    changes.files = vec![
        ("transcripts.tsv".into(), table.into_inner()?),
        ("transcript_summary.tsv".into(), summary.into_inner()?),
        ("exon_changes.tsv".into(), exons.into_inner()?),
        ("parent_links.tsv".into(), edges.into_inner()?),
    ];
    Ok(changes)
}
