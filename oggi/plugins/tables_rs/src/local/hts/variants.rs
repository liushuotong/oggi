// Only fixed local names reach the callers. Never reuse user-side index files.
use super::*;
use crate::local::comparisons::stage;
use std::{
    fs,
    io::{BufRead, BufReader, BufWriter},
    path::Path,
    process::Stdio,
};

type Axis = BTreeMap<String, u64>;
struct Job<'a> {
    dir: &'a Path,
    v: &'a Value,
}
impl Job<'_> {
    fn run(
        &self,
        tool: &str,
        args: &[&str],
        input: Option<File>,
        output: Option<&str>,
    ) -> Result<String> {
        let stdout = match output {
            Some(name) => Stdio::from(File::create(self.dir.join(name))?),
            None => Stdio::null(),
        };
        let mut cmd = Command::new(field(self.v, tool)?);
        #[cfg(unix)]
        if tool == "freebayes" {
            use std::os::unix::process::CommandExt;
            cmd.arg0("freebayes");
        }
        let result = cmd
            .current_dir(self.dir)
            .args(args)
            .stdin(input.map_or_else(Stdio::null, Stdio::from))
            .stdout(stdout)
            .output()?;
        check(&result, tool, args.first().copied().unwrap_or(""))?;
        Ok(String::from_utf8_lossy(&result.stderr).into_owned())
    }
    fn reference(&self) -> Result<Axis> {
        let raw = self.dir.join("staged");
        let lengths = stage(
            crate::input(field(self.v, "reference")?)?,
            &raw,
            &mut (8u64 << 30),
        )?;
        if lengths
            .keys()
            .any(|id| id.starts_with(['#', '*', '=']) || id.contains([',', '<', '>', '"', '\\']))
        {
            return Err("Invalid VCF contig identifier".into());
        }
        // faidx requires constant line widths within each sequence.
        let mut w = BufWriter::new(File::create(self.dir.join("reference.fa"))?);
        let mut col = 0;
        for line in BufReader::new(File::open(&raw)?).lines() {
            let line = line?;
            if line.starts_with('>') {
                if col != 0 {
                    writeln!(w)?;
                    col = 0;
                }
                writeln!(w, "{line}")?;
            } else {
                let mut s = line.as_bytes();
                while !s.is_empty() {
                    let n = (60 - col).min(s.len());
                    w.write_all(&s[..n])?;
                    s = &s[n..];
                    col += n;
                    if col == 60 {
                        writeln!(w)?;
                        col = 0;
                    }
                }
            }
        }
        if col != 0 {
            writeln!(w)?;
        }
        w.flush()?;
        fs::remove_file(raw)?;
        self.run("samtools", &["faidx", "reference.fa"], None, None)?;
        let mut indexed = Axis::new();
        for line in BufReader::new(File::open(self.dir.join("reference.fa.fai"))?).lines() {
            let line = line?;
            let f: Vec<_> = line.split('\t').collect();
            if f.len() != 5 || indexed.insert(f[0].into(), f[1].parse()?).is_some() {
                return Err("Malformed FASTA index".into());
            }
        }
        if lengths != indexed {
            return Err("Invalid FASTA index dictionary".into());
        }
        Ok(lengths)
    }
    fn call(&self, input: File, axis: &Axis) -> Result<String> {
        self.run(
            "samtools",
            &["sort", "--no-PG", "-T", "sort", "-O", "BAM", "-"],
            Some(input),
            Some("reads.bam"),
        )?;
        self.run("samtools", &["quickcheck", "-v", "reads.bam"], None, None)?;
        self.run(
            "samtools",
            &["view", "--no-PG", "-H", "reads.bam"],
            None,
            Some("dict.sam"),
        )?;
        let mut seen = BTreeSet::new();
        for line in BufReader::new(File::open(self.dir.join("dict.sam"))?).lines() {
            let line = line?;
            if !line.starts_with("@SQ\t") {
                continue;
            }
            let tag = |key: &str| {
                line.split('\t')
                    .find_map(|s| s.strip_prefix(key))
                    .ok_or("Missing SAM sequence tag")
            };
            let id = tag("SN:")?;
            if !seen.insert(id.to_owned()) || axis.get(id) != Some(&tag("LN:")?.parse::<u64>()?) {
                return Err(format!("Alignment dictionary mismatch: {id}").into());
            }
        }
        if seen.is_empty() {
            return Err("Missing SAM sequence dictionary".into());
        }
        self.run("samtools", &["index", "reads.bam"], None, None)?;
        if !self.dir.join("reads.bam.bai").metadata()?.is_file() {
            return Err("Missing BAM index".into());
        }
        if self.v["mode"] == "call" {
            self.run(
                "bcftools",
                &[
                    "mpileup",
                    "--no-version",
                    "-Ob",
                    "-o",
                    "pileup.bcf",
                    "-f",
                    "reference.fa",
                    "reads.bam",
                ],
                None,
                None,
            )?;
            self.run(
                "bcftools",
                &["call", "--no-version", "-mv", "-Ov", "pileup.bcf"],
                None,
                Some("calls.vcf"),
            )?;
        } else {
            self.run(
                "freebayes",
                &["-f", "reference.fa", "reads.bam"],
                None,
                Some("calls.vcf"),
            )?;
        }
        self.run(
            "bcftools",
            &[
                "norm",
                "--no-version",
                "-N",
                "-c",
                "e",
                "-f",
                "reference.fa",
                "-Ov",
                "calls.vcf",
            ],
            None,
            None,
        )
    }
}

