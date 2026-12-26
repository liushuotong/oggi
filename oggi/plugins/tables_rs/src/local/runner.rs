use super::*;
use rand::{rngs::StdRng, Rng, SeedableRng};
use serde_json::json;

// World coordinates are pixels at a fixed 60 ticks/second.
// Precompute each possible jump's collision interval against each hurdle.
pub fn run(v: &Value, out: &mut impl Write) -> Result<()> {
    let input = text(field(v, "input")?)?;
    let title = input
        .lines()
        .map(str::trim)
        .find(|s| !s.is_empty())
        .ok_or("Missing course title")?;
    let mut rng = StdRng::seed_from_u64(field(v, "seed")?.parse()?);
    let (speed, count) = match field(v, "pace")? {
        "easy" => (4, 12),
        "brisk" => (6, 18),
        _ => return Err("Invalid pace".into()),
    };
    let jump: Vec<i32> = (0..=48).map(|tick| tick * (48 - tick) / 5).collect();
    let mut course = Vec::new();
    let mut at = 150;
    for _ in 0..count {
        let height = rng.gen_range(26..=54);
        let width = rng.gen_range(22..=38);
        let half = (width + 48 + 2 * speed - 1) / (2 * speed);
        let clear = jump
            .iter()
            .position(|&y| y >= height)
            .ok_or("Unreachable hurdle")? as i32;
        let first = at + half - (48 - clear);
        let last = at - half - clear;
        if first > last {
            return Err("Unreachable course".into());
        }
        course.push(json!({"at":at,"h":height,"w":width,"first":first,"last":last,"enter":at-half,"exit":at+half}));
        at += rng.gen_range(75..=116);
    }
    let data = json!({"speed":speed,"jump":jump,"course":course,"finish":at});
    let body = format!(
        r#"<h2>{}</h2><p>跟着小狗翻过木栏，把信送到山顶。空格、↑ 或点画面跳跃，P 暂停。到达终点即可读信。</p><canvas id="trail" width="900" height="440" tabindex="0" data-track="{}" aria-label="山间送信跑道"></canvas><p id="notice" aria-live="polite">准备出发</p><button id="go">出发</button> <button id="hold" disabled>暂停</button> <button id="reset">重新开始</button><p id="letter" hidden>{}</p>"#,
        xml(title),
        xml(&data.to_string()),
        xml(&input
            .lines()
            .skip_while(|s| s.trim().is_empty())
            .skip(1)
            .collect::<Vec<_>>()
            .join("\n"))
    );
    out.write_all(&page("风谷邮差", &body, include_str!("runner.js")))?;
    Ok(())
}
