import SwiftUI

enum Topic:Int,CaseIterable,Identifiable {
    case family,tree,synteny
    var id:Int {rawValue}
    var name:String { [tr("基因家族","Gene families"),tr("系统发育","Phylogeny"),tr("共线性","Synteny")][rawValue] }
    var key:String { ["family","tree","synteny"][rawValue] }
    var order:[String] {
        switch self {
        case .family: return ["reduce","identify","cluster","family-counts"]
        case .tree: return ["busco","species-tree","newick"]
        case .synteny: return ["reduce","identify","subcoli"]
        }
    }
}

struct BioMark: View {
    let topic:Topic
    var body:some View {
        Canvas { context,size in
            context.scaleBy(x:size.width/48,y:size.height/32)
            let midTone = Color.primary.opacity(0.75)
            let paleTone = Color.primary.opacity(0.48)
            func line(_ pts:[CGPoint],_ color:Color,_ width:CGFloat = 2) {
                var p = Path()
                p.addLines(pts)
                context.stroke(p,with:.color(color),style:StrokeStyle(lineWidth:width,lineCap:.round,lineJoin:.round))
            }
            func gene(_ x:CGFloat,_ y:CGFloat,_ color:Color,_ reverse:Bool = false) {
                let d:CGFloat = reverse ? -1 : 1
                var p = Path()
                p.addLines([CGPoint(x:x-6*d,y:y-3.5),CGPoint(x:x+2*d,y:y-3.5),CGPoint(x:x+6*d,y:y),CGPoint(x:x+2*d,y:y+3.5),CGPoint(x:x-6*d,y:y+3.5)])
                p.closeSubpath()
                context.fill(p,with:.color(color))
            }
            switch topic {
            case .family:
                line([.init(x:12,y:16),.init(x:21,y:16)],ink)
                line([.init(x:32,y:6),.init(x:21,y:6),.init(x:21,y:26),.init(x:32,y:26)],ink)
                gene(8,16,ink); gene(38,6,ink); gene(38,26,ink)
                context.fill(Path(CGRect(x:18,y:13,width:6,height:6)),with:.color(paleTone))
            case .tree:
                line([.init(x:3,y:18),.init(x:11,y:18)],midTone)
                line([.init(x:40,y:25),.init(x:11,y:25),.init(x:11,y:11),.init(x:21,y:11)],midTone)
                line([.init(x:40,y:17),.init(x:21,y:17),.init(x:21,y:6),.init(x:31,y:6)],midTone)
                line([.init(x:40,y:9),.init(x:31,y:9),.init(x:31,y:3),.init(x:40,y:3)],midTone)
                for y in [3,9,17,25] {
                    context.fill(Path(ellipseIn:CGRect(x:38,y:y-2,width:5,height:5)),with:.color(midTone))
                }
            case .synteny:
                let colors = [ink,paleTone,midTone]
                for i in 0..<3 {
                    let x = CGFloat(8+i*16), to = CGFloat([8,40,24][i])
                    line([.init(x:x,y:9),.init(x:to,y:23)],colors[i].opacity(0.5),3)
                    gene(x,6,colors[i]); gene(to,26,colors[i],i != 0)
                }
            }
        }.accessibilityHidden(true)
    }
}

private struct BioTool:Decodable, Identifiable {
    let name,zh,en,purpose_zh,purpose_en,input_zh,input_en,output_zh,output_en,kind:String
    var id:String { name }
    var title:String { tr(zh,en) }
    var isTree:Bool { kind == "preview" }
    func matches(_ query:String) -> Bool {
        query.isEmpty || [name,zh,en,purpose_zh,purpose_en,input_zh,input_en,output_zh,output_en]
            .contains { $0.localizedCaseInsensitiveContains(query) }
    }
}

private struct BioGroup:Decodable,Identifiable {
    let id,zh,en:String
    let topics:[String]
    let tools:[BioTool]
    var title:String { tr(zh,en) }
    static let catalog:[BioGroup] = {
        guard let url = Bundle.main.url(forResource:"categories",withExtension:"json"),
              let data = try? Data(contentsOf:url) else {return []}
        return (try? JSONDecoder().decode([BioGroup].self,from:data)) ?? []
    }()
}

