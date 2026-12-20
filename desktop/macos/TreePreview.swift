import SwiftUI

private struct TreeShape: Decodable {
    struct Node: Decodable {
        let parent: Int
        let depth: CGFloat
        let distance: CGFloat
        let row: CGFloat
        let label: String
    }
    let nodes: [Node]
    let tips: Int
    let scaled: Bool
    let width: CGFloat
    let height: CGFloat
}

private struct TreeProblem: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

// Use the same Bio.Phylo Newick reader as oggi. A topology-only preview also
// accepts trees without edge lengths. No rerooting or support inference.
private enum TreeReader {
    private static let script = """
    import io, json, math, os, resource, stat, sys
    resource.setrlimit(resource.RLIMIT_CPU, (10, 11))
    from Bio import Phylo
    with open(sys.argv[1], 'rb') as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            sys.exit(2)
        raw = f.read(1048577)
    if len(raw)>1048576:
        sys.exit(3)
    text = raw.decode('utf-8-sig').strip()
    if not text.startswith(('(', '[')):
        sys.exit(2)
    tree = Phylo.read(io.StringIO(text), 'newick')
    pending = [(tree.root, -1)]
    nodes, children = [], []
    tips, scaled = 0, True
    while pending:
        node, parent = pending.pop()
        i = len(nodes)
        if i >= 1200:
            sys.exit(3)
        children.append([])
        depth, distance = 0, 0
        if parent >= 0:
            children[parent].append(i)
            depth = nodes[parent]['depth'] + 1
            edge = node.branch_length
            if edge is None or edge < 0 or not math.isfinite(edge):
                scaled = False
                edge = 0
            distance = nodes[parent]['distance'] + edge
            if not math.isfinite(distance):
                scaled = False
                distance = 0
        label = ''
        if not node.clades:
            if not node.name:
                sys.exit(2)
            label = node.name
            if len(label) > 256 or tips >= 500:
                sys.exit(3)
            tips += 1
        nodes.append(dict(parent=parent, depth=depth, distance=distance, row=tips-1, label=label))
        pending.extend((c,i) for c in reversed(node.clades))
    if tips < 2:
        sys.exit(2)
    for i in reversed(range(len(nodes))):
        if children[i]:
            nodes[i]['row'] = (nodes[children[i][0]]['row'] + nodes[children[i][-1]]['row'])/2
    width = max(n['depth'] for n in nodes)
    height = max(n['distance'] for n in nodes)
    print(json.dumps(dict(nodes=nodes,tips=tips,scaled=scaled and height>0,width=width,height=height)))
    """

    static func read(_ url: URL, resources: URL) throws -> TreeShape {
        struct Config: Decodable { let python: String }
        let config = try JSONDecoder().decode(Config.self,from:Data(contentsOf:resources.appendingPathComponent("config.json")))
        let attrs = try url.resourceValues(forKeys:[.isRegularFileKey])
        guard attrs.isRegularFile == true else { throw TreeProblem(message:tr("请选择普通文件","Select a regular file")) }
        let task = Process(), out = Pipe()
        task.executableURL = URL(fileURLWithPath:config.python)
        task.arguments = ["-I","-B","-c",script,url.path]
        task.standardInput = FileHandle.nullDevice
        task.standardOutput = out
        task.standardError = FileHandle.nullDevice
        try task.run()
        let data = out.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        if task.terminationStatus == 3 {
            throw TreeProblem(message:tr("预览上限为 1 MiB、500 个叶节点、1200 个节点，每个名称最多 256 个字符。","Limit: 1 MiB, 500 tips, 1,200 nodes and 256 characters per name."))
        }
        guard task.terminationStatus == 0 else {
            throw TreeProblem(message:tr("无法读取。请选择含至少两个命名叶节点的单棵 Newick 树，并检查 Biopython 环境。","Cannot read tree. Select one Newick tree with at least two named tips and check Biopython."))
        }
        return try JSONDecoder().decode(TreeShape.self,from:data)
    }
}

