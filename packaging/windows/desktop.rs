// Windowed launcher for the relocatable Windows distribution.
#![windows_subsystem = "windows"]

use std::{env, io, process::Command};

fn main() -> io::Result<()> {
    let executable = env::current_exe()?;
    let root = executable.parent().expect("executable directory");
    let tools = root.join("bin");
    let mut paths = vec![tools.clone()];
    paths.extend(env::split_paths(&env::var_os("PATH").unwrap_or_default()));
    let status = Command::new(root.join("runtime/pythonw.exe"))
        .args(["-I", "-B", "-X", "utf8", "-m", "oggi.desktop"])
        .args(env::args_os().skip(1))
        .env("PATH", env::join_paths(paths).map_err(io::Error::other)?)
        .env("OGGI_AGENT_TUI_BIN", tools.join("oggi-agents-tui.exe"))
        .env("OGGI_REDUCE_RS", &tools)
        .env("OGGI_SUBCOLI_LIB", tools.join("oggi_subcoli.dll"))
        .status()?;
    std::process::exit(status.code().unwrap_or(1))
}
