// BWA-MEM2 strips a trailing slash and digit, even for a single file.
// Add a disposable suffix to each validated canonical identifier to keep
// the original name intact. Both mates receive the same canonical name.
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
) -> Result<()> {
    let exe = field(v, "bwa-mem2")?;
    super::magic::prepare(dir, "reads", names, fastq, 1, "bwa")?;
    if paired {
        super::magic::prepare(dir, "mate", names, fastq, 2, "bwa")?;
    }
    let cmd = || {
        let mut c = Command::new(exe);
        c.current_dir(dir).stdin(Stdio::null());
        c
    };
    super::magic::execute(
        cmd().args(["index", "ref.fa"]).stdout(Stdio::null()),
        "bwa-mem2 index",
    )?;
    for ext in ["amb", "ann", "pac", "0123", "bwt.2bit.64"] {
        if !dir
            .join(format!("ref.fa.{ext}"))
            .metadata()
            .is_ok_and(|m| m.is_file() && m.len() > 0)
        {
            return Err(format!("Incomplete BWA-MEM2 index: {ext}").into());
        }
    }
    let mut c = cmd();
    c.args(["mem", "-t", &threads.to_string(), "ref.fa", "reads.bwa"]);
    if paired {
        c.arg("mate.bwa");
    }
    super::magic::execute(
        c.stdout(File::create(dir.join("result.sam"))?),
        "bwa-mem2 mem",
    )
}
