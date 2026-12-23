import SwiftUI

struct ContextDetails:View {
    @EnvironmentObject private var s:Session
    let close:()->Void
    var body:some View {
        let info=s.info
        let counts=info["estimated"] as? [String:Int] ?? [:]
        let total=counts.values.reduce(0,+)
        let chars=info["chars"] as? Int ?? 0
        let limit=info["threshold"] as? Int ?? 160000
        return VStack(alignment:.leading,spacing:9) {
            HStack {
                Text(tr("对话上下文","Conversation context")).font(.headline)
                Spacer()
                Button(tr("关闭","Close"),action:close).buttonStyle(.plain)
            }
            if s.infoLoading {ProgressView().controlSize(.small)}
            else {
                HStack {
                    Text(tr("估计用量","Estimated usage"))
                    Spacer()
                    Text(total.formatted()+" tokens").bold()
                }
                ForEach(["messages","tools","system"],id:\.self) { key in
                    let value=counts[key] ?? 0
                    let name=["messages":tr("消息","Messages"),"tools":tr("工具调用和结果","Tool calls and results"),"system":tr("系统与项目指令","System and project instructions")]
                    HStack {
                        Text(name[key] ?? key)
                        Spacer()
                        Text(value.formatted())
                        Text(total==0 ? "—" : String(format:"%.1f%%",100*Double(value)/Double(total))).frame(width:60,alignment:.trailing)
                    }.foregroundStyle(.secondary)
                }
                Divider()
                HStack {
                    Text(tr("上次报告的输入","Last reported input"))
                    Spacer()
                    Text((info["latest_input"] as? Int)?.formatted() ?? "—")
                }
                HStack {
                    Text(tr("本地历史保留阈值","Local history threshold"))
                    Spacer()
                    Text(chars.formatted()+" / "+limit.formatted()+tr(" 字符"," characters"))
                }
                ProgressView(value:Double(min(chars,limit)),total:Double(limit))
                Text(tr("按文本大小估算。超过阈值后，在下轮请求前移除较早的历史轮次。",
                        "Estimates use text size. Older turns are trimmed before the next request above the threshold."))
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            }
        }.font(.callout).monospacedDigit().padding(18).background(.regularMaterial,in:RoundedRectangle(cornerRadius:16))
        .overlay(RoundedRectangle(cornerRadius:16).stroke(Color.primary.opacity(0.15)))
        .onAppear {s.inspect("context")}
        .onChange(of:s.busy) {_,busy in if !busy {s.inspect("context")}}
    }
}

struct GenomeLibrary:View {
    @EnvironmentObject var s:Session
    @State private var family=""
    @State private var selected=Set<String>()
    private var rows:[JSON] {s.genomes.rows("items")}
    private var available:[String] {rows.filter {$0["local"] as? Bool != true}.map{$0.str("accession")}}
    private func search() {
        guard !s.libraryBusy, !family.isEmpty else {return}
        selected=[]
        s.libraryAction("search",family:family)
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                TextField(tr("植物科名，例如禾本科或 Poaceae","Plant family, e.g. Poaceae"),text:$family).inputSurface().onSubmit(search)
                Button(tr("查询","Search"),action:search).disabled(family.isEmpty)
                Button(tr("本地文件","Local files")) {selected=[];s.libraryAction("local")}
            }.disabled(s.libraryBusy)
            Text(tr("仅列出有注释的 RefSeq 参考组装。每套包含同一版本的基因组、蛋白和 GFF3。",
                    "Annotated RefSeq references only. Each set includes genome, protein and GFF3 for one assembly version."))
                .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            HStack {
                Button(tr("全选未下载","Select missing")) {selected=Set(available)}
                Button(tr("清空","Clear")) {selected=[]}
                Text(String(rows.count)+tr(" 套组装"," assemblies"))
                Spacer()
                if s.libraryBusy {
                    ProgressView().controlSize(.small)
                    Text(s.libraryProgress)
                    Button(tr("停止","Stop")) {s.libraryAction("cancel")}
                } else {
                    Button(tr("交给 AI","Ask AI")) {
                        let ids=selected.sorted().joined(separator:", ")
                        s.draft += (s.draft.isEmpty ? "" : "\n")+tr("请核对以下植物科的本地文件和可下载组装，准备下载基因组、蛋白与 GFF3。","Review local and available plant references and prepare genome, protein and GFF3 downloads. ")+family+" "+ids
                        s.chatOpened=UUID()
                    }
                    Button(tr("下载所选","Download selected")+" (\(selected.count))") {
                        s.libraryAction("download",ids:selected.sorted())
                        selected=[]
                    }.buttonStyle(.borderedProminent).disabled(selected.isEmpty)
                }
            }
            Divider()
            ScrollView {
                LazyVStack(alignment:.leading,spacing:10) {
                    ForEach(rows.indices,id:\.self) { i in
                        let item=rows[i]
                        let key=item.str("accession")
                        HStack {
                            if item["local"] as? Bool == true {
                                Button(tr("打开目录","Show folder")) {NSWorkspace.shared.open(URL(fileURLWithPath:item.str("path")))}
                            } else {
                                Toggle("",isOn:Binding(get:{selected.contains(key)},set:{ if $0 {selected.insert(key)} else {selected.remove(key)} })).labelsHidden().disabled(s.libraryBusy)
                            }
                            VStack(alignment:.leading) {
                                Text(item.str("species")).font(.headline)
                                Text(item.str("family")+"  ·  "+key).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if let bases=item["bases"] as? Int {Text(bases.formatted()+" bp").monospacedDigit()}
                        }
                        Divider()
                    }
                }.padding(.trailing,16)
            }
            Text(s.genomes.str("root")).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
        }.onAppear {if s.genomes.isEmpty {s.libraryAction("local")}}
    }
}
