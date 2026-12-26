//! Build the data/index pair together. Never read a sidecar from the input directory.
use super::*;
use std::{
    fs,
    io::{BufRead, BufReader},
    path::Path,
};

fn count_table(data: &str, sam: bool, region: &str) -> Result<(Vec<u8>, u64)> {
    let mut table = writer();
    if sam {
        table.write_record(["reference", "length", "mapped", "unmapped"])?
    } else {
        table.write_record(["reference", "length", "records"])?
    }
    let requested = if region.is_empty() {
        None
    } else {
        let (id, span) = region.split_once(':').ok_or("Expected region")?;
        let (a, b) = span.split_once('-').ok_or("Expected region endpoints")?;
        let (a, b) = (a.parse::<i64>()?, b.parse::<i64>()?);
        if id.is_empty()
            || !id
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
            || a < 1
            || b < a
        {
            return Err("Invalid region".into());
        }
        Some((id, b as u64))
    };
    let mut seen = BTreeSet::new();
    let mut total = 0u64;
    for line in data.lines() {
        let mut fields: Vec<_> = line.split('\t').collect();
        if fields.len() != if sam { 4 } else { 3 }
            || fields[0].is_empty()
            || !seen.insert(fields[0])
        {
            return Err("Invalid index statistics".into());
        }
        let len = match fields[1] {
            "." if !sam => None,
            s => Some(s.parse::<u64>()?),
        };
        if let Some((id, end)) = requested {
            if id == fields[0] && len.is_some_and(|n| end > n) {
                return Err("Region exceeds reference length".into());
            }
        }
        for value in &mut fields[2..] {
            if !sam && *value == "." {
                *value = "0"
            }
            total = total
                .checked_add(value.parse::<u64>()?)
                .ok_or("Index count overflow")?;
        }
        table.write_record(&fields)?;
    }
    if seen.is_empty() || requested.is_some_and(|(id, _)| !seen.contains(id)) {
        return Err("Missing reference in index statistics".into());
    }
    Ok((table.into_inner()?, total))
}

pub(super) fn package(
    v: &Value,
    sam: bool,
    name: &str,
    dir: &Path,
    tmp: &Path,
    out: &mut impl Write,
) -> Result<()> {
    let exe = field(v, name)?;
    let data = if sam { "sorted.bam" } else { "sorted.bcf" };
    let index = format!("{data}.csi");

    let run = |args: &[&str], dest: &str| -> Result<()> {
        let result = Command::new(exe)
            .current_dir(dir)
            .args(args)
            .stdin(std::process::Stdio::null())
            .stdout(File::create(dir.join(dest))?)
            .output()?;
        check(&result, name, args[0])
    };
    let mark = v["mode"] == "markdup";
    if mark {
        fs::rename(tmp, dir.join("names.bam"))?;
        run(
            &["fixmate", "-m", "--no-PG", "names.bam", "fixed.bam"],
            "fix.log",
        )?;
        run(
            &[
                "sort",
                "--no-PG",
                "-T",
                "sorting",
                "-o",
                "position.bam",
                "fixed.bam",
            ],
            "sort.log",
        )?;
        run(
            &[
                "markdup",
                "--no-PG",
                "-c",
                "-s",
                "--json",
                "-f",
                "metrics.json",
                "position.bam",
                data,
            ],
            "mark.log",
        )?;
    } else {
        fs::rename(tmp, dir.join(data))?;
    }
    run(&["index", "-c", data], "index.log")?;
    if !prefix(&mut File::open(dir.join(&index))?)?.starts_with(b"CSI\x01") {
        return Err("Invalid CSI index".into());
    }
    if sam {
        run(&["idxstats", data], "stats")?;
        run(&["view", "-c", data], "total")?;
    } else {
        run(&["index", "-a", "-s", data], "stats")?;
        run(&["query", "-f", r"\n", data], "total")?;
    }
    let region = field(v, "region")?;
    let (counts, total) = count_table(&fs::read_to_string(dir.join("stats"))?, sam, region)?;
    let decoded = if sam {
        fs::read_to_string(dir.join("total"))?
            .trim()
            .parse::<u64>()?
    } else {
        fs::metadata(dir.join("total"))?.len()
    };
    if decoded != total {
        return Err("Index and decoded record counts disagree".into());
    }
    fs::write(dir.join("counts.tsv"), counts)?;
    let mut files = vec![data, &index, "counts.tsv", "summary.tsv"];
    if mark {
        let mut metrics: Value = serde_json::from_slice(&fs::read(dir.join("metrics.json"))?)?;
        run(&["view", "-c", "-f", "1024", data], "duplicates")?;
        let duplicates = fs::read_to_string(dir.join("duplicates"))?
            .trim()
            .parse::<u64>()?;
        if metrics["READ"].as_u64() != Some(total)
            || metrics["WRITTEN"].as_u64() != Some(total)
            || metrics["DUPLICATE TOTAL"].as_u64() != Some(duplicates)
        {
            return Err("Inconsistent duplicate metrics".into());
        }
        // The backend includes the absolute executable path in COMMAND.
        metrics
            .as_object_mut()
            .ok_or("Invalid duplicate metrics")?
            .remove("COMMAND");
        fs::write(
            dir.join("metrics.json"),
            serde_json::to_vec_pretty(&metrics)?,
        )?;
        files.push("metrics.json");
    }
    let mut selected = "NA".to_owned();
    if !region.is_empty() {
        let subset = if sam { "region.sam" } else { "region.vcf" };
        if sam {
            run(&["view", "-h", "--no-PG", data, region], subset)?;
        } else {
            run(
                &[
                    "view",
                    "--no-version",
                    "-Ov",
                    "--regions-overlap",
                    "1",
                    "-r",
                    region,
                    data,
                ],
                subset,
            )?;
        }
        let mut n = 0u64;
        let mut header = false;
        for line in BufReader::new(File::open(dir.join(subset))?).lines() {
            let line = line?;
            if line.starts_with(if sam { '@' } else { '#' }) {
                header |= line.starts_with(if sam { "@SQ\t" } else { "#CHROM\t" });
                continue;
            }
            let mut fields = line.split('\t');
            if !header || fields.nth(if sam { 2 } else { 0 }) != region.split_once(':').map(|x| x.0)
            {
                return Err("Unexpected region record".into());
            }
            n += 1;
        }
        if !header || n > total {
            return Err("Invalid region output".into());
        }
        selected = n.to_string();
        files.push(subset);
    }
    fs::write(
        dir.join("summary.tsv"),
        format!("records\tregion\tselected\n{total}\t{region}\t{selected}\n"),
    )?;
    let target = dir.join("bundle.zip");
    let mut zip = zip::ZipWriter::new(File::create(&target)?);
    for entry in files {
        zip.start_file(
            entry,
            zip::write::SimpleFileOptions::default()
                .large_file(true)
                .compression_method(zip::CompressionMethod::Stored),
        )?;
        io::copy(&mut File::open(dir.join(entry))?, &mut zip)?;
    }
    zip.finish()?;
    io::copy(&mut File::open(target)?, out)?;
    Ok(())
}
