import SwiftUI

private struct FamilyStep:Identifiable {
    let id:String
    let title:String
    let detail:String
    let parents:[String]
    init(_ row:JSON) {
        id=row.str("id")
        title=row.str("title").isEmpty ? id : row.str("title")
        detail=row.str("detail")
        parents=row["parents"] as? [String] ?? []
    }
}

// The screen and exported vector document share node bounds and edge routing.
private struct FamilyGraph {
    let steps:[FamilyStep]
    var bounds=[String:CGRect]()
    var routes=[[CGPoint]]()
    var labels=[String:[String]]()
    var size=CGSize.zero
    var valid:Bool { !steps.isEmpty && bounds.count == steps.count }

    static func lines(_ text:String) -> [String] {
        var lines=[String]()
        var current=""
        let attributes:[NSAttributedString.Key:Any]=[.font:NSFont.systemFont(ofSize:13,weight:.medium)]
        for word in text.split(whereSeparator:{$0.isWhitespace}) {
            let next=current.isEmpty ? String(word) : current+" "+word
            if (next as NSString).size(withAttributes:attributes).width <= 146 {
                current=next
                continue
            }
            if !current.isEmpty { lines.append(current); current="" }
            for char in word {
                let chunk=current+String(char)
                if !current.isEmpty && (chunk as NSString).size(withAttributes:attributes).width > 146 {
                    lines.append(current)
                    current=""
                }
                current.append(char)
            }
        }
        if !current.isEmpty { lines.append(current) }
        return lines
    }

    init(_ rows:[JSON]) {
        steps=rows.map(FamilyStep.init)
        guard Set(steps.map(\.id)).count == steps.count, !steps.contains(where:{$0.id.isEmpty}) else {return}
        var depth=[String:Int]()
        var layers=[[FamilyStep]]()
        while depth.count < steps.count {
            let ready=steps.filter { node in
                depth[node.id] == nil && node.parents.allSatisfy { depth[$0] != nil }
            }
            guard !ready.isEmpty else { return }
            for node in ready { depth[node.id]=layers.count }
            layers.append(ready)
        }
        let span=CGFloat(layers.map(\.count).max() ?? 1)*194 - 18
        var y:CGFloat=14
        for layer in layers {
            for node in layer { labels[node.id]=Self.lines(node.title) }
            let h=max(50, CGFloat(layer.map { labels[$0.id]?.count ?? 1 }.max() ?? 1)*18+20)
            var x=14+(span-(CGFloat(layer.count)*194-18))/2
            for node in layer {
                bounds[node.id]=CGRect(x:x,y:y,width:176,height:h)
                x+=194
            }
            y+=h+42
        }
        var width=span+28
        for node in steps {
            guard let end=bounds[node.id] else {continue}
            for (i,parent) in node.parents.enumerated() {
                guard let start=bounds[parent] else {continue}
                let dest=end.minX+end.width*CGFloat(i+1)/CGFloat(node.parents.count+1)
                var path=[CGPoint(x:start.midX,y:start.maxY)]
                if end.minY-start.maxY > 43 {
                    // Skip-level dependencies travel outside intermediate nodes.
                    let x=width
                    width+=10
                    path += [CGPoint(x:start.midX,y:start.maxY+12),CGPoint(x:x,y:start.maxY+12),
                             CGPoint(x:x,y:end.minY-14),CGPoint(x:dest,y:end.minY-14)]
                } else {
                    path += [CGPoint(x:start.midX,y:start.maxY+21),CGPoint(x:dest,y:start.maxY+21)]
                }
                path.append(CGPoint(x:dest,y:end.minY))
                routes.append(path)
            }
        }
        size=CGSize(width:width,height:max(0,y-28))
    }

