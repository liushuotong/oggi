// WGDI dotplot on existing tabular hits. The position files are WGDI GFF, not GFF3.
use super::*;
#[path = "bands.rs"]
mod bands;
#[path = "circos.rs"]
mod circle;
pub(in crate::local::imports) use bands::karyotype;
pub(in crate::local::imports) use circle::circos;
#[path = "chains.rs"]
pub(super) mod chains;
#[path = "info.rs"]
mod info;
#[path = "matrix.rs"]
pub(super) mod matrix;
#[path = "retention.rs"]
mod retention;
pub(in crate::local::imports) use retention::retention;
use std::io::{BufRead, BufReader};

pub(in crate::local::imports) fn source(
    v: &Value,
    path: &str,
    key: &str,
) -> Result<(Lens, String)> {
    let ranked = v["circos"] == true
        || v["make-alignment"] == true
        || ["hits", "alignment"]
            .iter()
            .any(|k| v[*k].as_str().is_some_and(|x| !x.is_empty()));
    if path.to_ascii_lowercase().ends_with(".zip") {
        let mut zip = zip::ZipArchive::new(File::open(path)?)?;
        if zip.len() != 2 || v[format!("entries-{key}")].as_u64() != Some(2) {
            return Err("Expected a two-file wgdi-export ZIP".into());
        }
        let mut budget = 128u64 << 20;
        let sizes = crate::local::archive_text(&mut zip, "genome.lens", &mut budget)?;
        let genes = crate::local::archive_text(&mut zip, "genes.gff", &mut budget)?;
        Ok((lens(&sizes)?, genes))
    } else {
        Ok((
            lens(&text(path)?)?,
            if ranked {
                text(field(v, &format!("gff-{key}"))?)?
            } else {
                String::new()
            },
        ))
    }
}
struct Gene<'a> {
    chr: &'a str,
    order: u64,
    forward: bool,
    pos: u64,
}
fn genes<'a>(gff: &'a str, sizes: &Lens, end: bool) -> Result<BTreeMap<&'a str, Gene<'a>>> {
    let mut map = BTreeMap::new();
    let mut ranks = BTreeSet::new();
    for line in gff
        .lines()
        .filter(|l| !l.trim().is_empty() && !l.starts_with('#'))
    {
        let f: Vec<_> = line.split('\t').collect();
        if f.len() < 6 || f[1].is_empty() || !matches!(f[4], "+" | "-") {
            return Err(
                "Expected WGDI GFF columns chromosome, ID, start, end, strand, order".into(),
            );
        }
        let &(length, count, _) = sizes.get(f[0]).ok_or("Unknown WGDI chromosome")?;
        let (start, stop, rank) = (
            f[2].parse::<u64>()?,
            f[3].parse::<u64>()?,
            f[5].parse::<u64>()?,
        );
        if start == 0
            || start > stop
            || stop > length
            || rank == 0
            || rank > count
            || !ranks.insert((f[0], rank))
            || map
                .insert(
                    f[1],
                    Gene {
                        chr: f[0],
                        order: rank,
                        forward: f[4] == "+",
                        pos: if end { stop } else { rank },
                    },
                )
                .is_some()
        {
            return Err("Invalid WGDI position, duplicate ID or order".into());
        }
    }
    if map.is_empty() {
        return Err("Empty WGDI GFF".into());
    }
    Ok(map)
}
fn axis(sizes: &Lens, end: bool) -> Lens {
    let mut result = sizes.clone();
    if end {
        for x in result.values_mut() {
            x.1 = x.0;
        }
    }
    result
}
struct Hit<'a> {
    row: usize,
    query: &'a str,
    target: &'a str,
    score: f64,
    e: f64,
    rank: usize,
}
pub(in crate::local::imports) fn ranked(
    v: &Value,
    path: &str,
    (a, ga): (&Lens, &str),
    (b, gb): (&Lens, &str),
    lengths: Vec<u8>,
    out: &mut impl Write,
) -> Result<()> {
    let end = match field(v, "position")? {
        "order" => false,
        "end" => true,
        _ => return Err("Invalid axis type".into()),
    };
    let min = v["score"].as_u64().ok_or("Invalid minimum score")? as f64;
    let limit = v["evalue"]
        .as_f64()
        .filter(|x| x.is_finite() && *x > 0.)
        .ok_or("Invalid E-value limit")?;
    let red = v["multiple"].as_u64().ok_or("Missing multiple")?;
    let keep = v["repeat-number"]
        .as_u64()
        .filter(|n| red > 0 && red <= *n && *n <= 100000)
        .ok_or("Invalid ranks")?;
    let by_chr = match v["comparison"].as_str().unwrap_or("genomes") {
        "genomes" => false,
        "chromosomes" if v["chain-blocks"] == true && red < keep => true,
        _ => return Err("Invalid comparison or chromosome grading limits".into()),
    };
    let first = genes(ga, a, end)?;
    let second = genes(gb, b, end)?;
    let mut pairs = BTreeSet::new();
    let mut groups: BTreeMap<&str, Vec<usize>> = BTreeMap::new();
    let mut hits = Vec::new();
    let mut counts = [0usize; 7];
    for (i, line) in BufReader::new(crate::input(path)?).lines().enumerate() {
        let line = line?;
        if line.trim().is_empty() || line.starts_with('#') {
            continue;
        }
        let f: Vec<_> = line.split('\t').collect();
        if f.len() != 12 || f[0].is_empty() || f[1].is_empty() {
            return Err(format!("Invalid 12-column hit at line {}", i + 1).into());
        }
        let (q, t) = if v["blast-reverse"] == true {
            (f[1], f[0])
        } else {
            (f[0], f[1])
        };
        let e = num(f[10])?;
        let score = num(f[11])?;
        if e < 0. || score < 0. {
            return Err("Negative E-value or bit score".into());
        }
        counts[0] += 1;
        if score < min || e >= limit {
            counts[1] += 1;
            continue;
        }
        if q == t {
            counts[2] += 1;
            continue;
        }
        let (Some((&query, _)), Some((&target, _))) =
            (first.get_key_value(q), second.get_key_value(t))
        else {
            counts[3] += 1;
            continue;
        };
        if !pairs.insert((query, target)) {
            counts[4] += 1;
            continue;
        }
        if hits.len() >= 2_000_000 {
            return Err("Over two million distinct eligible pairs".into());
        }
        groups.entry(query).or_default().push(hits.len());
        hits.push(Hit {
            row: i + 1,
            query,
            target,
            score,
            e,
            rank: 0,
        });
    }
    if hits.is_empty() {
        return Err("No eligible pairs. Check IDs, direction and filters".into());
    }
    for group in groups.values_mut() {
        group.sort_by(|&i, &j| hits[j].score.total_cmp(&hits[i].score));
        for (k, &i) in group.iter().take(keep as usize).enumerate() {
            hits[i].rank = k + 1;
        }
    }
    // WGDI iterates queries lexicographically, then by descending bit score.
    // The target ID uniquely determines chr2. Count within (chr1, target),
    // independently of the per-query rank limit used for the scatter plot.
    let mut chromosome_grades = BTreeMap::new();
    if by_chr {
        let mut seen = BTreeMap::new();
        for (query, group) in &groups {
            let chr = first[query].chr;
            for &i in group {
                let n = seen.entry((chr, hits[i].target)).or_insert(0u64);
                if *n <= keep {
                    let grade = if *n == 0 {
                        50
                    } else if *n <= red {
                        30
                    } else {
                        25
                    };
                    chromosome_grades.insert(i, (*n, grade));
                    if chromosome_grades.len() > 250000 {
                        return Err("Over 250000 chromosome anchors. Reduce repeats or split chromosome pairs".into());
                    }
                }
                *n += 1;
            }
        }
    }
    let mut fig = svg(
        if end {
            "WGDI · ranked hits by gene end"
        } else {
            "WGDI · ranked hits by gene order"
        },
        1030,
        880,
    );
    fig.push_str(r##"<text x="100" y="65">B →</text><text x="24" y="95">A ↓</text><rect x="100" y="100" width="720" height="720" fill="#f8fafc" stroke="#cbd5df"/>"##);
    let colors = ["#cc4141", "#315fbd", "#8b969e"];
    let names = ["red", "blue", "gray"];
    for (i, (lo, hi)) in [(1, red), (red + 1, red + 5), (red + 6, keep)]
        .iter()
        .enumerate()
    {
        if *lo > keep {
            continue;
        }
        let y = 150 + 32 * i;
        write!(
            fig,
            r#"<circle cx="850" cy="{y}" r="5" fill="{}"/><text x="863" y="{}">Rank {lo}–{}</text>"#,
            colors[i],
            y + 5,
            (*hi).min(keep)
        )?;
    }
    let aa = axis(a, end);
    let bb = axis(b, end);
    let y = Axis::draw(&aa, false, false, &mut fig)?;
    let x = Axis::draw(
        &bb,
        true,
        v["ancestor-top"].as_str().is_some_and(|s| !s.is_empty()),
        &mut fig,
    )?;
    let (overlay, segments) = bands::render(v, (&first, &y), (&second, &x))?;
    fig.push_str(&overlay);
    let mut points = writer();
    points.write_record([
        "record", "query", "target", "chr1", "pos1", "chr2", "pos2", "score", "evalue", "rank",
        "color", "x", "y",
    ])?;
    let mut anchors = Vec::new();
    let mut grading = writer();
    if by_chr {
        grading.write_record([
            "record", "chr1", "chr2", "query", "target", "cumcount", "grade", "plotted",
        ])?;
    }
    for (i, h) in hits.iter().enumerate() {
        let p = &first[h.query];
        let q = &second[h.target];
        if let Some(&(n, grade)) = chromosome_grades.get(&i) {
            if end {
                return Err("Chains require gene order".into());
            }
            grading.serialize((
                h.row,
                p.chr,
                q.chr,
                h.query,
                h.target,
                n,
                grade,
                h.rank != 0,
            ))?;
            anchors.push(chains::Anchor {
                hit: h,
                a: p,
                b: q,
                grade,
                x: x.coord(q.chr, q.pos)?,
                y: y.coord(p.chr, p.pos)?,
            });
        }
        if h.rank == 0 {
            counts[5] += 1;
            continue;
        }
        counts[6] += 1;
        if counts[6] > 250000 {
            return Err("Over 250000 plotted points. Reduce ranks or narrow the input".into());
        }
        let (u, w) = (x.coord(q.chr, q.pos)?, y.coord(p.chr, p.pos)?);
        let c = if h.rank <= red as usize {
            0
        } else if h.rank <= red as usize + 5 {
            1
        } else {
            2
        };
        if !by_chr && v["chain-blocks"] == true {
            if end {
                return Err("Chains require gene order".into());
            }
            anchors.push(chains::Anchor {
                hit: h,
                a: p,
                b: q,
                grade: if h.rank <= red as usize {
                    50
                } else if h.rank <= red as usize + 4 {
                    30
                } else {
                    25
                },
                x: u,
                y: w,
            });
        }
        points.serialize((
            h.row, h.query, h.target, p.chr, p.pos, q.chr, q.pos, h.score, h.e, h.rank, names[c],
            u, w,
        ))?;
        write!(
            fig,
            r#"<circle cx="{}" cy="{}" r="2.2" fill="{}" fill-opacity=".65"><title>{} → {} · rank {} · score {}</title></circle>"#,
            100. + 720. * u,
            100. + 720. * w,
            colors[c],
            xml(h.query),
            xml(h.target),
            h.rank,
            h.score
        )?;
    }
    let mut audit = writer();
    audit.write_record([
        "input",
        "score_or_evalue",
        "self",
        "unknown_id",
        "duplicate",
        "outside_rank",
        "plotted",
    ])?;
    audit.serialize(counts)?;
    let mut files = vec![
        ("lengths.tsv".into(), lengths),
        ("points.tsv".into(), points.into_inner()?),
        ("audit.tsv".into(), audit.into_inner()?),
        ("ranked.svg".into(), finish(fig)),
    ];
    if v["chain-blocks"] == true {
        let stats = if v["block-info"] == true {
            Some(info::Info::new(v, &groups, &hits)?)
        } else {
            None
        };
        files.extend(chains::report(v, anchors, &aa, &bb, &overlay, stats)?);
    }
    if by_chr {
        files.push(("chromosome-grades.tsv".into(), grading.into_inner()?));
    }
    if let Some(rows) = segments {
        files.push(("segments.tsv".into(), rows));
    }
    if v["make-alignment"] == true {
        let source = if v["correspondence"] == true {
            "correspondence.csv"
        } else {
            "blockinfo.csv"
        };
        let data = files
            .iter()
            .find(|(name, _)| name == source)
            .ok_or("Missing alignment blocks")?;
        let extra = matrix::build(v, data.1.as_slice(), (a, ga), (b, gb))?;
        files.extend(extra);
    }
    archive(files, out)
}
