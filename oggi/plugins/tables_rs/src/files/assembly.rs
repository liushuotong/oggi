use super::{archive, field, writer, HashSet, Result, Value, Write};
use std::io::{BufRead, BufReader};

#[derive(Default)]
pub(super) struct Record {
    pub(super) id: String,
    // A, C, G, T, N, other IUPAC symbols.
    counts: [u64; 6],
    run: u64,
    gaps: u64,
    gap_bases: u64,
    longest: u64,
    lowercase: u64,
}

impl Record {
    pub(super) fn length(&self) -> u64 {
        self.counts.iter().sum()
    }
    pub(super) fn n_runs(&self) -> (u64, u64, u64) {
        (self.gaps, self.gap_bases, self.longest)
    }
    fn gc(&self) -> Option<f64> {
        let denom = self.counts[..4].iter().sum::<u64>();
        (denom != 0).then(|| (self.counts[1] + self.counts[2]) as f64 / denom as f64)
    }
    fn push(&mut self, c: u8, gap: u64) -> Result<()> {
        let bucket = match c.to_ascii_uppercase() {
            b'A' => 0,
            b'C' => 1,
            b'G' => 2,
            b'T' => 3,
            b'N' => 4,
            b'R' | b'Y' | b'S' | b'W' | b'K' | b'M' | b'B' | b'D' | b'H' | b'V' => 5,
            _ => return Err(format!("Invalid DNA symbol in {}", self.id).into()),
        };
        self.lowercase += u64::from(c.is_ascii_lowercase());
        self.counts[bucket] += 1;
        if bucket == 4 {
            self.run += 1;
            if self.run == gap {
                self.gaps += 1;
                self.gap_bases += gap;
            } else if self.run > gap {
                self.gap_bases += 1;
            }
            self.longest = self.longest.max(self.run);
        } else {
            self.run = 0;
        }
        Ok(())
    }
    fn add(&mut self, r: &Self) {
        for (dst, src) in self.counts.iter_mut().zip(r.counts) {
            *dst += src;
        }
        self.gaps += r.gaps;
        self.gap_bases += r.gap_bases;
        self.longest = self.longest.max(r.longest);
        self.lowercase += r.lowercase;
    }
}

// Work in bounded blocks, including when the sequence has no line wrapping.
pub(super) fn read(
    path: &str,
    gap: u64,
    mut observe: impl FnMut(usize, u8),
) -> Result<Vec<Record>> {
    let mut input = BufReader::with_capacity(65536, crate::input(path)?);
    let mut records = Vec::<Record>::new();
    let mut seen = HashSet::new();
    let mut header = Vec::new();
    let mut line_start = true;
    let mut in_header = false;
    loop {
        let buf = input.fill_buf()?;
        if buf.is_empty() {
            break;
        }
        let len = buf.len();
        for &c in buf {
            if in_header {
                if c == b'\n' || c == b'\r' {
                    let id = std::str::from_utf8(&header)?
                        .split_whitespace()
                        .next()
                        .ok_or("Empty ID")?;
                    if !seen.insert(id.to_owned()) {
                        return Err("Duplicate FASTA ID".into());
                    }
                    records.push(Record {
                        id: id.into(),
                        ..Record::default()
                    });
                    header.clear();
                    in_header = false;
                    line_start = true;
                } else {
                    if header.len() >= 1_048_576 {
                        return Err("FASTA header over 1 MiB".into());
                    }
                    header.push(c);
                }
            } else if c == b'\n' || c == b'\r' {
                line_start = true;
            } else if line_start && c == b'>' {
                in_header = true;
                line_start = false;
            } else {
                records
                    .last_mut()
                    .ok_or("Missing FASTA header")?
                    .push(c, gap)?;
                observe(records.len() - 1, c.to_ascii_uppercase());
                line_start = false;
            }
        }
        input.consume(len);
    }
    if in_header || records.is_empty() || records.iter().any(|r| r.length() == 0) {
        return Err("Empty file or FASTA record".into());
    }
    Ok(records)
}

fn curve(lengths: &[u64], base: u64) -> Vec<Option<(u64, usize, u64)>> {
    let (mut i, mut covered) = (0, 0u64);
    (1..=100u128)
        .map(|pct| {
            let target = (u128::from(base) * pct).div_ceil(100) as u64;
            while i < lengths.len() && covered < target {
                covered += lengths[i];
                i += 1;
            }
            (target > 0 && covered >= target).then(|| (lengths[i - 1], i, covered))
        })
        .collect()
}
fn val<T: ToString>(x: Option<T>) -> String {
    x.map_or_else(|| "NA".into(), |a| a.to_string())
}

