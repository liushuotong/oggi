// A group is resolved from one snapshot. Never mix a possibly incomplete local
// group with a later live query or count a shared file more than once per group.
use super::*;
pub(super) const FIELDS: [&str; 6] = [
    "run_accession",
    "study_accession",
    "secondary_study_accession",
    "sample_accession",
    "secondary_sample_accession",
    "experiment_accession",
];
fn kind(id: &str) -> Option<&'static str> {
    if valid(id) {
        return Some("run");
    }
    for (prefix, k) in [
        ("PRJEB", "study"),
        ("PRJNA", "study"),
        ("PRJDB", "study"),
        ("ERP", "study"),
        ("SRP", "study"),
        ("DRP", "study"),
        ("SAMEA", "sample"),
        ("SAMN", "sample"),
        ("SAMD", "sample"),
        ("ERS", "sample"),
        ("SRS", "sample"),
        ("DRS", "sample"),
        ("ERX", "experiment"),
        ("SRX", "experiment"),
        ("DRX", "experiment"),
    ] {
        if id
            .strip_prefix(prefix)
            .is_some_and(|n| (1..=12).contains(&n.len()) && n.bytes().all(|c| c.is_ascii_digit()))
        {
            return Some(k);
        }
    }
    None
}
#[derive(Default)]
struct Expansion {
    returned: BTreeMap<String, BTreeSet<String>>,
    links: BTreeMap<String, BTreeSet<String>>,
    metadata: BTreeMap<String, [String; 6]>,
    rows: BTreeMap<String, Paths>,
}
impl Expansion {
    fn ingest(&mut self, data: &str, group: &str, query_id: Option<&str>) -> Result<()> {
        let mut lines = data.lines().filter(|l| !l.trim().is_empty());
        let header = lines.next().ok_or("Empty ENA report")?;
        let h: Vec<_> = header.split('\t').collect();
        let col = |name: &str| h.iter().position(|s| *s == name);
        let positions = FIELDS.map(col);
        if positions[0].is_none()
            || h.iter().collect::<BTreeSet<_>>().len() != h.len()
            || col(&format!("{group}_bytes")).is_none()
            || col(&format!("{group}_md5")).is_none()
            || (col(&format!("{group}_ftp")).is_none() && col(&format!("{group}_aspera")).is_none())
        {
            return Err("Missing or duplicate ENA report columns".into());
        }
        let mut found = false;
        for line in lines {
            let row: Vec<_> = line.split('\t').collect();
            if row.len() != h.len() {
                return Err("Malformed ENA metadata row".into());
            }
            let ids = positions.map(|p| p.map_or("", |i| row[i]));
            let run = ids[0];
            if !valid(run) {
                return Err("Invalid ENA run in metadata".into());
            }
            if query_id.is_some_and(|q| !ids.contains(&q)) {
                return Err(format!("ENA response contains unrelated run {run}").into());
            }
            if !ids.iter().any(|id| self.links.contains_key(*id)) {
                continue;
            }
            for (&id, expected) in
                ids.iter()
                    .zip(["run", "study", "study", "sample", "sample", "experiment"])
            {
                if !id.is_empty() && kind(id) != Some(expected) {
                    return Err(format!("Invalid {expected} accession for {run}").into());
                }
            }
            let paths = parse_data(&format!("{header}\n{line}"), group)
                .map_err(|e| format!("{run}: {e}"))?;
            let meta = ids.map(str::to_owned);
            if let Some(prior) = self.metadata.get(run) {
                if prior != &meta || self.rows[run] != paths {
                    return Err(format!("Conflicting ENA metadata for {run}").into());
                }
            } else {
                if self.rows.len() >= 10000 {
                    return Err("Expansion exceeds 10000 runs".into());
                }
                self.rows.insert(run.into(), paths);
                self.metadata.insert(run.into(), meta);
            }
            for id in ids {
                if let Some(runs) = self.links.get_mut(id) {
                    runs.insert(run.to_owned());
                }
            }
            if let Some(id) = query_id {
                self.returned
                    .entry(id.to_owned())
                    .or_default()
                    .insert(run.to_owned());
            }
            found = true;
        }
        if query_id.is_some() && !found {
            return Err("Empty ENA accession response".into());
        }
        Ok(())
    }
    fn output(&self, dir: &Path, group: &str, online: bool) -> Result<Paths> {
        if online && self.returned != self.links {
            return Err("Inconsistent membership across ENA reports".into());
        }
        let mut summary = writer();
        let mut links = writer();
        summary.write_record(["accession", "kind", "runs", "files", "bytes"])?;
        links.write_record(["accession", "run_accession"])?;
        for (id, runs) in &self.links {
            if runs.is_empty() {
                return Err(format!("No matching ENA runs for {id}").into());
            }
            let mut files = BTreeSet::new();
            let mut total = 0u64;
            for run in runs {
                links.serialize((id, run))?;
                for (name, e) in &self.rows[run] {
                    if files.insert(name) {
                        total = total
                            .checked_add(e.bytes.ok_or("Missing ENA bytes")?)
                            .ok_or("ENA size overflow")?;
                    }
                }
            }
            summary.serialize((id, kind(id), runs.len(), files.len(), total))?;
        }
        let fetched = if online {
            self.rows.keys().cloned().collect()
        } else {
            BTreeSet::new()
        };
        let paths = write_reports(dir, group, &self.rows, &fetched)?;
        let mut metadata = writer();
        let mut runs = String::new();
        let catalog = fs::read_to_string(dir.join("catalog.tsv"))?;
        let mut lines = catalog.lines();
        metadata.write_record(
            FIELDS.into_iter().chain(
                lines
                    .next()
                    .ok_or("Missing ENA header")?
                    .split('\t')
                    .skip(1),
            ),
        )?;
        for line in lines {
            let mut fields = line.split('\t');
            let id = fields.next().ok_or("Missing ENA ID")?;
            runs.push_str(id);
            runs.push('\n');
            metadata.write_record(self.metadata[id].iter().map(String::as_str).chain(fields))?;
        }
        let data = metadata.into_inner()?;
        if data.len() > 32 << 20 {
            return Err("Expanded ENA metadata exceeds 32 MiB".into());
        }
        fs::write(dir.join("metadata.tsv"), data)?;
        fs::write(dir.join("accessions.tsv"), summary.into_inner()?)?;
        fs::write(dir.join("accession-runs.tsv"), links.into_inner()?)?;
        fs::write(dir.join("run-ids.txt"), runs)?;
        Ok(paths)
    }
}
pub(super) fn resolve(v: &Value, input: &str, group: &str, dir: &Path) -> Result<Paths> {
    let catalog = v["run-catalog"].as_str().filter(|s| !s.is_empty());
    let online = v["resolve-runs"] == true;
    if catalog.is_some() == online {
        return Err("Select one ENA metadata source".into());
    }
    let mut state = Expansion::default();
    for line in text(input)?
        .lines()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        let id = line.to_ascii_uppercase();
        if kind(&id).is_none() {
            return Err("Expected a study, sample, experiment or run accession".into());
        }
        state.links.entry(id).or_default();
    }
    if state.links.is_empty() || state.links.len() > if online { 100 } else { 10000 } {
        return Err("Invalid number of ENA accessions (100 online or 10000 offline)".into());
    }
    if let Some(path) = catalog {
        let mut data = String::new();
        crate::input(path)?
            .take((32 << 20) + 1)
            .read_to_string(&mut data)?;
        if data.len() > 32 << 20 {
            return Err("ENA catalog exceeds 32 MiB".into());
        }
        state.ingest(&data, group, None)?;
    } else {
        let mut size = 0;
        for id in state.links.keys().cloned().collect::<Vec<_>>() {
            let data = query(v, dir, &id, group)?;
            size += data.len();
            if size > 32 << 20 {
                return Err("ENA responses exceed 32 MiB".into());
            }
            state.ingest(&data, group, Some(&id))?;
        }
    }
    state.output(dir, group, online)
}
