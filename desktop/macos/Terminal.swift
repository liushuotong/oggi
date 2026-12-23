import SwiftUI
import SwiftTerm

/// Keep a panel mounted with active=false to preserve a tab's PTY.
/// initialCommand is exclusively for application-defined launch commands.
struct TerminalPanel: View {
    let root: String
    var initialCommand: String? = nil
    var active = true

    var body: some View {
        ShellView(root: root, command: initialCommand, active: active)
            .id(root)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .padding(6)
            .background(Color(nsColor: .textBackgroundColor))
    }
}

private final class ShellTerminal: LocalProcessTerminalView {
    var active = false
    var closed = false

    override func processTerminated(_ source: LocalProcess, exitCode: Int32?) {
        super.processTerminated(source, exitCode: exitCode)
        let status = exitCode.map { " (\($0))" } ?? ""
        feed(text: "\r\n" + tr("进程已结束", "Process exited") + status + "\r\n")
    }

    @objc func shutdown() {
        guard !closed else { return }
        closed = true
        terminate()
    }
}

private struct ShellView: NSViewRepresentable {
    let root: String
    let command: String?
    let active: Bool

    func makeNSView(context: Context) -> ShellTerminal {
        let view = ShellTerminal(frame: CGRect(x: 0, y: 0, width: 720, height: 230))
        view.font = NSFont.monospacedSystemFont(ofSize: 13, weight: .regular)
        NotificationCenter.default.addObserver(view, selector: #selector(ShellTerminal.shutdown),
                                               name: NSApplication.willTerminateNotification, object: nil)
        // Launch after the initial layout to give full-screen programs the actual grid.
        DispatchQueue.main.async {
            guard !view.closed else { return }
            let shell = ProcessInfo.processInfo.environment["SHELL"] ?? "/bin/zsh"
            var env = Terminal.getEnvironmentVariables()
            let paths = ProcessInfo.processInfo.environment["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"
            let prefix = Bundle.main.resourceURL.flatMap {try? AppRuntime($0)}?.bin ?? "/opt/homebrew/bin:/usr/local/bin"
            env.removeAll { $0.hasPrefix("PATH=") || $0.hasPrefix("SHELL=") }
            env += ["SHELL=" + shell, "PATH=" + prefix + ":" + paths, "TERM_PROGRAM=oggi"]
            view.startProcess(executable: shell, args: command.map { ["-lc", $0] } ?? ["-l"],
                              environment: env, currentDirectory: root)
        }
        return view
    }

    func updateNSView(_ view: ShellTerminal, context: Context) {
        let dark = context.environment.colorScheme == .dark
        if view.appearance?.name != (dark ? .darkAqua : .aqua) {
            view.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            view.nativeBackgroundColor = dark ? NSColor(white: 0.12, alpha: 1) : .white
            view.nativeForegroundColor = dark ? NSColor(white: 0.92, alpha: 1) : .black
        }
        guard active != view.active else { return }
        view.active = active
        if active {
            DispatchQueue.main.async {
                if view.active && !view.closed { view.window?.makeFirstResponder(view) }
            }
        } else if view.window?.firstResponder === view {
            view.window?.makeFirstResponder(nil)
        }
    }

    static func dismantleNSView(_ view: ShellTerminal, coordinator: ()) {
        NotificationCenter.default.removeObserver(view)
        view.shutdown()
    }
}
