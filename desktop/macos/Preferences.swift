import SwiftUI

func tr(_ zh:String,_ en:String) -> String {
    UserDefaults.standard.string(forKey:"language") == "en" ? en : zh
}

struct ModelList: View {
    @EnvironmentObject var s:Session
    @State private var query = ""
    var body: some View {
        VStack(alignment:.leading,spacing:8) {
            HStack {
                TextField(tr("搜索模型","Search models"),text:$query).inputSurface()
                if s.loading { ProgressView().controlSize(.small) }
                else { Button { s.loadModels() } label:{Image(systemName:"arrow.clockwise")}.buttonStyle(.plain).disabled(s.provider.isEmpty) }
            }.padding(7)
            Divider()
            ScrollView {
                LazyVStack(alignment:.leading,spacing:2) {
                    ForEach(s.menu["order"] as? [String] ?? [],id:\.self) { provider in
                        let profile = s.menu.obj("profiles").obj(provider)
                        let selected = s.provider == provider
                        Button {
                            s.provider = provider
                            s.loadModels()
                        } label:{
                            HStack {
                                Text(profile.str("label")).fontWeight(.medium)
                                Spacer()
                                Image(systemName:selected ? "chevron.down" : "chevron.right").font(.caption)
                            }.foregroundStyle(.secondary)
                        }.buttonStyle(RowStyle())
                        if selected {
                            ForEach(s.models.filter { query.isEmpty || $0.localizedCaseInsensitiveContains(query) },id:\.self) { model in
                                let active = provider == s.menu.str("provider") && model == profile.str("model")
                                Button {
                                    if active { s.panel = nil }
                                    else { s.send("use_model",["provider":provider,"model":model,"desktop":true]) }
                                } label:{
                                    HStack {
                                        Text(model).lineLimit(1).truncationMode(.middle)
                                        Spacer()
                                        if active { Image(systemName:"checkmark").foregroundStyle(ink) }
                                    }
                                }.buttonStyle(RowStyle(selected:active)).disabled(s.busy || (provider == "chatgpt" && s.loading))
                            }
                        }
                    }
                }
            }.frame(height:min(260,CGFloat(max(2,s.models.count + (s.menu["order"] as? [String] ?? []).count))*38))
            if !s.warning.isEmpty {Text(s.warning).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)}
            Divider()
            Button {s.panel = nil; s.setting("/api")} label:{
                Label(tr("模型设置","Model settings"),systemImage:"slider.horizontal.3")
            }.buttonStyle(RowStyle())
        }.padding(10)
    }
}

struct SettingsPage:View {
    @EnvironmentObject var s:Session
    @AppStorage("appearance") var appearance = "auto"
    @AppStorage("language") var language = "zh"
    @AppStorage("enterSend") var enterSend = true
    @AppStorage("animateAnswers") var animateAnswers = true
    @AppStorage("showTopics") var showTopics = true
    @AppStorage("fontSize") var fontSize = 15.0
    @State private var editingInstructions = false
    @State private var accountSection = ""
    let open:(String,String)->Void
    var body:some View {
        if s.panel == .api {
            ProviderForm()
        } else if s.panel == .models {
            VStack(alignment:.leading,spacing:15) {
                Button {s.panel = nil} label:{Label(tr("返回设置","Back to settings"),systemImage:"chevron.left")}.buttonStyle(.plain)
                Text(tr("选择模型","Select model")).font(.title2.bold())
                ModelList()
                Spacer()
            }.padding(22)
        } else if editingInstructions && s.panel == nil {
            VStack(alignment:.leading,spacing:0) {
                Button { editingInstructions = false } label: {
                    Label(tr("返回设置","Back to settings"),systemImage:"chevron.left")
                }.buttonStyle(.plain).padding(.horizontal,22).padding(.top,12)
                InstructionEditor().id(s.path)
            }
        } else {
            preferences
        }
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
                Toggle(tr("逐字显示回答","Reveal answers progressively"),isOn:$animateAnswers)
                Toggle(tr("首页显示分析工具","Show analysis shortcuts"),isOn:$showTopics)
            }
            Section(tr("自定义指令","Custom instructions")) {
                Button { editingInstructions = true; s.panel = nil } label:{
                    HStack {
                        Label("AGENTS.md",systemImage:"doc.text")
                        Spacer()
                        Text(tr("全局和项目指令","Global and project instructions")).foregroundStyle(.secondary)
                        Image(systemName:"chevron.right").foregroundStyle(.secondary)
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain)
            }
            Section(tr("模型与账户","Models and accounts")) {
                LabeledContent(tr("当前模型","Active model")) {
                    Button {accountSection = ""; if s.panel == .models {s.panel = nil} else {s.setting("/model")}} label:{HStack { Text(s.state.str("model_label")); Image(systemName:"chevron.down") }}

                }
                if s.panel == .effort {
                    HStack {
                        ForEach(s.options.indices,id:\.self) { i in
                            let opt = s.options[i]
                            Button(opt.str("usage").replacingOccurrences(of:"/effort ",with:"")) {s.panel = nil; s.setting(opt.str("insert_text"))}
                        }
                        Button(tr("取消","Cancel")) {s.panel = nil}
                    }
                }
                LabeledContent(tr("思考强度","Reasoning effort")) {
                    Button(s.state.str("thinking_effort").isEmpty ? tr("默认","Default") : s.state.str("thinking_effort")) {accountSection = ""; if s.panel == .effort {s.panel = nil} else {s.setting("/effort")}}
                }
                HStack {
                    Button(tr("配置 API","Configure API")) {accountSection = ""; if s.panel == .api {s.panel = nil} else {s.setting("/api")}}
                    Button(tr("账户","Accounts")) {s.panel = nil; accountSection = "account"; s.inspect("account")}
                    Button(tr("使用本机 Codex 账户","Use local Codex account")) {s.panel = nil; accountSection = "codex"; s.inspect("codex")}
                    Button(tr("用量","Usage")) {s.panel = nil; accountSection = "usage"; s.inspect("usage")}
                }
                if s.changingSetting {ProgressView().controlSize(.small)}
                if !s.settingsNotice.isEmpty {Text(s.settingsNotice).foregroundStyle(.secondary).textSelection(.enabled)}
                if !accountSection.isEmpty {
                    HStack(alignment:.top) {
                        InfoText()
                        Spacer()
                        Button(tr("收起","Collapse")) {accountSection = ""}
                    }
                }
            }.disabled(s.busy || s.changingSetting || !s.connected)
            Section(tr("工作区与诊断","Workspace and diagnostics")) {
                LabeledContent(tr("当前目录","Folder")) {
                    Button(s.path) {s.browse()}.lineLimit(1).truncationMode(.middle).disabled(s.busy)
                }
                LabeledContent(tr("本机诊断","Local diagnostics")) {
                    Button(tr("检查 Codex 环境","Check Codex environment")) {open("Codex","codex doctor")}
                }
            }
        }.formStyle(.grouped)
    }
}
