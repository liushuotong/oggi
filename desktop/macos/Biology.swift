import SwiftUI

enum Topic:Int,CaseIterable,Identifiable {
    case family,tree,synteny
    var id:Int {rawValue}
    var name:String { [tr("基因家族","Gene families"),tr("系统发育","Phylogeny"),tr("共线性","Synteny")][rawValue] }
    var groups:[String] {
        switch self {
        case .family: return ["Family member identification","Clustering","Orthology","Motif analysis"]
        case .tree: return ["Phylogeny"]
        case .synteny: return ["Synteny"]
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

struct BioTools:View {
    let root:String
    @Binding var topic:Topic?
    @EnvironmentObject var session:Session
    @State private var toolName = ""
    @State private var query = ""
    @State private var treeOpen = false
    func groupTitle(_ key:String) -> String {
        let names = ["Hypothesis testing":"假设检验","Figures and integrations":"绘图和集成","Input preparation":"输入准备",
                     "Family member identification":"家族成员鉴定","Clustering":"聚类","Orthology":"直系同源关系",
                     "Synteny":"共线性","Phylogeny":"系统发育","Motif analysis":"基序分析"]
        return tr(names[key] ?? key,key)
    }
    static let catalog = (try? JSONSerialization.jsonObject(with:Data(contentsOf:Bundle.main.url(forResource:"tools",withExtension:"json")!))) as? [JSON] ?? []
    var body:some View {
        VStack(alignment:.leading,spacing:18) {
            HStack {
                Button(tr("全部工具","All tools")) {topic = nil; treeOpen = false; toolName = ""; query = ""}
                ForEach(Topic.allCases) { item in
                    Button {topic = item; treeOpen = false; toolName = ""; query = ""} label:{
                        HStack { BioMark(topic:item).frame(width:30,height:20); Text(item.name) }
                            .padding(8).background(Color.primary.opacity(item == topic ? 0.08 : 0),in:RoundedRectangle(cornerRadius:9))
                    }.buttonStyle(.plain)
                }
            }
            if !toolName.isEmpty {
                HStack {
                    Button {toolName = ""} label:{Label(tr("返回列表","Back to list"),systemImage:"chevron.left")}
                    Text(toolName).font(.headline)
                }
                ScrollView {InfoText()}
            } else {
            if topic == .tree {
                Button(treeOpen ? tr("返回工具","Back to tools") : tr("预览 Newick 树","Preview Newick tree")) { treeOpen.toggle() }
            }
            if treeOpen && topic == .tree {
                TreePreview(root:root)
            } else {
                TextField(tr("搜索工具","Search tools"),text:$query).inputSurface()
                ScrollView {
                    VStack(alignment:.leading,spacing:12) {
                        ForEach(Self.catalog.indices,id:\.self) { i in
                            let group = Self.catalog[i]
                            let tools = (group["tools"] as? [String] ?? []).filter {query.isEmpty || $0.localizedCaseInsensitiveContains(query)}
                            if !tools.isEmpty && (topic == nil || topic!.groups.contains(group.str("name"))) {
                                Text(groupTitle(group.str("name"))).font(.headline).padding(.top,8)
                                LazyVGrid(columns:[GridItem(.adaptive(minimum:164))]) {
                                    ForEach(tools,id:\.self) { tool in
                                        Button {toolName = tool; session.inspect("tools",tool)} label:{
                                            HStack {Text(tool); Spacer(); Image(systemName:"book").foregroundStyle(.secondary)}
                                        }.buttonStyle(RowStyle(selected:true)).help("/help "+tool)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            }
        }.padding(24).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
    }
}
