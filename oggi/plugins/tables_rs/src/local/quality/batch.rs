// ZIP member names are labels only. Never extract to a path from the archive.
use super::*;
mod batches;
mod grid;
mod profile;
mod recheck;
fn decision(
    passing: usize,
    n: usize,
    best: usize,
    percent: u64,
    length: u64,
    missing: bool,
) -> (&'static str, String) {
    let mut reasons = Vec::new();
    if passing as u64 * 100 < percent * n as u64 {
        reasons.push("below_percent")
    }
    if (best as u64) < length {
        reasons.push("short_run")
    }
    if missing {
        reasons.push("missing_trace")
    }
    let state = if !reasons.is_empty() {
        "review"
    } else if percent == 0 && length == 0 {
        "readable"
    } else {
        "meets_rules"
    };
    (state, reasons.join(","))
}
use std::path::Path;

fn members(z: &mut zip::ZipArchive<File>) -> Result<BTreeMap<String, usize>> {
    let mut entries = BTreeMap::new();
    let mut budget = 256u64 << 20;
    for i in 0..z.len() {
        let entry = z.by_index(i)?;
        let name = entry.name();
        if entry.is_symlink()
            || entry.enclosed_name().is_none()
            || name.contains('\\')
            || name.chars().any(char::is_control)
            || name.split('/').any(|s| matches!(s, "." | ".."))
            || name.len() > 1024
        {
            return Err("Unsafe quality ZIP entry".into());
        }
        if entry.is_dir()
            || name.starts_with("__MACOSX/")
            || name
                .rsplit('/')
                .next()
                .is_some_and(|s| s.starts_with("._") || s == ".DS_Store")
        {
            continue;
        }
        let lower = name.to_ascii_lowercase();
        let plain = lower.strip_suffix(".gz").unwrap_or(&lower);
        if ![".ab1", ".abi", ".qual"]
            .iter()
            .any(|ext| plain.ends_with(ext))
        {
            return Err("Expected only AB1, ABI or QUAL files in ZIP".into());
        }
        budget = budget
            .checked_sub(entry.size())
            .ok_or("Quality batch exceeds 256 MiB")?;
        if entry.size() > 32 << 20 || entries.insert(name.to_owned(), i).is_some() {
            return Err("Oversized or duplicate quality entry".into());
        }
    }
    if entries.is_empty() || entries.len() > 512 {
        return Err("Expected 1 to 512 ABIF or QUAL files".into());
    }
    Ok(entries)
}

#[derive(Default)]
struct Stats {
    positions: usize,
    total: u64,
    q20: usize,
    q30: usize,
    passing: usize,
}
impl Stats {
    fn record(&mut self, q: u8, cutoff: u8) {
        self.positions += 1;
        self.total += u64::from(q);
        self.q20 += usize::from(q >= 20);
        self.q30 += usize::from(q >= 30);
        self.passing += usize::from(q >= cutoff);
    }
    fn mean(&self) -> f64 {
        self.total as f64 / self.positions as f64
    }
}
enum Source {
    Single,
    Member(usize),
    Record(std::ops::Range<usize>),
    Prior(usize),
}

// Retain only offsets into one bounded buffer. All files share both limits.
fn records(
    input: impl Read,
    text: &mut String,
    prefix: &str,
    inputs: &mut Vec<(String, Source)>,
) -> Result<()> {
    const LIMIT: usize = 64 << 20;
    let start = text.len();
    input
        .take((LIMIT - start + 1) as u64)
        .read_to_string(text)?;
    if text.len() > LIMIT {
        return Err("QUAL batch exceeds 64 MiB".into());
    }
    let body = &text[start..];
    if !body.trim_start_matches('\u{feff}').starts_with('>') {
        return Err("Expected a QUAL header at the beginning of the batch".into());
    }
    let mut begin = start;
    for (i, end) in body
        .match_indices("\n>")
        .map(|(offset, _)| start + offset + 1)
        .chain(std::iter::once(text.len()))
        .enumerate()
    {
        if inputs.len() >= 512 {
            return Err("At most 512 samples including QUAL records".into());
        }
        let name = format!("{prefix}record-{:04}", i + 1);
        if name.len() > 1024 {
            return Err("QUAL member name too long for a record label".into());
        }
        inputs.push((name, Source::Record(begin..end)));
        begin = end;
    }
    Ok(())
}

