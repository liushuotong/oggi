// Allow only the six numeric/enum quality fields. Free-text warnings, names,
// raw channel data and calls are deliberately absent from this report.
use super::*;
use std::path::Path;
#[derive(serde::Serialize)]
pub(super) struct Entry {
    sample: String,
    source: &'static str,
    crl: String,
    crl_status: String,
    qv20: String,
    qv20_status: String,
    trace_score: String,
    trace_status: String,
    counted_q20: Option<usize>,
    comparison: &'static str,
    oggi: &'static str,
}

impl Directory<'_> {
    fn metric(&self, file: &mut File, key: &[u8; 4], index: u32) -> Result<String> {
        let mut tags = self
            .data
            .as_chunks::<28>()
            .0
            .iter()
            .filter(|t| &t[..4] == key && number(*t, 4) == index);
        let Some(tag) = tags.next() else {
            return Ok(String::new());
        };
        if tags.next().is_some() {
            return Ok("invalid".into());
        }
        let len = number(tag, 16);
        if index == 1 {
            if tag[8..12] != [0, 5, 0, 4]
                || number(tag, 12) != 1
                || len != 4
                || number(tag, 20) > i32::MAX as u32
            {
                return Ok("invalid".into());
            }
            return Ok(number(tag, 20).to_string());
        }
        if tag[8..12] != [0, 19, 0, 1] || number(tag, 12) != len || !(5..=6).contains(&len) {
            return Ok("invalid".into());
        }
        let pos = u64::from(number(tag, 20));
        let end = pos + u64::from(len);
        if pos < 34
            || end > self.length
            || (pos < self.start + self.data.len() as u64 && end > self.start)
        {
            return Ok("invalid".into());
        }
        let mut bytes = [0; 6];
        let data = &mut bytes[..len as usize];
        file.seek(SeekFrom::Start(pos))?;
        file.read_exact(data)?;
        Ok(match &*data {
            b"Pass\0" => "Pass",
            b"Fail\0" => "Fail",
            b"Check\0" => "Check",
            _ => "invalid",
        }
        .into())
    }
}
impl Entry {
    pub(super) fn new(id: &str, source: &'static str, scores: &[u8], oggi: &'static str) -> Self {
        Self {
            sample: id.to_owned(),
            source,
            crl: String::new(),
            crl_status: String::new(),
            qv20: String::new(),
            qv20_status: String::new(),
            trace_score: String::new(),
            trace_status: String::new(),
            counted_q20: (!scores.is_empty()).then(|| scores.iter().filter(|&&v| v >= 20).count()),
            comparison: "unavailable",
            oggi,
        }
    }
    pub(super) fn read(path: &Path, id: &str, scores: &[u8], oggi: &'static str) -> Result<Self> {
        let mut f = File::open(path)?;
        let (data, start, length) = directory(&mut f)?;
        let dir = Directory {
            data: &data,
            start,
            length,
        };
        let mut row = Self::new(id, "abif", scores, oggi);
        row.crl = dir.metric(&mut f, b"CRLn", 1)?;
        row.crl_status = dir.metric(&mut f, b"CRLn", 2)?;
        row.qv20 = dir.metric(&mut f, b"QV20", 1)?;
        row.qv20_status = dir.metric(&mut f, b"QV20", 2)?;
        row.trace_score = dir.metric(&mut f, b"TrSc", 1)?;
        row.trace_status = dir.metric(&mut f, b"TrSc", 2)?;
        let values = [
            &row.crl,
            &row.crl_status,
            &row.qv20,
            &row.qv20_status,
            &row.trace_score,
            &row.trace_status,
        ];
        if values.iter().any(|v| v.as_str() == "invalid") {
            row.source = "invalid_fields"
        } else if values.iter().all(|v| v.is_empty()) {
            row.source = "not_recorded"
        } else if values.iter().any(|v| v.is_empty()) {
            row.source = "partial"
        }
        if let Ok(n) = row.qv20.parse::<usize>() {
            row.comparison = if Some(n) == row.counted_q20 {
                "match"
            } else {
                "different"
            };
        }
        Ok(row)
    }
}
// A file-review queue, independent of the original instrument and OGGI verdicts.
#[derive(serde::Serialize)]
struct Triage<'a> {
    sample: &'a str,
    priority: &'static str,
    reasons: String,
    instrument: &'static str,
    oggi: &'static str,
    agreement: &'static str,
}

