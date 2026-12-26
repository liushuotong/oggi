//! Convert tabular observations to MCScanX pairwise input in a private job directory.
use super::*;
use crate::visual::{anchors, publish_plot};
use std::{
    io::{BufRead, BufReader, BufWriter},
    path::Path,
    process::Command,
};

fn identifier(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 120
        && s.bytes()
            .all(|b| b.is_ascii_graphic() && !matches!(b, b'&' | b'#'))
}
fn positions(path: &str, legacy: bool, dir: &Path) -> Result<BTreeSet<String>> {
    let mut genes = BTreeSet::new();
    let mut w = BufWriter::new(File::create(dir.join("job.gff"))?);
    for (i, line) in BufReader::new(crate::input(path)?).lines().enumerate() {
        let line = line?;
        let line = line.trim_start_matches('\u{feff}');
        if line.trim().is_empty() || line.starts_with('#') {
            continue;
        }
        let f: Vec<_> = line.split('\t').collect();
        let [chr, b, c, d] = f.as_slice() else {
            return Err(format!("Expected four position columns at row {}", i + 1).into());
        };
        let (id, start, end) = if legacy {
            (b, c.parse::<i32>()?, d.parse::<i32>()?)
        } else {
            (
                d,
                b.parse::<i32>()?
                    .checked_add(1)
                    .ok_or("Position overflow")?,
                c.parse::<i32>()?,
            )
        };
        if !identifier(chr)
            || !identifier(id)
            || start < 1
            || start > end
            || !genes.insert(id.to_string())
        {
            return Err(format!("Invalid position or repeated ID at row {}", i + 1).into());
        }
        writeln!(w, "{chr}\t{id}\t{start}\t{end}")?;
    }
    w.flush()?;
    Ok(genes)
}
fn hits(path: &str, genes: &BTreeSet<String>, dir: &Path, computed: bool) -> Result<()> {
    let mut w = BufWriter::new(File::create(dir.join("job.blast"))?);
    let mut found = false;
    for (i, line) in BufReader::new(crate::input(path)?).lines().enumerate() {
        let line = line?;
        let line = line.trim_start_matches('\u{feff}');
        if line.trim().is_empty() || line.starts_with('#') {
            continue;
        }
        let f: Vec<_> = line.split('\t').collect();
        if f.len() != 12
            || !genes.contains(f[0])
            || !genes.contains(f[1])
            || !(0.0..=100.).contains(&num(f[2])?)
            || f[3..10].iter().enumerate().any(|(j, n)| {
                n.parse::<u64>()
                    .map_or(true, |x| x == 0 && !matches!(j, 1 | 2))
            })
            || num(f[10])? < 0.
            || num(f[11])? < 0.
        {
            return Err(format!(
                "Invalid twelve-column hit or missing position at row {}",
                i + 1
            )
            .into());
        }
        if f[0] != f[1] {
            found = true;
            writeln!(w, "{line}")?
        }
    }
    if !found && !computed {
        return Err("No non-self pairs".into());
    }
    w.flush()?;
    Ok(())
}

pub(crate) fn run(v: &Value, path: &str, bundle: bool, out: &mut impl Write) -> Result<()> {
    let dir = Path::new(field(v, "scratch")?);
    let bed = field(v, "positions")?;
    let genes = positions(bed, v["id-second"] == true, dir)?;
    let mut files = Vec::new();
    if v["diamond"] == true {
        let comparison = crate::local::diamond::compare(v, path, Some(&genes))?;
        hits(
            comparison.path.to_str().ok_or("Invalid scratch path")?,
            &genes,
            dir,
            true,
        )?;
        if bundle {
            files.extend(comparison.files()?);
        }
    } else {
        hits(path, &genes, dir, false)?;
    }
    let result = Command::new(field(v, "mcscanx-bin")?)
        .current_dir(dir)
        .args(["-a", "job"])
        .output()?;
    if !result.status.success() {
        return Err(format!(
            "MCScanX failed ({}): {}",
            result.status,
            String::from_utf8_lossy(&result.stderr)
        )
        .into());
    }
    let report = dir.join("job.collinearity");
    let gff = dir.join("job.gff");
    let data = std::fs::read_to_string(&report)?;
    let mut summary = writer();
    let empty = !data.lines().any(|l| l.starts_with("## Alignment "));
    if empty {
        if !data
            .lines()
            .any(|l| l.starts_with("# Number of collinear genes: 0,"))
            || data
                .lines()
                .any(|l| !l.trim().is_empty() && !l.starts_with('#'))
        {
            return Err("Unrecognized MCScanX output".into());
        }
        if !bundle {
            return Err("MCScanX reported no blocks to plot".into());
        }
        summary.write_record(["block", "pair", "orientation", "anchors"])?;
    } else {
        blocks(&data, &mut summary)?;
    }
    if !empty {
        let interactive = bundle || v["interactive"] == true;
        let plot = anchors::render(
            report.to_str().ok_or("Invalid scratch path")?,
            gff.to_str().ok_or("Invalid scratch path")?,
            true,
            interactive,
        )?;
        if !bundle {
            return publish_plot(plot, false, interactive, out);
        }
        let mut html = Vec::new();
        publish_plot(plot, false, true, &mut html)?;
        files.push(("dotplot.html".into(), html));
    }
    files.extend([
        ("blocks.tsv".into(), summary.into_inner()?),
        ("job.collinearity".into(), data.into_bytes()),
        ("positions.tsv".into(), std::fs::read(gff)?),
        ("run.log".into(), [result.stdout, result.stderr].concat()),
    ]);
    archive(files, out)
}
