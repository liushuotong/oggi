// Descriptive plant assembly landmarks. No monomers or subsequences are exported.
use super::*;
use crate::analysis::{finish, svg, xml};
const WINDOW: usize = 10_000;
const MIN_ARRAY: usize = 100_000;
mod sliding;
use sliding::{Evidence, Options};
struct Array {
    start: usize,
    end: usize,
    period: usize,
    hits: usize,
    total: usize,
}
#[derive(Default)]
struct Report {
    arrays: Vec<Array>,
    evidence: Vec<Evidence>,
    left: Option<(usize, usize)>,
    right: Option<(usize, usize)>,
    ambiguous: usize,
}
struct Scan {
    opt: Options,
    tick: usize,
    windows: usize,
    first: Vec<u8>,
    last: Vec<u8>,
    block: Vec<u8>,
    offset: usize,
    recent: Vec<usize>,
    report: Report,
}
impl Scan {
    fn new(opt: Options) -> Self {
        Self {
            opt,
            tick: 0,
            windows: 0,
            first: Vec::new(),
            last: Vec::new(),
            block: Vec::new(),
            offset: 0,
            recent: vec![0; 65536],
            report: Report::default(),
        }
    }
    fn push(&mut self, c: u8) {
        if !b"ACGT".contains(&c) {
            self.report.ambiguous += 1;
        }
        if self.first.len() < WINDOW {
            self.first.push(c);
        }
        if self.last.len() == 2 * WINDOW {
            self.last.drain(..WINDOW);
        }
        self.last.push(c);
        self.block.push(c);
        if self.block.len() == self.opt.width {
            self.score();
            self.offset += self.opt.step;
            self.block.drain(..self.opt.step);
        }
    }
    fn score(&mut self) {
        let seq = &self.block;
        if seq.len() < self.opt.width / 2 || (self.opt.sliding && seq.len() != self.opt.width) {
            return;
        }
        if self.opt.sliding {
            self.windows += 1;
            if self.windows > 1_000_000 {
                return;
            }
        }
        // Positions in different windows must not collide even when they overlap.
        let base = self.tick;
        self.tick += seq.len();
        // Count distances between consecutive identical 8-mers. Short simple
        // repeats compete for the mode so their harmonics do not qualify.
        let mut votes = [0usize; 1001];
        let (mut word, mut valid) = (0u16, 0);
        for (i, &c) in seq.iter().enumerate() {
            let bits = match c {
                b'A' => 0,
                b'C' => 1,
                b'G' => 2,
                b'T' => 3,
                _ => {
                    valid = 0;
                    continue;
                }
            };
            word = (word << 2) | bits;
            valid += 1;
            if valid < 8 {
                continue;
            }
            let pos = base + i + 1;
            let prev = std::mem::replace(&mut self.recent[word as usize], pos);
            if prev > base && pos - prev <= self.opt.high {
                votes[pos - prev] += 1
            }
        }
        let period = (1..=self.opt.high)
            .min_by_key(|&d| std::cmp::Reverse(votes[d]))
            .unwrap();

        let total = seq.len() - period;
        let hits = seq
            .iter()
            .zip(&seq[period..])
            .filter(|&(a, b)| a == b && b"ACGT".contains(a))
            .count();
        let pass =
            period >= self.opt.low && votes[period] * 10 >= seq.len() && hits * 5 >= total * 4;
        if self.opt.sliding {
            self.report.evidence.push(Evidence {
                start: self.offset,
                period,
                votes: votes[period],
                hits,
                total,
                pass,
            });
        }
        if !pass {
            return;
        }
        let end = self.offset + seq.len();
        if let Some(a) = self.report.arrays.last_mut() {
            if a.end >= self.offset && a.period == period {
                a.end = end;
                a.hits += hits;
                a.total += total;
                return;
            }
        }
        self.report.arrays.push(Array {
            start: self.offset,
            end,
            period,
            hits,
            total,
        });
    }
    fn finish(&mut self, ends: bool) -> Report {
        self.score();
        self.report
            .arrays
            .retain(|a| a.end - a.start >= self.opt.span);
        if ends {
            let len = self.offset + self.block.len();
            let width = WINDOW.min(len / 2);
            self.report.left = terminal(&self.first[..width], b"CCCTAAA", false);
            self.report.right = terminal(&self.last[self.last.len() - width..], b"TTTAGGG", true)
                .map(|(a, b)| (len - width + a, len - width + b));
        }
        self.offset = 0;
        self.first.clear();
        self.last.clear();
        self.block.clear();
        self.recent.fill(0);
        std::mem::take(&mut self.report)
    }
}
// Longest consecutive run of complete canonical units, ties nearest the end.
fn terminal(seq: &[u8], unit: &[u8], right: bool) -> Option<(usize, usize)> {
    let mut best = 0;
    let mut result = None;
    let mut i = 0;
    while i + 7 <= seq.len() {
        let start = i;
        while seq[i..].starts_with(unit) {
            i += 7
        }
        let length = i - start;
        if length >= 35 && (length > best || (right && length == best)) {
            best = length;
            result = Some((start, i))
        }
        if length == 0 {
            i += 1
        }
    }
    result
}

