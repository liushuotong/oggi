// Evaluate each mode against one complete profile at a time. No package code runs.
use super::*;
use crate::r_runtime::{Tool, TOOLS};

struct Check<'a> {
    state: &'a str,
    version: &'a str,
}
type Checks<'a> = BTreeMap<(&'a str, &'a str), Check<'a>>;

fn read(data: &[u8]) -> Result<Checks<'_>> {
    let mut rows = BTreeMap::new();
    for line in std::str::from_utf8(data)?.lines().skip(1) {
        let fields: Vec<_> = line.split('\t').collect();
        if fields.len() != 6 {
            return Err("Invalid generated package check".into());
        }
        rows.insert(
            (fields[0], fields[1]),
            Check {
                state: fields[3],
                version: fields[2],
            },
        );
    }
    Ok(rows)
}
struct Summary {
    state: &'static str,
    problems: String,
    versions: String,
}
fn assess(checks: &Checks, profile: &str, tool: &Tool) -> Result<Summary> {
    let mut state = "satisfied";
    let mut problems = vec![];
    let mut versions = vec![];
    for &pkg in tool.packages {
        let c = checks
            .get(&(profile, pkg))
            .ok_or("Missing tool dependency check")?;
        if !c.version.is_empty() {
            versions.push(format!("{pkg} {}", c.version))
        }
        if c.state == "unavailable" {
            state = "unavailable";
            break;
        }
        if c.state != "ok" {
            problems.push(format!("{pkg} ({})", c.state))
        }
        if pkg == "Seurat" && !c.version.is_empty() && version(c.version)? < version("5.0")? {
            problems.push("Seurat (<5.0)".to_owned())
        }
    }
    if !problems.is_empty() {
        state = "blocked"
    }
    Ok(Summary {
        state,
        problems: problems.join(", "),
        versions: versions.join(", "),
    })
}
fn transition(before: &str, after: &str) -> &'static str {
    match (before, after) {
        ("", _) => "no_baseline",
        (a, b) if a == b => "unchanged",
        ("unavailable", _) => "profile_gained",
        (_, "unavailable") => "profile_lost",
        ("satisfied", _) => "regressed",
        _ => "recovered",
    }
}
pub(super) fn append(files: &mut Files) -> Result<()> {
    let mut table = writer();
    table.write_record([
        "command",
        "option",
        "profile",
        "required",
        "versions",
        "status",
        "problems",
        "previous",
        "previous_problems",
        "transition",
    ])?;
    let mut rows = vec![];
    {
        let find = |name: &str| {
            files
                .iter()
                .find(|(n, _)| n == name)
                .map(|(_, data)| read(data))
                .transpose()
        };
        let current = find("checks.tsv")?.ok_or("Missing checks")?;
        let before = find("baseline/checks.tsv")?;
        for tool in TOOLS {
            let option = match tool.batch {
                Some(model) => format!("--batch {model}"),
                None => format!("--{}", tool.flag),
            };
            let required = tool
                .packages
                .iter()
                .map(|&p| if p == "Seurat" { "Seurat >=5.0" } else { p })
                .collect::<Vec<_>>()
                .join(", ");
            for profile in ["default", "seurat"] {
                let now = assess(&current, profile, tool)?;
                let old = before
                    .as_ref()
                    .map(|checks| assess(checks, profile, tool))
                    .transpose()?;
                let previous = old.as_ref().map_or("", |s| s.state);
                let reasons = old.as_ref().map_or("", |s| s.problems.as_str());
                let row = [
                    tool.command,
                    &option,
                    profile,
                    &required,
                    &now.versions,
                    now.state,
                    &now.problems,
                    previous,
                    reasons,
                    transition(previous, now.state),
                ];
                table.write_record(row)?;
                rows.push(row.map(str::to_owned));
            }
        }
    }
    let html = include_str!("tools.html").replace(
        "@ROWS@",
        &serde_json::to_string(&rows)?.replace('<', "\\u003c"),
    );
    let (_, index) = files
        .iter_mut()
        .find(|(n, _)| n == "index.html")
        .ok_or("Missing report")?;
    *index = std::str::from_utf8(index)?
        .replacen(
            "</h1>",
            r#"</h1><p><a href="tools.html">按 OGGI 工具核对依赖 →</a></p>"#,
            1,
        )
        .into_bytes();
    files.push(("tools.tsv".into(), table.into_inner()?));
    files.push(("tools.html".into(), html.into_bytes()));
    Ok(())
}
