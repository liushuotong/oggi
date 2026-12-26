// The host owns path validation and atomic publication. Plugins only handle data.
mod busco_review;
mod kegg_ko_counts;
mod plant_go_slim;
mod table_cast;
mod table_melt;
mod table_transpose;
use std::io::{self, Read, Write};
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn dispatch(name: &str, _data: &str) -> Result<Vec<u8>> {
    match name {
        "table-cast" => table_cast::run(_data),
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
    let [name] = args.as_slice() else {
        return Err("Expected one command".into());
    };
    if name == "--version" {
        println!("oggi-tbtools {}", env!("CARGO_PKG_VERSION"));
        return Ok(());
    }
    let mut data = String::new();
    io::stdin().read_to_string(&mut data)?;
    io::stdout().lock().write_all(&dispatch(name, &data)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    #[test]
    fn rejects_unknown_commands() {
        assert!(super::dispatch("unknown", "").is_err());
    }
}
