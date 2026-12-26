// Audit only the routes recorded in GFA. No sequences or new paths are inferred.
use super::*;
type Files = Vec<(String, Vec<u8>)>;
type Edge<'a> = (usize, &'a str, usize, &'a str, &'a str);
type Key = (usize, bool, usize, bool, bool);
type Lookup<'a> = HashMap<Key, BTreeSet<&'a str>>;
type Step<'a> = (&'a str, bool, bool);

fn valid(s: &str) -> bool {
    !s.is_empty() && s.len() <= 256 && s.bytes().all(|x| x.is_ascii_graphic())
}
fn add<'a>(map: &mut Lookup<'a>, (a, x, b, y, j): Key, value: &'a str) {
    map.entry((a, x, b, y, j)).or_default().insert(value);
    map.entry((b, !y, a, !x, j)).or_default().insert(value);
}
fn parse_steps(s: &str, walk: bool, limit: usize) -> Result<Vec<Step<'_>>> {
    let mut rows = Vec::new();
    let mut rest = s;
    let mut jump = false;
    while !rest.is_empty() {
        if rows.len() >= limit {
            return Err("Over 100000 total path steps".into());
        }
        if walk {
            let forward = match rest.as_bytes()[0] {
                b'>' => true,
                b'<' => false,
                _ => return Err("Invalid walk orientation".into()),
            };
            rest = &rest[1..];
            let end = rest.find(['>', '<']).unwrap_or(rest.len());
            rows.push((&rest[..end], forward, false));
            rest = &rest[end..];
        } else {
            let end = rest
                .as_bytes()
                .windows(2)
                .position(|p| matches!(p[0], b'+' | b'-') && matches!(p[1], b',' | b';'))
                .map_or(rest.len(), |n| n + 1);
            let token = &rest[..end];
            if !token.ends_with(['+', '-']) {
                return Err("Missing path orientation".into());
            }
            rows.push((&token[..end - 1], token.ends_with('+'), jump));
            if end == rest.len() {
                break;
            }
            jump = rest.as_bytes()[end] == b';';
            rest = &rest[end + 1..];
            if rest.is_empty() {
                return Err("Trailing path separator".into());
            }
        }
    }
    if rows.is_empty() || rows.iter().any(|x| !valid(x.0)) {
        return Err("Empty or invalid path step".into());
    }
    Ok(rows)
}
fn check(
    values: Option<&BTreeSet<&str>>,
    claim: &str,
    jump: bool,
    walk: bool,
) -> Result<&'static str> {
    if claim.len() > 1024 {
        return Err("Oversized overlap".into());
    }
    let distance = if jump && claim != "*" && claim != "." {
        Some(
            claim
                .strip_suffix('J')
                .ok_or("Expected jump distance ending in J")?
                .parse::<i64>()?,
        )
    } else {
        None
    };
    if !jump && !cigar(claim) {
        return Err("Invalid overlap".into());
    }
    let Some(values) = values else {
        return Ok("missing");
    };
    if walk {
        return Ok(if values.contains("0M") {
            "ok"
        } else if values.contains("*") {
            "unknown"
        } else {
            "conflict"
        });
    }
    if claim == "*" {
        return Ok("present");
    }
    if jump {
        if let Some(n) = distance {
            if values.iter().any(|v| v.parse::<i64>() == Ok(n)) {
                return Ok("ok");
            }
        } else if values.contains("*") {
            return Ok("ok");
        }
    } else if values.contains(claim) {
        return Ok("ok");
    }
    Ok(if values.contains("*") {
        "unknown"
    } else {
        "conflict"
    })
}

