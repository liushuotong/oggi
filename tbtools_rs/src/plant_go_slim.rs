use crate::{kegg_ko_counts::counts, Result};
use std::collections::HashMap;
use std::fmt::Write;

pub fn run(data: &str) -> Result<Vec<u8>> {
    let mut labels = HashMap::new();
    for row in include_str!("goslim_plant.tsv").lines().skip(1) {
        let (iri, label) = row.split_once('\t').ok_or("Invalid plant slim")?;
        let (_, id) = iri.rsplit_once("GO_").ok_or("Invalid GO IRI")?;
        labels.insert(id.trim_end_matches('>'), label.trim_matches('"'));
    }
    let mut output = String::from("GO\tunique_ids\tdirect_slim_label\n");
    for (code, ids) in counts(data, "GO:", 7)? {
        let label = labels.get(&code[3..]).unwrap_or(&"not_in_slim");
        writeln!(output, "{code}\t{}\t{label}", ids.len())?;
    }
    Ok(output.into_bytes())
}
#[test]
fn unknown_term() {
    assert!(run("x\tGO:9999999").unwrap().ends_with(b"not_in_slim\n"));
}
