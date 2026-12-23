import SwiftUI
import AppKit

private extension Dictionary where Key == String, Value == Any {
    func countValue(_ key:String) -> Int? {
        guard let value=self[key] as? NSNumber, value.intValue >= 0 else { return nil }
        return value.intValue
    }

    func usageValue(_ key:String) -> String {
        guard let value=countValue(key) else { return "—" }
        if key=="latency_ms" {
            if value < 1000 { return "\(value) ms" }
            return String(format:"%.2f s",Double(value)/1000)
        }
        return value.formatted()
    }

    var usageRate:String {
        guard let total=countValue("requests"),total>0,let ok=countValue("success"),ok<=total else {return "—"}
        return (Double(ok)/Double(total)).formatted(.percent.precision(.fractionLength(0...1)))
    }
}

private extension Dictionary where Key == String, Value == Any {
    var tokenTotal:Int? {
        let parts = ["input","output"].compactMap {countValue($0)}
        return parts.isEmpty ? nil : parts.reduce(0,+)
    }
    var tokenLabel:String {tokenTotal?.formatted() ?? "—"}
}

private struct UsageCalendar:View {
    let dates:[String]
    let rows:[JSON]
    let metric:String
    let first:String
    let last:String
    let select:(String,Bool)->Void
    @State private var hover:String?
    private func number(_ row:JSON)->Int? {
        metric=="tokens" ? row.tokenTotal : row.countValue(metric)
    }
    private func shade(_ ratio:Double)->Color {
        .primary.opacity(ratio<=0 ? 0.055 : 0.18+0.74*sqrt(ratio))
    }
    var body:some View {
        let data=Dictionary(uniqueKeysWithValues:rows.map {($0.str("name"),$0)})
        let peak=max(1,rows.compactMap(number).max() ?? 0)
        let scale=Double(peak)
        let labels=[tr("周一","Mon"),tr("周三","Wed"),tr("周五","Fri"),tr("周日","Sun")]
        return VStack(alignment:.leading,spacing:9) {
            HStack {
                Text(tr("用量热力图","Usage heatmap")).font(.headline)
                Spacer()
                if let day=hover {
                    let row=data[day]
                    let count=row?.tokenLabel ?? "0"
                    let requests=row?.usageValue("requests") ?? "0"
                    Text(verbatim:"\(day)   \(count) Tokens   ·   \(requests)"+tr(" 次请求"," requests"))
                        .monospacedDigit()
                } else {
                    Text(tr("近 53 周 · 按住 Shift 点击可选日期范围","53 weeks · Shift-click for a date range"))
                }
            }.font(.callout).foregroundStyle(.secondary)
            GeometryReader { geo in
                let pitch=max(1,(geo.size.width-36)/53)
                let height:CGFloat=15
                Canvas { ctx,_ in
                    for i in 0..<4 {
                        ctx.draw(Text(labels[i]).font(.caption).foregroundColor(.secondary),
                                 at:CGPoint(x:0,y:26+CGFloat(i)*height*2),anchor:.leading)
                    }
                    for (i,day) in dates.enumerated() {
                        let x=36+CGFloat(i/7)*pitch, y=20+CGFloat(i%7)*height
                        if i%7==0 && day.suffix(2)<="07" && i/7<52 {
                            let m=Int(day.dropFirst(5).prefix(2)) ?? 1
                            ctx.draw(Text(tr("\(m)月",String(m))).font(.caption).foregroundColor(.secondary),
                                     at:CGPoint(x:x,y:7),anchor:.leading)
                        }
                        let rect=CGRect(x:x,y:y,width:max(1,pitch-2),height:height-2)
                        let tile=Path(roundedRect:rect,cornerRadius:2)
                        let value=data[day].flatMap(number) ?? 0
                        ctx.fill(tile,with:.color(shade(Double(value)/scale)))
                        if hover==day || (day>=first && day<=last) {
                            ctx.stroke(tile,with:.color(.primary),lineWidth:1.4)
                        }
                    }
                }.contentShape(Rectangle())
                .onContinuousHover { phase in
                    if case let .active(point)=phase {hover=dayAt(point,pitch)} else {hover=nil}
                }
                .onTapGesture { point in
                    if let day=dayAt(point,pitch) {select(day,NSEvent.modifierFlags.contains(.shift))}
                }
            }.frame(height:125)
            HStack(spacing:5) {
                Text("UTC+8")
                Spacer()
                Text(tr("少","Less"))
                ForEach(0..<5,id:\.self) { i in
                    RoundedRectangle(cornerRadius:2).fill(shade(Double(i*i)/16)).frame(width:11,height:11)
                }
                Text(tr("多","More"))
            }.font(.caption).foregroundStyle(.secondary)
        }
    }
    func dayAt(_ point:CGPoint,_ pitch:CGFloat)->String? {
        guard point.x>=36, point.y>=20, point.y<125 else {return nil}
        let i=Int((point.x-36)/pitch)*7+Int((point.y-20)/15)
        return dates.indices.contains(i) ? dates[i] : nil
    }
}

