import SwiftUI

typealias JSON = [String:Any]
extension Dictionary where Key == String, Value == Any {
    func str(_ k:String) -> String { self[k] as? String ?? "" }
    func obj(_ k:String) -> JSON { self[k] as? JSON ?? [:] }
    func rows(_ k:String) -> [JSON] { self[k] as? [JSON] ?? [] }
}
struct Line: Identifiable {
    let id = UUID()
    let role: String
    var text: String
    var provisional = false
    var log:ActivityLog?
    var turn:Int = 0
}
enum Panel: String, Identifiable {
    case api, effort, history, folder, attachment, models
    var id: String { rawValue }
}

// One local session, using the terminal's JSONL protocol over anonymous pipes.
final class Session: ObservableObject {
    @Published var messages = [Line]()
    @Published var state = JSON()
    @Published var chats = [JSON]()
    @Published var steps = [JSON]()
    @Published var draft = ""
    @Published var greeting = Int.random(in:0..<6)
    @Published var genomes = JSON()
    @Published var libraryBusy = false
    @Published var libraryProgress = ""
    func libraryAction(_ action:String, family:String="", ids:[String]=[]) {
        guard connected, !libraryBusy || action=="cancel" else {return}
        libraryBusy=true
        libraryProgress=tr("处理中…","Working…")
        send("desktop_genomes",["action":action,"family":family,"ids":ids])
    }
    func nextGreeting() {greeting=(greeting+Int.random(in:1...5))%6}

    @Published var busy = false
    @Published var queued = 0
    @Published var connected = false
    @Published var failure = ""
    @Published var allChats = [JSON]()
    @Published var profiles = [JSON]()
    @Published var activeProfile = ""
    @Published var editingProfile = JSON()
    @Published var modelProfile = ""
    @Published var toolStatus = [String:String]()
    @Published var toolReport = JSON()
    @Published var execution = JSON()
    @Published var environmentBusy = false
    @Published var design = JSON()
    @Published var designBusy = false
    @Published var designDraft = ""
    @Published var openDesign = UUID()
    @Published var cliEvents = [JSON]()
    private var sentDesign = ""
    private var designDrafts = [String:String]()
    private var poller:Timer?
    private var lastCatalog = Date.distantPast
    func refreshHistory() {
        guard connected else {return}
        lastCatalog = Date()
        send("desktop_history",["paths":recent])
    }
    func chatAction(_ action:String,_ row:JSON,title:String = "") {
        guard !busy else {return}
        send("desktop_chat_action",["action":action,"id":row.str("id"),"source":row.str("area"),"path":row.str("path"),"title":title])
    }
    func designTurn(_ text:String) {
        guard connected && !busy else {return}
        designBusy = true
        busy = true
        designDraft = ""
        sentDesign = text
        send("desktop_design_turn",["message":text])
    }
    func cancelDesign() {send("cancel_current_turn")}
    func prepareWorkflow(nodes:[JSON]?=nil) {
        guard !busy, !design.isEmpty || nodes != nil else {return}
        guard draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {
            failure = tr("请先处理对话里未发送的草稿。","Finish your unsent chat draft first.")
            return
        }
        var input = design.filter { !["discussion","reply"].contains($0.key) }
        if let nodes {input["nodes"]=nodes}
        if let data = try? JSONSerialization.data(withJSONObject:input,options:[.sortedKeys]) {
            draft = "/workflow " + tr("根据以下方案生成待审核步骤，请先核对文件和缺失信息。","Prepare steps for review, checking files and missing inputs first. ") + String(decoding:data,as:UTF8.self)
            chatOpened = UUID()
        }
    }
    func providerAction(_ kind:String,_ data:JSON) {
        guard !savingAPI && !busy && connected else {return}
        savingAPI = true
        settingsNotice = ""
        send("desktop_"+kind+"_profile",data)
    }
    func editProfile(_ row:JSON = [:]) {
        editingProfile = row
        setting("/api")
    }
    func chooseEnvironment(_ mode:String) {
        guard !busy && connected && !environmentBusy else {return}
        environmentBusy = true
        send("desktop_environment",["choice":mode])
    }
    @Published var panel: Panel?
    @Published var menu = JSON()
    @Published var options = [JSON]()
    @Published var loading = false
    @Published var models = [String]()
    @Published var provider = ""
    @Published var warning = ""
    @Published var recent = UserDefaults.standard.stringArray(forKey:"folders") ?? []
    @Published var inspector = false
    @Published var instructions = JSON()
    @Published var settingsDetail = false
    @Published var assignments = ["",""]
    @Published var settingsNotice = ""
    @Published var savingAPI = false
    @Published var changingSetting = false
    func setting(_ cmd:String) {
        guard connected && !busy && !changingSetting else {return}
        settingsNotice = ""
        changingSetting = true
        send("desktop_settings",["command":cmd])
    }
    @Published var info = JSON()
    @Published var tbPlugins = JSON()
    @Published var tbLoading = false
    func tbAction(_ action:String, _ value:String = "") {
        guard connected && !tbLoading else {return}
        tbLoading = true
        send("desktop_tbtools", ["action":action,"value":value])
    }
    @Published var infoLoading = false
    @Published var chatOpened = UUID()
    @Published var requestedChat = UUID()
    private var infoRequest = ""
    private var restoring = false
    var gitDrafts = [String:(String,String,String)]()
    var automationDrafts = [String:Data]()
    private var drafts = [String:String]()
    @Published var unsent = [String:String]()
    private var recentChats = [String:String]()