fn audit(path: &Path, axis: &Axis, called: bool, freebayes: bool) -> Result<Vec<u8>> {
    let mut header = false;
    let mut width = 0;
    let mut source = false;
    let mut counts = BTreeMap::<&str, [usize; 5]>::new();
    for (i, line) in BufReader::new(File::open(path)?).lines().enumerate() {
        let line = line?;
        if i == 0 && !line.starts_with("##fileformat=VCFv4.") {
            return Err("Missing VCF version".into());
        }
        if line.starts_with("##") && !header {
            source |= line.to_ascii_lowercase().starts_with("##source=freebayes");
            continue;
        }
        let r: Vec<_> = line.split('\t').collect();
        if !header {
            if !line.starts_with("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO")
                || (called && (r.len() < 10 || r[8] != "FORMAT"))
            {
                return Err("Invalid VCF column header".into());
            }
            width = r.len();
            header = true;
            continue;
        }
        if r.len() != width || r[3].is_empty() || r[4].is_empty() {
            return Err("Invalid VCF row".into());
        }
        let (id, &len) = axis.get_key_value(r[0]).ok_or("Unknown VCF contig")?;
        let pos = r[1].parse::<u64>()?;
        if pos == 0 || pos > len || r[3].len() as u64 > len - pos + 1 {
            return Err("VCF position outside reference".into());
        }
        if r[5] != "." && !r[5].parse::<f64>()?.is_finite() {
            return Err("Nonfinite VCF quality".into());
        }
        let n = counts.entry(id).or_default();
        n[0] += 1;
        // A non-variant record is valid in normalization mode. Count the
        // record, but do not turn a missing ALT into a symbolic allele.
        if !called && r[4] == "." {
            continue;
        }
        for alt in r[4].split(',') {
            if alt.is_empty() || alt == "." {
                return Err("Missing alternate allele".into());
            }
            let idx = if !alt.bytes().all(|b| b.is_ascii_alphabetic()) {
                4
            } else if alt.len() > r[3].len() {
                2
            } else if alt.len() < r[3].len() {
                3
            } else if alt.len() == 1 {
                1
            } else {
                4
            };
            n[idx] += 1;
        }
    }
    if !header || (freebayes && !source) {
        return Err("Incomplete VCF output".into());
    }
    let mut w = writer();
    w.write_record([
        "contig",
        "records",
        "snv_alt",
        "longer_alt",
        "shorter_alt",
        "other_alt",
    ])?;
    for id in axis.keys() {
        let values = counts.get(id.as_str()).copied().unwrap_or_default();
        w.write_record(std::iter::once(id.clone()).chain(values.map(|n| n.to_string())))?;
    }
    Ok(w.into_inner()?)
}

pub(in crate::local) fn run(v: &Value, freebayes: bool, out: &mut impl Write) -> Result<()> {
    let called = freebayes || v["mode"] == "call";
    let dir = Path::new(field(v, "scratch")?);
    let job = Job { dir, v };
    let mut input = File::open(field(v, "input")?)?;
    let sig = prefix(&mut input)?;
    if !(if called {
        sig.starts_with(b"BAM\x01")
            || sig.starts_with(b"@SQ\t")
            || sig.starts_with(b"@HD\t")
            || sig.starts_with(b"@RG\t")
            || sig.starts_with(b"@CO\t")
            || sig.starts_with(b"@PG\t")
    } else {
        sig.starts_with(b"##fileformat=VCF") || sig.starts_with(b"BCF\x02")
    }) {
        return Err("Unexpected alignment or variant format".into());
    }
    let axis = job.reference()?;
    let diagnostics = if called {
        job.call(input, &axis)?
    } else {
        job.run(
            "bcftools",
            &[
                "norm",
                "--no-version",
                "-c",
                "e",
                "-f",
                "reference.fa",
                "-m",
                "-any",
                "-Ov",
                "-",
            ],
            Some(input),
            Some("calls.vcf"),
        )?
    };
    let path = dir.join("calls.vcf");
    let summary = audit(&path, &axis, called, freebayes)?;
    if v["report"] == true {
        if path.metadata()?.len() > 256 << 20 {
            return Err("VCF exceeds report limit, choose direct output".into());
        }
        archive(
            vec![
                ("calls.vcf".into(), fs::read(path)?),
                ("counts.tsv".into(), summary),
                ("validation.txt".into(), diagnostics.into_bytes()),
            ],
            out,
        )
    } else {
        io::copy(&mut File::open(path)?, out)?;
        Ok(())
    }
}
