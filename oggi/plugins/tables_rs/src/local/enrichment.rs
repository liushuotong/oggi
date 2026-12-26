use super::*;
use statrs::distribution::{DiscreteCDF, Hypergeometric};
use std::io::{BufRead, BufReader};

#[derive(Default)]
struct Term {
    items: BTreeSet<String>,
    label: String,
}
#[derive(Default)]
struct Catalog {
    terms: BTreeMap<String, Term>,
    excluded: usize,
    duplicates: usize,
    outside: usize,
    covered: BTreeSet<String>,
}
impl Catalog {
    fn insert(&mut self, bg: &BTreeSet<String>, name: &str, item: &str, label: &str) -> Result<()> {
        if name.is_empty() || item.is_empty() {
            return Err("Empty term or item".into());
        }
        if !bg.contains(item) {
            self.outside += 1;
            return Ok(());
        }
        self.covered.insert(item.to_owned());
        let set = self.terms.entry(name.to_owned()).or_default();
        if !set.items.insert(item.to_owned()) {
            self.duplicates += 1;
        }
        if !set.label.is_empty() && set.label != label {
            return Err(format!("Conflicting term metadata for {name}").into());
        }
        if set.label.is_empty() {
            set.label = label.to_owned();
        }
        Ok(())
    }
    fn read(path: &str, format: &str, bg: &BTreeSet<String>) -> Result<Self> {
        let mut catalog = Self::default();
        if format == "tsv" {
            for r in rows(path, &["term", "item"])? {
                catalog.insert(bg, &r[0], &r[1], "")?;
            }
            return Ok(catalog);
        }
        let mut version = false;
        let mut db = String::new();
        for (i, line) in BufReader::new(crate::input(path)?).lines().enumerate() {
            let line = line?;
            let line = line.trim_start_matches('\u{feff}');
            if line.trim().is_empty() {
                continue;
            }
            let error = || format!("Invalid {format} record on line {}", i + 1);
            if format == "gaf" && line.starts_with('!') {
                if let Some(v) = line.strip_prefix("!gaf-version:") {
                    if v.trim() != "2.2" || version {
                        return Err(error().into());
                    }
                    version = true;
                }
                continue;
            }
            let f: Vec<_> = line.split('\t').map(str::trim).collect();
            match format {
                "gaf" => {
                    if !version
                        || f.len() != 17
                        || f[0].is_empty()
                        || f[1].is_empty()
                        || f[3].is_empty()
                        || !f[4]
                            .strip_prefix("GO:")
                            .is_some_and(|x| x.len() == 7 && x.bytes().all(|b| b.is_ascii_digit()))
                        || !matches!(f[8], "P" | "F" | "C")
                    {
                        return Err(error().into());
                    }
                    if f[3].split('|').any(|s| s == "NOT") {
                        catalog.excluded += 1;
                        continue;
                    }
                    if f[6] == "ND" {
                        catalog.excluded += 1;
                        continue;
                    }
                    if db.is_empty() {
                        db = f[0].into();
                    }
                    if db != f[0] {
                        return Err("Use one GAF object database per file".into());
                    }
                    catalog.insert(bg, f[4], f[1], f[8])?;
                }
                "kegg" => {
                    let [a, b] = f.as_slice() else {
                        return Err(error().into());
                    };
                    let (term, item) = match (a.starts_with("path:"), b.starts_with("path:")) {
                        (true, false) => (*a, *b),
                        (false, true) => (*b, *a),
                        _ => return Err(error().into()),
                    };
                    if term.len() == 5
                        || !item
                            .split_once(':')
                            .is_some_and(|(k, v)| !k.is_empty() && !v.is_empty())
                        || [term, item].iter().any(|x| x.contains(char::is_whitespace))
                    {
                        return Err(error().into());
                    }
                    catalog.insert(bg, term, item, "")?;
                }
                "gmt" if f.len() >= 3 => {
                    for item in &f[2..] {
                        catalog.insert(bg, f[0], item, f[1])?;
                    }
                }
                _ => return Err(error().into()),
            }
        }
        Ok(catalog)
    }
}

pub(super) fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    let bg = lines(field(v, "universe")?)?;
    let selected = lines(field(v, "selected")?)?;
    if !selected.is_subset(&bg) {
        return Err("Selection outside universe".into());
    }
    let format = field(v, "annotation")?;
    let catalog = Catalog::read(field(v, "input")?, format, &bg)?;
    if catalog.terms.is_empty() {
        return Err("No terms in universe".into());
    }
    let mut stats = Vec::new();
    for (name, set) in &catalog.terms {
        let hits = set.items.intersection(&selected).count();
        let p = if hits == 0 {
            1.
        } else {
            Hypergeometric::new(
                bg.len() as u64,
                set.items.len() as u64,
                selected.len() as u64,
            )?
            .sf(hits as u64 - 1)
        };
        if !p.is_finite() {
            return Err("Invalid probability".into());
        }
        stats.push((name, set, hits, p.clamp(0., 1.), 1f64));
    }
    stats.sort_by(|a, b| a.3.total_cmp(&b.3));
    let m = stats.len();
    let mut q = 1f64;
    for (i, x) in stats.iter_mut().enumerate().rev() {
        q = q.min(x.3 * m as f64 / (i + 1) as f64);
        x.4 = q
    }
    let mut w = writer();
    w.write_record(["term", "universe", "selected", "size", "hits", "p", "p_bh"])?;
    let mut detail = writer();
    detail.write_record(["term", "label", "item", "selected"])?;
    let mut records = vec![];
    for (name, set, hits, p, q) in stats {
        w.serialize((
            name,
            bg.len(),
            selected.len(),
            set.items.len(),
            hits,
            p.to_string(),
            q.to_string(),
        ))?;
        if v["report"] == true {
            for item in &set.items {
                detail.serialize((name, &set.label, item, selected.contains(item)))?;
            }
            let members: Vec<_> = set.items.intersection(&selected).collect();
            records.push((name, &set.label, set.items.len(), members, p, q));
        }
    }
    if v["report"] != true {
        out.write_all(&w.into_inner()?)?;
        return Ok(());
    }
    let mut unmatched = writer();
    unmatched.write_record(["item", "selected"])?;
    for item in bg.difference(&catalog.covered) {
        unmatched.serialize((item, selected.contains(item)))?;
    }
    let mut audit = writer();
    audit.write_record([
        "format",
        "universe",
        "selected",
        "annotated",
        "selected_annotated",
        "terms",
        "excluded_gaf",
        "outside_universe",
        "duplicate_pairs",
    ])?;
    audit.serialize((
        format,
        bg.len(),
        selected.len(),
        catalog.covered.len(),
        selected.intersection(&catalog.covered).count(),
        m,
        catalog.excluded,
        catalog.outside,
        catalog.duplicates,
    ))?;
    let data = serde_json::to_string(&(
        format,
        bg.len(),
        selected.len(),
        catalog.covered.len(),
        records,
    ))?
    .replace('<', "\\u003c");
    let html = include_str!("enrichment.html").replace("@DATA@", &data);
    archive(
        vec![
            ("index.html".into(), html.into_bytes()),
            ("enrichment.tsv".into(), w.into_inner()?),
            ("members.tsv".into(), detail.into_inner()?),
            ("unmatched.tsv".into(), unmatched.into_inner()?),
            ("audit.tsv".into(), audit.into_inner()?),
        ],
        out,
    )
}
