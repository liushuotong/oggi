use super::*;

fn content<'a>(files: &'a Files, name: &str) -> Result<&'a str> {
    let (_, bytes) = files
        .iter()
        .find(|(n, _)| n == name)
        .ok_or("Missing snapshot report")?;
    Ok(std::str::from_utf8(bytes)?)
}

fn declarations(pkg: &Package) -> BTreeSet<String> {
    pkg.edges
        .iter()
        .map(|e| {
            format!("{}: {} {} {}", e.kind, e.name, e.op, e.required)
                .trim_end()
                .to_string()
        })
        .collect()
}

fn changes(a: Option<&Package>, b: Option<&Package>) -> Result<(&'static str, String, String)> {
    let (Some(x), Some(y)) = (a, b) else {
        return Ok((
            if a.is_some() { "removed" } else { "added" },
            String::new(),
            String::new(),
        ));
    };
    let prev = declarations(x);
    let next = declarations(y);
    let kind = match version(&x.version)?.cmp(&version(&y.version)?) {
        std::cmp::Ordering::Less => "upgraded",
        std::cmp::Ordering::Greater => "downgraded",
        _ if prev != next => "dependencies",
        _ => "unchanged",
    };
    Ok((
        kind,
        prev.difference(&next)
            .cloned()
            .collect::<Vec<_>>()
            .join("; "),
        next.difference(&prev)
            .cloned()
            .collect::<Vec<_>>()
            .join("; "),
    ))
}
fn transition(a: &str, b: &str) -> &'static str {
    match (a, b) {
        ("unavailable", "unavailable") => "unavailable",
        ("unavailable", _) => "profile_gained",
        (_, "unavailable") => "profile_lost",
        ("ok", "ok") => "passing",
        ("ok", _) => "regressed",
        (_, "ok") => "recovered",
        _ => "unresolved",
    }
}

pub(super) fn append(current: &mut Files, before: Files) -> Result<()> {
    let mut delta = writer();
    delta.write_record([
        "profile",
        "package",
        "before",
        "after",
        "change",
        "removed_requirements",
        "added_requirements",
    ])?;
    let mut rows = Vec::new();
    for profile in ["default", "seurat"] {
        let file = format!("{profile}.tsv");
        let a = parse(content(&before, &file)?)?;
        let b = parse(content(current, &file)?)?;
        if a.is_empty() || b.is_empty() {
            let state = match (a.is_empty(), b.is_empty()) {
                (true, true) => "unavailable",
                (true, false) => "profile_gained",
                _ => "profile_lost",
            };
            delta.write_record([profile, "", "", "", state, "", ""])?;
            rows.push((profile, "".to_string(), String::new(), String::new(), state));
            continue;
        }
        for name in a.keys().chain(b.keys()).collect::<BTreeSet<_>>() {
            let (x, y) = (a.get(name), b.get(name));
            let (kind, lost, gained) = changes(x, y)?;
            if kind == "unchanged" {
                continue;
            }
            let old = x.map_or("", |p| p.version.as_str());
            let new = y.map_or("", |p| p.version.as_str());
            delta.write_record([profile, name, old, new, kind, &lost, &gained])?;
            rows.push((profile, name.clone(), old.to_owned(), new.to_owned(), kind));
        }
    }
    let mut impact = writer();
    impact.write_record([
        "profile",
        "package",
        "before",
        "after",
        "before_issues",
        "after_issues",
        "transition",
    ])?;
    let mut checks = Vec::new();
    let lines = |s: &str| {
        s.lines()
            .skip(1)
            .map(|l| l.split('\t').map(str::to_owned).collect::<Vec<_>>())
            .collect::<Vec<_>>()
    };
    let old = lines(content(&before, "checks.tsv")?);
    let new = lines(content(current, "checks.tsv")?);
    if old.len() != new.len() {
        return Err("Inconsistent report lengths".into());
    }
    for (a, b) in old.iter().zip(&new) {
        if a.len() != 6 || b.len() != 6 || a[..2] != b[..2] {
            return Err("Inconsistent snapshot checks".into());
        }
        let kind = transition(&a[3], &b[3]);
        impact.write_record([&a[0], &a[1], &a[3], &b[3], &a[5], &b[5], kind])?;
        checks.push((&a[0], &a[1], &a[3], &b[3], &a[5], &b[5], kind));
    }
    let data = serde_json::to_string(&(checks, rows))?.replace('<', "\\u003c");
    let html = include_str!("compare.html").replace("@DATA@", &data);
    let index = content(current, "index.html")?.replacen(
        "</h1>",
        r#"</h1><p><a href="compare.html">查看与基线的差异 →</a></p>"#,
        1,
    );
    current
        .iter_mut()
        .find(|(n, _)| n == "index.html")
        .ok_or("Missing report")?
        .1 = index.into_bytes();
    current.extend(
        before
            .into_iter()
            .map(|(n, b)| (format!("baseline/{n}"), b)),
    );
    current.extend([
        ("compare.html".into(), html.into_bytes()),
        ("changes.tsv".into(), delta.into_inner()?),
        ("impact.tsv".into(), impact.into_inner()?),
    ]);
    Ok(())
}
