import SwiftUI

// Field order is also command-line order. An empty flag is a positional argument.
private struct ToolField {
    enum Kind { case text, file, folder, output }
    let flag:String
    let label:String
    let kind:Kind
    let choices:[String]
    let required:Bool

    init(_ flag:String, _ label:String, _ kind:Kind = .text, required:Bool = false,
         choices:[String] = []) {
        self.flag = flag
        self.label = label
        self.kind = kind
        self.choices = choices
        self.required = required
    }

    static func fields(_ tool:String) -> [ToolField] {
        func input(_ flag:String, _ label:String, _ required:Bool = true) -> ToolField {
            ToolField(flag,label,.file,required:required)
        }
        func folder(_ flag:String, _ label:String, _ required:Bool = true) -> ToolField {
            ToolField(flag,label,.folder,required:required)
        }
        func output(_ flag:String, _ label:String, _ required:Bool = true) -> ToolField {
            ToolField(flag,label,.output,required:required)
        }
        func choice(_ flag:String, _ label:String, _ choices:[String]) -> ToolField {
            ToolField(flag,label,choices:choices)
        }
        func value(_ flag:String, _ label:String) -> ToolField { ToolField(flag,label,required:true) }
        let source = input("--input",tr("输入文件","Input file"))
        let target = output("--output",tr("新输出文件","New output file"))
        let directory = output("--output",tr("输出目录","Output directory"))
        let manifest = input("--manifest",tr("组装清单","Assembly manifest"))
        let gff = folder("--gff-dir",tr("注释目录","GFF directory"))
        let genomes = folder("--genome-dir",tr("基因组目录","Genome directory"))
        let threads = ToolField("--threads",tr("线程数","Threads"))
        let alignment = tr("多序列比对","Alignment")
        let proteins = tr("蛋白序列","Protein FASTA")
        let seq = tr("序列文件","Sequence FASTA")
        let out = tr("输出文件","Output file")
        let prefix = tr("输出前缀","Output prefix")
        let operation = tr("操作","Operation")
        let db = tr("数据库前缀","Database prefix")
        switch tool {
        case "workflow:family","workflow:phylogeny","workflow:combined":
            var list=[input("--manifest",manifest.label,false),folder("--gff-dir",gff.label,false),
                      folder("--genome-dir",genomes.label,false)]
            if tool != "workflow:phylogeny" {list += [input("--hmm","HMM"),input("--ref",tr("参考蛋白","Reference proteins"),false)]}
            if tool != "workflow:family" {list.append(value("--lineage",tr("BUSCO 谱系或路径","BUSCO lineage or path")))}
            return list+[threads,directory]
        case "fasta-stats": return [source,target]
        case "fasta-select": return [source,input("--ids",tr("每行一个 ID","One ID per line")),target]
        case "table-join":
            return [source,input("--right",tr("右表 TSV","Right TSV")),value("--key",tr("共有列名","Shared column")),target]
        case "reduce": return [gff,genomes,directory]
        case "mcscanx": return [gff,genomes,ToolField("--max-hit",tr("最大命中数","Maximum hits")),ToolField("--evalue","E-value")]
        case "MCScanX": return [value("",tr("同名 .gff 与 .blast 文件的公共前缀","Shared .gff and .blast prefix"))]
        case "wgdi":
            return [folder("--pep-dir",tr("蛋白目录","Protein directory")),folder("--bed-dir",tr("BED 目录","BED directory")),
                    output("--out-dir",tr("输出目录","Output directory")),threads]
        case "genome-library": return [value("--family",tr("植物科名","Plant family")),value("--accession",tr("组装编号","Assembly accession")),target]
        case "fetch-plant":
            return [value("--species",tr("物种标识","Ensembl species")),value("--pfam","Pfam ID"),
                    ToolField("--reference","UniProt ID"),directory]
        case "identify":
            return [manifest,input("--hmm",tr("家族模型","Family HMM")),input("--ref",tr("参考蛋白","Reference proteins"),false),
                    ToolField("--evalue-hmm","HMM E-value"),threads,directory]
        case "subcoli":
            return [manifest,input("--id-table",tr("家族成员表","Member table")),input("--blast",tr("命中表","Hit table"),false),
                    ToolField("--up",tr("上游基因数","Upstream genes")),ToolField("--down",tr("下游基因数","Downstream genes")),
                    threads,output("--output",prefix)]
        case "paper-tables": return [value("--doi","DOI"),directory]
        case "compare-loci":
            return [input("--tables",tr("论文表格文件","Article tables")),value("--table",tr("表格编号","Table ID")),
                    value("--column",tr("位点列","Locus column")),folder("--identify",tr("鉴定结果目录","Identification directory")),target]
        case "family-counts":
            return [input("--members",tr("成员表，和聚类表二选一","Members or clusters"),false),
                    input("--clusters",tr("聚类表","Cluster assignments"),false),input("--assessed-manifest",tr("已评估清单","Assessed assemblies"),false),
                    input("--panel-manifest",tr("全部组装清单","Panel assemblies"),false),target]
        case "figure":
            return [choice("",tr("图形类型","Plot"),["copy-number","presence-absence","occupancy","pan-core","gene-tree","domains","synteny"]),
                    source,output("--output","PDF / SVG",false)]
        case "tbtools-plugin": return [value("--plugin",tr("插件名","Plugin name")),source,target]
        case "tbtools-heatmap": return [input("--matrix",tr("矩阵","Matrix")),output("--output","PDF / SVG / PNG",false)]
        case "cluster":
            return [source,input("--gene-map",tr("基因映射表","Gene map")),ToolField("--method",tr("聚类方法","Clustering method")),
                    input("--gene-tree",tr("基因树","Gene tree"),false),input("--species-tree",tr("物种树","Species tree"),false),directory]
        case "cdhit":
            return [input("-i",proteins),ToolField("-c",tr("序列一致性","Sequence identity")),ToolField("-T",threads.label),output("-o",out)]
        case "mmseqs":
            return [choice("--mode",operation,["easy-cluster","easy-linclust","easy-search"]),source,
                    input("--target",tr("搜索目标","Search target"),false),ToolField("--min-seq-id",tr("最低一致性","Minimum identity")),
                    ToolField("--coverage",tr("覆盖度","Coverage")),threads,output("--output",prefix)]
        case "orthofinder":
            return [folder("--input",tr("蛋白组目录或下方已有结果","Proteomes or results below"),false),
                    folder("--results-dir",tr("已有结果","Existing results"),false),ToolField("--level",tr("HOG 层级","HOG level")),
                    output("--parsed-output",tr("解析结果表","Parsed table"),false)]
        case "busco":
            return [input("--input",tr("序列文件或下方清单","FASTA or manifest below"),false),
                    input("--manifest",manifest.label,false),value("--lineage",tr("谱系数据集","Lineage dataset")),
                    choice("--mode",tr("输入类型","Input type"),["proteins","genome","transcriptome"]),threads,directory]
        case "species-tree":
            return [folder("--busco-dir",tr("BUSCO 目录或下方清单","BUSCO directory or manifest below"),false),
                    input("--manifest",manifest.label,false),ToolField("--lineage",tr("谱系数据集","Lineage dataset")),
                    choice("--strategy",tr("建树策略","Tree strategy"),["astral","concat"]),threads,directory]
        case "research":
            return [choice("",operation,["start","list","status","report","audit"]),input("--data",tr("工作区内的数据表","Workspace table"),false),
                    ToolField("--question",tr("研究问题","Research question")),ToolField("--run",tr("运行编号","Run ID"))]
        case "mcp":
            return [choice("",operation,["servers","tools","resources","templates","prompts"]),ToolField("",tr("服务名称","Server name"))]
        case "makeblastdb":
            return [input("-in",seq),choice("-dbtype",tr("序列类型","Sequence type"),["prot","nucl"]),output("-out",prefix)]
        case "blastp","blastn","blastx","tblastn":
            return [input("-query",tr("查询序列","Query FASTA")),input("-subject",tr("目标序列或下方数据库","Subject FASTA or database below"),false),
                    ToolField("-db",db),ToolField("-evalue","E-value"),ToolField("-outfmt",tr("输出格式编号","Output format code")),output("-out",out,false)]
        case "diamond":
            return [choice("",operation,["blastp","blastx","makedb"]),input("--query",tr("查询序列","Query FASTA"),false),
                    input("--in",tr("建库蛋白序列","Proteins for makedb"),false),value("--db",db),threads,output("--out",out,false)]
        case "hmmbuild": return [output("",tr("新 HMM 文件","New HMM file")),input("",alignment)]
        case "hmmpress": return [input("",tr("模型库","HMM library"))]
        case "hmmsearch","hmmscan":
            return [output("--tblout",tr("命中表","Hit table"),false),output("--domtblout",tr("结构域命中表","Domain hits"),false),
                    input("",tool == "hmmscan" ? tr("已索引模型库","Indexed HMM library") : "HMM"),input("",proteins)]
        case "mafft": return [ToolField("--thread",threads.label),input("",seq)]
        case "trimal": return [input("-in",alignment),output("-out",out)]
        case "iqtree":
            return [input("-s",alignment),ToolField("-m",tr("替换模型","Substitution model")),ToolField("-B","Ultrafast bootstrap"),
                    ToolField("-T",threads.label),output("--prefix",prefix,false)]
        case "FastTree": return [input("",alignment)]
        case "meme": return [input("",seq),ToolField("-nmotifs",tr("基序数","Motif count")),output("-o",directory.label)]
        default: return []
        }
    }
}