    func inspect(_ section:String, _ name:String = "") {
        infoRequest = UUID().uuidString
        infoLoading = true
        info = [:]
        send(section == "codex" ? "desktop_codex" : "desktop_info",
             ["section":section,"name":name,"request":infoRequest])
    }
    func resumeWorkspace(_ folder:String) {
        let saved = recentChats[folder] ?? "new"
        change(folder,saved)
    }
    func rememberDraft() {
        if !current.isEmpty {
            drafts[current] = draft.isEmpty ? nil : draft
            if !chats.contains(where:{$0.str("id") == current}) && !draft.isEmpty {unsent[path] = draft}
        }
    }
    var instructionDrafts = [String:(text:String,original:Data?)]()
    private var activeTurn = 0
    private var turnStart = Date()

    private func finishActivity() {
        if let i = messages.lastIndex(where: {$0.log?.turn == activeTurn}) {
            messages[i].log?.end = Date()
        }
    }
    private func record(_ event:String,_ p:JSON) {
        let turn = p["turn_id"] as? Int ?? activeTurn
        if let i = messages.lastIndex(where: {$0.log?.turn == turn}) {
            messages[i].log?.update(event,p)
        } else {
            var log = ActivityLog(turn:turn,start:turnStart)
            log.update(event,p)
            let pos = messages.firstIndex { $0.role == "user" && $0.turn > turn } ?? messages.count
            messages.insert(Line(role:"activity",text:"",log:log,turn:turn),at:pos)
        }
    }
    var path: String { state.obj("session").str("workspace") }
    var current: String { state.obj("session").str("session_id") }
    var title: String { chats.first { $0.str("id") == current }?.str("title") ?? messages.first(where: {$0.role == "user"})?.text ?? tr("新对话","New chat") }
    private var process = Process()
    private var input = Pipe()
    private let writes = DispatchQueue(label:"oggi.input")
    @Published var typing:Typing?
    private var timer:Timer?
    private var stopping = false
    private var animated:Bool { UserDefaults.standard.object(forKey:"animateAnswers") as? Bool ?? true }

    private func startTimer() {
        guard timer == nil else {return}
        let timer = Timer(timeInterval:0.023,repeats:true) { [weak self] tick in
            guard let self else {tick.invalidate();return}
            self.render()
        }
        self.timer = timer
        RunLoop.main.add(timer,forMode:.common)
    }
    private func render(skip:Bool = false) {
        guard var t = typing, let i = messages.lastIndex(where:{$0.id == t.lineID}) else {
            clearTyping()
            return
        }
        if skip || !animated {
            t.displayed += t.pending
            t.pending = ""
        } else {t.tick()}
        messages[i].text = t.displayed
        if t.pending.isEmpty {
            timer?.invalidate()
            timer = nil
            if t.final {
                messages[i].provisional = false
                typing = nil
                return
            }
        }
        typing = t
    }
    func reveal() {render(skip:true)}
    private func clearTyping() {
        timer?.invalidate()
        timer = nil
        typing = nil
    }
    private func answer(_ text:String,turn:Int,final:Bool) {
        if typing?.turn != turn || typing?.final == true {
            if typing != nil {reveal()}
            let line = Line(role:"agent",text:"",provisional:true,turn:turn)
            let pos = messages.firstIndex { $0.role == "user" && $0.turn > turn } ?? messages.count
            messages.insert(line,at:pos)
            typing = Typing(lineID:line.id,turn:turn)
        }
        if final {typing?.commit(text)} else {typing?.pending += text}
        if !animated || text.isEmpty {reveal()} else {startTimer()}
    }
    private func discardPartial() {
        guard let current = typing, !current.final else {return}
        messages.removeAll {$0.id == current.lineID}
        clearTyping()
    }
    private var hideNotice = false

