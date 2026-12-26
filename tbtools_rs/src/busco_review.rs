use crate::Result;
use std::collections::BTreeMap;
use std::fmt::Write;

pub fn run(data: &str) -> Result<Vec<u8>> {
    let mut markers = BTreeMap::new();
    for line in data.lines().filter(|line| !line.starts_with('#')) {
        let mut fields = line.split('\t');
        let (Some(id), Some(status)) = (fields.next(), fields.next()) else {
            continue;
        };
        if id.trim().is_empty()
            || !matches!(status, "Complete" | "Duplicated" | "Fragmented" | "Missing")
        {
            continue;
        }
        if markers.insert(id, status).is_some_and(|old| old != status) {
            return Err(format!("Conflicting BUSCO status: {id}").into());
        }
    }
    if markers.is_empty() {
        return Err("Expected BUSCO report rows".into());
    }
    let mut counts = BTreeMap::new();
    for &status in markers.values() {
        *counts.entry(status).or_insert(0usize) += 1;
    }
    let mut output = String::from("status\tunique_markers\tfraction\n");
    for (status, n) in counts {
        let fraction = n as f64 / markers.len() as f64;
        // ReportCore uses Java Double.toString, including scientific notation below 0.001.
        let text = if fraction < 0.001 {
            let s = format!("{fraction:E}");
            let (m, e) = s.split_once('E').ok_or("Invalid fraction")?;
            format!("{m}{}E{e}", if m.contains('.') { "" } else { ".0" })
        } else {
            format!("{fraction:?}")
        };
        writeln!(output, "{status}\t{n}\t{text}")?;
    }
    Ok(output.into_bytes())
}
#[test]
fn repeated_status_counts_once() {
    assert_eq!(
        run("a\tMissing\na\tMissing\n").unwrap(),
        b"status\tunique_markers\tfraction\nMissing\t1\t1.0\n"
    );
    assert!(run("a\tMissing\na\tComplete").is_err());
}