private struct ToolSummary:View {
    let tool:BioTool
    let status:String?
    private var badge:String {
        if tool.isTree {return tr("预览","Preview")}
        switch status {
        case "native": return tr("内置命令","Built-in")
        case "available": return tr("已找到","Found")
        case "missing": return tr("未找到","Not found")
        default: return ""
        }
    }
    private func field(_ title:String, _ detail:String) -> some View {
        HStack(alignment:.firstTextBaseline,spacing:12) {
            Text(title).foregroundStyle(.secondary).frame(width:54,alignment:.leading)
            Text(detail).frame(maxWidth:.infinity,alignment:.leading)
                .fixedSize(horizontal:false,vertical:true).lineSpacing(3)
        }.font(.callout).multilineTextAlignment(.leading)
    }
    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            HStack(alignment:.firstTextBaseline,spacing:10) {
                Text(tool.title).font(.headline)
                Text(tool.isTree ? "Newick" : tool.name).font(.system(.callout,design:.monospaced)).foregroundStyle(.secondary)
                Spacer(minLength:0)
                Text(badge).foregroundStyle(.secondary).font(.caption).fixedSize()
            }.padding(.bottom,3)
            field(tr("用途","Use"),tr(tool.purpose_zh,tool.purpose_en))
            field(tr("输入","Input"),tr(tool.input_zh,tool.input_en))
            field(tr("输出","Output"),tr(tool.output_zh,tool.output_en))
        }.frame(maxWidth:.infinity,alignment:.leading).fixedSize(horizontal:false,vertical:true)
    }
}

private enum WorkflowKind:String,CaseIterable,Identifiable {
    case family,phylogeny,combined
    var id:String {rawValue}
    var title:String {
        switch self {
        case .family:return tr("基因家族鉴定","Gene family identification")
        case .phylogeny:return tr("系统发育","Phylogeny")
        case .combined:return tr("联合分析","Combined analysis")
        }
    }
    var steps:String {
        switch self {
        case .family:return "identify → subcoli → cluster"
        case .phylogeny:return "busco → species-tree"
        case .combined:return "identify → subcoli → busco → species-tree → cluster"
        }
    }
    var summary:String {
        switch self {
        case .family:return tr("鉴定家族成员，结合共线性证据进行聚类。","Identify family members and cluster with synteny evidence.")
        case .phylogeny:return tr("提取单拷贝标记，推断物种树。","Extract single-copy markers and infer a species tree.")
        case .combined:return tr("在家族分析中加入物种树，辅助聚类。","Use both synteny and the species tree for family clustering.")
        }
    }
}

struct BioTools:View {
    let root:String
    @Binding var topic:Topic?
    @EnvironmentObject var session:Session
    @AppStorage("language") private var language = "zh"
    @State private var viewMode = 0
    @State private var workflow:WorkflowKind?
    @State private var selected:BioTool?
    @State private var editing = false
    @State private var category = ""
    @State private var query = ""

    private var groups:[BioGroup] {
        let needle = query.trimmingCharacters(in:.whitespacesAndNewlines)
        return BioGroup.catalog.compactMap { group in
            if let topic, !group.topics.contains(topic.key) {return nil}
            if needle.isEmpty || group.zh.localizedCaseInsensitiveContains(needle)
                || group.en.localizedCaseInsensitiveContains(needle) {return group}
            let matches = group.tools.filter { $0.matches(needle) }
            if matches.isEmpty { return nil }
            return BioGroup(id:group.id,zh:group.zh,en:group.en,topics:group.topics,tools:matches)
        }
    }

