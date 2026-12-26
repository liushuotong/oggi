// One process per task. Script names and expressions come from compiled code only.
use crate::{
    analysis::writer,
    suite::{archive, field},
    Result,
};
use serde_json::Value;
use std::{
    io::Write,
    process::{Command, Output, Stdio},
};

pub fn run(v: &Value, key: &str, args: &[&str]) -> Result<Output> {
    let result = Command::new(field(v, key)?)
        .current_dir(field(v, "scratch")?)
        .arg("--vanilla")
        .args(args)
        .stdin(Stdio::null())
        .output()?;
    if !result.status.success() {
        return Err(format!(
            "Rscript ({}): {}",
            result.status,
            String::from_utf8_lossy(&result.stderr)
        )
        .into());
    }
    Ok(result)
}

// Only probe namespaces for dependencies of shipped tools. User-specified package
// names are queried as metadata, never evaluated as code or loaded.
const PROBE: &str = r#"
args <- commandArgs(TRUE)
fixed <- as.integer(args[1])
cat(as.character(getRversion()),R.version$platform,sep="\t");cat("\n")
for(i in seq_along(args[-1])){
 k <- args[i+1]
 version <- tryCatch(as.character(packageVersion(k)),error=function(e)"")
 state <- if (!nzchar(version)) "missing" else if (i>fixed) "installed" else
  if (k=="Seurat" && package_version(version)<"5.0") "old" else
  tryCatch({suppressPackageStartupMessages(loadNamespace(k));"loaded"},error=function(e)"load_failed")
 cat(k,version,state,sep="\t");cat("\n")
}
"#;

pub fn diagnose(
    v: &Value,
    names: &std::collections::BTreeSet<String>,
    out: &mut impl Write,
) -> Result<()> {
    let mut sessions = writer();
    sessions.write_record(["profile", "R", "platform", "status"])?;
    let mut packages = writer();
    packages.write_record(["profile", "package", "version", "status"])?;
    let mut routes = writer();
    routes.write_record(["command", "option", "profile", "package", "status"])?;
    let default = [
        ("count-contrast", "--deseq2 / --batch DESeq2", "DESeq2"),
        ("count-contrast", "--batch edgeR", "edgeR"),
        ("weighted-adjacency", "--dynamic", "dynamicTreeCut"),
    ];
    let cells = [
        ("cell-counts", "--seurat", "Seurat"),
        ("cell-counts", "--seurat", "SeuratObject"),
        ("cell-counts", "--seurat", "uwot"),
        ("cell-counts", "--seurat", "RANN"),
    ];
    for (profile, key, tools) in [
        ("default", "rscript", &default[..]),
        ("seurat", "seurat-script", &cells[..]),
    ] {
        let mut query: Vec<_> = tools.iter().map(|t| t.2).collect();
        for name in names {
            if !query.contains(&name.as_str()) {
                query.push(name)
            }
        }
        let count = tools.len().to_string();
        let mut args = vec!["-e", PROBE, &count];
        args.extend_from_slice(&query);
        let response = if v[key].is_null() {
            None
        } else {
            Some(run(v, key, &args))
        };
        let unavailable = if response.is_none() {
            "unavailable"
        } else {
            "start_failed"
        };
        let bytes = response.and_then(|r| r.ok());
        let mut lines = bytes
            .as_ref()
            .map(|r| std::str::from_utf8(&r.stdout))
            .transpose()?
            .unwrap_or("")
            .lines();
        if bytes.is_some() {
            let (version, platform) = lines
                .next()
                .and_then(|x| x.split_once('\t'))
                .ok_or("Invalid R session response")?;
            sessions.write_record([profile, version, platform, "started"])?;
        } else {
            sessions.write_record([profile, "", "", unavailable])?
        }
        for (i, name) in query.iter().enumerate() {
            let (version, status) = if bytes.is_some() {
                let mut fields = lines.next().ok_or("Incomplete R diagnostic")?.split('\t');
                if fields.next() != Some(name) {
                    return Err("Unexpected R package order".into());
                }
                let version = fields.next().ok_or("Missing version")?;
                let state = fields.next().ok_or("Missing status")?;
                if fields.next().is_some()
                    || !matches!(
                        state,
                        "loaded" | "old" | "missing" | "load_failed" | "installed"
                    )
                {
                    return Err("Invalid R package state".into());
                }
                (version, state)
            } else {
                ("", unavailable)
            };
            packages.write_record([profile, name, version, status])?;
            if let Some(&(cmd, option, pkg)) = tools.get(i) {
                routes.write_record([cmd, option, profile, pkg, status])?
            }
        }
        if lines.next().is_some() {
            return Err("Unexpected R diagnostic output".into());
        }
    }
    archive(
        vec![
            ("sessions.tsv".into(), sessions.into_inner()?),
            ("packages.tsv".into(), packages.into_inner()?),
            ("tools.tsv".into(), routes.into_inner()?),
        ],
        out,
    )
}

