use super::Span;
use crate::Result;
use std::{collections::BTreeMap, io::Write};

pub(super) fn run(spans: Vec<Span>, out: &mut impl Write) -> Result<()> {
    let mut sizes = BTreeMap::<String, usize>::new();
    let mut rows = Vec::with_capacity(spans.len());
    for s in spans {
        if s.chrom.eq_ignore_ascii_case("all")
            || !s
                .chrom
                .chars()
                .all(|c| c.is_alphanumeric() || "._-".contains(c))
            || s.end as u64 > 9_007_199_254_740_991
        {
            return Err(
                "IGV requires a simple chromosome name other than All and safe integer coordinates"
                    .into(),
            );
        }
        let size = sizes.entry(s.chrom.clone()).or_default();
        *size = (*size).max(s.end);
        rows.push(serde_json::json!([s.chrom, s.start, s.end, s.id, s.strand]));
    }
    // Only inert JSON is substituted. Do not interpolate user labels into scripts or markup.
    let data = serde_json::json!({"sizes":sizes,"rows":rows})
        .to_string()
        .replace('<', "\\u003c")
        .replace('>', "\\u003e")
        .replace('&', "\\u0026");
    let (before, after) = include_str!("../local/igv.html")
        .split_once("@LIBRARY@")
        .unwrap();
    out.write_all(before.replace("@DATA@", &data).as_bytes())?;
    out.write_all(include_bytes!("../local/igv-3.8.10.min.js"))?;
    out.write_all(after.as_bytes())?;
    Ok(())
}
