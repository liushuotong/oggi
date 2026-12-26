// Preserve the distinction between a family assignment and domain-only evidence.
use super::*;
use crate::columns;
use std::path::Path;

#[derive(Default)]
struct Protein {
    entries: BTreeSet<String>,
    families: BTreeMap<String, usize>,
    rows: usize,
    other_sources: BTreeSet<String>,
    expected: Option<(usize, usize)>,
}
fn reader(source: impl Read) -> csv::Reader<impl Read> {
    csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(source)
}
fn inputs(path: &str, proteins: &mut BTreeMap<String, Protein>) -> Result<Box<dyn Read>> {
    if !Path::new(path)
        .extension()
        .is_some_and(|x| x.eq_ignore_ascii_case("zip"))
    {
        return crate::input(path);
    }
    let mut zip = zip::ZipArchive::new(File::open(path)?)?;
    let mut budget = 128u64 << 20;
    let summary = archive_text(&mut zip, "summary.tsv", &mut budget)?;
    let mut r = reader(summary.as_bytes());
    let h = r.headers()?;
    let (id, db, n, f, status) = (
        columns(h, "id")?,
        columns(h, "database")?,
        columns(h, "entries")?,
        columns(h, "fragments")?,
        columns(h, "status")?,
    );
    let mut mixed = false;
    for row in r.records() {
        let row = row?;
        let count = row[n].parse::<usize>()?;
        let fragments = row[f].parse::<usize>()?;
        let key = row[id].trim();
        if key.is_empty()
            || count > fragments
            || (count == 0) != (fragments == 0)
            || &row[status] != if count == 0 { "no_match" } else { "matched" }
        {
            return Err("Expected consistent annotation summary counts".into());
        }
        let protein = proteins.entry(key.to_owned()).or_default();
        if &row[db] == "interpro" {
            if protein.expected.replace((count, fragments)).is_some() {
                return Err("Repeated InterPro summary entry".into());
            }
        } else {
            mixed = true;
            if !protein.other_sources.insert(row[db].to_owned()) {
                return Err("Repeated summary source".into());
            }
        }
    }
    if !proteins.values().any(|p| p.expected.is_some()) {
        return Err("No InterPro assignments or no-match records. A signature alone is not a family assignment".into());
    }
    let matches = archive_text(&mut zip, "matches.tsv", &mut budget)?;
    if mixed || zip.by_name("architecture.html").is_ok() {
        super::interpro::architecture::validate_bundle(&summary, &matches)?;
    }
    Ok(Box::new(std::io::Cursor::new(matches.into_bytes())))
}

