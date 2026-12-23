import SwiftUI
import ImageIO

private struct FileEntry: Identifiable {
    let url: URL
    let folder: Bool
    var id: URL { url }
}

struct FilesPanel: View {
    let root: String
    let insert: (String) -> Void
    @State private var directory: URL?
    @State private var entries = [FileEntry]()
    @State private var selected: URL?
    @State private var hidden = false
    @State private var query = ""
    @State private var failure = ""
    @State private var revision = 0
    private var home: URL { URL(fileURLWithPath:root,isDirectory:true).standardizedFileURL }
    private var current: URL { directory ?? home }

    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            HStack {
                Button { navigate(current.deletingLastPathComponent()) } label:{ Image(systemName:"arrow.up") }
                    .disabled(current.path == home.path).help(tr("上一级","Parent directory"))
                Text(current.lastPathComponent).font(.headline).lineLimit(1).help(current.path)
                Spacer()
                Button { revision += 1 } label:{ Image(systemName:"arrow.clockwise") }.help(tr("刷新","Refresh"))
                Button { hidden.toggle() } label:{ Image(systemName:hidden ? "eye.fill" : "eye.slash") }.help(tr("隐藏文件","Hidden files"))
                Button { insert(current.path) } label:{ Image(systemName:"folder.badge.plus") }.help(tr("插入目录路径","Insert folder path"))
            }
            TextField(tr("筛选当前目录","Filter this folder"),text:$query).inputSurface()
            if !failure.isEmpty { Text(failure).foregroundStyle(.primary).bold().textSelection(.enabled) }
            ScrollView {
                LazyVStack(spacing:2) {
                    ForEach(entries.filter { query.isEmpty || $0.url.lastPathComponent.localizedCaseInsensitiveContains(query) }) { entry in
                        HStack(spacing:6) {
                            fileRow(entry)
                            if entry.folder {FolderActions(url:entry.url,moved:{revision += 1})}
                        }
                    }
                }
            }
            if let selected {
                Divider()
                Text(selected.lastPathComponent).lineLimit(2).truncationMode(.middle).textSelection(.enabled)
                LocalFilePreview(url:selected).id(selected).frame(maxHeight:220)
                HStack {
                    Button(tr("复制路径","Copy path")) {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(selected.path,forType:.string)
                    }
                    Button(tr("插入路径","Insert path")) { insert(selected.path) }
                    Spacer()
                    Button { self.selected = nil } label:{ Image(systemName:"xmark") }
                }.buttonStyle(.bordered)
            }
        }.buttonStyle(.plain)
        .task(id:"\(current.path):\(hidden):\(revision)") {
            let path = current, all = hidden
            failure = ""
            entries = []
            do {
                let rows = try await Task.detached(priority:.userInitiated) {
                    let keys: Set<URLResourceKey> = [.isDirectoryKey,.isSymbolicLinkKey,.isPackageKey]
                    let urls = try FileManager.default.contentsOfDirectory(at:path,includingPropertiesForKeys:Array(keys),options:all ? [] : [.skipsHiddenFiles])
                    let rows: [FileEntry] = try urls.map { url -> FileEntry in
                        let r = try url.resourceValues(forKeys:keys)
                        let folder = (r.isDirectory ?? false) && !(r.isSymbolicLink ?? false) && !(r.isPackage ?? false)
                        return FileEntry(url:url,folder:folder)
                    }
                    return rows.sorted {
                        $0.folder != $1.folder ? $0.folder : $0.url.lastPathComponent.localizedStandardCompare($1.url.lastPathComponent) == .orderedAscending
                    }
                }.value
                guard !Task.isCancelled else { return }
                entries = rows
                if !rows.contains(where:{ $0.url == selected }) { selected = nil }
            } catch { if !Task.isCancelled { failure = error.localizedDescription } }
        }
    }

    private func navigate(_ url: URL) {
        query = ""
        directory = url
        selected = nil
    }

    private func fileRow(_ item: FileEntry) -> some View {
        Button {
            if item.folder { navigate(item.url) }
            else { selected = item.url }
        } label:{
            HStack {
                Image(systemName:item.folder ? "folder.fill" : "doc").foregroundStyle(item.folder ? Color.primary : Color.secondary).frame(width:18)
                Text(item.url.lastPathComponent).lineLimit(1).truncationMode(.middle)
                Spacer()
                if item.folder { Image(systemName:"chevron.right").font(.caption2).foregroundStyle(.secondary) }
            }.padding(6).contentShape(Rectangle())
                .background(Color.primary.opacity(selected == item.url ? 0.13 : 0),in:RoundedRectangle(cornerRadius:6))
        }.help(item.url.path).onDrag { NSItemProvider(object:item.url as NSURL) }
    }
}

