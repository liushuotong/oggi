import SwiftUI

private struct ChatItem:Identifiable {
    let row:JSON
    let path:String
    let key:String
    let area:String
    let title:String
    let time:String
    let completed:Bool
    var id:String { area + "\u{0}" + path + "\u{0}" + key }
    var project:String {
        let name=URL(fileURLWithPath:path).lastPathComponent
        return name.isEmpty ? path : name
    }

    init(_ data:JSON, path fallback:String) {
        path=data.str("path").isEmpty ? fallback : data.str("path")
        key=data.str("id")
        area=data.str("area").isEmpty ? "active" : data.str("area")
        time=data.str("time")
        title=data.str("title").isEmpty ? tr("未命名会话","Untitled chat") : data.str("title")
        completed=data["completed"] as? Bool ?? false
        var copy=data
        copy["path"]=path
        copy["area"]=area
        row=copy
    }
}

private extension Session {
    var indexedConversations:[ChatItem] {
        var seen=Set<String>()
        return (allChats+chats).compactMap { row in
            let item=ChatItem(row,path:path)
            guard !item.key.isEmpty, !item.path.isEmpty, seen.insert(item.id).inserted else {return nil}
            return item
        }.sorted { $0.time > $1.time }
    }

    var indexedProjects:[String] {
        var seen=Set<String>()
        return (recent+allChats.map{$0.str("path")}).filter { !$0.isEmpty && seen.insert($0).inserted }
    }

    func openIndexedProject(_ root:String) {
        if root==path { change(path,current) }
        else { resumeWorkspace(root) }
    }
}

private struct ConversationRow:View {
    @EnvironmentObject var s:Session
    let item:ChatItem
    @Binding var expanded:String
    let showProject:Bool
    @State private var confirming=false
    @State private var hovering=false
    @State private var renaming=false
    @State private var title=""
    @FocusState private var typing:Bool
    private var validName:Bool {
        let name=title.trimmingCharacters(in:.whitespacesAndNewlines)
        return !name.isEmpty && name.count <= 100
    }
    private func saveTitle() {
        guard validName else {return}
        s.chatAction("rename",item.row,title:title)
        expanded=""
        renaming=false
    }

