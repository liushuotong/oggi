import SwiftUI

enum Page: String {
    case settings, chat, tools, agents, plugins, automations, files, git
    var name:String {
        switch self {
        case .settings: return tr("设置","Settings")
        case .chat: return tr("对话","Chat")
        case .tools: return tr("分析工具","Analysis tools")
        case .agents: return tr("多 Agent","Agents")
        case .plugins: return tr("插件与技能","Plugins & skills")
        case .automations: return tr("自动化","Automations")
        case .files: return tr("文件","Files")
        case .git: return "Git"
        }
    }
}

struct Console: Identifiable {
    let id = UUID()
    let root:String
    let name:String
    let command:String?
}

struct ConsoleDeck:View {
    @Binding var tabs:[Console]
    @Binding var active:UUID?
    @Binding var expanded:Bool
    let create:()->Void
    @State private var closing:Console?
    var body:some View {
        VStack(spacing:0) {
            HStack(spacing:10) {
                ScrollView(.horizontal,showsIndicators:false) {
                    HStack {
                        ForEach(tabs) { tab in
                            HStack {
                                Button(tab.name) {active = tab.id}.help(tab.root)
                                Button { closing = tab } label:{Image(systemName:"xmark").font(.caption)}
                            }.padding(7).background(Color.primary.opacity(active == tab.id ? 0.09 : 0),in:RoundedRectangle(cornerRadius:6))
                        }
                    }
                }
                Button(action:create) {Image(systemName:"plus")}
                Button {expanded.toggle()} label:{Image(systemName:expanded ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")}
                Button {active = nil; expanded = false} label:{Image(systemName:"chevron.down")}.help(tr("隐藏终端","Hide terminal"))
            }.buttonStyle(.plain).padding(.horizontal,14).frame(height:38)
            ZStack {
                ForEach(tabs) { tab in
                    TerminalPanel(root:tab.root,initialCommand:tab.command,active:active == tab.id)
                        .opacity(active == tab.id ? 1 : 0).allowsHitTesting(active == tab.id).accessibilityHidden(active != tab.id)
                }
            }
            if let tab = closing {
                HStack {
                    Text(tr("关闭会话并结束进程？","End session?")+" "+tab.name)
                    Button(tr("取消","Cancel")) {closing = nil}
                    Button(tr("关闭","Close")) {
                        tabs.removeAll {$0.id == tab.id}
                        if active == tab.id {active = tabs.last?.id}
                        if tabs.isEmpty {expanded = false}
                        closing = nil
                    }
                }.padding(10)
            }
        }
    }
}

struct AgentCenter:View {
    @EnvironmentObject var s:Session
    let go:(Page)->Void
    private var questions:[String] {
        s.assignments.map{$0.trimmingCharacters(in:.whitespacesAndNewlines)}.filter{!$0.isEmpty}
    }
    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:18) {
                HStack {
                    Text(tr("独立调查","Independent investigations")).font(.title2.bold())
                    Spacer()
                    Button(tr("恢复会话","Resume conversation")) {s.panel = .history}
                    Button(tr("新建对话","New chat")) {s.change(s.path)}.disabled(s.busy)
                }
                Text(tr("每个 Agent 独立回答一个问题，可查看当前工作区和公开文献。结果汇总到当前对话，不执行分析命令。","Each agent investigates one question using workspace information and public sources. Reports return to this conversation without running analysis commands."))
                    .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                ForEach(s.assignments.indices,id:\.self) { index in
                    VStack(alignment:.leading,spacing:7) {
                        HStack {
                            Text("Agent \(index+1)").fontWeight(.semibold)
                            Spacer()
                            if s.assignments.count > 1 {
                                Button(tr("移除","Remove")) {s.assignments.remove(at:index)}.buttonStyle(.plain)
                            }
                        }
                        TextField(tr("输入独立问题和必要背景","Enter a question and the context it needs"),text:$s.assignments[index],axis:.vertical)
                            .lineLimit(3...6).inputSurface()
                    }
                }
                HStack {
                    Button(tr("添加 Agent","Add agent")) {s.assignments.append("")}.disabled(s.assignments.count>=3)
                    Spacer()
                    Text(s.state.str("model_label")).foregroundStyle(.secondary).lineLimit(1)
                    Button(tr("开始调查","Start investigation")) {
                        let tasks=questions
                        s.assignments=["",""]
                        go(.chat)
                        s.send("desktop_agents",["tasks":tasks])
                    }.buttonStyle(.borderedProminent).disabled(questions.isEmpty || !s.connected || s.busy)
                }
                Text(tr("使用当前模型，多个请求会分别计费用量。","Uses your selected model. Each request contributes to usage.")).font(.caption).foregroundStyle(.secondary)
                if !s.chats.isEmpty {
                    Divider()
                    Text(tr("当前项目的会话","Project conversations")).font(.headline)
                    ForEach(s.chats.indices,id:\.self) {i in
                        let chat=s.chats[i]
                        Button {s.change(s.path,chat.str("id"))} label:{
                            HStack {Text(chat.str("title")).lineLimit(1); Spacer();Text(chat.str("time")).font(.caption).foregroundStyle(.secondary)}
                        }.buttonStyle(RowStyle()).disabled(s.busy)
                    }
                }
            }.padding(24)
        }
    }
}

