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
    let root:String
    let tabs:[Console]
    let open:(String,String)->Void
    let focus:(UUID)->Void
    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:18) {
                Text(tr("在当前工作区启动独立的 Codex 会话。多个会话可并行运行，共享项目文件。","Launch independent Codex sessions in this workspace. Parallel sessions share project files.")).foregroundStyle(.secondary)
                Text(root).font(.callout.monospaced()).textSelection(.enabled)
                Button {
                    open("Agent \(tabs.count+1)","exec codex")
                } label:{Label(tr("新建 Agent","New agent"),systemImage:"plus")}.buttonStyle(.borderedProminent)
                ForEach(tabs.filter {$0.root == root && ["exec codex","codex resume","codex fork","codex agents"].contains($0.command ?? "")}) { tab in
                    Button {focus(tab.id)} label:{
                        HStack {Image(systemName:"terminal"); Text(tab.name); Spacer(); Image(systemName:"arrow.up.right")}
                    }.buttonStyle(RowStyle(selected:true))
                }
                Divider()
                ForEach([
                    (tr("会话中心","Agent command center"),"codex agents"),
                    (tr("恢复会话","Resume session"),"codex resume"),
                    (tr("从会话分支","Fork session"),"codex fork"),
                    (tr("云端任务","Cloud tasks"),"codex cloud")
                ],id:\.1) { item in
                    Button {open(item.0,item.1)} label:{
                        HStack {Text(item.0); Spacer(); Text(item.1).font(.callout.monospaced()).foregroundStyle(.secondary)}
                    }.buttonStyle(RowStyle())
                }
            }.padding(24)
        }
    }
}

private struct PluginInfo:Identifiable {
    let id:String
    let name:String
    let description:String
    let location:URL
    static func cached()->[PluginInfo] {
        let fm = FileManager.default
        let home = ProcessInfo.processInfo.environment["CODEX_HOME"].map{ URL(fileURLWithPath:$0) } ?? fm.homeDirectoryForCurrentUser.appendingPathComponent(".codex")
        func dirs(_ url:URL)->[URL] {
            (try? fm.contentsOfDirectory(at:url,includingPropertiesForKeys:nil,options:.skipsHiddenFiles)) ?? []
        }
        var entries = [PluginInfo]()
        for market in dirs(home.appendingPathComponent("plugins/cache")) {
            for folder in dirs(market) {
                for version in dirs(folder).sorted(by:{$0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedDescending}) {
                    guard let data = try? Data(contentsOf:version.appendingPathComponent(".codex-plugin/plugin.json")),
                        let obj = try? JSONSerialization.jsonObject(with:data) as? JSON else {continue}
                    entries.append(PluginInfo(id:folder.lastPathComponent+"@"+market.lastPathComponent,name:obj.str("name"),description:obj.str("description"),location:version))
                    break
                }
            }
        }
        return entries.sorted {$0.name < $1.name}
    }
}
struct PluginCenter:View {
    let open:(String,String)->Void
    @State private var entries = [PluginInfo]()
    @State private var query = ""
    @State private var action = ""
    @State private var confirm = false
    @State private var detail:URL?
    var valid:Bool {query.range(of:"^[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+$",options:.regularExpression) != nil && !query.hasPrefix("-")}
    var body:some View {
        VStack(alignment:.leading,spacing:15) {
            HStack {
                Button(tr("市场","Marketplace")) {open("Marketplace","codex plugin list --available --json")}
                Button(tr("已安装","Installed")) {open("Plugins","codex plugin list")}
                Spacer()
                Button {entries = PluginInfo.cached()} label:{Image(systemName:"arrow.clockwise")}
            }
            HStack {
                TextField(tr("搜索本地插件或输入 plugin@marketplace","Search cache or enter plugin@marketplace"),text:$query).inputSurface()
                Button(tr("安装","Install")) {action = "codex plugin add "+query; confirm = true}.disabled(!valid)
                Button(tr("卸载","Uninstall")) {action = "codex plugin remove "+query; confirm = true}.disabled(!valid)
            }
            Text(tr("本地缓存","Local cache")+" · \(entries.count)").foregroundStyle(.secondary)
            ScrollView {
                LazyVStack(alignment:.leading,spacing:12) {
                    ForEach(entries.filter {query.isEmpty || $0.id.localizedCaseInsensitiveContains(query) || $0.description.localizedCaseInsensitiveContains(query)}) { item in
                        HStack {
                            Button(item.name) { query = item.id }.buttonStyle(.plain).font(.headline)
                            Spacer()
                            Text(item.id).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                            Button {detail = detail == item.location ? nil : item.location} label:{ Image(systemName:"folder") }.buttonStyle(.plain)
                        }
                        Text(item.description).lineLimit(3).foregroundStyle(.secondary).textSelection(.enabled)
                        if detail == item.location {
                            Text(item.location.path).textSelection(.enabled)
                            Text((try? FileManager.default.contentsOfDirectory(atPath:item.location.path))?.joined(separator:"   ") ?? "").font(.caption)
                        }
                        Divider()
                    }
                }
            }
            if confirm {
                HStack {
                    Text(action).font(.body.monospaced()).textSelection(.enabled)
                    Spacer()
                    Button(tr("取消","Cancel")) {confirm = false}
                    Button(tr("执行","Run")) {confirm = false; open("Plugin",action)}
                }.padding(10)
            }
        }.padding(24).onAppear {entries = PluginInfo.cached()}
    }
}
