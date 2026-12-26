// WGDI 0.75 alignment. A dot is an internal gap and an empty field is
// uncovered. Keep the reference GFF's row order for downstream windows.
use super::*;
struct Block<'a> {
    id: String,
    len: u64,
    points: Vec<(usize, &'a str)>,
}
pub(in crate::local::imports::wgdi) fn build(
    v: &Value,
    source: impl std::io::Read,
    (a, ga): (&Lens, &str),
    (b, gb): (&Lens, &str),
) -> Result<Vec<(String, Vec<u8>)>> {
    let first = genes(ga, a, false)?;
    let second = genes(gb, b, false)?;
    let ids: Vec<_> = ga
        .lines()
        .filter(|s| !s.starts_with('#') && !s.trim().is_empty())
        .map(|line| line.split('\t').nth(1).unwrap())
        .collect();
    if ids.len() > 250000 {
        return Err("At most 250000 reference genes".into());
    }
    let left: BTreeMap<_, _> = ids
        .iter()
        .enumerate()
        .map(|(i, id)| ((first[id].chr, first[id].order), i))
        .collect();
    let right: BTreeMap<_, _> = second
        .iter()
        .map(|(&id, g)| ((g.chr, g.order), id))
        .collect();
    let mut csv = csv::ReaderBuilder::new()
        .trim(csv::Trim::All)
        .from_reader(source);
    let h = csv.headers()?.clone();
    if h.iter().collect::<BTreeSet<_>>().len() != h.len() {
        return Err("Duplicate alignment headers".into());
    }
    let col = |s| crate::columns(&h, s);
    let mut x = col("chr1")?;
    let mut y = col("chr2")?;
    let mut u = col("block1")?;
    let mut w = col("block2")?;
    if v["reverse-blocks"] == true {
        std::mem::swap(&mut x, &mut y);
        std::mem::swap(&mut u, &mut w);
    }
    let (id, cl, len, ks) = (
        col("id")?,
        match field(v, "alignment-class")? {
            "chr1" => x,
            "chr2" => y,
            "block1" => u,
            "block2" => w,
            other => col(other)?,
        },
        col("length")?,
        col("ks")?,
    );
    let range = v["alignment-low"].as_f64().ok_or("Missing lower bound")?
        ..=v["alignment-high"].as_f64().ok_or("Missing upper bound")?;
    let mut groups: BTreeMap<String, Vec<Block<'_>>> = BTreeMap::new();
    let mut count = 0usize;
    let mut bytes = 0usize;
    let mut audit = writer();
    audit.write_record([
        "block",
        "class",
        "length",
        "valid",
        "outside_ks",
        "duplicate_reference",
        "status",
    ])?;
    let mut used = BTreeSet::new();
    for (i, item) in csv.records().enumerate() {
        let row = item?;
        bytes += row.as_slice().len();
        if i >= 250000 || bytes > 128 << 20 {
            return Err("Alignment block table exceeds limit".into());
        }
        if row[id].is_empty()
            || row[id].len() > 128
            || row[cl].is_empty()
            || row[cl].len() > 100
            || !used.insert(row[id].to_string())
        {
            return Err("Expected unique block IDs and nonempty classes".into());
        }
        let n = row[len].parse::<usize>()?;
        if n == 0 || n > 1000000 - count {
            return Err("Invalid alignment length or more than one million anchors".into());
        }
        count += n;
        if !a.contains_key(&row[x]) || !b.contains_key(&row[y]) {
            audit.serialize((&row[id], &row[cl], n, 0, 0, 0, "unknown_chromosome"))?;
            continue;
        }
        let arrays = [
            &row[u],
            &row[w],
            row[ks].strip_prefix('_').unwrap_or(&row[ks]),
        ];
        if arrays.iter().any(|s| s.split('_').count() != n) {
            return Err("Mismatched alignment arrays".into());
        }
        let mut points = vec![];
        let mut seen = BTreeSet::new();
        let mut outside = 0;
        let mut duplicate = 0;
        for ((i, j), k) in arrays[0]
            .split('_')
            .zip(arrays[1].split('_'))
            .zip(arrays[2].split('_'))
        {
            let (i, j) = (i.parse::<u64>()?, j.parse::<u64>()?);
            if !range.contains(&num(k)?) {
                outside += 1;
                continue;
            }
            if !seen.insert(i) {
                duplicate += 1;
                continue;
            }
            let idx = *left
                .get(&(&row[x], i))
                .ok_or("Missing reference gene order")?;
            let target = *right
                .get(&(&row[y], j))
                .ok_or("Missing target gene order")?;
            if !retention::present(target)? {
                return Err("Target ID conflicts with matrix gap marker".into());
            }
            points.push((idx, target));
        }
        audit.serialize((
            &row[id],
            &row[cl],
            n,
            points.len(),
            outside,
            duplicate,
            if points.is_empty() {
                "filtered"
            } else {
                "used"
            },
        ))?;
        groups.entry(row[cl].to_string()).or_default().push(Block {
            id: row[id].into(),
            len: n as u64,
            points,
        });
        if groups.len() > 12 || groups.len() * ids.len() > 2000000 {
            return Err("At most 12 classes and two million alignment cells".into());
        }
    }
    if groups.is_empty() {
        return Err("No alignment chromosomes in common".into());
    }
    let mut matrix = vec![vec![""; groups.len()]; ids.len()];
    let mut table = writer();
    table.write_record([
        "column",
        "class",
        "blocks",
        "mapped",
        "internal_gaps",
        "uncovered",
        "overwrites",
    ])?;
    let mut points = writer();
    points.write_record([
        "column",
        "class",
        "reference",
        "target",
        "block",
        "reference_chr",
        "reference_order",
        "target_chr",
        "target_order",
        "x",
        "y",
    ])?;
    let mut fig = svg("WGDI · Alignment by class", 1040, 880);
    let ax = Axis::draw(a, false, false, &mut fig)?;
    let bx = Axis::draw(b, true, false, &mut fig)?;
    let mut plotted = 0;
    for (j, (label, blocks)) in groups.iter().enumerate() {
        let mut order: Vec<_> = (0..blocks.len()).collect();
        let lengths: Vec<_> = blocks.iter().map(|r| r.len).collect();
        chains::partition_order(&mut order, &lengths, 2 * blocks.len().ilog2());
        let mut owners = vec![None; ids.len()];
        let mut spans: BTreeMap<&str, Vec<(u64, u64)>> = BTreeMap::new();
        let mut overwrites = 0;
        for k in order {
            let mut lo = u64::MAX;
            let mut hi = 0;
            for &(idx, target) in &blocks[k].points {
                let pos = first[ids[idx]].order;
                lo = lo.min(pos);
                hi = hi.max(pos);
                if owners[idx].replace(k).is_some() {
                    overwrites += 1;
                }
                matrix[idx][j] = target;
            }
            if let Some(&(idx, _)) = blocks[k].points.first() {
                spans.entry(first[ids[idx]].chr).or_default().push((lo, hi));
            }
        }
        let mut gaps = 0;
        for (chr, mut ranges) in spans {
            ranges.sort_unstable();
            let mut last = 0;
            for (start, end) in ranges {
                if end <= last {
                    continue;
                }
                for (_, idx) in left.range((chr, start.max(last + 1))..=(chr, end)) {
                    if matrix[*idx][j].is_empty() {
                        matrix[*idx][j] = ".";
                        gaps += 1;
                    }
                }
                last = end;
            }
        }
        let color = retention::COLORS[j];
        let mut mapped = 0;
        for (i, owner) in owners.iter().enumerate() {
            let Some(k) = owner else { continue };
            let id = ids[i];
            let target = matrix[i][j];
            let (g, t) = (&first[id], &second[target]);
            let (x, y) = (bx.coord(t.chr, t.order)?, ax.coord(g.chr, g.order)?);
            points.serialize((
                j + 1,
                label,
                id,
                target,
                &blocks[*k].id,
                g.chr,
                g.order,
                t.chr,
                t.order,
                x,
                y,
            ))?;
            write!(
                fig,
                r#"<circle cx="{:.3}" cy="{:.3}" r="2.6" fill="{color}" opacity=".72"><title>{} → {} · Sub_{}</title></circle>"#,
                100. + 720. * x,
                100. + 720. * y,
                xml(id),
                xml(target),
                j + 1
            )?;
            mapped += 1;
            plotted += 1;
            if fig.len() + points.get_ref().len() > 160 << 20 {
                return Err("Alignment plot exceeds limit".into());
            }
        }
        table.serialize((
            j + 1,
            label,
            blocks.len(),
            mapped,
            gaps,
            ids.len() - mapped - gaps,
            overwrites,
        ))?;
        write!(
            fig,
            r#"<text x="842" y="{}" fill="{color}">Sub_{} · {}<title>{}</title></text>"#,
            130 + 30 * j,
            j + 1,
            xml(&label.chars().take(12).collect::<String>()),
            xml(label)
        )?;
    }
    write!(
        fig,
        r#"<text x="100" y="850">{plotted} mapped pairs · B → · A ↓</text>"#
    )?;
    let mut data = csv::Writer::from_writer(Vec::new());
    for (id, row) in ids.iter().zip(matrix) {
        data.serialize((id, row))?;
        if data.get_ref().len() > 64 << 20 {
            return Err("Alignment exceeds 64 MiB".into());
        }
    }
    let bytes = data.into_inner()?;
    let mut files = retention::analyze(v, bytes.as_slice(), a, ga)?;
    files.extend([
        ("alignment.csv".into(), bytes),
        ("alignment.svg".into(), finish(fig)),
        ("alignment-points.tsv".into(), points.into_inner()?),
        ("alignment-classes.tsv".into(), table.into_inner()?),
        ("alignment-audit.tsv".into(), audit.into_inner()?),
    ]);
    Ok(files)
}
