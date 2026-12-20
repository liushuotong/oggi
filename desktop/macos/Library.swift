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
    let open:(String,String)->Void
    @State private var category = "plugins"
    @State private var selected = ""
    @State private var query = ""
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            Picker("",selection:$category) {
                Text(tr("插件","Plugins")).tag("plugins")
                Text(tr("技能","Skills")).tag("skills")
                Text("MCP").tag("mcp")
            }.labelsHidden().pickerStyle(.segmented).frame(width:320).padding(.horizontal,22)
            if category == "plugins" {
                PluginCenter(open:open)
            } else if !selected.isEmpty {
                Button {selected = "";s.inspect(category)} label:{
                    Label(tr("返回技能列表","Back to skills"),systemImage:"chevron.left")
                }.padding(.horizontal,22)
                ScrollView {InfoText().padding(22)}
            } else {
                VStack(alignment:.leading,spacing:12) {
                    if category == "mcp" {
                        HStack {
                            Text(tr("oggi 已配置的 MCP 服务","MCP servers configured in oggi")).font(.headline)
                            Spacer()
                            Button(tr("查看 Codex MCP","View Codex MCP")) {open("Codex MCP","codex mcp list")}
                        }
                    }
                    TextField(tr("搜索","Search"),text:$query).inputSurface()
                    let all = s.info["items"] as? [String] ?? []
                    let rows = all.filter {query.isEmpty || $0.localizedCaseInsensitiveContains(query)}
                    if s.infoLoading || !s.info.str("error").isEmpty {InfoText()}
                    else if rows.isEmpty {
                        Text(all.isEmpty ? tr("尚未配置","None configured") : tr("没有匹配项","No matches")).foregroundStyle(.secondary)
                    }
                    ScrollView {
                        LazyVStack(alignment:.leading) {
                            ForEach(rows,id:\.self) { name in
                                if category == "skills" {
                                    Button {selected = name; s.inspect("skills",name)} label:{
                                        HStack {Text(name); Spacer(); Image(systemName:"chevron.right")}
                                    }.buttonStyle(RowStyle())
                                } else {Label(name,systemImage:"server.rack").textSelection(.enabled)}
                            }
                        }
                    }
                }.padding(22)
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .onChange(of:category) { _,value in
            selected = "";query = ""
            if value != "plugins" {s.inspect(value)}
        }
    }
}
