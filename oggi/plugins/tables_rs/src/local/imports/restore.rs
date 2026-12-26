// Restore forward genomic slices without changing the alignment orientation.
use super::*;
use std::{
    io::{BufRead, BufReader, BufWriter, Seek, SeekFrom},
    path::Path,
};
type Axis = BTreeMap<String, u64>;
// Flatten the validated genome once. Seek by base rather than loading whole
// chromosomes or assuming fixed FASTA wrapping. Overlapping slices are distinct.
pub(super) fn extract(dir: &Path, genome: &Axis, m: &Map) -> Result<Axis> {
    if m.regions.is_empty() || m.lengths.iter().any(|(id, n)| genome.get(id) != Some(n)) {
        return Err("Missing chromosome or inconsistent length".into());
    }
    let mut offsets = BTreeMap::new();
    let mut pos = 0u64;
    let flat = dir.join("bases");
    let mut bytes = BufWriter::new(File::create(&flat)?);
    for line in BufReader::new(File::open(dir.join("genome.fa"))?).lines() {
        let line = line?;
        if let Some(id) = line.strip_prefix('>') {
            offsets.insert(id.to_owned(), pos);
        } else {
            bytes.write_all(line.as_bytes())?;
            pos += line.len() as u64;
        }
    }
    bytes.flush()?;
    drop(bytes);
    let mut input = File::open(flat)?;
    let mut target = BufWriter::new(File::create(dir.join("target.fa"))?);
    let mut sizes = Axis::new();
    let mut budget = 8u64 << 30;
    for (id, r) in &m.regions {
        budget = budget
            .checked_sub(r.width)
            .ok_or("Regional FASTA exceeds 8 GiB")?;
        input.seek(SeekFrom::Start(offsets[&r.chrom] + r.offset))?;
        writeln!(target, ">{id}")?;
        if std::io::copy(&mut (&mut input).take(r.width), &mut target)? != r.width {
            return Err("Truncated region".into());
        }
        writeln!(target)?;
        sizes.insert(id.clone(), r.width);
    }
    target.flush()?;
    Ok(sizes)
}

