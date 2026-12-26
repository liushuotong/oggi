use super::{archive, field, tsv, BTreeSet, Result, Value, Write};
use serde_json::json;

pub(super) fn build(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let program = field(v, "program")?.trim();
    if program.is_empty() || program.contains(char::is_control) {
        return Err("Expected a program name".into());
    }
    let mut r = tsv(path)?;
    let h = r.headers()?.clone();
    let [flag, label, default] = ["flag", "label", "default"].map(|key| crate::columns(&h, key));
    let (flag, label, default) = (flag?, label?, default?);
    let mut seen = BTreeSet::new();
    let mut fields = Vec::new();
    for row in r.records() {
        let row = row?;
        let get = |name: &str| {
            h.iter()
                .position(|col| col == name)
                .map(|idx| row[idx].trim())
                .unwrap_or("")
        };
        let (key, title, value) = (row[flag].trim(), row[label].trim(), &row[default]);
        let kind = match get("type") {
            "" => "text",
            k @ ("text" | "file" | "folder" | "save" | "switch" | "choice" | "integer") => k,
            _ => return Err("Unknown field type".into()),
        };
        let required = match get("required") {
            "" | "false" => false,
            "true" => true,
            _ => return Err("required must be true or false".into()),
        };
        if title.is_empty()
            || row.iter().any(|x| x.contains(char::is_control))
            || (!key.is_empty()
                && (!key.starts_with('-')
                    || key.contains(char::is_whitespace)
                    || !seen.insert(key.to_owned())))
        {
            return Err("Use unique flags or blank positional fields, visible labels and single-line values".into());
        }
        let options: Vec<_> = get("options").split('|').map(str::trim).collect();
        match kind {
            "switch" if key.is_empty() || required || !matches!(value, "" | "false" | "true") => {
                return Err("Switch needs a flag and optional true/false default".into())
            }
            "choice"
                if options.len() < 2
                    || options.contains(&"")
                    || options.iter().collect::<BTreeSet<_>>().len() != options.len()
                    || (!value.is_empty() && !options.contains(&value)) =>
            {
                return Err(
                    "Expected distinct choices separated by | and a matching default".into(),
                )
            }
            "integer" if !value.is_empty() && value.parse::<i64>().is_err() => {
                return Err("Invalid integer default".into())
            }
            _ => (),
        }
        fields.push(json!({"flag":key,"label":title,"default":value,"type":kind,"required":required,"options":options}));
    }
    if fields.is_empty() {
        return Err("Empty form".into());
    }
    let spec = json!({"program":program,"fields":fields});
    archive(vec![("form.json".into(),serde_json::to_vec_pretty(&spec)?),
        ("launch.py".into(),include_bytes!("launcher.py").to_vec()),
        ("README.txt".into(),"Python 3.10+ with Tk 8.6: python3 -I launch.py\n仅运行自己生成或已审查的包。选择可信的本机程序和工作目录，核对完整参数再确认。所选程序以当前用户权限运行。关闭窗口不会终止已启动的程序。\n".as_bytes().to_vec())],out)
}

// Native forms carry data only. The application supplies and rechecks the tool schema.
pub(super) fn native(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let mut r = tsv(path)?;
    let h = r.headers()?.clone();
    let form = if let Some(steps) = v["form-steps"].as_array() {
        if !(2..=32).contains(&steps.len()) {
            return Err("Expected 2–32 workflow steps".into());
        }
        let column = crate::columns(&h, "step")?;
        let mut forms = Vec::new();
        let mut group = Vec::new();
        for row in r.records() {
            let row = row?;
            let step = row[column].parse::<usize>()?;
            if step == forms.len() + 2 && !group.is_empty() {
                forms.push(form_value(&steps[forms.len()], &h, group.drain(..))?);
            }
            if step != forms.len() + 1
                || step > steps.len()
                || group.len()
                    >= steps[step - 1]["form-schema"]
                        .as_array()
                        .ok_or("Missing schema")?
                        .len()
            {
                return Err("Expected contiguous, ordered workflow steps starting at 1".into());
            }
            group.push(Ok(row));
        }
        if forms.len() + 1 != steps.len() || group.is_empty() {
            return Err("Missing workflow steps".into());
        }
        forms.push(form_value(&steps[forms.len()], &h, group.drain(..))?);
        if v["link-files"] == true {
            linked_workflow(forms)?
        } else {
            let mut outputs = BTreeSet::new();
            let mut previous = None;
            for form in &forms {
                let fields = form["fields"].as_array().ok_or("Missing fields")?;
                let value = |name: &str| {
                    fields
                        .iter()
                        .find(|f| f["key"] == name)
                        .and_then(|f| f["value"].as_str())
                        .filter(|s| !s.trim().is_empty())
                        .ok_or("Each workflow step needs --input and --output")
                };
                let input = value("input")?;
                let output = value("output")?;
                if previous.is_none() {
                    outputs.insert(input);
                }
                if previous.is_some_and(|p| p != input)
                    || output == input
                    || !outputs.insert(output)
                {
                    return Err(
                        "Use unique outputs and connect each input to the preceding output".into(),
                    );
                }
                previous = Some(output);
            }
            json!({"format":"oggi-workflow-form","version":1,"steps":forms})
        }
    } else {
        form_value(v, &h, r.records())?
    };
    let data = serde_json::to_vec_pretty(&form)?;
    if data.len() > 262144 {
        return Err("OGGI form exceeds 256 KiB".into());
    }
    out.write_all(&data)?;
    Ok(())
}