pub(super) fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    let min = v["minimum-length"]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or("Invalid length")?;
    let gap = v["gap-size"]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or("Invalid N run")?;
    let reference = v["reference-size"]
        .as_u64()
        .ok_or("Invalid reference length")?;
    let records = read(field(v, "input")?, gap, |_, _| {})?;
    let mut totals = Record::default();
    let mut table = writer();
    table.write_record([
        "id",
        "length",
        "included",
        "A",
        "C",
        "G",
        "T",
        "N",
        "other_iupac",
        "lowercase",
        "gc_fraction",
        "gap_count",
        "gap_bases",
        "longest_n_run",
    ])?;
    let mut lengths = Vec::new();
    let mut input_total = 0u64;
    for r in &records {
        let len = r.length();
        input_total = input_total
            .checked_add(len)
            .ok_or("Total length overflow")?;
        if len >= min {
            lengths.push(len);
            totals.add(r);
        }
        table.serialize((
            &r.id,
            len,
            len >= min,
            r.counts,
            r.lowercase,
            val(r.gc()),
            r.gaps,
            r.gap_bases,
            r.longest,
        ))?;
    }
    if lengths.is_empty() {
        return Err("No records meet the minimum length".into());
    }
    lengths.sort_unstable_by(|a, b| b.cmp(a));
    let n = lengths.len();
    let total = totals.length();
    let median = lengths[(n - 1) / 2] as f64 / 2. + lengths[n / 2] as f64 / 2.;
    let aun = lengths.iter().map(|&x| (x as f64).powi(2)).sum::<f64>() / total as f64;
    let nx = curve(&lengths, total);
    let ng = curve(&lengths, reference);
    let mut points = writer();
    points.write_record(["percent", "Nx", "Lx", "cumulative_length", "NGx", "LGx"])?;
    for i in 0..100 {
        let (x, l, bases) = nx[i].ok_or("Missing percentile")?;
        points.serialize((
            i + 1,
            x,
            l,
            bases,
            val(ng[i].map(|t| t.0)),
            val(ng[i].map(|t| t.1)),
        ))?;
    }
    let mut summary = writer();
    let mut header = vec![
        "input_records",
        "input_total",
        "minimum_length",
        "gap_size",
        "reference_size",
        "records",
        "total",
        "min",
        "max",
        "mean",
        "median",
        "auN",
        "gc_fraction",
        "n_fraction",
        "A",
        "C",
        "G",
        "T",
        "N",
        "other_iupac",
        "lowercase",
        "gap_count",
        "gap_bases",
        "longest_n_run",
    ];
    let mut row = vec![
        records.len().to_string(),
        input_total.to_string(),
        min.to_string(),
        gap.to_string(),
        val((reference > 0).then_some(reference)),
        n.to_string(),
        total.to_string(),
        lengths[n - 1].to_string(),
        lengths[0].to_string(),
        (total as f64 / n as f64).to_string(),
        median.to_string(),
        aun.to_string(),
        val(totals.gc()),
        (totals.counts[4] as f64 / total as f64).to_string(),
    ];
    row.extend(totals.counts.map(|x| x.to_string()));
    row.extend(
        [
            totals.lowercase,
            totals.gaps,
            totals.gap_bases,
            totals.longest,
        ]
        .map(|x| x.to_string()),
    );
    for (i, labels) in [
        (49, ["N50", "L50", "NG50", "LG50"]),
        (89, ["N90", "L90", "NG90", "LG90"]),
    ] {
        header.extend(labels);
        row.extend([
            val(nx[i].map(|x| x.0)),
            val(nx[i].map(|x| x.1)),
            val(ng[i].map(|x| x.0)),
            val(ng[i].map(|x| x.1)),
        ]);
    }
    summary.write_record(&header)?;
    summary.write_record(&row)?;
    let data = serde_json::to_string(&(header, row, nx, ng))?;
    let html = include_str!("assembly.html").replace("@DATA@", &data);
    archive(
        vec![
            ("summary.tsv".into(), summary.into_inner()?),
            ("records.tsv".into(), table.into_inner()?),
            ("distribution.tsv".into(), points.into_inner()?),
            ("index.html".into(), html.into_bytes()),
        ],
        out,
    )
}
