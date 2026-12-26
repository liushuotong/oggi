// Descriptive values for a single unmodified chain. Constants follow the
// Biopython 1.89 IUPACData and Bjellqvist IsoelectricPoint conventions.
pub(super) const HEADER: [&str; 9] = [
    "monoisotopic_mass_Da",
    "acidic_DE",
    "basic_KR",
    "aromatic_fraction",
    "theoretical_pI",
    "net_charge_pH7",
    "epsilon280_reduced_M-1_cm-1",
    "epsilon280_paired_M-1_cm-1",
    "aliphatic_index",
];

pub(super) fn values(seq: &[u8], counts: &[usize; 20]) -> [String; 9] {
    let n = seq.len() as f64;
    let count = |aa| counts[super::PROTEIN.iter().position(|&c| c == aa).unwrap()];
    let freq = |aa| count(aa) as f64 / n;
    let weights = [
        89.047678, 121.019749, 133.037508, 147.053158, 165.078979, 75.032028, 155.069477,
        131.094629, 146.105528, 131.094629, 149.051049, 132.053492, 115.063329, 146.069142,
        174.111676, 105.042593, 119.058243, 117.078979, 204.089878, 181.073893,
    ];
    let mass = counts
        .iter()
        .zip(weights)
        .map(|(&k, w)| k as f64 * w)
        .sum::<f64>()
        - (n - 1.) * 18.010565;
    let nt = match seq[0] {
        b'A' => 7.59,
        b'M' => 7.,
        b'S' => 6.93,
        b'P' => 8.36,
        b'T' => 6.82,
        b'V' => 7.44,
        b'E' => 7.7,
        _ => 7.5,
    };
    let ct = match seq[seq.len() - 1] {
        b'D' => 4.55,
        b'E' => 4.75,
        _ => 3.55,
    };
    let positive = [
        (1, nt),
        (count(b'K'), 10.),
        (count(b'R'), 12.),
        (count(b'H'), 5.98),
    ];
    let negative = [
        (1, ct),
        (count(b'D'), 4.05),
        (count(b'E'), 4.45),
        (count(b'C'), 9.),
        (count(b'Y'), 10.),
    ];
    let charge = |ph: f64| {
        let pos = positive
            .iter()
            .map(|&(k, pk)| k as f64 / (1. + 10f64.powf(ph - pk)))
            .sum::<f64>();
        let neg = negative
            .iter()
            .map(|&(k, pk)| k as f64 / (1. + 10f64.powf(pk - ph)))
            .sum::<f64>();
        pos - neg
    };
    let (mut low, mut high) = (0., 14.);
    let pi = if charge(low) < 0. || charge(high) > 0. {
        "NA".to_owned()
    } else {
        for _ in 0..40 {
            let mid = (low + high) / 2.;
            if charge(mid) > 0. {
                low = mid;
            } else {
                high = mid;
            }
        }
        format!("{:.6}", (low + high) / 2.)
    };
    let epsilon = 5500 * count(b'W') + 1490 * count(b'Y');
    let aromatic = freq(b'F') + freq(b'W') + freq(b'Y');
    let aliphatic = 100. * (freq(b'A') + 2.9 * freq(b'V') + 3.9 * (freq(b'I') + freq(b'L')));
    [
        format!("{mass:.6}"),
        (count(b'D') + count(b'E')).to_string(),
        (count(b'K') + count(b'R')).to_string(),
        format!("{aromatic:.8}"),
        pi,
        format!("{:.8}", charge(7.)),
        epsilon.to_string(),
        (epsilon + 125 * (count(b'C') / 2)).to_string(),
        format!("{aliphatic:.6}"),
    ]
}
