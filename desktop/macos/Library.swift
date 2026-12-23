import SwiftUI

struct InfoText:View {
    @EnvironmentObject var s:Session
    var body:some View {
        if s.infoLoading {
            ProgressView().controlSize(.small)
        } else {
            let error = s.info.str("error")
            Text(verbatim:error.isEmpty ? s.info.str("text") : error)
                .font(.system(size:13,design:.monospaced)).textSelection(.enabled)
                .fixedSize(horizontal:false,vertical:true).frame(maxWidth:.infinity,alignment:.leading)
        }
    }
}

struct LibraryPage:View {
    @EnvironmentObject var s:Session
    let go:(Page)->Void
    @State private var category = "skills"
    private var names:[String:String] {[
        "family-copy-number":tr("家族拷贝数热图","Family copy numbers"),
        "family-presence":tr("家族存在与缺失","Family presence and absence"),
        "family-tree":tr("基因家族树","Gene family tree"),
        "pangenome-occupancy":tr("泛基因组占有率","Pangenome occupancy"),
        "pangenome-pan-core":tr("泛基因组与核心基因组曲线","Pan and core curves"),
        "protein-domains":tr("蛋白结构域","Protein domains"),
        "synteny-dotplot":tr("共线性点图","Synteny dot plot")
    ]}
    @State private var selected = ""
    @State private var query = ""
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            Picker("",selection:$category) {
                Text(tr("技能","Skills")).tag("skills")
                Text("TBtools").tag("tbtools")
                Text("MCP").tag("mcp")
                Text(tr("Codex 扩展","Codex plugins")).tag("plugins")
            }.labelsHidden().pickerStyle(.segmented).frame(maxWidth:430).padding(.horizontal,22)
            if category == "tbtools" {
                TBtoolsPage(automation:false, go:go)
            } else if category == "plugins" {
                PluginCenter()
            } else if !selected.isEmpty {
                Button {selected = "";s.inspect(category)} label:{
                    Label(tr("返回技能列表","Back to skills"),systemImage:"chevron.left")
                }.padding(.horizontal,22)
                HStack {
                    Text(names[selected] ?? selected).font(.title2.bold())
                    Spacer()
                    Button(tr("用于对话","Use in chat")) {
                        if !s.draft.isEmpty {s.draft += "\n"}
                        s.draft += tr("请先读取并使用技能 ","Read and use skill ")+selected+tr("，核对所需输入。"," and check its inputs.")
                        go(.chat)
                    }
                    Button(tr("分析工具","Analysis tools")) {go(.tools)}
                }.padding(.horizontal,22)
                ScrollView {InfoText().padding(22)}
            } else {
                VStack(alignment:.leading,spacing:12) {
                    if category == "skills" {
                        HStack {
                            Text(tr("分析与绘图","Analysis and visualization")).font(.headline)
                            Spacer()
                            Button(tr("流程设计","Design workflow")) {go(.automations)}
                            Button(tr("分析工具","Analysis tools")) {go(.tools)}
                        }
                    }
                    if category == "mcp" {
                        HStack {
                            Text(tr("已配置的 MCP 服务","Configured MCP servers")).font(.headline)
                            Spacer()
                        }
                    }
                    TextField(tr("搜索","Search"),text:$query).inputSurface()
                    let all = s.info["items"] as? [String] ?? []
                    let rows = all.filter {query.isEmpty || $0.localizedCaseInsensitiveContains(query) || (names[$0] ?? "").localizedCaseInsensitiveContains(query)}
                    if s.infoLoading || !s.info.str("error").isEmpty {InfoText()}
                    else if rows.isEmpty {
                        Text(all.isEmpty ? tr("尚未配置","None configured") : tr("没有匹配项","No matches")).foregroundStyle(.secondary)
                    }
                    ScrollView {
                        LazyVStack(alignment:.leading) {
                            ForEach(rows,id:\.self) { name in
                                if category == "skills" {
                                    Button {selected = name; s.inspect("skills",name)} label:{
                                        HStack {Text(names[name] ?? name); Spacer(); Text(name).foregroundStyle(.secondary); Image(systemName:"chevron.right")}
                                    }.buttonStyle(RowStyle())
                                } else {
                                    HStack {
                                        Label(name,systemImage:"server.rack").textSelection(.enabled)
                                        Spacer()
                                        Button(tr("查看工具","List tools")) {
                                            s.draft += (s.draft.isEmpty ? "" : "\n") + "/mcp tools " + name
                                            go(.chat)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }.padding(22)
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .onChange(of:category,initial:true) { _,value in
            selected = "";query = ""
            if value == "skills" || value == "mcp" {s.inspect(value)}
        }
    }
}

struct TBtoolsPage: View {
    let automation:Bool
    let go:(Page)->Void
    @State private var selected = [String]()
    @State private var goal = ""
    @State private var includeDesign = false
    @EnvironmentObject var s:Session
    @State private var browsing = false
    @State private var removing = ""
    @State private var search = ""
    var body:some View {
        if browsing {
            InlineBrowser(root:s.path,foldersOnly:false,select:{ url in
                browsing = false
                s.tbAction("install",url.path)
            },cancel:{browsing = false})
        } else {
            let ready = s.tbPlugins["available"] as? Bool == true
            let items = s.tbPlugins.rows("tools").filter {automation || $0["builtin"] as? Bool != true}
            VStack(alignment:.leading,spacing:14) {
                HStack {
                    Text(tr("TBtools 插件","TBtools plugins")).font(.headline)
                    if s.tbLoading {ProgressView().controlSize(.small)}
                    Spacer()
                    Button(tr("刷新","Refresh")) {s.tbAction("list")}
                    Button(tr("安装本地插件","Install local plugin")) {browsing = true}
                        .buttonStyle(.borderedProminent)
                }
                Text(automation ? tr("按执行顺序选择插件。AI 会查找输入、命名结果并生成待确认的步骤。","Select plugins in order. AI finds inputs and names outputs for review.") :
                     tr("安装可信的 .plugin 或 .zip 包。可后台运行的插件会出现在自动化中。","Install trusted .plugin or .zip packages. Compatible plugins are available in Automations."))
                    .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                if !s.tbPlugins.isEmpty {
                    Text(ready ? tr("已连接本机 TBtools-II","Local TBtools-II available") :
                        tr("需要 TBtools-II 和 JDK 11 或以上版本。","Requires TBtools-II and JDK 11+."))
                        .font(.callout).help(s.tbPlugins.str("host"))
                }
                TextField(tr("搜索插件","Search plugins"),text:$search).inputSurface()
                ScrollView {
                    LazyVStack(alignment:.leading,spacing:12) {
                        let filtered = items.filter {search.isEmpty || $0.str("name").localizedCaseInsensitiveContains(search) || $0.str(tr("zh","en")).localizedCaseInsensitiveContains(search)}
                        if filtered.isEmpty && !s.tbLoading {
                            Text(items.isEmpty ? tr("暂无已安装插件","No plugins installed") : tr("没有匹配项","No matches"))
                                .foregroundStyle(.secondary)
                        }
                        ForEach(filtered.indices,id:\.self) { index in
                            let item = filtered[index]
                            let name = item.str("name")
                            let enabled = (item["inputs"] as? Int ?? 0) > 0
                            HStack {
                                VStack(alignment:.leading,spacing:3) {
                                    Text(verbatim:name).lineLimit(2)
                                    Text((item["builtin"] as? Bool == true ? tr("内置 · ","Built-in · ") : "") + item.str(tr("zh","en")))
                                        .font(.callout).foregroundStyle(.secondary)
                                }
                                Spacer()
                                if automation {
                                    if let position = selected.firstIndex(of:name) {
                                        Button(tr("移除步骤 ","Remove step ") + String(position+1)) {selected.removeAll {$0 == name}}
                                    } else {
                                        Button(tr("添加","Add")) {selected.append(name)}.disabled(!enabled)
                                    }
                                } else if removing == name {
                                    Button(tr("取消","Cancel")) {removing = ""}
                                    Button(tr("确认卸载","Confirm uninstall")) {removing = "";s.tbAction("remove",name)}
                                } else {
                                    Button(tr("卸载","Uninstall")) {removing = name}
                                    Button(tr("用于对话","Use in chat")) {
                                        s.draft += (s.draft.isEmpty ? "" : "\n") + tr("用 TBtools 插件处理工作区文件，自动选择输入并保存结果。插件名为 ","Use this TBtools plugin with workspace files and save results automatically. Plugin name: ") + name
                                        go(.chat)
                                    }.disabled(!enabled)
                                }
                            }
                            Divider()
                        }
                    }
                }
                if automation && !selected.isEmpty {
                    Divider()
                    Text(selected.joined(separator:" → ")).lineLimit(2)
                    if !s.design.rows("nodes").isEmpty {
                        Toggle(tr("结合当前流程设计","Include current workflow design"),isOn:$includeDesign)
                    }
                    TextField(tr("可选，描述任务或文件特征","Optional task or file hints"),text:$goal,axis:.vertical).lineLimit(1...3).inputSurface()
                    HStack {
                        Button(tr("清空","Clear")) {selected = []}
                        Spacer()
                        Button(tr("让 AI 准备步骤","Prepare with AI")) {
                            var payload:JSON = ["tbtools_plugins":selected,"goal":goal]
                            if includeDesign {payload["design"] = s.design.filter { !["discussion","reply"].contains($0.key) }}
                            guard let data = try? JSONSerialization.data(withJSONObject:payload) else {return}
                            let task = tr("按顺序调用这些 TBtools 插件，自动查找工作区输入并保存结果。","Use these TBtools plugins in order, find workspace inputs and save results. ")
                            go(.chat)
                            s.submit("/workflow "+task+"\n"+String(decoding:data,as:UTF8.self))
                        }.buttonStyle(.borderedProminent).disabled(s.busy)
                    }
                }
            }.padding(automation ? 0 : 22).disabled(s.tbLoading || !s.connected)
            .onAppear {s.tbAction("list")}
            .onChange(of:s.connected) { _,connected in
                if connected {s.tbAction("list")} else {s.tbLoading = false}
            }
        }
    }
}
