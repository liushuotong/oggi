import SwiftUI

// The private job description survives pausing. Only enabled jobs have a LaunchAgent.
private struct ScheduledJob: Codable, Identifiable {
    var id = UUID()
    var root: String
    var name = ""
    var body = ""
    var codex = false
    var frequency = 1
    var hour = 9
    var minute = 0
    var created = Date().timeIntervalSince1970

    var label: String { "org.oggi.desktop.job." + id.uuidString }
    static let home = FileManager.default.homeDirectoryForCurrentUser
    static let store = home.appendingPathComponent("Library/Application Support/oggi/Automations")
    var directory: URL { Self.store.appendingPathComponent(id.uuidString) }
    var spec: URL { directory.appendingPathComponent("job.json") }
    var log: URL { directory.appendingPathComponent("output.log") }
    var agent: URL { Self.home.appendingPathComponent("Library/LaunchAgents/\(label).plist") }
    var enabled: Bool { FileManager.default.fileExists(atPath: agent.path) }
    static var frequencies: [String] { [tr("每小时","Hourly"), tr("每天","Daily"), tr("工作日","Mon–Fri")] }
    var schedule: String {
        let time = frequency == 0 ? String(format:"%02d",minute) + tr(" 分"," min") : String(format:"%02d:%02d",hour,minute)
        return Self.frequencies[frequency] + "  " + time + "  UTC+8"
    }

