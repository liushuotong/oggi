use super::*;
pub(super) fn render(path: &str, out: &mut impl Write) -> Result<()> {
    let source = text(path)?;
    let mut input = source.lines().map(str::trim).filter(|s| !s.is_empty());
    let mut html = String::new();
    let template = include_str!("page.html").to_owned();
    let title = {
        let name = input.next().ok_or("Empty title")?;
        write!(html, "<h2>{}</h2>", xml(name))?;
        "随机播放"
    };
    html.push_str(r#"<article><label>选择本地音频<input id="files" type="file" accept="audio/*" multiple></label><small>文件只在本机播放。每轮随机播放全部曲目。</small><output>尚未选择</output><audio controls></audio><button id="next" disabled>随机下一首</button> <button id="back" disabled>上一首</button></article>"#);
    let script = include_str!("music.js");
    out.write_all(
        template
            .replace("@SCRIPT@", script)
            .replace("@TITLE@", title)
            .replace("@BODY@", &html)
            .as_bytes(),
    )?;
    Ok(())
}
