// Each file has a separate namespace. Never merge identifiers across reports.
use super::*;
mod matrix;
use std::fs;
const LIMIT: u64 = 128 << 20;
pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let mut zip = zip::ZipArchive::new(File::open(path)?)?;
    if v["batch-entries"].as_u64() != Some(zip.len() as u64) || zip.len() > 512 {
        return Err("Ambiguous or oversized report archive".into());
    }
    let mut names = BTreeSet::new();
    for i in 0..zip.len() {
        let f = zip.by_index(i)?;
        let name = f.name();
        if f.enclosed_name().is_none()
            || f.is_symlink()
            || name.contains('\\')
            || name.chars().any(char::is_control)
            || name.len() > 512
            || name.split('/').any(|s| s == ".." || s == ".")
        {
            return Err("Invalid report path".into());
        }
        if f.is_dir() {
            continue;
        }
        let lower = name.to_ascii_lowercase();
        let plain = lower.strip_suffix(".gz").unwrap_or(&lower);
        if !(plain.ends_with(".tsv") || plain.ends_with(".json") || plain.ends_with(".xml"))
            || !names.insert(name.to_string())
        {
            return Err("Expected distinct TSV, JSON or XML reports, optionally gzipped".into());
        }
    }
    if names.is_empty() || names.len() > 128 {
        return Err("Expected 1–128 reports".into());
    }
    let mut budget = LIMIT;
    let mut output_budget = 256usize << 20;
    let mut files = Files::new();
    let mut summary = writer();
    summary.write_record([
        "report",
        "source",
        "view",
        "identifiers",
        "matched",
        "entries",
        "locations",
        "fragments",
    ])?;
    let mut combined = BTreeMap::new();
    let mut info = Vec::new();
    let mut matrix = (v["entry-matrix"] == true).then(|| matrix::Counts::new(names.len()));
    for (i, name) in names.into_iter().enumerate() {
        let tag = format!("R{:04}", i + 1);
        let lower = name.to_ascii_lowercase();
        let ext = if xml::accepts(&lower) {
            "xml"
        } else if json::accepts(&lower) {
            "json"
        } else {
            "tsv"
        };
        let tmp = std::path::Path::new(field(v, "scratch")?).join(format!("{tag}.{ext}"));
        let f = zip.by_name(&name)?;
        if f.size() > LIMIT {
            return Err("Report entry too large".into());
        }
        let mut input: Box<dyn Read + '_> = if lower.ends_with(".gz") {
            Box::new(flate2::read::MultiGzDecoder::new(f))
        } else {
            Box::new(f)
        };
        let mut dest = File::create_new(&tmp)?;
        let n = std::io::copy(&mut input.by_ref().take(budget + 1), &mut dest)?;
        budget = budget
            .checked_sub(n)
            .ok_or("Reports exceed 128 MiB after decompression")?;
        drop(dest);
        let report = render(v, tmp.to_str().ok_or("Invalid scratch path")?)
            .map_err(|e| format!("{tag} ({name}): {e}"))?;
        fs::remove_file(tmp)?;
        let mut ids = BTreeSet::new();
        let mut matched = BTreeSet::new();
        let mut sums = [0u64; 3];
        for (file, bytes) in report {
            output_budget = output_budget
                .checked_sub(bytes.len())
                .ok_or("Batch output too large")?;
            if file == "matches.tsv" {
                if let Some(counts) = matrix.as_mut() {
                    counts.add(i, &bytes)?;
                }
            }
            if (matrix.is_some() && file == "matches.tsv")
                || matches!(
                    file.as_str(),
                    "summary.tsv" | "selection.tsv" | "coverage.tsv" | "ipr-coverage.tsv"
                )
            {
                let mut reader = table(&bytes);
                let header = reader.headers()?.clone();
                let w = combined.entry(file.clone()).or_insert_with(writer);
                if w.get_ref().is_empty() {
                    w.write_record(std::iter::once("report").chain(header.iter()))?;
                    w.flush()?;
                }
                for row in reader.records() {
                    let row = row?;
                    if file == "selection.tsv" || file == "summary.tsv" {
                        ids.insert(row[0].to_owned());
                    }
                    if file == "summary.tsv" {
                        if &row[2] == "matched" {
                            matched.insert(row[0].to_owned());
                        }
                        for (j, total) in sums.iter_mut().enumerate() {
                            *total += row[3 + j].parse::<u64>()?;
                        }
                    }
                    w.write_record(std::iter::once(tag.as_str()).chain(row.iter()))?;
                }
                w.flush()?;
            }
            files.push((format!("{tag}/{file}"), bytes));
        }
        summary.serialize((
            &tag,
            &name,
            field(v, "evidence")?,
            ids.len(),
            matched.len(),
            sums[0],
            sums[1],
            sums[2],
        ))?;
        info.push((tag, name, ids.len(), matched.len(), sums));
    }
    for (name, w) in combined {
        let data = w.into_inner()?;
        output_budget = output_budget
            .checked_sub(data.len())
            .ok_or("Batch output too large")?;
        files.push((format!("all-{name}"), data));
    }
    let mut index = include_str!("collection.html").to_owned();
    if let Some(counts) = matrix {
        for (key, bytes) in counts.export()? {
            output_budget = output_budget
                .checked_sub(bytes.len())
                .ok_or("Batch output too large")?;
            files.push((key, bytes));
        }
        index = index.replacen(
            r#"<nav id="links">"#,
            r#"<nav id="links"><a href="matrix.html">条目矩阵</a>"#,
            1,
        );
    }
    let data = serde_json::to_string(&(field(v, "evidence")?, info))?.replace('<', "\\u003c");
    files.push((
        "index.html".into(),
        index.replace("@DATA@", &data).into_bytes(),
    ));
    files.push(("reports.tsv".into(), summary.into_inner()?));
    if v["review-details"] == true {
        crate::local::review::pairs(&mut files, field(v, "evidence")?)?;
    }
    if v["report-audit"] == true {
        crate::local::review::audit::selection(&mut files)?;
    }
    archive(files, out)
}