private struct PluginInfo:Identifiable, Decodable {
    let pluginId:String
    let name:String
    let version:String?
    let installed:Bool
    let enabled:Bool
    let installPolicy:String?
    var id:String {pluginId}
    var selectable:Bool {
        Self.valid(id) && (installed || installPolicy != "NOT_AVAILABLE")
    }
    static func valid(_ id:String) -> Bool {
        id.range(of:"^[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9_][A-Za-z0-9_.-]*$",options:.regularExpression) != nil
        && !id.contains("\n")
    }
}

private struct PluginList:Decodable {
    let installed:[PluginInfo]
    let available:[PluginInfo]
}

private enum PluginAction {
    case list
    case install(String)
    case remove(String)

    var arguments:[String] {
        switch self {
        case .list:return ["plugin","list","--available","--json"]
        case .install(let id):return ["plugin","add",id,"--json"]
        case .remove(let id):return ["plugin","remove",id,"--json"]
        }
    }
    var confirmation:String {
        switch self {
        case .list:return ""
        case .install(let id):return tr("为当前用户安装 Codex 插件 ","Install the Codex plugin for this user: ") + id
        case .remove(let id):return tr("卸载当前用户的 Codex 插件 ","Remove this user's Codex plugin: ") + id
        }
    }

    enum Failure:Error {case missing, failed, invalid, timeout}
    // Dispatch arguments directly. Never log or display CLI diagnostics, remote
    // source URLs, credentials or the original marketplace response.
    func run() throws -> PluginList? {
        guard let resources = Bundle.main.resourceURL, let runtime = try? AppRuntime(resources) else {
            throw Failure.missing
        }
        let environment = ProcessInfo.processInfo.environment
        let search = (runtime.bin + ":" + (environment["PATH"] ?? "/usr/bin:/bin"))
            .split(separator:":").filter { $0.hasPrefix("/") }
        let manager = FileManager.default
        guard let executable = search.map({URL(fileURLWithPath:String($0)).appendingPathComponent("codex")})
            .first(where:{manager.isExecutableFile(atPath:$0.path)}) else {throw Failure.missing}
        let process = Process()
        process.executableURL = executable
        process.arguments = arguments
        process.currentDirectoryURL = manager.homeDirectoryForCurrentUser
        var env = environment
        env["PATH"] = search.joined(separator:":")
        env["GIT_TERMINAL_PROMPT"] = "0"
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        let pipe = Pipe()
        process.standardOutput = pipe
        try process.run()
        let timeout = DispatchWorkItem {
            if process.isRunning {process.terminate()}
        }
        DispatchQueue.global().asyncAfter(deadline:.now()+60,execute:timeout)
        defer {timeout.cancel()}
        let output = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationReason == .exit else {throw Failure.timeout}
        guard process.terminationStatus == 0 else {throw Failure.failed}
        if case .list = self {
            guard let catalog = try? JSONDecoder().decode(PluginList.self,from:output) else {
                throw Failure.invalid
            }
            return catalog
        }
        return nil
    }
}

struct PluginCenter:View {
    @State private var catalog:PluginList?
    @State private var query = ""
    @State private var installedOnly = true
    @State private var waiting = false
    @State private var action:PluginAction?
    @State private var notice = ""