    func svg(title:String) -> Data {
        func xml(_ text:String) -> String {
            text.replacingOccurrences(of:"&",with:"&amp;").replacingOccurrences(of:"<",with:"&lt;")
                .replacingOccurrences(of:">",with:"&gt;")
        }
        var out="""
        <svg xmlns="http://www.w3.org/2000/svg" width="\(size.width)" height="\(size.height)" viewBox="0 0 \(size.width) \(size.height)">
        <title>\(xml(title))</title>
        <defs><marker id="arrow" markerWidth="9" markerHeight="8" refX="8" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path d="M0,0 L8,4 L0,8 Z" fill="#555"/></marker></defs>
        <rect width="100%" height="100%" fill="white"/>
        """
        for path in routes {
            let points=path.map{"\($0.x),\($0.y)"}.joined(separator:" ")
            out+="<polyline points=\"\(points)\" fill=\"none\" stroke=\"#555\" stroke-width=\"1.4\" marker-end=\"url(#arrow)\"/>"
        }
        for step in steps {
            guard let r=bounds[step.id], let lines=labels[step.id] else {continue}
            out+="<g><title>\(xml(step.detail))</title><rect x=\"\(r.minX)\" y=\"\(r.minY)\" width=\"\(r.width)\" height=\"\(r.height)\" rx=\"10\" fill=\"white\" stroke=\"#333\"/>"
            for (i,line) in lines.enumerated() {
                let y=r.midY + CGFloat(i)*18 - CGFloat(lines.count-1)*9 + 4
                out+="<text x=\"\(r.midX)\" y=\"\(y)\" text-anchor=\"middle\" font-family=\"sans-serif\" font-size=\"13\">\(xml(line))</text>"
            }
            out+="</g>"
        }
        return Data((out+"</svg>").utf8)
    }
}

private struct FamilyCanvas:View {
    let graph:FamilyGraph
    @Binding var selected:String
    var body:some View {
        ZStack(alignment:.topLeading) {
            Canvas { context,_ in
                for points in graph.routes {
                    guard let tip=points.last else {continue}
                    var line=Path()
                    line.addLines(points)
                    context.stroke(line,with:.color(.primary.opacity(0.65)),lineWidth:1.4)
                    var arrow=Path()
                    arrow.addLines([CGPoint(x:tip.x-4,y:tip.y-8),tip,CGPoint(x:tip.x+4,y:tip.y-8)])
                    arrow.closeSubpath()
                    context.fill(arrow,with:.color(.primary.opacity(0.8)))
                }
            }.allowsHitTesting(false)
            ForEach(graph.steps) { node in
                if let b=graph.bounds[node.id] {
                    Button {
                        selected = selected == node.id ? "" : node.id
                    } label:{
                        Text((graph.labels[node.id] ?? []).joined(separator:"\n"))
                            .font(.system(size:13,weight:.medium)).multilineTextAlignment(.center)
                            .frame(width:b.width,height:b.height)
                            .background(Color.primary.opacity(selected == node.id ? 0.12 : 0.025),in:RoundedRectangle(cornerRadius:10))
                            .overlay(RoundedRectangle(cornerRadius:10).strokeBorder(Color.primary.opacity(selected == node.id ? 0.9 : 0.38),lineWidth:selected == node.id ? 2 : 1))
                            .contentShape(Rectangle())
                    }.buttonStyle(.plain).position(x:b.midX,y:b.midY)
                }
            }
        }.frame(width:graph.size.width,height:graph.size.height)
    }
}

struct FamilyDesign:View {
    @EnvironmentObject var s:Session
    @State private var selected=""
    @State private var tab=0
    @State private var speciesText=""
    @State private var chooseSpecies=false
    @State private var excluded=Set<String>()
    @State private var exportStatus=""
    @State private var zoom:CGFloat=1
    private var species:[String] { s.design["species"] as? [String] ?? [] }
    private var discussion:[JSON] { s.design.rows("discussion") }
    private var prompt:String { tr("例如，MADS-box 基因家族为何扩张？","Example: Why did the MADS-box gene family expand?") }

