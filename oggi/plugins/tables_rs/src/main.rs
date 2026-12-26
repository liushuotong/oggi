mod analysis;
mod charts;
mod files;
mod local;
mod memberships;
mod polya;
mod r_runtime;
mod records;
mod suite;
mod tree;
mod visual;
// The Python host owns argument parsing and atomic publication. Write data only to stdout.
use aho_corasick::{AhoCorasickBuilder, MatchKind};
use calamine::{open_workbook, Data, Reader, Xlsx};
use csv::{ReaderBuilder, StringRecord, WriterBuilder};
use flate2::read::MultiGzDecoder;
use std::{
    collections::{HashMap, HashSet},
    error::Error,
    fs::File,
    io::{self, BufRead, BufReader, BufWriter, Read, Write},
    path::Path,
};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
fn input(path: &str) -> Result<Box<dyn Read>> {
    let f = File::open(path)?;
    if Path::new(path)
        .extension()
        .is_some_and(|s| s.eq_ignore_ascii_case("gz"))
    {
        Ok(Box::new(MultiGzDecoder::new(f)))
    } else {
        Ok(Box::new(f))
    }
}
fn tsv(path: &str) -> Result<csv::Reader<Box<dyn Read>>> {
    Ok(ReaderBuilder::new()
        .delimiter(b'\t')
        .from_reader(input(path)?))
}
fn columns(header: &StringRecord, key: &str) -> Result<usize> {
    let mut names = HashSet::new();
    if header
        .iter()
        .any(|x| x.trim().is_empty() || !names.insert(x))
    {
        return Err("Expected unique nonempty column names".into());
    }
    header
        .iter()
        .position(|x| x == key)
        .ok_or_else(|| format!("Missing key column: {key}").into())
}
fn checked_key(row: &StringRecord, i: usize) -> Result<&str> {
    if row[i].trim().is_empty() {
        return Err("Empty table key".into());
    }
    Ok(&row[i])
}
fn join(left: &str, right: &str, key: &str, out: impl Write) -> Result<()> {
    let mut r = tsv(right)?;
    let rh = r.headers()?.clone();
    let ri = columns(&rh, key)?;
    let extra: Vec<_> = rh
        .iter()
        .enumerate()
        .filter_map(|(i, x)| (i != ri).then_some(x))
        .collect();
    let mut lookup = HashMap::new();
    for row in r.records() {
        let row = row?;
        let id = checked_key(&row, ri)?;
        if lookup.contains_key(id) {
            return Err(format!("Duplicate right-table key: {id}").into());
        }
        lookup.insert(id.to_owned(), row);
    }
    let mut l = tsv(left)?;
    let lh = l.headers()?;
    let li = columns(lh, key)?;
    if lh.iter().any(|x| extra.contains(&x)) {
        return Err("Rename overlapping non-key columns".into());
    }
    let mut writer = WriterBuilder::new().delimiter(b'\t').from_writer(out);
    writer.write_record(lh.iter().chain(extra.iter().copied()))?;
    for row in l.records() {
        let row = row?;
        let found = lookup.get(checked_key(&row, li)?);
        writer.write_record(
            row.iter().chain(
                (0..rh.len())
                    .filter(|&i| i != ri)
                    .map(|i| found.map_or("", |r| &r[i])),
            ),
        )?;
    }
    writer.flush()?;
    Ok(())
}

fn batch(source: &str, rules: &str, preview: bool, mut out: impl Write) -> Result<()> {
    let mut table = tsv(rules)?;
    if table.headers()?.iter().ne(["from", "to"]) {
        return Err("Rules must have TSV header: from\\tto".into());
    }
    let mut patterns = Vec::new();
    let mut values = Vec::new();
    let mut seen = HashSet::new();
    for row in table.records() {
        let row = row?;
        if row[0].is_empty() || row[0].contains(['\r', '\n']) || !seen.insert(row[0].to_owned()) {
            return Err("Expected unique, nonempty, single-line patterns".into());
        }
        patterns.push(row[0].to_owned());
        values.push(row[1].to_owned());
    }
    if patterns.is_empty() {
        return Err("No replacement rules".into());
    }
    let ac = AhoCorasickBuilder::new()
        .match_kind(MatchKind::LeftmostFirst)
        .build(&patterns)?;
    let mut counts = vec![0u64; patterns.len()];
    let mut reader = BufReader::new(input(source)?);
    let mut line = String::new();
    loop {
        line.clear();
        if reader.read_line(&mut line)? == 0 {
            break;
        }
        let mut at = 0;
        for m in ac.find_iter(&line) {
            let i = m.pattern().as_usize();
            counts[i] += 1;
            if !preview {
                out.write_all(&line.as_bytes()[at..m.start()])?;
                out.write_all(values[i].as_bytes())?;
            }
            at = m.end();
        }
        if !preview {
            out.write_all(&line.as_bytes()[at..])?
        }
    }
    if preview {
        let mut w = WriterBuilder::new().delimiter(b'\t').from_writer(out);
        w.write_record(["from", "to", "matches"])?;
        for ((p, v), c) in patterns.iter().zip(&values).zip(counts) {
            w.write_record([p, v, &c.to_string()])?
        }
        w.flush()?;
    }
    Ok(())
}

