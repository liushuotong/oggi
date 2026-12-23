import SwiftUI

func tr(_ zh:String,_ en:String) -> String {
    UserDefaults.standard.string(forKey:"language") == "en" ? en : zh
}

struct SettingsPage:View {
    @EnvironmentObject var s:Session
    @AppStorage("appearance") var appearance = "auto"
    @AppStorage("language") var language = "zh"
    @AppStorage("enterSend") var enterSend = true
    @AppStorage("interfaceMotion") private var interfaceMotion = true
    @AppStorage("animateAnswers") var animateAnswers = true
    @AppStorage("fontSize") var fontSize = 15.0
    @State private var editingInstructions = false
    @State private var usage = false
    @State private var diagnosing = false
    let go:(Page)->Void
    @AppStorage("autoTitle") private var autoTitle = false
    var body:some View {
        Group {
        if s.panel == .api {
            ProviderForm()
        } else if usage && s.panel == nil {
            UsagePage {usage=false}
        } else if diagnosing && s.panel == nil {
            DiagnosticsPage {diagnosing = false}
        } else if s.panel == .models {
            VStack(alignment:.leading,spacing:15) {
                Button {s.panel = nil} label:{Label(tr("返回设置","Back to settings"),systemImage:"chevron.left")}.buttonStyle(.plain).keyboardShortcut("[",modifiers:.command)
                ProviderManager()
            }.padding(22)
        } else if editingInstructions && s.panel == nil {
            VStack(alignment:.leading,spacing:0) {
                Button { editingInstructions = false } label: {
                    Label(tr("返回设置","Back to settings"),systemImage:"chevron.left")
                }.buttonStyle(.plain).keyboardShortcut("[",modifiers:.command).padding(.horizontal,22).padding(.top,12)
                InstructionEditor().id(s.path)
            }
        } else {
            preferences
        }
        }
        .interfaceMotion(usage || diagnosing || editingInstructions || s.panel == .models || s.panel == .api)
        .onChange(of:usage || diagnosing || editingInstructions || s.panel == .models || s.panel == .api,initial:true) { _,value in s.settingsDetail = value }
        .onDisappear {s.settingsDetail=false}
    }
    private var preferences: some View {
        Form {
            Section(tr("通用","General")) {
                Picker(tr("外观","Appearance"),selection:$appearance) {
                    Text(tr("跟随系统","System")).tag("auto")
                    Text(tr("浅色","Light")).tag("light")
                    Text(tr("深色","Dark")).tag("dark")
                }.pickerStyle(.segmented)
                Picker(tr("界面语言","Language"),selection:$language) {
                    Text("中文").tag("zh")
                    Text("English").tag("en")
                }.pickerStyle(.segmented)
                LabeledContent(tr("对话字号","Chat font size")) {
                    Slider(value:$fontSize,in:12...23,step:1).frame(width:165)
                    Text("\(Int(fontSize)) pt")
                }
                Toggle(tr("回车发送，⌘ 回车始终发送","Send with Return, ⌘ Return always sends"),isOn:$enterSend)
                Toggle(tr("界面动画","Interface animations"),isOn:$interfaceMotion)
                Toggle(tr("逐字显示回答","Reveal answers progressively"),isOn:$animateAnswers)
                Toggle(isOn:$autoTitle) {
                    Text(tr("AI 自动命名","AI chat titles"))
                    Text(tr("对话后将最近几条消息发给当前模型生成标题，可能产生费用。保留手动命名。","Sends recent messages to the current model after a turn. Usage charges may apply. Manual names take priority."))
                        .font(.caption).foregroundStyle(.secondary)
                }.onChange(of:autoTitle) { _,value in s.send("desktop_auto_title",["enabled":value]) }
            }
            Section(tr("自定义指令","Custom instructions")) {
                Button { editingInstructions = true; s.panel = nil } label:{
                    HStack {
                        Text("AGENTS.md")
                        Spacer()
                        Text(tr("全局和项目指令","Global and project instructions")).foregroundStyle(.secondary)
                        Image(systemName:"chevron.right").foregroundStyle(.secondary)
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain)
            }
            Section(tr("模型与账户","Models and accounts")) {
                Button {
                    s.settingsNotice = ""
                    s.panel = .models
                } label:{
                    HStack {
                        Text(tr("管理连接","Manage connections"))
                        Spacer()
                        Text(s.state.str("model_label")).foregroundStyle(.secondary).lineLimit(1)
                        Image(systemName:"chevron.right")
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain)
                if !s.state.str("thinking_effort").isEmpty {
                    EffortSlider().id(s.state.str("active_model_profile_id"))
                }
                Button {s.panel=nil;usage=true} label:{
                    HStack {
                        Text(tr("会话用量","Session usage"))
                        Spacer()
                        Text(tr("查看统计","View statistics")).foregroundStyle(.secondary)
                        Image(systemName:"chevron.right")
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain)
                if s.changingSetting {ProgressView().controlSize(.small)}
                if !s.settingsNotice.isEmpty {Text(s.settingsNotice).foregroundStyle(.secondary)}
            }.disabled(s.busy || s.changingSetting || !s.connected)
            Section(tr("工具与扩展","Tools and extensions")) {
                ForEach([Page.tools,.agents,.plugins],id:\.self) {page in
                    Button {go(page)} label:{
                        HStack { Text(page.name); Spacer(); Image(systemName:"chevron.right").foregroundStyle(.secondary) }.contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
            }
            Section(tr("工作区","Workspace")) {
                LabeledContent(tr("当前目录","Folder")) {
                    Button(s.path) {s.browse()}.lineLimit(1).truncationMode(.middle).disabled(s.busy)
                }
            }
            Section(tr("运行环境","Runtime")) {
                Button {s.panel = nil; diagnosing = true} label:{
                    HStack {
                        Text(tr("检查 oggi 环境","Check oggi environment"))
                        Spacer()
                        Text(s.execution.str("mode") == "conda" ? "Conda · oggi" : tr("应用环境","App runtime")).foregroundStyle(.secondary)
                        Image(systemName:"chevron.right")
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain)
            }
        }.formStyle(.grouped)
    }
}

func effortTitle(_ key:String) -> String {
        let zh = ["off":"关闭","none":"无","default":"默认","minimal":"最低","low":"低",
                  "medium":"中","high":"高","xhigh":"极高","max":"最高"]
        return tr(zh[key] ?? key,key.capitalized)
    }

private struct EffortSlider: View {
    @EnvironmentObject var s:Session
    @State private var preview:Int?
    var body:some View {
        let levels = s.info["levels"] as? [String] ?? []
        let current = s.state.str("thinking_effort")
        let index = preview ?? levels.firstIndex(of:current) ?? 0
        LabeledContent(tr("思考强度","Reasoning effort")) {
            if levels.count > 1 {
                Slider(value:Binding(get:{Double(index)},set:{preview=Int($0.rounded())}),
                       in:0...Double(levels.count-1),step:1,onEditingChanged:{ editing in
                    guard !editing, let next=preview, levels.indices.contains(next) else {return}
                    preview=nil
                    if levels[next] != current {s.setting("/effort "+levels[next])}
                }).frame(maxWidth:260)
                    .accessibilityLabel(tr("思考强度","Reasoning effort"))
                    .accessibilityValue(effortTitle(levels[min(index,levels.count-1)]))
                    .help(levels.map(effortTitle).joined(separator:" → "))
            }
            Text(effortTitle(levels.indices.contains(index) ? levels[index] : current))
                .frame(minWidth:60,alignment:.trailing)
        }.onAppear {s.inspect("effort_levels")}
    }
}