struct ToolEditor:View {
    let tool:String
    let cancel:()->Void
    @EnvironmentObject private var s:Session
    @State private var values = [Int:String]()
    @State private var raw = false
    @State private var rawArgs = ""
    @State private var generated = ""
    @State private var stdout = ""
    @State private var browsing:Int?
    @State private var waiting = false
    @State private var checked:[String] = []
    @State private var preview = ""
    @State private var issues:[String] = []

    private var workflow:Bool {tool.hasPrefix("workflow:")}
    private var fields:[ToolField] { ToolField.fields(tool) }
    private func value(_ index:Int) -> String {
        values[index] ?? fields[index].choices.first ?? ""
    }
    private func binding(_ index:Int) -> Binding<String> {
        Binding(get:{value(index)},set:{values[index] = $0})
    }
    private var arguments:String {
        if raw {return rawArgs}
        var parts = [String]()
        for (i, field) in fields.enumerated() {
            let item = value(i)
            if item.isEmpty {continue}
            if !field.flag.isEmpty {parts.append(field.flag)}
            // The bridge tokenizes using shlex.split; it never invokes a shell.
            parts.append("'" + item.replacingOccurrences(of:"'",with:"'\\''") + "'")
        }
        return parts.joined(separator:" ")
    }
    private var signature:[String] {
        [tool,arguments,stdout,s.path,s.execution.str("mode"),s.execution.str("version")]
    }
    private var ready:Bool {
        if stdout.hasSuffix("/") {return false}
        if raw {return !rawArgs.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty}
        if fields.indices.contains(where:{fields[$0].kind == .output && value($0).hasSuffix("/")}) {return false}
        if fields.indices.contains(where:{fields[$0].required && value($0).trimmingCharacters(in:.whitespacesAndNewlines).isEmpty}) {
            return false
        }
        if workflow {
            return value(0).isEmpty ? !value(1).isEmpty && !value(2).isEmpty : value(1).isEmpty && value(2).isEmpty
        }
        switch tool {
        case "blastp","blastn","blastx","tblastn","family-counts","busco","orthofinder","species-tree":
            let start = tool.hasPrefix("blast") || tool == "tblastn" ? 1 : 0
            return value(start).isEmpty != value(start+1).isEmpty
        case "diamond":
            return value(0) == "makedb" ? value(1).isEmpty && !value(2).isEmpty : !value(1).isEmpty && value(2).isEmpty
        default:return true
        }
    }