pub(super) fn review(
    extra: &[(usize, &str)],
    ids: &HashMap<&str, usize>,
    edges: &[Edge<'_>],
    components: &[usize],
) -> Result<Files> {
    let mut lookup = Lookup::new();
    for &(a, x, b, y, c) in edges {
        add(&mut lookup, (a, x == "+", b, y == "+", false), c);
    }
    let mut jumps = writer();
    jumps.write_record([
        "line",
        "from",
        "from_orientation",
        "to",
        "to_orientation",
        "distance",
    ])?;
    for &(line, s) in extra.iter().filter(|x| x.1.starts_with("J\t")) {
        let f: Vec<_> = s.split('\t').take(6).collect();
        if f.len() != 6
            || !orientation(f[2])
            || !orientation(f[4])
            || !(f[5] == "*" || f[5].parse::<i64>().is_ok())
        {
            return Err(format!("Invalid jump at line {line}").into());
        }
        let a = *ids.get(f[1]).ok_or("Unknown jump source")?;
        let b = *ids.get(f[3]).ok_or("Unknown jump target")?;
        add(&mut lookup, (a, f[2] == "+", b, f[4] == "+", true), f[5]);
        jumps.serialize((line, f[1], f[2], f[3], f[4], f[5]))?;
    }
    let mut summary = writer();
    summary.write_record([
        "line",
        "type",
        "name_or_sample",
        "haplotype",
        "sequence_id",
        "start",
        "end",
        "steps",
        "links",
        "jumps",
        "missing",
        "conflict",
        "unknown",
    ])?;
    let mut table = writer();
    table.write_record([
        "line",
        "step",
        "segment",
        "orientation",
        "component",
        "incoming",
        "declared",
        "status",
    ])?;
    let mut routes = Vec::new();
    let mut names = BTreeSet::new();
    let mut left = 100000;
    for &(line, s) in extra {
        let f: Vec<_> = s.split('\t').take(7).collect();
        if f[0] == "J" && f.len() >= 6 {
            continue;
        }
        let walk = f[0] == "W";
        if f.len() < if walk { 7 } else { 4 } || !valid(f[1]) {
            return Err(format!("Incomplete path at line {line}").into());
        }
        let (hap, seq, start, end, list, overlaps) = if walk {
            f[2].parse::<u64>()?;
            let coord = |s: &str| {
                if s == "*" {
                    Ok(None)
                } else {
                    s.parse::<u64>().map(Some)
                }
            };
            if !valid(f[3]) || matches!((coord(f[4])?,coord(f[5])?),(Some(a),Some(b)) if a>b) {
                return Err("Invalid walk coordinates".into());
            }
            (f[2], f[3], f[4], f[5], f[6], "*")
        } else {
            if f[1].starts_with(['*', '=']) || ids.contains_key(f[1]) || !names.insert(f[1]) {
                return Err("Invalid or duplicate path name".into());
            }
            ("", "", "", "", f[2], f[3])
        };
        let steps = parse_steps(list, walk, left)?;
        left -= steps.len();
        let mut claims = overlaps.split(',');
        let mut prev = None;
        let mut stats = [0usize; 5];
        let mut display = Vec::new();
        for (k, (id, forward, jump)) in steps.iter().copied().enumerate() {
            let &node = ids
                .get(id)
                .ok_or_else(|| format!("Unknown segment at line {line}, step {}", k + 1))?;
            let orient = if forward { "+" } else { "-" };
            let (kind, claim, status) = if let Some((p, dir)) = prev {
                let claim = if overlaps == "*" {
                    "*"
                } else {
                    claims
                        .next()
                        .filter(|x| *x != "*")
                        .ok_or("Missing path overlap")?
                };
                let status = check(
                    lookup.get(&(p, dir, node, forward, jump)),
                    claim,
                    jump,
                    walk,
                )?;
                stats[usize::from(jump)] += 1;
                match status {
                    "missing" => stats[2] += 1,
                    "conflict" => stats[3] += 1,
                    "unknown" => stats[4] += 1,
                    _ => {}
                }
                (if jump { "J" } else { "L" }, claim, status)
            } else {
                ("", "", "start")
            };
            table.serialize((
                line,
                k + 1,
                id,
                orient,
                components[node],
                kind,
                claim,
                status,
            ))?;
            display.push((node, id, orient, components[node], kind, claim, status));
            prev = Some((node, forward));
        }
        if overlaps != "*" && claims.next().is_some() {
            return Err("Too many path overlaps".into());
        }
        summary.serialize((line, f[0], f[1], hap, seq, start, end, steps.len(), stats))?;
        routes.push((line, f[0], f[1], hap, seq, start, end, stats, display));
    }
    let data = serde_json::to_string(&routes)?.replace('<', "\\u003c");
    let page = include_str!("paths.html").replacen("__ROUTES__", &data, 1);
    Ok(vec![
        ("paths.tsv".into(), summary.into_inner()?),
        ("steps.tsv".into(), table.into_inner()?),
        ("jumps.tsv".into(), jumps.into_inner()?),
        ("paths.html".into(), page.into_bytes()),
    ])
}
