mod matrix;
use super::*;
mod order;
mod project;
mod shared;
use crate::analysis::num;
use serde_json::json;
type Axis = BTreeMap<String, u64>;
type Intervals = BTreeMap<String, Vec<(u64, u64)>>;
fn coverage(ranges: &mut [(u64, u64)]) -> u64 {
    ranges.sort_unstable();
    let mut last = 0;
    let mut total = 0;
    for &(start, end) in ranges.iter() {
        total += end.saturating_sub(last.max(start));
        last = last.max(end);
    }
    total
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let mut z = zip::ZipArchive::new(File::open(path)?)?;
    if Some(z.len() as u64) != v["entry-count"].as_u64() {
        return Err("Ambiguous comparison ZIP".into());
    }
    let manifest = archive_text(&mut z, "manifest.tsv", &mut 1_048_576)?;
    let mut budget = 64u64 << 20;
    let mut length_budget = 64u64 << 20;
    let axes = read_axes(&mut z, &mut length_budget)?;
    if v["save-project"] == true
        || ["project-add", "project-groups"]
            .iter()
            .any(|k| v[*k].as_str().is_some_and(|s| !s.is_empty()))
        || z.index_for_name("project-pairs.tsv").is_some()
    {
        return project::build(v, &mut z, &manifest, axes, &mut length_budget, out);
    }
    render(
        v,
        &manifest,
        axes,
        None,
        |file| archive_text(&mut z, file, &mut budget),
        out,
    )
}