    private func browse(_ item:Topic?) {
        topic = item
        selected = nil
        editing = false
        category = ""
        query = ""
    }
    private func inspect(_ tool:BioTool) {
        selected = tool
        if !tool.isTree {session.inspect("tools",tool.name)}
    }
    private var themes:some View {
        ScrollView(.horizontal,showsIndicators:false) {
            HStack(spacing:6) {
                Button(tr("全部分类","All categories")) {browse(nil)}.buttonStyle(RowStyle(selected:topic == nil))
                ForEach(Topic.allCases) { item in
                    Button {browse(item)} label:{
                        HStack { BioMark(topic:item).frame(width:30,height:20); Text(item.name) }
                    }.buttonStyle(RowStyle(selected:topic == item))
                }
            }.fixedSize()
        }
    }
    private func order(_ item:Topic) -> some View {
        ScrollView(.horizontal,showsIndicators:false) {
            HStack(spacing:8) {
                Text(item == .synteny ? tr("局部共线性推荐顺序","Local synteny example") : tr("推荐顺序","Suggested order")).foregroundStyle(.secondary)
                ForEach(item.order,id:\.self) { key in
                    if let tool = BioGroup.catalog.lazy.flatMap({$0.tools}).first(where:{$0.name == key}) {
                        if key != item.order.first {Image(systemName:"arrow.right").font(.caption).foregroundStyle(.tertiary)}
                        Button(tool.isTree ? "Newick" : key) {inspect(tool)}.buttonStyle(.plain).fontWeight(.medium)
                    }
                }
            }.padding(.vertical,4)
        }
    }
    private func categories(_ items:[BioGroup]) -> some View {
        ScrollView {
            VStack(alignment:.leading,spacing:2) {
                Button(tr("所有分类","All categories")) {category = ""}.buttonStyle(RowStyle(selected:category.isEmpty))
                ForEach(items) { group in
                    Button { category = group.id } label:{
                        HStack {
                            Text(group.title).fixedSize(horizontal:false,vertical:true)
                            Spacer()
                            Text(String(group.tools.count)).foregroundStyle(.secondary).font(.caption)
                        }.padding(.vertical,5)
                    }.buttonStyle(RowStyle(selected:category == group.id))
                }
            }.padding(.trailing,16).padding(.vertical,4)
        }.frame(width:200)
    }
    private func cards(_ items:[BioGroup]) -> some View {
        ScrollView {
            LazyVStack(alignment:.leading,spacing:10) {
                ForEach(items.filter {category.isEmpty || $0.id == category}) { group in
                    Text(group.title).font(.headline).padding(.top,7)
                    ForEach(group.tools) { tool in
                        Button {inspect(tool)} label:{
                            ToolSummary(tool:tool,status:session.toolStatus[tool.name])
                                .padding(16).background(Color.primary.opacity(0.055),in:RoundedRectangle(cornerRadius:10))
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain)
                    }
                }
            }.padding(.trailing,16).padding(.bottom,16)
        }.id(category + query + (topic?.key ?? ""))
    }
    private var browser:some View {
        let items = groups
        return VStack(alignment:.leading,spacing:12) {
            themes
            if let topic {order(topic)}
            TextField(tr("搜索工具、用途、输入或输出","Search by tool, purpose, input or output"),text:$query)
                .inputSurface().onChange(of:query) {_,_ in category = ""}
            if items.isEmpty {
                Text(BioGroup.catalog.isEmpty ? tr("无法读取工具目录","Tool catalog unavailable") : tr("未找到匹配工具","No matching tools"))
                    .foregroundStyle(.secondary)
                Button(tr("显示全部工具","Show all tools")) {browse(nil)}
            } else {
                HStack(alignment:.top,spacing:14) {categories(items); Divider(); cards(items)}
            }
        }
    }
    @ViewBuilder private func detail(_ tool:BioTool) -> some View {
        if editing {
            ToolEditor(tool:tool.name,cancel:{editing = false})
        } else {
            HStack {
                Button {selected = nil} label:{Label(tr("返回列表","Back to list"),systemImage:"chevron.left")}
                Spacer()
                if !tool.isTree {
                    Button(tr("加入流程…","Add to workflow…")) {editing = true}
                }
            }
            if tool.isTree {
                TreePreview(root:root)
            } else {
                ScrollView {
                    VStack(alignment:.leading,spacing:16) {
                        ToolSummary(tool:tool,status:session.toolStatus[tool.name])
                        Text(tr("命令帮助","Command help")).font(.headline)
                        InfoText()
                    }.textSelection(.enabled)
                }
            }
        }
    }
    private var workflowList:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:12) {
                ForEach(WorkflowKind.allCases) { item in
                    Button {workflow=item} label:{
                        VStack(alignment:.leading,spacing:10) {
                            HStack {
                                BioMark(topic:item == .phylogeny ? .tree : item == .family ? .family : .synteny)
                                    .frame(width:30,height:20)
                                Text(item.title).font(.title3.bold())
                                Spacer()
                                Text("/workflow "+item.rawValue).font(.system(.callout,design:.monospaced)).foregroundStyle(.secondary)
                                Image(systemName:"chevron.right").foregroundStyle(.secondary)
                            }
                            Text(item.summary)
                            Text(item.steps).foregroundStyle(.secondary).font(.system(.callout,design:.monospaced))
                        }.multilineTextAlignment(.leading).padding(18)
                        .background(Color.primary.opacity(0.055),in:RoundedRectangle(cornerRadius:12))
                        .contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
                Text(tr("使用 GFF 和基因组目录时，工作流会先用 reduce 准备组装清单。","Workflows starting from GFF and genome folders use reduce to prepare the manifest first."))
                    .font(.callout).foregroundStyle(.secondary)
            }.padding(.trailing,16)
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:16) {
            if let workflow {
                ToolEditor(tool:"workflow:"+workflow.rawValue,cancel:{self.workflow=nil})
            } else if let selected {detail(selected)} else {
                Picker("",selection:$viewMode) {
                    Text(tr("工作流","Workflows")).tag(0)
                    Text(tr("全部工具","All tools")).tag(1)
                    Text(tr("基因组库","Genomes")).tag(2)
                }.pickerStyle(.segmented).labelsHidden().frame(width:330)
                if viewMode==0 {workflowList} else if viewMode==2 {GenomeLibrary()} else {browser}
            }
        }.padding(22).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .interfaceMotion(viewMode).interfaceMotion(workflow).interfaceMotion(selected?.name)
        .id(language)
    }
}
