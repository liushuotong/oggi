// Cross-check a graph selection against the same PAF records without storing
// the optional columns. This is a consistency check, not a signed attestation.
use super::*;
use sha2::{Digest, Sha256};

#[derive(Default)]
pub(super) struct Records {
    hash: Sha256,
    count: usize,
}
impl Records {
    pub fn add(&mut self, line: usize, raw: &str) {
        self.hash.update((line as u64).to_be_bytes());
        self.hash.update(raw.as_bytes());
        self.hash.update(b"\n");
        self.count += 1;
    }
    fn digest(self) -> String {
        format!("{:x}", self.hash.finalize())
    }
}
#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Source {
    version: u8,
    records: usize,
    sha256: String,
    min_block: u64,
    min_identity: String,
    min_mapq: u64,
}
#[derive(Clone, Copy)]
pub(super) struct Filters(pub u64, pub f64, pub u64);
impl Filters {
    pub fn status(self, columns: u64, fraction: f64, mapq: u64) -> &'static str {
        if columns < self.0 {
            "short"
        } else if fraction < self.1 {
            "identity"
        } else if self.2 > 0 && mapq == 255 {
            "unknown_mapq"
        } else if mapq < self.2 {
            "mapq"
        } else {
            "kept"
        }
    }
    pub fn encode(self, records: Records) -> Result<Vec<u8>> {
        Ok(serde_json::to_vec_pretty(&Source {
            version: 1,
            records: records.count,
            sha256: records.digest(),
            min_block: self.0,
            min_identity: self.1.to_string(),
            min_mapq: self.2,
        })?)
    }
}
impl Source {
    pub fn read(raw: &str) -> Result<Self> {
        let src: Self = serde_json::from_str(raw)?;
        if src.version != 1
            || !(1..=100000).contains(&src.records)
            || src.sha256.len() != 64
            || !src
                .sha256
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
            || !(1..=u32::MAX as u64).contains(&src.min_block)
            || src.min_mapq > 254
            || !(0.0..=1.0).contains(&src.min_identity.parse::<f64>()?)
        {
            return Err("Invalid PAF source metadata".into());
        }
        Ok(src)
    }
    pub fn filters(&self) -> Result<Filters> {
        Ok(Filters(
            self.min_block,
            self.min_identity.parse()?,
            self.min_mapq,
        ))
    }
}
pub(super) fn check(
    source: Option<&Source>,
    records: Records,
    compatible: bool,
) -> Result<(String, Vec<u8>)> {
    let count = records.count;
    let current = records.digest();
    let (state, notice) = match source {
        None if compatible => (
            "legacy",
            "旧报告无摘要，仅核对行号、长度和前 12 列。标签来源和筛选阈值未核验。",
        ),
        None => return Err(
            "Legacy graph has no PAF digest. Rebuild it or explicitly use --allow-unverified-tags"
                .into(),
        ),
        Some(s) if s.records != count => return Err("Graph PAF record count mismatch".into()),
        Some(s) if s.sha256 == current => (
            "matched",
            "全部 PAF 数据行和筛选结果一致，含可选标签与未入选行。",
        ),
        Some(_) if compatible => (
            "changed",
            "PAF 摘要不同。前 12 列与筛选结果一致，可选标签未核验。",
        ),
        Some(_) => {
            return Err(
                "Graph report PAF digest does not match input including optional tags".into(),
            )
        }
    };
    let mut table = writer();
    table.write_record([
        "status",
        "records",
        "graph_sha256",
        "input_sha256",
        "min_block",
        "min_identity",
        "min_mapq",
    ])?;
    table.serialize((
        state,
        count,
        source.map(|s| &s.sha256),
        current,
        source.map(|s| s.min_block),
        source.map(|s| &s.min_identity),
        source.map(|s| s.min_mapq),
    ))?;
    let color = if state == "matched" {
        "#12655a"
    } else {
        "#993f17"
    };
    Ok((
        format!(
            r#"<p id="source-check" data-status="{state}" style="color:{color}">{notice} <a href="source-check.tsv" download>下载核对表</a></p>"#
        ),
        table.into_inner()?,
    ))
}
