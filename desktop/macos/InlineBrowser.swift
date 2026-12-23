import SwiftUI

struct InlineBrowser:View {
    let root:String
    let foldersOnly:Bool
    var workspacePicker = false
    let select:(URL)->Void
    let cancel:()->Void
    @State private var address = ""
    @State private var folder = ""
    @State private var query = ""
    @State private var entries = [URL]()
    @State private var hidden = false
    @State private var issue = ""
    @State private var target:URL?
    @State private var creating = false
    @State private var newName = ""
    @State private var createError = ""
    @FocusState private var naming:Bool

    private func editFolder(_ active:Bool) {
        creating = active
        newName = ""
        createError = ""
        naming = active
    }

    private func createFolder() {
        guard creating, !folder.isEmpty else {return}
        let name = newName.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !name.isEmpty, name != ".", name != "..", !name.contains("/"),
              !name.contains(":"), !name.contains("\0") else {
            createError = tr("请输入单个文件夹名称，不含 / 或 :","Enter one folder name without / or :")
            return
        }
        let child = URL(fileURLWithPath:folder,isDirectory:true).appendingPathComponent(name,isDirectory:true)
        do {
            try FileManager.default.createDirectory(at:child,withIntermediateDirectories:false)
            editFolder(false)
            navigate(child.path)
        } catch CocoaError.fileWriteFileExists {
            createError = tr("该名称已被占用，请换一个名称。","That name is already in use. Choose another.")
            naming = true
        } catch {
            createError = error.localizedDescription
            naming = true
        }
    }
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
                Text(workspacePicker ? tr("打开工作区","Open workspace") : tr("选择路径","Select path")).font(.headline)
                Spacer()
                if foldersOnly && !creating {
                    Button { editFolder(true) } label: {
                        Label(tr("新建文件夹","New folder"),systemImage:"folder.badge.plus")
                    }.keyboardShortcut("n",modifiers:[.command,.shift])
                        .disabled(folder.isEmpty || address != folder)
                }
                Button(tr("取消","Cancel")) {
                    if creating { editFolder(false) } else { cancel() }
                }.keyboardShortcut(.cancelAction)
            }
            HStack {
                Button {navigate((folder as NSString).deletingLastPathComponent)} label:{Image(systemName:"arrow.up")}
                Button {navigate("~")} label:{Image(systemName:"house")}
                TextField(tr("输入路径","Path"),text:$address).inputSurface().onSubmit {navigate(address)}
                Button(tr("前往","Go")) {navigate(address)}
            }.disabled(creating)
            if creating {
                HStack {
                    TextField(tr("文件夹名称","Folder name"),text:$newName)
                        .textFieldStyle(.roundedBorder).controlSize(.large).focused($naming)
                        .onSubmit {createFolder()}
                        .onAppear {DispatchQueue.main.async {naming = true}}
                        .onChange(of:newName) { _,_ in createError = "" }
                    Button(tr("创建","Create"),action:createFolder)
                        .buttonStyle(.borderedProminent)
                        .disabled(newName.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                }

            } else {
                HStack {
                TextField(tr("筛选","Filter"),text:$query).inputSurface()
                Toggle(tr("隐藏文件","Hidden files"),isOn:$hidden)
            } }

            ScrollView {
                LazyVStack(spacing:2) {
                    ForEach(entries.filter { query.isEmpty || $0.lastPathComponent.localizedCaseInsensitiveContains(query) },id:\.self) { url in
                        HStack(spacing:6) {
                        Button {
                            if url.hasDirectoryPath {navigate(url.path)}
                            else {target = url}
                        } label:{
                            Label(url.lastPathComponent,systemImage:url.hasDirectoryPath ? "folder" : "doc").lineLimit(1)
                        }.buttonStyle(RowStyle(selected:target == url))
                        if foldersOnly && url.hasDirectoryPath {
                            FolderActions(url:url,moved:{entries.removeAll {$0==url}})
                        }
                        }
                    }
                }
            }.disabled(creating)
            HStack {
                Text(target?.path ?? folder).lineLimit(1).truncationMode(.middle)
                Spacer()
                Button(foldersOnly ? tr("使用此目录","Use folder") : tr("选择","Select")) {
                    if address != folder {navigate(address);return}
                    select(target ?? URL(fileURLWithPath:folder,isDirectory:true))
                }.buttonStyle(.borderedProminent).disabled(creating || folder.isEmpty || !issue.isEmpty)
            }
        }.padding(20)
        .alert(creating ? tr("未能新建文件夹","Could not create folder") : tr("无法打开目录","Cannot open folder"),isPresented:Binding(get:{!createError.isEmpty || !issue.isEmpty},set:{ if !$0 {createError = ""; issue = ""} })) {
            Button(tr("返回","Back"),role:.cancel) { if creating {naming = true} }
        } message:{Text(verbatim:creating ? createError : issue)}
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