fn triage(row: &Entry) -> Triage<'_> {
    let mut reasons = Vec::new();
    if row.source != "abif" {
        reasons.push(row.source);
    }
    let flags = [
        (row.crl_status.as_str(), "crl_fail", "crl_check"),
        (row.qv20_status.as_str(), "qv20_fail", "qv20_check"),
        (row.trace_status.as_str(), "trace_fail", "trace_check"),
    ];
    for (flag, fail, check) in flags {
        match flag {
            "Fail" => reasons.push(fail),
            "Check" => reasons.push(check),
            _ => (),
        }
    }
    let instrument = if flags.iter().any(|f| f.0 == "Fail") {
        "fail"
    } else if flags.iter().any(|f| f.0 == "Check") {
        "check"
    } else if row.source == "abif" && flags.iter().all(|f| f.0 == "Pass") {
        "pass"
    } else {
        "unknown"
    };
    let agreement = match (instrument, row.oggi) {
        ("pass", "meets_rules") | ("fail" | "check", "review") => "agree",
        ("pass", "review") | ("fail" | "check", "meets_rules") => "disagree",
        _ => "not_comparable",
    };
    if row.comparison == "different" {
        reasons.push("q20_mismatch");
    }
    if row.oggi == "review" {
        reasons.push("oggi_review");
    } else if matches!(row.oggi, "readable" | "not_requested") {
        reasons.push("no_rules");
    }
    let priority = if row.source == "unreadable" {
        "unreadable"
    } else if instrument == "fail" {
        "urgent"
    } else if instrument == "check" || row.oggi == "review" || row.comparison == "different" {
        "review"
    } else if agreement == "agree" && row.comparison == "match" {
        "clear"
    } else {
        "incomplete"
    };
    Triage {
        sample: &row.sample,
        priority,
        reasons: reasons.join(","),
        instrument,
        oggi: row.oggi,
        agreement,
    }
}

pub(super) fn export(rows: &[Entry], files: &mut Files, v: &Value) -> Result<()> {
    if let Some(spec) = v["qc-bands"].as_str().filter(|s| !s.is_empty()) {
        bands(rows, spec, files)?;
    }
    let mut t = writer();
    for row in rows {
        t.serialize(row)?
    }
    files.push(("instrument.tsv".into(), t.into_inner()?));
    let mut queue: Vec<_> = rows.iter().map(triage).collect();
    queue.sort_by_key(|r| match r.priority {
        "unreadable" => 0,
        "urgent" => 1,
        "review" => 2,
        "incomplete" => 3,
        _ => 4,
    });
    let mut decisions = writer();
    for item in &queue {
        decisions.serialize(item)?;
    }
    files.push(("triage.tsv".into(), decisions.into_inner()?));
    files.push((
        "instrument.html".into(),
        include_str!("instrument.html")
            .replace("@QUEUE@", &serde_json::to_string(&queue)?)
            .replace("@ROWS@", &serde_json::to_string(rows)?)
            .into_bytes(),
    ));
    Ok(())
}

