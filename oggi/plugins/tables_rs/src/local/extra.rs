use super::*;
mod cluster;
pub(crate) mod counts;
mod snapshot;
use std::{fs, path::Path};

fn runtime(v: &Value, code: &str, args: &[&str]) -> Result<Vec<u8>> {
    let mut all = vec!["-e", code];
    all.extend_from_slice(args);
    Ok(crate::r_runtime::run(v, "rscript", &all)?.stdout)
}
fn packages(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let names = lines(path)?;
    if names.len() > 500
        || names.iter().any(|s| {
            s.len() > 100
                || !s.starts_with(|x: char| x.is_ascii_alphabetic())
                || !s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'.')
        })
    {
        return Err("Expected R package names".into());
    }
    if v["scan-libraries"] == true
        || v["snapshot"] == true
        || v["from-snapshot"].as_str().is_some_and(|s| !s.is_empty())
    {
        return snapshot::audit(v, &names, out);
    }
    if v["runtime-report"] == true {
        return crate::r_runtime::diagnose(v, &names, out);
    }
    if v["rscript"].is_null() {
        let mut w = writer();
        w.write_record(["package", "version"])?;
        for name in names {
            w.write_record([name.as_str(), "Rscript unavailable"])?
        }
        out.write_all(&w.into_inner()?)?;
    } else {
        let data = runtime(
            v,
            r#"p<-commandArgs(TRUE); cat("package\tversion\n"); for(k in p)cat(paste(k,tryCatch(as.character(packageVersion(k)),error=function(e)"not installed"),sep="\t"),"\n",sep="")"#,
            &names.iter().map(String::as_str).collect::<Vec<_>>(),
        )?;
        out.write_all(&data)?;
    }
    Ok(())
}
fn contrast(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let groups = rows(field(v, "groups")?, &["sample", "group"])?;
    let mut map = BTreeMap::new();
    let mut names = BTreeSet::new();
    for row in groups {
        if map.insert(row[0].clone(), row[1].clone()).is_some() {
            return Err("Duplicate sample".into());
        }
        names.insert(row[1].clone());
    }
    let reference = field(v, "reference")?;
    if v["batch"].as_str().is_some_and(|mode| mode != "off") {
        return super::batch::run(v, path, map, names, out);
    }
    if names.len() != 2 || !names.remove(reference) {
        return Err("Expected two groups including the reference".into());
    }
    let mut r = tsv(path)?;
    let h = r.headers()?.clone();
    if crate::columns(&h, "id")? != 0 || h.len() != map.len() + 1 {
        return Err("Expected id and all sample columns".into());
    }
    let mut side = vec![];
    let mut size = [0usize; 2];
    let mut design = writer();
    design.write_record(["sample", "condition"])?;
    for sample in h.iter().skip(1) {
        let k = usize::from(map.get(sample).ok_or("Unknown sample")? != reference);
        design.write_record([sample, ["reference", "comparison"][k]])?;
        size[k] += 1;
        side.push(k);
    }
    if size.iter().any(|&n| n < 2) {
        return Err("This two-group mode requires two samples per group".into());
    }
    let mut data = writer();
    data.write_record(&h)?;
    let mut w = writer();
    w.write_record(["id", "reference_mean", "comparison_mean", "difference"])?;
    let mut ids = BTreeSet::new();
    for rec in r.records() {
        let rec = rec?;
        if rec[0].trim().is_empty() || !ids.insert(rec[0].to_owned()) {
            return Err("Missing or duplicate ID".into());
        }
        let mut sums = [0f64; 2];
        for (&k, x) in side.iter().zip(rec.iter().skip(1)) {
            let n = x.parse::<i32>()?;
            if n < 0 {
                return Err("Negative count".into());
            }
            sums[k] += n as f64
        }
        data.write_record(&rec)?;
        let (a, b) = (sums[0] / size[0] as f64, sums[1] / size[1] as f64);
        w.write_record([
            &rec[0],
            &a.to_string(),
            &b.to_string(),
            &(b - a).to_string(),
        ])?;
    }
    if ids.is_empty() {
        return Err("No rows".into());
    }
    let mut files = vec![
        ("means.tsv".into(), w.into_inner()?),
        ("design.tsv".into(), design.into_inner()?),
    ];
    if v["deseq2"] == true {
        let dir = Path::new(field(v, "scratch")?);
        fs::write(dir.join("design.tsv"), &files[1].1)?;
        fs::write(dir.join("counts.tsv"), data.into_inner()?)?;
        runtime(
            v,
            r#"suppressPackageStartupMessages(library(DESeq2))
read_table <- function(file) read.delim(file,check.names=FALSE,row.names=1,na.strings=character(),colClasses="character")
x <- as.matrix(read_table("counts.tsv")); storage.mode(x)<-"integer"
d <- read_table("design.tsv"); d$condition <- factor(d$condition,levels=c("reference","comparison"))
stopifnot(identical(rownames(d),colnames(x)))
fit <- DESeq(DESeqDataSetFromMatrix(x,d,~condition),quiet=TRUE)
res <- as.data.frame(results(fit,contrast=c("condition","comparison","reference")))
write_result <- function(tab, path) write.table(tab,path,sep="\t",quote=TRUE,qmethod="double",row.names=FALSE)
write_result(data.frame(id=rownames(res),res),"deseq2.tsv")
write_result(data.frame(id=rownames(fit),counts(fit, normalized=TRUE),check.names=FALSE),"normalized.tsv")
write_result(data.frame(sample=colnames(fit),size_factor=sizeFactors(fit)),"factors.tsv")
write_result(data.frame(component=c("R","DESeq2"),version=c(as.character(getRversion()),as.character(packageVersion("DESeq2")))),"versions.tsv")"#,
            &[],
        )?;
        for name in [
            "deseq2.tsv",
            "normalized.tsv",
            "factors.tsv",
            "versions.tsv",
        ] {
            let bytes = fs::read(dir.join(name))?;
            if bytes.is_empty() {
                return Err(format!("Missing result: {name}").into());
            }
            files.push((name.into(), bytes));
        }
    }
    crate::r_runtime::finish(v, files, out)
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    let mut w = writer();
    match op {
        "count-contrast" => return contrast(v, path, out),
        "r-packages" => return packages(v, path, out),
        "tile-survey" => {
            use rand::{seq::SliceRandom, SeedableRng};
            let label = text(path)?;
            let title = label
                .lines()
                .find(|s| !s.trim().is_empty())
                .ok_or("Title required")?;
            let mut order: Vec<_> = (0..81).collect();
            order.shuffle(&mut rand::rngs::StdRng::seed_from_u64(
                field(v, "seed")?.parse()?,
            ));
            let body = format!(
                r#"<h2>{}</h2><p>找出 10 颗隐藏星点。数字表示相邻星点数。右键或切换标记模式，首步安全。</p><div id="board" data-order="{order:?}"></div><p id="status" aria-live="polite"></p><button id="flag">标记模式</button> <button id="again">重置</button>"#,
                xml(title)
            );
            out.write_all(&page("星图探测", &body, include_str!("stars.js")))?;
            return Ok(());
        }
        "set-similarity" if v["copy-counts"] == true => return counts::run(v, path, out),
        "set-similarity" if v["assemblies"] == true => {
            return super::comparisons::compute(v, path, true, out)
        }
        "set-similarity" if v["comparisons"] == true => {
            return super::comparisons::run(v, path, out)
        }
        "set-similarity" => {
            let mut sets = BTreeMap::new();
            let cluster = v["cluster-sets"] == true;
            let bundle = path.to_ascii_lowercase().ends_with(".zip");
            if cluster && !bundle && fs::metadata(path)?.len() > 16 << 20 {
                return Err("Membership table exceeds 16 MiB".into());
            }
            if bundle {
                sets = crate::memberships::read(v, path)?;
            } else {
                for r in rows(path, &["set", "item"])? {
                    sets.entry(r[0].clone())
                        .or_insert_with(BTreeSet::new)
                        .insert(r[1].clone());
                }
            }
            if let Some(groups) = v["project-groups"].as_str().filter(|s| !s.is_empty()) {
                if !cluster {
                    return Err("Group selection requires clustering".into());
                }
                crate::memberships::subset(&mut sets, groups)?;
            }
            if sets.len() < 2 {
                return Err("At least two sets required".into());
            }
            if cluster
                && (sets.len() > 128
                    || sets
                        .keys()
                        .any(|k| k.len() > 256 || k.chars().any(char::is_control))
                    || sets.values().map(BTreeSet::len).sum::<usize>() > 250_000)
            {
                return Err("Clustering supports up to 128 groups, 256 bytes per printable name and 250000 memberships".into());
            }
            w.write_record(["left", "right", "shared", "union", "jaccard"])?;
            let mut scores = if cluster {
                vec![vec![1.; sets.len()]; sets.len()]
            } else {
                Vec::new()
            };
            for (i, (a, x)) in sets.iter().enumerate() {
                for (j, (b, y)) in sets.iter().enumerate().skip(i + 1) {
                    let shared = x.intersection(y).count();
                    let union = x.len() + y.len() - shared;
                    if cluster {
                        scores[i][j] = shared as f64 / union as f64;
                        scores[j][i] = scores[i][j];
                    }
                    w.write_record([
                        a,
                        b,
                        &shared.to_string(),
                        &union.to_string(),
                        &(shared as f64 / union as f64).to_string(),
                    ])?;
                }
            }
            if cluster {
                return cluster::export(sets, scores, w.into_inner()?, None, false, out);
            }
        }
        _ => return Err("Unknown extra tool".into()),
    }
    out.write_all(&w.into_inner()?)?;
    Ok(())
}