fn read_axes(z: &mut zip::ZipArchive<File>, budget: &mut u64) -> Result<BTreeMap<String, Axis>> {
    let mut axes = BTreeMap::new();
    if z.index_for_name("assembly-lengths.tsv").is_some() {
        let lengths = archive_text(z, "assembly-lengths.tsv", budget)?;
        let mut table = csv::ReaderBuilder::new()
            .delimiter(b'\t')
            .from_reader(lengths.as_bytes());
        if table.headers()?.iter().ne(["group", "segment", "length"]) {
            return Err("Invalid assembly length columns".into());
        }
        for row in table.records() {
            let row = row?;
            let n = row[2].parse::<u64>()?;
            if row[0].trim().is_empty()
                || row[1].trim().is_empty()
                || n == 0
                || axes
                    .entry(row[0].to_owned())
                    .or_insert_with(Axis::new)
                    .insert(row[1].to_owned(), n)
                    .is_some()
            {
                return Err("Invalid assembly length table".into());
            }
        }
        if axes.is_empty() {
            return Err("Empty assembly lengths".into());
        }
    }
    Ok(axes)
}
fn render(
    v: &Value,
    manifest: &str,
    mut axes: BTreeMap<String, Axis>,
    project: Option<Vec<u8>>,
    mut load: impl FnMut(&str) -> Result<String>,
    out: &mut impl Write,
) -> Result<()> {
    let reference = v["shared-reference"].as_str().filter(|x| !x.is_empty());
    let ordered = v["ordered-blocks"] == true;
    if ordered && reference.is_none() {
        return Err("Ordered blocks require a reference group".into());
    }
    let mut order = order::Report::default();
    let computed = !axes.is_empty();
    let mut extras = Vec::new();
    let save = project.is_some();
    if computed || save {
        extras.push(("manifest.tsv".into(), manifest.as_bytes().to_vec()));
    }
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
    let mut seen = BTreeSet::new();
    let mut comparisons = Vec::new();
    let mut total = 0;
    for rec in reader.records() {
        let rec = rec?;
        let (l, r, file) = (rec[a].trim(), rec[b].trim(), rec[c].trim());
        if l.is_empty()
            || r.is_empty()
            || l == r
            || !files.insert(file.to_owned())
            || !seen.insert((l.min(r).to_owned(), l.max(r).to_owned()))
        {
            return Err("Expected distinct groups, unique unordered pairs and unique files".into());
        }
        if computed
            && (!file.ends_with(".coords")
                || file.contains(['/', '\\', ':'])
                || file.chars().any(char::is_control))
        {
            return Err("Invalid coordinate member name".into());
        }
        if computed && (!axes.contains_key(l) || !axes.contains_key(r)) {
            return Err("Missing assembly lengths".into());
        }
        let text = load(file)?;
        let mut blocks = vec![];
        let mut spans = [Intervals::new(), Intervals::new()];
        let mut reverse = 0;
        let mut candidates = Vec::new();
        let swapped = reference == Some(r);
        let inspect = ordered && (swapped || reference == Some(l));
        for (i, f) in super::ribbons::records(&text) {
            if f.len() != 13 {
                return Err(format!("{file}: expected 13 columns on line {}", i + 1).into());
            }
            let pct = num(f[6])?;
            if !(0.0..=100.).contains(&pct) {
                return Err("Invalid identity".into());
            }
            let mut endpoints = [0u64; 4];
            for (j, name) in [l, r].iter().enumerate() {
                let id = f[11 + j];
                let len = f[7 + j].parse::<u64>()?;
                let start = f[2 * j].parse::<u64>()?;
                let end = f[2 * j + 1].parse::<u64>()?;
                if start.min(end) == 0
                    || start.max(end) > len
                    || start.abs_diff(end) + 1 != f[4 + j].parse::<u64>()?
                {
                    return Err(format!("Bad span in {file} at line {}", i + 1).into());
                }
                let axis = axes.entry(name.to_string()).or_default();
                if computed && !axis.contains_key(id) {
                    return Err("Unknown segment in show-coords output".into());
                }
                if *axis.entry(id.to_owned()).or_insert(len) != len {
                    return Err(format!("Conflicting length for {name}/{id}").into());
                }
                spans[j]
                    .entry(id.to_owned())
                    .or_default()
                    .push((start.min(end) - 1, start.max(end)));
                endpoints[2 * j] = start;
                endpoints[2 * j + 1] = end;
            }
            let [s1, e1, s2, e2] = endpoints;
            if inspect {
                candidates.push(order::Block::new(i + 1, [f[11], f[12]], endpoints, swapped));
            }
            reverse += usize::from((s1 > e1) != (s2 > e2));
            total += 1;
            if total > 200_000 {
                return Err("At most 200000 blocks per interactive report".into());
            }
            blocks.push(json!([f[11], s1, e1, f[12], s2, e2, pct]));
        }
        if inspect {
            order.add(if swapped { l } else { r }, file, candidates)?;
        }
        if computed && blocks.len() != text.lines().count() {
            return Err("Invalid coordinate report".into());
        }
        if computed || save {
            extras.push((file.to_owned(), text.into_bytes()));
        }
        if (!computed && blocks.is_empty()) || axes.len() > 40 {
            return Err("Expected nonempty reports for 2 to 40 groups".into());
        }
        comparisons.push((
            l.to_owned(),
            r.to_owned(),
            file.to_owned(),
            reverse,
            spans,
            blocks,
        ));
    }
    if comparisons.is_empty() {
        return Err("Empty comparison manifest".into());
    }
    let mut lengths = BTreeMap::new();
    let mut segments = writer();
    segments.write_record(["group", "segment", "length"])?;
    for (name, axis) in &axes {
        let mut size = 0u64;
        for (id, len) in axis {
            size = size
                .checked_add(*len)
                .filter(|x| *x <= 1 << 52)
                .ok_or("Group size too large")?;
            segments.serialize((name, id, len))?;
        }
        lengths.insert(name, size);
    }
    let mut pairs = writer();
    pairs.write_record([
        "left",
        "right",
        "file",
        "blocks",
        "reverse",
        "left_covered",
        "right_covered",
        "left_fraction",
        "right_fraction",
    ])?;
    let mut regions = writer();
    regions.write_record(["group", "other", "segment", "length", "covered", "fraction"])?;
    let mut data = Vec::new();
    let mut tracks = BTreeMap::new();
    for (l, r, file, rev, mut spans, blocks) in comparisons {
        let mut sums = [0u64; 2];
        for (j, (name, other)) in [(&l, &r), (&r, &l)].iter().enumerate() {
            for (id, &len) in &axes[*name] {
                let value = spans[j].get_mut(id).map_or(0, |list| coverage(list));
                sums[j] += value;
                regions.serialize((name, other, id, len, value, value as f64 / len as f64))?;
            }
        }
        let left = sums[0] as f64 / lengths[&l] as f64;
        let right = sums[1] as f64 / lengths[&r] as f64;
        pairs.serialize((
            &l,
            &r,
            file,
            blocks.len(),
            rev,
            sums[0],
            sums[1],
            left,
            right,
        ))?;
        if let Some(name) = reference {
            let [left_spans, right_spans] = spans;
            if name == l {
                tracks.insert(r.clone(), left_spans);
            } else if name == r {
                tracks.insert(l.clone(), right_spans);
            }
        }
        data.push(json!({"left":l,"right":r,"blocks":blocks,"rev":rev,"fractions":[left,right]}));
    }
    if let Some(name) = reference {
        extras.extend(shared::report(name, &axes, tracks, computed, None)?);
        if ordered {
            extras.extend(order.finish(name, &axes, computed)?);
        }
    }
    if let Some(history) = project {
        extras.push(("project-import.tsv".into(), history));
        extras.push(("project-pairs.tsv".into(), project::matrix(&axes, &data)?));
    }
    let json = json!({"axes":axes,"pairs":data});
    let body = format!(
        r#"<p>{} 组 · {} 对 · {total} 条记录。覆盖分母为{}。</p><div id="data" data-json="{}"></div>"#,
        axes.len(),
        data.len(),
        if computed {
            "各组输入的全部分段总长，含无匹配分段"
        } else {
            "各组在全部报告中出现的分段总长"
        },
        xml(&json.to_string())
    );
    let body = if reference.is_some() {
        format!(r#"<p><a href="shared.html">查看多组共同覆盖 →</a></p>{body}"#)
    } else {
        body
    };
    let body = if ordered {
        format!(
            r#"<p><a href="ordered.html">查看区块顺序与方向 →</a> · <a href="macro.html">双轴连带图 →</a></p>{body}"#
        )
    } else {
        body
    };
    let body = if save {
        format!(
            r#"<p><a href="project-pairs.tsv" download>全部组对及缺失项</a> · <a href="project-import.tsv" download>本次导入记录</a> · <a href="manifest.tsv" download>项目清单</a></p>{body}"#
        )
    } else {
        body
    };
    let pairs = pairs.into_inner()?;
    let body = if v["coverage-matrix"] == true {
        matrix::export(
            axes.keys().collect(),
            &pairs,
            &mut extras,
            v["coverage-view"].as_str().filter(|p| !p.is_empty()),
        )?;
        format!(r#"<p><a href="coverage-matrix.html">组间覆盖矩阵与统计</a></p>{body}"#)
    } else {
        body
    };
    let html = page(
        "多组区块比较",
        &body,
        concat!(
            include_str!("explorer.js"),
            "\n",
            include_str!("comparisons.js")
        ),
    );
    let segments = segments.into_inner()?;
    if computed && segments.len() > 64 << 20 {
        return Err("Assembly lengths exceed 64 MiB".into());
    }
    if computed {
        extras.push(("assembly-lengths.tsv".into(), segments.clone()));
    }
    extras.extend([
        ("pairs.tsv".into(), pairs),
        ("segments.tsv".into(), segments),
        ("coverage.tsv".into(), regions.into_inner()?),
        ("index.html".into(), html),
    ]);
    archive(extras, out)
}

use std::{
    fs,
    io::{BufRead, BufReader, BufWriter},
    path::Path,
    process::Command,
};
pub(super) fn stage(input: impl Read, target: &Path, budget: &mut u64) -> Result<Axis> {
    let mut r = BufReader::new(input.take(*budget + 1));
    let mut w = BufWriter::new(File::create(target)?);
    let mut axis = Axis::new();
    let mut id = String::new();
    let mut line = String::new();
    loop {
        line.clear();
        let bytes = r.by_ref().take(64 * 1024 * 1024 + 1).read_line(&mut line)?;
        if bytes == 0 {
            break;
        }
        if bytes > 64 * 1024 * 1024 {
            return Err("FASTA line exceeds 64 MiB".into());
        }
        *budget = budget
            .checked_sub(bytes as u64)
            .ok_or("Assemblies exceed 8 GiB")?;
        let s = line.trim();
        if s.is_empty() {
            continue;
        }
        if let Some(header) = s.strip_prefix('>') {
            let name = header
                .split_whitespace()
                .next()
                .ok_or("Missing segment ID")?;
            if name == "|"
                || name.len() > 240
                || !name.bytes().all(|c| c.is_ascii_graphic())
                || axis.insert(name.into(), 0).is_some()
            {
                return Err("Invalid or repeated segment ID".into());
            }
            id = name.to_owned();
            writeln!(w, ">{id}")?;
        } else {
            let len = axis.get_mut(&id).ok_or("Expected FASTA header")?;
            if !s
                .bytes()
                .all(|c| b"ACGTRYSWKMBDHVN".contains(&c.to_ascii_uppercase()))
            {
                return Err("Invalid assembly characters".into());
            }
            *len += s.len() as u64;
            writeln!(w, "{}", s.to_ascii_uppercase())?;
        }
    }
    if axis.is_empty() || axis.values().any(|n| *n == 0) {
        return Err("Empty FASTA or segment".into());
    }
    w.flush()?;
    Ok(axis)
}

pub(super) fn compute(v: &Value, path: &str, multi: bool, out: &mut impl Write) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let threads = v["threads"]
        .as_u64()
        .filter(|n| (1..=64).contains(n))
        .ok_or("Invalid thread count")?
        .to_string();
    let mut budget = 8u64 << 30;
    let mut groups = BTreeMap::new();
    let mut axes = BTreeMap::new();
    let mut add = |name: String, input: &mut dyn Read| -> Result<()> {
        if name.trim() != name
            || name.is_empty()
            || name.chars().any(char::is_control)
            || groups.contains_key(&name)
        {
            return Err("Invalid or duplicate assembly name".into());
        }
        let file = format!("group{}.fa", groups.len());
        let axis = stage(input, &dir.join(&file), &mut budget)?;
        axes.insert(name.clone(), axis);
        groups.insert(name, file);
        Ok(())
    };
    if multi {
        let mut z = zip::ZipArchive::new(File::open(path)?)?;
        if Some(z.len() as u64) != v["entry-count"].as_u64() || !(2..=40).contains(&z.len()) {
            return Err("Expected 2 to 40 distinct assembly files".into());
        }
        for i in 0..z.len() {
            let mut f = z.by_index(i)?;
            let name = f.name();
            let (stem, ext) = name.rsplit_once('.').ok_or("Expected FASTA extension")?;
            if f.is_symlink()
                || f.enclosed_name().is_none()
                || name.contains(['/', '\\', ':'])
                || !matches!(ext.to_ascii_lowercase().as_str(), "fa" | "fasta" | "fna")
            {
                return Err("Expected regular FASTA files at ZIP root".into());
            }
            add(stem.to_owned(), &mut f)?;
        }
    } else {
        add("Reference".into(), &mut crate::input(path)?)?;
        add("Sample".into(), &mut crate::input(field(v, "other")?)?)?;
    }
    let groups: Vec<_> = groups.into_iter().collect();
    let mut manifest = writer();
    manifest.write_record(["left", "right", "file"])?;
    let mut remaining = 64u64 << 20;
    for (i, (left, a)) in groups.iter().enumerate() {
        for (j, (right, b)) in groups.iter().enumerate().skip(i + 1) {
            let file = format!("pair-{}-{}.coords", i + 1, j + 1);
            let delta = dir.join("pair.delta");
            let result = Command::new(field(v, "nucmer")?)
                .current_dir(dir)
                .args(["-t", &threads, "-p", "pair", a, b])
                .output()?;
            if !result.status.success() {
                return Err(format!(
                    "nucmer {left}/{right} failed: {}",
                    String::from_utf8_lossy(&result.stderr)
                )
                .into());
            }
            let mut lines = BufReader::new(File::open(&delta)?).lines();
            if lines.next().transpose()?.is_none()
                || lines.next().transpose()?.as_deref() != Some("NUCMER")
            {
                return Err("Invalid nucmer delta header".into());
            }
            let mut expected = 0usize;
            for line in lines {
                let line = line?;
                if !line.starts_with('>') && line.split_whitespace().count() == 7 {
                    expected += 1;
                }
            }
            let dest = dir.join(&file);
            let result = Command::new(field(v, "show-coords")?)
                .current_dir(dir)
                .args(["-THrcl", "pair.delta"])
                .stdout(File::create(&dest)?)
                .output()?;
            if !result.status.success() {
                return Err(format!(
                    "show-coords {left}/{right} failed: {}",
                    String::from_utf8_lossy(&result.stderr)
                )
                .into());
            }
            let size = dest.metadata()?.len();
            if size > remaining {
                return Err("Coordinates exceed 64 MiB".into());
            }
            let found = BufReader::new(File::open(&dest)?)
                .lines()
                .try_fold(0usize, |n, l| l.map(|_| n + 1))?;
            if expected != found {
                return Err("Inconsistent delta and coordinate files".into());
            }
            remaining = remaining
                .checked_sub(size)
                .ok_or("Coordinates exceed 64 MiB")?;
            fs::remove_file(delta)?;
            manifest.write_record([left, right, &file])?;
        }
    }
    let manifest = String::from_utf8(manifest.into_inner()?)?;
    render(
        v,
        &manifest,
        axes,
        None,
        |file| Ok(fs::read_to_string(dir.join(file))?),
        out,
    )
}
