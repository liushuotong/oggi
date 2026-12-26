// DrawingML presetShapeDefinitions, evaluated in the shape's local frame
// before group scaling. Only literal adjustments are accepted.
use super::*;

#[derive(Default)]
pub(super) enum Geometry {
    #[default]
    Rect,
    Ellipse,
    Diamond,
    Round(f64, f64),
    Triangle(f64),
    RightTriangle,
    Skew(f64),
    Trapezoid(f64),
    Hexagon(f64),
    Chevron(f64),
    Home(f64),
    Arrow {
        vertical: bool,
        both: bool,
        shaft: f64,
        head: f64,
    },
    Offpage,
}

impl Picture {
    pub(super) fn resolve(&mut self) -> Result<()> {
        use Geometry::*;
        let (w, h) = (self.size.0 as f64, self.size.1 as f64);
        let short = w.min(h);
        let x = short / w;
        let y = short / h;
        let preset = self.preset.as_str();
        let mut adj =
            |key: &str, default: f64| self.adjustments.remove(key).unwrap_or(default).max(0.);
        self.geometry = match preset {
            "rect" => Rect,
            _ if !self.shape => return Err(ERR.into()),
            "flowChartProcess" => Rect,
            "ellipse" | "flowChartConnector" => Ellipse,
            "diamond" | "flowChartDecision" => Diamond,
            "flowChartExtract" => Triangle(0.5),
            "flowChartMerge" => {
                self.flip[1] ^= true;
                Triangle(0.5)
            }
            "flowChartInputOutput" => Skew(0.2),
            "flowChartPreparation" => Hexagon(0.2),
            "flowChartManualOperation" => {
                self.flip[1] ^= true;
                Trapezoid(0.2)
            }
            "flowChartOffpageConnector" => Offpage,
            "flowChartTerminator" => Round(3475. / 21600., 0.5),
            "triangle" => Triangle(adj("adj", 0.5).min(1.)),
            "rtTriangle" => RightTriangle,
            "roundRect" => {
                let r = adj("adj", 0.16667).min(0.5);
                if r == 0. {
                    Rect
                } else {
                    Round(r * x, r * y)
                }
            }
            "parallelogram" => Skew((adj("adj", 0.25) * x).min(1.)),
            "trapezoid" => Trapezoid((adj("adj", 0.25) * x).min(0.5)),
            "hexagon" => Hexagon((adj("adj", 0.25) * x).min(0.5)),
            "chevron" => Chevron((adj("adj", 0.5) * x).min(1.)),
            "homePlate" => Home((adj("adj", 0.5) * x).min(1.)),
            "rightArrow" | "leftArrow" | "upArrow" | "downArrow" | "leftRightArrow"
            | "upDownArrow" => {
                let vertical = matches!(preset, "upArrow" | "downArrow" | "upDownArrow");
                let both = matches!(preset, "leftRightArrow" | "upDownArrow");
                self.flip[usize::from(vertical)] ^= matches!(preset, "leftArrow" | "upArrow");
                let shaft = adj("adj1", 0.5).min(1.);
                let head = (adj("adj2", 0.5) * if vertical { y } else { x }).min(if both {
                    0.5
                } else {
                    1.
                });
                Arrow {
                    vertical,
                    both,
                    shaft,
                    head,
                }
            }
            _ => return Err(ERR.into()),
        };
        if !self.adjustments.is_empty() {
            return Err(ERR.into());
        }
        Ok(())
    }
    pub(super) fn contains(&self, u: f64, v: f64) -> bool {
        use Geometry::*;
        if !(0.0..=1.0).contains(&u) || !(0.0..=1.0).contains(&v) {
            return false;
        }
        let x = if self.flip[0] { 1. - u } else { u };
        let y = if self.flip[1] { 1. - v } else { v };
        let a = (x - 0.5).abs() * 2.;
        let b = (y - 0.5).abs() * 2.;
        // Inverse transforms can place mirrored samples on opposite sides
        // of a sloping edge by a few ulps. Include boundary samples.
        const EPS: f64 = 1e-12;
        match self.geometry {
            Rect => true,
            Ellipse => a * a + b * b <= 1.,
            Diamond => a + b <= 1.,
            Round(rx, ry) => {
                let dx = (rx - x.min(1. - x)).max(0.) / rx;
                let dy = (ry - y.min(1. - y)).max(0.) / ry;
                dx * dx + dy * dy <= 1.
            }
            Triangle(t) => x + EPS >= (1. - y) * t && x <= t + (1. - t) * y + EPS,
            RightTriangle => x <= y + EPS,
            Skew(k) => x + EPS >= k * (1. - y) && x <= 1. + EPS - k * y,
            Trapezoid(k) => x.min(1. - x) + EPS >= k * (1. - y),
            Hexagon(k) => x.min(1. - x) + EPS >= k * b,
            Chevron(k) => x + EPS >= k * (1. - b) && x <= 1. + EPS - k * b,
            Home(k) => x <= 1. + EPS - k * b,
            Offpage => y <= 1. + EPS - 0.2 * a,
            Arrow {
                vertical,
                both,
                shaft,
                head,
            } => {
                let (pos, dist) = if vertical { (y, a) } else { (x, b) };
                let edge = if both { pos.min(1. - pos) } else { 1. - pos };
                if edge + EPS < head {
                    dist * head <= edge + EPS
                } else {
                    dist <= shaft + EPS
                }
            }
        }
    }
}
