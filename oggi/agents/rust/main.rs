mod api;
mod bridge;
mod input;
mod markdown;
mod reveal;
mod state;
#[cfg(test)]
mod tests;
mod ui;
mod workspace;

use bridge::{run_smoke, spawn_bridge, BridgeProcess};
use crossterm::{
    event::{
        self, DisableBracketedPaste, DisableMouseCapture, EnableBracketedPaste, EnableMouseCapture,
        Event as CEvent,
    },
    execute,
    terminal::{disable_raw_mode, enable_raw_mode, EnterAlternateScreen, LeaveAlternateScreen},
};
use input::{handle_key, handle_mouse};
use ratatui::{
    backend::{Backend, CrosstermBackend},
    Terminal,
};
use serde_json::json;
use state::{apply_event, AppState};
use std::{env, io, time::Duration};
use ui::draw_app;

#[derive(Debug)]
struct CliArgs {
    python: String,
    startup_config: String,
    smoke: bool,
}

fn main() -> io::Result<()> {
    let args = parse_args();
    let mut bridge = spawn_bridge(&args.python, &args.startup_config)?;
    bridge.send("refresh_state", json!({}))?;
    if args.smoke {
        return run_smoke(bridge);
    }
    run_tui(bridge)
}

fn parse_args() -> CliArgs {
    let mut python = "python3".to_string();
    let mut startup_config = "{}".to_string();
    let mut smoke = false;
    let mut args = env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--python" => {
                if let Some(value) = args.next() {
                    python = value;
                }
            }
            "--startup-config" => {
                if let Some(value) = args.next() {
                    startup_config = value;
                }
            }
            "--smoke" | "--dry-run" => smoke = true,
            "--help" | "-h" => {
                println!(
                    "oggi-agents-tui [--python <python>] [--startup-config <json>] [--smoke]\n\
\n\
Start the workbench with `oggi agents`. Use Ctrl+P for commands, /plan to review the draft, and /results to inspect the last run."
                );
                std::process::exit(0);
            }
            _ => {}
        }
    }
    CliArgs {
        python,
        startup_config,
        smoke,
    }
}

fn run_tui(mut bridge: BridgeProcess) -> io::Result<()> {
    enable_raw_mode()?;
    let mut stdout = io::stdout();
    execute!(
        stdout,
        EnterAlternateScreen,
        EnableMouseCapture,
        EnableBracketedPaste
    )?;
    let backend = CrosstermBackend::new(stdout);
    let mut terminal = Terminal::new(backend)?;
    let mut app = AppState {
        ai_review: "off".to_string(),
        no_final_catalog: "oggi agents".to_string(),
        stick_to_bottom: true,
        ..AppState::default()
    };
    let result = run_event_loop(&mut terminal, &mut bridge, &mut app);
    disable_raw_mode()?;
    execute!(
        terminal.backend_mut(),
        DisableBracketedPaste,
        DisableMouseCapture,
        LeaveAlternateScreen
    )?;
    terminal.show_cursor()?;
    let _ = bridge.send("shutdown", json!({}));
    let _ = bridge.child.wait();
    result
}

fn run_event_loop<B: Backend<Error = io::Error>>(
    terminal: &mut Terminal<B>,
    bridge: &mut BridgeProcess,
    app: &mut AppState,
) -> io::Result<()> {
    let mut redraw = true;
    let mut last_second = None;
    loop {
        if let Some(status) = bridge.child.try_wait()? {
            return Err(io::Error::new(
                io::ErrorKind::BrokenPipe,
                format!("oggi bridge exited: {status}"),
            ));
        }
        while let Ok(event) = bridge.events.try_recv() {
            apply_event(app, event);
            redraw = true;
        }
        if app.should_quit {
            return Ok(());
        }
        let elapsed = app.started.map(|time| time.elapsed().as_secs());
        redraw |= app.advance_answer(std::time::Instant::now());
        if redraw || elapsed != last_second {
            last_second = elapsed;
            terminal.draw(|frame| draw_app(frame, app))?;
            redraw = false;
        }
        if event::poll(Duration::from_millis(if app.animating() || app.running {
            16
        } else {
            80
        }))? {
            match event::read()? {
                CEvent::Key(key) => handle_key(app, bridge, key)?,
                CEvent::Paste(text) => input::paste(app, &text),
                CEvent::Mouse(mouse) => handle_mouse(app, mouse.kind),
                _ => {}
            }
            redraw = true;
        }
    }
}
