//! Keep user identifiers out of the backend's FASTA and restore them by Newick span.
use super::*;
use std::{
    fs::File,
    io::BufWriter,
    path::Path,
    process::{Command, Stdio},
};

pub(super) fn infer(v: &Value, out: &mut impl Write) -> Result<()> {
    let model = field(v, "model")?;
    let flags: &[&str] = match model {
        "jc" => &["-nt"],
        "gtr" => &["-nt", "-gtr"],
        "jtt" => &[],
        "wag" => &["-wag"],
        "lg" => &["-lg"],
        _ => return Err("Unsupported FastTree model".into()),
    };
    let n = v["resamples"]
        .as_u64()
        .filter(|x| *x <= 100000)
        .ok_or("Invalid resample count")?;
    let dir = Path::new(field(v, "scratch")?);
    let mut file = BufWriter::new(File::create(dir.join("aligned.fa"))?);
    let rows = crate::files::fasta(field(v, "input")?)?;
    let width = rows[0].1.len();
    if rows.len() < 3 {
        return Err("Expected at least three aligned records".into());
    }
    let nt = flags.contains(&"-nt");
    let alphabet = if nt { "ACGTN" } else { "ACDEFGHIKLMNPQRSTVWYX" };
    let mut labels = HashMap::new();
    for (i, (id, seq)) in rows.iter().enumerate() {
        let mut seq = seq.to_ascii_uppercase().replace('.', "-");
        if nt {
            seq = seq.replace('U', "T")
        }
        if seq.len() != width
            || !seq.chars().all(|c| c == '-' || alphabet.contains(c))
            || !seq
                .chars()
                .any(|c| c != '-' && c != if nt { 'N' } else { 'X' })
        {
            return Err(format!("Invalid alignment for {model} at {id} (expected width {width}, {alphabet} and gaps)").into());
        }
        let token = format!("T{}", i + 1);
        writeln!(file, ">{token}\n{seq}")?;
        labels.insert(token, id);
    }
    file.flush()?;
    drop(file);
    let mut cmd = Command::new(field(v, "fasttree")?);
    cmd.current_dir(dir)
        .stdin(Stdio::null())
        .args(["-nopr", "-seed", "1253"])
        .args(flags);
    if n == 0 {
        cmd.arg("-nosupport");
    } else {
        cmd.arg("-boot").arg(n.to_string());
    }
    if v["gamma"] == true {
        cmd.arg("-gamma");
    }
    let result = cmd.arg("aligned.fa").output()?;
    if !result.status.success() {
        return Err(format!(
            "FastTree failed: {}",
            String::from_utf8_lossy(&result.stderr)
                .chars()
                .take(800)
                .collect::<String>()
        )
        .into());
    }
    let raw = String::from_utf8(result.stdout)?;
    let path = dir.join("inferred.nwk");
    std::fs::write(&path, &raw)?;
    let mut support = Vec::new();
    let nodes = super::rooting::read_nodes(
        "inferred",
        path.to_str().ok_or("Invalid temporary path")?,
        &mut support,
    )?;
    if nodes
        .iter()
        .any(|node| node.edges.iter().any(|(_, length)| length.is_none()))
    {
        return Err("Missing FastTree branch length".into());
    }
    let mut tree = String::new();
    let mut pos = 0;
    for tip in parse(&raw)? {
        tree.push_str(&raw[pos..tip.span.start]);
        tree.push_str(&quote(
            labels.remove(&tip.name).ok_or("Unexpected FastTree tip")?,
        ));
        pos = tip.span.end;
    }
    if !labels.is_empty() {
        return Err("Incomplete FastTree result".into());
    }
    tree.push_str(&raw[pos..]);
    if v["bundle"] != true {
        out.write_all(tree.as_bytes())?;
        return Ok(());
    }
    let mut meta = crate::analysis::writer();
    meta.write_record(["records", "columns", "model", "resamples", "gamma", "seed"])?;
    meta.serialize((rows.len(), width, model, n, v["gamma"] == true, 1253))?;
    crate::suite::archive(
        vec![
            ("tree.nwk".into(), tree.into_bytes()),
            ("support.tsv".into(), support),
            ("settings.tsv".into(), meta.into_inner()?),
            ("fasttree.log".into(), result.stderr),
        ],
        out,
    )
}
