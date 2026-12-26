// HISAT2 native small-index executables. All backend paths are scratch-relative.
use super::*;
use std::{
    path::Path,
    process::{Command, Stdio},
};

pub(super) fn map(
    v: &Value,
    dir: &Path,
    names: &[String],
    paired: bool,
    fastq: bool,
    threads: u64,
    axis: &BTreeMap<String, u64>,
) -> Result<()> {
    if axis.values().sum::<u64>() >= 1u64 << 32 || axis.values().any(|&n| n > i32::MAX as u64) {
        return Err("Selected regions exceed HISAT2 small-index limits".into());
    }
    let cmd = |key: &str| -> Result<Command> {
        let mut c = Command::new(field(v, key)?);
        c.current_dir(dir)
            .stdin(Stdio::null())
            .stdout(Stdio::null());
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            c.arg0(key);
        }
        Ok(c)
    };
    super::magic::execute(
        cmd("hisat2-build-s")?.args(["-q", "target.fa", "regions"]),
        "HISAT2 index",
    )?;
    for i in 1..=8 {
        if !dir
            .join(format!("regions.{i}.ht2"))
            .symlink_metadata()
            .is_ok_and(|m| m.is_file() && m.len() > 0)
        {
            return Err(format!("Missing HISAT2 index component {i}").into());
        }
    }
    let mut c = cmd("hisat2-align-s")?;
    c.args([
        "-x",
        "regions",
        "-p",
        &threads.to_string(),
        "--reorder",
        if fastq { "-q" } else { "-f" },
    ]);
    if paired {
        for (file, end) in [("reads", 1), ("mate", 2)] {
            super::magic::prepare(dir, file, names, fastq, end, "hisat")?;
        }
        c.args(["-1", "reads.hisat", "-2", "mate.hisat"]);
    } else {
        c.args(["-U", "reads"]);
    }
    super::magic::execute(c.args(["-S", "result.sam"]), "HISAT2 alignment")
}
