//! MAFFT is run with generated IDs and fixed filenames inside the job directory.
use super::*;
use std::{
    io::BufWriter,
    path::Path,
    process::{Command, Stdio},
};
pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let strategy = field(v, "strategy")?;
    let flags: &[&str] = match strategy {
        "auto" => &["--auto"],
        "fftns2" => &["--retree", "2", "--maxiterate", "0"],
        "linsi" => &["--localpair", "--maxiterate", "1000"],
        "ginsi" => &["--globalpair", "--maxiterate", "1000"],
        "einsi" => &["--genafpair", "--maxiterate", "1000"],
        _ => return Err("Invalid MAFFT strategy".into()),
    };
    let kind = field(v, "kind")?;
    let threads = v["threads"]
        .as_u64()
        .filter(|x| *x <= 64)
        .ok_or("Invalid thread count")?;
    let dir = Path::new(field(v, "scratch")?);
    let mut cmd = Command::new(field(v, "mafft")?);
    cmd.current_dir(dir)
        .env("TMPDIR", dir)
        .env("MAFFT_TMPDIR", dir)
        .env_remove("MAFFT_BINARIES")
        .stdin(Stdio::null())
        .args(flags);
    let alphabet = match kind {
        "dna" => {
            cmd.arg("--nuc");
            "ACGTURYSWKMBDHVN"
        }
        "protein" => {
            cmd.arg("--amino");
            "ACDEFGHIKLMNPQRSTVWYBXZ"
        }
        "auto" => "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        _ => return Err("Invalid alignment type".into()),
    };
    let mut rows = crate::files::read_fasta(path, true)?;
    if rows.len() < 2 {
        return Err("MAFFT requires at least two records".into());
    }
    let mut input = BufWriter::new(File::create(dir.join("records.fa"))?);
    for (i, (header, seq)) in rows.iter_mut().enumerate() {
        seq.make_ascii_uppercase();
        seq.retain(|c| c != '-' && c != '.');
        if seq.is_empty() || !seq.chars().all(|c| alphabet.contains(c)) {
            return Err(format!("Invalid {kind} sequence at {header}").into());
        }
        writeln!(input, ">R{}\n{seq}", i + 1)?;
    }
    input.flush()?;
    drop(input);
    let dest = dir.join("result.fa");
    let result = cmd
        .args([
            "--inputorder",
            "--thread",
            &threads.to_string(),
            "records.fa",
        ])
        .stdout(File::create(&dest)?)
        .output()?;
    if !result.status.success() {
        return Err(format!(
            "MAFFT failed: {}",
            String::from_utf8_lossy(&result.stderr)
                .chars()
                .rev()
                .take(800)
                .collect::<Vec<_>>()
                .into_iter()
                .rev()
                .collect::<String>()
        )
        .into());
    }
    let aligned = crate::files::fasta(dest.to_str().ok_or("Invalid temporary path")?)?;
    if aligned.len() != rows.len() {
        return Err("Missing or additional MAFFT records".into());
    }
    let mut fasta = Vec::new();
    let mut summary = writer();
    super::formats::alignment(&aligned, &mut summary)?;
    for (i, ((header, seq), (id, line))) in rows.iter().zip(&aligned).enumerate() {
        if *id != format!("R{}", i + 1)
            || !line
                .bytes()
                .filter(|c| *c != b'-')
                .map(|c| c.to_ascii_uppercase())
                .eq(seq.bytes())
        {
            return Err(
                format!("Unexpected MAFFT identifier or content at record {}", i + 1).into(),
            );
        }
        writeln!(fasta, ">{header}")?;
        for chunk in line.as_bytes().chunks(80) {
            fasta.extend_from_slice(chunk);
            fasta.push(b'\n')
        }
    }
    if v["bundle"] != true {
        out.write_all(&fasta)?;
        return Ok(());
    }
    let mut settings = writer();
    settings.write_record(["strategy", "kind", "threads"])?;
    settings.serialize((strategy, kind, threads))?;
    archive(
        vec![
            ("aligned.fa".into(), fasta),
            ("summary.tsv".into(), summary.into_inner()?),
            ("settings.tsv".into(), settings.into_inner()?),
            ("mafft.log".into(), result.stderr),
        ],
        out,
    )
}
