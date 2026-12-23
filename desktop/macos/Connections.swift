import SwiftUI

struct ProviderManager: View {
    @EnvironmentObject var s:Session
    @State private var selected = ""
    @State private var query = ""
    @State private var removing = ""
    @State private var model = ""
    @State private var picking = false
    private var filtered:[JSON] {
        s.profiles.filter {row in
            query.isEmpty || ["label","model","provider","base_url"].contains {row.str($0).localizedCaseInsensitiveContains(query)}
        }.sorted { x,y in
            if x.str("id")==s.activeProfile {return y.str("id") != s.activeProfile}
            if y.str("id")==s.activeProfile {return false}
            return x.str("label").localizedStandardCompare(y.str("label")) == .orderedAscending
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:13) {
            HStack {
                Text(tr("模型与账户","Models and accounts")).font(.title2.bold())
                Spacer()
                Button {s.editProfile()} label:{Label(tr("添加连接","Add connection"),systemImage:"plus")}
                    .controlSize(.large)
            }
            TextField(tr("搜索连接、服务商或模型","Search connections, providers or models"),text:$query).inputSurface()
            if !s.settingsNotice.isEmpty {Text(s.settingsNotice).foregroundStyle(.secondary)}
            if s.savingAPI || s.changingSetting { ProgressView().controlSize(.small) }
            ScrollView {
                LazyVStack(spacing:12) {
                    ForEach(filtered,id:\.providerIdentifier) { row in
                        let key = row.str("id")
                        let active = key == s.activeProfile
                        let editable = row["editable"] as? Bool == true
                        let codex = key == "codex"
                        VStack(alignment:.leading,spacing:10) {
                            HStack {
                                Image(systemName:active ? "checkmark.circle.fill":"circle")
                                Text(row.str("label")).font(.headline).lineLimit(1)
                                if active {Text(tr("使用中","Active")).font(.caption)}
                                Spacer()
                                if editable {
                                    Button(tr("编辑","Edit")) {s.editProfile(row)}
                                    if !active {
                                        Button {removing=key} label:{Image(systemName:"trash")}.help(tr("删除配置","Remove profile"))
                                    }
                                }
                                if !active {
                                    Button(tr("启用","Use")) {s.providerAction("switch",["id":key])}
                                }
                            }
                            Text(codex ? tr("使用本机 Codex 登录和模型设置","Uses the local Codex login and model settings") :
                                    [row.str("provider").replacingOccurrences(of:"pi:",with:""),row.str("model"),row.str("base_url")].filter{!$0.isEmpty}.joined(separator:" · "))
                                .lineLimit(2).foregroundStyle(.secondary).textSelection(.enabled)
                            if !codex {
                                HStack {
                                    Button(selected == key ? tr("收起","Collapse") : tr("选择模型","Choose model")) {
                                        if selected == key {selected = "";return}
                                        selected = key
                                        model = row.str("saved_model").isEmpty ? row.str("model") : row.str("saved_model")
                                        s.modelProfile = key
                                        s.models = []
                                        s.loading = false
                                        picking = false
                                    }
                                    if !editable && key != "chatgpt" {
                                        Button(tr("另存为新连接","Save as new connection")) {s.editProfile(row)}
                                    }
                                }
                            }
                            if selected == key {
                                HStack {
                                    TextField(tr("模型 ID","Model ID"),text:$model).inputSurface()
                                    Button(tr("获取模型列表","Fetch models")) {
                                        s.loading = true
                                        picking = true
                                        s.send("desktop_profile_models",["id":key])
                                    }.disabled(s.loading)
                                    Button(tr("应用并启用","Apply and use")) {
                                        s.providerAction("switch",["id":key,"model":model])
                                    }.disabled(model.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                                }
                                if s.loading { ProgressView().controlSize(.small) }
                                else if picking {
                                    ForEach(s.models,id:\.self) { id in
                                        Button(id) {model = id; picking = false}.buttonStyle(RowStyle(selected:model == id))
                                    }
                                }
                            }
                            if removing == key {
                                HStack {
                                    Text(tr("删除此连接及其密钥？","Remove this connection and its key?"))
                                    Spacer()
                                    Button(tr("取消","Cancel")) {removing=""}
                                    Button(tr("删除","Delete")) {removing=""; s.providerAction("delete",["id":key])}
                                }
                            }
                        }.padding(15).background(Color.primary.opacity(active ? 0.065 : 0.033),in:RoundedRectangle(cornerRadius:13))
                    }
                }
            }
        }.disabled(!s.connected || s.busy || s.savingAPI || s.changingSetting)
        .onAppear {s.send("desktop_profiles")}
    }
}

private extension Dictionary where Key == String,Value == Any {
    var providerIdentifier:String {str("id")}
}

struct DiagnosticsPage:View {
    @EnvironmentObject var s:Session
    let back:()->Void
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Button(action:back) {Label(tr("返回设置","Back to settings"),systemImage:"chevron.left")}.buttonStyle(.plain).keyboardShortcut("[",modifiers:.command)
                Spacer()
                Button(tr("重新检查","Refresh")) {s.inspect("diagnostics")}.disabled(s.infoLoading)
            }
            Text(tr("oggi 运行环境","oggi environments")).font(.title2.bold())
            Text(s.path).foregroundStyle(.secondary).textSelection(.enabled)
            if s.infoLoading || s.environmentBusy {
                ProgressView(tr("正在检查解释器和依赖…","Checking Python and dependencies…"))
            } else {
                ScrollView {
                    VStack(alignment:.leading,spacing:14) {
                        Text(s.info["writable"] as? Bool == true ? tr("工作区可写","Workspace is writable") : tr("请检查工作区写入权限","Check workspace write access"))
                        ForEach(s.info.rows("environments").indices,id:\.self) { index in
                            let item=s.info.rows("environments")[index]
                            let active=item["active"] as? Bool == true
                            let key=active ? "bundled" : "conda"
                            let inUse=s.execution.str("mode")==key
                            VStack(alignment:.leading,spacing:9) {
                                HStack {
                                    Text(active ? tr("桌面运行环境","Desktop runtime"):"Conda · oggi").font(.headline)
                                    Spacer()
                                    if inUse {Label(tr("用于分析","Selected for analysis"),systemImage:"checkmark.circle.fill")}
                                    else {
                                        Button(tr("用于分析","Use for analysis")) {s.chooseEnvironment(key)}
                                            .disabled(s.busy || !item.str("error").isEmpty || item.str("oggi").isEmpty)
                                    }
                                }
                                Text("Python "+item.str("version")+"   ·   oggi "+item.str("oggi"))
                                Text(item.str("python")).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
                                if !item.str("error").isEmpty {Text(item.str("error"))}
                                let packages=item.rows("packages")
                                ForEach([false,true],id:\.self) { optional in
                                    let group=packages.filter {($0["optional"] as? Bool ?? false)==optional}
                                    let missing=group.filter {$0.str("status") != "ok"}.map {$0.str("name")}
                                    DisclosureGroup((optional ? tr("可选依赖","Optional") : tr("必需依赖","Required"))+"  \(group.count-missing.count)/\(group.count)") {
                                        ForEach(group.indices,id:\.self) { i in
                                            HStack {Text(group[i].str("name")); Spacer(); Text(group[i].str("status") == "ok" ? group[i].str("version") : group[i].str("status"))}
                                        }
                                    }
                                    if !missing.isEmpty {Text(tr("未通过检查 · ","Unavailable · ")+missing.joined(separator:", ")).font(.caption)}
                                }
                                let tools=item.rows("tools")
                                DisclosureGroup(tr("分析工具","Tools")+"  \(tools.filter{!$0.str("path").isEmpty}.count)/\(tools.count)") {
                                    ForEach(tools.indices,id:\.self) { i in
                                        HStack {Text(tools[i].str("name"));Spacer();Text(tools[i].str("path").isEmpty ? tr("未找到","Missing"):tools[i].str("path")).font(.caption).textSelection(.enabled)}
                                    }
                                }
                            }.padding(15).background(Color.primary.opacity(0.045),in:RoundedRectangle(cornerRadius:12))
                        }
                        Text(tr("环境切换对本次会话的分析命令生效，已有步骤需重新审核。桌面界面继续使用内置 Python。","Changing the analysis environment requires a fresh review. The desktop keeps its own Python runtime.")).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }.padding(20).onAppear {s.inspect("diagnostics")}
    }
}
