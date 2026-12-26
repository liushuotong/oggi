// Import only the data tables. Never execute or extract archived HTML or SVG.
use crate::{local::archive_text, Result};
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::File,
};

type Sets = BTreeMap<String, BTreeSet<String>>;
type Rows = csv::Reader<std::io::Cursor<String>>;
fn table(s: String, header: &[&str]) -> Result<Rows> {
    let mut r = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(std::io::Cursor::new(s));
    if !r.headers()?.iter().eq(header.iter().copied()) {
        return Err("Unexpected membership table header".into());
    }
    Ok(r)
}
fn number(s: &str, max: usize) -> Result<usize> {
    let n = s.parse::<usize>()?;
    if n > max || n.to_string() != s {
        return Err("Invalid membership count or ID".into());
    }
    Ok(n)
}
fn valid(s: &str) -> bool {
    !s.trim().is_empty() && s == s.trim() && !s.chars().any(char::is_control)
}
struct Builder {
    sets: Sets,
    left: usize,
    bytes: usize,
}
impl Builder {
    fn add(&mut self, g: &str, x: &str) -> Result<()> {
        if !valid(g) || g.len() > 256 || !valid(x) {
            return Err("Invalid group or member name".into());
        }
        self.left = self.left.checked_sub(1).ok_or("Too many memberships")?;
        self.bytes = self
            .bytes
            .checked_sub(g.len() + x.len() + 2)
            .ok_or("Expanded membership table exceeds 16 MiB")?;
        if !self.sets.entry(g.into()).or_default().insert(x.into()) || self.sets.len() > 128 {
            return Err("Duplicate membership or too many groups".into());
        }
        Ok(())
    }
}
fn overlap(data: String, counts: String, b: &mut Builder) -> Result<()> {
    let mut reverse = BTreeMap::<String, BTreeSet<String>>::new();
    for row in table(data, &["set", "item"])?.records() {
        let r = row?;
        b.add(&r[0], &r[1])?;
        reverse.entry(r[1].into()).or_default().insert(r[0].into());
    }
    let mut expected = BTreeMap::new();
    for groups in reverse.into_values() {
        *expected.entry(groups).or_insert(0) += 1
    }
    let headers: Vec<_> = b.sets.keys().map(String::as_str).chain(["count"]).collect();
    for row in table(counts, &headers)?.records() {
        let r = row?;
        let mut selected = BTreeSet::new();
        for (name, val) in b.sets.keys().zip(&r) {
            match val {
                "1" => {
                    selected.insert(name.clone());
                }
                "0" => (),
                _ => return Err("Invalid intersection flag".into()),
            }
        }
        if expected.remove(&selected) != Some(number(&r[b.sets.len()], 250000)?) {
            return Err("Intersection count mismatch".into());
        }
    }
    if !expected.is_empty() {
        return Err("Missing intersection".into());
    }
    Ok(())
}
// Uniform k-subsets without replacement. For frequency f, the event that
// every draw hits (or misses) has a one-step conditional probability.
pub(crate) fn accumulation(counts: &[usize]) -> Vec<[f64; 2]> {
    let n = counts.len() - 1;
    let mut curve = vec![[0., 0.]; n];
    for (f, &count) in counts.iter().enumerate().skip(1) {
        if count == 0 {
            continue;
        }
        let (mut miss, mut hit) = (1., 1.);
        for (i, row) in curve.iter_mut().enumerate() {
            miss *= (n - f).saturating_sub(i) as f64 / (n - i) as f64;
            hit *= f.saturating_sub(i) as f64 / (n - i) as f64;
            row[0] += count as f64 * (1. - miss);
            row[1] += count as f64 * hit;
        }
    }
    curve
}

pub(crate) fn curve_table(curve: &[[f64; 2]]) -> String {
    let mut text = String::from("groups_selected\tmean_union\tmean_intersection\n");
    for (i, [union, intersection]) in curve.iter().enumerate() {
        text.push_str(&format!("{}\t{union:.12}\t{intersection:.12}\n", i + 1));
    }
    text
}