fn form_value(
    v: &Value,
    h: &csv::StringRecord,
    rows: impl Iterator<Item = csv::Result<csv::StringRecord>>,
) -> Result<Value> {
    let schema = v["form-schema"]
        .as_array()
        .ok_or("Missing OGGI field schema")?;
    let [flag, label, default] = ["flag", "label", "default"].map(|k| crate::columns(h, k));
    let (flag, label, default) = (flag?, label?, default?);
    let mut entries = Vec::new();
    let mut seen = BTreeSet::new();
    for row in rows {
        let row = row?;
        let key = row[flag]
            .trim()
            .strip_prefix("--")
            .ok_or("Use --long-name for OGGI fields")?;
        let spec = schema
            .iter()
            .find(|x| x["key"] == key)
            .ok_or_else(|| format!("Unknown OGGI field: {key}"))?;
        let title = row[label].trim();
        let raw = &row[default];
        if !seen.insert(key.to_owned())
            || title.is_empty()
            || title.len() > 160
            || raw.len() > 4096
            || row.iter().any(|s| s.contains(char::is_control))
        {
            return Err("Duplicate field or invalid label or default".into());
        }
        let kind = field(spec, "kind")?;
        let choices = spec["choices"].as_array().ok_or("Invalid choices")?;
        if !choices.is_empty() && !choices.iter().any(|c| c == raw) {
            return Err(format!("Invalid choice for --{key}").into());
        }
        let value = match kind {
            "bool" => match raw {
                "true" => json!(true),
                "false" | "" => json!(false),
                _ => return Err("Use true or false for a switch".into()),
            },
            "int" if !raw.is_empty() => {
                let i = raw.parse::<i64>()?;
                if i.unsigned_abs() > 9007199254740991 {
                    return Err("Integer exceeds safe desktop range".into());
                }
                json!(i)
            }
            "float" if !raw.is_empty() => {
                let f = raw.parse::<f64>()?;
                if !f.is_finite() {
                    return Err("Expected finite number".into());
                }
                json!(f)
            }
            "int" | "float" | "file" | "text" => json!(raw),
            _ => return Err("Unsupported field type".into()),
        };
        entries.push(json!({"key":key,"label":title,"kind":kind,"value":value}));
    }
    if entries.is_empty() {
        return Err("Empty OGGI form".into());
    }
    // User-supplied fields override store presets. Keep all defaults visible.
    for spec in schema {
        let key = field(spec, "key")?;
        if !seen.contains(key) && !v["preset"][key].is_null() {
            entries.push(
                json!({"key":key,"label":spec["zh"],"kind":spec["kind"],"value":v["preset"][key]}),
            );
        }
    }
    let mut form =
        json!({"format":"oggi-form","version":1,"tool":field(v,"program")?,"fields":entries});
    if !v["origin"].is_null() {
        form["origin"] = v["origin"].clone();
    }
    Ok(form)
}

// Only file fields define dependencies. The desktop recomputes them using
// the installed schema rather than trusting a graph supplied by a JSON file.
fn linked_workflow(forms: Vec<Value>) -> Result<Value> {
    let mut outputs = std::collections::BTreeMap::new();
    let mut graph = vec![Vec::new(); forms.len()];
    for (index, form) in forms.iter().enumerate() {
        let fields = form["fields"].as_array().ok_or("Missing fields")?;
        for key in ["input", "output"] {
            let path = fields
                .iter()
                .find(|f| f["key"] == key)
                .and_then(|f| f["value"].as_str())
                .filter(|s| !s.trim().is_empty())
                .ok_or("Every step needs input and output paths")?;
            if key == "output" && outputs.insert(path, index).is_some() {
                return Err("Duplicate workflow output".into());
            }
        }
    }
    for (index, form) in forms.iter().enumerate() {
        for f in form["fields"].as_array().ok_or("Missing fields")? {
            if f["kind"] != "file" || f["key"] == "output" {
                continue;
            }
            if let Some(&source) = f["value"].as_str().and_then(|s| outputs.get(s)) {
                if source >= index {
                    return Err("A file must be produced before it is used".into());
                }
                graph[index].push(source);
                graph[source].push(index);
            }
        }
    }
    let mut visited = BTreeSet::new();
    let mut pending = vec![0];
    while let Some(i) = pending.pop() {
        if visited.insert(i) {
            pending.extend(graph[i].iter().copied());
        }
    }
    if visited.len() != forms.len() {
        return Err("Each step must connect to the same workflow via file paths".into());
    }
    Ok(json!({"format":"oggi-workflow-form","version":2,"routing":"file-paths","steps":forms}))
}

