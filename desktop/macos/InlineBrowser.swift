import SwiftUI

struct InlineBrowser:View {
    let root:String
    let foldersOnly:Bool
    let select:(URL)->Void
    let cancel:()->Void
    @State private var address = ""
    @State private var folder = ""
    @State private var query = ""
    @State private var entries = [URL]()
    @State private var hidden = false
    @State private var issue = ""
    @State private var target:URL?
    func navigate(_ location:String) {
        let url = URL(fileURLWithPath:(location as NSString).expandingTildeInPath,relativeTo:URL(fileURLWithPath:folder.isEmpty ? root : folder,isDirectory:true)).standardizedFileURL
        var dir:ObjCBool = false
        guard FileManager.default.fileExists(atPath:url.path,isDirectory:&dir),!foldersOnly || dir.boolValue else {
            issue = tr("路径不可用","Path unavailable");return
        }
        if !dir.boolValue {select(url); return}
        address = url.path
        folder = address
        query = ""
        target = nil
        issue = ""
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text(foldersOnly ? tr("打开工作区","Open workspace") : tr("选择路径","Select path")).font(.headline)
                Spacer()
                Button(tr("取消","Cancel"),action:cancel).keyboardShortcut(.cancelAction)
            }
            HStack {
                Button {navigate((folder as NSString).deletingLastPathComponent)} label:{Image(systemName:"arrow.up")}
                Button {navigate("~")} label:{Image(systemName:"house")}
                TextField(tr("输入路径","Path"),text:$address).inputSurface().onSubmit {navigate(address)}
                Button(tr("前往","Go")) {navigate(address)}
            }
            HStack {
                TextField(tr("筛选","Filter"),text:$query).inputSurface()
                Toggle(tr("隐藏文件","Hidden files"),isOn:$hidden)
            }
            if !issue.isEmpty {Text(issue).foregroundStyle(.primary).bold()}
            ScrollView {
                LazyVStack(spacing:2) {
                    ForEach(entries.filter { query.isEmpty || $0.lastPathComponent.localizedCaseInsensitiveContains(query) },id:\.self) { url in
                        Button {
                            if url.hasDirectoryPath {navigate(url.path)}
                            else {target = url}
                        } label:{
                            Label(url.lastPathComponent,systemImage:url.hasDirectoryPath ? "folder" : "doc").lineLimit(1)
                        }.buttonStyle(RowStyle(selected:target == url))
                    }
                }
            }
            HStack {
                Text(target?.path ?? folder).lineLimit(1).truncationMode(.middle)
                Spacer()
                Button(foldersOnly ? tr("使用此目录","Use folder") : tr("选择","Select")) {
                    if address != folder {navigate(address);return}
                    select(target ?? URL(fileURLWithPath:folder,isDirectory:true))
                }.buttonStyle(.borderedProminent).disabled(folder.isEmpty || !issue.isEmpty)
            }
        }.padding(20)
        .onAppear {navigate(root)}
        .task(id:folder+String(hidden)) {
            guard !folder.isEmpty else {return}
            let loc = URL(fileURLWithPath:folder,isDirectory:true), show = hidden, dirs = foldersOnly
            entries = []
            do {
                let files = try await Task.detached {
                    let items = try FileManager.default.contentsOfDirectory(at:loc,includingPropertiesForKeys:[.isDirectoryKey],options:show ? [] : [.skipsHiddenFiles])
                    return items.filter {!dirs || $0.hasDirectoryPath}.sorted {
                        if $0.hasDirectoryPath != $1.hasDirectoryPath {return $0.hasDirectoryPath}
                        return $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending
                    }
                }.value
                if !Task.isCancelled {entries = files; issue = ""}
            } catch {if !Task.isCancelled {issue = error.localizedDescription}}
        }
    }
}