pub(super) fn run(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let multi = v["qual-batch"] == true;
    if multi && v["recheck-report"] == true {
        return Err("Cannot split an archived quality report".into());
    }
    let single = v["single-review"] == true;
    let mut z = if single {
        None
    } else if multi && !path.to_ascii_lowercase().ends_with(".zip") {
        if ["traces", "compare-revisions", "recheck-report"]
            .iter()
            .any(|k| v[*k] == true)
        {
            return Err("QUAL batches have no traces, revisions or archived decisions".into());
        }
        None
    } else {
        let archive = zip::ZipArchive::new(File::open(path)?)?;
        if archive.len() > 4096 || Some(archive.len() as u64) != v["entry-count"].as_u64() {
            return Err("Invalid quality ZIP entry count".into());
        }
        Some(archive)
    };
    let compare = v["compare-revisions"] == true;
    let mut revision_table = revisions::table()?;
    let mut compared = BTreeSet::new();
    let traces = v["traces"] == true;
    let cutoff = v["quality-cutoff"]
        .as_u64()
        .and_then(|n| u8::try_from(n).ok())
        .ok_or("Invalid quality cutoff")?;
    let replay = v["recheck-report"] == true;
    if replay && (traces || compare || v["allow-partial"] == true) {
        return Err(
            "Cannot recover raw signals, revisions or partial inputs from a quality report".into(),
        );
    }
    let second = v["merge-quality"].as_str().filter(|s| !s.is_empty());
    if second.is_some() && !replay {
        return Err("Merging requires --recheck-report".into());
    }
    let partial = replay || v["allow-partial"] == true;
    let minimum = |key: &str, limit: u64| -> Result<u64> {
        match v.get(key) {
            None => Ok(0),
            Some(value) => value
                .as_u64()
                .filter(|n| *n <= limit)
                .ok_or_else(|| format!("Invalid {key}").into()),
        }
    };
    let width = minimum("profile-width", 1_000_000)? as usize;
    let mut bins = Vec::new();
    let mut grid = (v["quality-grid"] == true).then(grid::Grid::default);
    if grid.is_some() && width == 0 {
        return Err("--quality-grid requires positive --profile-width".into());
    }
    let percent = minimum("review-min-percent", 100)?;
    let length = minimum("review-min-run", 1_000_000)?;
    let review = single || partial || percent > 0 || length > 0;
    let instrument_qc = v["instrument-qc"] == true;
    let mut qc = Vec::new();
    let mut decisions = writer();
    decisions.write_record([
        "sample",
        "file",
        "status",
        "reasons",
        "cutoff",
        "min_percent",
        "min_run",
        "positions",
        "passing",
        "longest_run",
        "trace",
    ])?;
    let mut ledger = Vec::new();
    let scratch = Path::new(field(v, "scratch")?).join("sample.ab1");
    let mut table = writer();
    table.write_record([
        "sample",
        "file",
        "positions",
        "mean_q",
        "q20_count",
        "q30_count",
        "cutoff",
        "passing",
        "longest_run",
        "start",
        "end",
    ])?;
    let mut files = Files::new();
    let mut channel_rows = Vec::new();
    let mut overall = Stats::default();
    let mut data = Vec::new();
    let mut budget = 256usize << 20;
    let mut prior = Vec::new();
    let mut split = None;
    // Keep only byte offsets for each sample. Never copy QUAL titles into reports.
    let mut text = String::new();
    let mut inputs = Vec::new();
    if single {
        let label = Path::new(path)
            .file_name()
            .and_then(|x| x.to_str())
            .filter(|s| s.len() <= 1024 && !s.chars().any(char::is_control))
            .ok_or("Invalid sample filename")?;
        inputs.push((label.to_owned(), Source::Single));
    } else if z.is_none() {
        records(crate::input(path)?, &mut text, "", &mut inputs)?;
    } else if replay {
        prior = recheck::load(z.as_mut().ok_or("Missing ZIP")?)?;
        if let Some(other) = second {
            if Path::new(path).canonicalize()? == Path::new(other).canonicalize()? {
                return Err("Choose distinct reports".into());
            }
            let mut rhs = zip::ZipArchive::new(File::open(other)?)?;
            if rhs.len() > 4096 || Some(rhs.len() as u64) != v["merge-entries"].as_u64() {
                return Err("Invalid second quality ZIP entry count".into());
            }
            split = Some(prior.len());
            prior.extend(recheck::load(&mut rhs)?);
            if prior.len() > 512 {
                return Err("At most 512 samples across both reports".into());
            }
        }
        inputs.extend(
            prior
                .iter()
                .enumerate()
                .map(|(i, p)| (p.name.clone(), Source::Prior(i))),
        );
    } else {
        let zip = z.as_mut().ok_or("Missing ZIP")?;
        for (name, index) in members(zip)? {
            let lower = name.to_ascii_lowercase();
            if multi && (lower.ends_with(".qual") || lower.ends_with(".qual.gz")) {
                let mut entry = zip.by_index(index)?;
                let size = entry.size();
                let mut bounded = (&mut entry).take(size + 1);
                let prefix = format!("{name}#");
                if lower.ends_with(".gz") {
                    records(
                        flate2::read::MultiGzDecoder::new(&mut bounded),
                        &mut text,
                        &prefix,
                        &mut inputs,
                    )?;
                } else {
                    records(&mut bounded, &mut text, &prefix, &mut inputs)?;
                }
                if bounded.limit() != 1 {
                    return Err("Inconsistent QUAL ZIP member size".into());
                }
            } else {
                if inputs.len() >= 512 {
                    return Err("At most 512 samples including QUAL records".into());
                }
                inputs.push((name, Source::Member(index)));
            }
        }
    }
    let mut remaining = (256u64 << 20) - text.len() as u64;
    for (i, (name, source)) in inputs.into_iter().enumerate() {
        let id = format!("S{:04}", i + 1);
        let lower = name.to_ascii_lowercase();
        let qual = matches!(source, Source::Record(_))
            || lower
                .strip_suffix(".gz")
                .unwrap_or(&lower)
                .ends_with(".qual");
        let label = if v["hide-names"] == true {
            String::new()
        } else if name.starts_with(['=', '+', '-', '@']) {
            format!("./{name}")
        } else {
            name
        };
        let mut trace = if traces { "available" } else { "not_requested" };
        let parsed: Result<Report> = match source {
            Source::Record(range) => {
                if traces {
                    if !partial {
                        return Err(format!("{id}: QUAL has no trace channels").into());
                    }
                    trace = "unavailable";
                }
                let record = &text[range];
                if record.len() > 8 << 20 {
                    Err("QUAL record exceeds 8 MiB".into())
                } else {
                    parse_qual(record)
                }
            }
            Source::Prior(index) => {
                if prior[index].missing_trace {
                    trace = "unavailable"
                }
                prior[index]
                    .scores
                    .take()
                    .map(|scores| Report {
                        scores,
                        viewer: None,
                    })
                    .ok_or_else(|| "Previously unreadable".into())
            }
            Source::Single | Source::Member(_) => {
                if let Source::Member(index) = source {
                    let mut entry = z.as_mut().ok_or("Missing ZIP")?.by_index(index)?;
                    let size = entry.size();
                    let mut bounded = (&mut entry).take(size + 1);
                    if lower.ends_with(".gz") {
                        stage(
                            flate2::read::MultiGzDecoder::new(&mut bounded),
                            &scratch,
                            &mut remaining,
                        )?;
                    } else {
                        stage(&mut bounded, &scratch, &mut remaining)?;
                    }
                    if bounded.limit() != 1 {
                        return Err(format!("{id}: inconsistent ZIP member size").into());
                    }
                } else {
                    stage(crate::input(path)?, &scratch, &mut remaining)?;
                }
                let mut parsed = qualities(File::open(&scratch)?, traces, qual);
                if partial && traces && parsed.is_err() {
                    trace = "unavailable";
                    parsed = qualities(File::open(&scratch)?, false, qual);
                }
                parsed
            }
        };
        let mut report = match parsed {
            Ok(r) => r,
            Err(_) if partial => {
                if instrument_qc {
                    qc.push(instrument::Entry::new(&id, "unreadable", &[], "unreadable"))
                }
                if let Some(g) = &mut grid {
                    g.record(&id, &[], width, cutoff)?;
                }
                if compare {
                    revisions::Comparison::missing("invalid_quality")
                        .record(&id, &mut revision_table)?;
                }
                decisions.serialize((
                    &id,
                    &label,
                    "unreadable",
                    "invalid_quality",
                    cutoff,
                    percent,
                    length,
                    "",
                    "",
                    "",
                    "unavailable",
                ))?;
                ledger.push(serde_json::json!([
                    id,
                    label,
                    "unreadable",
                    "invalid_quality",
                    "unavailable"
                ]));
                continue;
            }
            Err(e) => return Err(format!("{id} {label}: {e}").into()),
        };
        if compare {
            let comparison = if qual {
                Err("QUAL has no revisions".into())
            } else {
                revisions::compare(&mut File::open(&scratch)?, cutoff)
            };
            let result = match comparison {
                Ok(r) => r,
                Err(_) if partial => revisions::Comparison::missing("invalid_comparison"),
                Err(e) => return Err(format!("{id}: {e}").into()),
            };
            if let Some(bytes) = result.record(&id, &mut revision_table)? {
                budget = budget
                    .checked_sub(bytes.len())
                    .ok_or("Quality report exceeds 256 MiB")?;
                files.push((format!("{id}/revisions.tsv"), bytes));
                compared.insert(id.clone());
            }
        }
        if width > 0 {
            profile::record(&mut bins, &report.scores, width, cutoff)?;
            if let Some(g) = &mut grid {
                g.record(&id, &report.scores, width, cutoff)?;
            }
        }
        let mut stats = Stats::default();
        let (mut run, mut best, mut end) = (0usize, 0usize, 0usize);
        for (pos, &q) in report.scores.iter().enumerate() {
            stats.record(q, cutoff);
            overall.record(q, cutoff);
            run = if q >= cutoff { run + 1 } else { 0 };
            if run > best {
                best = run;
                end = pos + 1;
            }
        }
        let (status, reason) = decision(
            stats.passing,
            stats.positions,
            best,
            percent,
            length,
            trace == "unavailable",
        );
        if instrument_qc {
            let state = if review { status } else { "not_requested" };
            qc.push(if qual {
                instrument::Entry::new(&id, "qual", &report.scores, state)
            } else {
                instrument::Entry::read(&scratch, &id, &report.scores, state)?
            });
        }
        if review {
            decisions.serialize((
                &id,
                &label,
                status,
                &reason,
                cutoff,
                percent,
                length,
                stats.positions,
                stats.passing,
                best,
                trace,
            ))?;
            ledger.push(serde_json::json!([id, label, status, reason, trace]));
        }
        let start = (best > 0).then(|| end - best + 1);
        table.serialize((
            &id,
            &label,
            stats.positions,
            format!("{:.6}", stats.mean()),
            stats.q20,
            stats.q30,
            cutoff,
            stats.passing,
            best,
            start,
            (best > 0).then_some(end),
        ))?;
        data.push(serde_json::json!([
            id,
            label,
            stats.positions,
            stats.mean(),
            stats.q20,
            stats.q30,
            stats.passing,
            best,
            start,
            end
        ]));
        signals::collect(&mut report, &id, &mut channel_rows);
        for (key, bytes) in render(report, true)? {
            budget = budget
                .checked_sub(bytes.len())
                .ok_or("Quality report exceeds 256 MiB")?;
            files.push((format!("{id}/{key}"), bytes));
        }
    }
    if data.is_empty() {
        return Err("No readable ABIF or QUAL quality records".into());
    }
    if review {
        files.push(("review.tsv".into(), decisions.into_inner()?))
    }
    let mut total = writer();
    total.write_record([
        "files",
        "positions",
        "mean_q",
        "q20_count",
        "q30_count",
        "cutoff",
        "passing",
    ])?;
    total.serialize((
        data.len(),
        overall.positions,
        format!("{:.6}", overall.mean()),
        overall.q20,
        overall.q30,
        cutoff,
        overall.passing,
    ))?;
    if compare {
        files.push(("revision-summary.tsv".into(), revision_table.into_inner()?));
    }
    if replay {
        recheck::export(&prior, &ledger, &data, cutoff, &mut files)?;
    }
    if let Some(n) = split {
        batches::export(n, &ledger, &data, &prior, cutoff, &mut files)?;
    }
    let json = serde_json::to_string(&(
        cutoff, traces, &data, ledger, percent, length, compare, compared,
    ))?
    .replace('<', "\\u003c");
    let template = include_str!("batch.html");
    let html = if width > 0 {
        profile::export(&bins, width, cutoff, data.len(), &mut files)?;
        template.replacen(
            "<nav>",
            r#"<nav><a href="profile.html">分段质量图 →</a>"#,
            1,
        )
    } else {
        template.to_owned()
    }
    .replace("@DATA@", &json);
    let html = if let Some(g) = grid {
        g.export(width, cutoff, &mut files, budget)?;
        html.replacen(
            "<nav>",
            r#"<nav><a href="grid.html">逐文件质量热图 →</a>"#,
            1,
        )
    } else {
        html
    };
    let html = if replay {
        html.replacen("<nav>", r#"<nav><a href="changes.html">复核变化 →</a>"#, 1)
            .replace("批量质量检查", "批量质量复核")
    } else {
        html
    };
    let html = if split.is_some() {
        html.replacen("<nav>", r#"<nav><a href="batches.html">批次对照 →</a>"#, 1)
    } else {
        html
    };
    let html = if instrument_qc {
        let offset = files.len();
        instrument::export(&qc, &mut files, v)?;
        if v["review-details"] == true {
            crate::local::review::instruments(&mut files)?;
            let charts: Vec<String> = files
                .iter()
                .filter(|(name, _)| name.ends_with("/quality.svg"))
                .map(|(name, _)| name.clone())
                .collect();
            for (index, chunk) in charts.chunks(50).enumerate() {
                let names: Vec<_> = chunk
                    .iter()
                    .map(|s| (s.as_str(), s.trim_end_matches("/quality.svg")))
                    .collect();
                crate::local::review::figures(&mut files, &names)?;
                if index != 0 {
                    files.last_mut().ok_or("Missing chart page")?.0 =
                        format!("figures-{}.html", index + 1);
                }
            }
        }

        budget = budget
            .checked_sub(files[offset..].iter().map(|(_, b)| b.len()).sum())
            .ok_or("Quality report exceeds 256 MiB")?;
        html.replacen(
            "<nav>",
            r#"<nav><a href="instrument.html">仪器质检对照 →</a>"#,
            1,
        )
    } else {
        html
    };
    let html = if !channel_rows.is_empty() {
        let offset = files.len();
        signals::export(&channel_rows, true, &mut files)?;
        if files[offset..].iter().map(|(_, b)| b.len()).sum::<usize>() > budget {
            return Err("Quality report exceeds 256 MiB".into());
        }
        html.replacen(
            "<nav>",
            r#"<nav><a href="channels.html">四通道统计 →</a>"#,
            1,
        )
    } else {
        html
    };
    files.push(("index.html".into(), html.into_bytes()));
    files.push(("samples.tsv".into(), table.into_inner()?));
    files.push(("summary.tsv".into(), total.into_inner()?));
    archive(files, out)
}
