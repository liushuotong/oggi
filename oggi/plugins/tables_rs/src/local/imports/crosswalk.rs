// An annotation join. Keep source identifiers and matrix text intact.
use super::*;

struct Entry<'a> {
    id: &'a str,
    alternate: &'a str,
    block: &'a str,
}

fn catalog(s: &str) -> Result<(&str, Vec<Entry<'_>>)> {
    if !s.trim_start().starts_with("MEME version ") || s.contains('\0') {
        return Err("Expected a text MEME catalog".into());
    }
    let mut starts = Vec::new();
    let mut offset = 0;
    let mut ids = BTreeSet::new();
    for line in s.split_inclusive('\n') {
        let mut parts = line.split_whitespace();
        if parts.next() == Some("MOTIF") {
            let id = parts.next().ok_or("Missing motif identifier")?;
            if !ids.insert(id) {
                return Err(format!("Duplicate motif ID: {id}").into());
            }
            let alt = parts.next().unwrap_or("");
            if parts.next().is_some() {
                return Err("Expected MOTIF id [alternate]".into());
            }
            starts.push((offset, id, alt));
        }
        offset += line.len();
    }
    let header = &s[..starts.first().ok_or("No MOTIF entries")?.0];
    let mut entries = Vec::new();
    for (i, &(start, id, alternate)) in starts.iter().enumerate() {
        let block = &s[start..starts.get(i + 1).map_or(s.len(), |r| r.0)];
        let mut lines = block.lines().map(str::trim);
        let meta = lines
            .find_map(|l| l.strip_prefix("letter-probability matrix:"))
            .ok_or("Missing probability matrix")?;
        let dimensions = meta.replace('=', " ");
        let words: Vec<_> = dimensions.split_whitespace().collect();
        let size = |key: &str| {
            words
                .windows(2)
                .find(|x| x[0] == key)
                .and_then(|x| x[1].parse::<usize>().ok())
                .filter(|&x| x > 0)
                .ok_or("Invalid MEME dimensions")
        };
        let n = size("alength")?;
        let width = size("w")?;
        for _ in 0..width {
            let row = lines.next().ok_or("Truncated matrix")?;
            let mut total = 0.;
            let mut count = 0;
            for x in row.split_whitespace() {
                let p = x.parse::<f64>()?;
                if !(0.0..=1.0).contains(&p) {
                    return Err("Invalid probability".into());
                }
                total += p;
                count += 1;
            }
            if count != n || (total - 1.0).abs() > 0.001 {
                return Err("Invalid matrix row".into());
            }
        }
        if lines.any(|l| !l.is_empty() && !l.starts_with("URL ") && !l.starts_with('#')) {
            return Err("Unexpected content after matrix".into());
        }
        entries.push(Entry {
            id,
            alternate,
            block,
        });
    }
    Ok((header, entries))
}

type PairSet<'a> = BTreeSet<(&'a str, &'a str)>;

fn validated(pairs: &[Vec<String>]) -> Result<PairSet<'_>> {
    let mut unique = PairSet::new();
    for pair in pairs {
        let (a, b) = (pair[0].as_str(), pair[1].as_str());
        if a.chars()
            .chain(b.chars())
            .any(|c| c.is_whitespace() || c.is_control())
            || !unique.insert((a, b))
        {
            return Err("Duplicate pair or whitespace/control character in identifier".into());
        }
    }
    Ok(unique)
}

#[derive(Default)]
struct Summary {
    kept: usize,
    added: usize,
    removed: usize,
    old_hits: usize,
    new_hits: usize,
    missing: usize,
    multiple: usize,
}

// Each catalog entry has exactly one key. Distinct sources for a target
// therefore contribute disjoint sets of entries under either key mode.
fn compare(
    current: &PairSet<'_>,
    previous: &PairSet<'_>,
    index: &BTreeMap<&str, Vec<usize>>,
) -> Result<(Vec<u8>, Vec<u8>)> {
    let mut changes = writer();
    changes.write_record(["source", "target", "status", "catalog_entries"])?;
    let mut groups = BTreeMap::new();
    for &(a, b) in current.union(previous) {
        let row: &mut Summary = groups.entry(b).or_default();
        let n = index.get(a).map_or(0, Vec::len);
        let old = previous.contains(&(a, b));
        let new = current.contains(&(a, b));
        if old {
            row.old_hits += n;
        }
        if new {
            row.new_hits += n;
            row.missing += usize::from(n == 0);
            row.multiple += usize::from(n > 1);
        }
        let status = if !new {
            row.removed += 1;
            "removed"
        } else if !old {
            row.added += 1;
            "added"
        } else {
            row.kept += 1;
            "retained"
        };
        changes.serialize((a, b, status, n))?;
        if changes.get_ref().len() > 128 << 20 {
            return Err("Pair comparison too large".into());
        }
    }
    let mut report = writer();
    report.write_record([
        "target",
        "status",
        "previous_sources",
        "current_sources",
        "retained",
        "added",
        "removed",
        "previous_entries",
        "current_entries",
        "current_unmatched_sources",
        "current_multi_entry_sources",
    ])?;
    for (target, r) in groups {
        let before = r.kept + r.removed;
        let after = r.kept + r.added;
        let status = if before == 0 {
            "added"
        } else if after == 0 {
            "removed"
        } else if r.added + r.removed == 0 {
            "unchanged"
        } else {
            "changed"
        };
        report.serialize((
            target, status, before, after, r.kept, r.added, r.removed, r.old_hits, r.new_hits,
            r.missing, r.multiple,
        ))?;
        if report.get_ref().len() > 128 << 20 {
            return Err("Target comparison too large".into());
        }
    }
    Ok((changes.into_inner()?, report.into_inner()?))
}

