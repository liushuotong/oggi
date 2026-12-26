// Entrypoint for the relocatable Windows distribution.
use std::{env, io, path::Path, process::{Command, ExitCode}};

fn run(root: &Path) -> io::Result<ExitCode> {
    let tools = root.join("bin");
    let mut paths = vec![tools.clone()];
    paths.extend(env::split_paths(&env::var_os("PATH").unwrap_or_default()));
    let mut cmd = Command::new(root.join("runtime/python.exe"));
    cmd.args(["-X", "utf8", "-m", "oggi"])
        .env("PATH", env::join_paths(paths).map_err(io::Error::other)?)
        .env("OGGI_AGENT_TUI_BIN", tools.join("oggi-agents-tui.exe"))
        .env("OGGI_TABLES_BIN", tools.join("oggi-tables.exe"))
        .env("OGGI_REDUCE_RS", &tools)
        .env("OGGI_SUBCOLI_LIB", tools.join("oggi_subcoli.dll"));
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args.is_empty() {
        cmd.arg("agents");
    } else {
        cmd.args(args);
    }
    Ok(ExitCode::from(cmd.status()?.code().unwrap_or(1) as u8))
}

fn main() -> io::Result<ExitCode> {
    let exe = env::current_exe()?;
    run(exe.parent().expect("executable directory"))
}
