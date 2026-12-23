import SwiftUI

struct FolderActions:View {
    @EnvironmentObject private var session:Session
    let url:URL
    var project = false
    var moved:()->Void = {}
    @State private var confirming = false
    private var canonical:URL { url.standardizedFileURL.resolvingSymlinksInPath() }

    var body:some View {
        Group {
            if project {
                Menu {
                    Button(tr("从项目列表移除","Remove from projects")) {session.forgetProject(url.path)}
                    Button(tr("移到废纸篓…","Move to Trash…"),role:.destructive) {confirming = true}
                } label:{Image(systemName:"ellipsis").frame(width:20,height:26)}
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .accessibilityLabel(tr("项目操作","Project actions"))
            } else {
                Button {confirming = true} label:{
                    Image(systemName:"trash").frame(width:26,height:26).contentShape(Rectangle())
                }.buttonStyle(.plain).foregroundStyle(.secondary)
                    .help(tr("移到废纸篓","Move to Trash"))
            }
        }.disabled(session.busy)
        .alert(tr("将文件夹移到废纸篓？","Move folder to Trash?"),isPresented:$confirming) {
            Button(tr("取消","Cancel"),role:.cancel) {}
            Button(tr("移到废纸篓","Move to Trash"),role:.destructive) {
                do {
                    try session.trashDirectory(url)
                    moved()
                } catch {session.failure=error.localizedDescription}
            }
        } message:{
            Text(verbatim:canonical.path+"\n\n"+tr("此文件夹及其中的所有文件都会被移到系统废纸篓。","The folder and all its contents will be moved to the system Trash."))
        }
    }
}

extension Session {
    func forgetProject(_ path:String) {
        let resolved=URL(fileURLWithPath:path).resolvingSymlinksInPath().path
        recent.removeAll {$0 == resolved || $0 == path}
        allChats.removeAll {$0.str("path") == resolved || $0.str("path") == path}
        UserDefaults.standard.set(recent,forKey:"folders")
        if self.path == resolved {
            if let next=recent.first(where:{FileManager.default.isReadableFile(atPath:$0)}) {
                resumeWorkspace(next)
            } else {
                panel = .folder
            }
        }
    }
    func trashDirectory(_ url:URL) throws {
        let fm=FileManager.default
        let values=try url.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey,.isPackageKey,.isVolumeKey])
        let path=url.standardizedFileURL.resolvingSymlinksInPath().path
        let home=fm.homeDirectoryForCurrentUser.resolvingSymlinksInPath().path
        let current=URL(fileURLWithPath:self.path).resolvingSymlinksInPath().path
        guard !busy, values.isDirectory == true, values.isSymbolicLink != true, values.isVolume != true,
              values.isPackage != true, path != home, !home.hasPrefix(path+"/"),
              path != "/", !["/Applications","/Users","/Library","/System","/Volumes",home+"/Library"].contains(path)
        else {throw CocoaError(.fileWriteNoPermission)}
        if path == current || current.hasPrefix(path+"/") {
            throw NSError(domain:"oggi",code:1,userInfo:[NSLocalizedDescriptionKey:tr("请先切换到其他工作区，再将当前项目移到废纸篓。","Switch to another workspace before moving the current project to Trash.")])
        }
        try fm.trashItem(at:url,resultingItemURL:nil)
        for entry in recent where entry==path || entry.hasPrefix(path+"/") {forgetProject(entry)}
    }
}
