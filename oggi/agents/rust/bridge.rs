use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    io::{self, BufRead, BufReader, Write},
    process::{Child, ChildStdin, Command, Stdio},
    sync::mpsc::{self, Receiver},
    time::{Duration, Instant},
};

#[derive(Debug, Deserialize, Clone)]
pub(crate) struct TuiEvent {
    pub(crate) event_type: String,
    #[serde(default)]
    pub(crate) payload: Value,
}

#[derive(Debug, Serialize)]
pub(crate) struct TuiCommand<'a> {
    pub(crate) command_type: &'a str,
    #[serde(default)]
    pub(crate) payload: Value,
}

pub(crate) struct BridgeProcess {
    pub(crate) child: Child,
    pub(crate) stdin: ChildStdin,
    pub(crate) events: Receiver<TuiEvent>,
}

pub(crate) fn spawn_bridge(python: &str, startup_config: &str) -> io::Result<BridgeProcess> {
    let mut child = Command::new(python)
        .arg("-m")
        .arg("oggi.agents.tui_bridge")
        .arg("--startup-config")
        .arg(startup_config)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()?;
    let stdin = child
        .stdin
        .take()
        .ok_or_else(|| io::Error::new(io::ErrorKind::BrokenPipe, "failed to open bridge stdin"))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| io::Error::new(io::ErrorKind::BrokenPipe, "failed to open bridge stdout"))?;
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let reader = BufReader::new(stdout);
        for line in reader.lines().flatten() {
            if line.trim().is_empty() {
                continue;
            }
            if let Ok(event) = serde_json::from_str::<TuiEvent>(&line) {
                let _ = tx.send(event);
            }
        }
    });
    Ok(BridgeProcess {
        child,
        stdin,
        events: rx,
    })
}

impl BridgeProcess {
    pub(crate) fn send(&mut self, command_type: &str, payload: Value) -> io::Result<()> {
        let line = serde_json::to_string(&TuiCommand {
            command_type,
            payload,
        })
        .map_err(|err| io::Error::new(io::ErrorKind::InvalidData, err))?;
        writeln!(self.stdin, "{line}")?;
        self.stdin.flush()
    }
}

pub(crate) fn run_smoke(mut bridge: BridgeProcess) -> io::Result<()> {
    let deadline = Instant::now() + Duration::from_secs(8);
    let mut saw_snapshot = false;
    while Instant::now() < deadline {
        if let Ok(event) = bridge.events.recv_timeout(Duration::from_millis(250)) {
            if event.event_type == "state_snapshot" {
                saw_snapshot = true;
                break;
            }
        }
    }
    bridge.send("shutdown", json!({}))?;
    let _ = bridge.child.wait();
    if saw_snapshot {
        println!("oggi-agents-tui smoke ok");
        Ok(())
    } else {
        Err(io::Error::new(
            io::ErrorKind::TimedOut,
            "bridge did not emit state_snapshot",
        ))
    }
}