pub(crate) fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    let ends = v["ends"] == true;
    let opt = Options::parse(v)?;
    let mut scan = Scan::new(opt);
    let mut reports = Vec::new();
    let records = assembly::read(field(v, "input")?, 1, |idx, c| {
        if idx != reports.len() {
            reports.push(scan.finish(ends));
        }
        scan.push(c)
    })?;
    reports.push(scan.finish(ends));
    if scan.windows > 1_000_000 {
        return Err("More than one million complete windows".into());
    }
    let mut extra = if opt.sliding {
        sliding::output(opt, &records, &reports, ends)?
    } else {
        vec![]
    };
    let longest = records.iter().map(|r| r.length()).max().unwrap();
    let mut summary = writer();
    let mut candidates = writer();
    let mut tips = writer();
    summary.write_record([
        "chromosome",
        "length_bp",
        "ambiguous_bp",
        "candidate_count",
        "terminal_signals",
    ])?;
    candidates.write_record([
        "chromosome",
        "start0",
        "end0",
        "length_bp",
        "period_bp",
        "match_fraction",
    ])?;
    tips.write_record([
        "chromosome",
        "side",
        "start0",
        "end0",
        "units",
        "distance_to_end_bp",
    ])?;
    let scale = 780. / longest as f64;
    let mut graph = svg(
        "Plant assembly · candidate landmarks",
        1100,
        140 + records.len() * 48,
    );
    write!(
        graph,
        r##"<text x="44" y="76" fill="#965015">■ Satellite candidate · {}–{} bp period</text>"##,
        opt.low, opt.high
    )?;
    if ends {
        graph.push_str(r##"<text x="375" y="76" fill="#006c65">● Terminal repeat signal</text>"##)
    }
    graph.push_str(r#"<text x="1060" y="76" text-anchor="end">Common physical scale · bp</text>"#);
    for (i, (r, report)) in records.iter().zip(reports).enumerate() {
        let id = &r.id;
        let len = r.length() as usize;
        let n = usize::from(report.left.is_some()) + usize::from(report.right.is_some());
        summary.serialize((
            id,
            len,
            report.ambiguous,
            report.arrays.len(),
            ends.then_some(n),
        ))?;
        let y = 115 + 48 * i;
        let w = len as f64 * scale;
        let name = if id.chars().count() > 18 {
            format!("{}…", id.chars().take(16).collect::<String>())
        } else {
            id.clone()
        };
        write!(
            graph,
            r##"<g transform="translate(0,{y})"><title>{}</title><text x="26" y="5">{}</text><rect x="175" y="-8" rx="6" width="{w}" height="16" fill="#dae6ed"/><text x="1060" y="5" text-anchor="end">{len}</text>"##,
            xml(id),
            xml(&name)
        )?;
        for a in report.arrays {
            let span = a.end - a.start;
            candidates.serialize((
                id,
                a.start,
                a.end,
                span,
                a.period,
                format!("{:.6}", a.hits as f64 / a.total as f64),
            ))?;
            write!(
                graph,
                r##"<rect x="{}" y="-8" width="{}" height="16" fill="#c17223"><title>[{}, {}) · {} bp period</title></rect>"##,
                175. + a.start as f64 * scale,
                (span as f64 * scale).max(1.),
                a.start,
                a.end,
                a.period
            )?;
        }
        for (side, hit) in [("left", report.left), ("right", report.right)] {
            if let Some((a, b)) = hit {
                let dist = if side == "left" { a } else { len - b };
                tips.serialize((id, side, a, b, (b - a) / 7, dist))?;
                write!(
                    graph,
                    r##"<circle cx="{}" cy="0" r="6" fill="#007d72"><title>{side} · {} units · {dist} bp from end</title></circle>"##,
                    175. + (a + b) as f64 * scale / 2.,
                    (b - a) / 7
                )?;
            }
        }
        graph.push_str("</g>");
    }
    let mut files = vec![
        ("chromosomes.tsv".into(), summary.into_inner()?),
        ("candidates.tsv".into(), candidates.into_inner()?),
        ("overview.svg".into(), finish(graph)),
    ];
    if ends {
        files.push(("ends.tsv".into(), tips.into_inner()?))
    }
    files.append(&mut extra);
    archive(files, out)
}
