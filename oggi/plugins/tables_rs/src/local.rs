mod batch;
mod builder;
mod comparisons;
mod concordance;
mod diamond;
mod families;
mod hts;
mod interpro;
mod mafft;
mod paf_source;
mod player;
mod review;
mod ribbons;
use crate::{
    analysis::{writer, xml},
    suite::{archive, field, text},
    tsv, Result,
};
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    fmt::Write as _,
    fs::File,
    io::{Read, Write},
};

pub(crate) fn archive_text(
    z: &mut zip::ZipArchive<File>,
    name: &str,
    limit: &mut u64,
) -> Result<String> {
    let mut f = z.by_name(name)?;
    if f.is_symlink() || f.enclosed_name().is_none() || f.is_dir() || f.size() > *limit {
        return Err("Invalid or oversized archive entry".into());
    }
    let mut s = String::new();
    (&mut f).take(*limit + 1).read_to_string(&mut s)?;
    *limit = limit
        .checked_sub(s.len() as u64)
        .ok_or("Archive exceeds size limit")?;
    Ok(s)
}
fn rows(path: &str, fields: &[&str]) -> Result<Vec<Vec<String>>> {
    let mut reader = tsv(path)?;
    let h = reader.headers()?;
    let cols = fields
        .iter()
        .map(|key| crate::columns(h, key))
        .collect::<Result<Vec<_>>>()?;
    let mut data = Vec::new();
    for rec in reader.records() {
        let rec = rec?;
        let row = cols
            .iter()
            .map(|&i| rec[i].trim().to_owned())
            .collect::<Vec<_>>();
        if row.iter().take(2).any(String::is_empty) {
            return Err("Missing required value".into());
        }
        data.push(row)
    }
    if data.is_empty() {
        return Err("Empty table".into());
    }
    Ok(data)
}
/// Stream the same TSV as the portable dictionary, retaining a bounded preview
/// for each rank so late exact matches take priority over earlier substrings.
pub fn lookup(path: &str, word: &str, out: &mut impl Write) -> Result<()> {
    let word = word.trim().to_lowercase();
    if word.is_empty() || word.chars().count() > 200 || word.contains(char::is_control) {
        return Err("Invalid search term".into());
    }
    let mut reader = tsv(path)?;
    let term = crate::columns(reader.headers()?, "term")?;
    let definition = crate::columns(reader.headers()?, "definition")?;
    let mut groups: [Vec<[String; 2]>; 4] = Default::default();
    let mut total = 0usize;
    let mut any = false;
    for record in reader.records() {
        let row = record?;
        let (name, meaning) = (row[term].trim(), row[definition].trim());
        if name.is_empty() || meaning.is_empty() {
            return Err("Missing required value".into());
        }
        any = true;
        let key = name.to_lowercase();
        let rank = if key == word {
            0
        } else if key.starts_with(&word) {
            1
        } else if key.contains(&word) {
            2
        } else if meaning.to_lowercase().contains(&word) {
            3
        } else {
            continue;
        };
        total += 1;
        if groups[rank].len() < 30 {
            groups[rank].push([
                name.chars().take(200).collect(),
                meaning.chars().take(2000).collect(),
            ]);
        }
    }
    if !any {
        return Err("Empty table".into());
    }
    let matches = groups.into_iter().flatten().take(30).collect::<Vec<_>>();
    serde_json::to_writer(out, &serde_json::json!({"total":total,"matches":matches}))?;
    Ok(())
}
fn lines(path: &str) -> Result<BTreeSet<String>> {
    let set = text(path)?
        .lines()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(String::from)
        .collect::<BTreeSet<_>>();
    if set.is_empty() {
        return Err("Empty list".into());
    }
    Ok(set)
}
mod enrichment;
fn counts(label: &str, counts: BTreeMap<String, usize>) -> Result<Vec<u8>> {
    let mut w = writer();
    w.write_record([label, "count"])?;
    for (k, c) in counts {
        w.write_record([k, c.to_string()])?
    }
    Ok(w.into_inner()?)
}
fn pubmed(path: &str, out: &mut impl Write) -> Result<()> {
    let mut r = csv::Reader::from_reader(crate::input(path)?);
    let h = r.headers()?;
    let keys = ["PMID", "Title", "Journal", "Publication Year"];
    let cols = keys
        .iter()
        .map(|k| crate::columns(h, k))
        .collect::<Result<Vec<_>>>()?;
    let mut w = writer();
    w.write_record(keys)?;
    let mut ids = BTreeSet::new();
    let mut years = BTreeMap::new();
    let mut journals = BTreeMap::new();
    for rec in r.records() {
        let rec = rec?;
        let values = cols.iter().map(|&i| rec[i].trim()).collect::<Vec<_>>();
        if values[0].is_empty() || !values[0].bytes().all(|x| x.is_ascii_digit()) {
            return Err("Invalid PMID".into());
        }
        if !ids.insert(values[0].to_string()) {
            continue;
        }
        *years.entry(values[3].into()).or_default() += 1;
        *journals.entry(values[2].into()).or_default() += 1;
        w.write_record(values)?;
    }
    if ids.is_empty() {
        return Err("No PubMed records".into());
    }
    archive(
        vec![
            ("articles.tsv".into(), w.into_inner()?),
            ("years.tsv".into(), counts("year", years)?),
            ("journals.tsv".into(), counts("journal", journals)?),
        ],
        out,
    )
}
const SEARCH: &str =
    r#"<input id="query" type="search" placeholder="搜索名称或内容" aria-label="搜索">"#;