private struct LocalFilePreview: View {
    let url: URL
    @State private var text = "…"
    @State private var image: CGImage?

    var body: some View {
        Group {
            if let image {
                Image(decorative:image,scale:1).resizable().scaledToFit()
            } else {
                ScrollView([.vertical,.horizontal]) {
                    Text(verbatim:text).font(.system(.caption,design:.monospaced)).textSelection(.enabled).fixedSize()
                }
            }
        }.task(id:url) {
            let file = url
            let result = await Task.detached { () -> (String,CGImage?) in
                do {
                    let meta = try file.resourceValues(forKeys:[.isRegularFileKey,.contentTypeKey])
                    guard meta.isRegularFile == true else { return (tr("仅预览普通文件","Regular files only"),nil) }
                    if meta.contentType?.conforms(to:.image) == true,
                       let src = CGImageSourceCreateWithURL(file as CFURL,nil),
                       let thumb = CGImageSourceCreateThumbnailAtIndex(src,0,[kCGImageSourceCreateThumbnailFromImageAlways:true,kCGImageSourceThumbnailMaxPixelSize:900,kCGImageSourceCreateThumbnailWithTransform:true] as CFDictionary) {
                        return ("",thumb)
                    }
                    let handle = try FileHandle(forReadingFrom:file)
                    defer { try? handle.close() }
                    let bytes = try handle.read(upToCount:65537) ?? Data()
                    if bytes.contains(0) { return (tr("二进制文件","Binary file"),nil) }
                    return (String(decoding:bytes.prefix(65536),as:UTF8.self) + (bytes.count > 65536 ? "\n[…]" : ""),nil)
                } catch { return (error.localizedDescription,nil) }
            }.value
            if !Task.isCancelled { text = result.0; image = result.1 }
        }
    }
}

private struct Change: Identifiable {
    let path: String
    let code: String
    let staged: Bool
    var id: String { (staged ? "index/" : "work/") + path }
}

private struct RepoState {
    var folder = ""
    var branch = ""
    var branches = [String]()
    var worktrees = [String]()
    var changes = [Change]()
    var unborn = false
    var conflicted = false
    var snapshot = ""

    static func read(_ path: String) throws -> RepoState {
        var s = RepoState()
        s.folder = String(try gitOutput(path,["rev-parse","--show-toplevel"]).dropLast())
        let call = { (args:[String]) in try gitOutput(s.folder,args) }
        s.branches = try call(["branch","--format=%(refname:short)"]).split(separator:"\n").map(String.init)
        s.worktrees = try call(["worktree","list","--porcelain","-z"]).split(separator:"\0")
            .filter { $0.hasPrefix("worktree ") }.map { String($0.dropFirst(9)) }
        // Disable rename grouping, so a path action always applies to exactly one file.
        let status = try call(["status","--porcelain=v1","--no-renames","--branch","-z","-uall"])
        for row in status.split(separator:"\0") {
            let path = String(row.dropFirst(3))
            if row.hasPrefix("## ") {
                s.branch = path
                s.unborn = path.hasPrefix("No commits yet on ")
                continue
            }
            let xy = String(row.prefix(2))
            if ["DD","AU","UD","UA","DU","AA","UU"].contains(xy) {
                s.conflicted = true
                s.changes.append(Change(path:path,code:xy,staged:false))
                continue
            }
            if let x = xy.first, x != " ", x != "?" { s.changes.append(Change(path:path,code:String(x),staged:true)) }
            if let y = xy.last, y != " " { s.changes.append(Change(path:path,code:String(y),staged:false)) }
        }
        s.snapshot = try call(["ls-files","--stage","-z"])
        return s
    }
}

private struct GitError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