fn cluster(
    groups: String,
    patterns: String,
    data: String,
    spectrum: String,
    curve: Option<String>,
    b: &mut Builder,
) -> Result<()> {
    let mut names = BTreeMap::new();
    let mut totals = BTreeMap::new();
    for row in table(groups, &["leaf", "set", "members", "rank"])?.records() {
        let r = row?;
        let leaf = number(&r[0], 128)?;
        if leaf == 0
            || number(&r[3], 128)? != names.len() + 1
            || !valid(&r[1])
            || r[1].len() > 256
            || names.insert(leaf, r[1].to_owned()).is_some()
            || totals
                .insert(r[1].to_owned(), number(&r[2], 250000)?)
                .is_some()
        {
            return Err("Invalid group or rank".into());
        }
    }
    if !names.values().eq(totals.keys()) || !names.keys().copied().eq(1..=names.len()) {
        return Err("Invalid leaf IDs".into());
    }
    let mut regions = Vec::new();
    let mut masks = BTreeSet::new();
    let mut degree = vec![0; names.len() + 1];
    let mut sum = 0;
    for row in table(patterns, &["pattern", "group_count", "leaf_ids", "members"])?.records() {
        let r = row?;
        let count = number(&r[3], 250000)?;
        let mut ids = Vec::new();
        let mut mask = 0u128;
        for id in r[2].split(',') {
            let k = number(id, names.len())?;
            if k <= ids.last().copied().unwrap_or(0) {
                return Err("Invalid leaf list".into());
            }
            ids.push(k);
            mask |= 1u128 << (k - 1);
        }
        sum += ids.len() * count;
        if count == 0
            || sum > 250000
            || number(&r[0], 250000)? != regions.len() + 1
            || number(&r[1], 128)? != ids.len()
            || !masks.insert(mask)
        {
            return Err("Invalid membership pattern".into());
        }
        degree[ids.len()] += count;
        regions.push((ids, count));
    }
    let mut seen = BTreeSet::new();
    for row in table(data, &["pattern", "item"])?.records() {
        let r = row?;
        let id = number(&r[0], regions.len())?;
        if id == 0 || !seen.insert(r[1].to_string()) {
            return Err("Invalid pattern or duplicate member".into());
        }
        let (ids, left) = &mut regions[id - 1];
        *left = left.checked_sub(1).ok_or("Too many members in pattern")?;
        for k in ids {
            b.add(&names[k], &r[1])?
        }
    }
    if regions.iter().any(|x| x.1 != 0)
        || totals
            .iter()
            .any(|(k, n)| b.sets.get(k).map(BTreeSet::len) != Some(*n))
    {
        return Err("Group or pattern totals disagree".into());
    }
    let mut remaining = seen.len();
    let mut n = 0;
    for row in table(
        spectrum,
        &["group_count", "exact_members", "at_least_members"],
    )?
    .records()
    {
        let r = row?;
        n += 1;
        if n > names.len()
            || number(&r[0], 128)? != n
            || number(&r[1], 250000)? != degree[n]
            || number(&r[2], 250000)? != remaining
        {
            return Err("Membership spectrum mismatch".into());
        }
        remaining -= degree[n];
    }
    if n != names.len() {
        return Err("Incomplete membership spectrum".into());
    }
    if curve.is_some_and(|text| text != curve_table(&accumulation(&degree))) {
        return Err("Membership accumulation mismatch".into());
    }
    Ok(())
}
pub fn read(v: &Value, path: &str) -> Result<Sets> {
    let mut z = zip::ZipArchive::new(File::open(path)?)?;
    if v["membership-entries"].as_u64() != Some(z.len() as u64) || z.len() > 10 {
        return Err("Invalid membership archive directory".into());
    }
    let is_cluster = z.file_names().any(|n| n == "patterns.tsv");
    let allowed: &[&str] = if is_cluster {
        &[
            "patterns.tsv",
            "members.tsv",
            "spectrum.tsv",
            "accumulation.tsv",
            "groups.tsv",
            "pairs.tsv",
            "merges.tsv",
            "matrix.tsv",
            "tree.nwk",
            "index.html",
        ]
    } else {
        &[
            "members.tsv",
            "intersections.tsv",
            "venn.svg",
            "upset.svg",
            "index.html",
        ]
    };
    for i in 0..z.len() {
        let f = z.by_index(i)?;
        if !allowed.contains(&f.name()) || f.is_symlink() || f.is_dir() {
            return Err("Unexpected membership archive entry".into());
        }
    }
    let has_curve = z.file_names().any(|n| n == "accumulation.tsv");
    let mut budget = 64 << 20;
    let mut load = |name: &str| archive_text(&mut z, name, &mut budget);
    let data = load("members.tsv").map_err(|_| {
        "Missing or invalid members.tsv. Use an interactive overlap or recent cluster report."
    })?;
    let mut b = Builder {
        sets: Sets::new(),
        left: 250000,
        bytes: 16 << 20,
    };
    if is_cluster {
        cluster(
            load("groups.tsv")?,
            load("patterns.tsv")?,
            data,
            load("spectrum.tsv")?,
            has_curve.then(|| load("accumulation.tsv")).transpose()?,
            &mut b,
        )?
    } else {
        overlap(data, load("intersections.tsv")?, &mut b)?
    }
    if b.sets.len() < 2 {
        return Err("Need at least two membership groups".into());
    }
    Ok(b.sets)
}
pub fn subset(sets: &mut Sets, path: &str) -> Result<()> {
    let mut data = String::new();
    use std::io::Read;
    File::open(path)?.take(65537).read_to_string(&mut data)?;
    if data.len() > 65536 {
        return Err("Group list exceeds 64 KiB".into());
    }
    let mut keep = BTreeSet::new();
    for name in data
        .trim_start_matches('\u{feff}')
        .lines()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        if !sets.contains_key(name) || !keep.insert(name) {
            return Err("Unknown or duplicate group".into());
        }
    }
    if keep.len() < 2 {
        return Err("Select at least two groups".into());
    }
    sets.retain(|g, _| keep.contains(g.as_str()));
    Ok(())
}