struct TreePreview: View {
    let root: String
    @State private var browsing = false
    @State private var tree: TreeShape?
    @State private var file: URL?
    @State private var loading = false
    @State private var error = ""
    @State private var scaled = false
    @State private var zoom = 1.0
    @State private var search = ""

    var body: some View {
        if browsing {
            InlineBrowser(root:root,foldersOnly:false,select:{ url in browsing = false; open(url) },cancel:{ browsing = false })
        } else { viewer }
    }

    private var viewer: some View {
        VStack(alignment:.leading,spacing:10) {
            HStack {
                Button(tr("打开树文件…","Open tree…"),action:{ browsing = true }).buttonStyle(.bordered).disabled(loading)
                if loading { ProgressView().controlSize(.small) }
                Spacer()
                if let tree { Text("\(tree.tips) " + tr("个叶节点","tips")).foregroundStyle(.secondary) }
            }
            if let file {
                Text(file.lastPathComponent).lineLimit(1).truncationMode(.middle).help(file.path)
            }
            if !error.isEmpty { Text(error).foregroundStyle(.primary).bold().textSelection(.enabled) }
            if let tree {
                TextField(tr("高亮叶节点","Highlight tips"),text:$search).inputSurface()
                HStack {
                    Toggle(tr("按枝长","Lengths"),isOn:$scaled).disabled(!tree.scaled)
                    Slider(value:$zoom,in:0.5...4).help(tr("横向缩放","Horizontal zoom"))
                }
                if !scaled { Text(tr("仅显示拓扑结构","Topology only")).font(.caption).foregroundStyle(.secondary) }
                GeometryReader { geo in
                    let span = max(145,geo.size.width * 0.55) * zoom
                    let names = tree.nodes.map { ($0.label as NSString).size(withAttributes:[.font:NSFont.systemFont(ofSize:12)]).width }.max() ?? 0
                    ScrollView([.horizontal,.vertical]) {
                        plot(tree,span:span).frame(width:span+names+38,height:CGFloat(tree.tips)*21+16)
                    }.id(file)
                }
            } else {
                Spacer()
                VStack(spacing:10) {
                    Image(systemName:"arrow.triangle.branch").font(.largeTitle)
                    Text("Newick · .nwk · .treefile")
                    Text(tr("在本机预览系统发育树","Preview a local phylogenetic tree"))
                }.frame(maxWidth:.infinity).foregroundStyle(.secondary)
                Spacer()
            }
        }
    }

    private func plot(_ tree: TreeShape,span: CGFloat) -> some View {
        Canvas { context,_ in
            var edges = Path()
            let points = tree.nodes.map { node in
                CGPoint(x:10 + span * (scaled ? node.distance/tree.height : node.depth/tree.width),y:18+node.row*21)
            }
            for (i,node) in tree.nodes.enumerated() {
                let point = points[i]
                if node.parent >= 0 {
                    let parent = points[node.parent]
                    edges.move(to:parent)
                    edges.addLine(to:CGPoint(x:parent.x,y:point.y))
                    edges.addLine(to:point)
                }
                if !node.label.isEmpty {
                    let hit = !search.isEmpty && node.label.localizedCaseInsensitiveContains(search)
                    let label = Text(verbatim:node.label).font(.system(size:12,weight:hit ? .bold : .regular)).foregroundColor(hit ? .primary : .secondary)
                    context.draw(label,at:CGPoint(x:point.x+6,y:point.y),anchor:.leading)
                }
            }
            context.stroke(edges,with:.color(.secondary),lineWidth:1.2)
        }
    }

    private func open(_ url: URL) {
        guard let resources = Bundle.main.resourceURL else { return }
        loading = true
        error = ""
        file = url
        tree = nil
        search = ""
        zoom = 1
        Task {
            defer { loading = false }
            do {
                let next = try await Task.detached { try TreeReader.read(url,resources:resources) }.value
                scaled = next.scaled
                tree = next
            } catch { self.error = error.localizedDescription }
        }
    }
}
