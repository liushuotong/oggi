use super::*;
use std::{
    fs,
    path::Path,
    process::{Command, Stdio},
};

fn status(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let present = |key: &str, s: &str| v[key].as_array().is_some_and(|a| a.iter().any(|x| x == s));
    let data = rows(path, &["原行", "编号", "插件", "状态", "Rust 命令", "说明"])?;
    if v["catalog-gaps"] == true {
        return catalog_gaps(v, data, out);
    }
    let mut seen = BTreeSet::new();
    let mut cards = String::new();
    let mut ok = 0;
    let mut audit = writer();
    audit.write_record([
        "原行",
        "编号",
        "插件",
        "状态",
        "Rust 命令",
        "范围",
        "实现方式",
        "外部程序",
        "未找到",
        "触发条件",
        "说明",
    ])?;
    for row in data {
        let [n, id, title, state, cmd, note] = row.as_slice() else {
            unreachable!()
        };
        let line = n.parse::<usize>()?;
        if !seen.insert(line) {
            return Err("Duplicate store line".into());
        }
        let route = &v["routes"][cmd.as_str()];
        let mode = if cmd.is_empty() {
            "未接入"
        } else if !present("registered", cmd) {
            "未注册"
        } else {
            route[0].as_str().unwrap_or("待核对")
        };
        let deps = route[1].as_str().unwrap_or("");
        let when = route[2].as_str().unwrap_or("");
        let missing = deps
            .split_whitespace()
            .filter(|d| !present("installed", d))
            .collect::<Vec<_>>()
            .join(" ");
        let scope = if cmd.is_empty() {
            "未接入"
        } else if !present("registered", cmd) {
            "未注册"
        } else if state.ends_with("认证失败") {
            "认证失败"
        } else if state.ends_with("稳定性待验证") {
            "稳定性待验证"
        } else if state.ends_with("后端待实测") {
            "后端待实测"
        } else if state.ends_with("辅助") || state.ends_with("文件处理") {
            "辅助"
        } else if state.ends_with("部分") {
            "部分"
        } else if state.ends_with("核心") || state.ends_with("已接入") {
            "核心或已接入"
        } else {
            "其他"
        };
        if v["audit-tsv"] == true {
            audit.write_record([
                n, id, title, state, cmd, scope, mode, deps, &missing, when, note,
            ])?;
            continue;
        }
        let label = if cmd.is_empty() {
            "未接入 Rust".into()
        } else if present("registered", cmd) {
            ok += 1;
            format!("已注册 · oggi {}", xml(cmd))
        } else {
            format!("未注册 · {}", xml(cmd))
        };
        write!(
            cards,
            "<article data-scope=\"{scope}\" data-mode=\"{}\"><strong>{line} · {} · {}</strong><p>{} · {label}</p>",
            xml(mode),xml(id),
            xml(title),
            xml(state)
        )?;
        write!(cards, "<p><b>{}</b>　{}</p>", xml(mode), xml(when))?;
        if !deps.is_empty() {
            cards.push_str("<p>相关外部程序");
            for dep in deps.split_whitespace() {
                let dep = xml(dep);
                write!(
                    cards,
                    " · {dep} {}",
                    if present("installed", &dep) {
                        "已找到"
                    } else {
                        "未找到"
                    }
                )?;
            }
            cards.push_str("</p>");
        }
        if !note.is_empty() {
            write!(cards, "<p>{}</p>", xml(note))?
        }
        cards.push_str("</article>");
    }
    if v["audit-tsv"] == true {
        out.write_all(&audit.into_inner()?)?;
        return Ok(());
    }
    let html = format!(
        r#"<h2>共 {} 项 · 已注册 {ok} 项</h2><p>按商店行号统计，多个条目可能共用命令。注册不代表完整复刻。仅检查程序路径，未验证版本、包或认证。实现方式按命令区分，Rust 本地处理仍使用 OGGI 调度及浏览器展示。</p><label>实现范围 <select id="scope" style="font:inherit;padding:6px"><option value="">全部</option></select></label> <label>实现方式 <select id="mode" style="font:inherit;padding:6px"><option value="">全部</option></select></label> <button id="clear" type="button">清除筛选</button> <span id="matches" aria-live="polite"></span>{SEARCH}{cards}"#,
        seen.len()
    );
    out.write_all(&page("插件迁移状态", &html, include_str!("status.js")))?;
    Ok(())
}

