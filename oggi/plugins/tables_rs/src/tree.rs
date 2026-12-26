use crate::{
    suite::{field, text},
    Result,
};
use serde_json::Value;
use std::{
    collections::{HashMap, HashSet},
    io::Write,
    ops::Range,
};
struct Tip {
    span: Range<usize>,
    name: String,
}
#[derive(PartialEq)]
enum Expect {
    Node,
    AfterGroup,
    Length,
    End,
    Finished,
}
fn parse(s: &str) -> Result<Vec<Tip>> {
    use Expect::*;
    let mut state = Node;
    let mut tips = Vec::new();
    let mut depth = 0usize;
    let b = s.as_bytes();
    let mut i = 0;
    while i < b.len() {
        let c = b[i];
        if c.is_ascii_whitespace() {
            i += 1;
            continue;
        }
        if c == b'[' {
            let mut level = 1;
            i += 1;
            while i < b.len() && level > 0 {
                match b[i] {
                    b'[' => level += 1,
                    b']' => level -= 1,
                    _ => {}
                }
                i += 1
            }
            if level != 0 {
                return Err("Unclosed Newick comment".into());
            }
            continue;
        }
        let complete = matches!(state, End | AfterGroup);
        match c {
            b'(' if state == Node => depth += 1,
            b')' if depth > 0 && complete => {
                depth -= 1;
                state = AfterGroup
            }
            b',' if depth > 0 && complete => state = Node,
            b':' if complete => state = Length,
            b';' if depth == 0 && complete => state = Finished,
            b'(' | b')' | b',' | b':' | b';' | b']' => {
                return Err(format!("Invalid Newick punctuation at byte {i}").into())
            }
            _ => {
                let start = i;
                let name = if c == b'\'' {
                    i += 1;
                    loop {
                        if i == b.len() {
                            return Err("Unclosed quoted label".into());
                        }
                        i += 1;
                        if b[i - 1] == b'\'' {
                            if b.get(i) == Some(&b'\'') {
                                i += 1
                            } else {
                                break;
                            }
                        }
                    }
                    s[start + 1..i - 1].replace("''", "'")
                } else {
                    while i < b.len() && !b[i].is_ascii_whitespace() && !b"(),:;[]'".contains(&b[i])
                    {
                        i += 1
                    }
                    s[start..i].to_owned()
                };
                if name.is_empty() {
                    return Err("Empty label".into());
                }
                match state {
                    Node => tips.push(Tip {
                        span: start..i,
                        name,
                    }),
                    Length => {
                        if c == b'\'' || !name.parse::<f64>()?.is_finite() {
                            return Err("Invalid branch length".into());
                        }
                    }
                    AfterGroup => {}
                    _ => return Err("Unexpected label or multiple trees".into()),
                }
                state = End;
                continue;
            }
        }
        i += 1;
    }
    if state != Finished || tips.is_empty() {
        return Err("Expected one complete Newick tree ending in ;".into());
    }
    Ok(tips)
}
fn quote(s: &str) -> String {
    if s.chars()
        .any(|c| c.is_whitespace() || "(),:;[]'".contains(c))
    {
        format!("'{}'", s.replace('\'', "''"))
    } else {
        s.into()
    }
}
pub fn run(op: &str, v: &Value, out: &mut impl Write) -> Result<()> {
    let source = text(field(v, "input")?)?;
    let tips = parse(&source)?;
    if op != "newick-tips" {
        return Err("Unknown tree command".into());
    }
    let mut w = csv::WriterBuilder::new().delimiter(b'\t').from_writer(out);
    w.write_record(["order", "label"])?;
    for (i, t) in tips.iter().enumerate() {
        w.write_record([&(i + 1).to_string(), &t.name])?
    }
    w.flush()?;
    Ok(())
}

pub fn diagram(v: &Value, out: &mut impl Write) -> Result<()> {
    use crate::analysis::{finish, svg, xml};
    use std::fmt::Write as _;
    let source = text(field(v, "input")?)?;
    let tips = parse(&source)?;
    let mut next = tips.iter().enumerate().peekable();
    let mut body = String::new();
    let mut stack: Vec<Vec<usize>> = vec![vec![]];
    let mut width = 640;
    let mut skip = 0;
    let mut comment = 0;
    let mut quote = false;
    for (pos, c) in source.char_indices() {
        if pos < skip {
            continue;
        }
        if let Some((i, t)) = next.peek().copied().filter(|(_, t)| t.span.start == pos) {
            let x = 40 + stack.len() * 52;
            let y = 86 + 32 * i;
            width = width.max(x + 40 + t.name.chars().count() * 16);
            write!(
                body,
                r##"<path d="M{} {y}H{x}" stroke="#08766d"/><text x="{}" y="{}">{}</text>"##,
                x - 52,
                x + 7,
                y + 5,
                xml(&t.name)
            )?;
            stack.last_mut().unwrap().push(y);
            skip = t.span.end;
            next.next();
            continue;
        }
        match c {
            '[' if !quote => comment += 1,
            ']' if comment > 0 => comment -= 1,
            '\'' if comment == 0 => quote = !quote,
            _ if quote || comment > 0 => {}
            '(' => stack.push(vec![]),
            ')' => {
                let children = stack.pop().ok_or("Unbalanced tree")?;
                let (a, b) = (
                    *children.first().ok_or("Empty subtree")?,
                    *children.last().unwrap(),
                );
                let y = (a + b) / 2;
                let x = 40 + stack.len() * 52;
                write!(
                    body,
                    r##"<path d="M{x} {a}V{b} M{} {y}H{x}" stroke="#08766d" fill="none"/>"##,
                    x - 52
                )?;
                stack.last_mut().ok_or("Missing root")?.push(y);
            }
            _ => {}
        }
    }
    let mut fig = svg("Cladogram · topology only", width, 108 + 32 * tips.len());
    fig.push_str(&body);
    out.write_all(&finish(fig))?;
    Ok(())
}

mod fasttree;
pub mod rooting;
