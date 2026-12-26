// A group's child rectangle is mapped onto its frame, then flipped and
// rotated around the frame centre. Compose from the innermost group out.
use super::*;

#[derive(Default)]
pub(super) struct Group {
    offset: Option<(i64, i64)>,
    size: Option<(u64, u64)>,
    origin: Option<(i64, i64)>,
    extent: Option<(u64, u64)>,
    rotation: i32,
    flip: [bool; 2],
    seen: BTreeSet<String>,
    pub start: usize,
    pub map: Option<Map>,
}

#[derive(Clone, Copy)]
pub(super) struct Map {
    from: [f64; 2],
    to: [f64; 2],
    x: [f64; 2],
    y: [f64; 2],
}
impl Map {
    fn vector(self, [x, y]: [f64; 2]) -> [f64; 2] {
        [self.x[0] * x + self.y[0] * y, self.x[1] * x + self.y[1] * y]
    }
    fn point(self, [x, y]: [f64; 2]) -> [f64; 2] {
        let v = self.vector([x - self.from[0], y - self.from[1]]);
        [self.to[0] + v[0], self.to[1] + v[1]]
    }
}
impl Group {
    pub fn new(start: usize) -> Self {
        Self {
            start,
            ..Self::default()
        }
    }
    pub fn element(&mut self, parent: &str, tag: &str, a: &Attr) -> Result<()> {
        if !self.seen.insert(tag.into()) {
            return Err(ERR.into());
        }
        match (parent, tag) {
            ("p:grpSp", "p:nvGrpSpPr" | "p:grpSpPr")
            | ("p:nvGrpSpPr", "p:cNvPr" | "p:cNvGrpSpPr" | "p:nvPr")
            | ("p:cNvGrpSpPr", "a:grpSpLocks") => {}
            ("p:grpSpPr", "a:xfrm")
                if a.keys()
                    .all(|k| matches!(k.as_str(), "rot" | "flipH" | "flipV")) =>
            {
                self.rotation = a
                    .get("rot")
                    .map(|s| s.parse::<i32>())
                    .transpose()?
                    .unwrap_or(0)
                    .rem_euclid(21_600_000);
                self.flip = [flag(a, "flipH")?, flag(a, "flipV")?];
            }
            ("a:xfrm", "a:off" | "a:chOff") => {
                let p = (attr(a, "x")?.parse::<i64>()?, attr(a, "y")?.parse::<i64>()?);
                if p.0.unsigned_abs() > 51206400 || p.1.unsigned_abs() > 51206400 {
                    return Err(ERR.into());
                }
                if tag == "a:off" {
                    self.offset = Some(p)
                } else {
                    self.origin = Some(p)
                }
            }
            ("a:xfrm", "a:ext" | "a:chExt") => {
                let p = dims(a)?;
                if ![p.0, p.1].iter().all(|n| (1..=51206400).contains(n)) {
                    return Err(ERR.into());
                }
                if tag == "a:ext" {
                    self.size = Some(p)
                } else {
                    self.extent = Some(p)
                }
            }
            _ => return Err(ERR.into()),
        }
        Ok(())
    }
    pub fn finish(&mut self) -> Result<()> {
        let (x, y) = self.offset.ok_or(ERR)?;
        let (w, h) = self.size.ok_or(ERR)?;
        let (ox, oy) = self.origin.ok_or(ERR)?;
        let (cw, ch) = self.extent.ok_or(ERR)?;
        let (s, c) = angle(self.rotation);
        let sx = w as f64 / cw as f64 * if self.flip[0] { -1. } else { 1. };
        let sy = h as f64 / ch as f64 * if self.flip[1] { -1. } else { 1. };
        self.map = Some(Map {
            from: [ox as f64 + cw as f64 / 2., oy as f64 + ch as f64 / 2.],
            to: [x as f64 + w as f64 / 2., y as f64 + h as f64 / 2.],
            x: [c * sx, s * sx],
            y: [-s * sy, c * sy],
        });
        Ok(())
    }
}
pub(super) struct Frame {
    pub centre: [f64; 2],
    pub x: [f64; 2],
    pub y: [f64; 2],
    pub det: f64,
}
impl Frame {
    pub fn new(p: &Picture) -> Result<Self> {
        let (s, c) = angle(p.rotation);
        let (w, h) = (p.size.0 as f64, p.size.1 as f64);
        let mut centre = [p.offset.0 as f64 + w / 2., p.offset.1 as f64 + h / 2.];
        let mut x = [w * c, w * s];
        let mut y = [-h * s, h * c];
        for map in p.groups.iter().rev() {
            centre = map.point(centre);
            x = map.vector(x);
            y = map.vector(y);
        }
        let det = x[0] * y[1] - x[1] * y[0];
        let norm = x[0].hypot(x[1]).max(y[0].hypot(y[1]));
        if !centre
            .into_iter()
            .chain(x)
            .chain(y)
            .all(|v| v.is_finite() && v.abs() <= 1e12)
            || det.abs() < 1e-8
            || det.abs() < norm * norm * 1e-10
        {
            return Err(ERR.into());
        }
        Ok(Self { centre, x, y, det })
    }
}