// Use argv, not a shell. Keep failures and binary/oversize output out of the path parser.
private func gitOutput(_ folder: String,_ args: [String],diff: Bool = false) throws -> String {
    let git = Process()
    git.executableURL = URL(fileURLWithPath:"/usr/bin/git")
    git.currentDirectoryURL = URL(fileURLWithPath:folder,isDirectory:true)
    git.arguments = ["--no-pager","--literal-pathspecs","--no-optional-locks"] + args
    var env = ProcessInfo.processInfo.environment.filter { !$0.key.hasPrefix("GIT_") }
    env["LC_ALL"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_EDITOR"] = "false"
    git.environment = env
    git.standardInput = FileHandle.nullDevice
    let out = Pipe(), err = Pipe()
    git.standardOutput = out
    git.standardError = err
    try git.run()
    let group = DispatchGroup()
    group.enter()
    let errors = ErrorBuffer()
    DispatchQueue.global().async {
        defer { group.leave() }
        errors.data = err.fileHandleForReading.readDataToEndOfFile()
    }
    let limit = diff ? 131072 : 32*1024*1024
    var bytes = Data()
    while true {
        let part = out.fileHandleForReading.availableData
        if part.isEmpty { break }
        if bytes.count <= limit { bytes.append(part.prefix(limit+1-bytes.count)) }
    }
    git.waitUntilExit()
    group.wait()
    guard git.terminationStatus == 0 else {
        let error = errors.data.isEmpty ? bytes : errors.data
        throw GitError(message:String(decoding:error.prefix(2048),as:UTF8.self))
    }
    if diff { return String(decoding:bytes.prefix(limit),as:UTF8.self) + (bytes.count > limit ? "\n[…]" : "") }
    guard bytes.count <= limit, let text = String(data:bytes,encoding:.utf8) else {
        throw GitError(message:"Git output exceeds 32 MiB or contains unsupported filenames.")
    }
    return text
}
private final class ErrorBuffer: @unchecked Sendable { var data = Data() }

private enum GitAction: Identifiable {
    case branch(String,Bool), commit(String), tree(String)
    var id: String { String(describing:self) }
    var args: [String] {
        switch self {
        case let .branch(name,new): return new ? ["switch","-c",name] : ["switch","--",name]
        case let .commit(message): return ["commit","-m",message]
        case let .tree(path): return ["worktree","add","--detach","--",path,"HEAD"]
        }
    }
}

struct GitPanel: View {
    @EnvironmentObject var session: Session
    @State private var destination = ""
    @State private var expanded = ""
    let root: String
    @State private var repo = RepoState()
    @State private var busy = false
    @State private var issue = ""
    @State private var selected: Change?
    @State private var diff = ""
    @State private var message = ""
    @State private var name = ""
    @State private var action: GitAction?
    private var staged: [Change] { repo.changes.filter(\.staged) }
    private var dirty: [Change] { repo.changes.filter { !$0.staged } }

    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            HStack {
                Image(systemName:"arrow.triangle.branch")
                Text(repo.branch.isEmpty ? "Git" : repo.branch).font(.headline).lineLimit(1).help(repo.branch)
                Spacer()
                if !repo.folder.isEmpty {
                    Button(tr("审查改动","Review changes")) { if let first = (staged+dirty).first {show(first)} }.buttonStyle(.bordered).disabled(repo.changes.isEmpty)
                }
                if busy { ProgressView().controlSize(.small) }
                Button { refresh() } label:{ Image(systemName:"arrow.clockwise") }.help(tr("刷新","Refresh"))
            }
            if !issue.isEmpty {
                ScrollView { Text(issue).foregroundStyle(.primary).bold().textSelection(.enabled).font(.callout) }.frame(maxHeight:86)
            }
            if !repo.folder.isEmpty {
                controls
                Divider()
                ScrollView {
                    LazyVStack(alignment:.leading,spacing:4) {
                        if repo.changes.isEmpty { Text(tr("工作区干净","Working tree clean")).foregroundStyle(.secondary) }
                        changeList(tr("已暂存","Staged"),staged)
                        changeList(tr("未暂存","Changes"),dirty)
                    }
                }
                if let selected {
                    Divider()
                    Text(selected.path).font(.caption).lineLimit(1).truncationMode(.middle).help(selected.path)
                    ScrollView([.horizontal,.vertical]) {
                        Text(diff).font(.system(.caption,design:.monospaced)).textSelection(.enabled).fixedSize()
                    }.frame(maxWidth:.infinity,maxHeight:190,alignment:.topLeading)
                }
                Divider()
                if repo.conflicted { Text(tr("请先解决冲突","Resolve conflicts first")).foregroundStyle(.primary).bold() }
                TextField(tr("提交说明","Commit message"),text:$message,axis:.vertical).lineLimit(1...4).inputSurface()
                Button(tr("提交已暂存文件","Commit staged files")+" (\(staged.count))") { action = .commit(message) }
                    .buttonStyle(.borderedProminent)
                    .disabled(repo.conflicted || staged.isEmpty || message.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
        }.buttonStyle(.plain).disabled(busy)
        .onAppear {
            if let values = session.gitDrafts[root] {(message,name,destination) = values}
            refresh()
        }
        .onDisappear {session.gitDrafts[root] = (message,name,destination)}
    }

    private var controls: some View {
        VStack(alignment:.leading,spacing:7) {
            Text(repo.folder).font(.caption).lineLimit(1).truncationMode(.middle).foregroundStyle(.secondary).help(repo.folder)
            if let item = action {
                Text("git "+item.args.joined(separator:" ")).font(.system(.caption,design:.monospaced)).lineLimit(5)
                HStack {
                    Button(tr("取消","Cancel")) { action = nil }
                    Button(tr("确认","Confirm")) { action = nil; expanded = ""; refresh(item.args) }
                }.buttonStyle(.bordered)
            }
            HStack {
                Button(tr("分支","Branches")) { expanded = expanded == "branch" ? "" : "branch" }
                Button("Worktree") { expanded = expanded == "tree" ? "" : "tree" }
            }.buttonStyle(.bordered)
            if expanded == "branch" {
                ScrollView {
                    VStack(alignment:.leading,spacing:6) {
                        ForEach(repo.branches,id:\.self) { b in Button(b) { action = .branch(b,false) } }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }.frame(maxHeight:85).disabled(!repo.changes.isEmpty)
                if !repo.changes.isEmpty { Text(tr("提交修改后可切换分支","Commit changes before switching")).font(.caption) }
            } else if expanded == "tree" {
                ScrollView {
                    VStack(alignment:.leading,spacing:6) {
                        ForEach(repo.worktrees,id:\.self) { path in Button(path) { session.change(path) }.lineLimit(1).truncationMode(.middle).help(path) }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }.frame(maxHeight:85)
                TextField(tr("新工作树的绝对路径","New worktree absolute path"),text:$destination).inputSurface()
                Button(tr("新建独立工作树","New detached worktree")) {
                    let path = (destination as NSString).expandingTildeInPath
                    guard path.hasPrefix("/"), !FileManager.default.fileExists(atPath:path) else {
                        issue = tr("请输入不存在的绝对路径","Choose a new absolute path"); return
                    }
                    action = .tree(path)
                }.disabled(repo.unborn || destination.isEmpty)
            }
            HStack {
                TextField(tr("新分支","New branch"),text:$name).inputSurface()
                Button(tr("创建并切换","Create & switch")) { action = .branch(name,true) }
                    .disabled(name.isEmpty || name.hasPrefix("-") || repo.conflicted)
            }
        }
    }

    @ViewBuilder private func changeList(_ title:String,_ changes:[Change]) -> some View {
        if !changes.isEmpty {
            Text(title+" · \(changes.count)").font(.caption).foregroundStyle(.secondary).padding(.top,4)
            ForEach(changes) { change in
                HStack {
                    Button { show(change) } label:{
                        HStack {
                            Text(change.code).font(.system(.caption,design:.monospaced)).foregroundStyle(Color.primary)
                            Text(change.path).lineLimit(1).truncationMode(.middle)
                            Spacer()
                        }.contentShape(Rectangle())
                    }.help(change.path)
                    Button {
                        let cmd = change.staged ? (repo.unborn ? ["rm","--cached"] : ["restore","--staged"]) : ["add"]
                        refresh(cmd + ["--",change.path])
                    } label:{ Image(systemName:change.staged ? "minus.circle" : "plus.circle") }
                        .help(change.staged ? tr("取消暂存","Unstage") : tr("暂存","Stage")).disabled(repo.conflicted)
                }.padding(5).background(Color.primary.opacity(selected?.id == change.id ? 0.14 : 0),in:RoundedRectangle(cornerRadius:6))
            }
        }
    }

    private func show(_ item: Change) {
        selected = item
        let path = repo.folder
        if item.code == "?" { diff = tr("未跟踪文件，可在文件面板预览。","Untracked file. Preview it in Files."); return }
        diff = "…"
        Task {
            let args = ["diff","--no-color","--no-ext-diff","--no-textconv"] + (item.staged ? ["--cached"] : []) + ["--",item.path]
            let result = await Task.detached { () -> String in
                do { return try gitOutput(path,args,diff:true) } catch { return error.localizedDescription }
            }.value
            if selected?.id == item.id { diff = result }
        }
    }

    private func refresh(_ args:[String] = []) {
        guard !busy else { return }
        action = nil
        busy = true
        selected = nil
        issue = ""
        let before = repo, path = root
        let stale = tr("Git 状态已变化，请刷新后重试。","Git state changed. Refresh and retry.")
        Task {
            defer { busy = false }
            do {
                let next = try await Task.detached(priority:.userInitiated) {
                    if !args.isEmpty {
                        let fresh = try RepoState.read(path)
                        guard fresh.folder == before.folder, fresh.branch == before.branch,
                              fresh.snapshot == before.snapshot else { throw GitError(message:stale) }
                        _ = try gitOutput(fresh.folder,args)
                    }
                    return try RepoState.read(path)
                }.value
                repo = next
                if args.first == "commit" { message = "" }
                if args.first == "switch" { name = "" }
            } catch { issue = error.localizedDescription; repo = RepoState() }
        }
    }
}
