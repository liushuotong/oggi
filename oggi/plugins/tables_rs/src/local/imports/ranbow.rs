// Report collection only. Input is an existing evaluation, not reads.
use super::*;
mod compare;
mod shards;
const LIMIT: u64 = 64 << 20;
type Pair = (u32, u32);
#[derive(Default)]
struct Stats {
    records: u64,
    matches: u64,
    mismatches: u64,
    perfect: u64,
    ties: u64,
}
impl Stats {
    fn add(&mut self, p: Pair, ties: usize) {
        self.records += 1;
        self.matches += u64::from(p.0);
        self.mismatches += u64::from(p.1);
        self.perfect += u64::from(p.0 > 0 && p.1 == 0);
        self.ties += u64::from(ties > 1);
    }

    fn write(&self, w: &mut Table, source: &str, format: &str) -> Result<()> {
        let n = self.matches + self.mismatches;
        w.serialize((
            source,
            format,
            self.records,
            self.matches,
            self.mismatches,
            self.perfect,
            self.ties,
            (n > 0).then(|| self.matches as f64 / n as f64),
        ))?;
        Ok(())
    }
}
struct Report {
    merged: String,
    format: Option<&'static str>,
    chosen: Table,
    summary: Table,
    total: Stats,
}
fn pair(a: &str, b: &str) -> Result<Pair> {
    Ok((a.trim().parse()?, b.trim().parse()?))
}
fn counts(s: &str) -> Result<Pair> {
    let (a, b) = s
        .split_once('(')
        .and_then(|(_, v)| v.strip_suffix(')'))
        .and_then(|v| v.split_once(','))
        .ok_or("Expected (match, mismatch)")?;
    pair(a, b)
}
impl Report {
    fn collect(&mut self, source: &str, raw: &str) -> Result<()> {
        if !raw.is_empty() && !self.merged.is_empty() && !self.merged.ends_with('\n') {
            return Err("Missing newline between Ranbow shards".into());
        }
        self.merged.push_str(raw);
        let mut stats = Stats::default();
        let mut add = |p: Pair, ties: usize| -> Result<()> {
            for t in [&mut stats, &mut self.total] {
                t.add(p, ties);
            }
            if self.total.records > 1_000_000 {
                return Err("Too many Ranbow records".into());
            }
            self.chosen
                .serialize((source, stats.records, p.0, p.1, (ties > 0).then_some(ties)))?;
            Ok(())
        };
        let mut lines = raw
            .lines()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .peekable();
        let Some(first) = lines.peek().copied() else {
            return stats.write(&mut self.summary, source, "empty");
        };
        let format = if first.starts_with(">>>>") {
            // Current release emits all candidates followed by one selected record.
            let mut best: Option<(&str, &str, Pair, i128)> = None;
            let mut ties = 0;
            for line in lines {
                let mut fields = line.split('\t');
                let (Some(tag), Some(read), Some(hap), Some(a), Some(b), Some(value), None) = (
                    fields.next(),
                    fields.next(),
                    fields.next(),
                    fields.next(),
                    fields.next(),
                    fields.next(),
                    fields.next(),
                ) else {
                    return Err("Expected six Ranbow columns".into());
                };
                let p = pair(a, b)?;
                let score = i128::from(p.0) - i128::from(p.1).pow(2);
                if read.is_empty()
                    || hap.is_empty()
                    || score != value.parse::<i128>()?
                    || best.is_some_and(|t| t.0 != read)
                {
                    return Err("Inconsistent Ranbow candidate or score".into());
                }
                let current = (read, hap, p, score);
                match tag {
                    ">>>>" if best.is_none_or(|x| x.3 < score) => {
                        best = Some(current);
                        ties = 1
                    }
                    ">>>>" if best.is_some_and(|x| x.3 == score) => ties += 1,
                    ">>>>" => (),
                    "++++" if best == Some(current) => {
                        add(p, ties)?;
                        best = None
                    }
                    _ => {
                        return Err(
                            "Selected row does not match first highest-scoring candidate".into(),
                        )
                    }
                }
            }
            if best.is_some() {
                return Err("Missing Ranbow selection".into());
            }
            "candidates"
        } else if first == "454" || first.split_whitespace().count() == 1 {
            // Older displayed blocks may start with a numeric block counter.
            while let Some(label) = lines.next() {
                if label != "454" || lines.peek() == Some(&"454") {
                    label.parse::<u64>()?;
                    if lines.next() != Some("454") {
                        return Err("Missing 454 label".into());
                    }
                }
                let row = lines.next().ok_or("Missing evaluation row")?;
                if row.split_whitespace().count() != 2 || lines.next() != Some("illumina") {
                    return Err("Malformed 454 block".into());
                }
                let mut selected = None;
                while let Some(&line) = lines.peek() {
                    if !line.contains('(') {
                        break;
                    }
                    lines.next();
                    let mark = line
                        .strip_suffix("<---")
                        .or_else(|| line.strip_suffix("<--"));
                    let p = counts(mark.unwrap_or(line).trim_end())?;
                    if mark.is_some() && selected.replace(p).is_some() {
                        return Err("Multiple selected rows".into());
                    }
                }
                add(selected.ok_or("Missing selected row")?, 0)?;
            }
            "blocks"
        } else {
            for line in lines {
                let mut f = line.split_whitespace();
                let (Some(a), Some(b), None) = (f.next(), f.next(), f.next()) else {
                    return Err("Expected match and mismatch counts".into());
                };
                add(pair(a, b)?, 0)?;
            }
            "counts"
        };
        if self.format.replace(format).is_some_and(|f| f != format) {
            return Err("Mixed Ranbow shard formats".into());
        }
        stats.write(&mut self.summary, source, format)
    }
}
fn new_report() -> Result<Report> {
    let mut report = Report {
        merged: String::new(),
        format: None,
        chosen: writer(),
        summary: writer(),
        total: Stats::default(),
    };
    report.chosen.write_record([
        "source",
        "record",
        "matches",
        "mismatches",
        "best_candidates",
    ])?;
    report.summary.write_record([
        "source",
        "format",
        "records",
        "matches",
        "mismatches",
        "perfect",
        "tied_best",
        "match_fraction",
    ])?;
    Ok(report)
}
fn load(path: &str, entries: Option<u64>) -> Result<Report> {
    let mut report = new_report()?;
    let mut stored = None;
    if path.to_ascii_lowercase().ends_with(".zip") {
        let mut z = zip::ZipArchive::new(File::open(path)?)?;
        if Some(z.len() as u64) != entries || z.len() > 4096 {
            return Err("Invalid Ranbow ZIP entry count".into());
        }
        let mut shards = BTreeMap::new();
        for i in 0..z.len() {
            let entry = z.by_index(i)?;
            let name = entry.name();
            if entry.is_symlink()
                || entry.enclosed_name().is_none()
                || name.contains('\\')
                || name.split('/').any(|p| p == ".." || p == ".")
            {
                return Err("Unsafe Ranbow ZIP entry".into());
            }
            if entry.is_dir() {
                continue;
            }
            let parts: Vec<_> = name.split('/').collect();
            let id = match parts.as_slice() {
                [id, "ranbow.single.eval"] | ["eval", id, "ranbow.single.eval"] => *id,
                _ if name.ends_with(".eval") => {
                    return Err("Expected processor/ranbow.single.eval".into())
                }
                _ => continue,
            };
            if id.is_empty()
                || id.len() > 10
                || !id.bytes().all(|b| b.is_ascii_digit())
                || id.parse::<u32>()?.to_string() != id
                || shards.insert(id.to_owned(), name.to_owned()).is_some()
            {
                return Err("Invalid or duplicate processor".into());
            }
        }
        let mut budget = LIMIT;
        if shards.is_empty() && z.index_for_name("result.sing").is_some() {
            report.collect("input", &archive_text(&mut z, "result.sing", &mut budget)?)?;
            if z.index_for_name("selected.tsv").is_some() {
                let mut table_budget = 48 << 20;
                let summary = archive_text(&mut z, "summary.tsv", &mut table_budget)?;
                let selected = archive_text(&mut z, "selected.tsv", &mut table_budget)?;
                stored = Some((summary, selected));
            }
        }
        for (id, name) in shards {
            report.collect(&id, &archive_text(&mut z, &name, &mut budget)?)?
        }
    } else {
        let mut raw = String::new();
        crate::input(path)?
            .take(LIMIT + 1)
            .read_to_string(&mut raw)?;
        if raw.len() as u64 > LIMIT {
            return Err("Evaluation exceeds 64 MiB".into());
        }
        report.collect("input", &raw)?
    }
    if report.total.records == 0 {
        return Err("No Ranbow evaluations".into());
    }
    report.total.write(&mut report.summary, "all", "total")?;
    report.chosen.flush()?;
    report.summary.flush()?;
    if let Some((summary, selected)) = stored {
        return shards::restore(report, &summary, &selected);
    }
    Ok(report)
}
pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let report = load(path, v["entry-count"].as_u64())?;
    if let Some(other) = v["other"].as_str().filter(|x| !x.is_empty()) {
        let second = load(other, v["other-entries"].as_u64())?;
        return compare::run(report, second, v, out);
    }
    let mut files = vec![
        ("result.sing".into(), report.merged.into_bytes()),
        ("selected.tsv".into(), report.chosen.into_inner()?),
        ("summary.tsv".into(), report.summary.into_inner()?),
    ];
    if v["review-details"] == true {
        crate::local::review::shards(&mut files)?;
    }
    if v["report-audit"] == true {
        crate::local::review::audit::scores(&mut files)?;
    }
    archive(files, out)
}