    var body:some View {
        let open=expanded==item.id
        let current=s.current==item.key && s.path==item.path
        VStack(alignment:.leading,spacing:2) {
            HStack(spacing:4) {
                Button { action(item.completed ? "reopen" : "complete") } label:{
                    Image(systemName:item.completed ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(.secondary).frame(width:18,height:25).contentShape(Rectangle())
                }.buttonStyle(.plain).help(item.completed ? tr("重新打开","Reopen") : tr("标为已完成","Mark completed"))
                Button { s.change(item.path,item.key) } label:{
                    VStack(alignment:.leading,spacing:2) {
                        Text(item.title).lineLimit(1)
                        if showProject { Text(item.project).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
                    }.frame(maxWidth:.infinity,alignment:.leading).contentShape(Rectangle())
                }.buttonStyle(.plain).help(item.title+"\n"+item.path+"\n"+item.time)
                Button {
                    confirming=false
                    renaming=false
                    expanded=open ? "" : item.id
                } label:{
                    Image(systemName:"ellipsis").frame(width:20,height:25)
                        .foregroundStyle(Color.primary.opacity(open || hovering ? 0.9 : 0.45))
                        .contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityLabel(tr("会话操作","Chat actions"))
            }.padding(.horizontal,8).padding(.vertical,4)
                .background(Color.primary.opacity(current || open ? 0.085 : hovering ? 0.045 : 0),in:RoundedRectangle(cornerRadius:8))
                .onHover { hovering=$0 }
            if open {
                VStack(alignment:.leading,spacing:4) {
                    if renaming {
                        TextField(tr("对话名称","Chat title"),text:$title)
                            .textFieldStyle(.roundedBorder).focused($typing)
                            .onSubmit {saveTitle()}
                            .onAppear {DispatchQueue.main.async {typing=true}}
                            .onExitCommand {expanded="";renaming=false}
                        HStack {
                            Button(tr("取消","Cancel")) {expanded="";renaming=false}
                            Spacer()
                            Button(tr("保存","Save"),action:saveTitle).disabled(!validName)
                        }
                    } else if confirming {
                        Text(tr("将这条会话移入回收站？","Move this chat to trash?")).fixedSize(horizontal:false,vertical:true)
                        HStack {
                            Button(tr("取消","Cancel")) { confirming=false }
                            Button(tr("移入","Move")) { action("trash") }.fontWeight(.semibold)
                        }
                    } else {
                        Button(tr("重命名","Rename")) {title=item.title;renaming=true}
                        Button(tr("归档","Archive")) { action("archive") }
                        Button(tr("删除…","Delete…")) { confirming=true }
                    }
                }.buttonStyle(.plain).font(.callout).padding(9)
                    .frame(maxWidth:.infinity,alignment:.leading)
                    .background(Color.primary.opacity(0.045),in:RoundedRectangle(cornerRadius:8))
            }
        }.disabled(s.busy)
    }

    private func action(_ name:String) {
        expanded=""
        confirming=false
        s.chatAction(name,item.row)
    }
}

struct ProjectSidebar:View {
    @EnvironmentObject var s:Session
    @State private var section=2
    @State private var collapsed=Set<String>()
    @State private var expanded=""

    var body:some View {
        let records=s.indexedConversations.filter { $0.area=="active" }
        let filtered=records.filter{$0.completed==(section==1)}
        let groups=Dictionary(grouping:records,by:\.path)
        VStack(alignment:.leading,spacing:8) {
            HStack(spacing:2) {
                let titles=[tr("进行中","Active"),tr("已完成","Done"),tr("项目","Projects")]
                ForEach(titles.indices,id:\.self) { i in
                    Button { section=i; expanded="" } label:{
                        Text(titles[i]).lineLimit(1).minimumScaleFactor(0.8).font(.system(size:12,weight:section==i ? .semibold : .regular))
                            .foregroundStyle(section==i ? Color.primary : Color.secondary)
                            .padding(.horizontal,6).frame(height:26)
                            .background(Color.primary.opacity(section==i ? 0.08 : 0),in:RoundedRectangle(cornerRadius:7))
                    }
                }
                Spacer(minLength:1)
                Button {s.browse()} label:{Image(systemName:"folder.badge.plus").frame(width:22,height:26)}
                    .help(tr("添加项目","Add project")).disabled(s.busy)
            }.buttonStyle(.plain)
            ScrollView {
                LazyVStack(alignment:.leading,spacing:3) {
                    if let draft=s.unsent[s.path], !draft.isEmpty {
                        Button {
                            s.change(s.path,s.current)
                            if s.draft != draft { s.draft += (s.draft.isEmpty ? "" : "\n")+draft }
                            s.unsent.removeValue(forKey:s.path)
                        } label:{ Label(tr("恢复草稿","Restore draft"),systemImage:"doc") }
                            .buttonStyle(RowStyle()).disabled(s.busy)
                    }
                    if section==2 {
                        ForEach(s.indexedProjects,id:\.self) { path in
                            group(path,groups[path] ?? [])
                        }
                    } else if filtered.isEmpty {
                        Text(section==1 ? tr("暂无已完成的会话","No completed chats") : tr("暂无进行中的会话","No active chats"))
                            .foregroundStyle(.secondary).font(.callout).padding(8)
                    } else {
                        ForEach(filtered) { item in
                            ConversationRow(item:item,expanded:$expanded,showProject:true)
                        }
                    }
                }
            }
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .onChange(of:s.path) { _,path in collapsed.remove(path); expanded="" }
    }

    private func group(_ path:String,_ rows:[ChatItem]) -> some View {
        let closed=collapsed.contains(path)
        let name=URL(fileURLWithPath:path).lastPathComponent
        return VStack(alignment:.leading,spacing:2) {
            HStack(spacing:4) {
                Button {
                    if closed { collapsed.remove(path) } else { collapsed.insert(path) }
                } label:{
                    Image(systemName:closed ? "chevron.right" : "chevron.down")
                        .font(.system(size:10,weight:.medium)).frame(width:18,height:30).contentShape(Rectangle())
                }.accessibilityLabel(closed ? tr("展开项目","Expand project") : tr("折叠项目","Collapse project"))
                Button { s.openIndexedProject(path) } label:{
                    HStack(spacing:7) {
                        Image(systemName:path==s.path ? "folder.fill" : "folder")
                        Text(name.isEmpty ? path : name).lineLimit(1)
                    }.frame(maxWidth:.infinity,alignment:.leading).contentShape(Rectangle())
                }.disabled(s.busy).help(path)
                Button { s.change(path,"new") } label:{Image(systemName:"square.and.pencil").frame(width:21,height:26)}
                    .disabled(s.busy).help(tr("在项目中新建会话","New chat in project"))
                FolderActions(url:URL(fileURLWithPath:path,isDirectory:true),project:true)
            }.buttonStyle(.plain).foregroundStyle(.secondary).padding(.trailing,6)
            if !closed {
                ForEach(rows) { item in
                    ConversationRow(item:item,expanded:$expanded,showProject:false).padding(.leading,15)
                }
            }
        }
    }
}

private struct SearchHit:Identifiable {
    let title:String
    let path:String
    let chat:ChatItem?
    var id:String {chat?.id ?? path}
}

struct ChatSearch:View {
    @EnvironmentObject var s:Session
    @Environment(\.colorScheme) private var scheme
    @State private var query=""
    @State private var scope=0
    @State private var selection=0
    @FocusState private var editing:Bool

    private var matches:[SearchHit] {
        let needle=query.trimmingCharacters(in:.whitespacesAndNewlines)
        let area=["active","archive","trash"][scope]
        func hit(_ text:String) -> Bool { needle.isEmpty || text.localizedCaseInsensitiveContains(needle) }
        var results=s.indexedConversations.compactMap { item -> SearchHit? in
            guard item.area==area && (hit(item.title) || hit(item.path)) else {return nil}
            return SearchHit(title:item.title,path:item.path,chat:item)
        }
        if scope==0 {
            let projects=s.indexedProjects.filter(hit).map { path in
                SearchHit(title:URL(fileURLWithPath:path).lastPathComponent,path:path,chat:nil)
            }
            results=needle.isEmpty ? results+projects : projects+results
        }
        return results
    }

    var body:some View {
        let hits=matches
        return GeometryReader { size in
            ZStack {
                Color.black.opacity(0.28).contentShape(Rectangle()).onTapGesture { s.panel=nil }
                VStack(spacing:8) {
                    HStack(spacing:11) {
                        Image(systemName:"magnifyingglass").foregroundStyle(.secondary)
                        TextField(tr("搜索会话或项目","Search chats or projects"),text:$query)
                            .textFieldStyle(.plain).font(.system(size:17)).focused($editing)
                            .onSubmit { if hits.indices.contains(selection) { open(hits[selection]) } }
                            .onKeyPress(keys:[.upArrow,.downArrow],phases:[.down,.repeat]) { press in
                                guard !hits.isEmpty else {return .handled}
                                selection=(selection+(press.key == .upArrow ? -1 : 1)+hits.count)%hits.count
                                return .handled
                            }
                        Button {s.panel=nil} label:{ Text(tr("关闭","Close")).font(.callout).padding(5).background(Color.primary.opacity(0.06),in:RoundedRectangle(cornerRadius:5)) }
                            .buttonStyle(.plain).keyboardShortcut(.cancelAction)
                    }.padding(.horizontal,15).padding(.top,10)
                    HStack(spacing:6) {
                        let labels=[tr("全部","All"),tr("已归档","Archived"),tr("回收站","Trash")]
                        ForEach(labels.indices,id:\.self) { i in
                            Button {scope=i; selection=0; editing=true} label:{
                                Text(labels[i]).padding(.horizontal,11).padding(.vertical,6)
                                    .background(Color.primary.opacity(i==scope ? 0.09 : 0),in:Capsule())
                            }.buttonStyle(.plain)
                        }
                        Spacer()
                    }.padding(.horizontal,9)
                    Divider()
                    ScrollViewReader { proxy in
                        ScrollView {
                            LazyVStack(alignment:.leading,spacing:3) {
                                if hits.isEmpty {
                                    Text(tr("没有匹配的结果","No matches")).foregroundStyle(.secondary).padding(20)
                                }
                                ForEach(Array(hits.enumerated()),id:\.element.id) { i,hit in
                                    Button {open(hit)} label:{
                                        HStack(spacing:12) {
                                            Image(systemName:hit.chat == nil ? "folder" : "bubble.left").foregroundStyle(.secondary)
                                            VStack(alignment:.leading,spacing:4) {
                                                Text(hit.title).lineLimit(1)
                                                Text(hit.path).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                                            }
                                            Spacer()
                                            if let item=hit.chat {
                                                if scope != 0 { Text(tr("还原","Restore")).fontWeight(.medium) }
                                                else { Text(item.time).font(.caption).foregroundStyle(.secondary) }
                                            }
                                            if i==selection {Image(systemName:"return").font(.caption)}
                                        }.padding(.vertical,7)
                                    }.buttonStyle(RowStyle(selected:i==selection)).id(i).disabled(s.busy)
                                }
                            }.padding(.horizontal,8)
                        }.onChange(of:selection) { _,i in proxy.scrollTo(i) }
                    }
                    Divider()
                    HStack {
                        Text(tr("↑ ↓ 选择","↑ ↓ Navigate"))
                        Text(scope==0 ? tr("↩ 打开","↩ Open") : tr("↩ 还原","↩ Restore"))
                        Spacer()
                        Text(tr("⎋ 关闭","⎋ Close"))
                    }.font(.caption).foregroundStyle(.secondary).padding(.horizontal,17).padding(.bottom,6)
                }.padding(.vertical,8)
                    .frame(width:min(640,max(1,size.size.width-64)),height:min(475,max(1,size.size.height-64)))
                    .background(scheme == .dark ? Color(white:0.15) : Color.white,in:RoundedRectangle(cornerRadius:18))
                    .overlay(RoundedRectangle(cornerRadius:18).stroke(Color.primary.opacity(0.1)))
                    .shadow(color:.black.opacity(0.18),radius:22,y:8)
            }.frame(width:size.size.width,height:size.size.height)
        }
        .onAppear { editing=true }
        .onChange(of:query) { _,_ in selection=0 }
        .onChange(of:hits.count) { _,count in selection=max(0,min(count-1,selection)) }
        .onExitCommand {s.panel=nil}
    }

    private func open(_ result:SearchHit) {
        guard !s.busy else {return}
        if let item=result.chat {
            if item.area=="active" {s.change(item.path,item.key)}
            else {s.chatAction("restore",item.row)}
        } else {s.openIndexedProject(result.path)}
    }
}