    func retry() {
        guard !process.isRunning else {return}
        process = Process()
        input = Pipe()
        failure = ""
        start()
    }
    func start() {
        guard process.executableURL == nil else { return }
        let root = Bundle.main.resourceURL!
        do {
            let config = try AppRuntime(root)
            let folders = recent
            let folder = folders.first(where: { FileManager.default.isReadableFile(atPath:$0) && URL(fileURLWithPath:$0).hasDirectoryPath }) ?? config.folder
            if config.bundled && folder == config.folder {
                try FileManager.default.createDirectory(at:URL(fileURLWithPath:folder,isDirectory:true),withIntermediateDirectories:true)
            }
            let startup = try JSONSerialization.data(withJSONObject:["workspace":folder,"desktop":true] as JSON)
            process.executableURL = URL(fileURLWithPath:config.python)
            process.currentDirectoryURL = root
            process.arguments = ["-B","-m","oggi.agents.tui_bridge","--startup-config",String(decoding:startup,as:UTF8.self)]
            var env = ProcessInfo.processInfo.environment
            if config.bundled {
                env.removeValue(forKey:"PYTHONHOME")
                env["PYTHONNOUSERSITE"] = "1"
                env["PYTHONSAFEPATH"] = "1"
                env["PYTHONDONTWRITEBYTECODE"] = "1"
                env["OGGI_AGENT_TUI_BIN"] = root.deletingLastPathComponent().appendingPathComponent("MacOS/oggi-agents-tui").path
            }
            env["PYTHONPATH"] = root.path
            env["PATH"] = config.bin + ":" + (env["PATH"] ?? "/usr/bin:/bin")
            process.environment = env
            let out = Pipe()
            process.standardInput = input
            process.standardOutput = out
            process.standardError = FileHandle.nullDevice
            try process.run()
            DispatchQueue.global(qos:.userInitiated).async {
                let file = out.fileHandleForReading
                var buffer = Data()
                while true {
                    let chunk = file.availableData
                    if chunk.isEmpty { break }
                    buffer.append(chunk)
                    while let i = buffer.firstIndex(of:10) {
                        let data = buffer[..<i]
                        buffer.removeSubrange(...i)
                        if let event = try? JSONSerialization.jsonObject(with:data) as? JSON {
                            DispatchQueue.main.async { self.receive(event) }
                        }
                    }
                }
                DispatchQueue.main.async {
                    self.connected = false
                    if !self.stopping { self.designBusy = false; self.busy = false; self.changingSetting = false; self.savingAPI = false; self.failure = tr("本地会话已断开，请检查 oggi 环境并重新打开应用。","Session disconnected. Check the oggi environment and reopen the app.") }
                }
            }
            send("refresh_state")
            send("desktop_auto_title",["enabled":UserDefaults.standard.bool(forKey:"autoTitle")])
            send("desktop_profiles")
            send("desktop_tool_status")
            poller?.invalidate()
            poller = Timer.scheduledTimer(withTimeInterval:2,repeats:true) { [weak self] timer in
                guard let self else {timer.invalidate();return}
                if self.connected && !self.busy {
                    self.send("desktop_poll")
                    if Date().timeIntervalSince(self.lastCatalog) >= 12 {self.refreshHistory()}
                }
            }
        } catch {
            failure = error.localizedDescription
        }
    }