pub(crate) fn page(title: &str, body: &str, script: &str) -> Vec<u8> {
    include_str!("local/page.html")
        .replace("@SCRIPT@", script)
        .replace("@TITLE@", &xml(title))
        .replace("@BODY@", body)
        .into_bytes()
}
fn base64(data: &[u8]) -> String {
    const ABC: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut result = String::new();
    for b in data.chunks(3) {
        let n = (b[0] as u32) << 16
            | (b.get(1).copied().unwrap_or(0) as u32) << 8
            | b.get(2).copied().unwrap_or(0) as u32;
        for i in 0..4 {
            result.push(if i > b.len() {
                '='
            } else {
                ABC[((n >> (18 - i * 6)) & 63) as usize] as char
            })
        }
    }
    result
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let path = field(v, "input")?;
    let mut html = String::new();
    let (title, script) = match op {
        "pubmed-summary" => return pubmed(path, out),
        "set-enrichment" => return enrichment::run(v, out),
        "local-dictionary" | "web-directory" => {
            let links = op == "web-directory";
            html.push_str(SEARCH);
            let mut entries = rows(
                path,
                if links {
                    &["title", "url"]
                } else {
                    &["term", "definition"]
                },
            )?;
            if links && v["starter"] == true {
                for (title, url) in [
                    ("Crossref", "https://search.crossref.org/"),
                    ("PubMed", "https://pubmed.ncbi.nlm.nih.gov/"),
                    ("arXiv", "https://arxiv.org/"),
                    ("Europe PMC", "https://europepmc.org/"),
                    ("OpenAlex", "https://openalex.org/"),
                    ("DOAJ", "https://doaj.org/"),
                    ("Zenodo", "https://zenodo.org/"),
                    ("ORCID", "https://orcid.org/"),
                    ("Zotero", "https://www.zotero.org/"),
                    ("DataCite", "https://commons.datacite.org/"),
                ] {
                    if !entries
                        .iter()
                        .any(|r| r[1].trim_end_matches('/') == url.trim_end_matches('/'))
                    {
                        entries.push(vec![title.into(), url.into()]);
                    }
                }
            }
            for row in entries {
                let (name, value) = (xml(&row[0]), xml(&row[1]));
                if links {
                    let url = &row[1];
                    let host = url
                        .strip_prefix("https://")
                        .or_else(|| url.strip_prefix("http://"))
                        .and_then(|s| s.split(['/', '?', '#']).next())
                        .ok_or("Expected HTTP(S) URL")?;
                    if host.is_empty()
                        || host.contains('@')
                        || url.contains(['\\', '"'])
                        || url.contains(char::is_whitespace)
                        || url.contains(char::is_control)
                    {
                        return Err("Invalid URL".into());
                    }
                    write!(
                        html,
                        r#"<article><a href="{value}" rel="noopener noreferrer" target="_blank">{name} ↗</a><p>{value}</p></article>"#
                    )?;
                } else {
                    write!(
                        html,
                        "<article><strong>{name}</strong><p>{value}</p></article>"
                    )?
                }
            }
            (
                if links {
                    "网页收藏"
                } else {
                    "离线词典"
                },
                if links {
                    include_str!("local/directory.js")
                } else if v["youdao"] == true {
                    include_str!("local/youdao.js")
                } else {
                    ""
                },
            )
        }
        "form-builder" if v["store-forms"] == true => return builder::store_forms(v, path, out),
        "form-builder" if v["oggi-form"] == true => return builder::native(v, path, out),
        "form-builder" if v["desktop"] == true => return builder::build(v, path, out),
        "form-builder" => {
            let program = field(v, "program")?;
            if program.trim().is_empty() {
                return Err("Program required".into());
            }
            write!(html, "<h2 id=\"program\">{}</h2><form>", xml(program))?;
            let mut seen = BTreeSet::new();
            for row in rows(path, &["flag", "label", "default"])? {
                if !row[0].starts_with('-')
                    || row[0].contains(char::is_whitespace)
                    || !seen.insert(row[0].clone())
                {
                    return Err("Expected distinct CLI flags".into());
                }
                write!(
                    html,
                    r#"<label>{} <input name="{}" value="{}"></label>"#,
                    xml(&row[1]),
                    xml(&row[0]),
                    xml(&row[2])
                )?;
            }
            html.push_str("</form><p>参数数组预览 · 空值省略，不执行程序</p><pre></pre>");
            (
                "命令表单",
                r#"const render=()=>{const argv=[$('#program').textContent];for(const el of document.querySelectorAll('form input'))if(el.value)argv.push(el.name,el.value);$('pre').textContent=JSON.stringify(argv,null,2)};$('form').oninput=render;$('form').onsubmit=e=>e.preventDefault();render()"#,
            )
        }
        "rolling-draw" => {
            let names = lines(path)?;
            html.push_str("<output>准备抽选</output><button id='pick'>开始</button> <button id='reset'>重置</button><ol></ol><select hidden>");
            for name in names {
                write!(html, "<option>{}</option>", xml(&name))?
            }
            html.push_str("</select>");
            ("滚动抽选", include_str!("local/draw.js"))
        }
        "random-player" => return player::render(path, out),
        "draw-overlay" => {
            let mut data = vec![];
            File::open(path)?
                .take(32 * 1024 * 1024 + 1)
                .read_to_end(&mut data)?;
            if data.len() > 32 * 1024 * 1024 {
                return Err("Image exceeds 32 MiB".into());
            }
            let format = if data.starts_with(b"\x89PNG\r\n\x1a\n") {
                "png"
            } else if data.starts_with(&[255, 216, 255]) {
                "jpeg"
            } else {
                return Err("Expected PNG or JPEG".into());
            };
            write!(
                html,
                r##"<div><input type="color" aria-label="颜色" value="#e43d30"><button id="undo">撤销</button> <button id="reset">重置</button> <button id="save">保存 PNG</button></div><canvas></canvas><img hidden src="data:image/{format};base64,{}">"##,
                base64(&data)
            )?;
            ("图片标绘", include_str!("local/markup.js"))
        }
        _ => return Err("Unknown utility".into()),
    };
    out.write_all(&page(title, &html, script))?;
    Ok(())
}
pub mod reports;

pub mod transfer;

pub mod formats;

pub mod extra;

pub mod imports;

pub mod quality;

mod ena;

pub mod runner;

pub mod relative;
