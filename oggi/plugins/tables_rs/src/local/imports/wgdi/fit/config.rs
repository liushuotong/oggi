use super::*;
pub(super) struct Settings {
    pub options: Value,
    pub size: (f64, f64),
    pub font: f64,
    pub ignored: Vec<String>,
}
fn pair(val: &str) -> Result<(f64, f64)> {
    let (a, b) = val
        .split_once(',')
        .ok_or("Expected two comma-separated numbers")?;
    Ok((a.trim().parse()?, b.trim().parse()?))
}
impl Settings {
    pub fn load(v: &Value, path: &str) -> Result<Self> {
        let mut data = String::new();
        File::open(path)?.take(65537).read_to_string(&mut data)?;
        if data.len() > 65536 {
            return Err("PeaksFit config exceeds 64 KiB".into());
        }
        let mut section = false;
        let mut active = false;
        let mut keys = BTreeSet::new();
        let mut settings = Self {
            options: v.clone(),
            size: (10., 6.18),
            font: 9.,
            ignored: Vec::new(),
        };
        for raw in data.trim_start_matches('\u{feff}').lines() {
            let line = raw.trim();
            if line.is_empty() || line.starts_with(['#', ';']) {
                continue;
            }
            if line.starts_with('[') && line.ends_with(']') {
                active = line.eq_ignore_ascii_case("[peaksfit]");
                if active && section {
                    return Err("Duplicate peaksfit section".into());
                }
                section |= active;
                continue;
            }
            if !active {
                continue;
            }
            let (key, val) = line.split_once('=').ok_or("Invalid peaksfit setting")?;
            let key = key.trim().to_ascii_lowercase();
            let val = val.trim();
            if !keys.insert(key.clone()) {
                return Err("Duplicate peaksfit setting".into());
            }
            match key.as_str() {
                "mode" => settings.options["fit-series"] = val.into(),
                "bins_number" => settings.options["fit-bins"] = val.parse::<u64>()?.into(),
                "area" => {
                    let (a, b) = pair(val)?;
                    if !a.is_finite() || !b.is_finite() {
                        return Err("Invalid area".into());
                    }
                    settings.options["peak-start"] = a.into();
                    settings.options["peak-end"] = b.into();
                }
                // The upstream sample includes ks_area and shadow, but PeaksFit
                // derives the actual interval from area. Report unused keys.
                "histogram_only" => {
                    let only = match val.to_ascii_lowercase().as_str() {
                        "true" | "yes" | "1" => true,
                        "false" | "no" | "0" => false,
                        _ => return Err("Invalid histogram_only flag".into()),
                    };
                    if only != (v["peak-fit"] == "histogram") {
                        return Err("histogram_only conflicts with --peak-fit".into());
                    }
                }
                "figsize" => settings.size = pair(val)?,
                "fontsize" => settings.font = val.parse()?,
                "blockinfo" | "savefig" | "ks_area" | "shadow" => settings.ignored.push(key),
                _ => return Err(format!("Unsupported peaksfit setting: {key}").into()),
            }
        }
        if !section
            || keys
                .iter()
                .all(|k| matches!(k.as_str(), "blockinfo" | "savefig" | "ks_area" | "shadow"))
        {
            return Err("Missing [peaksfit] settings".into());
        }
        if !(2.0..=40.).contains(&settings.size.0)
            || !(2.0..=40.).contains(&settings.size.1)
            || !(6.0..=12.).contains(&settings.font)
        {
            return Err("Use figsize 2–40 inches and fontsize 6–12 pt".into());
        }
        Ok(settings)
    }
    pub fn chart(&self, svg: String) -> String {
        svg.replacen(
            r#"width="960" height="590""#,
            &format!(r#"width="{}in" height="{}in""#, self.size.0, self.size.1),
            1,
        )
        .replacen(
            r#"font-size="13""#,
            &format!(r#"font-size="{}""#, self.font * 96. / 72.),
            1,
        )
    }
}