    func send(_ command:String, _ payload:JSON = [:]) {
        guard process.isRunning, var data = try? JSONSerialization.data(withJSONObject:["command_type":command,"payload":payload]) else {return}
        data.append(10)
        let packet = data
        writes.async { try? self.input.fileHandleForWriting.write(contentsOf:packet) }
    }
    func stop() {
        clearTyping()
        poller?.invalidate()
        stopping = true
        send("shutdown")
        writes.sync { try? input.fileHandleForWriting.close() }
    }
    func submit(_ text:String) {
        let t = text.trimmingCharacters(in:.whitespacesAndNewlines)
        guard connected, !t.isEmpty else {return}
        if ["/login","/login new","/login again"].contains(t) {
            messages.append(Line(role:"agent",text:tr("在设置中使用本机 Codex 账户或配置 API。","Use the local Codex account or configure an API in Settings.")))
            return
        }
        if t == "/workspace" || t == "/cd" { browse(); return }
        if t == "/api" {editProfile();return}
        if t == "/model" {panel = .models; send("desktop_profiles");return}
        if t == "/resume" { panel = .history; return }
        if t == "/new" { change(path); return }
        send("submit_user_turn",["message":t])
    }
    func change(_ folder:String, _ id:String = "new") {
        guard connected, !busy else {return}
        if id == "new" {nextGreeting()}
        if folder == path && !recent.contains(path) {
            recent.insert(path,at:0)
            UserDefaults.standard.set(recent,forKey:"folders")
            refreshHistory()
        }
        if folder == path && id == current {
            panel = nil
            if design.isEmpty {chatOpened = UUID()} else {openDesign = UUID()}
            return
        }
        rememberDraft()
        if folder != path {
            recentChats[path] = chats.contains(where:{$0.str("id") == current}) ? current : nil
        }
        panel = nil
        send("switch_chat",["path":folder,"id":id])
    }
    func browse(files:Bool = false) {
        panel = files ? .attachment : .folder
    }
    func loadModels() {
        let profile = menu.obj("profiles").obj(provider)
        models = profile["models"] as? [String] ?? []
        guard !profile.isEmpty else {return}
        warning = ""
        loading = true
        send("list_model_choices",["provider":provider,"refresh":true])
    }
    private func noticeText(_ text:String) -> String {
        text.replacingOccurrences(of:#"\bOGGI\b"#,with:"oggi",options:.regularExpression)
    }
    func receive(_ event:JSON) {
        let p = event.obj("payload")
        switch event.str("event_type") {
        case "settings_notice":settingsNotice = noticeText(p.str("text"))
        case "settings_finished":changingSetting = false
        case "genome_progress": libraryProgress=p.str("text")
        case "genome_library":
            libraryBusy=false
            genomes=p
            libraryProgress=p["cancelled"] as? Bool == true ? tr("已停止","Stopped") : ""
            if !p.str("error").isEmpty {failure=p.str("error")}
        case "desktop_tbtools":
            tbLoading = false
            if p.str("error").isEmpty {tbPlugins = p} else {failure = p.str("error")}
        case "desktop_info":
            if p.str("request") == infoRequest {
                if !p.str("error").isEmpty {failure = p.str("error")}
                if !p.obj("execution").isEmpty {execution = p.obj("execution")}
                infoLoading = false
                info = p
                for key in ["text","error"] where !p.str(key).isEmpty {
                    info[key] = noticeText(p.str(key))
                }
            }
        case "desktop_history": allChats = p.rows("items").filter {recent.contains($0.str("path"))}
        case "desktop_chat_records":
            refreshHistory()
            if ["trash","archive"].contains(p.str("action")) {
                recentChats.removeValue(forKey:p.str("path"))
            }
        case "desktop_tool_status":toolStatus = p as? [String:String] ?? [:]
        case "desktop_tool_report":
            toolReport = p
            if p["appended"] as? Bool == true {inspector = true; chatOpened = UUID()}
        case "desktop_environment":
            execution = p
            environmentBusy = false
            send("desktop_tool_status")
            inspect("diagnostics")
        case "desktop_link_events":
            cliEvents = Array((cliEvents+p.rows("events")).suffix(64))
            refreshHistory()
        case "desktop_design":
            design = p
            sentDesign = ""
        case "desktop_design_done":
            if designDraft.isEmpty {designDraft = sentDesign}
            sentDesign = ""
            busy = false
            designBusy = false
        case "desktop_error":
            environmentBusy = false
            failure = p.str("message")
        case "provider_profiles":
            profiles = p.rows("items")
            activeProfile = p.str("active")
            if !p.str("notice").isEmpty {
                savingAPI = false
                switch p.str("notice") {
                case "saved": panel = .models; settingsNotice = tr("已保存。点击启用来切换配置。","Saved. Select Use to switch connections.")
                case "switched": settingsNotice = tr("已切换连接","Connection switched")
                case "deleted": settingsNotice = tr("已删除配置","Connection removed")
                default:break
                }
            }
        case "instruction_files": instructions = p
        case "state_snapshot":
            let previousPath = path
            let first = !connected || path != p.obj("session").str("workspace") || current != p.obj("session").str("session_id")
            connected = true
            state = p
            steps = p.obj("planbox").rows("items")
            if restoring {
                designDraft = designDrafts[current] ?? ""
                restoring = false
                draft = drafts.removeValue(forKey:current) ?? ""
                if path != previousPath && draft.isEmpty && !messages.contains(where:{$0.role == "user"}) {
                    draft = unsent.removeValue(forKey:path) ?? ""
                }
                if design.isEmpty {chatOpened = UUID()} else {openDesign = UUID()}
            }
            if first {
                if previousPath != path {cliEvents = []}
                instructions = [:]
                recent = [path] + recent.filter { URL(fileURLWithPath:$0).resolvingSymlinksInPath().path != path }.prefix(19)
                UserDefaults.standard.set(recent,forKey:"folders")
                if !busy { send("list_chats",["path":path]) }
            }
        case "chats_open":
            if p.str("path") == path { chats = p.rows("chats"); refreshHistory() }
        case "workspace_open": browse()
        case "turn_started":
            finishActivity()
            activeTurn = p["turn_id"] as? Int ?? 0
            turnStart = Date()
            if typing?.final == true {reveal()}
            busy = true
        case "answer_delta":
            answer(p.str("text"),turn:p["turn_id"] as? Int ?? 0,final:false)
        case "answer_reset": discardPartial()
        case "turn_completed":
            finishActivity()
            discardPartial()
            busy = false
            queued = 0
            send("refresh_state")
            send("list_chats",["path":path])
        case "queued_input_update": queued = p["count"] as? Int ?? 0
        case "transcript_reset":
            rememberDraft()
            designDrafts[current] = designDraft
            design = [:]
            restoring = true
            clearTyping()
            messages = []
            draft = ""
            hideNotice = true
        case "transcript_delta":
            let item = p.obj("item")
            let text = item.str("text")
            if item.str("role") == "user" && ["/model","/api","/effort"].contains(text) && p["restored"] as? Bool != true {return}
            if hideNotice && p["restored"] as? Bool != true {
                hideNotice = false
                if text == "New conversation" || text.hasPrefix("Resumed · ") {return}
            }
            let notice = item.str("role") == "agent" && item.str("item_type").isEmpty
            let turn = p["turn_id"] as? Int ?? 0
            if item.str("role") == "agent" && p["restored"] as? Bool != true && turn > 0
                && (typing?.turn == turn || item.str("item_type") == "markdown" || text.count > 24) {
                answer(notice ? noticeText(text) : text,turn:turn,final:true)
            } else {
                let line = Line(role:item.str("role"),text:notice ? noticeText(text) : text,turn:turn)
                if turn > 0, let index = messages.firstIndex(where:{$0.role == "user" && $0.turn > turn}) {
                    messages.insert(line,at:index)
                } else { messages.append(line) }
            }
        case "thinking_delta","execution_detail":
            record(event.str("event_type"),p)
        case "progress_delta":
            if p.str("phase") == "waiting" {discardPartial()}
            let hasCall = messages.last(where:{$0.log?.turn == activeTurn})?.log?.items.contains(where:{$0.elapsed != nil}) ?? false
            if !hasCall || !["tool","tool_ok","tool_error","tool_warn"].contains(p.str("phase")) {
                record("progress_delta",p)
            }
        case "error","soft_interrupt_ack":
            discardPartial()
            let role = event.str("event_type") == "error" ? "error" : "progress"
            if role == "error" {failure = noticeText(p.str("message")); if busy {record("error",p)}}
            else {messages.append(Line(role:role,text:noticeText(p.str("message"))))}
        case "markdown_document": messages.append(Line(role:"agent",text:p.str("title")+"\n\n"+p.str("text")))
        case "planbox_update": steps = p.rows("items")
        case "api_open":
            menu = p
            provider = p.str("provider")
            warning = ""
            models = []
            if p["model_only"] as? Bool == true {
                panel = .models
                send("desktop_profiles")
            } else { panel = .api }
        case "api_saved":
            savingAPI = false
            settingsNotice = tr("模型设置已保存","Model settings saved")
            panel = nil
        case "api_error": savingAPI = false; loading = false; failure = p.str("message")
        case "model_choices":
            if !p.str("profile_id").isEmpty {
                if p.str("profile_id") == modelProfile {
                    loading = false
                    models = p["models"] as? [String] ?? []
                }
            } else if p.str("provider") == provider {
                loading = false
                if let ids = p["models"] as? [String] {
                    models = ids.reduce(into:models) { if !$0.contains($1) { $0.append($1) } }
                }
                warning = p.str("error")
            }
        case "command_palette_update":
            options = p.obj("completion").rows("items")
            if !options.isEmpty { panel = .effort }
        case "exit": NSApp.terminate(nil)
        default: break
        }
    }
}
