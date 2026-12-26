// Only numeric quality data and its provenance are read. No archived UI is trusted.
use super::*;
use crate::local::archive_text;
type Zip = zip::ZipArchive<File>;
pub(super) struct Prior {
    pub name: String,
    pub scores: Option<Vec<u8>>,
    pub cutoff: u8,
    pub passing: usize,
    pub longest: usize,
    pub state: String,
    pub missing_trace: bool,
}
fn read(
    z: &mut Zip,
    path: &str,
    limit: &mut u64,
    header: &str,
) -> Result<csv::Reader<std::io::Cursor<String>>> {
    let text = archive_text(z, path, limit)?;
    let mut r = csv::ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(std::io::Cursor::new(text));
    if !r.headers()?.iter().eq(header.split_whitespace()) {
        return Err(format!("Invalid {path} header").into());
    }
    Ok(r)
}
pub(super) fn load(z: &mut Zip) -> Result<Vec<Prior>> {
    let mut paths = BTreeSet::new();
    for i in 0..z.len() {
        let f = z.by_index(i)?;
        let name = f.name();
        if f.is_symlink()
            || f.enclosed_name().is_none()
            || name.contains('\\')
            || name.chars().any(char::is_control)
            || name.split('/').any(|s| matches!(s, "." | ".."))
        {
            return Err("Unsafe quality report path".into());
        }
        if name.ends_with("/quality.tsv") {
            paths.insert(name.to_owned());
        }
    }
    let mut budget = 256 << 20;
    let mut samples = BTreeMap::new();
    let mut overall = Stats::default();
    let mut old = None;
    let mut small = 4 << 20;
    for row in read(
        z,
        "samples.tsv",
        &mut small,
        "sample file positions mean_q q20_count q30_count cutoff passing longest_run start end",
    )?
    .records()
    {
        let r = row?;
        let id = &r[0];
        let name = &r[1];
        if id.len() != 5
            || !id.starts_with('S')
            || !id[1..].bytes().all(|x| x.is_ascii_digit())
            || name.len() > 1026
            || name.chars().any(char::is_control)
            || samples.len() >= 512
        {
            return Err("Invalid sample ID or name".into());
        }
        let cutoff = r[6].parse::<u8>()?;
        if old.replace(cutoff).is_some_and(|c| c != cutoff) {
            return Err("Inconsistent report cutoff".into());
        }
        let key = format!("{id}/quality.tsv");
        if !paths.remove(&key) {
            return Err(format!("Missing {id} quality table").into());
        }
        let mut scores = Vec::new();
        let mut stats = Stats::default();
        let (mut run, mut longest, mut end) = (0usize, 0usize, 0usize);
        for record in read(z, &key, &mut budget, "position quality")?.records() {
            let rec = record?;
            if rec[0].parse::<usize>()? != scores.len() + 1 || scores.len() >= 1_000_000 {
                return Err("Invalid quality position".into());
            }
            let q = rec[1].parse::<u8>()?;
            scores.push(q);
            stats.record(q, cutoff);
            overall.record(q, cutoff);
            run = if q >= cutoff { run + 1 } else { 0 };
            if run > longest {
                longest = run;
                end = scores.len()
            }
        }
        let expected = [
            stats.positions.to_string(),
            format!("{:.6}", stats.mean()),
            stats.q20.to_string(),
            stats.q30.to_string(),
            cutoff.to_string(),
            stats.passing.to_string(),
            longest.to_string(),
            if longest > 0 {
                (end - longest + 1).to_string()
            } else {
                String::new()
            },
            if longest > 0 {
                end.to_string()
            } else {
                String::new()
            },
        ];
        if scores.is_empty() || !r.iter().skip(2).eq(expected.iter().map(String::as_str)) {
            return Err(format!("{id}: quality statistics disagree").into());
        }
        let prior = Prior {
            name: name.into(),
            scores: Some(scores),
            cutoff,
            passing: stats.passing,
            longest,
            state: "readable".into(),
            missing_trace: false,
        };
        if samples.insert(id.to_owned(), prior).is_some() {
            return Err("Duplicate sample".into());
        }
    }
    let cutoff = old.ok_or("Empty quality report")?;
    let summary = read(
        z,
        "summary.tsv",
        &mut small,
        "files positions mean_q q20_count q30_count cutoff passing",
    )?
    .into_records()
    .collect::<std::result::Result<Vec<_>, _>>()?;
    let totals = [
        samples.len().to_string(),
        overall.positions.to_string(),
        format!("{:.6}", overall.mean()),
        overall.q20.to_string(),
        overall.q30.to_string(),
        cutoff.to_string(),
        overall.passing.to_string(),
    ];
    if !paths.is_empty()
        || summary.len() != 1
        || !summary[0].iter().eq(totals.iter().map(String::as_str))
    {
        return Err("Quality report totals disagree".into());
    }
    let mut rows = Vec::new();
    if z.file_names().any(|n| n == "review.tsv") {
        let mut rules = None;
        for row in read(z,"review.tsv",&mut small,"sample file status reasons cutoff min_percent min_run positions passing longest_run trace")?.records(){
 let r=row?;
 let pct=r[5].parse::<u64>()?;let min=r[6].parse::<u64>()?;
 if rows.len()>=512||r[0]!=format!("S{:04}",rows.len()+1)||r[4].parse::<u8>()?!=cutoff||pct>100||min>1_000_000||rules.replace((pct,min)).is_some_and(|x|x!=(pct,min))||r[1].len()>1026||r[1].chars().any(char::is_control){return Err("Inconsistent review metadata".into())}
 if &r[2]=="unreadable"{
 if &r[3]!="invalid_quality"||r.iter().skip(7).take(3).any(|x|!x.is_empty())||&r[10]!="unavailable"{return Err("Invalid unreadable sample".into())}
 rows.push(Prior{name:r[1].into(),scores:None,cutoff,passing:0,longest:0,state:r[2].into(),missing_trace:false});
 continue;
 }
 let mut prior=samples.remove(&r[0]).ok_or("Review sample missing")?;
 let n=prior.scores.as_ref().ok_or("Missing quality data")?.len();
 prior.missing_trace=&r[10]=="unavailable";
 let (status,reasons)=decision(prior.passing,n,prior.longest,pct,min,prior.missing_trace);
 if prior.name!=r[1]||r[7].parse::<usize>()?!=n||r[8].parse::<usize>()?!=prior.passing||r[9].parse::<usize>()?!=prior.longest||!matches!(&r[10],"not_requested"|"available"|"unavailable")||status!=&r[2]||reasons!=r[3]{return Err("Inconsistent review decision".into())}
 prior.state=status.into();rows.push(prior);
 }
        if !samples.is_empty() {
            return Err("Incomplete review ledger".into());
        }
    } else {
        for (id, p) in samples {
            if id != format!("S{:04}", rows.len() + 1) {
                return Err("Nonconsecutive sample IDs".into());
            }
            rows.push(p)
        }
    }
    Ok(rows)
}
pub(super) fn export(
    old: &[Prior],
    ledger: &[Value],
    data: &[Value],
    cutoff: u8,
    files: &mut Files,
) -> Result<()> {
    let mut w = writer();
    w.write_record([
        "sample",
        "old_status",
        "new_status",
        "old_cutoff",
        "new_cutoff",
        "old_passing",
        "new_passing",
        "passing_change",
        "old_longest_run",
        "new_longest_run",
        "run_change",
    ])?;
    let mut iter = data.iter();
    let mut view = Vec::new();
    for (prior, row) in old.iter().zip(ledger) {
        let id = row[0].as_str().ok_or("Missing sample ID")?;
        let state = row[2].as_str().ok_or("Missing decision")?;
        let mut fields = vec![
            id.to_owned(),
            prior.state.clone(),
            state.into(),
            prior.cutoff.to_string(),
            cutoff.to_string(),
        ];
        if state == "unreadable" {
            fields.resize(11, String::new())
        } else {
            let result = iter
                .next()
                .filter(|x| x[0] == id)
                .ok_or("Sample mismatch")?;
            for (prev, k) in [(prior.passing, 6), (prior.longest, 7)] {
                let now = result[k].as_i64().ok_or("Missing metric")?;
                fields.extend([
                    prev.to_string(),
                    now.to_string(),
                    (now - prev as i64).to_string(),
                ]);
            }
        }
        w.write_record(&fields)?;
        view.push(fields);
    }
    files.push(("changes.tsv".into(), w.into_inner()?));
    files.push((
        "changes.html".into(),
        include_str!("recheck.html")
            .replace("@ROWS@", &serde_json::to_string(&view)?)
            .into_bytes(),
    ));
    Ok(())
}