fn accession(s: &str) -> bool {
    s.strip_prefix("IPR")
        .is_some_and(|x| x.len() == 6 && x.bytes().all(|b| b.is_ascii_digit()))
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let audit = super::interpro::lookup::load(&v["entry-count"], path)?;
    let mut proteins = BTreeMap::new();
    let mut extra = vec![];
    let catalog = v["entry-list"]
        .as_str()
        .filter(|s| !s.is_empty())
        .or_else(|| super::interpro::architecture::json::accepts(path).then_some(""));
    use super::interpro::architecture::catalog as store;
    let replay = store::replay(v, path, catalog)?;
    let projected = catalog.is_some() || replay.is_some();
    let mut omitted = BTreeMap::new();
    let mut collection = false;
    let input: Box<dyn Read> = if projected {
        let projection = if let Some(saved) = replay {
            if let Some(ids) = saved.ids {
                collection = true;
                extra.push(("report-ids.tsv".into(), ids));
            }
            if let Some(raw) = saved.selection {
                extra.push(("source-selection.tsv".into(), raw));
            }
            omitted = saved.omitted;
            saved.projection
        } else {
            store::load_report(v, path, catalog.unwrap_or(""))?
        };
        for id in omitted.keys() {
            proteins.insert(id.clone(), Protein::default());
        }
        for (id, (count, sources)) in projection.inventory {
            proteins.insert(
                id,
                Protein {
                    expected: count.map(|n| (n, n)),
                    other_sources: sources,
                    ..Default::default()
                },
            );
        }
        extra.push(("links.tsv".into(), projection.links));
        extra.push(("integrated.tsv".into(), projection.table.clone()));
        Box::new(std::io::Cursor::new(projection.table))
    } else {
        inputs(path, &mut proteins)?
    };
    let mut r = reader(input);
    let bundled = !proteins.is_empty();
    let h = r.headers()?;
    let (id, entry, kind, name) = (
        columns(h, "id")?,
        columns(h, "entry")?,
        columns(h, "type")?,
        columns(h, "name")?,
    );
    let db = h.iter().position(|s| s == "database");
    let mut names = BTreeMap::new();
    for row in r.records() {
        let row = row?;
        let (key, acc, category, label) = (
            row[id].trim(),
            row[entry].trim(),
            row[kind].trim().to_ascii_lowercase(),
            row[name].trim(),
        );
        if let Some(i) = db.filter(|&i| bundled && &row[i] != "interpro") {
            // The full mixed report has already passed source-specific checks.
            if !proteins
                .get(key)
                .is_some_and(|p| p.other_sources.contains(&row[i]))
            {
                return Err("Unregistered secondary source".into());
            }
            continue;
        }
        if key.is_empty()
            || label.is_empty()
            || category.is_empty()
            || !accession(acc)
            || db.is_some_and(|i| &row[i] != "interpro")
            || (bundled && proteins.get(key).and_then(|p| p.expected).is_none())
        {
            return Err("Invalid or unmatched InterPro row".into());
        }
        let info = (category.clone(), label.to_string());
        if names.get(acc).is_some_and(|old| old != &info) {
            return Err(format!("Conflicting labels or entry types for {acc}").into());
        }
        names.entry(acc.to_owned()).or_insert(info);
        let p = proteins.entry(key.to_owned()).or_default();
        p.entries.insert(acc.to_owned());
        p.rows += 1;
        if category == "family" {
            *p.families.entry(acc.to_owned()).or_default() += 1
        }
    }
    if proteins.is_empty() {
        return Err("Empty annotation input".into());
    }
    let partial = !audit.pending.is_empty();
    for ((id, _), reason) in audit.pending {
        // A completed second source still carries usable evidence.
        if proteins.entry(id.clone()).or_default().expected.is_none() {
            omitted
                .entry(id)
                .and_modify(|s| *s = "lookup_pending".into())
                .or_insert_with(|| format!("lookup_{reason}"));
        }
    }
    extra.extend(audit.files);
    let target = field(v, "family")?;
    let list = v["family-list"].as_str().unwrap_or("");
    let all = v["require-all"] == true;
    if (!list.is_empty() && !target.is_empty()) || (all && list.is_empty()) {
        return Err("Invalid family selection".into());
    }
    let scoped = v["report-genes"] == true;
    let matrix = scoped || v["matrix"] == true || !list.is_empty();
    let requested: BTreeSet<String> = if !list.is_empty() {
        lines(list)?
    } else if !target.is_empty() {
        BTreeSet::from([target.to_owned()])
    } else {
        names
            .iter()
            .filter(|(_, meta)| meta.0 == "family")
            .map(|(a, _)| a.clone())
            .collect()
    };
    if requested.iter().any(|s| !accession(s)) {
        return Err("Expected one IPR accession per line".into());
    }
    if matrix
        && (requested.len() > 10000 || proteins.len().saturating_mul(requested.len()) > 5_000_000)
    {
        return Err("Family matrix exceeds 10000 columns or 5 million cells".into());
    }
    let mut genes = BTreeMap::new();
    let map = field(v, "gene-map")?;
    let mut by_gene_counts = BTreeMap::<String, (usize, usize)>::new();
    if scoped {
        if !collection || map.is_empty() {
            return Err("Report-scoped genes require a multi-report archive and a mapping".into());
        }
        let mut input = tsv(map)?;
        let header = input.headers()?;
        let [report, original, gene] = [
            columns(header, "report")?,
            columns(header, "original_id")?,
            columns(header, "gene")?,
        ];
        let combined = header.iter().position(|key| key == "id");
        let mut links = writer();
        links.write_record(["id", "report", "original_id", "gene", "original_gene"])?;
        for record in input.records() {
            let row = record?;
            let tag = row[report].trim();
            let raw = row[original].trim();
            let label = row[gene].trim();
            // The scope comes from the verified collection. Never split an
            // original identifier at a colon or infer scope for a plain TSV.
            if tag.len() != 5
                || !tag.starts_with('R')
                || !tag[1..].bytes().all(|c| c.is_ascii_digit())
                || raw.is_empty()
                || label.is_empty()
                || label.chars().any(char::is_control)
            {
                return Err("Invalid report, original ID or gene in mapping".into());
            }
            let id = format!("{tag}:{raw}");
            if !proteins.contains_key(&id) || combined.is_some_and(|i| row[i].trim() != id) {
                return Err("Mapping disagrees with report IDs".into());
            }
            let key = format!("{tag}:{label}");
            if genes.insert(id, key).is_some() {
                return Err("Repeated report and original ID".into());
            }
        }
        if genes.len() != proteins.len() {
            return Err("Incomplete report-scoped mapping".into());
        }
        for (id, gene) in &genes {
            let (tag, raw) = id.split_once(':').ok_or("Missing report prefix")?;
            let (_, label) = gene.split_once(':').ok_or("Missing gene prefix")?;
            links.serialize((id, tag, raw, gene, label))?;
            let count = by_gene_counts.entry(gene.clone()).or_default();
            count.0 += 1;
            count.1 += usize::from(proteins[id].expected.is_some());
        }
        extra.push(("gene-ids.tsv".into(), links.into_inner()?));
    } else if !map.is_empty() {
        for pair in rows(map, &["id", "gene"])? {
            if genes.insert(pair[0].clone(), pair[1].clone()).is_some() {
                return Err("Repeated protein in gene map".into());
            }
        }
        for (id, p) in &proteins {
            let gene = genes.get(id).ok_or("Incomplete protein-to-gene mapping")?;
            if partial {
                let count = by_gene_counts.entry(gene.clone()).or_default();
                count.0 += 1;
                count.1 += usize::from(p.expected.is_some());
            }
        }
    }
    if scoped || (partial && !genes.is_empty()) {
        let mut coverage = writer();
        coverage.write_record(["gene", "records", "known", "unavailable", "status"])?;
        for (g, (n, known)) in by_gene_counts {
            let state = if known == 0 {
                "unavailable"
            } else if known == n {
                "complete"
            } else {
                "partial"
            };
            coverage.serialize((g, n, known, n - known, state))?;
        }
        extra.push(("gene-coverage.tsv".into(), coverage.into_inner()?));
    }
    let mut protein_matrix = writer();
    let mut gene_matrix = writer();
    let mut evidence = writer();
    let mut panel = writer();
    let mut gene_evidence: BTreeMap<&str, (usize, BTreeMap<&str, usize>)> = BTreeMap::new();
    if matrix {
        protein_matrix
            .write_record(std::iter::once("id").chain(requested.iter().map(String::as_str)))?;
        gene_matrix
            .write_record(std::iter::once("gene").chain(requested.iter().map(String::as_str)))?;
        evidence.write_record([
            "id",
            "gene",
            "interpro_status",
            "other_sources",
            "matched",
            "missing",
            "selected",
        ])?;
        panel.write_record([
            "entry",
            "name",
            "status",
            "annotated_proteins",
            "selected_proteins",
        ])?;
    }
    let mut annotated: BTreeMap<&str, usize> = BTreeMap::new();
    let mut counts = writer();
    let mut members = writer();
    let mut review = writer();
    let mut grouped = writer();
    counts.write_record(["entry", "name", "proteins", "genes", "source_rows"])?;
    members.write_record(["entry", "id", "gene", "source_rows"])?;
    review.write_record(["id", "gene", "status", "family_count", "selected_count"])?;
    grouped.write_record(["entry", "gene", "proteins"])?;
    let mut totals: BTreeMap<&str, (usize, usize, BTreeMap<&str, usize>)> = BTreeMap::new();
    for (key, p) in &proteins {
        if p.expected.is_some_and(|e| e != (p.entries.len(), p.rows)) {
            return Err(format!("Summary/detail mismatch for {key}").into());
        }
        let gene = genes.get(key).map(String::as_str);
        let unavailable = bundled && p.expected.is_none();
        let matches = p.families.keys().filter(|k| requested.contains(*k)).count();
        let passes = matches > 0 && (!all || matches == requested.len());
        if matrix {
            let mut values = vec![key.as_str()];
            let mut found = Vec::new();
            let mut missing = Vec::new();
            if let Some(g) = gene {
                let data = gene_evidence.entry(g).or_default();
                data.0 += usize::from(!unavailable);
                for acc in p.families.keys().filter(|k| requested.contains(*k)) {
                    *data.1.entry(acc).or_default() += 1;
                }
            }
            for acc in &requested {
                if unavailable {
                    values.push("NA")
                } else if p.families.contains_key(acc) {
                    values.push("1");
                    found.push(acc.as_str());
                    *annotated.entry(acc).or_default() += 1;
                } else {
                    values.push("0");
                    missing.push(acc.as_str())
                }
            }
            protein_matrix.write_record(values)?;
            let state = if let Some(reason) = omitted.get(key) {
                reason.as_str()
            } else if projected && unavailable {
                "no_ipr_link"
            } else if projected && p.rows > 0 {
                "catalog_link"
            } else if unavailable {
                "not_reported"
            } else if p.rows == 0 {
                "no_match"
            } else {
                "matched"
            };
            evidence.serialize((
                key,
                gene,
                state,
                p.other_sources
                    .iter()
                    .cloned()
                    .collect::<Vec<_>>()
                    .join(","),
                found.join(","),
                missing.join(","),
                passes,
            ))?;
        }
        let mut selected = 0;
        for (acc, &n) in &p.families {
            if !passes || !requested.contains(acc) {
                continue;
            }
            selected += 1;
            members.serialize((acc, key, gene, n))?;
            let (nprot, rows, by_gene) = totals.entry(acc).or_default();
            *nprot += 1;
            *rows += n;
            if let Some(g) = gene {
                *by_gene.entry(g).or_default() += 1;
            }
        }
        let status = if let Some(reason) = omitted.get(key) {
            reason.as_str()
        } else if projected && unavailable {
            "no_ipr_link"
        } else if unavailable {
            "not_reported"
        } else if p.rows == 0 {
            "no_match"
        } else if p.families.is_empty() {
            "no_family"
        } else if selected == 0 {
            "not_selected"
        } else {
            "selected"
        };
        let known = !status.starts_with("lookup_");
        review.serialize((
            key,
            gene,
            status,
            known.then_some(p.families.len()),
            known.then_some(selected),
        ))?;
    }
    if !target.is_empty() && !totals.contains_key(target) {
        return Err("Requested family not present in annotations".into());
    }
    if matrix {
        for acc in &requested {
            let (name, status) = match names.get(acc) {
                Some((kind, label)) if kind == "family" => (label.as_str(), "family"),
                Some((_, label)) => (label.as_str(), "not_family"),
                None => ("", "absent"),
            };
            panel.serialize((
                acc,
                name,
                status,
                annotated.get(acc.as_str()).copied().unwrap_or(0),
                totals.get(acc.as_str()).map(|t| t.0).unwrap_or(0),
            ))?;
        }
        for (g, (known, families)) in gene_evidence {
            let mut row = vec![g.to_string()];
            row.extend(requested.iter().map(|acc| {
                if known == 0 {
                    "NA".into()
                } else {
                    families.get(acc.as_str()).copied().unwrap_or(0).to_string()
                }
            }));
            gene_matrix.write_record(row)?;
        }
    }
    for (acc, (n, rows, by_gene)) in totals {
        counts.serialize((
            acc,
            &names[acc].1,
            n,
            (!genes.is_empty()).then_some(by_gene.len()),
            rows,
        ))?;
        for (g, k) in by_gene {
            grouped.serialize((acc, g, k))?
        }
    }
    let mut files = vec![
        ("families.tsv".into(), counts.into_inner()?),
        ("members.tsv".into(), members.into_inner()?),
        ("proteins.tsv".into(), review.into_inner()?),
    ];
    if !genes.is_empty() {
        files.push(("genes.tsv".into(), grouped.into_inner()?))
    }
    if matrix {
        files.push(("protein-matrix.tsv".into(), protein_matrix.into_inner()?));
        files.push(("evidence.tsv".into(), evidence.into_inner()?));
        files.push(("targets.tsv".into(), panel.into_inner()?));
        if !genes.is_empty() {
            files.push(("gene-matrix.tsv".into(), gene_matrix.into_inner()?));
        }
    }
    if matrix && collection {
        report_counts(&proteins, &requested, all, &mut files)?;
    }
    files.extend(extra);
    if v["review-details"] == true {
        crate::local::review::families(&mut files)?;
    }
    if v["report-audit"] == true {
        crate::local::review::audit::family(&mut files)?;
    }
    archive(files, out)
}

