// Summarize existing annotations. Keep absence of a report distinct from a no-match.
use super::*;
pub(in crate::local) mod catalog;
pub(in crate::local) mod json;
use crate::columns;
mod collection;
mod xml;
type Files = Vec<(String, Vec<u8>)>;
type Span = (u64, u64);
#[derive(Default)]
struct Track {
    expected: Option<(usize, usize, usize)>,
    entries: BTreeMap<String, (String, String, String)>,
    fragments: BTreeMap<(String, usize, usize), Span>,
    locations: BTreeSet<(String, usize)>,
}
#[derive(Default)]
struct Protein {
    length: Option<u64>,
    tracks: BTreeMap<String, Track>,
}
#[derive(Default)]
struct Batch {
    embedded: BTreeMap<String, (String, String)>,
    proteins: BTreeMap<String, Protein>,
    count: usize,
}
fn key(s: &str) -> Result<&str> {
    if s.trim().is_empty() || s.len() > 1024 || s.chars().any(char::is_control) {
        return Err("Invalid annotation ID or source".into());
    }
    Ok(s)
}
fn table(data: &[u8]) -> csv::Reader<&[u8]> {
    csv::ReaderBuilder::new().delimiter(b'\t').from_reader(data)
}
fn union(mut s: Vec<Span>) -> Vec<Span> {
    s.sort_unstable();
    let mut merged: Vec<Span> = Vec::new();
    for (a, b) in s {
        if let Some(t) = merged.last_mut().filter(|t| a <= t.1 + 1) {
            t.1 = t.1.max(b)
        } else {
            merged.push((a, b))
        }
    }
    merged
}
fn width(s: &[Span]) -> u64 {
    s.iter().map(|&(a, b)| b - a + 1).sum()
}
impl Batch {
    fn read(&mut self, summary: &[u8], matches: &[u8]) -> Result<()> {
        self.read_checked(summary, matches, false)
    }
    fn read_checked(&mut self, summary: &[u8], matches: &[u8], allow_empty: bool) -> Result<()> {
        let mut r = table(summary);
        let h = r.headers()?;
        let idx = [
            "id",
            "database",
            "status",
            "entries",
            "locations",
            "fragments",
        ]
        .map(|k| columns(h, k))
        .into_iter()
        .collect::<Result<Vec<_>>>()?;
        let mut declared = BTreeSet::new();
        for row in r.records() {
            let row = row?;
            let [id, db, status, e, l, f] = std::array::from_fn(|i| &row[idx[i]]);
            let sizes = (
                e.parse::<usize>()?,
                l.parse::<usize>()?,
                f.parse::<usize>()?,
            );
            if declared.len() >= 100000
                || status != if sizes.0 == 0 { "no_match" } else { "matched" }
                || !declared.insert((key(id)?.to_owned(), key(db)?.to_owned()))
                || (self.proteins.len() >= 10000 && !self.proteins.contains_key(id))
            {
                return Err("Invalid annotation summary or too many proteins".into());
            }
            let t = self
                .proteins
                .entry(id.into())
                .or_default()
                .tracks
                .entry(db.into())
                .or_default();
            if t.expected.replace(sizes).is_some() {
                return Err("Duplicate protein/database across reports".into());
            }
        }
        if declared.is_empty() && !allow_empty {
            return Err("Empty annotation summary".into());
        }
        let mut r = table(matches);
        let h = r.headers()?;
        let idx = [
            "id", "database", "entry", "type", "name", "interpro", "location", "fragment", "start",
            "end", "length",
        ]
        .map(|k| columns(h, k))
        .into_iter()
        .collect::<Result<Vec<_>>>()?;
        for row in r.records() {
            let row = row?;
            let [id, db, entry, kind, name, ipr, l, f, a, b, len] =
                std::array::from_fn(|i| &row[idx[i]]);
            if !declared.contains(&(id.into(), db.into())) {
                return Err("Undeclared annotation row".into());
            }
            self.insert(
                [id, db, entry, kind, name, ipr],
                (l.parse()?, f.parse()?),
                (a.parse()?, b.parse()?),
                len.parse()?,
            )?;
        }
        Ok(())
    }
    fn insert(
        &mut self,
        fields: [&str; 6],
        (l, f): (usize, usize),
        (a, b): Span,
        len: u64,
    ) -> Result<()> {
        let [id, db, entry, kind, name, ipr] = fields;
        self.count += 1;
        if self.count > 100000
            || (self.proteins.len() >= 10000 && !self.proteins.contains_key(id))
            || l == 0
            || f == 0
            || a == 0
            || a > b
            || b > len
            || len > 1_000_000_000
            || name.len() > 4096
            || kind.len() > 256
            || ipr.len() > 256
        {
            return Err("Invalid annotation coordinates or report limit exceeded".into());
        }
        let p = self.proteins.entry(key(id)?.into()).or_default();
        if p.length.replace(len).is_some_and(|old| old != len) {
            return Err(format!("Conflicting lengths for {id}").into());
        }
        let t = p.tracks.entry(key(db)?.into()).or_default();
        let meta = (kind.to_string(), name.to_string(), ipr.to_string());
        if t.entries
            .entry(key(entry)?.into())
            .or_insert_with(|| meta.clone())
            != &meta
            || t.fragments.insert((entry.into(), l, f), (a, b)).is_some()
        {
            return Err("Duplicate fragment or inconsistent annotation metadata".into());
        }
        t.locations.insert((entry.into(), l));
        Ok(())
    }
    fn scan(&mut self, path: &str) -> Result<()> {
        let mut reader = csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .quoting(false)
            .comment(Some(b'#'))
            .flexible(true)
            .has_headers(false)
            .from_reader(crate::input(path)?);
        let mut seen = BTreeSet::new();
        let mut counts = BTreeMap::new();
        for row in reader.records() {
            let row = row?;
            if row.len() < 11 {
                return Err("Expected at least 11 InterProScan TSV columns".into());
            }
            let (id, db, e) = (&row[0], row[3].to_ascii_lowercase(), &row[4]);
            let (a, b, len) = (row[6].parse()?, row[7].parse()?, row[2].parse()?);
            let ipr = row.get(11).filter(|s| *s != "-").unwrap_or("");
            let k = (id.to_owned(), db.clone(), e.to_owned());
            if !seen.insert((k.clone(), a, b, len, ipr.to_string(), row[5].to_owned())) {
                continue;
            }
            let n = counts.entry(k).or_insert(0);
            *n += 1;
            self.insert(
                [id, &db, e, "signature", &row[5], ipr],
                (*n, 1),
                (a, b),
                len,
            )?;
        }
        if self.count == 0 {
            return Err("Empty InterProScan table".into());
        }
        Ok(())
    }
    fn validate(&self) -> Result<()> {
        for (id, p) in &self.proteins {
            for (db, t) in &p.tracks {
                let sizes = (t.entries.len(), t.locations.len(), t.fragments.len());
                if t.expected.is_some_and(|e| e != sizes) {
                    return Err(format!("Summary mismatch for {id} / {db}").into());
                }
                for (e, l, f) in t.fragments.keys() {
                    if *f != 1 && !t.fragments.contains_key(&(e.clone(), *l, *f - 1))
                        || *l != 1 && !t.locations.contains(&(e.clone(), *l - 1))
                    {
                        return Err("Non-contiguous fragment or location numbering".into());
                    }
                }
            }
        }
        Ok(())
    }
    fn report(self, local: bool) -> Result<Files> {
        let (mut summary, mut detail, mut coverage, mut comparison, mut notes) =
            (writer(), writer(), writer(), writer(), writer());
        summary.write_record([
            "id",
            "database",
            "status",
            "entries",
            "locations",
            "fragments",
        ])?;
        detail.write_record([
            "id", "database", "entry", "type", "name", "interpro", "location", "fragment", "start",
            "end", "length",
        ])?;
        notes.write_record(["id", "annotation"])?;
        coverage.write_record([
            "id",
            "database",
            "status",
            "length",
            "covered",
            "fraction",
            "intervals",
        ])?;
        comparison.write_record([
            "id",
            "smart",
            "interpro",
            "shared",
            "smart_only",
            "interpro_only",
            "union",
            "jaccard",
        ])?;
        self.validate()?;
        let mut data = Vec::new();
        for (id, p) in self.proteins {
            let mut sets = BTreeMap::new();
            let mut tracks = Vec::new();
            for (db, t) in p.tracks {
                let sizes = (t.entries.len(), t.locations.len(), t.fragments.len());
                let status = if sizes.0 == 0 { "no_match" } else { "matched" };
                summary.serialize((&id, &db, status, sizes.0, sizes.1, sizes.2))?;
                let mut bars = Vec::new();
                let mut prev = None;
                for ((e, l, f), &(a, b)) in &t.fragments {
                    let (kind, name, ipr) = &t.entries[e];
                    if prev != Some(e) {
                        notes.serialize((&id, format!("{e} · {name}")))?;
                        prev = Some(e)
                    }
                    detail.serialize((&id, &db, e, kind, name, ipr, l, f, a, b, p.length))?;
                    bars.push(serde_json::json!([e, name, ipr, l, f, a, b]));
                }
                let spans = union(t.fragments.values().copied().collect());
                let n = width(&spans);
                coverage.serialize((
                    &id,
                    &db,
                    status,
                    p.length,
                    n,
                    p.length.map(|len| n as f64 / len as f64),
                    spans.len(),
                ))?;
                tracks.push(serde_json::json!([db, n, bars]));
                sets.insert(db, spans);
                if detail.get_ref().len() > 64 << 20 {
                    return Err("Annotation table exceeds 64 MiB".into());
                }
            }
            let x = sets.get("smart");
            let y = sets.get("interpro");
            let both = x.zip(y).map(|(x, y)| {
                let u = width(&union(x.iter().chain(y).copied().collect()));
                (width(x) + width(y) - u, u)
            });
            comparison.serialize((
                &id,
                x.map(|s| width(s)),
                y.map(|s| width(s)),
                both.map(|v| v.0),
                both.zip(y).map(|(v, spans)| v.1 - width(spans)),
                both.zip(x).map(|(v, spans)| v.1 - width(spans)),
                both.map(|v| v.1),
                both.filter(|v| v.1 > 0).map(|v| v.0 as f64 / v.1 as f64),
            ))?;
            data.push(serde_json::json!([id, p.length, tracks]));
        }
        let json = serde_json::to_string(&data)?.replace('<', "\\u003c");
        let html = include_str!("architecture.html").replace("/*DATA*/", &json);
        let mut files = vec![
            ("coverage.tsv".into(), coverage.into_inner()?),
            ("comparison.tsv".into(), comparison.into_inner()?),
            ("architecture.html".into(), html.into_bytes()),
        ];
        if local {
            files.extend([
                ("summary.tsv".into(), summary.into_inner()?),
                ("matches.tsv".into(), detail.into_inner()?),
                ("annotations.tsv".into(), notes.into_inner()?),
            ]);
        }
        Ok(files)
    }
}
pub(super) fn online(summary: &[u8], matches: &[u8]) -> Result<Files> {
    let mut batch = Batch::default();
    batch.read(summary, matches)?;
    batch.report(false)
}
fn load(v: &Value, path: &str) -> Result<Batch> {
    if json::accepts(path) {
        return json::parse(path);
    }
    let mut batch = Batch::default();
    if path.to_ascii_lowercase().ends_with(".zip") {
        let mut budget = 128u64 << 20;
        for file in
            std::iter::once(path).chain(v["compare-report"].as_str().filter(|s| !s.is_empty()))
        {
            let mut z = zip::ZipArchive::new(File::open(file)?)?;
            let summary = archive_text(&mut z, "summary.tsv", &mut budget)?;
            let matches = archive_text(&mut z, "matches.tsv", &mut budget)?;
            batch.read(summary.as_bytes(), matches.as_bytes())?;
        }
    } else {
        batch.scan(path)?
    }
    Ok(batch)
}
// Keep original signature coordinates and database identity. A missing track
// is not evidence that the corresponding search ran and found no matches.
fn select(batch: &mut Batch, view: &str, extra: &mut Files) -> Result<()> {
    if view == "all" {
        return Ok(());
    }
    if !matches!(view, "smart" | "ipr") {
        return Err("Unknown annotation view".into());
    }
    batch.validate()?;
    let mut log = writer();
    log.write_record([
        "id",
        "view",
        "status",
        "original_entries",
        "selected_entries",
    ])?;
    let mut totals = writer();
    totals.write_record([
        "id",
        "interpro",
        "databases",
        "source_entries",
        "fragments",
        "covered",
        "length",
    ])?;
    for (id, p) in &mut batch.proteins {
        let original: usize = p.tracks.values().map(|t| t.entries.len()).sum();
        let mut spans = BTreeMap::<String, Vec<Span>>::new();
        let mut sources = BTreeMap::<String, BTreeSet<String>>::new();
        let mut counts = BTreeMap::<String, usize>::new();
        if view == "smart" {
            p.tracks.retain(|db, _| db.eq_ignore_ascii_case("smart"));
        } else {
            for (db, t) in &mut p.tracks {
                let direct = db.eq_ignore_ascii_case("interpro");
                t.entries
                    .retain(|_, (_, _, ipr)| direct || !matches!(ipr.as_str(), "" | "-"));
                let mut keys = BTreeMap::new();
                for (e, (_, _, ipr)) in &t.entries {
                    let acc = if direct { e } else { ipr };
                    if !acc
                        .strip_prefix("IPR")
                        .is_some_and(|n| n.len() == 6 && n.bytes().all(|x| x.is_ascii_digit()))
                        || (direct && !matches!(ipr.as_str(), "" | "-") && ipr != e)
                    {
                        return Err("Invalid or conflicting InterPro accession".into());
                    }
                    keys.insert(e, acc);
                    sources.entry(acc.clone()).or_default().insert(db.clone());
                    *counts.entry(acc.clone()).or_default() += 1;
                }
                t.fragments.retain(|(e, _, _), span| {
                    if let Some(acc) = keys.get(e) {
                        spans.entry((*acc).clone()).or_default().push(*span);
                        true
                    } else {
                        false
                    }
                });
                t.locations.retain(|(e, _)| keys.contains_key(e));
                t.expected = None;
            }
            p.tracks
                .retain(|db, t| !t.entries.is_empty() || db.eq_ignore_ascii_case("interpro"));
        }
        let selected: usize = p.tracks.values().map(|t| t.entries.len()).sum();
        let status = if selected > 0 {
            "selected"
        } else if !p.tracks.is_empty() {
            "reported_no_match"
        } else if view == "smart" {
            "source_absent"
        } else {
            "no_explicit_link"
        };
        log.serialize((id, view, status, original, selected))?;
        for (acc, parts) in spans {
            totals.serialize((
                id,
                &acc,
                sources[&acc].len(),
                counts[&acc],
                parts.len(),
                width(&union(parts)),
                p.length,
            ))?;
        }
    }
    batch.proteins.retain(|_, p| !p.tracks.is_empty());
    extra.push(("selection.tsv".into(), log.into_inner()?));
    if view == "ipr" {
        extra.push(("ipr-coverage.tsv".into(), totals.into_inner()?));
    }
    Ok(())
}
pub(in crate::local) fn local(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    if v["report-batch"] == true {
        return collection::run(v, path, out);
    }
    archive(render(v, path)?, out)
}
fn render(v: &Value, path: &str) -> Result<Files> {
    let mut batch = load(v, path)?;
    let mut extra = vec![];
    let mut gaps = super::lookup::Audit::default();
    if path.to_ascii_lowercase().ends_with(".zip") {
        for (file, key) in [
            (path, "entry-count"),
            (
                v["compare-report"].as_str().unwrap_or(""),
                "compare-entries",
            ),
        ] {
            if file.is_empty() {
                continue;
            }
            let checked = super::lookup::load(&v[key], file)?;
            for ((id, db), reason) in checked.pending {
                if batch
                    .proteins
                    .get(&id)
                    .is_some_and(|p| p.tracks.contains_key(&db))
                {
                    continue;
                }
                if gaps
                    .pending
                    .insert((id, db), reason.clone())
                    .is_some_and(|old| old != reason)
                {
                    return Err("Conflicting retry reasons".into());
                }
            }
        }
        for db in ["smart", "interpro"] {
            if gaps.pending.keys().filter(|(_, d)| d == db).count() > 100 {
                return Err("Too many pending IDs for one source".into());
            }
        }
        extra.extend(gaps.combined_files()?);
    }
    let view = v["evidence"].as_str().unwrap_or("all");
    select(&mut batch, view, &mut extra)?;
    let complete = json::accepts(path)
        && batch.proteins.values().all(|p| {
            p.tracks.values().all(|t| {
                t.entries
                    .values()
                    .all(|(_, _, ipr)| ipr.is_empty() || batch.embedded.contains_key(ipr))
            })
        });
    if let Some(list) = v["entry-list"]
        .as_str()
        .filter(|s| !s.is_empty())
        .or_else(|| complete.then_some(""))
    {
        let result = catalog::resolve(&batch, list)?;
        extra.push(("integrated.tsv".into(), result.table));
        extra.push(("links.tsv".into(), result.links));
    }
    let mut files = batch.report(true)?;
    if !gaps.pending.is_empty() {
        let mut links = String::new();
        for db in ["interpro", "smart"] {
            if gaps.pending.keys().any(|(_, d)| d == db) {
                links.push_str(&format!(
                    r#" <a href="retry-{db}.txt" download>{db} 重试清单</a>"#
                ));
            }
        }
        for (name, data) in &mut files {
            if name == "architecture.html" {
                *data=std::str::from_utf8(data)?.replacen("<h1>蛋白结构域与注释覆盖</h1>",&format!(r#"<h1>蛋白结构域与注释覆盖</h1><p id="pending">有 {} 项来源查询未完成。<a href="pending-lookups.tsv" download>查看原因</a>{links}</p>"#,gaps.pending.len()),1).into_bytes();
            }
        }
    }
    if view != "all" {
        let label = if view == "smart" {
            "SMART 来源"
        } else {
            "有明确 InterPro 编号的注释"
        };
        for (name, data) in &mut files {
            if name == "architecture.html" {
                *data=std::str::from_utf8(data)?.replacen("<h1>蛋白结构域与注释覆盖</h1>",&format!("<h1>{label}</h1><p>仅显示筛选后的记录，未显示的来源不代表无匹配。详见 selection.tsv。</p>"),1).into_bytes();
            }
        }
    }
    files.extend(extra);
    Ok(files)
}

pub(in crate::local) fn validate_bundle(summary: &str, matches: &str) -> Result<()> {
    let mut batch = Batch::default();
    batch.read(summary.as_bytes(), matches.as_bytes())?;
    batch.validate()
}
