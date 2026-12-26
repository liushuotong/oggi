// WGDI 0.75 block_correspondence. Keep source order in both output tables.
use super::*;

struct Row {
    data: csv::StringRecord,
    orders: Vec<u64>,
    status: &'static str,
    fraction: f64,
    fresh: Option<usize>,
}

fn orders(s: &str, n: usize, limit: Option<u64>) -> Result<Vec<u64>> {
    let mut used = BTreeSet::new();
    let mut result = Vec::new();
    for part in s.split('_') {
        let x = part.parse::<u64>()?;
        if x == 0 || limit.is_some_and(|l| x > l) || !used.insert(x) || result.len() >= n {
            return Err("Invalid or repeated block order".into());
        }
        result.push(x)
    }
    if result.len() != n {
        return Err("Block order count does not match length".into());
    }
    Ok(result)
}
pub(super) fn select(
    v: &Value,
    source: impl std::io::Read,
    a: &Lens,
    b: &Lens,
    plot: bool,
) -> Result<Vec<(String, Vec<u8>)>> {
    let get = |k: &str| v[k].as_f64().ok_or_else(|| format!("Missing {k}"));
    let min = v["corr-min"].as_u64().ok_or("Invalid minimum length")?;
    let p = get("corr-p")?;
    let tandem = get("tandem-max")?;
    let distance = v["tandem-distance"]
        .as_u64()
        .ok_or("Invalid tandem distance")?;
    let index = v["homo-index"].as_u64().ok_or("Invalid homology index")?;
    let (low, high, lo, hi, hit) = (
        get("homo-low")?,
        get("homo-high")?,
        get("ks-low")?,
        get("ks-high")?,
        get("ks-hit")?,
    );
    if !(1..=250000).contains(&min)
        || distance > 1_000_000_000
        || !(1..=5).contains(&index)
        || low < -1.
        || high > 1.
        || low > high
        || lo < -1.
        || lo > hi
        || [hit, p, tandem].iter().any(|x| !(0.0..=1.).contains(x))
    {
        return Err("Invalid correspondence settings".into());
    }
    let mut csv = csv::ReaderBuilder::new()
        .trim(csv::Trim::All)
        .from_reader(source);
    let h = csv.headers()?.clone();
    if h.iter().collect::<BTreeSet<_>>().len() != h.len() {
        return Err("Duplicate blockinfo header".into());
    }
    let col = |k: &str| {
        h.iter()
            .position(|s| s == k)
            .ok_or_else(|| format!("Missing blockinfo column {k}"))
    };
    let (id, x, y, len, pv, ks, ax, by, homo) = (
        col("id")?,
        col("chr1")?,
        col("chr2")?,
        col("length")?,
        col("pvalue")?,
        col("ks")?,
        col("block1")?,
        col("block2")?,
        col(&format!("homo{index}"))?,
    );
    let ratio = h.iter().position(|s| s == "tandem_ratio");
    let mut rows = Vec::new();
    let mut groups = BTreeMap::new();
    let (mut bytes, mut anchors) = (0, 0);
    for (i, r) in csv.records().enumerate() {
        let r = r?;
        bytes += r.as_slice().len();
        let n = r[len].parse::<usize>()?;
        if n == 0
            || n > 250000
            || i >= 250000
            || bytes > 128 << 20
            || r[id].is_empty()
            || r[x].is_empty()
            || r[y].is_empty()
        {
            return Err(format!("Invalid or oversized blockinfo at record {}", i + 1).into());
        }
        anchors += n;
        if anchors > 2_000_000 {
            return Err("Over two million blockinfo positions".into());
        }
        let (ca, cb) = (a.get(&r[x]), b.get(&r[y]));
        let positions = orders(&r[ax], n, ca.map(|s| s.1))?;
        let other = orders(&r[by], n, cb.map(|s| s.1))?;
        let vals = r[ks].strip_prefix('_').unwrap_or(&r[ks]);
        let (mut count, mut valid) = (0, 0);
        for k in vals.split('_') {
            let z = num(k)?;
            count += 1;
            if (lo..=hi).contains(&z) {
                valid += 1;
            }
        }
        if count != n {
            return Err("Ks count does not match block length".into());
        }
        let fraction = valid as f64 / n as f64;
        let prob = num(&r[pv])?;
        let tr = ratio.map(|j| num(&r[j])).transpose()?.unwrap_or(0.);
        let score = num(&r[homo])?;
        if !(0.0..=1.).contains(&prob) || !(0.0..=1.).contains(&tr) || !(-1.0..=1.).contains(&score)
        {
            return Err("Invalid blockinfo statistic".into());
        }
        let nearby = if v["exclude-tandem"] == true && r[x] == r[y] {
            let mut close = false;
            for (key, expected) in [
                ("start1", positions[0]),
                ("end1", positions[n - 1]),
                ("start2", other[0]),
                ("end2", other[n - 1]),
            ] {
                if num(&r[col(key)?])? != expected as f64 {
                    return Err("Inconsistent block endpoints".into());
                }
            }
            for k in [0, n - 1] {
                close |= positions[k].abs_diff(other[k]) <= distance;
            }
            close
        } else {
            false
        };
        let status = if ca.is_none() || cb.is_none() {
            "unknown_chromosome"
        } else if (n as u64) < min {
            "length"
        } else if prob > p {
            "pvalue"
        } else if tr > tandem {
            "tandem_ratio"
        } else if nearby {
            "tandem_distance"
        } else if fraction < hit {
            "ks_fraction"
        } else {
            groups
                .entry((r[x].to_owned(), r[y].to_owned()))
                .or_insert_with(Vec::new)
                .push(i);
            if (low..=high).contains(&score) {
                "candidate"
            } else {
                "homology"
            }
        };
        rows.push(Row {
            data: r,
            orders: positions,
            status,
            fraction,
            fresh: None,
        });
    }
    for indices in groups.values() {
        let lengths: Vec<_> = indices
            .iter()
            .map(|&i| rows[i].orders.len() as u64)
            .collect();
        let mut order: Vec<_> = (0..indices.len()).rev().collect();
        ranked::chains::partition_order(&mut order, &lengths, 2 * indices.len().ilog2());
        let mut covered = BTreeSet::new();
        for k in order.into_iter().rev() {
            let row = &mut rows[indices[k]];
            if row.status != "candidate" {
                continue;
            }
            let fresh = row
                .orders
                .iter()
                .filter(|&&z| !covered.contains(&z))
                .count();
            row.fresh = Some(fresh);
            if fresh * 2 >= row.orders.len() {
                covered.extend(row.orders.iter().copied());
                row.status = "selected"
            } else {
                row.status = "overlap"
            }
        }
    }
    let mut selected = csv::Writer::from_writer(Vec::new());
    selected.write_record(&h)?;
    let mut audit = writer();
    audit.write_record([
        "record",
        "id",
        "chr1",
        "chr2",
        "length",
        "ks_fraction",
        "new_positions",
        "new_fraction",
        "status",
    ])?;
    for (i, row) in rows.iter().enumerate() {
        let r = &row.data;
        if row.status == "selected" {
            selected.write_record(r)?;
        }
        audit.serialize((
            i + 1,
            &r[id],
            &r[x],
            &r[y],
            row.orders.len(),
            row.fraction,
            row.fresh,
            row.fresh.map(|x| x as f64 / row.orders.len() as f64),
            row.status,
        ))?;
    }
    let data = selected.into_inner()?;
    let mut files = vec![];
    if plot {
        for (name, content) in ks_files(v, data.as_slice(), a, b, true)? {
            files.push((format!("correspondence-{name}"), content));
        }
    }
    if v["ks-peaks"] == true {
        files.extend(peaks::report(v, data.as_slice())?);
    }
    files.push(("correspondence.csv".into(), data));
    files.push(("correspondence-audit.tsv".into(), audit.into_inner()?));
    Ok(files)
}