fn cell(d: &Data) -> Result<String> {
    Ok(match d {
        Data::Empty => String::new(),
        Data::DateTime(dt) if dt.is_duration() => dt.to_string(),
        Data::DateTime(dt) => {
            let v = dt.as_datetime().ok_or("Invalid date")?;
            if v.time() == Default::default() {
                v.date().to_string()
            } else {
                format!("{}T{}", v.date(), v.time())
            }
        }
        Data::Error(e) => return Err(format!("Excel cell error: {e}").into()),
        _ => d.to_string(),
    })
}
fn excel(path: &str, name: &str, out: impl Write) -> Result<()> {
    let mut book: Xlsx<_> = open_workbook(path)?;
    let names = book.sheet_names();
    let sheet = if name.is_empty() {
        names.first().ok_or("Empty workbook")?
    } else {
        name
    };
    if !names.iter().any(|x| x == sheet) {
        return Err(format!("Unknown sheet: {sheet}. Available: {names:?}").into());
    }
    let data = book.worksheet_range(sheet)?;
    let formulas = book.worksheet_formula(sheet)?;
    for (r, c, _) in formulas.used_cells() {
        let (top, left) = formulas.start().unwrap_or_default();
        let pos = (top + r as u32, left + c as u32);
        if matches!(data.get_value(pos), None | Some(Data::Empty))
            || matches!(data.get_value(pos),Some(Data::String(s)) if s.is_empty())
        {
            return Err(format!(
                "Missing cached formula value at row {}, column {}. Recalculate and save first.",
                pos.0 + 1,
                pos.1 + 1
            )
            .into());
        }
    }
    let (top, left) = data.start().ok_or("Empty worksheet")?;
    let mut w = WriterBuilder::new().delimiter(b'\t').from_writer(out);
    let mut row = vec![String::new(); left as usize + data.width()];
    for _ in 0..top {
        w.write_record(&row)?
    }
    for cells in data.rows() {
        for (dst, d) in row[left as usize..].iter_mut().zip(cells) {
            *dst = cell(d)?
        }
        w.write_record(&row)?;
    }
    w.flush()?;
    Ok(())
}
fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let mut out = BufWriter::new(io::stdout().lock());
    match args.as_slice() {
        [op, path, word] if op == "dictionary-search" => local::lookup(path, word, &mut out)?,
        [op] if op == "screen-overlay" => out.write_all(include_bytes!("local/screen.html"))?,
        [op, json] => suite::run(op, json, &mut out)?,
        [op, l, r, key] if op == "table-join" => join(l, r, key, &mut out)?,
        [op, path, rules, mode]
            if op == "batch-sub" && (mode == "replace" || mode == "preview") =>
        {
            batch(path, rules, mode == "preview", &mut out)?
        }
        [op, path, sheet] if op == "excel-to-tab" => excel(path, sheet, &mut out)?,
        _ => return Err("Use oggi table-join, batch-sub or excel-to-tab".into()),
    }
    out.flush()?;
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("{e}");
        std::process::exit(1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn join_uses_exact_column_names() {
        let header = StringRecord::from(vec!["sample", "ID", "id"]);
        assert_eq!(columns(&header, "ID").unwrap(), 1);
        assert_eq!(columns(&header, "id").unwrap(), 2);
        assert!(columns(&header, "Id").is_err());
    }

    #[test]
    fn join_rejects_ambiguous_headers_even_outside_the_key() {
        for names in [vec!["id", "a", "a"], vec!["id", " ", "b"]] {
            assert!(columns(&StringRecord::from(names), "id").is_err());
        }
    }

    #[test]
    fn join_preserves_key_whitespace_but_rejects_blank_values() {
        let row = StringRecord::from(vec![" 01 ", " \t"]);
        assert_eq!(checked_key(&row, 0).unwrap(), " 01 ");
        assert!(checked_key(&row, 1).is_err());
    }
}
