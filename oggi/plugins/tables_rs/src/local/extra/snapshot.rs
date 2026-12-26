// Capture metadata only. Offline checks never invoke R or load package code.
use super::*;
mod compare;
mod managed;
mod tools;
type Files = Vec<(String, Vec<u8>)>;
use std::collections::VecDeque;
const CAPTURE: &str = r#"
x <- installed.packages(noCache=TRUE)
x <- x[!duplicated(x[,"Package"]),c("Package","Version","Depends","Imports","LinkingTo"),drop=FALSE]
x[is.na(x)] <- ""
x[] <- gsub("[[:space:]]+", " ", x)
cat("Package\tVersion\tDepends\tImports\tLinkingTo\nR\t",as.character(getRversion()),"\t\t\t\n",sep="")
write.table(x,file="",sep="\t",row.names=FALSE,col.names=FALSE,quote=FALSE)
"#;
const HEADER: &str = "Package\tVersion\tDepends\tImports\tLinkingTo\n";
struct Edge {
    name: String,
    kind: String,
    op: String,
    required: String,
}
struct Package {
    version: String,
    edges: Vec<Edge>,
}
type Library = BTreeMap<String, Package>;
fn version(s: &str) -> Result<Vec<u32>> {
    if s.len() > 100
        || !s
            .bytes()
            .all(|x| x.is_ascii_digit() || matches!(x, b'.' | b'-'))
    {
        return Err("Invalid R package version".into());
    }
    let mut nums = s
        .split(['.', '-'])
        .map(str::parse::<u32>)
        .collect::<std::result::Result<Vec<_>, _>>()?;
    while nums.last() == Some(&0) {
        nums.pop();
    }
    Ok(nums)
}
fn name(s: &str) -> Result<String> {
    if s.len() > 100
        || !s.starts_with(|x: char| x.is_ascii_alphabetic())
        || !s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'.')
    {
        return Err("Invalid R dependency name".into());
    }
    Ok(s.to_owned())
}
fn dependency(raw: &str, kind: &str) -> Result<Edge> {
    let (pkg, op, required) = if let Some((pkg, rest)) = raw.split_once('(') {
        let expr = rest
            .strip_suffix(')')
            .ok_or("Invalid dependency constraint")?
            .trim();
        let op = [">=", "<=", "==", "!=", ">", "<"]
            .into_iter()
            .find(|op| expr.starts_with(op))
            .ok_or("Invalid R version operator")?;
        let target = expr[op.len()..].trim();
        version(target)?;
        (pkg.trim(), op, target)
    } else {
        (raw, "", "")
    };
    Ok(Edge {
        name: name(pkg)?,
        kind: kind.into(),
        op: op.into(),
        required: required.into(),
    })
}
fn parse(raw: &str) -> Result<Library> {
    if raw.len() > 8 << 20 || !raw.starts_with(HEADER) {
        return Err("Invalid R snapshot header or size".into());
    }
    let mut packages = Library::new();
    let mut count = 0;
    for line in raw.lines().skip(1) {
        let f: Vec<_> = line.split('\t').collect();
        if f.len() != 5 || packages.len() >= 10000 {
            return Err("Invalid snapshot row or too many packages".into());
        }
        let id = name(f[0])?;
        version(f[1])?;
        let mut edges = Vec::new();
        for (kind, field) in ["Depends", "Imports", "LinkingTo"].into_iter().zip(&f[2..]) {
            if field.trim().is_empty() {
                continue;
            }
            for d in field.split(',') {
                count += 1;
                if count > 100000 {
                    return Err("Too many R dependencies".into());
                }
                edges.push(dependency(d.trim(), kind)?)
            }
        }
        if packages
            .insert(
                id,
                Package {
                    version: f[1].into(),
                    edges,
                },
            )
            .is_some()
        {
            return Err("Duplicate R package in snapshot".into());
        }
    }
    if !packages.is_empty() && !packages.contains_key("R") {
        return Err("Snapshot lacks R version".into());
    }
    Ok(packages)
}
fn status(lib: &Library, e: &Edge) -> Result<&'static str> {
    let Some(p) = lib.get(&e.name) else {
        return Ok("missing");
    };
    if e.op.is_empty() {
        return Ok("ok");
    }
    let a = version(&p.version)?;
    let b = version(&e.required)?;
    Ok(
        if match e.op.as_str() {
            ">=" => a >= b,
            "<=" => a <= b,
            "==" => a == b,
            "!=" => a != b,
            ">" => a > b,
            "<" => a < b,
            _ => false,
        } {
            "ok"
        } else {
            "conflict"
        },
    )
}
pub(super) fn audit(v: &Value, names: &BTreeSet<String>, out: &mut impl Write) -> Result<()> {
    let requested = v["tool-checks"] == true;
    let mut roots = names.clone();
    if requested {
        for tool in crate::r_runtime::TOOLS {
            roots.extend(tool.packages.iter().map(|p| p.to_string()));
        }
    }
    let names = &roots;
    let mut files = collect(v, names)?;
    if let Some(path) = v["baseline-snapshot"].as_str().filter(|s| !s.is_empty()) {
        let before = collect(
            &serde_json::json!({"from-snapshot":path,"snapshot-entries":v["baseline-entries"]}),
            names,
        )?;
        compare::append(&mut files, before)?;
    }
    if requested {
        tools::append(&mut files)?;
    }
    archive(files, out)
}
fn collect(v: &Value, names: &BTreeSet<String>) -> Result<Files> {
    let mut saved = if let Some(path) = v["from-snapshot"].as_str().filter(|s| !s.is_empty()) {
        let z = zip::ZipArchive::new(File::open(path)?)?;
        if v["snapshot-entries"].as_u64() != Some(z.len() as u64) || z.len() > 32 {
            return Err("Ambiguous R snapshot ZIP".into());
        }
        Some(z)
    } else {
        None
    };
    let mut files = vec![];
    let mut report = writer();
    report.write_record([
        "profile",
        "package",
        "version",
        "status",
        "checked_packages",
        "issues",
    ])?;
    let mut edges = writer();
    edges.write_record([
        "profile",
        "package",
        "field",
        "dependency",
        "operator",
        "required",
        "found",
        "status",
    ])?;
    let mut issues = writer();
    issues.write_record([
        "profile",
        "requested",
        "status",
        "path",
        "field",
        "operator",
        "required",
        "found",
    ])?;
    let mut body = String::from(
        r#"<!doctype html><html lang="zh"><meta charset="utf-8"><title>R 环境依赖核对</title><style>body{font:16px/1.6 system-ui;color:#183b47;max-width:1000px;padding:24px;margin:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:10px;border-bottom:1px solid #dae7e6}th{background:#e4f4ef}a{color:#006957}b{color:#a34117}</style><h1>R 环境依赖核对</h1><p>按已记录的版本核对 Depends、Imports 和 LinkingTo。未加载包，未检查系统库。通过仅表示声明的版本条件满足。</p><p><a href="checks.tsv" download>核对结果</a> · <a href="issues.tsv" download>问题路径</a> · <a href="dependencies.tsv" download>依赖明细</a></p>"#,
    );
    let mut skipped = BTreeSet::new();
    let managed = v["scan-libraries"] == true;
    if managed {
        if saved.is_some() || v["snapshot"] == true || v["runtime-report"] == true {
            return Err("Choose a single R report mode".into());
        }
        body.push_str(r#"<p>纯 Rust 扫描 OGGI 管理的两个包目录。版本取自 base/DESCRIPTION，不代表 R 能启动。用户库、项目库和系统 R 不在扫描范围。</p>"#);
    }
    let mut available = 0;
    let mut visits = 0;
    let mut problems = 0;
    for (profile, key) in [("default", "rscript"), ("seurat", "seurat-script")] {
        let filename = format!("{profile}.tsv");
        let raw = if managed {
            managed::scan(profile, &mut skipped)?
        } else if let Some(z) = &mut saved {
            archive_text(z, &filename, &mut (8 << 20))?
        } else if v[key].is_null() {
            HEADER.into()
        } else {
            String::from_utf8(crate::r_runtime::run(v, key, &["-e", CAPTURE])?.stdout)?
        };
        let lib = parse(&raw)?;
        if !lib.is_empty() {
            available += 1;
        }
        if managed {
            if lib.is_empty() {
                write!(body, "<p>{profile} 目录缺失或无已安装包。</p>")?
            } else {
                write!(
                    body,
                    r#"<p><a href="{filename}" download>{profile} 库清单</a> · {} 个包</p>"#,
                    lib.len() - 1
                )?
            }
        }
        files.push((filename, raw.into_bytes()));
        let ver = |s: &str| lib.get(s).map_or("", |p| p.version.as_str());
        write!(body,"<h2>{profile} · R {} </h2><table><tr><th>包<th>版本<th>结果<th>核对包数<th>问题数</tr>",if lib.is_empty(){"不可用"}else{ver("R")})?;
        let mut printed = BTreeSet::new();
        for root in names {
            let mut seen = BTreeMap::new();
            let mut queue = VecDeque::new();
            let before = problems;
            let mut checked = 0;
            let mut state = if lib.is_empty() {
                "unavailable"
            } else if !lib.contains_key(root) {
                "missing"
            } else {
                "ok"
            };
            if state == "ok" {
                queue.push_back(root.as_str());
                seen.insert(root.as_str(), "");
            } else {
                issues.write_record([profile, root, state, root, "", "", "", ""])?;
                problems += 1;
            }
            while let Some(id) = queue.pop_front() {
                checked += 1;
                let first = printed.insert(id);
                for e in &lib[id].edges {
                    visits += 1;
                    if visits > 5000000 {
                        return Err("Too many dependency checks".into());
                    }
                    let result = status(&lib, e)?;
                    if first {
                        edges.write_record([
                            profile,
                            id,
                            &e.kind,
                            &e.name,
                            &e.op,
                            &e.required,
                            ver(&e.name),
                            result,
                        ])?;
                    }
                    if result != "ok" {
                        problems += 1;
                        if problems > 50000 || issues.get_ref().len() > (32 << 20) {
                            return Err("Too many dependency issues".into());
                        }
                        state = "blocked";
                        let mut route = vec![e.name.as_str()];
                        let mut node = id;
                        while !node.is_empty() {
                            route.push(node);
                            node = seen[node];
                            if route.len() > 256 {
                                return Err("Dependency path too deep".into());
                            }
                        }
                        route.reverse();
                        issues.write_record([
                            profile,
                            root,
                            result,
                            &route.join(" -> "),
                            &e.kind,
                            &e.op,
                            &e.required,
                            ver(&e.name),
                        ])?;
                    }
                    if result != "missing" && !seen.contains_key(e.name.as_str()) {
                        seen.insert(&e.name, id);
                        queue.push_back(&e.name);
                    }
                }
            }
            let n = problems - before;
            report.serialize((profile, root, ver(root), state, checked, n))?;
            let label = match state {
                "ok" => "通过",
                "missing" => "未找到",
                "blocked" => "依赖异常",
                _ => "环境不可用",
            };
            let label = if state == "ok" {
                label.to_owned()
            } else {
                format!("<b>{label}</b>")
            };
            write!(
                body,
                "<tr><td>{root}<td>{}<td>{label}<td>{checked}<td>{n}</tr>",
                ver(root)
            )?;
        }
        body.push_str("</table>");
    }
    if available == 0 {
        return Err("No R runtime metadata available".into());
    }
    if managed {
        let mut exclusions = writer();
        exclusions.write_record(["profile", "directory", "reason"])?;
        for (profile, id) in &skipped {
            exclusions.write_record([profile.as_str(), id.as_str(), "missing_Meta/package.rds"])?;
        }
        files.push(("skipped.tsv".into(), exclusions.into_inner()?));
        write!(
            body,
            r#"<p>有 {} 个目录缺少 Meta/package.rds，未计入已安装包。<a href="skipped.tsv" download>查看排除清单</a></p>"#,
            skipped.len()
        )?;
    }
    body.push_str("</html>");
    files.extend([
        ("index.html".into(), body.into_bytes()),
        ("checks.tsv".into(), report.into_inner()?),
        ("dependencies.tsv".into(), edges.into_inner()?),
        ("issues.tsv".into(), issues.into_inner()?),
    ]);
    Ok(files)
}