pub(super) fn invoke(cmd: &mut Command, cwd: &Path) -> Result<()> {
    let code = cmd
        .current_dir(cwd)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .status()?;
    if !code.success() {
        return Err(format!("External tool failed: {code}").into());
    }
    Ok(())
}
pub(super) fn pack(dir: &Path, files: &[String], out: &mut impl Write) -> Result<()> {
    let mut zip = zip::ZipWriter::new_stream(out);
    for file in files {
        let path = dir.join(file);
        if !fs::symlink_metadata(&path)?.is_file() || fs::metadata(&path)?.len() == 0 {
            return Err(format!("Missing or empty output: {file}").into());
        }
        zip.start_file(
            file,
            zip::write::SimpleFileOptions::default().large_file(true),
        )?;
        std::io::copy(&mut File::open(path)?, &mut zip)?;
    }
    zip.finish()?;
    Ok(())
}
pub(crate) mod raster;
fn slides(v: &Value, path: &str, dir: &Path, out: &mut impl Write) -> Result<()> {
    let source = dir.join("slides.pptx");
    fs::copy(path, &source)?;
    let mut z = zip::ZipArchive::new(File::open(&source)?)?;
    if v["entry-count"].as_u64() != Some(z.len() as u64) {
        return Err("Ambiguous PPTX archive".into());
    }
    z.by_name("ppt/presentation.xml")?;
    if z.file_names()
        .any(|n| n.to_lowercase().ends_with("vbaproject.bin"))
    {
        return Err("Macro-enabled inputs are not supported".into());
    }
    if v["render"] == "native" || v["render"] == "layers" {
        return raster::native(v, &mut z, dir, out);
    }
    let profile = dir.join("profile");
    let mut uri = String::from("file://");
    for c in profile.to_string_lossy().bytes() {
        if c.is_ascii_alphanumeric() || b"/-_.~".contains(&c) {
            uri.push(c as char)
        } else {
            write!(uri, "%{c:02X}")?
        }
    }
    invoke(
        Command::new(field(v, "soffice")?)
            .arg(format!("-env:UserInstallation={uri}"))
            .args([
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                ".",
                "slides.pptx",
            ]),
        dir,
    )?;
    invoke(
        Command::new(field(v, "pdftoppm")?).args([
            "-png",
            "-r",
            &v["dpi"].to_string(),
            "slides.pdf",
            "page",
        ]),
        dir,
    )?;
    let mut files = vec!["slides.pdf".into()];
    for entry in fs::read_dir(dir)? {
        let name = entry?.file_name().to_string_lossy().into_owned();
        if name.starts_with("page-") && name.ends_with(".png") {
            files.push(name)
        }
    }
    if files.len() < 2 {
        return Err("No rendered pages".into());
    }
    files.sort();
    if v["render"] == "image-pdf" {
        return raster::flatten(v, dir, files, out);
    }
    pack(dir, &files, out)
}
fn arxiv(id: &str) -> Result<String> {
    let (base, version) = id.split_once('v').unwrap_or((id, "1"));
    let (date, serial) = base.split_once('.').ok_or("Expected modern arXiv ID")?;
    if date.len() != 4
        || !(4..=5).contains(&serial.len())
        || version.is_empty()
        || ![date, serial, version]
            .iter()
            .all(|s| s.bytes().all(|c| c.is_ascii_digit()))
        || !(1..=12).contains(&date[2..].parse::<u8>()?)
        || version.parse::<u32>()? == 0
    {
        return Err("Invalid modern arXiv ID".into());
    }
    Ok(format!("https://arxiv.org/pdf/{id}"))
}
fn paper(line: &str) -> Result<String> {
    let id = line
        .strip_prefix("https://doi.org/")
        .or_else(|| line.strip_prefix("doi:"))
        .unwrap_or(line)
        .trim();
    if let Some(serial) = id.strip_prefix("10.1371/journal.pone.") {
        if serial.len() != 7 || !serial.bytes().all(|c| c.is_ascii_digit()) {
            return Err("Invalid PLOS ONE DOI".into());
        }
        return Ok(format!(
            "https://journals.plos.org/plosone/article/file?id={id}&type=printable"
        ));
    }
    let id = line
        .strip_prefix("https://arxiv.org/abs/")
        .or_else(|| line.strip_prefix("https://arxiv.org/pdf/"))
        .or_else(|| line.strip_prefix("arXiv:"))
        .unwrap_or(line)
        .trim();
    arxiv(id.strip_suffix(".pdf").unwrap_or(id))
}
fn video(url: &str) -> Result<String> {
    let (host, tail) = url
        .strip_prefix("https://")
        .and_then(|u| u.split_once('/'))
        .ok_or("Use a public HTTPS video URL")?;
    if url.contains(char::is_whitespace) || url.contains(char::is_control) || url.contains('\\') {
        return Err("Invalid video URL".into());
    }
    let path = tail
        .split(['?', '#'])
        .next()
        .unwrap_or("")
        .trim_end_matches('/');
    let id = match host {
        "youtu.be" => path,
        "youtube.com" | "www.youtube.com" | "m.youtube.com" => {
            if path == "watch" {
                tail.split('#')
                    .next()
                    .and_then(|s| s.split_once('?'))
                    .and_then(|(_, q)| q.split('&').find_map(|s| s.strip_prefix("v=")))
                    .unwrap_or("")
            } else {
                path.strip_prefix("shorts/")
                    .or_else(|| path.strip_prefix("embed/"))
                    .unwrap_or("")
            }
        }
        "bilibili.com" | "www.bilibili.com" | "m.bilibili.com" => {
            let id = path.strip_prefix("video/").unwrap_or("");
            if !(id.len() == 12
                && id.starts_with("BV")
                && id.bytes().all(|c| c.is_ascii_alphanumeric())
                || id
                    .strip_prefix("av")
                    .is_some_and(|v| !v.is_empty() && v.bytes().all(|c| c.is_ascii_digit())))
            {
                return Err("Expected Bilibili BV or av video ID".into());
            }
            let mut result = format!("https://www.bilibili.com/video/{id}");
            if let Some(part) = tail
                .split('#')
                .next()
                .and_then(|s| s.split_once('?'))
                .and_then(|(_, q)| q.split('&').find_map(|s| s.strip_prefix("p=")))
            {
                let n = part.parse::<u32>()?;
                if n == 0 {
                    return Err("Invalid part number".into());
                }
                write!(result, "?p={n}")?;
            }
            return Ok(result);
        }
        _ => return Err("Unsupported video URL".into()),
    };
    if id.len() != 11
        || !id
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
    {
        return Err("Expected a single YouTube video".into());
    }
    Ok(format!("https://www.youtube.com/watch?v={id}"))
}