    private func request(_ append:Bool) {
        guard !waiting, s.connected, !s.busy, ready else {return}
        if append && (checked != signature || preview.isEmpty || !issues.isEmpty) {return}
        s.toolReport = [:]
        waiting = true
        if !append {
            checked = signature
            preview = ""
            issues = []
        }
        s.send("desktop_tool_prepare",["tool":tool,"args":arguments,"stdout":stdout,"append":append])
    }

    private func choose(_ url:URL, index:Int) {
        let path = url.standardizedFileURL.path
        let root = URL(fileURLWithPath:s.path,isDirectory:true).standardizedFileURL.path
        let base = root == "/" ? root : root + "/"
        let relative = path == root ? "." : (path.hasPrefix(base) ? String(path.dropFirst(base.count)) : path)
        if index < 0 {
            stdout = relative + "/" + (stdout as NSString).lastPathComponent
        } else if fields[index].kind == .output {
            values[index] = relative + "/" + (value(index) as NSString).lastPathComponent
        } else {
            values[index] = relative
        }
        browsing = nil
    }

    private func row(_ i:Int) -> some View {
        let field = fields[i]
        return VStack(alignment:.leading,spacing:5) {
            HStack {
                Text(field.label + (field.required ? " *" : "")).fontWeight(.medium)
                if !field.flag.isEmpty {
                    Text(field.flag).font(.system(.caption,design:.monospaced)).foregroundStyle(.secondary)
                }
            }
            if field.choices.isEmpty {
                HStack {
                    TextField(field.kind == .output ? tr("新路径","New path") : field.label,text:binding(i)).inputSurface()
                    if field.kind != .text {
                        Button { browsing = i } label:{
                            Label(field.kind == .output ? tr("父目录","Parent folder") : tr("浏览","Browse"),systemImage:"folder")
                        }
                    }
                }
            } else {
                Picker(field.label,selection:binding(i)) {
                    ForEach(field.choices,id:\.self) { option in Text(option).tag(option) }
                }.labelsHidden().pickerStyle(.radioGroup)
            }
        }
    }

