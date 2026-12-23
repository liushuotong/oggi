import SwiftUI
import Combine

enum WorkspaceAction:CaseIterable {
    case files, tui, git, terminal, plan
    var name:String {
        switch self {
        case .files: return Page.files.name
        case .tui: return "oggi TUI"
        case .git: return "Git"
        case .terminal: return tr("终端","Terminal")
        case .plan: return tr("分析计划","Analysis plan")
        }
    }
    static let actions = PassthroughSubject<WorkspaceAction,Never>()
}

let ink = Color.primary

private struct InterfaceMotion<Value:Equatable>: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @AppStorage("interfaceMotion") private var enabled = true
    let value:Value
    func body(content:Content) -> some View {
        content.animation(enabled && !reduceMotion ? .easeInOut(duration:0.18) : nil,value:value)
    }
}

extension View {
    func interfaceMotion<Value:Equatable>(_ value:Value) -> some View {
        modifier(InterfaceMotion(value:value))
    }
}

@main struct DesktopApp: App {
    @AppStorage("language") private var language = "zh"
    @StateObject private var session = Session()
    var body: some Scene {
        Window("oggi",id:"oggi") {
            Workbench().environmentObject(session)
                .frame(minWidth:890,minHeight:600)
                .onAppear { session.start(); NSApp.activate(ignoringOtherApps:true) }
                .onReceive(NotificationCenter.default.publisher(for:NSApplication.willTerminateNotification)) { _ in session.stop() }
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width:1150,height:760)
        .commands {
            CommandMenu(tr("工作区","Workspace")) {
                ForEach(WorkspaceAction.allCases,id:\.self) { action in
                    if action == .terminal {
                        Button(action.name) { WorkspaceAction.actions.send(action) }.keyboardShortcut("\u{60}",modifiers:.command)
                    } else {
                        Button(action.name) { WorkspaceAction.actions.send(action) }
                    }
                }.disabled(!session.connected)
            }
            CommandGroup(replacing:.newItem) {
                let _ = language
                Button(tr("新对话","New chat")) { session.change(session.path) }.keyboardShortcut("n").disabled(session.busy)
                Button(tr("打开工作区…","Open workspace…")) { session.browse() }.keyboardShortcut("o").disabled(session.busy)
                Button(tr("保存对话","Save chat")) { session.submit("/save") }.keyboardShortcut("s")
            }
        }
    }
}