fn verify_media(v: &Value, path: &Path) -> Result<()> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_file() || meta.len() > 512 * 1024 * 1024 {
        return Err("Invalid media or merged video exceeds 512 MiB".into());
    }
    let mut header = [0; 12];
    File::open(path)?.read_exact(&mut header)?;
    if &header[4..8] != b"ftyp"
        && !header.starts_with(&[0x1a, 0x45, 0xdf, 0xa3])
        && !header.starts_with(b"FLV")
    {
        return Err("Invalid media container".into());
    }
    if let Some(probe) = v["ffprobe"].as_str() {
        let result = Command::new(probe)
            .args([
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-show_entries",
                "stream=codec_type,height",
                "-of",
                "json",
            ])
            .arg(path)
            .stdin(Stdio::null())
            .output()?;
        if !result.status.success() {
            return Err("Cannot read downloaded media".into());
        }
        let info: Value = serde_json::from_slice(&result.stdout)?;
        let limit = field(v, "resolution")?.parse::<u64>().unwrap_or(u64::MAX);
        let streams = info["streams"].as_array().ok_or("No streams")?;
        if !streams.iter().any(|s| {
            s["codec_type"] == "video" && s["height"].as_u64().is_some_and(|h| h > 0 && h <= limit)
        }) || !streams.iter().any(|s| s["codec_type"] == "audio")
        {
            return Err("Expected video within resolution limit and audio".into());
        }
    }
    Ok(())
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    if op == "plugin-status" {
        return status(v, path, out);
    }
    let dir = Path::new(field(v, "scratch")?);
    if op == "slides-export" {
        return slides(v, path, dir, out);
    }
    let fetch = v["fetch"] == true;
    let input = text(path)?;
    let ids = input
        .lines()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>();
    if ids.is_empty() {
        return Err("Empty list".into());
    }
    let mut w = writer();
    w.write_record(["url", "status", "file"])?;
    let mut files = vec!["manifest.tsv".to_string()];
    if op == "paper-fetch" {
        let mut seen = BTreeSet::new();
        let mut urls = Vec::new();
        for id in ids {
            let url = paper(id)?;
            if seen.insert(url.clone()) {
                urls.push(url);
            }
        }
        if urls.len() > 20 {
            return Err("Limit batch to 20 IDs".into());
        }

        for (i, url) in urls.iter().enumerate() {
            let name = format!("paper-{:03}.pdf", i + 1);
            if fetch {
                if i > 0 {
                    std::thread::sleep(std::time::Duration::from_secs(3))
                }
                invoke(
                    Command::new(field(v, "curl")?).args([
                        "-q",
                        "--fail",
                        "--silent",
                        "--show-error",
                        "--max-time",
                        "90",
                        "--max-filesize",
                        "67108864",
                        "--proto",
                        "=https",
                        "-o",
                        &name,
                        "--",
                        url,
                    ]),
                    dir,
                )?;
                let mut sig = [0u8; 5];
                File::open(dir.join(&name))?.read_exact(&mut sig)?;
                if &sig != b"%PDF-" {
                    return Err("Server did not return PDF".into());
                }
                let pdf = lopdf::Document::load(dir.join(&name)).map_err(|_| "Unreadable PDF")?;
                if pdf.get_pages().is_empty() {
                    return Err("PDF contains no pages".into());
                }
                files.push(name.clone());
            }
            w.write_record([
                url.as_str(),
                if fetch { "downloaded" } else { "planned" },
                &name,
            ])?;
        }
    } else {
        if ids.len() != 1 {
            return Err("Provide one video URL".into());
        }
        let canonical = video(ids[0])?;
        let url = &canonical;
        let mut name = String::new();
        if fetch {
            let mut cmd = Command::new(field(v, "yt-dlp")?);
            cmd.arg("--ignore-config");
            let height = match field(v, "resolution")? {
                "auto" => String::new(),
                n @ ("360" | "480" | "720" | "1080") => format!("[height<={n}]"),
                _ => return Err("Unsupported resolution".into()),
            };
            let select = if let Some(ffmpeg) = v["ffmpeg"].as_str() {
                cmd.args(["--ffmpeg-location", ffmpeg]);
                format!("bv{height}[protocol=https]+ba[protocol=https]/b{height}[protocol=https]/bv{height}+ba/b{height}")
            } else {
                format!("b{height}")
            };
            invoke(
                cmd.args([
                    "--abort-on-unavailable-fragments",
                    "--no-plugin-dirs",
                    "--no-playlist",
                    "--no-cache-dir",
                    "--max-filesize",
                    "512M",
                    "--socket-timeout",
                    "20",
                    "--retries",
                    "2",
                    "--no-progress",
                    "-f",
                    &select,
                    "-o",
                    "media.%(ext)s",
                    "--",
                    url,
                ]),
                dir,
            )?;
            for entry in fs::read_dir(dir)? {
                let f = entry?.file_name().to_string_lossy().into_owned();
                if f.starts_with("media.")
                    && matches!(
                        f.split_once('.').unwrap().1,
                        "mp4" | "mkv" | "webm" | "flv" | "mov" | "m4v"
                    )
                {
                    if !name.is_empty() {
                        return Err("Ambiguous video output".into());
                    }
                    name = f
                }
            }
            if name.is_empty() {
                return Err("No supported media output".into());
            }
            verify_media(v, &dir.join(&name))?;
            files.push(name.clone());
        }
        w.write_record([
            url.as_str(),
            if fetch { "downloaded" } else { "planned" },
            &name,
        ])?;
    }
    fs::write(dir.join("manifest.tsv"), w.into_inner()?)?;
    pack(dir, &files, out)
}

