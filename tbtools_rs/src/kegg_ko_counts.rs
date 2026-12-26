use crate::Result;
use std::collections::{BTreeMap, HashSet};
use std::fmt::Write;

pub(crate) fn counts<'a>(
    data: &'a str,
    prefix: &str,
    digits: usize,
) -> Result<BTreeMap<&'a str, HashSet<&'a str>>> {
    let mut counts: BTreeMap<_, HashSet<_>> = BTreeMap::new();
    for line in data.lines().filter(|s| !s.starts_with('#')) {
        let Some((id, rest)) = line.split_once('\t') else {
            continue;
        };
        if id.trim().is_empty() {
            continue;
        }
        for (start, _) in rest.match_indices(prefix) {
            let end = start + prefix.len() + digits;
            let Some(code) = rest.get(start..end) else {
                continue;
            };
            let word = |c: char| c.is_alphanumeric() || c == '_';
            if code[prefix.len()..].bytes().all(|b| b.is_ascii_digit())
                && !rest[..start].chars().next_back().is_some_and(word)
                && !rest[end..].chars().next().is_some_and(word)
            {
                counts.entry(code).or_default().insert(id);
            }
        }
    }
    if counts.is_empty() {
        return Err("No recognized annotations".into());
    }
    Ok(counts)
}

pub fn run(data: &str) -> Result<Vec<u8>> {
    let mut output = String::from("KO\tunique_ids\n");
    for (code, ids) in counts(data, "K", 5)? {
        writeln!(output, "{code}\t{}", ids.len())?;
    }
    Ok(output.into_bytes())
}
#[test]
fn boundaries() {
    assert!(run("x\t_K00001 K000011 notK00001").is_err());
    assert_eq!(
        run("a\tK00001 K00001\na\tK00001").unwrap(),
        b"KO\tunique_ids\nK00001\t1\n"
    );
}