    private var entries:[PluginInfo] {
        guard let catalog else {return []}
        let items = installedOnly ? catalog.installed : catalog.available
        return items.filter {query.isEmpty || $0.id.localizedCaseInsensitiveContains(query) || $0.name.localizedCaseInsensitiveContains(query)}
            .sorted {$0.name.localizedStandardCompare($1.name) == .orderedAscending}
    }

    private func request(_ operation:PluginAction) {
        guard !waiting else {return}
        action = nil
        waiting = true
        notice = ""
        Task {
            defer {waiting = false}
            do {
                let result = try await Task.detached(priority:.userInitiated) {try operation.run()}.value
                if let result {
                    catalog = result
                } else {
                    catalog = nil
                    switch operation {
                    case .install:installedOnly = true
                    case .remove:installedOnly = false
                    case .list:break
                    }
                    notice = tr("操作已完成。","Change applied.")
                    do {
                        catalog = try await Task.detached {try PluginAction.list.run()}.value
                    } catch {
                        notice += tr("目录刷新失败，请重试。"," Could not refresh the catalog. Try again.")
                    }
                }
            } catch PluginAction.Failure.missing {
                notice = tr("未找到 Codex CLI，请检查本机安装。","Codex CLI was not found. Check your installation.")
            } catch PluginAction.Failure.invalid {
                notice = tr("无法读取目录，请检查 Codex CLI 版本。","Could not read the catalog. Check your Codex CLI version.")
            } catch PluginAction.Failure.timeout {
                notice = tr("请求中断，请刷新目录核对状态。","Request interrupted. Refresh to verify the current state.")
            } catch {
                notice = tr("操作未完成，请检查连接和 Codex 登录状态。","Action failed. Check connectivity and Codex sign-in.")
            }
        }
    }

    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Picker("",selection:$installedOnly) {
                    Text(tr("已安装","Installed")).tag(true)
                    Text(tr("可安装","Available")).tag(false)
                }.pickerStyle(.segmented).labelsHidden().frame(width:220)
                Spacer()
                if waiting {ProgressView().controlSize(.small)}
                Button(catalog == nil ? tr("读取插件目录","Load catalog") : tr("刷新","Refresh")) {
                    request(.list)
                }.disabled(waiting || action != nil)
            }
            HStack {
                TextField(tr("搜索插件或输入 plugin@marketplace","Search or enter plugin@marketplace"),text:$query).inputSurface()
                if PluginInfo.valid(query) {
                    let installed = catalog?.installed.contains(where:{$0.id == query}) == true
                    Button(installed ? tr("卸载","Remove") : tr("安装","Install")) {
                        action = installed ? .remove(query) : .install(query)
                    }.disabled(!installed && catalog?.available.contains(where:{$0.id == query && !$0.selectable}) == true)
                }
            }.disabled(waiting || action != nil)
            if let action {
                HStack {
                    Text(verbatim:action.confirmation).fontWeight(.medium).textSelection(.enabled)
                    Spacer()
                    Button(tr("取消","Cancel")) {self.action = nil}
                    Button(tr("确认","Confirm")) {request(action)}.buttonStyle(.borderedProminent)
                }.padding(12).background(Color.primary.opacity(0.05),in:RoundedRectangle(cornerRadius:10))
            }
            if !notice.isEmpty {Text(notice).foregroundStyle(.secondary)}
            if !waiting && catalog == nil {
                Text(tr("读取 Codex 插件目录，查看已安装和可安装的扩展。","Load the Codex catalog to see installed and available plugins."))
                    .foregroundStyle(.secondary)
            } else if !waiting && entries.isEmpty {
                Text(tr("没有匹配的插件","No matching plugins")).foregroundStyle(.secondary)
            }
            ScrollView {
                LazyVStack(alignment:.leading,spacing:12) {
                    ForEach(entries) { item in
                        HStack {
                            VStack(alignment:.leading,spacing:5) {
                                Text(verbatim:item.name).font(.headline)
                                Text(verbatim:item.id).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                            }
                            Spacer()
                            if let version = item.version {Text(verbatim:version).foregroundStyle(.secondary)}
                            if item.installed {
                                Text(item.enabled ? tr("启用","Enabled") : tr("已停用","Disabled")).font(.caption)
                            }
                            Button(item.installed ? tr("卸载","Remove") : tr("安装","Install")) {
                                action = item.installed ? .remove(item.id) : .install(item.id)
                            }.disabled(!item.selectable || waiting || action != nil)
                        }
                        Divider()
                    }
                }
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading).padding(22)
    }
}
