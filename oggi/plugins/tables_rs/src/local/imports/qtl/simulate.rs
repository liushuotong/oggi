// Conditional confidence bounds, with independent deterministic streams per
// observed depth. Reusing frequency pools follows QTLseqr simulateConfInt.
use super::*;
use rand::{rngs::StdRng, Rng, SeedableRng};
use rand_distr::{Binomial, Distribution};

fn integer(v: &Value, key: &str, min: u64, max: u64) -> Result<u64> {
    v[key]
        .as_u64()
        .filter(|x| (min..=max).contains(x))
        .ok_or_else(|| format!("Invalid simulation option: {key}").into())
}
struct Pool {
    draws: Vec<u32>,
    trials: u64,
}
impl Pool {
    fn sample(size: u64, factor: u64, n: usize, rng: &mut StdRng) -> Result<Self> {
        // F2 has the same distribution as two independent fair draws per
        // observation. RIL has one. Store integer numerators exactly.
        let trials = size * factor;
        let law = Binomial::new(trials, 0.5)?;
        let draws = (0..n).map(|_| law.sample(rng) as u32).collect();
        Ok(Self { draws, trials })
    }
    fn fraction(&self, depth: u64, rng: &mut StdRng) -> Result<f64> {
        let p = self.draws[rng.gen_range(0..self.draws.len())] as f64 / self.trials as f64;
        Ok(Binomial::new(depth, p)?.sample(rng) as f64 / depth as f64)
    }
}

// R type 7. The percentile level is integral, so compute the order-statistic
// indices as integers before interpolation.
fn quantile(data: &mut [f64], level: u64) -> f64 {
    let rank = (data.len() - 1) * (100 - level as usize);
    let (index, rem) = (rank / 200, rank % 200);
    let (_, low, rest) = data.select_nth_unstable_by(index, f64::total_cmp);
    if rem == 0 {
        return *low;
    }
    let high = rest.iter().copied().fold(f64::INFINITY, f64::min);
    *low + (high - *low) * rem as f64 / 200.
}
pub(super) fn apply(
    v: &Value,
    groups: &mut Groups,
    depths: &[(u64, u64)],
    label: &str,
    files: &mut Vec<(String, Vec<u8>)>,
) -> Result<()> {
    let pop = field(v, "population")?;
    let factor = match pop {
        "F2" => 2,
        "RIL" => 1,
        _ => return Err("Unknown population".into()),
    };
    let sizes = field(v, "bulk-sizes")?
        .split(',')
        .map(str::parse::<u64>)
        .collect::<std::result::Result<Vec<_>, _>>()?;
    if !(1..=2).contains(&sizes.len()) || sizes.iter().any(|x| !(1..=1_000_000).contains(x)) {
        return Err("Invalid group sizes".into());
    }
    let high = sizes[0];
    let low = *sizes.last().unwrap();
    let seed = integer(v, "seed", 0, u32::MAX as u64)?;
    let level = integer(v, "interval", 1, 100)?;
    let reps = integer(v, "replications", 100, 1_000_000)? as usize;
    let filter = v["min-index"]
        .as_f64()
        .filter(|p| (0.0..=1.).contains(p))
        .ok_or("Invalid minimum index")?;
    let unique: BTreeSet<_> = depths.iter().map(|x| x.1).collect();
    if unique.len().saturating_mul(reps) > 50_000_000 {
        return Err("Over 50 million simulations across distinct depths".into());
    }
    let mut source = StdRng::seed_from_u64(seed << 32);
    let a = Pool::sample(high, factor, reps * 10, &mut source)?;
    let b = Pool::sample(low, factor, reps * 10, &mut source)?;
    let mut bounds = BTreeMap::new();
    let mut table = writer();
    table.write_record([
        "tricubeDP",
        "replications",
        "retained",
        "lower_quantile",
        label,
    ])?;
    let mut samples = Vec::with_capacity(reps);
    for depth in unique {
        if !(1..=1_000_000).contains(&depth) {
            return Err("Invalid fitted depth".into());
        }
        let mut rng = StdRng::seed_from_u64((seed << 32) | depth);
        samples.clear();
        for _ in 0..reps {
            let x = a.fraction(depth, &mut rng)?;
            let y = b.fraction(depth, &mut rng)?;
            if x >= filter || y >= filter {
                samples.push(x - y);
            }
        }
        if samples.is_empty() {
            return Err(format!("No retained simulations at depth {depth}").into());
        }
        let q = quantile(&mut samples, level);
        bounds.insert(depth, q.abs());
        table.serialize((depth, reps, samples.len(), q, q.abs()))?;
    }
    let mut replay = writer();
    replay.write_record([
        "CHROM",
        "POS",
        "tricubeDeltaSNP",
        "minDP",
        "tricubeDP",
        label,
    ])?;
    let mut pairs = depths.iter();
    for (name, rows) in groups {
        for row in rows {
            let &(raw, depth) = pairs.next().ok_or("Missing depth")?;
            row.high = bounds[&depth];
            row.pass = row.delta.abs() > row.high;
            replay.serialize((name, row.pos, row.delta, raw, depth, row.high))?;
        }
    }
    if pairs.next().is_some() {
        return Err("Unused depths".into());
    }
    let mut settings = writer();
    settings.write_record([
        "population",
        "size_high",
        "size_low",
        "replications",
        "min_index",
        "level",
        "seed",
        "pool_per_group",
        "rng",
    ])?;
    settings.serialize((
        pop,
        high,
        low,
        reps,
        filter,
        level,
        seed,
        reps * 10,
        "StdRng rand 0.8",
    ))?;
    files.push(("bounds.tsv".into(), table.into_inner()?));
    files.push(("simulation.tsv".into(), settings.into_inner()?));
    files.push(("replay.tsv".into(), replay.into_inner()?));
    Ok(())
}