fn load_catalog(path: &str) -> Result<String> {
    let mut s = String::new();
    const LIMIT: u64 = 128 << 20;
    crate::input(path)?.take(LIMIT + 1).read_to_string(&mut s)?;
    if s.len() as u64 > LIMIT {
        return Err("MEME catalog exceeds 128 MiB".into());
    }
    if s.starts_with('\u{feff}') {
        s.remove(0);
    }
    Ok(s)
}

type Index<'a> = BTreeMap<&'a str, Vec<usize>>;
fn lookup<'a>(entries: &[Entry<'a>], mode: &str) -> Result<Index<'a>> {
    let mut index = Index::new();
    for (i, e) in entries.iter().enumerate() {
        let key = match mode {
            "motif" => e.id,
            "alternate" => e.alternate,
            _ => return Err("Unknown identifier mode".into()),
        };
        if !key.is_empty() {
            index.entry(key).or_default().push(i);
        }
    }
    Ok(index)
}

struct Version<'a> {
    entries: &'a [Entry<'a>],
    index: &'a Index<'a>,
    pairs: &'a PairSet<'a>,
}

impl<'a> Version<'a> {
    // Each source has a disjoint group of primary IDs. Include targets with
    // no hits, and cap the expansion before materializing any large output.
    fn by_target(&self) -> Result<BTreeMap<&'a str, BTreeMap<&'a str, &'a str>>> {
        let mut groups = BTreeMap::new();
        let mut total = 0;
        for &(source, target) in self.pairs {
            let group = groups.entry(target).or_insert_with(BTreeMap::new);
            if let Some(ids) = self.index.get(source) {
                total += ids.len();
                if total > 1_000_000 {
                    return Err("Too many previous annotation links".into());
                }
                for &i in ids {
                    group.insert(self.entries[i].id, source);
                }
            }
        }
        Ok(groups)
    }
}

