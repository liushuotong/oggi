// Rebuild projects from coordinate tables, never from a previous report's
// processed fractions or HTML. Each import gets a fresh coordinate namespace.
use super::*;

#[derive(Default)]
struct Project {
    coords: BTreeMap<(String, String), (String, String, String)>,
    groups: BTreeSet<String>,
    audit: Vec<(String, String, String, String, String, String)>,
}
impl Project {
    fn import(
        &mut self,
        source: &str,
        z: &mut zip::ZipArchive<File>,
        manifest: &str,
        axes: &BTreeMap<String, Axis>,
        budget: &mut u64,
    ) -> Result<()> {
        let mut reader = csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .from_reader(manifest.as_bytes());
        let h = reader.headers()?;
        let (a, b, c) = (
            crate::columns(h, "left")?,
            crate::columns(h, "right")?,
            crate::columns(h, "file")?,
        );
        let mut files = BTreeSet::new();
        let mut local = BTreeSet::new();
        self.groups.extend(axes.keys().cloned());
        for rec in reader.records() {
            let rec = rec?;
            let (l, r, file) = (rec[a].trim(), rec[b].trim(), rec[c].trim());
            let pair = (l.min(r).to_owned(), l.max(r).to_owned());
            if [l, r, file]
                .iter()
                .any(|s| s.is_empty() || s.len() > 1024 || s.chars().any(char::is_control))
                || l == r
                || !local.insert(pair.clone())
                || !files.insert(file.to_owned())
                || file.contains(['\\', ':'])
                || file.split('/').any(|s| matches!(s, "" | "." | ".."))
            {
                return Err(
                    "Invalid project groups, duplicate pair or unsafe coordinate path".into(),
                );
            }
            if !axes.is_empty() && (!axes.contains_key(l) || !axes.contains_key(r)) {
                return Err("Missing assembly lengths in source project".into());
            }
            self.groups.extend([l.to_owned(), r.to_owned()]);
            if self.groups.len() > 40 {
                return Err("At most 40 project groups".into());
            }
            let contents = archive_text(z, file, budget)?;
            let state = if let Some((left, right, old)) = self.coords.get(&pair) {
                if left != l || right != r || *old != contents {
                    return Err(format!("Conflicting or reversed project pair {l}/{r}").into());
                }
                "duplicate"
            } else {
                self.coords
                    .insert(pair, (l.to_owned(), r.to_owned(), contents));
                "imported"
            };
            self.audit.push((
                source.into(),
                l.into(),
                r.into(),
                file.into(),
                state.into(),
                String::new(),
            ));
        }
        if local.is_empty() {
            return Err("Empty project manifest".into());
        }
        Ok(())
    }
}
pub(super) fn build(
    v: &Value,
    z: &mut zip::ZipArchive<File>,
    manifest: &str,
    mut axes: BTreeMap<String, Axis>,
    length_budget: &mut u64,
    out: &mut impl Write,
) -> Result<()> {
    let mut project = Project::default();
    let mut budget = 64u64 << 20;
    project.import("A", z, manifest, &axes, &mut budget)?;
    if let Some(path) = v["project-add"].as_str().filter(|s| !s.is_empty()) {
        let mut other = zip::ZipArchive::new(File::open(path)?)?;
        if v["project-entries"].as_u64() != Some(other.len() as u64) {
            return Err("Ambiguous second comparison ZIP".into());
        }
        let more = read_axes(&mut other, length_budget)?;
        if more.is_empty() != axes.is_empty() {
            return Err("Cannot mix inferred and complete length tables".into());
        }
        let m = archive_text(&mut other, "manifest.tsv", &mut 1_048_576)?;
        project.import("B", &mut other, &m, &more, &mut budget)?;
        for (name, axis) in more {
            if axes.get(&name).is_some_and(|old| old != &axis) {
                return Err(format!("Conflicting segment inventory for {name}").into());
            }
            axes.insert(name, axis);
        }
    }
    let selected = if let Some(path) = v["project-groups"].as_str().filter(|x| !x.is_empty()) {
        let groups = lines(path)?;
        if groups.len() < 2 || !groups.is_subset(&project.groups) {
            return Err("Choose at least two known groups".into());
        }
        groups
    } else {
        project.groups
    };
    axes.retain(|name, _| selected.contains(name));
    let mut included = BTreeSet::new();
    let mut data = BTreeMap::new();
    let mut lookup = BTreeMap::new();
    let mut table = writer();
    table.write_record(["left", "right", "file"])?;
    for (_, (l, r, contents)) in project.coords {
        if !selected.contains(&l) || !selected.contains(&r) {
            continue;
        }
        included.extend([l.clone(), r.clone()]);
        let file = format!("pair-{:04}.coords", data.len() + 1);
        table.write_record([&l, &r, &file])?;
        lookup.insert((l, r), file.clone());
        data.insert(file, contents);
    }
    if data.is_empty() || (axes.is_empty() && included != selected) {
        return Err("Selection lacks comparisons or inferred group lengths".into());
    }
    if let Some(reference) = v["shared-reference"].as_str().filter(|s| !s.is_empty()) {
        if !selected.contains(reference) {
            return Err("Reference not in selected project".into());
        }
    }
    let mut audit = writer();
    audit.write_record([
        "source",
        "left",
        "right",
        "original_file",
        "status",
        "project_file",
    ])?;
    for mut row in project.audit {
        if let Some(name) = lookup.get(&(row.1.clone(), row.2.clone())) {
            row.5.clone_from(name)
        } else {
            row.4 = "excluded".into()
        }
        audit.serialize(row)?;
    }
    let manifest = String::from_utf8(table.into_inner()?)?;
    if manifest.len() > 1_048_576 {
        return Err("Project manifest exceeds 1 MiB".into());
    }
    render(
        v,
        &manifest,
        axes,
        Some(audit.into_inner()?),
        |name| {
            data.remove(name)
                .ok_or_else(|| "Missing project member".into())
        },
        out,
    )
}

pub(super) fn matrix(axes: &BTreeMap<String, Axis>, data: &[Value]) -> Result<Vec<u8>> {
    let mut table = writer();
    table.write_record([
        "group_a",
        "group_b",
        "status",
        "blocks",
        "fraction_a",
        "fraction_b",
    ])?;
    for (i, a) in axes.keys().enumerate() {
        for b in axes.keys().skip(i + 1) {
            if let Some(pair) = data.iter().find(|p| {
                (p["left"] == *a && p["right"] == *b) || (p["left"] == *b && p["right"] == *a)
            }) {
                let side = usize::from(pair["right"] == *a);
                let count = pair["blocks"]
                    .as_array()
                    .ok_or("Missing block array")?
                    .len();
                table.serialize((
                    a,
                    b,
                    if count == 0 { "empty" } else { "compared" },
                    count,
                    &pair["fractions"][side],
                    &pair["fractions"][1 - side],
                ))?;
            } else {
                table.serialize((a, b, "missing", "", "", ""))?
            }
        }
    }
    Ok(table.into_inner()?)
}
