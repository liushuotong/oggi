// The host owns path validation and atomic publication. Plugins only handle data.
mod busco_review;
mod heatmap;
mod kegg_ko_counts;
mod plant_go_slim;
mod table_cast;
mod table_melt;
mod table_transpose;
use std::io::{self, Read, Write};
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn dispatch(name: &str, _data: &str) -> Result<Vec<u8>> {
    match name {
        "table-cast" => table_cast::run(_data, true),
        "table-melt" => table_melt::run(_data),
        "table-transpose" => table_transpose::run(_data),
        "plant-go-slim" => plant_go_slim::run(_data),
        "kegg-ko-counts" => kegg_ko_counts::run(_data),
        "busco-review" => busco_review::run(_data),
        _ => Err(format!("Unknown native report: {name}").into()),
    }
}

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args == ["--version"] {
        println!("oggi-tbtools {}", env!("CARGO_PKG_VERSION"));
        return Ok(());
    }
    let mut data = String::new();
    io::stdin().read_to_string(&mut data)?;
    let output = match args.as_slice() {
        [name, fmt, title] if name == "matrix-heatmap" => heatmap::run(&data, fmt, title)?,
        [name, flag] if name == "table-cast" && flag == "--no-header" => {
            table_cast::run(&data, false)?
        }
        [name] => dispatch(name, &data)?,
        _ => return Err("Unexpected arguments".into()),
    };
    io::stdout().lock().write_all(&output)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    #[test]
    fn rejects_unknown_commands() {
        assert!(super::dispatch("unknown", "").is_err());
    }
}