fn revisions(old: Version<'_>, new: Version<'_>) -> Result<Vec<(String, Vec<u8>)>> {
    let mut ids = BTreeMap::new();
    for entry in old.entries {
        ids.entry(entry.id).or_insert((None, None)).0 = Some(entry);
    }
    for entry in new.entries {
        ids.entry(entry.id).or_insert((None, None)).1 = Some(entry);
    }
    let mut catalog = writer();
    catalog.write_record([
        "motif",
        "previous_alternate",
        "current_alternate",
        "status",
        "body_changed",
    ])?;
    let mut changed = BTreeSet::new();
    for (id, (a, b)) in ids {
        let (status, body) = match (a, b) {
            (Some(x), Some(y)) => {
                let diff = !x.block.trim_end().lines().skip(1).eq(y
                    .block
                    .trim_end()
                    .lines()
                    .skip(1));
                let status = match (x.alternate != y.alternate, diff) {
                    (true, true) => "renamed_modified",
                    (true, false) => "renamed",
                    (false, true) => "modified",
                    (false, false) => "unchanged",
                };
                (status, Some(diff))
            }
            (Some(_), None) => ("removed", None),
            (None, Some(_)) => ("added", None),
            _ => unreachable!(),
        };
        if status != "unchanged" {
            changed.insert(id);
        }
        catalog.serialize((
            id,
            a.map(|e| e.alternate),
            b.map(|e| e.alternate),
            status,
            body,
        ))?;
        if catalog.get_ref().len() > 128 << 20 {
            return Err("Catalog comparison too large".into());
        }
    }
    let before = old.by_target()?;
    let after = new.by_target()?;
    // Count both crossed combinations without expanding their joins.
    let mut counts = BTreeMap::new();
    for &(s, t) in old.pairs {
        counts.entry(t).or_insert([0u64; 2])[0] += new.index.get(s).map_or(0, Vec::len) as u64;
    }
    for &(s, t) in new.pairs {
        counts.entry(t).or_insert([0u64; 2])[1] += old.index.get(s).map_or(0, Vec::len) as u64;
    }
    let mut summary = writer();
    summary.write_record([
        "target",
        "old_table_old_catalog",
        "old_table_new_catalog",
        "new_table_old_catalog",
        "new_table_new_catalog",
        "retained",
        "added",
        "removed",
        "retained_changed",
        "source_changed",
    ])?;
    let mut details = writer();
    details.write_record([
        "target",
        "motif",
        "previous_source",
        "current_source",
        "status",
        "catalog_changed",
    ])?;
    let empty = BTreeMap::new();
    for (target, [on, no]) in counts {
        let a = before.get(target).unwrap_or(&empty);
        let b = after.get(target).unwrap_or(&empty);
        let (mut retained, mut revised, mut moved) = (0, 0, 0);
        for id in a.keys().chain(b.keys()).copied().collect::<BTreeSet<_>>() {
            let (left, right) = (a.get(id), b.get(id));
            let status = match (left, right) {
                (Some(l), Some(r)) => {
                    retained += 1;
                    revised += usize::from(changed.contains(id));
                    moved += usize::from(l != r);
                    "retained"
                }
                (Some(_), None) => "removed",
                _ => "added",
            };
            details.serialize((target, id, left, right, status, changed.contains(id)))?;
            if details.get_ref().len() > 128 << 20 {
                return Err("Annotation comparison too large".into());
            }
        }
        summary.serialize((
            target,
            a.len(),
            on,
            no,
            b.len(),
            retained,
            b.len() - retained,
            a.len() - retained,
            revised,
            moved,
        ))?;
        if summary.get_ref().len() > 128 << 20 {
            return Err("Revision summary too large".into());
        }
    }
    Ok(vec![
        ("catalog-changes.tsv".into(), catalog.into_inner()?),
        ("annotation-changes.tsv".into(), details.into_inner()?),
        ("revision-summary.tsv".into(), summary.into_inner()?),
    ])
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let s = load_catalog(field(v, "catalog")?)?;
    let (header, entries) = catalog(&s)?;
    let mode = field(v, "key")?;
    let index = lookup(&entries, mode)?;
    let pairs = rows(path, &["source", "target"])?;
    let unique = validated(&pairs)?;
    let mut sources = BTreeMap::new();
    let mut targets = BTreeMap::new();
    for &(a, b) in &unique {
        *sources.entry(a).or_insert(0usize) += 1;
        *targets.entry(b).or_insert(0usize) += 1;
    }
    let mut selected = BTreeSet::new();
    let mut links = writer();
    links.write_record([
        "source",
        "target",
        "motif",
        "alternate",
        "motifs_for_source",
        "targets_for_source",
        "sources_for_target",
    ])?;
    let mut missing = writer();
    missing.write_record(["source", "target"])?;
    let mut count = 0;
    for pair in &pairs {
        let (a, b) = (pair[0].as_str(), pair[1].as_str());
        if let Some(hits) = index.get(a) {
            for &i in hits {
                count += 1;
                if count > 1_000_000 || links.get_ref().len() > 128 << 20 {
                    return Err("Expanded annotation table too large".into());
                }
                let e = &entries[i];
                links.serialize((a, b, e.id, e.alternate, hits.len(), sources[a], targets[b]))?;
                selected.insert(i);
            }
        } else {
            missing.write_record(pair)?;
        }
    }
    let mut library = String::from(header);
    let mut unused = writer();
    unused.write_record(["motif", "alternate"])?;
    for (i, e) in entries.iter().enumerate() {
        if selected.contains(&i) {
            library.push_str(e.block);
        } else {
            unused.write_record([e.id, e.alternate])?;
        }
    }
    let mut files = vec![
        ("annotations.tsv".into(), links.into_inner()?),
        ("unmatched.tsv".into(), missing.into_inner()?),
        ("unused.tsv".into(), unused.into_inner()?),
    ];
    if !selected.is_empty() {
        files.push(("selected.meme".into(), library.into_bytes()));
    }
    let prior_rows = v["other"]
        .as_str()
        .filter(|s| !s.is_empty())
        .map(|other| rows(other, &["source", "target"]))
        .transpose()?;
    let prior = prior_rows.as_deref().map(validated).transpose()?;
    if let Some(previous) = &prior {
        let (changes, report) = compare(&unique, previous, &index)?;
        files.push(("pair-changes.tsv".into(), changes));
        files.push(("target-changes.tsv".into(), report));
    }
    if let Some(path) = v["previous-catalog"].as_str().filter(|s| !s.is_empty()) {
        let old_text = load_catalog(path)?;
        let (_, old_entries) = catalog(&old_text)?;
        let old_index = lookup(&old_entries, mode)?;
        files.extend(revisions(
            Version {
                entries: &old_entries,
                index: &old_index,
                pairs: prior.as_ref().unwrap_or(&unique),
            },
            Version {
                entries: &entries,
                index: &index,
                pairs: &unique,
            },
        )?);
    }
    if v["review-details"] == true {
        crate::local::review::mapping(&mut files)?;
    }
    if v["report-audit"] == true {
        crate::local::review::audit::aliases(&mut files)?;
    }
    archive(files, out)
}
