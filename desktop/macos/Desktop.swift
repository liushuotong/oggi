import SwiftUI

let ink = Color.primary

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
            CommandGroup(replacing:.newItem) {
                let _ = language
                Button(tr("新对话","New chat")) { session.change(session.path) }.keyboardShortcut("n").disabled(session.busy)
                Button(tr("打开工作区…","Open workspace…")) { session.browse() }.keyboardShortcut("o").disabled(session.busy)
                Button(tr("保存对话","Save chat")) { session.submit("/save") }.keyboardShortcut("s")
            }
        }
    }
}

struct Mark: View {
    private static let stencil = NSImage(contentsOf:Bundle.main.url(forResource:"dark",withExtension:"png")!)!
    var size: CGFloat
    var body: some View {
        // Render the mark in the same foreground as the wordmark on any surface.
        Color.primary.frame(width:size,height:size).mask {
            Image(nsImage:Self.stencil).resizable().interpolation(.high).luminanceToAlpha()
        }.accessibilityHidden(true)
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
    @AppStorage("showTopics") private var showTopics = true
    @State private var sidebar = true
    @State private var page = Page.chat
    @State private var topic:Topic?
    @State private var tabs = [Console]()
    @State private var active:UUID?
    @State private var expanded = false
    @State private var filter = ""
    @FocusState private var writing:Bool
    var empty:Bool { s.messages.isEmpty }
    var paper:Color { scheme == .dark ? Color(white:0.105) : .white }
    var body: some View {
        HStack(spacing:0) {
            if sidebar {
                navigation.frame(width:226).background(Color.primary.opacity(0.032))
                Divider().ignoresSafeArea(.container, edges:.top)
            }
            VStack(spacing:0) {
                header
                if !expanded {
                    HStack(spacing:0) {
                        content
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
        .background(paper).tint(ink).saturation(page == .files ? 1 : 0)
        .preferredColorScheme(appearance == "auto" ? nil : appearance == "dark" ? .dark : .light)
        .environment(\.locale,Locale(identifier:language))
        .onChange(of:s.panel) { _,panel in
            if panel != nil {expanded = false; active = nil; writing = false}
            if panel == .models || panel == .api || panel == .effort {page = .settings}
        }
        .onChange(of:s.connected) { _,ready in writing = ready }
        .onChange(of:s.chatOpened) { _,_ in go(.chat); filter = "" }
    }
    func go(_ target:Page) {
        s.panel = nil
        expanded = false
        active = nil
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
            InlineBrowser(root:s.path,foldersOnly:s.panel == .folder,select:{ url in
                if s.panel == .folder {s.change(url.path)}
                else {s.draft += " \"" + url.path + "\""; go(.chat)}
            },cancel:{s.panel = nil})
        } else if s.panel == .history {
            VStack(alignment:.leading,spacing:14) {
                HStack {
                    Text(tr("历史对话","History")).font(.title2.bold())
                    Spacer()
                    Button(tr("返回","Back")) {s.panel = nil}.keyboardShortcut(.cancelAction)
                }
                TextField(tr("搜索对话","Search chats"),text:$filter).inputSurface()
                ScrollView { history(sidebarList:false) }
            }.padding(24)
        } else { mainPage }
    }
    @ViewBuilder var mainPage:some View {
        switch page {
        case .chat: chat
        case .settings: SettingsPage(open:{launch($0,$1)})
        case .tools: BioTools(root:s.path,topic:$topic).id(s.path)
        case .files:
            FilesPanel(root:s.path) { path in
                s.draft += " \"" + path + "\""
                go(.chat)
            }.id(s.path).padding(16)
        case .git: GitPanel(root:s.path,review:{launch("Git review","codex review --uncommitted")}).id(s.path).padding(16)
        case .automations: AutomationsPanel(root:s.path).id(s.path).padding(16)
        case .plugins: LibraryPage(open:{launch($0,$1)})
        case .agents:
            AgentCenter(root:s.path,tabs:tabs,open:{launch($0,$1)},focus:{active = $0; expanded = true})
        }
    }
    var chat:some View {
            VStack(spacing:0) {
                if !s.failure.isEmpty { Text(s.failure).foregroundStyle(.primary).bold().padding() }
                if empty {
                    Spacer()
                    HStack(spacing:7) {
                        Mark(size:62)
                        Text("oggi").font(.custom("Arial-BoldMT",fixedSize:46)).offset(y:-3)
                    }.opacity(s.draft.isEmpty ? 1 : 0).padding(.bottom,25)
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
                composer.frame(maxWidth:720).padding(.horizontal,32)
                if empty {
                    if showTopics { HStack(spacing:12) {
                        ForEach(Topic.allCases) { item in
                            Button { topic = item; go(.tools) } label:{
                                HStack(spacing:7) {
                                    BioMark(topic:item).frame(width:34,height:23)
                                    Text(item.name).foregroundStyle(.secondary)
                                }.padding(.horizontal,11).padding(.vertical,7)
                                 .overlay(Capsule().stroke(Color.primary.opacity(0.11)))
                            }.buttonStyle(.plain)
                        }
                    }.padding(.top,20).opacity(s.draft.isEmpty ? 1 : 0).allowsHitTesting(s.draft.isEmpty) }
                    Spacer()
                    Spacer().frame(height:44)
                } else { Spacer().frame(height:21) }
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
            Button { if !empty || !s.draft.isEmpty {s.change(s.path)}; go(.chat) } label:{ Label(tr("新对话","New chat"),systemImage:"square.and.pencil") }
                .buttonStyle(RowStyle(selected:page == .chat && empty && !expanded && s.panel == nil)).disabled(s.busy)
            Button { filter = ""; s.panel = .history } label:{Label(tr("搜索对话","Search chats"),systemImage:"magnifyingglass")}.buttonStyle(RowStyle(selected:s.panel == .history)).keyboardShortcut("f")
            nav(.tools,"square.grid.2x2")
            nav(.agents,"person.2")
            nav(.automations,"clock.arrow.circlepath")
            nav(.plugins,"puzzlepiece.extension")
            HStack {
                Text(tr("工作区","Workspaces"))
                Spacer()
                Button { s.browse() } label:{Image(systemName:"folder.badge.plus")}.help(tr("打开工作区","Open workspace")).disabled(s.busy)
            }.foregroundStyle(.secondary).padding(.horizontal,10).padding(.top,23).padding(.bottom,5)
            ScrollView {
                VStack(alignment:.leading,spacing:2) {
                    ForEach(s.recent,id:\.self) { path in
                        Button {
                            if path == s.path { go(.chat) }
                            else { s.resumeWorkspace(path) }
                        } label:{
                            Label(URL(fileURLWithPath:path).lastPathComponent,systemImage:path == s.path ? "folder.fill" : "folder").lineLimit(1)
                        }.buttonStyle(RowStyle()).help(path).disabled(s.busy)
                        if path == s.path { history(sidebarList:true).padding(.leading,15) }
                    }
                }
            }
            Divider()
            Button {sidebar = true; go(.settings)} label:{
                Label(Page.settings.name,systemImage:"gearshape")
            }.buttonStyle(RowStyle(selected:page == .settings)).keyboardShortcut(",",modifiers:.command)
        }.buttonStyle(.plain).padding(.horizontal,11).padding(.bottom,11)
    }
    func history(sidebarList:Bool) -> some View {
        LazyVStack(alignment:.leading,spacing:1) {
            if let draft = s.unsent[s.path], sidebarList {
                Button {
                    go(.chat)
                    if !s.draft.isEmpty { s.draft += "\n" }
                    s.draft += draft
                    s.unsent.removeValue(forKey:s.path)
                } label:{Label(tr("恢复草稿","Restore draft"),systemImage:"doc").lineLimit(1)}
                .buttonStyle(RowStyle()).help(String(draft.prefix(72)))
            }
            if !sidebarList && !filter.isEmpty && !s.chats.contains(where:{$0.str("title").localizedCaseInsensitiveContains(filter)}) {
                Text(tr("没有匹配的对话","No matching chats")).foregroundStyle(.secondary)
            } else if s.chats.isEmpty { Text(tr("暂无历史对话","No conversations yet")).font(.caption).foregroundStyle(.tertiary).padding(10) }
            ForEach(s.chats.indices,id:\.self) { i in
                let chat = s.chats[i]
                if filter.isEmpty || s.panel != .history || sidebarList || chat.str("title").localizedCaseInsensitiveContains(filter) {
                    Button { go(.chat); s.change(s.path,chat.str("id")) } label: {
                        Text(chat.str("title")).lineLimit(1).foregroundStyle(.secondary)
                    }.buttonStyle(RowStyle(selected:chat.str("id") == s.current && page == .chat && s.panel == nil && !expanded)).help(chat.str("time")+"  "+chat.str("title")).disabled(s.busy)
                }
            }
        }
    }
    var header: some View {
        HStack(spacing:15) {
            if !sidebar { Button {sidebar = true} label:{Image(systemName:"sidebar.left")}.padding(.leading,72) }
            if expanded, let tab = tabs.first(where:{$0.id == active}) {
                Text(tab.name).fontWeight(.medium)
            } else if s.panel == .history || s.panel == .folder || s.panel == .attachment {
                EmptyView()
            } else if page != .chat || !empty {
                Text(page == .chat ? s.title : page.name).fontWeight(.medium).lineLimit(1)
            }
            Spacer()
            if expanded {
                Button {active = nil; expanded = false} label:{Label(tr("返回","Back"),systemImage:"chevron.left")}
            } else if page != .chat && s.panel == nil {
                Button {go(.chat)} label:{Label(tr("返回对话","Chat"),systemImage:"bubble.left")}
            }
            Button { go(page == .files ? .chat : .files) } label:{Image(systemName:"folder")}.help(Page.files.name)
            Button {
                if let tab = tabs.first(where:{$0.root == s.path && $0.name == "oggi TUI"}) {
                    if active == tab.id && expanded {active = nil; expanded = false}
                    else {active = tab.id; expanded = true}
                    return
                }
                let path = Bundle.main.resourceURL!.appendingPathComponent("oggi-tui").path
                launch("oggi TUI","exec " + "'" + path.replacingOccurrences(of:"'",with:"'\\''") + "'")
            } label:{Text("TUI")}.help(tr("在当前工作区打开终端版","Open terminal interface in this workspace"))
            Button { go(page == .git ? .chat : .git) } label:{Image(systemName:"arrow.triangle.branch")}.help("Git")
            Button {
                if active != nil { active = nil; expanded = false }
                else if let tab = tabs.last(where:{$0.root == s.path && $0.command == nil}) { active = tab.id }
                else {launch("Shell",nil)}
            } label:{Image(systemName:"terminal")}.help(tr("终端","Terminal")).keyboardShortcut("\u{60}",modifiers:.command)
            Button { let show = page != .chat || !s.inspector; go(.chat); s.inspector = show } label:{
                HStack { Image(systemName:"list.bullet.rectangle"); Text(s.steps.isEmpty ? tr("分析计划","Plan") : tr("分析计划","Plan")+" · \(s.steps.count)") }
            }.help(tr("查看分析步骤和结果","View steps and results"))
        }.buttonStyle(.plain).foregroundStyle(.secondary).padding(.horizontal,21).frame(height:46)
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
                Button {deliver()} label:{
                    Image(systemName:"arrow.up").font(.system(size:16,weight:.semibold)).foregroundStyle(paper)
                        .frame(width:33,height:33).background(Color.primary.opacity(s.draft.isEmpty ? 0.3 : 1),in:Circle())
                }.keyboardShortcut(.return,modifiers:.command).disabled(!s.connected || s.draft.isEmpty).help(tr("发送 ↩","Send ↩"))
            }.foregroundStyle(.secondary).buttonStyle(.plain)
        }.padding(14)
        .background(paper,in:RoundedRectangle(cornerRadius:22))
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
