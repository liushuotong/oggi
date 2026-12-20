import SwiftUI

struct InstructionEditor:View {
    @EnvironmentObject var s:Session
    @State private var selection = ""
    @State private var text = ""
    @State private var original:Data?
    @State private var status = ""
    @State private var editable = false
    @State private var dirty = false
    @State private var pending = ""
    private var info:JSON {s.instructions}
    private var files:[String] {
        var paths = info.rows("files").map {$0.str("path")}
        for key in ["project","global"] {
            let path = info.str(key)
            if !path.isEmpty && !paths.contains(path) {paths.append(path)}
        }
        return paths
    }
    private func display(_ path:String) {
        let url = URL(fileURLWithPath:path)
        selection = path
        pending = ""
        status = ""
        editable = false
        original = nil
        text = ""
        dirty = false
        do {
            if FileManager.default.fileExists(atPath:path) {
                let data = try read(url)
                guard let content = String(data:data,encoding:.utf8) else {throw CocoaError(.fileReadInapplicableStringEncoding)}
                original = data
                text = content
            }
            editable = path == info.str("project") || path == info.str("global")
            if editable, let draft = s.instructionDrafts[path] {
                original = draft.original
                text = draft.text
                dirty = true
                status = tr("未保存的草稿","Unsaved draft")
            }
            if !editable {status = tr("继承的指令，只读","Inherited instructions, read only")}
        } catch {status = error.localizedDescription}
    }
    private func read(_ url:URL) throws -> Data {
        let values = try url.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.fileSizeKey])
        guard values.isRegularFile == true, values.isSymbolicLink != true, (values.fileSize ?? 0) <= 1024*1024 else {
            throw CocoaError(.fileReadUnsupportedScheme)
        }
        return try Data(contentsOf:url)
    }
    private func save() {
        guard editable, !selection.isEmpty else {return}
        let url = URL(fileURLWithPath:selection)
        do {
            if let original {
                guard try read(url) == original else {
                    status = tr("文件已被其他程序修改，请重新载入。","File changed on disk. Reload before saving.")
                    return
                }
            }
            try FileManager.default.createDirectory(at:url.deletingLastPathComponent(),withIntermediateDirectories:true)
            let data = Data(text.utf8)
            try data.write(to:url,options:original == nil ? .withoutOverwriting : .atomic)
            original = data
            s.instructionDrafts.removeValue(forKey:selection)
            dirty = false
            status = tr("已保存，下轮对话生效。","Saved for the next turn.")
            s.send("list_instructions")
        } catch {status = error.localizedDescription}
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("AGENTS.md").font(.title2.bold())
                Spacer()
                Button(tr("重新载入","Reload")) {
                    if dirty {pending = selection} else {display(selection);s.send("list_instructions")}
                }.disabled(selection.isEmpty)
                Button(tr("保存","Save"),action:save).disabled(!editable || !dirty).keyboardShortcut("s",modifiers:[.command,.shift])
            }
            Text(tr("生效的指令随请求发送给当前模型。同一目录优先使用 AGENTS.override.md，子目录指令优先。请勿写入密钥。","Active instructions are sent to the selected model. AGENTS.override.md takes precedence in each folder. More specific directories take priority. Keep secrets out."))
                .font(.callout).foregroundStyle(.secondary)
            if !info.str("error").isEmpty {Text(info.str("error"))}
            ScrollView {
                VStack(alignment:.leading,spacing:2) {
                    ForEach(files,id:\.self) { path in
                        let file = info.rows("files").first { $0.str("path") == path }
                        Button {
                            if selection != path {
                                if dirty {pending = path} else {display(path)}
                            }
                        } label:{
                            HStack {
                                Image(systemName:file == nil ? "circle" : file?["blocked"] as? Bool == true ? "exclamationmark.circle" : "checkmark.circle.fill")
                                Text(path == info.str("global") ? tr("全局","Global") : tr("项目","Project")).fontWeight(.medium)
                                Text(path).truncationMode(.middle).lineLimit(1).foregroundStyle(.secondary)
                                if file?["blocked"] as? Bool == true {Text(tr("疑似凭据，已跳过","Possible secret, skipped"))}
                                if file?["truncated"] as? Bool == true {Text(tr("已截断","Truncated"))}
                            }
                        }.buttonStyle(RowStyle(selected:selection == path)).help(path)
                    }
                }
            }.frame(height:min(140,CGFloat(files.count)*38))
            if !pending.isEmpty {
                HStack {
                    Text(tr("放弃未保存的编辑？","Discard unsaved edits?"))
                    Button(tr("取消","Cancel")) {pending = ""}
                    Button(tr("放弃","Discard")) {s.instructionDrafts.removeValue(forKey:selection); display(pending)}
                }
            }
            if !selection.isEmpty {
                Text(selection).font(.caption.monospaced()).textSelection(.enabled)
                TextEditor(text:Binding(get:{text},set:{text = $0; dirty = true; status = ""}))
                    .font(.system(size:14,design:.monospaced)).disabled(!editable).scrollContentBackground(.hidden).inputSurface()
                HStack {
                    Text(status).font(.callout).textSelection(.enabled)
                    Spacer()
                    if selection == info.str("global") && text.isEmpty && editable && FileManager.default.fileExists(atPath:info.str("codex")) {
                        Button(tr("从 Codex 导入到草稿","Import Codex instructions as draft")) {
                            do {
                                let data = try read(URL(fileURLWithPath:info.str("codex")))
                                text = String(decoding:data,as:UTF8.self)
                                dirty = true
                                status = tr("请检查内容后保存。","Review before saving.")
                            } catch {status = error.localizedDescription}
                        }
                    }
                }
            }
        }.padding(22).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .onAppear {s.send("list_instructions")}
        .onDisappear {
            if dirty && editable {s.instructionDrafts[selection] = (text,original)}
        }
        .onChange(of:info.str("project"),initial:true) { _,path in
            if !path.isEmpty {
                let preferred = files.first(where:{s.instructionDrafts[$0] != nil}) ?? path
                display(preferred)
            }
        }
    }
}
