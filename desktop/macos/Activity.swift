import SwiftUI

struct ActivityItem: Identifiable {
    let id:String
    var title:String
    var status:String
    var output:String
    var error:String = ""
    var elapsed:Int?
    var started = Date()

    init(_ payload:JSON) {
        id = payload.str("id")
        title = payload.str("title")
        status = payload.str("status")
        output = payload.str("output")
        error = payload.str("error")
        elapsed = payload["elapsed_ms"] as? Int
    }
    init(title:String,status:String,output:String) {
        id = UUID().uuidString
        self.title = title
        self.status = status
        self.output = output
    }
    var failed:Bool {["failed","blocked","cancelled"].contains(status)}
    var label:String {
        switch status {
        case "running":return tr("运行中","Running")
        case "failed":return tr("失败","Failed")
        case "blocked":return tr("受阻","Blocked")
        case "cancelled":return tr("已取消","Cancelled")
        case "completed":return tr("完成","Done")
        default:return ""
        }
    }
}

struct ActivityLog {
    let turn:Int
    var start = Date()
    var end:Date?
    var items = [ActivityItem]()
    var hasError:Bool {items.contains(where:{$0.failed})}
    mutating func update(_ event:String,_ p:JSON) {
        if event == "execution_detail" {
            var item = ActivityItem(p)
            if let i = items.lastIndex(where:{$0.id == item.id}) {
                item.started = items[i].started
                items[i] = item
            } else {items.append(item)}
        } else if event == "thinking_delta" {
            if items.last?.status == "thinking" {items[items.count-1].output += p.str("text")}
            else {items.append(ActivityItem(title:"",status:"thinking",output:p.str("text")))}
        } else {
            let error = event == "error" || p.str("phase") == "tool_error"
            let msg = p.str("message")
            if !msg.isEmpty {
                items.append(ActivityItem(title:String(msg.prefix(110)),status:error ? "failed":"note",output:msg))
            }
        }
    }
}

private func duration(_ seconds:TimeInterval)->String {
    let t = max(seconds,0)
    if t < 1 {return "\(Int(t*1000)) ms"}
    if t < 60 {return String(format:"%.1f s",t)}
    return String(format:"%d:%02d",Int(t)/60,Int(t)%60)
}
struct ActivityView:View {
    let log:ActivityLog
    @State private var expanded = false
    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            Button {expanded.toggle()} label:{
                HStack(spacing:8) {
                    Image(systemName:expanded ? "chevron.down":"chevron.right").font(.caption)
                    if log.hasError { Image(systemName:"exclamationmark.circle") }
                    if let end = log.end {
                        Text((log.hasError ? tr("有错误","Errors") : tr("已用时","Worked for"))+" "+duration(end.timeIntervalSince(log.start)))
                    } else {
                        TimelineView(.periodic(from:log.start,by:1)) { ctx in
                            Text((log.items.last?.status == "thinking" ? tr("正在思考","Thinking") : tr("处理中","Working"))+" · "+duration(ctx.date.timeIntervalSince(log.start)))
                        }
                    }
                    let count = log.items.filter {$0.elapsed != nil || $0.status == "running"}.count
                    if count > 0 {Text("· \(count) "+tr("次调用","calls"))}
                    if !expanded, let last = log.items.last, !last.title.isEmpty, log.end == nil || log.hasError {
                        Text(last.title).lineLimit(1).truncationMode(.middle)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading).contentShape(Rectangle())
            }.buttonStyle(.plain).foregroundStyle(.secondary)
            if expanded {
                ForEach(log.items) { item in
                    if item.status == "note" && item.output == item.title {
                        Text(item.title).foregroundStyle(.secondary).textSelection(.enabled)
                    } else { ActivityRow(item:item) }
                }.padding(.leading,17)
            }
        }.font(.system(size:13)).frame(maxWidth:.infinity,alignment:.leading)
    }
}
private struct ActivityRow:View {
    let item:ActivityItem
    @State private var expanded = false
    var body:some View {
        VStack(alignment:.leading,spacing:6) {
            Button {expanded.toggle()} label:{
                HStack(spacing:7) {
                    Image(systemName:item.failed ? "exclamationmark.circle" : item.status == "thinking" ? "ellipsis" : "terminal")
                    Text(item.status == "thinking" ? tr("思考过程","Thinking") : item.title).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Text(item.label)
                    if item.status == "running" {
                        TimelineView(.periodic(from:item.started,by:1)) {ctx in Text(duration(ctx.date.timeIntervalSince(item.started)))}
                    } else if let ms = item.elapsed {Text(duration(Double(ms)/1000))}
                    Image(systemName:expanded ? "chevron.down":"chevron.right").font(.caption)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain)
            if expanded {
                let detail = [item.title == item.output ? "" : item.title,item.output,item.error].filter{!$0.isEmpty}.joined(separator:"\n")
                ScrollView {
                    Text(verbatim:detail).font(.system(size:12,design:.monospaced)).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                }.frame(minHeight:54,maxHeight:260).padding(10).background(Color.primary.opacity(0.05),in:RoundedRectangle(cornerRadius:8))
                Button(tr("复制详情","Copy details")) {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(detail,forType:.string)
                }.buttonStyle(.plain).foregroundStyle(.secondary)
            }
        }
    }
}