// Probe only the dependencies of a compiled-in task. Never retry an analysis
// after it has started, even if the selected process fails.
fn readiness(v: &Value, key: &str, packages: &[&str]) -> Result<Vec<(String, String)>> {
    let mut args = vec!["-e", PROBE];
    let count = packages.len().to_string();
    args.push(&count);
    args.extend_from_slice(packages);
    let result = run(v, key, &args)?;
    let mut lines = std::str::from_utf8(&result.stdout)?.lines();
    let (version, platform) = lines
        .next()
        .and_then(|s| s.split_once('\t'))
        .ok_or("Missing R session")?;
    if version.is_empty() || platform.is_empty() {
        return Err("Invalid R session".into());
    }
    let mut states = Vec::new();
    for pkg in packages {
        let fields: Vec<_> = lines
            .next()
            .ok_or("Missing R dependency")?
            .split('\t')
            .collect();
        if fields.len() != 3
            || fields[0] != *pkg
            || !matches!(fields[2], "loaded" | "missing" | "old" | "load_failed")
            || (fields[2] != "missing" && fields[1].is_empty())
            || !fields[1]
                .bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'.' | b'-'))
        {
            return Err("Invalid package probe".into());
        }
        states.push((fields[1].to_owned(), fields[2].to_owned()));
    }
    if lines.next().is_some() {
        return Err("Unexpected R probe output".into());
    }
    Ok(states)
}

pub(crate) struct Tool {
    pub command: &'static str,
    pub flag: &'static str,
    pub batch: Option<&'static str>,
    pub packages: &'static [&'static str],
}
pub(crate) const TOOLS: &[Tool] = &[
    Tool {
        command: "cell-counts",
        flag: "seurat",
        batch: None,
        packages: &["Seurat", "SeuratObject", "uwot", "RANN"],
    },
    Tool {
        command: "weighted-adjacency",
        flag: "dynamic",
        batch: None,
        packages: &["dynamicTreeCut"],
    },
    Tool {
        command: "count-contrast",
        flag: "deseq2",
        batch: None,
        packages: &["DESeq2"],
    },
    Tool {
        command: "count-contrast",
        flag: "batch",
        batch: Some("DESeq2"),
        packages: &["DESeq2"],
    },
    Tool {
        command: "count-contrast",
        flag: "batch",
        batch: Some("edgeR"),
        packages: &["edgeR"],
    },
    Tool {
        command: "count-contrast",
        flag: "batch",
        batch: Some("both"),
        packages: &["DESeq2", "edgeR"],
    },
];
pub fn select(op: &str, v: &mut Value) -> Result<()> {
    let mode = v["r-profile"].as_str().unwrap_or("standard");
    if mode == "standard" {
        return Ok(());
    }
    let selected = TOOLS
        .iter()
        .find(|tool| {
            tool.command == op
                && match tool.batch {
                    Some(engine) => v["deseq2"] != true && v["batch"].as_str() == Some(engine),
                    None => v[tool.flag] == true,
                }
        })
        .ok_or("Select an R analysis for --r-profile")?;
    let packages = selected.packages;
    let mut profiles = [("default", "rscript"), ("seurat", "seurat-script")];
    if op == "cell-counts" {
        profiles.reverse();
    }
    let mut report = writer();
    report.write_record(["profile", "package", "version", "status", "selected"])?;
    let mut errors = Vec::new();
    for (profile, key) in profiles {
        if mode != "auto" && mode != profile {
            continue;
        }
        let states = if v[key].is_null() {
            Err("unavailable")
        } else {
            readiness(v, key, packages).map_err(|_| "probe_failed")
        };
        let states = states
            .unwrap_or_else(|reason| vec![(String::new(), reason.to_owned()); packages.len()]);
        let ready = states.iter().all(|(_, status)| status == "loaded");
        for (pkg, (version, state)) in packages.iter().zip(states) {
            report.write_record([
                profile,
                *pkg,
                &version,
                &state,
                if ready { "yes" } else { "no" },
            ])?;
            if state != "loaded" {
                errors.push(format!("{profile}/{pkg}: {state}"));
            }
        }
        if ready {
            v["rscript"] = v[key].clone();
            v["r-selection"] = Value::String(String::from_utf8(report.into_inner()?)?);
            return Ok(());
        }
    }
    Err(format!("No compatible R profile ({})", errors.join(", ")).into())
}

pub fn finish(v: &Value, mut files: Vec<(String, Vec<u8>)>, out: &mut impl Write) -> Result<()> {
    if let Some(report) = v["r-selection"].as_str() {
        files.push(("r-profile.tsv".into(), report.as_bytes().to_vec()));
    }
    archive(files, out)
}
