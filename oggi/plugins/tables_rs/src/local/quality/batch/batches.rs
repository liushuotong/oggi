// Compare independent batches, preserving source IDs even for masked or unreadable rows.
use super::*;
pub(super) fn export(
    split: usize,
    ledger: &[Value],
    data: &[Value],
    prior: &[recheck::Prior],
    cutoff: u8,
    files: &mut Files,
) -> Result<()> {
    let mut ids = writer();
    ids.write_record([
        "sample",
        "batch",
        "source_sample",
        "old_status",
        "new_status",
    ])?;
    let mut table = writer();
    table.write_record([
        "batch",
        "old_cutoff",
        "cutoff",
        "samples",
        "unreadable",
        "review",
        "positions",
        "passing",
        "passing_percent",
    ])?;
    let mut metrics = data.iter();
    let mut html = String::from(
        r#"<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>批次对照</title>
<style>body{margin:5vh auto;padding:0 5%;max-width:940px;font:16px/1.7 system-ui;color:#193442;background:#f4f8fa}a{color:#075e65}article{background:white;border-radius:16px;padding:1.25em;margin:1em 0}meter{display:block;width:100%;height:28px}h2{margin:0;font-size:19px}strong{float:right;color:#066a61}nav{display:flex;gap:1em;flex-wrap:wrap}</style>
<nav><a href="index.html">返回总览</a><a href="batches.tsv">批次统计</a><a href="sources.tsv">编号对照</a><a href="changes.html">复核变化</a></nav><h1>批次对照</h1><p>A 为主报告，B 为第二份报告。按位置统计达标率，不可读样本只计入文件数。同名样本分别保留。</p>"#,
    );
    for (batch, lo, hi) in [("A", 0, split), ("B", split, ledger.len())] {
        let (mut missing, mut review, mut positions, mut passing) = (0, 0, 0u64, 0u64);
        for i in lo..hi {
            let id = ledger[i][0].as_str().ok_or("Missing ID")?;
            let state = ledger[i][2].as_str().ok_or("Missing status")?;
            ids.serialize((
                id,
                batch,
                format!("S{:04}", i - lo + 1),
                &prior[i].state,
                state,
            ))?;
            if state == "unreadable" {
                missing += 1;
                continue;
            }
            if state == "review" {
                review += 1
            }
            let r = metrics
                .next()
                .filter(|r| r[0] == id)
                .ok_or("Missing batch metrics")?;
            positions += r[2].as_u64().ok_or("Missing positions")?;
            passing += r[6].as_u64().ok_or("Missing count")?;
        }
        if positions == 0 {
            return Err("Empty quality batch".into());
        }
        let rate = 100.0 * passing as f64 / positions as f64;
        let old = prior[lo].cutoff;
        let total = hi - lo;
        table.serialize((
            batch,
            old,
            cutoff,
            total,
            missing,
            review,
            positions,
            passing,
            format!("{rate:.6}"),
        ))?;
        html.push_str(&format!(r#"<article><strong>{rate:.2}%</strong><h2>批次 {batch} · Q{old} → Q{cutoff}</h2><meter min="0" max="{positions}" value="{passing}"></meter>达标 {passing} / {positions} 个位置<br>共 {total} 份样本 · {missing} 份不可读 · {review} 份待复核</article>"#));
    }
    html.push_str("</html>");
    files.push(("batches.html".into(), html.into_bytes()));
    files.push(("batches.tsv".into(), table.into_inner()?));
    files.push(("sources.tsv".into(), ids.into_inner()?));
    Ok(())
}