    private var parameters:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Button(tr("参数表单","Fields")) {raw = false}
                    .disabled(!raw || fields.isEmpty)
                Button(tr("原始参数","Raw arguments")) {
                    if generated != arguments || rawArgs.isEmpty {
                        generated = arguments
                        rawArgs = generated
                    }
                    raw = true
                }.disabled(raw)
                Spacer()
                if !raw {Text(tr("* 必填","* Required")).font(.caption).foregroundStyle(.secondary)}
            }
            if raw {
                Text(tr("原始参数独立编辑，切回表单时保留原有字段。","Raw arguments are edited separately from form fields."))
                    .font(.caption).foregroundStyle(.secondary)
                TextField(tr("仅填写参数，不含程序名和重定向符","Arguments only, without the executable or redirection"),
                          text:$rawArgs,axis:.vertical).lineLimit(3...10).inputSurface()
            } else {
                if workflow {
                    Text(tr("选择组装清单，或同时提供 GFF 和基因组目录。","Choose a manifest or provide both GFF and genome folders."))
                        .foregroundStyle(.secondary)
                }
                ForEach(fields.indices,id:\.self) { i in row(i) }
            }
            Divider()
            if !workflow {
            Text(tr("标准输出文件（可选）","Standard output file (optional)")).fontWeight(.medium)
            HStack {
                TextField(tr("新文件路径，留空写入日志","New path or leave empty for log"),text:$stdout).inputSurface()
                Button {browsing = -1} label:{Label(tr("父目录","Parent folder"),systemImage:"folder")}
            }
            }
            if stdout.hasSuffix("/") || (!raw && fields.indices.contains(where:{fields[$0].kind == .output && value($0).hasSuffix("/")})) {
                Text(tr("请在父目录后补充输出名称。","Enter a name after the parent folder.")).foregroundStyle(.secondary)
            }
            if checked == signature && !preview.isEmpty {
                Divider()
                Text(tr("命令预览","Command preview")).font(.headline)
                Text(verbatim:preview).font(.system(.body,design:.monospaced))
                    .textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                if !issues.isEmpty {
                    Text(tr("需要处理的问题","Issues to resolve")).fontWeight(.semibold)
                    ForEach(issues.indices,id:\.self) { i in Text(verbatim:issues[i]).textSelection(.enabled) }
                }
            }
            Color.clear.frame(height:1).id("end")
        }.padding(.trailing,12).padding(.bottom,8)
    }

    var body:some View {
        if let index = browsing {
            InlineBrowser(root:s.path,foldersOnly:index < 0 || fields[index].kind == .folder || fields[index].kind == .output,
                          select:{choose($0,index:index)},cancel:{browsing = nil})
        } else {
            VStack(alignment:.leading,spacing:14) {
                HStack {
                    Button(action:cancel) {Label(workflow ? tr("返回工作流","Back to workflows") : tr("返回工具","Back to tool"),systemImage:"chevron.left")}.disabled(waiting)
                    Text(tool.replacingOccurrences(of:"workflow:",with:"/workflow ")).font(.title3.bold())
                    Spacer()
                    Text(s.path).lineLimit(1).truncationMode(.middle).foregroundStyle(.secondary)
                }
                ScrollViewReader { proxy in
                    ScrollView {parameters.disabled(waiting)}
                        .onChange(of:preview) { _, text in
                            if !text.isEmpty {proxy.scrollTo("end",anchor:.bottom)}
                        }
                }
                Divider()
                HStack {
                    Text(tr("加入后需另行确认执行。","Execution requires separate confirmation.")).foregroundStyle(.secondary)
                    Spacer()
                    if waiting {ProgressView().controlSize(.small)}
                    Button(tr("检查并预览","Check and preview")) {request(false)}
                    Button(tr("加入流程","Add to workflow")) {request(true)}
                        .buttonStyle(.borderedProminent)
                        .disabled(checked != signature || preview.isEmpty || !issues.isEmpty)
                }.disabled(waiting || !s.connected || s.busy || !ready)
            }
            .onReceive(s.$toolReport) { report in
                guard waiting, report.str("tool") == tool else {return}
                waiting = false
                if report["appended"] as? Bool == true {cancel();return}
                preview = report.str("command")
                issues = report["issues"] as? [String] ?? []
            }
            .onChange(of:s.failure) {_,failure in if !failure.isEmpty {waiting = false;checked = []}}
            .onChange(of:s.connected) {_,_ in waiting = false;checked = []}
        }
    }
}