    var body:some View {
        GeometryReader { geo in
            VStack(alignment:.leading,spacing:12) {
                HStack {
                    Text(tr("基因家族研究","Gene family study")).font(.title3.weight(.semibold))
                    Spacer()
                    Button(tr("准备工作流","Prepare workflow")) { s.prepareWorkflow() }
                        .disabled(!s.connected || s.busy || s.design.rows("nodes").isEmpty)
                }
                Divider()
                if geo.size.width >= 756 && geo.size.height >= 410 {
                    HStack(spacing:20) {
                        conversation.frame(width:min(450,geo.size.width*0.44)).clipped()
                        Divider()
                        diagram
                    }
                } else {
                    Picker("",selection:$tab) {
                        Text(tr("讨论","Discuss")).tag(0)
                        Text(tr("流程图","Workflow graph")).tag(1)
                    }.labelsHidden().pickerStyle(.segmented)
                    if tab==0 { conversation } else { diagram }
                }
            }.frame(width:geo.size.width,height:geo.size.height,alignment:.topLeading).clipped()
        }
        .onChange(of:s.path) { _,_ in
            selected=""; exportStatus=""; chooseSpecies=false; speciesText=""; tab=0
        }
    }

    private var conversation:some View {
        VStack(alignment:.leading,spacing:10) {
            Text(tr("研究问题","Research question")).font(.headline)
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment:.leading,spacing:16) {
                        if discussion.isEmpty && s.design.str("reply").isEmpty {
                            Text(tr("从你想解决的问题开始。","Start with the question you want to answer."))
                                .foregroundStyle(.secondary)
                        }
                        ForEach(discussion.indices,id:\.self) { i in
                            let item=discussion[i]
                            VStack(alignment:.leading,spacing:5) {
                                if item.str("role")=="user" { Text(tr("你","You")).font(.caption.bold()).foregroundStyle(.secondary) }
                                Text(item.str("text")).textSelection(.enabled).lineSpacing(4)
                            }
                        }
                        if !s.design.str("reply").isEmpty && discussion.last?.str("text") != s.design.str("reply") {
                            Text(s.design.str("reply")).textSelection(.enabled)
                        }
                        if s.designBusy {
                            HStack {
                                ProgressView().controlSize(.small)
                                Text(tr("正在整理方案…","Preparing the design…")).foregroundStyle(.secondary)
                                Spacer()
                                Button(tr("停止","Stop")) { s.cancelDesign() }
                            }
                        }
                        Color.clear.frame(height:1).id("bottom")
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }.onChange(of:discussion.count,initial:true) { _,_ in proxy.scrollTo("bottom",anchor:.bottom) }
            }
            TextField(prompt,text:$s.designDraft,axis:.vertical).lineLimit(2...6).inputSurface()
                .onSubmit { submit() }
            HStack {
                Text(tr("仅设计，不执行分析","Design only · no execution")).font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button(tr("发送","Send")) { submit() }.disabled(s.busy || !s.connected || s.designDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
        }
    }

    private func submit() {
        let text=s.designDraft.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !text.isEmpty, s.connected, !s.busy else {return}
        s.designTurn(text)
    }