// An explicit user profile never replaces the original instrument verdict.
fn bands(rows: &[Entry], spec: &str, files: &mut Files) -> Result<()> {
    let mut limits = BTreeMap::new();
    for field in spec.split(',') {
        let parts: Vec<_> = field.split(':').map(str::trim).collect();
        let [key, a, b] = parts.as_slice() else {
            return Err("Expected metric:check:pass, e.g. qv20:10:20".into());
        };
        let (a, b) = (a.parse::<u32>()?, b.parse::<u32>()?);
        if !matches!(*key, "qv20" | "crl" | "trace")
            || a >= b
            || b > i32::MAX as u32
            || limits.insert(*key, (a, b)).is_some()
        {
            return Err("Use each of qv20, crl, trace once with check < pass".into());
        }
    }
    let mut w = writer();
    w.write_record([
        "sample",
        "metric",
        "value",
        "check_min",
        "pass_min",
        "instrument",
        "profile",
        "comparison",
        "source",
    ])?;
    let mut summary = BTreeMap::<&str, [usize; 5]>::new();
    // Rows are instrument labels and columns are the independent profile.
    // Preserve missing and malformed inputs as distinct margins.
    let classes = ["Pass", "Check", "Fail", "missing", "invalid"];
    let class = |s: &str| match s {
        "Pass" => 0,
        "Check" => 1,
        "Fail" => 2,
        "" => 3,
        _ => 4,
    };
    let mut matrices = BTreeMap::<&str, [[usize; 5]; 5]>::new();
    let mut samples = writer();
    samples.write_record([
        "sample",
        "agree",
        "disagree",
        "unavailable",
        "conflicting_metrics",
        "unavailable_metrics",
        "source",
    ])?;
    for row in rows {
        let mut conflicts = Vec::new();
        let mut unavailable = Vec::new();
        for (&key, &(a, b)) in &limits {
            let (val, flag) = match key {
                "crl" => (&row.crl, &row.crl_status),
                "qv20" => (&row.qv20, &row.qv20_status),
                _ => (&row.trace_score, &row.trace_status),
            };
            let verdict = match val.parse::<u32>() {
                Ok(x) if x >= b => "Pass",
                Ok(x) if x >= a => "Check",
                Ok(_) => "Fail",
                Err(_) => "unavailable",
            };
            let comparison = if verdict == "unavailable"
                || !matches!(flag.as_str(), "Pass" | "Check" | "Fail")
            {
                "unavailable"
            } else if flag == verdict {
                "agree"
            } else {
                "disagree"
            };
            let column = if verdict == "unavailable" {
                class(val)
            } else {
                class(verdict)
            };
            matrices.entry(key).or_default()[class(flag)][column] += 1;
            match comparison {
                "disagree" => conflicts.push(key),
                "unavailable" => unavailable.push(key),
                _ => {}
            }
            let counts = summary.entry(key).or_default();
            let observed = matches!(flag.as_str(), "Pass" | "Check" | "Fail");
            let index = match (verdict == "unavailable", observed) {
                (true, false) => 4,
                (true, true) => 2,
                (false, false) => 3,
                (false, true) => usize::from(flag != verdict),
            };
            counts[index] += 1;
            w.serialize((
                &row.sample,
                key,
                val,
                a,
                b,
                flag,
                verdict,
                comparison,
                row.source,
            ))?;
        }
        samples.serialize((
            &row.sample,
            limits.len() - conflicts.len() - unavailable.len(),
            conflicts.len(),
            unavailable.len(),
            conflicts.join(","),
            unavailable.join(","),
            row.source,
        ))?;
    }
    let mut transitions = writer();
    transitions.write_record([
        "metric",
        "instrument",
        "profile_pass",
        "profile_check",
        "profile_fail",
        "missing_value",
        "invalid_value",
        "total",
    ])?;
    for (metric, matrix) in matrices {
        for (label, counts) in classes.iter().zip(matrix) {
            transitions.serialize((metric, label, counts, counts.iter().sum::<usize>()))?;
        }
    }
    crate::local::review::publish_named(files,"仪器判定与复核分级交叉表","每项指标按仪器原判定分行，按复核分级分列。missing 表示未记录，invalid 表示字段无效。每项指标的合计等于输入记录数。",transitions.into_inner()?,"qc-matrix")?;
    let samples = samples.into_inner()?;
    if samples.len() <= 32 << 20 {
        crate::local::review::publish_named(files,"逐条记录复核","conflicting_metrics 列出分歧指标，unavailable_metrics 列出无法比较的指标。每条输入单独计数，不合并同名记录，不修改仪器原判定。",samples,"qc-samples")?;
    } else {
        files.push(("qc-samples.tsv".into(), samples));
    }
    let mut overview = writer();
    overview.write_record([
        "metric",
        "agree",
        "disagree",
        "no_value",
        "no_instrument_flag",
        "neither",
        "comparable",
        "agreement_fraction",
    ])?;
    for (metric, [agree, disagree, no_value, no_flag, neither]) in summary {
        let known = agree + disagree;
        overview.serialize((
            metric,
            agree,
            disagree,
            no_value,
            no_flag,
            neither,
            known,
            (known > 0).then(|| agree as f64 / known as f64),
        ))?;
    }
    crate::local::review::publish_named(
        files,
        "仪器分级一致率",
        "仅在数值与原判定均有效时计算一致率。缺数值、缺判定、两者都缺分开计数。",
        overview.into_inner()?,
        "qc-agreement",
    )?;
    let data = w.into_inner()?;
    if data.len() <= 32 << 20 {
        crate::local::review::publish_named(
            files,
            "逐项分级对照",
            "在 comparison 列筛选 disagree 查看判定分歧，unavailable 表示无法比较。",
            data,
            "qc-bands",
        )?;
    } else {
        files.push(("qc-bands.tsv".into(), data));
    }
    Ok(())
}
