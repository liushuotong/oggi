// Read structural metadata only. Gap records are not local alignment edges.
use super::*;
type Link<'a> = (&'a str, &'a str, &'a str, &'a str, &'a str);
fn valid(name: &str) -> bool {
    !name.is_empty() && name.len() <= 256 && name.bytes().all(|b| b.is_ascii_graphic())
}
fn oriented(s: &str) -> Result<(&str, &str)> {
    let (name, sign) = s
        .split_at_checked(s.len().saturating_sub(1))
        .ok_or("Invalid reference")?;
    if !valid(name) || !orientation(sign) {
        return Err("Expected oriented GFA2 reference".into());
    }
    Ok((name, sign))
}
fn position(s: &str, len: Option<u64>) -> Result<u64> {
    let p = s.strip_suffix('$').unwrap_or(s).parse::<u64>()?;
    if len.is_some_and(|n| p > n || (p == n) != s.ends_with('$')) {
        return Err("GFA2 position or terminal marker disagrees with length".into());
    }
    Ok(p)
}
fn interval(a: &str, b: &str, len: Option<u64>) -> Result<()> {
    if position(a, len)? > position(b, len)? {
        return Err("Reversed GFA2 interval".into());
    }
    Ok(())
}
fn alignment(s: &str) -> bool {
    s.len() <= 1024
        && (s == "*"
            || (cigar(s)
                && s.bytes()
                    .all(|c| c.is_ascii_digit() || b"MDIP".contains(&c)))
            || s.split(',').all(|v| v.parse::<i64>().is_ok()))
}
pub(super) fn read<'a>(
    data: &'a str,
    ids: &mut HashMap<&'a str, usize>,
    nodes: &mut Vec<(&'a str, Option<u64>)>,
    links: &mut Vec<Link<'a>>,
    review: bool,
) -> Result<Files> {
    if !data.is_ascii() {
        return Err("Expected ASCII GFA2".into());
    }
    let mut names = BTreeSet::new();
    let mut pending = Vec::new();
    let mut lengths = Vec::new();
    for (i, line) in data.lines().enumerate() {
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let f: Vec<_> = line.split('\t').take(1025).collect();
        let min = match f[0] {
            "H" => 1,
            "S" => 4,
            "E" => 9,
            "F" => 8,
            "G" => 6,
            "O" | "U" => 3,
            _ => return Err(format!("Unsupported GFA2 record at line {}", i + 1).into()),
        };
        if f.len() < min || f.len() > 1024 {
            return Err(format!("Invalid GFA2 field count at line {}", i + 1).into());
        }
        if f[0] == "H" {
            if f[1..]
                .iter()
                .any(|s| s.starts_with("VN:") && *s != "VN:Z:2.0")
            {
                return Err("Mixed GFA versions".into());
            }
            continue;
        }
        if !valid(f[1]) || (f[0] != "F" && f[1] != "*" && !names.insert(f[1])) {
            return Err(format!("Invalid or duplicate GFA2 ID at line {}", i + 1).into());
        }
        if f[0] == "S" {
            if nodes.len() >= 5000
                || f[1] == "*"
                || f[3].is_empty()
                || !f[3].bytes().all(|c| c.is_ascii_graphic())
            {
                return Err("Invalid or oversized GFA2 segment list".into());
            }
            let n = f[2].parse::<u32>()? as u64;
            ids.insert(f[1], nodes.len());
            nodes.push((f[1], Some(n)));
            lengths.push(if f[3] == "*" { n } else { f[3].len() as u64 });
        } else {
            if pending.len() >= 50000 || line.len() > 65536 {
                return Err("Too many or oversized GFA2 records".into());
            }
            pending.push((i + 1, line));
        }
    }
    let mut table = writer();
    table.write_record(["line", "type", "id", "first", "second", "details", "status"])?;
    let mut rows = Vec::new();
    let mut members = 0;
    let lookup = |s: &str| ids.get(s).copied().ok_or("Unknown GFA2 segment");
    for (line, raw) in pending {
        let f: Vec<_> = raw.split('\t').take(9).collect();
        let mut state = "ok";
        let (first, second, detail, u, v) = match f[0] {
            "E" | "G" => {
                let (a, x) = oriented(f[2])?;
                let (b, y) = oriented(f[3])?;
                let (i, j) = (lookup(a)?, lookup(b)?);
                if f[0] == "E" {
                    if links.len() >= 10000 || !alignment(f[8]) {
                        return Err("Invalid alignment or too many GFA2 edges".into());
                    }
                    interval(f[4], f[5], Some(lengths[i]))?;
                    interval(f[6], f[7], Some(lengths[j]))?;
                    links.push((a, x, b, y, f[8]));
                    (f[2], f[3], f[4..9].join(" "), Some(i), Some(j))
                } else {
                    f[4].parse::<i64>()?;
                    if f[5] != "*" {
                        f[5].parse::<i64>()?;
                    }
                    (f[2], f[3], f[4..6].join(" "), Some(i), Some(j))
                }
            }
            "F" => {
                let i = lookup(f[1])?;
                oriented(f[2])?;
                interval(f[3], f[4], Some(lengths[i]))?;
                interval(f[5], f[6], None)?;
                if !alignment(f[7]) {
                    return Err("Invalid GFA2 fragment alignment".into());
                }
                (f[1], f[2], f[3..8].join(" "), Some(i), None)
            }
            _ => {
                if !review {
                    state = "not_checked";
                }
                for word in f[2].split(' ') {
                    members += 1;
                    if members > 200000 {
                        return Err("Too many GFA2 group members".into());
                    }
                    let id = if f[0] == "O" { oriented(word)?.0 } else { word };
                    if !valid(id) {
                        return Err("Invalid GFA2 group member".into());
                    }
                    if review && !names.contains(id) {
                        state = "missing_reference";
                    }
                }
                ("", "", f[2].to_owned(), None, None)
            }
        };
        let id = if f[0] == "F" { "" } else { f[1] };
        table.serialize((line, f[0], id, first, second, &detail, state))?;
        rows.push((line, f[0], id, first, second, detail, state, u, v));
        if table.get_ref().len() > 32 << 20 {
            return Err("GFA2 detail report exceeds 32 MiB".into());
        }
    }
    let data = serde_json::to_string(&rows)?.replace('<', "\\u003c");
    let html = include_str!("version2.html").replacen("__ROWS__", &data, 1);
    Ok(vec![
        ("gfa2.tsv".into(), table.into_inner()?),
        ("gfa2.html".into(), html.into_bytes()),
    ])
}
