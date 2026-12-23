import SwiftUI

struct MessageView: View {
    @AppStorage("fontSize") private var fontSize = 15.0
    let line: Line
    var body: some View {
        HStack(alignment:.top,spacing:10) {
            switch line.role {
            case "activity":
                if let log = line.log {ActivityView(log:log)}
            case "user":
                Spacer(minLength:40)
                Text(line.text).padding(.horizontal,16).padding(.vertical,11)
                    .background(Color.primary.opacity(0.06),in:RoundedRectangle(cornerRadius:17))
            case "thinking":
                DisclosureGroup(tr("思考过程","Thinking")) { Text(line.text).frame(maxWidth:.infinity,alignment:.leading) }
                    .font(.callout).foregroundStyle(.secondary)
            case "progress","error":
                Image(systemName:line.role == "error" ? "exclamationmark.circle" : "chevron.right")
                Text(line.text)
                    .foregroundStyle(line.role == "error" ? Color.primary : Color.secondary)
                    .font(.callout)
            default:
                VStack(alignment:.leading,spacing:6) {
                    if line.provisional {
                        Text(verbatim:line.text+"▏").lineSpacing(5).fixedSize(horizontal:false,vertical:true)
                    } else {
                    let parts = line.text.components(separatedBy:"\u{60}\u{60}\u{60}")
                    ForEach(parts.indices,id:\.self) { i in
                        if i % 2 == 1 {
                            ScrollView(.horizontal) {
                                Text(parts[i]).font(.system(.body,design:.monospaced)).padding(10)
                            }.background(Color.primary.opacity(0.045),in:RoundedRectangle(cornerRadius:8))
                        } else {
                            Text((try? AttributedString(markdown:parts[i],options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))) ?? AttributedString(parts[i]))
                                .lineSpacing(5).fixedSize(horizontal:false,vertical:true)
                        }
                    }
                    }
                    if !line.provisional {
                        Button {
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(line.text,forType:.string)
                        } label:{Image(systemName:"doc.on.doc").font(.caption).foregroundStyle(.secondary)}.buttonStyle(.plain).help(tr("复制","Copy"))
                    }
                }.padding(.top,4)
            }
        }.font(.system(size:fontSize)).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
    }
}

