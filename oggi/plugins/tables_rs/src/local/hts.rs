// Keep inputs local. Only the selected file handle reaches htslib, never a
// URL, user-supplied command line, reference file or external index.
mod indexed;
pub(super) mod variants;
use super::*;
use flate2::read::MultiGzDecoder;
use std::{
    io::{self, Seek},
    process::Command,
};

fn prefix(f: &mut File) -> Result<Vec<u8>> {
    let mut magic = [0; 2];
    f.read_exact(&mut magic)?;
    f.rewind()?;
    let mut bytes = Vec::new();
    if magic == [31, 139] {
        MultiGzDecoder::new(&mut *f)
            .take(16)
            .read_to_end(&mut bytes)?;
    } else {
        (&mut *f).take(16).read_to_end(&mut bytes)?;
    }
    f.rewind()?;
    Ok(bytes)
}

pub(super) fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let sam = op == "sam-flags";
    let name = if sam { "samtools" } else { "bcftools" };
    let mode = field(v, "mode")?;
    let mut filter = vec!["view", "--no-version", "-Ov"];
    let qual;
    if mode == "filter" {
        match field(v, "filter-status")? {
            "pass" => filter.extend(["-f", "PASS"]),
            "pass-or-missing" => filter.extend(["-f", "PASS,."]),
            "any" => {}
            _ => return Err("Invalid FILTER setting".into()),
        }
        let value = v["min-qual"].as_f64().ok_or("Invalid QUAL")?;
        if value >= 0. {
            qual = format!(r#"QUAL!="." && QUAL>={value}"#);
            filter.extend(["-i", &qual]);
        } else if value != -1. || filter.len() == 3 {
            return Err("Invalid filter criteria".into());
        }
        filter.push("-");
    }
    let args: &[&str] = match (sam, mode) {
        (false, "filter") => &filter,
        (true, "markdup") => &["sort", "-n", "--no-PG", "-T", "names", "-O", "BAM", "-"],
        (true, "flagstat") => &["flagstat", "-O", "tsv", "-"],
        (true, "bam") => &["view", "--no-PG", "-b", "-"],
        (true, "sam") => &["view", "--no-PG", "-h", "-"],
        (true, "sort" | "indexed") => &["sort", "--no-PG", "-T", "sort-temp", "-O", "BAM", "-"],
        (false, "stats") => &["stats", "-"],
        (false, "vcf") => &["view", "--no-version", "-Ov", "-"],
        (false, "vcf.gz") => &["view", "--no-version", "-Oz", "-"],
        (false, "bcf") => &["view", "--no-version", "-Ob", "-"],
        (false, "sort" | "indexed") => &["sort", "-T", "sort-temp", "-Ob", "-"],
        _ => return Err("Unsupported local file operation".into()),
    };
    let path = field(v, "input")?;
    let mut input = File::open(path)?;
    let sig = prefix(&mut input)?;
    if sig.starts_with(b"CRAM")
        || (sam && (sig.starts_with(b"BCF\x02") || sig.starts_with(b"##fileformat=")))
        || (!sam && !(sig.starts_with(b"BCF\x02") || sig.starts_with(b"##fileformat=VCF")))
    {
        return Err("Unexpected file format; use SAM/BAM or VCF/BCF respectively".into());
    }
    let scratch = std::path::Path::new(field(v, "scratch")?);
    let tmp = scratch.join("result");
    let result = Command::new(field(v, name)?)
        .args(args)
        .current_dir(scratch)
        .stdin(input)
        .stdout(File::create(&tmp)?)
        .output()?;
    check(&result, name, mode)?;
    let mut file = File::open(&tmp)?;
    let head = prefix(&mut file)?;
    let valid = match (sam, mode) {
        (true, "flagstat") => head.first().is_some_and(u8::is_ascii_digit) && head.contains(&b'\t'),
        (true, "sam") => !head.is_empty() && !head.contains(&0),
        (true, _) => head.starts_with(b"BAM\x01"),
        (false, "stats") => head.starts_with(b"#"),
        (false, "vcf" | "vcf.gz" | "filter") => head.starts_with(b"##fileformat=VCF"),
        (false, _) => head.starts_with(b"BCF\x02"),
    };
    if !valid {
        return Err("Unexpected output from local backend".into());
    }
    if matches!(mode, "indexed" | "markdup") {
        drop(file);
        return indexed::package(v, sam, name, scratch, &tmp, out);
    }
    io::copy(&mut file, out)?;
    Ok(())
}

fn check(result: &std::process::Output, name: &str, mode: &str) -> Result<()> {
    let diagnostic = String::from_utf8_lossy(&result.stderr);
    if !result.status.success()
        || diagnostic.lines().any(|line| {
            line.starts_with("[E::")
                || line.contains("truncated")
                || line.contains("fail to load index")
                || line.contains("reverting to slow method")
                || line.contains("EOF marker is absent")
        })
    {
        return Err(format!(
            "{name} {mode} failed: {}",
            diagnostic.chars().take(800).collect::<String>()
        )
        .into());
    }
    Ok(())
}
