// Project existing InterProScan protein-matches XML onto the same fields
// validated by the JSON importer. Keep only one record and no sequence text.
use super::*;
use quick_xml::{events::Event, name::ResolveResult, NsReader};
use serde_json::json;
const BAD: &str = "Invalid or unsupported InterProScan XML structure";
pub(super) fn accepts(path: &str) -> bool {
    let p = path.to_ascii_lowercase();
    p.ends_with(".xml") || p.ends_with(".xml.gz")
}
fn add(target: &mut Value, k: &str, v: Value) -> Result<()> {
    if !target[k].is_null() {
        return Err(BAD.into());
    }
    target[k] = v;
    Ok(())
}
fn push(target: &mut Value, k: &str, v: Value) -> Result<()> {
    target[k].as_array_mut().ok_or(BAD)?.push(v);
    Ok(())
}
fn annotated(a: &BTreeMap<String, String>) -> Result<Value> {
    let mut value = json!({"accession":a.get("ac").ok_or(BAD)?});
    for (k, dest) in [("desc", "description"), ("name", "name"), ("type", "type")] {
        if let Some(v) = a.get(k) {
            value[dest] = json!(v)
        }
    }
    Ok(value)
}
fn interval(a: &BTreeMap<String, String>) -> Result<Value> {
    let n = |k: &str| a.get(k).and_then(|v| v.parse::<u64>().ok()).ok_or(BAD);
    Ok(json!({"start":n("start")?,"end":n("end")?}))
}
#[derive(Copy, Clone, PartialEq)]
enum Node {
    Root,
    Protein,
    Sequence,
    Matches,
    Match,
    Signature,
    Locations,
    Location,
    Fragments,
    Leaf,
    Skip,
}

pub(super) fn read(xml: &str, mut record: impl FnMut(&Value) -> Result<()>) -> Result<()> {
    use Node::*;
    let mut reader = NsReader::from_str(xml);
    reader.config_mut().expand_empty_elements = true;
    let mut stack = Vec::new();
    let mut namespace = None;
    let mut roots = 0;
    let mut nodes = 0;
    let (mut protein, mut hit, mut loc) = (Value::Null, Value::Null, Value::Null);
    let mut length = 0u64;
    loop {
        let (ns, event) = reader.read_resolved_event()?;
        let parent = stack.last().copied();
        match event {
            Event::Start(tag) => {
                nodes += 1;
                if nodes > 500000 || stack.len() >= 48 {
                    return Err("Excessive InterProScan XML structure".into());
                }
                let uri = match ns {
                    ResolveResult::Unbound => &[][..],
                    ResolveResult::Bound(ref n) => n.as_ref(),
                    _ => return Err(BAD.into()),
                };
                if let Some(ref expected) = namespace {
                    if uri != expected {
                        return Err(BAD.into());
                    }
                } else {
                    if !matches!(
                        uri,
                        b"" | b"https://ftp.ebi.ac.uk/pub/software/unix/iprscan/5/schemas"
                            | b"http://www.ebi.ac.uk/interpro/resources/schemas/interproscan5"
                            | b"http://ftp.ebi.ac.uk/pub/software/unix/iprscan/5/schemas"
                    ) {
                        return Err(BAD.into());
                    }
                    namespace = Some(uri.to_vec());
                }
                let mut attrs = BTreeMap::new();
                for a in tag.attributes() {
                    let a = a?;
                    let key = std::str::from_utf8(a.key.as_ref())?;
                    if attrs.len() >= 64 {
                        return Err(BAD.into());
                    }
                    attrs.insert(
                        key.to_string(),
                        a.decode_and_unescape_value(reader.decoder())?.into_owned(),
                    );
                }
                let local = tag.local_name();
                let name = std::str::from_utf8(local.as_ref())?;
                let node = match (parent, name) {
                    (None, "protein-matches") if roots == 0 => {
                        roots += 1;
                        Root
                    }
                    (Some(Root), "protein") => {
                        protein = json!({"xref":[]});
                        Protein
                    }
                    (Some(Protein), "sequence") => {
                        length = 0;
                        Sequence
                    }
                    (Some(Protein), "xref") => {
                        push(
                            &mut protein,
                            "xref",
                            json!({"id":attrs.get("id").ok_or(BAD)?}),
                        )?;
                        Leaf
                    }
                    (Some(Protein), "matches") => {
                        add(&mut protein, "matches", json!([]))?;
                        Matches
                    }
                    (Some(Protein), "super-match") => Skip,
                    (Some(Matches), n)
                        if n.ends_with("-match") || n.ends_with("-match-with-sites") =>
                    {
                        hit = json!({});
                        Match
                    }
                    (Some(Match), "signature") => {
                        add(&mut hit, "signature", annotated(&attrs)?)?;
                        Signature
                    }
                    (Some(Signature), "signature-library-release") => {
                        add(
                            &mut hit["signature"],
                            "signatureLibraryRelease",
                            json!({"library":attrs.get("library").ok_or(BAD)?}),
                        )?;
                        Leaf
                    }
                    (Some(Signature), "entry") => {
                        add(&mut hit["signature"], "entry", annotated(&attrs)?)?;
                        Skip
                    }
                    (Some(Signature), "xref" | "comment" | "abstract" | "deprecated-ac")
                    | (Some(Match), "model-ac" | "sites" | "go-xref") => Skip,
                    (Some(Match), "locations") => {
                        add(&mut hit, "locations", json!([]))?;
                        Locations
                    }
                    (Some(Locations), n)
                        if n.ends_with("-location") || n.ends_with("-location-with-sites") =>
                    {
                        loc = interval(&attrs)?;
                        Location
                    }
                    (Some(Location), "location-fragments") => {
                        add(&mut loc, "fragments", json!([]))?;
                        Fragments
                    }
                    (Some(Fragments), n)
                        if n.ends_with("-location-fragment")
                            || n.ends_with("-location-fragment-with-sites") =>
                    {
                        push(&mut loc, "fragments", interval(&attrs)?)?;
                        Leaf
                    }
                    (Some(Location), "sites" | "alignment") | (Some(Skip), _) => Skip,
                    _ => return Err(BAD.into()),
                };
                stack.push(node);
            }
            Event::End(_) => match stack.pop().ok_or(BAD)? {
                Sequence => add(&mut protein, "length", json!(length))?,
                Location => push(&mut hit, "locations", loc.take())?,
                Match => push(&mut protein, "matches", hit.take())?,
                Protein => {
                    record(&protein)?;
                    protein = Value::Null;
                }
                _ => {}
            },
            Event::Text(_) | Event::CData(_) => {
                let bytes: &[u8] = &event;
                if parent == Some(Sequence) {
                    for &b in bytes {
                        if b.is_ascii_whitespace() {
                            continue;
                        }
                        if !b.is_ascii_graphic() {
                            return Err(BAD.into());
                        }
                        length += 1;
                    }
                } else if parent != Some(Skip) && !bytes.iter().all(u8::is_ascii_whitespace) {
                    return Err(BAD.into());
                }
            }
            Event::Decl(_) if roots == 0 => {}
            Event::Comment(_) => {}
            Event::GeneralRef(_) if parent == Some(Skip) => {}
            Event::Eof if roots == 1 && stack.is_empty() => break,
            _ => return Err(BAD.into()),
        }
    }
    Ok(())
}