struct ProviderForm: View {
    @EnvironmentObject var s:Session
    @State private var label = ""
    @State private var chooseProvider = false
    @State private var showModels = false
    @State private var model = ""
    @State private var base = ""
    @State private var key = ""
    @State private var filter = ""
    var profile:JSON {s.menu.obj("profiles").obj(s.provider)}
    var editing:Bool {s.editingProfile["editable"] as? Bool == true}
    var saved:Bool {editing && s.editingProfile["has_key"] as? Bool == true && s.editingProfile.str("provider") == s.provider}
    var managed:Bool {s.provider.hasPrefix("pi:")}
    var deepseek:Bool {s.provider == "pi:deepseek"}
    var canSave:Bool {
        !label.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty && !profile.isEmpty && !s.busy && !s.savingAPI &&
        (managed || !base.trimmingCharacters(in:.whitespaces).isEmpty) &&
        (deepseek || !model.trimmingCharacters(in:.whitespaces).isEmpty) &&
        (!deepseek || saved || !key.trimmingCharacters(in:.whitespaces).isEmpty)
    }
    private func select(_ id:String) {
        s.provider = id
        let data = s.menu.obj("profiles").obj(id)
        let original = s.editingProfile.str("provider") == id
        base = original ? s.editingProfile.str("base_url") : (id == "anthropic" ? "https://api.anthropic.com/v1" : "")
        model = original ? (s.editingProfile.str("saved_model").isEmpty ? s.editingProfile.str("model") : s.editingProfile.str("saved_model")) : ""
        if id == "pi:deepseek" && model.isEmpty {model = "deepseek-flash"}
        key = ""
        filter = ""
        chooseProvider = false
        showModels = false
        s.models = data["models"] as? [String] ?? []
        s.warning = ""
    }
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            Button {s.panel = .models} label:{
                Label(tr("返回连接","Back to connections"),systemImage:"chevron.left")
            }.buttonStyle(.plain).keyboardShortcut("[",modifiers:.command).disabled(s.savingAPI)
            ScrollView {
                VStack(alignment:.leading,spacing:17) {
                    Text(editing ? tr("编辑连接","Edit connection") : tr("添加连接","Add connection")).font(.title2.bold())
                    FieldGroup(title:tr("连接名称","Connection name")) {
                        TextField(tr("用于区分不同账户或服务","Name this provider or account"),text:$label).inputSurface()
                    }
                    FieldGroup(title:tr("服务商","Provider")) {
                        Button {
                            chooseProvider.toggle()
                        } label:{
                            HStack {
                                Text(profile.str("label")).lineLimit(1)
                                Spacer()
                                Image(systemName:chooseProvider ? "chevron.up" : "chevron.down")
                            }.padding(.horizontal,10).frame(height:35)
                                .background(Color.primary.opacity(0.04),in:RoundedRectangle(cornerRadius:7))
                                .overlay(RoundedRectangle(cornerRadius:7).stroke(Color.primary.opacity(0.26)))
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain)
                        if chooseProvider {
                            TextField(tr("搜索服务商","Search providers"),text:$filter).inputSurface()
                            ScrollView {
                                LazyVStack(alignment:.leading,spacing:1) {
                                    ForEach(s.menu["order"] as? [String] ?? [],id:\.self) { id in
                                        let title = s.menu.obj("profiles").obj(id).str("label")
                                        if filter.isEmpty || title.localizedCaseInsensitiveContains(filter) {
                                            Button(title) {select(id)}.buttonStyle(RowStyle(selected:id == s.provider))
                                        }
                                    }
                                }
                            }.frame(height:118)
                        }
                    }
                    if !managed {
                        FieldGroup(title:tr("接口地址","Base URL")) {
                            TextField("https://api.example.org/v1",text:$base).inputSurface().accessibilityLabel("Base URL")
                        }
                    }
                    FieldGroup(title:tr("模型 ID","Model ID")) {
                        TextField(tr("输入服务商提供的模型名称","Enter the model ID from your provider"),text:$model)
                            .inputSurface().accessibilityLabel(tr("模型 ID","Model ID"))
                        if !s.models.isEmpty {
                            Button(tr("可用模型","Available models")) {showModels.toggle()}
                            if showModels {
                                ScrollView {
                                    LazyVStack(alignment:.leading) {
                                        ForEach(s.models,id:\.self) { id in
                                            Button(id) {model = id; showModels = false}.buttonStyle(RowStyle(selected:model == id))
                                        }
                                    }
                                }.frame(height:125)
                            }
                        }
                    }
                    FieldGroup(title:tr("API 密钥","API key")) {
                        SecureField(saved ? tr("留空沿用已保存的密钥","Leave blank to keep your saved key") : tr("输入 API 密钥","Enter your API key"),text:$key)
                            .inputSurface().accessibilityLabel(tr("API 密钥","API key"))
                    }
                    if !s.warning.isEmpty {Text(s.warning).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)}
                    HStack {
                        if s.savingAPI {ProgressView().controlSize(.small)}
                        Spacer()
                        Button(tr("取消","Cancel")) {s.panel = .models}.keyboardShortcut(.cancelAction)
                        Button(tr("保存","Save")) {
                            var data:JSON = ["provider":s.provider,"model":model,"desktop":true,"base_url":base]
                            data["api_key"] = saved && key.isEmpty ? NSNull() as Any : key
                            data["label"] = label
                            data["id"] = editing ? s.editingProfile.str("id") : ""
                            s.providerAction("save",data)
                        }.keyboardShortcut(.defaultAction).disabled(!canSave)
                    }.controlSize(.large)
                }.disabled(s.savingAPI).frame(maxWidth:560,alignment:.leading).padding(4)
                    .frame(maxWidth:.infinity,alignment:.top).padding(.vertical,12)
            }
        }.padding(.horizontal,24).padding(.vertical,14)
        .onAppear {
            let ids = s.menu["order"] as? [String] ?? []
            let original = s.editingProfile.str("provider")
            label = editing ? s.editingProfile.str("label") : ""
            select(ids.contains(original) ? original : ids.first ?? "")
        }
    }
}