// Only the installed catalog supplies commands, file names and field definitions.
pub(super) fn store_forms(v: &Value, path: &str, out: &mut impl Write) -> Result<()> {
    let file = std::path::Path::new(field(v, "scratch")?).join("forms.json");
    let catalog: Value = serde_json::from_reader(std::fs::File::open(file)?)?;
    let rows = catalog["rows"].as_array().ok_or("Missing store rows")?;
    let mut input = String::new();
    use std::io::Read;
    crate::input(path)?.take(65537).read_to_string(&mut input)?;
    if input.len() > 65536 {
        return Err("Store selection exceeds 64 KiB".into());
    }
    let input = input.trim_start_matches('\u{feff}').trim();
    let all = input == "all";
    let mut selection = BTreeSet::new();
    if !all {
        for line in input.lines().map(str::trim).filter(|s| !s.is_empty()) {
            let id = line
                .strip_prefix('#')
                .ok_or("Use all or one #row per line")?;
            if !id.bytes().all(|b| b.is_ascii_digit()) || !selection.insert(id.parse::<u64>()?) {
                return Err("Invalid or duplicate store row".into());
            }
        }
        if selection.is_empty() {
            return Err("Empty store selection".into());
        }
    }
    let single = v["oggi-form"] == true;
    if single && (all || selection.len() != 1) {
        return Err("A single JSON form requires exactly one #row".into());
    }
    let mut index = super::writer();
    index.write_record(["原行", "编号", "插件", "范围", "命令", "参数表", "表单"])?;
    let mut files = Vec::new();
    let header = csv::StringRecord::from(vec!["flag", "label", "default"]);
    for row in rows {
        let id = row["row"].as_u64().ok_or("Missing row number")?;
        if !all && !selection.remove(&id) {
            continue;
        }
        let code = field(row, "code")?;
        let cmd = field(row, "command")?;
        let (mut table, mut form) = (String::new(), String::new());
        if cmd.is_empty() {
            if !all {
                return Err(format!("Unavailable store row #{id}").into());
            }
        } else {
            if !code
                .bytes()
                .chain(cmd.bytes())
                .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
            {
                return Err("Unsafe store identifier".into());
            }
            let stem = format!("{id:03}-{code}-{cmd}");
            table = format!("tsv/{stem}.tsv");
            form = format!("json/{stem}.json");
            let schema = &catalog["schemas"][cmd];
            let spec = json!({"program":cmd,"form-schema":schema,"origin":{"row":id,"code":code},"preset":row["preset"]});
            let mut tsv = super::writer();
            tsv.write_record(&header)?;
            let mut values = Vec::new();
            for f in schema.as_array().ok_or("Missing installed form schema")? {
                let key = field(f, "key")?;
                let val = row["preset"].get(key).unwrap_or(&f["default"]);
                let raw = match val {
                    Value::Null => String::new(),
                    Value::String(s) => s.clone(),
                    _ => val.to_string(),
                };
                let record = csv::StringRecord::from(vec![
                    format!("--{key}"),
                    field(f, "zh")?.to_owned(),
                    raw,
                ]);
                tsv.write_record(&record)?;
                values.push(Ok(record));
            }
            let data = serde_json::to_vec_pretty(&form_value(&spec, &header, values.into_iter())?)?;
            if data.len() > 262144 {
                return Err("OGGI form exceeds 256 KiB".into());
            }
            if single {
                out.write_all(&data)?;
                return Ok(());
            }
            files.push((table.clone(), tsv.into_inner()?));
            files.push((form.clone(), data));
        }
        index.write_record([
            &id.to_string(),
            code,
            field(row, "name")?,
            field(row, "scope")?,
            cmd,
            &table,
            &form,
        ])?;
    }
    if let Some(id) = selection.first() {
        return Err(format!("Unknown store row #{id}").into());
    }
    files.push(("forms.tsv".into(), index.into_inner()?));
    archive(files, out)
}