    private var speciesSelection:some View {
        VStack(alignment:.leading,spacing:8) {
            Button {
                speciesText=""; excluded=[]
                chooseSpecies.toggle()
            } label:{
                HStack(spacing:6) {
                    Image(systemName:chooseSpecies ? "chevron.down" : "chevron.right").font(.caption)
                    Text(tr("选择物种","Select species"))
                    if !species.isEmpty {Text("("+String(species.count)+")")}
                    Spacer()
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).foregroundStyle(.secondary)
            if chooseSpecies {
                if !species.isEmpty {
                    ScrollView {
                        LazyVStack(alignment:.leading,spacing:4) {
                            ForEach(species,id:\.self) { name in
                                Button {
                                    if !excluded.insert(name).inserted { excluded.remove(name) }
                                } label:{
                                    Label(name,systemImage:excluded.contains(name) ? "square" : "checkmark.square.fill")
                                }.buttonStyle(.plain)
                            }
                        }.frame(maxWidth:.infinity,alignment:.leading)
                    }.frame(maxHeight:90)
                }
                TextField(tr("添加物种，用逗号分隔","Add species separated by commas"),text:$speciesText,axis:.vertical)
                    .lineLimit(1...3).inputSurface()
                Button(tr("按这些物种修订方案","Revise using these species")) {
                    var names=species.filter{!excluded.contains($0)}
                    let added=speciesText.components(separatedBy:CharacterSet(charactersIn:",，、;；\n"))
                        .map{$0.trimmingCharacters(in:.whitespacesAndNewlines)}
                    for name in added where !name.isEmpty && !names.contains(name) {names.append(name)}
                    guard !names.isEmpty else {return}
                    let draft=s.designDraft
                    s.designTurn(tr("物种改为","Replace species: ")+names.joined(separator:", "))
                    s.designDraft=draft
                    chooseSpecies=false
                }.disabled(s.busy || !s.connected || (species.allSatisfy {excluded.contains($0)} && speciesText.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty))
            }
        }
    }

    private var diagram:some View {
        let graph=FamilyGraph(s.design.rows("nodes"))
        return VStack(alignment:.leading,spacing:8) {
            HStack {
                Text(s.design.str("family").isEmpty ? tr("分析流程","Workflow") : s.design.str("family")).font(.headline).lineLimit(1)
                Spacer()
                if graph.valid {
                    Button { zoom=max(0.4,zoom-0.1) } label:{ Image(systemName:"minus") }
                    Button("\(Int((zoom*100).rounded()))%") { zoom=1 }
                    Button { zoom=min(1.6,zoom+0.1) } label:{ Image(systemName:"plus") }
                    Button(tr("导出 SVG","Export SVG")) { export(graph) }.disabled(s.path.isEmpty)
                }
            }.buttonStyle(.plain)
            speciesSelection.interfaceMotion(chooseSpecies)
            if !s.design.str("goal").isEmpty {Text(s.design.str("goal")).lineLimit(3).foregroundStyle(.secondary).textSelection(.enabled)}
            if !exportStatus.isEmpty {Text(exportStatus).font(.caption).textSelection(.enabled)}
            if graph.valid {
                GeometryReader { geo in
                    ScrollView([.horizontal,.vertical]) {
                        FamilyCanvas(graph:graph,selected:$selected)
                            .scaleEffect(zoom,anchor:.topLeading)
                            .frame(width:graph.size.width*zoom,height:graph.size.height*zoom,alignment:.topLeading)
                            .frame(minWidth:geo.size.width,minHeight:geo.size.height)
                    }
                }
                .background(Color.primary.opacity(0.022),in:RoundedRectangle(cornerRadius:10))
            } else {
                Text(graph.steps.isEmpty ? tr("讨论后在这里查看分析步骤和依赖关系。","Steps and dependencies will appear here as you discuss the design.") :
                     tr("步骤存在循环、重复编号或缺失的依赖，请在对话中修订。","A dependency is missing, cyclic or duplicated. Revise the design in chat."))
                    .foregroundStyle(.secondary).frame(maxWidth:.infinity,maxHeight:.infinity)
            }
            if !chooseSpecies, let node=graph.steps.first(where:{$0.id==selected}) {
                HStack {
                    Text(node.title).font(.headline)
                    Spacer()
                    Button { selected="" } label:{ Image(systemName:"xmark") }.buttonStyle(.plain)
                }
                ScrollView {
                    Text(node.detail).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                }.frame(maxHeight:100)
            }
            let inputs=s.design["inputs"] as? [String] ?? []
            let questions=s.design["questions"] as? [String] ?? []
            if !inputs.isEmpty || !questions.isEmpty {
                DisclosureGroup(tr("输入和待确认问题","Inputs and open questions")) {
                    ScrollView {
                        VStack(alignment:.leading,spacing:6) {
                            if !inputs.isEmpty { Text(inputs.joined(separator:"\n")).textSelection(.enabled) }
                            if !questions.isEmpty { Text(questions.joined(separator:"\n")).textSelection(.enabled) }
                        }.frame(maxWidth:.infinity,alignment:.leading)
                    }.frame(maxHeight:110)
                }
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .interfaceMotion(selected)
    }

    private func export(_ graph:FamilyGraph) {
        let title=s.design.str("family")+" "+s.design.str("goal")
        let name="oggi-family-"+String(UUID().uuidString.prefix(8))+".svg"
        let url=URL(fileURLWithPath:s.path,isDirectory:true).appendingPathComponent(name)
        do {
            try graph.svg(title:title).write(to:url,options:.withoutOverwriting)
            exportStatus=tr("已保存至 ","Saved to ")+url.path
        } catch { exportStatus=error.localizedDescription }
    }
}