pub(crate) mod miniprot;
struct Slice {
    chrom: String,
    offset: u64,
    width: u64,
    length: u64,
}
impl Slice {
    fn one(&self, pos: u64, span: u64) -> Result<u64> {
        if pos == 0 || pos > self.width || span == 0 || span > self.width - pos + 1 {
            return Err("Position outside slice".into());
        }
        Ok(self.offset + pos)
    }
}
#[derive(Default)]
pub(super) struct Map {
    regions: BTreeMap<String, Slice>,
    lengths: BTreeMap<String, u64>,
}
impl Map {
    fn read(path: &str) -> Result<Self> {
        let mut m = Map::default();
        for row in rows(path, &["region", "chrom", "start", "end", "length"])? {
            let (id, chrom) = (&row[0], &row[1]);
            for name in [id, chrom] {
                if name.starts_with(['*', '=', '@', '#'])
                    || !name
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"._:-".contains(&b))
                {
                    return Err("Invalid region or chromosome name".into());
                }
            }
            let offset = row[2].parse::<u64>()?;
            let end = row[3].parse::<u64>()?;
            let length = row[4].parse::<u64>()?;
            if offset >= end
                || end > length
                || m.lengths
                    .insert(chrom.clone(), length)
                    .is_some_and(|x| x != length)
            {
                return Err("Invalid region or inconsistent chromosome length".into());
            }
            if m.regions
                .insert(
                    id.clone(),
                    Slice {
                        chrom: chrom.clone(),
                        offset,
                        width: end - offset,
                        length,
                    },
                )
                .is_some()
            {
                return Err("Duplicate region identifier".into());
            }
        }
        Ok(m)
    }
    fn get(&self, id: &str) -> Result<&Slice> {
        self.regions
            .get(id)
            .ok_or_else(|| format!("Unknown region {id}").into())
    }
    fn gff(&self, line: &str, out: &mut impl Write) -> Result<bool> {
        if line == "##FASTA" || line.starts_with('>') {
            return Err("Embedded FASTA is not supported".into());
        }
        if line.starts_with("##gff-version") {
            if line.trim() != "##gff-version 3" {
                return Err("Expected GFF3".into());
            }
            return Ok(false);
        }
        if line.starts_with("##sequence-region") {
            let f: Vec<_> = line.split_whitespace().collect();
            if f.len() != 4 {
                return Err("Invalid sequence-region".into());
            }
            let r = self.get(f[1])?;
            let (a, b) = (f[2].parse::<u64>()?, f[3].parse::<u64>()?);
            if a == 0 || a > b || b > r.width {
                return Err("Invalid sequence-region bounds".into());
            }
            return Ok(false);
        }
        if let Some(paf) = line.strip_prefix("##PAF") {
            let mut f: Vec<_> = paf.trim_start().split('\t').map(str::to_string).collect();
            if f.len() < 12 {
                return Err("Invalid embedded PAF".into());
            }
            if f[5] != "*" {
                let r = self.get(&f[5])?;
                let (a, b) = (f[7].parse::<u64>()?, f[8].parse::<u64>()?);
                if f[6].parse::<u64>()? != r.width || a >= b || b > r.width {
                    return Err("Invalid embedded PAF span".into());
                }
                f[5] = r.chrom.clone();
                f[6] = r.length.to_string();
                f[7] = (a + r.offset).to_string();
                f[8] = (b + r.offset).to_string();
            }
            writeln!(out, "##PAF\t{}", f.join("\t"))?;
            return Ok(false);
        }
        if line.starts_with('#') {
            writeln!(out, "{line}")?;
            return Ok(false);
        }
        let f: Vec<_> = line.split('\t').collect();
        if f.len() != 9
            || !matches!(f[6], "+" | "-" | "." | "?")
            || !matches!(f[7], "0" | "1" | "2" | ".")
        {
            return Err("Invalid GFF3 fields".into());
        }
        let r = self.get(f[0])?;
        let a = r.one(f[3].parse()?, 1)?;
        let b = r.one(f[4].parse()?, 1)?;
        if a > b {
            return Err("Reversed GFF3 interval".into());
        }
        writeln!(
            out,
            "{}\t{}\t{}\t{a}\t{b}\t{}\t{}\t{}\t{}",
            r.chrom, f[1], f[2], f[5], f[6], f[7], f[8]
        )?;
        Ok(true)
    }
    fn sam(&self, line: &str, out: &mut impl Write) -> Result<()> {
        let mut f: Vec<_> = line.split('\t').map(str::to_string).collect();
        if f.len() < 11 {
            return Err("Short SAM record".into());
        }
        let flag = f[1].parse::<u16>()?;
        let pos = f[3].parse::<u64>()?;
        let mate = f[7].parse::<u64>()?;
        let mut tlen = f[8].parse::<i32>()?;
        f[4].parse::<u8>()?;
        let id = f[2].clone();
        if id == "*" {
            if pos != 0 || flag & 4 == 0 || f[5] != "*" {
                return Err("Invalid unmapped record".into());
            }
        } else {
            let r = self.get(&id)?;
            let span = if f[5] == "*" && flag & 4 != 0 {
                1
            } else {
                cigar(&f[5])?
            };
            f[3] = r.one(pos, span)?.to_string();
            f[2] = r.chrom.clone();
        }
        if f[6] == "*" {
            if mate != 0 {
                return Err("Mate position without reference".into());
            }
        } else {
            let other = if f[6] == "=" { &id } else { &f[6] };
            let r = self.get(other)?;
            if other != &id {
                // Different slices have independent origins. Absolute TLEN
                // cannot be recovered from a position alone.
                tlen = 0;
                f[1] = (flag & !2).to_string();
            }
            if mate > 0 {
                let mc = f[11..]
                    .iter()
                    .find_map(|x| x.strip_prefix("MC:Z:"))
                    .filter(|x| *x != "*");
                f[7] = r
                    .one(mate, mc.map(cigar).transpose()?.unwrap_or(1))?
                    .to_string();
            }
            f[6] = if r.chrom == f[2] {
                "=".into()
            } else {
                r.chrom.clone()
            };
        }
        f[8] = tlen.to_string();
        for tag in &mut f[11..] {
            if let Some(sa) = tag.strip_prefix("SA:Z:") {
                let mut result = String::from("SA:Z:");
                for item in sa.strip_suffix(';').unwrap_or(sa).split(';') {
                    let a: Vec<_> = item.split(',').collect();
                    if a.len() != 6 || !matches!(a[2], "+" | "-") {
                        return Err("Invalid SA tag".into());
                    }
                    let r = self.get(a[0])?;
                    let start = r.one(a[1].parse()?, cigar(a[3])?)?;
                    write!(result, "{},{},{};", r.chrom, start, a[2..].join(","))?;
                }
                *tag = result;
            } else if ["XA:", "OA:", "CC:", "CP:", "OP:", "SA:"]
                .iter()
                .any(|prefix| tag.starts_with(prefix))
            {
                return Err("Unsupported coordinate-bearing SAM tag".into());
            }
        }
        writeln!(out, "{}", f.join("\t"))?;
        Ok(())
    }
}
pub(super) fn cigar(s: &str) -> Result<u64> {
    let (mut span, mut n) = (0u64, 0u64);
    for b in s.bytes() {
        if b.is_ascii_digit() {
            n = n
                .checked_mul(10)
                .and_then(|x| x.checked_add((b - b'0') as u64))
                .ok_or("CIGAR overflow")?;
        } else {
            if n == 0 || !b"MIDNSHP=X".contains(&b) {
                return Err("Invalid CIGAR".into());
            }
            if b"MDN=X".contains(&b) {
                span = span.checked_add(n).ok_or("CIGAR overflow")?
            }
            n = 0;
        }
    }
    if n != 0 || span == 0 {
        return Err("Missing CIGAR reference span".into());
    }
    Ok(span)
}
pub(super) fn run(op: &str, v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let m = Map::read(field(v, "regions")?)?;
    let sam = op == "restore-sam";
    if v["reference"].as_str().is_some_and(|r| !r.is_empty()) {
        if sam {
            return super::magic::run(op, v, path, Some(&m), out);
        }
        return miniprot::regional(v, path, &m, out);
    }
    rewrite(&m, sam, path, out)
}
pub(super) fn rewrite(m: &Map, sam: bool, path: &str, out: &mut impl Write) -> Result<()> {
    if sam {
        writeln!(out, "@HD\tVN:1.6\tSO:unsorted")?;
        for (id, len) in &m.lengths {
            if *len > i32::MAX as u64 {
                return Err("Reference too long for SAM".into());
            }
            writeln!(out, "@SQ\tSN:{id}\tLN:{len}")?;
        }
    } else {
        writeln!(out, "##gff-version 3")?;
        for (id, len) in &m.lengths {
            writeln!(out, "##sequence-region {id} 1 {len}")?
        }
    }
    let mut records = 0usize;
    let mut seen = BTreeSet::new();
    for (i, line) in BufReader::new(crate::input(path)?).lines().enumerate() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        if sam && line.starts_with('@') {
            if records > 0 {
                return Err("SAM header after records".into());
            }
            let mut tags = line.split('\t');
            match tags.next() {
                Some("@HD") => (),
                Some("@SQ") => {
                    let id = tags
                        .clone()
                        .find_map(|t| t.strip_prefix("SN:"))
                        .ok_or("Missing SN")?;
                    let len = tags
                        .find_map(|t| t.strip_prefix("LN:"))
                        .ok_or("Missing LN")?
                        .parse::<u64>()?;
                    if m.get(id)?.width != len || !seen.insert(id.to_string()) {
                        return Err("Invalid SAM sequence dictionary".into());
                    }
                }
                Some("@RG" | "@PG" | "@CO") => writeln!(out, "{line}")?,
                _ => return Err("Unknown SAM header".into()),
            }
            continue;
        }
        let emitted = if sam {
            m.sam(&line, out).map(|_| true)
        } else {
            m.gff(&line, out)
        };
        records += usize::from(emitted.map_err(|e| format!("Line {}: {e}", i + 1))?);
    }
    if records == 0 {
        return Err("No coordinate records".into());
    }
    Ok(())
}