// Compare row identities rather than plugin codes: codes can be shared.
// Neither supplied nor installed command names are executed.
fn catalog_gaps(v: &Value, data: Vec<Vec<String>>, out: &mut impl Write) -> Result<()> {
    let mut installed = BTreeMap::new();
    for r in v["catalog"].as_array().ok_or("Missing installed catalog")? {
        let row = r[0].as_u64().ok_or("Invalid installed row")?;
        let item = (
            r[1].as_str().ok_or("Missing code")?,
            r[2].as_str().ok_or("Missing title")?,
            r[3].as_str().ok_or("Missing command")?,
        );
        if installed.insert(row, item).is_some() {
            return Err("Duplicate installed row".into());
        }
    }
    if installed.is_empty() {
        return Err("Empty installed catalog".into());
    }
    let mut input = BTreeMap::new();
    for r in &data {
        let n = r[0].parse::<u64>()?;
        if input
            .insert(n, (r[1].as_str(), r[2].as_str(), r[4].as_str()))
            .is_some()
        {
            return Err("Duplicate store line".into());
        }
    }
    let ids: BTreeSet<_> = input.keys().chain(installed.keys()).copied().collect();
    let mut report = writer();
    report.write_record([
        "原行",
        "本机编号",
        "本机名称",
        "本机命令",
        "清单编号",
        "清单名称",
        "清单命令",
        "注册情况",
        "清单比对",
    ])?;
    let mut cards = String::new();
    let (mut gaps, mut differences, mut shown) = (0, 0, 0);
    let registered = v["registered"]
        .as_array()
        .ok_or("Missing registration list")?;
    for n in ids {
        let a = installed.get(&n);
        let b = input.get(&n);
        let (code, name, cmd) = a.copied().unwrap_or_default();
        let (id, title, command) = b.copied().unwrap_or_default();
        let state = if a.is_none() {
            "本机无此行"
        } else if cmd.is_empty() {
            "未接入"
        } else if registered.iter().any(|x| x == cmd) {
            "已注册"
        } else {
            "命令未注册"
        };
        let diff = if a.is_none() {
            "仅清单有"
        } else if b.is_none() {
            "清单缺行"
        } else if (code, name) != (id, title) {
            "编号或名称变化"
        } else if cmd != command {
            "命令变化"
        } else {
            "一致"
        };
        let gap = a.is_some() && state != "已注册";
        if !gap && diff == "一致" {
            continue;
        }
        gaps += usize::from(gap);
        differences += usize::from(diff != "一致");
        shown += 1;
        report.serialize((n, code, name, cmd, id, title, command, state, diff))?;
        if v["audit-tsv"] != true {
            write!(
                cards,
                r#"<article data-scope="{state}" data-mode="{diff}"><strong>#{n} · {} · {}</strong><p>{state} · {diff}</p>"#,
                xml(if a.is_some() { code } else { id }),
                xml(if a.is_some() { name } else { title })
            )?;
            if diff != "一致" {
                write!(
                    cards,
                    "<p>本机命令 {} · 清单记录 {} / {} / {}</p>",
                    xml(cmd),
                    xml(id),
                    xml(title),
                    xml(command)
                )?;
            }
            cards.push_str("</article>");
        }
    }
    if v["audit-tsv"] == true {
        out.write_all(&report.into_inner()?)?;
    } else {
        let body = format!(
            r#"<h2>本机目录 {} 项 · 注册缺口 {gaps} 项 · 清单差异 {differences} 项</h2><p>已读取清单 {} 行，合并显示 {shown} 条。按商店原行核对编号、名称与命令。缺口和差异可重叠。未运行插件。</p><label>注册情况 <select id="scope"><option value="">全部</option></select></label> <label>清单比对 <select id="mode"><option value="">全部</option></select></label><p><input id="query" type="search" placeholder="行号、编号或名称"> <button id="clear">清空</button> <span id="matches"></span></p>{cards}"#,
            installed.len(),
            input.len()
        );
        out.write_all(&page("插件目录缺口核对", &body, include_str!("status.js")))?;
    }
    Ok(())
}