    // launchd uses local wall time. Wake hourly at the requested minute, then compute
    // the latest due UTC+8 slot independently of DST, coalescing missed runs on wake.
    static let runner = #"""
import datetime as dt, json, os, pathlib, shutil, subprocess, sys
os.umask(0o077)
folder = pathlib.Path(sys.argv[1])
job = json.loads((folder / "job.json").read_text())
stamp = folder / "last"
zone = dt.timezone(dt.timedelta(hours=8))
now = dt.datetime.now(zone)
due = now.replace(minute=job["minute"], second=0, microsecond=0)
if job["frequency"]:
    due = due.replace(hour=job["hour"])
if due > now:
    due -= dt.timedelta(days=1) if job["frequency"] else dt.timedelta(hours=1)
if job["frequency"] == 2:
    while due.weekday() >= 5:
        due -= dt.timedelta(days=1)
if due.timestamp() <= max(job["created"], float(stamp.read_text()) if stamp.exists() else 0):
    sys.exit(0)
stamp.write_text(str(due.timestamp()))
print("\n" + now.isoformat(timespec="seconds"), flush=True)
if job["codex"]:
    args = [shutil.which("codex") or "codex", "-a", "never", "exec", "--ignore-user-config", "--ephemeral",
            "--skip-git-repo-check", "-"]
    text = job["body"].encode()
else:
    args = ["/bin/zsh", "-f", "-c", job["body"]]
    text = None
result = subprocess.run(args, input=text, cwd=job["root"])
print(dt.datetime.now(zone).isoformat(timespec="seconds"), "exit", result.returncode, flush=True)
sys.exit(result.returncode)
"""#

    func plist(python:String, path:String, resources:String, offset:Int) throws -> Data {
        let localMinute = (minute + (offset / 60) % 60 + 60) % 60
        let definition: [String:Any] = [
            "Label":label, "ProgramArguments":[python,"-B","-I","-c",Self.runner,directory.path],
            "StartCalendarInterval":["Minute":localMinute], "RunAtLoad":true,
            "StandardOutPath":log.path, "StandardErrorPath":log.path,
            "EnvironmentVariables":["PATH":path, "PYTHONPATH":resources, "PYTHONDONTWRITEBYTECODE":"1", "TZ":"Asia/Shanghai"]
        ]
        return try PropertyListSerialization.data(fromPropertyList:definition,format:.xml,options:0)
    }

    func launch(_ args:[String]) throws {
        let p = Process()
        p.executableURL = URL(fileURLWithPath:"/bin/launchctl")
        p.arguments = args
        let pipe = Pipe()
        p.standardError = pipe
        p.standardOutput = FileHandle.nullDevice
        try p.run()
        let detail = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        if p.terminationStatus != 0 {
            throw NSError(domain:"launchctl",code:Int(p.terminationStatus),userInfo:[NSLocalizedDescriptionKey:
                String(decoding:detail,as:UTF8.self) + " (launchctl \(p.terminationStatus))"])
        }
    }

    func apply(_ action:ScheduleAction) throws {
        let fm = FileManager.default
        let domain = "gui/\(getuid())"
        if action == .pause || action == .delete {
            if enabled {
                do { try launch(["bootout",domain + "/" + label]) }
                catch let error as NSError where error.domain == "launchctl" && error.code == 3 {
                    // A disabled or unregistered service can still have a login plist.
                }
                try fm.removeItem(at:agent)
            }
            if action == .delete { try fm.removeItem(at:spec) }
            return
        }
        let resources = Bundle.main.resourceURL!
        let config = try JSONDecoder().decode([String:String].self,from:Data(contentsOf:resources.appendingPathComponent("config.json")))
        let path = (config["bin"] ?? "") + ":/usr/bin:/bin:/usr/sbin:/sbin"
        guard let python = config["python"], fm.isExecutableFile(atPath:python), !enabled,
              fm.isReadableFile(atPath:root) else { throw CocoaError(.fileReadNoSuchFile) }
        if codex && !path.split(separator:":").contains(where:{ fm.isExecutableFile(atPath:String($0)+"/codex") }) {
            throw NSError(domain:"oggi",code:1,userInfo:[NSLocalizedDescriptionKey:"Codex CLI unavailable"])
        }
        let data = try plist(python:python,path:path,resources:resources.path,offset:TimeZone.current.secondsFromGMT())
        try fm.createDirectory(at:agent.deletingLastPathComponent(),withIntermediateDirectories:true)
        try fm.createDirectory(at:directory,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        var active = self
        active.created = Date().timeIntervalSince1970
        try JSONEncoder().encode(active).write(to:spec,options:.atomic)
        try data.write(to:agent,options:.withoutOverwriting)
        do { try launch(["bootstrap",domain,agent.path]) }
        catch { try? fm.removeItem(at:agent); throw error }
    }
}

private enum ScheduleAction {
    case create, resume, pause, delete
    var title:String {
        switch self {
        case .create: return tr("创建并启用","Create and enable")
        case .resume: return tr("启用","Enable")
        case .pause: return tr("暂停","Pause")
        case .delete: return tr("删除","Delete")
        }
    }
}

struct AutomationsPanel: View {
    @EnvironmentObject var session:Session
    let root:String
    @State private var jobs:[ScheduledJob] = []
    @State private var draft = ScheduledJob(root:"")
    @State private var editing = false
    @State private var confirming = false
    @State private var action = ScheduleAction.create
    @State private var error = ""
    @State private var busy = false
    @State private var logJob: ScheduledJob?
    @State private var output = ""

    private func readLog(_ job:ScheduledJob) {
        logJob = job
        do {
            let file = try FileHandle(forReadingFrom:job.log)
            defer { try? file.close() }
            let end = try file.seekToEnd()
            try file.seek(toOffset:end > 65536 ? end - 65536 : 0)
            output = String(decoding:try file.read(upToCount:65536) ?? Data(),as:UTF8.self)
            if output.isEmpty { output = tr("暂无输出","No output yet") }
        } catch { output = error.localizedDescription }
    }

    private var confirmation:some View {
        VStack(alignment:.leading,spacing:12) {
            Text(draft.name).fontWeight(.medium)
            Text(draft.root).textSelection(.enabled)
            Text(draft.schedule).foregroundStyle(.secondary)
            Text(draft.body).font(.system(.caption,design:.monospaced)).textSelection(.enabled)
            Divider()
            Text(warning)
            HStack {
                Button(tr("取消","Cancel")) { confirming = false }
                Spacer()
                Button(action.title,role:action == .delete ? .destructive : nil) { apply() }
            }
        }
    }

    private func reload() {
        let dirs = (try? FileManager.default.contentsOfDirectory(at:ScheduledJob.store,includingPropertiesForKeys:nil)) ?? []
        jobs = dirs.compactMap { dir -> ScheduledJob? in
            guard let data = try? Data(contentsOf:dir.appendingPathComponent("job.json")),
                  let j = try? JSONDecoder().decode(ScheduledJob.self,from:data),
                  j.id.uuidString == dir.lastPathComponent, j.root == root,
                  ScheduledJob.frequencies.indices.contains(j.frequency) else { return nil }
            return j
        }.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }
    private func ask(_ job:ScheduledJob, _ type:ScheduleAction) {
        draft = job
        action = type
        confirming = true
    }
    private func apply() {
        let job = draft, type = action
        busy = true
        error = ""
        Task {
            do {
                try await Task.detached { try job.apply(type) }.value
                editing = false
            } catch let issue { error = issue.localizedDescription }
            confirming = false
            busy = false
            reload()
        }
    }
    private var warning:String {
        switch action {
        case .delete: return tr("将停止任务并删除配置，保留日志。","Stops the job and deletes its configuration. Logs are retained.")
        case .pause: return tr("暂停会中断正在运行的任务。","Pausing also stops a running job.")
        default: return draft.codex ?
            tr("登录期间即使退出 oggi 也会运行。Codex 将向模型发送提示词和读取的内容，可能产生费用。","Runs while logged in, even after quitting oggi. Codex sends your prompt and retrieved context to the model. Charges may apply.") :
            tr("登录期间即使退出 oggi 也会以你的身份运行脚本，可写入文件或访问网络。","Runs as your user while logged in, even after quitting oggi. Scripts can modify files and access the network.")
        }
    }
    private var editor:some View {
        VStack(alignment:.leading,spacing:12) {
            FieldGroup(title:tr("任务名称","Task name")) {
                TextField(tr("例如：每日分析摘要","Daily analysis summary"),text:$draft.name).inputSurface()
            }
            Picker("",selection:$draft.codex) {
                Text("zsh").tag(false)
                Text("Codex").tag(true)
            }.labelsHidden().pickerStyle(.segmented)
            Text(draft.codex ? tr("提示词","Prompt") : tr("脚本或命令，例如 oggi --help","Script or command, e.g. oggi --help")).font(.caption)
            TextEditor(text:$draft.body).font(.system(.body,design:.monospaced)).frame(minHeight:110).scrollContentBackground(.hidden).inputSurface()
            Text(tr("请勿在任务中保存密钥。","Keep secrets out of tasks.")).foregroundStyle(.secondary).font(.caption)
            Picker("",selection:$draft.frequency) {
                ForEach(0..<3,id:\.self) { i in Text(ScheduledJob.frequencies[i]).tag(i) }
            }.labelsHidden().pickerStyle(.segmented)
            HStack {
                if draft.frequency != 0 {
                    Stepper(String(format:"%02d",draft.hour),value:$draft.hour,in:0...23).fixedSize()
                    Text(":")
                }
                Stepper(String(format:"%02d",draft.minute),value:$draft.minute,in:0...59).fixedSize()
                Text("UTC+8").foregroundStyle(.secondary)
            }
            HStack {
                Button(tr("取消","Cancel")) { editing = false; error = "" }
                Spacer()
                Button(tr("检查任务","Review")) { ask(draft,.create) }
                    .disabled([draft.body,draft.name].contains { $0.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty })
            }
        }
    }
    private func row(_ j:ScheduledJob) -> some View {
        VStack(alignment:.leading,spacing:7) {
            Text(j.name).fontWeight(.medium)
            Text((j.codex ? "Codex" : "zsh") + " · " + j.schedule).font(.caption).foregroundStyle(.secondary)
            DisclosureGroup(tr("详情","Details")) {
                Text(j.body).font(.system(.caption,design:.monospaced)).textSelection(.enabled)
            }
            HStack {
                let next:ScheduleAction = j.enabled ? .pause : .resume
                Button(next.title) { ask(j,next) }
                Button(tr("日志","Log")) { readLog(j) }
                    .disabled(!FileManager.default.fileExists(atPath:j.log.path))
                Spacer()
                Button { ask(j,.delete) } label:{ Image(systemName:"trash") }
            }
            Divider()
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text(editing ? tr("新建任务","New task") : "").font(.headline)
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                if let job = logJob {
                    Button { readLog(job) } label:{ Image(systemName:"arrow.clockwise") }
                    Button(tr("返回","Back")) { logJob = nil; output = "" }
                } else if !editing && !confirming {
                    Button { reload() } label:{ Image(systemName:"arrow.clockwise") }
                    Button { draft = ScheduledJob(root:root); editing = true; error = "" } label:{ Image(systemName:"plus") }
                }
            }
            Text(root).lineLimit(1).truncationMode(.middle).font(.caption).foregroundStyle(.secondary).help(root)
            if !error.isEmpty { Text(error).foregroundStyle(.primary).bold().textSelection(.enabled) }
            ScrollView {
                if let job = logJob {
                    VStack(alignment:.leading,spacing:10) {
                        Text(job.name).fontWeight(.medium)
                        Text(tr("最近 64 KiB","Last 64 KiB")).foregroundStyle(.secondary)
                        Text(output).font(.system(.caption,design:.monospaced)).textSelection(.enabled)
                    }.frame(maxWidth:.infinity,alignment:.leading)
                } else if confirming { confirmation }
                else if editing { editor }
                else if jobs.isEmpty {
                    Text(tr("点击 + 为当前工作区创建定时任务。","Use + to schedule a task in this workspace.")).foregroundStyle(.secondary).padding(.top,25)
                } else {
                    LazyVStack(alignment:.leading,spacing:14) { ForEach(jobs) { row($0) } }
                }
            }
        }.padding(14).disabled(busy)
        .onAppear {
            if let data = session.automationDrafts.removeValue(forKey:root),
               let saved = try? JSONDecoder().decode(ScheduledJob.self,from:data) {
                draft = saved
                editing = true
            }
            reload()
        }
        .onDisappear {
            if editing && !busy {session.automationDrafts[root] = try? JSONEncoder().encode(draft)}
        }
    }
}