struct RowStyle: ButtonStyle {
    var selected = false
    @State private var hover = false
    func makeBody(configuration:Configuration) -> some View {
        configuration.label.padding(.horizontal,10).frame(maxWidth:.infinity, minHeight:34, alignment:.leading)
            .contentShape(Rectangle())
            .background(Color.primary.opacity(selected || configuration.isPressed ? 0.085 : hover ? 0.045 : 0),in:RoundedRectangle(cornerRadius:8))
            .onHover { hover = $0 }
    }
}
struct Workbench: View {
    @EnvironmentObject var s: Session
    @Environment(\.colorScheme) var scheme
    @AppStorage("appearance") private var appearance = "auto"
    @AppStorage("language") private var language = "zh"
    @AppStorage("enterSend") private var enterSend = true
    @AppStorage("fontSize") private var fontSize = 15.0
    @State private var contextVisible = false
    @State private var sidebar = true
    private var greeting:String {
        [tr("你好，今天想研究什么？","Hello. What would you like to explore today?"),
         tr("今天，想从哪个问题开始？","What question shall we start with today?"),
         tr("欢迎回来，今天有什么新想法？","Welcome back. What’s on your mind?"),
         tr("有了新发现？一起看看。","Found something interesting? Let’s take a look."),
         tr("先从一个小问题开始吧。","Let’s start with one small question."),
         tr("今天的数据里，藏着什么线索？","What clues are in today’s data?")][s.greeting]
    }
    @State private var page = Page.chat
    @State private var trail = [Page]()
    @State private var topic:Topic?
    @State private var tabs = [Console]()
    @State private var active:UUID?
    @State private var expanded = false
    @State private var automationTab = "design"
    @FocusState private var writing:Bool
    var empty:Bool { s.messages.isEmpty }
    var paper:Color { scheme == .dark ? Color(white:0.105) : .white }
    var body: some View {
        HStack(spacing:0) {
            if sidebar {
                navigation.frame(width:226).background(Color.primary.opacity(0.032))
                    .transition(.move(edge:.leading).combined(with:.opacity))
                Divider().ignoresSafeArea(.container, edges:.top)
            }
            VStack(spacing:0) {
                if !sidebar || expanded || (!s.settingsDetail && s.panel != .history && s.panel != .folder && s.panel != .attachment && (page != .chat || !empty)) {
                    header
                }
                if !expanded {
                    HStack(spacing:0) {
                        content.interfaceMotion(page).interfaceMotion(automationTab)
                        if s.inspector && s.panel == nil && page == .chat { Divider(); inspector.frame(width:256) }
                    }.frame(maxWidth:.infinity,maxHeight:.infinity)
                }
                if !tabs.isEmpty {
                    Divider()
                    ConsoleDeck(tabs:$tabs,active:$active,expanded:$expanded) { launch("Shell",nil) }
                        .frame(height:active == nil ? 0 : expanded ? nil : 242)
                        .clipped().opacity(active == nil ? 0 : 1).accessibilityHidden(active == nil)
                }
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
        }
        .interfaceMotion(sidebar)
        .overlay { if s.panel == .history {ChatSearch().transition(.scale(scale:0.985).combined(with:.opacity))} }
        .interfaceMotion(s.panel == .history)
        .alert(s.connected ? tr("操作未完成","Could not complete the action") : tr("无法启动本地会话","Unable to start local session"),isPresented:Binding(get:{!s.failure.isEmpty},set:{if !$0 {s.failure=""}})) {
            if !s.connected {
                Button(tr("重试","Retry")) {s.retry()}
                Button(tr("选择工作区","Choose workspace")) {s.browse()}
            }
            Button(tr("关闭","Close"),role:.cancel){}
        } message:{Text(verbatim:s.failure)}
        .background(paper).tint(ink).saturation(page == .files ? 1 : 0)
        .preferredColorScheme(appearance == "auto" ? nil : appearance == "dark" ? .dark : .light)
        .environment(\.locale,Locale(identifier:language))
        .onReceive(WorkspaceAction.actions, perform:performAction)
        .onChange(of:s.panel) { _,panel in
            if panel == .history {s.refreshHistory()}
            if panel != nil {expanded = false; active = nil; writing = false}
            if panel == .models || panel == .api || panel == .effort {page = .settings}
        }
        .onChange(of:s.connected) { _,ready in writing = ready }
        .interfaceMotion(contextVisible)
        .onChange(of:s.current) {_,_ in contextVisible=false}
        .onChange(of:page) {_,_ in contextVisible=false}
        .onChange(of:s.requestedChat) { _,_ in go(.chat) }
        .onChange(of:s.chatOpened) { _,_ in go(.chat) }
        .onChange(of:s.openDesign) { _,_ in automationTab = "design"; go(.automations) }
    }
    func go(_ target:Page) {
        s.panel = nil
        s.settingsDetail = false
        expanded = false
        active = nil
        if target == .chat {trail.removeAll()}
        else if target != page {
            if let prior = trail.lastIndex(of:target) {trail.removeSubrange(prior...)}
            else {trail.append(page)}
        }
        page = target
        writing = target == .chat
    }
    func launch(_ name:String,_ command:String?) {
        let tab = Console(root:s.path,name:name,command:command)
        tabs.append(tab)
        active = tab.id
        expanded = command != nil
        writing = false
    }
    @ViewBuilder var content:some View {
        if s.panel == .folder || s.panel == .attachment {
            InlineBrowser(root:s.path.isEmpty ? NSHomeDirectory() : s.path,foldersOnly:s.panel == .folder,workspacePicker:s.panel == .folder,select:{ url in
                if !s.connected {
                    s.recent = [url.path] + s.recent.filter {$0 != url.path}
                    s.panel = nil
                    s.retry()
                } else if s.panel == .folder {s.change(url.path)}
                else {s.draft += " \"" + url.path + "\""; go(.chat)}
            },cancel:{s.panel = nil})
        } else { mainPage }
    }
    @ViewBuilder var mainPage:some View {
        switch page {
        case .chat: chat
        case .settings: SettingsPage(go:go)
        case .tools: BioTools(root:s.path,topic:$topic).id(s.path)
        case .files:
            FilesPanel(root:s.path) { path in
                s.draft += " \"" + path + "\""
                go(.chat)
            }.id(s.path).padding(16)
        case .git: GitPanel(root:s.path).id(s.path).padding(16)
        case .automations:
            VStack(alignment:.leading,spacing:18) {
                Picker("",selection:$automationTab) {
                    Text(tr("流程设计","Workflow designer")).tag("design")
                    Text(tr("插件调用","Plugins")).tag("plugins")
                    Text(tr("定时任务","Scheduled tasks")).tag("schedule")
                }.pickerStyle(.segmented).labelsHidden().frame(maxWidth:420,alignment:.leading)
                if automationTab == "schedule" {AutomationsPanel(root:s.path).id(s.path)}
                else if automationTab == "plugins" {TBtoolsPage(automation:true, go:go).id(s.current)}
                else {FamilyDesign().id(s.current).frame(maxWidth:.infinity,maxHeight:.infinity)}
            }.padding(.horizontal,24).padding(.top,6).padding(.bottom,22)
        case .plugins: LibraryPage(go:go)
        case .agents:
            AgentCenter(go:go)
        }
    }
    var chat:some View {
            VStack(spacing:0) {
                if empty {
                    Text(greeting).font(.system(size:26,weight:.medium))
                        .multilineTextAlignment(.center).padding(.horizontal,30)
                        .id(s.greeting).transition(.opacity).interfaceMotion(s.greeting)
                        .frame(maxWidth:.infinity,maxHeight:.infinity)
                } else { transcript }
                if s.typing?.final == true {
                    Button(tr("显示全文","Show full answer")) {s.reveal()}.buttonStyle(.plain).foregroundStyle(.secondary).padding(5)
                }
                if s.busy {
                    HStack {
                        ProgressView().controlSize(.small)
                        Text(s.queued > 0 ? tr("处理中 · 排队","Working · queued")+" \(s.queued)" : tr("处理中","Working")).foregroundStyle(.secondary)
                        Button(tr("停止","Stop")) { s.send("cancel_current_turn") }
                    }.padding(6)
                }
                if contextVisible {ContextDetails(close:{contextVisible=false}).frame(maxWidth:520).padding(.horizontal,24).padding(.bottom,10)}
                composer.frame(maxWidth:760).padding(.horizontal,28).padding(.bottom,22)
            }.frame(maxWidth:.infinity,maxHeight:.infinity)

    }
    func nav(_ target:Page,_ icon:String) -> some View {
        Button { topic = nil; go(target) } label:{Label(target.name,systemImage:icon)}.buttonStyle(RowStyle(selected:page == target && !expanded && s.panel == nil))
    }
    var navigation: some View {
        VStack(alignment:.leading,spacing:4) {
            HStack {
                Spacer()
                Button { sidebar = false } label:{Image(systemName:"sidebar.left")}.help(tr("隐藏侧栏","Hide sidebar"))
            }.padding(.trailing,10).frame(height:38)
            Button { if !empty || !s.draft.isEmpty || !s.design.isEmpty {s.change(s.path)} else {s.nextGreeting()}; go(.chat) } label:{ Label(tr("新建对话","New chat"),systemImage:"square.and.pencil") }
                .buttonStyle(RowStyle(selected:page == .chat && empty && !expanded && s.panel == nil)).disabled(s.busy)
            nav(.automations,"clock.arrow.circlepath")
            Button { s.panel = .history } label:{Label(tr("搜索","Search"),systemImage:"magnifyingglass")}.buttonStyle(RowStyle(selected:s.panel == .history)).keyboardShortcut("f")
            ProjectSidebar().frame(maxHeight:.infinity,alignment:.top)
            Divider()
            Button {sidebar = true; go(.settings)} label:{
                Label(Page.settings.name,systemImage:"gearshape")
            }.buttonStyle(RowStyle(selected:page == .settings)).keyboardShortcut(",",modifiers:.command)
        }.buttonStyle(.plain).padding(.horizontal,11).padding(.bottom,11)
    }
    var header: some View {
        HStack(spacing:15) {
            if !sidebar { Button {sidebar = true} label:{Image(systemName:"sidebar.left")}.padding(.leading,72) }
            if expanded, let tab = tabs.first(where:{$0.id == active}) {
                Button {active = nil; expanded = false} label:{Label(tr("返回","Back"),systemImage:"chevron.left")}
                    .keyboardShortcut("[",modifiers:.command)
                Text(tab.name).fontWeight(.medium)
            } else if s.panel == nil && !s.settingsDetail {
                if page != .chat {
                    let previous = trail.last ?? .chat
                    Button {go(previous)} label:{
                        Label(tr("返回","Back to ")+previous.name,systemImage:"chevron.left")
                    }.keyboardShortcut("[",modifiers:.command)
                    Text(page.name).fontWeight(.medium)
                } else if !empty { Text(s.title).fontWeight(.medium).lineLimit(1) }
            }
            Spacer()
        }.buttonStyle(.plain).foregroundStyle(.secondary).padding(.horizontal,21).frame(height:46)
    }
    private func performAction(_ action:WorkspaceAction) {
        switch action {
        case .files: go(page == .files ? .chat : .files)
        case .git: go(page == .git ? .chat : .git)
        case .plan:
            let show = page != .chat || s.panel != nil || !s.inspector
            go(.chat)
            s.inspector = show
        case .terminal:
            if active != nil {active = nil; expanded = false}
            else if let tab = tabs.last(where:{$0.root == s.path && $0.command == nil}) {active = tab.id}
            else {launch("Shell",nil)}
        case .tui:
            if let tab = tabs.first(where:{$0.root == s.path && $0.name == "oggi TUI"}) {
                if active == tab.id && expanded {active = nil; expanded = false}
                else {active = tab.id; expanded = true}
                return
            }
            let path = Bundle.main.resourceURL!.appendingPathComponent("oggi-tui").path
            launch("oggi TUI","exec " + "'" + path.replacingOccurrences(of:"'",with:"'\\''") + "' --link")
        }
    }
    var inspector: some View {
        VStack(alignment:.leading,spacing:16) {
            HStack {
                Text(tr("分析计划","Plan")).font(.headline)
                Spacer()
                Button {s.inspector = false} label:{Image(systemName:"xmark")}.buttonStyle(.plain)
            }
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    if !s.cliEvents.isEmpty {
                        Text(tr("命令行活动","CLI activity")).font(.headline)
                        ForEach(s.cliEvents.indices.reversed(),id:\.self) { i in
                            let event = s.cliEvents[i]
                            Text(event.str("tool")+" · "+event.str("status")+"  "+event.str("time")).font(.caption)
                        }
                        Divider()
                    }
                    if s.steps.isEmpty { Text(tr("输入 /workflow 和分析目标以生成步骤。","Enter /workflow followed by your goal to draft a plan.")).foregroundStyle(.secondary) }
                    ForEach(s.steps.indices,id:\.self) { i in
                        let step = s.steps[i]
                        Text("\(i+1)    "+step.str("status")).foregroundStyle(ink)
                        Text(step.str("label")).font(.system(.caption,design:.monospaced)).textSelection(.enabled)
                        Divider()
                    }
                }
            }
            Text(s.state.str("run_status"))
            HStack {
                Button(tr("检查","Check")) { s.submit("/check") }
                Button(tr("查看结果","Results")) { s.submit("/results") }
                Button(tr("执行…","Run…")) { s.draft = "/run"; writing = true }.disabled(s.steps.isEmpty || !s.draft.isEmpty)
            }.disabled(s.busy)
        }.padding(16)
    }
    var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing:19) {
                    ForEach(s.messages) { line in MessageView(line:line) }
                    Color.clear.frame(height:1).id("end")
                }.frame(maxWidth:720).padding(.horizontal,32).padding(.vertical,18).frame(maxWidth:.infinity)
            }
            .onChange(of:s.typing?.displayed.utf8.count) { _,_ in
                if s.typing?.lineID == s.messages.last?.id {proxy.scrollTo("end",anchor:.bottom)}
            }
            .onChange(of:s.messages.count,initial:true) { _,_ in proxy.scrollTo("end",anchor:.bottom) }
        }
    }
    var suggestions:[JSON] {
        guard s.draft.hasPrefix("/"), !s.draft.contains(" ") else {return []}
        return s.state.rows("commands").filter { $0.str("usage").hasPrefix(s.draft) && $0.str("usage") != s.draft }
    }
    var composer: some View {
        VStack(spacing:10) {
            if !suggestions.isEmpty {
                ScrollView {
                    VStack(spacing:0) {
                        ForEach(suggestions.indices,id:\.self) { i in
                            let opt = suggestions[i]
                            Button { s.draft = opt.str("insert_text"); writing = true } label:{
                                HStack { Text(opt.str("usage")).frame(width:98,alignment:.leading); Text(opt.str("description")).foregroundStyle(.secondary).lineLimit(1) }
                            }.buttonStyle(RowStyle())
                        }
                    }
                }.frame(height:min(165,CGFloat(suggestions.count)*34))
                Divider()
            }
            TextField(tr("用中文或英文描述任务，输入 / 查看命令","Ask in English or Chinese, or type / for commands"),text:$s.draft,axis:.vertical)
                .textFieldStyle(.plain).font(.system(size:fontSize+1)).lineLimit(2...7).focused($writing)
                .padding(.horizontal,5).padding(.top,6)
                .onKeyPress(keys: [.return]) { key in
                    if !key.modifiers.isEmpty || !enterSend { return .ignored }
                    deliver(); return .handled
                }
            HStack(spacing:13) {
                Button { s.browse(files:true) } label:{Image(systemName:"plus").font(.system(size:16))}.help(tr("插入本地文件或目录路径","Insert local file or folder path"))
                Button { s.browse() } label:{
                    Label(URL(fileURLWithPath:s.path).lastPathComponent,systemImage:"folder").lineLimit(1).truncationMode(.middle)
                }.help(s.path).disabled(s.busy)
                Button { s.submit(s.state["plan_mode"] as? Bool == true ? "/plan off" : "/plan") } label:{
                    Text(tr("规划","Plan")).foregroundStyle(s.state["plan_mode"] as? Bool == true ? ink : Color.secondary)
                }.disabled(s.busy)
                Spacer(minLength:0)
                Button {
                    contextVisible.toggle()
                } label: {
                    Label(tr("上下文","Context"),systemImage:"chart.pie").fixedSize()
                }.help(tr("查看上下文用量","View context usage"))
                Text(s.state.str("model_label").components(separatedBy:" · ").last ?? "")
                    .lineLimit(1).truncationMode(.middle).help(s.state.str("model_label"))
                if !s.state.str("thinking_effort").isEmpty {
                    Text(effortTitle(s.state.str("thinking_effort"))).fixedSize()
                }
                Button {deliver()} label:{
                    Image(systemName:"arrow.up").font(.system(size:16,weight:.semibold)).foregroundStyle(paper)
                        .frame(width:33,height:33).background(Color.primary.opacity(s.draft.isEmpty ? 0.3 : 1),in:Circle())
                }.keyboardShortcut(.return,modifiers:.command).disabled(!s.connected || s.draft.isEmpty).help(tr("发送 ↩","Send ↩"))
            }.foregroundStyle(.secondary).buttonStyle(.plain)
        }.padding(14)
        .background(Color.primary.opacity(0.055),in:RoundedRectangle(cornerRadius:22))
        .overlay(RoundedRectangle(cornerRadius:22).stroke(Color.primary.opacity(writing ? 0.42 : 0.22)))
        .shadow(color:.black.opacity(0.07),radius:12,y:4)
    }
    func deliver() {
        guard s.connected, !s.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {return}
        let text = s.draft
        s.draft = ""
        s.submit(text)
        writing = true
    }
}