private struct UsageTable:View {
    let payload:JSON
    @State private var section="providers"
    @State private var query=""
    @State private var failures=false

    private var records:[JSON] {
        payload.rows(section).filter { row in
            if section=="recent" && failures && row.countValue("success") != 0 { return false }
            return query.isEmpty || ["name","model","provider","time"].contains {
                row.str($0).localizedCaseInsensitiveContains(query)
            }
        }
    }

    private func cell(_ value:String, width:CGFloat, left:Bool=false) -> some View {
        Text(value).lineLimit(1).truncationMode(.middle)
            .frame(width:width,alignment:left ? .leading : .trailing).help(value)
    }

    private func line(_ row:JSON?) -> some View {
        HStack(spacing:10) {
            if section=="recent" {
                VStack(alignment:.leading,spacing:3) {
                    cell(row?.str("model") ?? tr("模型 / 服务商","Model / provider"),width:150,left:true)
                    if let row { cell(row.str("provider"),width:150,left:true).foregroundStyle(.secondary).font(.caption) }
                }
                if let row {
                    VStack(alignment:.leading,spacing:3) {
                        cell(row.str("time"),width:134,left:true)
                        let ok=row.countValue("success")
                        Text(ok==1 ? tr("成功","Success") : ok==0 ? tr("失败","Failed") : "—")
                            .foregroundStyle(.secondary).font(.caption)
                    }
                } else { cell(tr("时间 / 状态","Time / status"),width:134,left:true) }
            } else {
                cell(row?.str("name") ?? (section=="models" ? tr("模型","Model") : tr("服务商","Provider")),width:150,left:true)
                cell(row?.usageValue("requests") ?? tr("请求","Requests"),width:62)
                cell(row?.usageRate ?? tr("成功率","Success"),width:62)
            }
            cell(row?.tokenLabel ?? "Tokens",width:82)
            cell(row?.usageValue("input") ?? tr("输入","Input"),width:80)
            cell(row?.usageValue("output") ?? tr("输出","Output"),width:80)
            cell(row?.usageValue("cached") ?? tr("缓存命中","Cached"),width:80)
            cell(row?.usageValue("latency_ms") ?? (section=="recent" ? tr("耗时","Latency") : tr("平均耗时","Avg. time")),width:74)
        }.font(.callout).monospacedDigit().padding(.vertical,7)
    }