// Group only validated, report-scoped records. A missing record prevents an
// exact count for its report, even if other members were observed there.
fn report_counts(
    proteins: &BTreeMap<String, Protein>,
    requested: &BTreeSet<String>,
    all: bool,
    files: &mut Vec<(String, Vec<u8>)>,
) -> Result<()> {
    #[derive(Default)]
    struct Report<'a> {
        records: usize,
        missing: usize,
        selected: usize,
        counts: BTreeMap<&'a str, usize>,
    }
    let mut reports = BTreeMap::new();
    for (id, p) in proteins {
        let (tag, _) = id.split_once(':').ok_or("Missing source report ID")?;
        let r = reports.entry(tag).or_insert_with(Report::default);
        r.records += 1;
        if p.expected.is_none() {
            r.missing += 1;
            continue;
        }
        let hits: Vec<_> = p
            .families
            .keys()
            .filter(|a| requested.contains(*a))
            .collect();
        if hits.is_empty() || (all && hits.len() != requested.len()) {
            continue;
        }
        r.selected += 1;
        for acc in hits {
            *r.counts.entry(acc).or_default() += 1;
        }
    }
    let mut coverage = writer();
    coverage.write_record([
        "report",
        "records",
        "known",
        "unavailable",
        "selected_observed",
        "status",
    ])?;
    for (tag, r) in &reports {
        let state = if r.missing == r.records {
            "unavailable"
        } else if r.missing > 0 {
            "partial"
        } else if r.selected == 0 {
            "empty"
        } else {
            "complete"
        };
        coverage.serialize((
            tag,
            r.records,
            r.records - r.missing,
            r.missing,
            r.selected,
            state,
        ))?;
    }
    let mut table = writer();
    table.write_record(std::iter::once("item").chain(reports.keys().copied()))?;
    for acc in requested {
        table.write_field(acc)?;
        for r in reports.values() {
            if r.missing > 0 {
                table.write_field("NA")?;
            } else {
                table.write_field(r.counts.get(acc.as_str()).unwrap_or(&0).to_string())?;
            }
        }
        table.write_record(std::iter::empty::<&str>())?;
    }
    files.push(("report-counts.tsv".into(), table.into_inner()?));
    files.push(("report-coverage.tsv".into(), coverage.into_inner()?));
    Ok(())
}
