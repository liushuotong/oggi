// Isolate CPC2's fixed temporary names and reconcile its output with the input.
use super::*;
use std::{
    env,
    io::BufWriter,
    path::Path,
    process::{Command, Stdio},
};

fn stage(path: &str, dir: &Path) -> Result<Vec<(String, usize)>> {
    let mut file = BufWriter::new(File::create(dir.join("input.fa"))?);
    let mut ids = Vec::new();
    for (i, (id, seq)) in crate::files::fasta(path)?.into_iter().enumerate() {
        if id.starts_with('#')
            || id.chars().any(char::is_control)
            || seq.is_empty()
            || !seq
                .bytes()
                .all(|b| b"ACGTUN".contains(&b.to_ascii_uppercase()))
        {
            return Err("Expected transcript FASTA with A,C,G,T,U,N and non-comment IDs".into());
        }
        writeln!(
            file,
            ">record{i}\n{}",
            seq.to_ascii_uppercase().replace('U', "T")
        )?;
        ids.push((id, seq.len()));
    }
    if ids.is_empty() {
        return Err("No transcripts".into());
    }
    file.flush()?;
    Ok(ids)
}

fn verify(path: &Path, ids: &[(String, usize)], start: bool) -> Result<String> {
    let meta = path.symlink_metadata()?;
    if !meta.is_file() || meta.len() > 128 << 20 {
        return Err("Invalid or oversized CPC2 output".into());
    }
    let data = std::fs::read_to_string(path)?;
    let mut lines = data.lines();
    let mut header =
        String::from("#ID\ttranscript_length\tpeptide_length\tFickett_score\tpI\tORF_integrity\t");
    if start {
        header.push_str("ORF_Start\t");
    }
    header.push_str("coding_probability\tlabel");
    if lines.next() != Some(header.as_str()) {
        return Err("Unexpected CPC2 header".into());
    }
    let mut result = header;
    result.push('\n');
    for (i, (id, len)) in ids.iter().enumerate() {
        let row = lines.next().ok_or("Missing CPC2 record")?;
        let f: Vec<_> = row.split('\t').collect();
        if f.len() != 8 + usize::from(start)
            || f[0] != format!("record{i}")
            || f[1].parse::<usize>()? != *len
        {
            return Err("CPC2 record ID, order or length mismatch".into());
        }
        let peptide = f[2].parse::<usize>()?;
        num(f[3])?;
        if peptide > len / 3
            || !(0.0..=14.).contains(&num(f[4])?)
            || !matches!(f[5], "-1" | "1")
            || !(0.0..=1.0).contains(&num(f[f.len() - 2])?)
            || !matches!(f[f.len() - 1], "coding" | "noncoding")
        {
            return Err("Invalid CPC2 classification or numeric field".into());
        }
        if start {
            let pos = f[6].parse::<usize>()?;
            if pos > *len || (pos == 0) != (peptide == 0) {
                return Err("Invalid CPC2 start".into());
            }
        }
        writeln!(result, "{id}\t{}", f[1..].join("\t"))?;
    }
    if lines.next().is_some() {
        return Err("Extra CPC2 records".into());
    }
    Ok(result)
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let program = Path::new(field(v, "cpc2")?);
    // CPC2 1.0.1 builds an unquoted shell command from its installation path.
    if !program.is_absolute()
        || !field(v, "cpc2")?
            .bytes()
            .all(|x| x.is_ascii_alphanumeric() || b"/._-".contains(&x))
    {
        return Err("CPC2 requires a simple absolute installation path".into());
    }
    let bin = program.parent().ok_or("Missing CPC2 directory")?;
    let paths = env::var_os("PATH").unwrap_or_default();
    let search = env::join_paths(std::iter::once(bin.to_owned()).chain(env::split_paths(&paths)))?;
    let ids = stage(path, dir)?;
    let mut cmd = Command::new(program);
    cmd.current_dir(dir)
        .env("PATH", search)
        // The desktop sets PYTHONSAFEPATH. Expose only CPC2’s companion modules.
        .env("PYTHONPATH", bin)
        .env("PYTHONSAFEPATH", "1")
        .env_remove("PYTHONHOME")
        .env("PYTHONNOUSERSITE", "1")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .args(["-i", "input.fa", "-o", "result"]);
    if v["reverse"] == true {
        cmd.arg("-r");
    }
    let start = v["orf-start"] == true;
    if start {
        cmd.arg("--ORF");
    }
    super::magic::execute(&mut cmd, "CPC2")?;
    let data = verify(&dir.join("result.txt"), &ids, start)?;
    let mut summary = writer();
    super::scores(&data, &mut summary)?;
    archive(
        vec![
            ("classifications.tsv".into(), data.into_bytes()),
            ("summary.tsv".into(), summary.into_inner()?),
        ],
        out,
    )
}