    var body:some View {
        let rows=records
        return VStack(alignment:.leading,spacing:9) {
            HStack {
                Picker("",selection:$section) {
                    Text(tr("服务商","Providers")+"  "+String(payload.rows("providers").count)).tag("providers")
                    Text(tr("模型","Models")+"  "+String(payload.rows("models").count)).tag("models")
                    Text(tr("请求日志","Request log")).tag("recent")
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                Spacer()
                TextField(tr("筛选","Filter"),text:$query).textFieldStyle(.roundedBorder).frame(maxWidth:190)
            }
            if section=="recent" {
                HStack {
                    Text(tr("最近 100 条以内 · UTC+8","Up to 100 recent requests · UTC+8")).foregroundStyle(.secondary)
                    Spacer()
                    Toggle(tr("仅失败","Failed only"),isOn:$failures)
                }.font(.caption)
            }
            if rows.isEmpty {
                Text(payload.obj("totals").countValue("requests")==0 ? tr("暂无请求记录","No requests recorded") : tr("没有符合条件的记录。","No matching records."))
                    .foregroundStyle(.secondary).frame(maxWidth:.infinity,minHeight:110,alignment:.center)
            } else {
                ScrollView(.horizontal) {
                    VStack(alignment:.leading,spacing:0) {
                        line(nil).foregroundStyle(.secondary)
                        ForEach(rows.indices,id:\.self) { i in
                            Divider()
                            line(rows[i]).textSelection(.enabled)
                        }
                    }
                }
            }
        }.interfaceMotion(section).onChange(of:section) { _,_ in query="" }
    }
}

struct UsagePage:View {
    @EnvironmentObject var s:Session
    let back:()->Void
    @State private var range="all"
    @State private var provider=""
    @State private var model=""
    @State private var start=""
    @State private var end=""
    @State private var anchor=""
    @State private var metric="tokens"
    @State private var payload=JSON()
    @State private var error=""
    private var params:String {
        let filter=["period":range,"provider":provider,"model":model,"from":start,"to":end]
        let bytes=try? JSONSerialization.data(withJSONObject:filter,options:.sortedKeys)
        return String(decoding:bytes ?? Data(),as:UTF8.self)
    }
    private func load() {s.inspect("usage_stats",params)}
    private var filters:some View {
        HStack(spacing:10) {
            Picker("",selection:$range) {
                Text(tr("全部时间","All time")).tag("all")
                Text(tr("当前会话","Session")).tag("session")
                Text(tr("今天","Today")).tag("today")
                Text(tr("近 7 天","7 days")).tag("7")
                Text(tr("近 30 天","30 days")).tag("30")
                if range=="dates" {Text(start==end ? start : start+" – "+end).tag("dates")}
            }.frame(maxWidth:range=="dates" ? 220 : 140)
            Picker("",selection:Binding(get:{provider},set:{provider=$0;model=""})) {
                Text(tr("全部服务商","All providers")).tag("")
                ForEach(payload["provider_names"] as? [String] ?? [],id:\.self) {Text(verbatim:$0).tag($0)}
            }
            Picker("",selection:$model) {
                Text(tr("全部模型","All models")).tag("")
                ForEach(payload["model_names"] as? [String] ?? [],id:\.self) {Text(verbatim:$0).tag($0)}
            }
        }.labelsHidden().pickerStyle(.menu)
    }
    private func tile(_ key:String,_ title:String,_ totals:JSON) -> some View {
        let label = key=="tokens" ? totals.tokenLabel : totals.usageValue(key)
        return Button {metric=key} label:{
            VStack(alignment:.leading,spacing:8) {
                Text(title).foregroundStyle(.secondary).lineLimit(1)
                Text(totals.countValue("requests")==0 ? "0" : label)
                    .font(.system(size:23,weight:.semibold)).monospacedDigit().lineLimit(1).minimumScaleFactor(0.55)
            }.padding(16).frame(maxWidth:.infinity,alignment:.leading)
                .overlay(alignment:.bottom) {Rectangle().fill(Color.primary.opacity(metric==key ? 0.9 : 0)).frame(height:2)}
                .contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
    private var dashboard:some View {
        let totals=payload.obj("totals")
        return VStack(spacing:0) {
            HStack(spacing:0) {
                tile("tokens",tr("总 Tokens","Total tokens"),totals)
                tile("input",tr("输入 Tokens","Input tokens"),totals)
                tile("output",tr("输出 Tokens","Output tokens"),totals)
                tile("requests",tr("总请求数","Requests"),totals)
            }
            Divider()
            UsageCalendar(dates:payload["calendar"] as? [String] ?? [],rows:payload.rows("heatmap"),
                          metric:metric,first:range=="dates" ? start:"",last:range=="dates" ? end:"") { day,extend in
                if !extend || anchor.isEmpty {anchor=day}
                start=min(day,anchor);end=max(day,anchor);range="dates"
            }.padding(16)
            if totals.countValue("reported") != totals.countValue("requests") {
                Text(tr("仅合计已报告的 Token，未报告的值显示为 —。","Totals include reported tokens only. Missing values appear as —."))
                    .font(.caption).foregroundStyle(.secondary).padding(.bottom,10)
            }
        }.interfaceMotion(metric).background(Color.primary.opacity(0.045),in:RoundedRectangle(cornerRadius:12))
            .overlay(RoundedRectangle(cornerRadius:12).stroke(Color.primary.opacity(0.1)))
    }
    var body:some View {
        VStack(alignment:.leading,spacing:16) {
            HStack(spacing:12) {
                Button(action:back) {Label(tr("返回","Back"),systemImage:"chevron.left")}
                    .buttonStyle(.plain).keyboardShortcut("[",modifiers:.command)
                Text(tr("用量统计","Usage")).font(.title2.bold())
                Spacer()
                if s.infoLoading {ProgressView().controlSize(.small)}
                Button(action:load) {Label(tr("刷新","Refresh"),systemImage:"arrow.clockwise")}.disabled(s.infoLoading)
            }
            filters
            if !error.isEmpty {
                Text(error).multilineTextAlignment(.center).frame(maxWidth:.infinity,maxHeight:.infinity)
            } else if !payload.isEmpty {
                ScrollView {
                    VStack(spacing:20) {
                        dashboard
                        UsageTable(payload:payload).padding(16).frame(maxWidth:.infinity)
                            .background(Color.primary.opacity(0.04),in:RoundedRectangle(cornerRadius:12))
                    }.padding(.trailing,14).padding(.bottom,16)
                }.frame(maxWidth:.infinity,maxHeight:.infinity)
            }
        }.padding(22).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
        .onChange(of:params,initial:true) { _,_ in load() }
        .onReceive(s.$info) { data in
            if data["totals"] != nil || data["error"] != nil {error=data.str("error");payload=data}
        }
    }
}
