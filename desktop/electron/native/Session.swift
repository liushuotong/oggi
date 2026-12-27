// One private stdio session per oggi chat. No socket, shared daemon or synthetic global input.
import AppKit
import Foundation
import ApplicationServices

struct Selection {
    let selector: String
    let app: String
    let bundle: String
    let process: ProcessIdentity
    let handle: String
    let window: UInt32

    var scope: Fields { ["appHandle": .string(handle), "windowId": .string(String(window))] }
    var identity: Fields { ["app":.string(app), "bundle":.string(bundle), "pid":.number(Double(process.pid)), "window_id":.string(String(window))] }
    func windowInfo() throws -> WindowInfo {
        try NativePlatform.verify(process)
        return try NativePlatform.ownedWindow(process.pid, window)
    }
}

struct Observation {
    let id: String
    let nativeID: String?
    let window: WindowInfo
    let targets: [String: JSONValue]
    let protected: Bool
}

@MainActor final class ComputerSession {
    let cancel = CancellationLatch()
    let worker: AXWorker
    let capture = WindowCapture()
    let owner = UUID()
    let activity = RecentActivity { _ in }
    let monitor: ExternalInputMonitor
    var selected: Selection?
    var observation: Observation?
    var dispatched = false
    var takenOver = false
    private var watchedAt = 0.0

    init() {
        worker = AXWorker(cancellation:cancel,axTimeout:0.5,textEventInterval:0.004,maxClickHoldMs:1000)
        monitor = ExternalInputMonitor(activity:activity)
        monitor.onActivity = { [weak self] in
            guard let self, !self.activity.take(owner:self.owner).isEmpty else { return }
            self.interrupt()
        }
    }

    func interrupt() {
        takenOver = true
        observation = nil
        cancel.cancel()
    }

    func checkInput() throws {
        if !monitor.listening, watchedAt > 0, let selected,
           NativePlatform.frontPID() == selected.process.pid {
            let elapsed = ProcessInfo.processInfo.systemUptime - watchedAt
            for event in [CGEventType.leftMouseDown,.rightMouseDown,.keyDown,.scrollWheel] {
                if CGEventSource.secondsSinceLastEventType(.hidSystemState,eventType:event) < elapsed {
                    interrupt()
                    break
                }
            }
        }
        if takenOver { throw failure("takeover","用户正在操作目标窗口，已暂停。请等待用户明确要求继续。") }
        try cancel.check()
    }

    func watch(_ target: Selection) {
        activity.disconnect(owner)
        activity.connect(owner,durationMs:3600000)
        activity.arm(ActivityTarget(process:target.process,windowID:target.window),handle:target.handle,owner:owner)
        watchedAt = ProcessInfo.processInfo.systemUptime
        if AXIsProcessTrusted() { monitor.start() }
    }

    func close() async {
        monitor.stop()
        activity.disconnect(owner)
        await worker.shutdown()
        observation = nil
        selected = nil
    }

    // Dispatch only methods assembled by this adapter. Never accept arbitrary native method names over stdin.
    func call(_ method: String, _ args: Fields, installed: InstalledApplication? = nil) async throws -> JSONValue {
        try checkInput()
        let packet = JSONValue.object(["id":.string(UUID().uuidString),"method":.string(method),"params":.object(args)])
        let params = try RequestParameters(NativeRequest(data: JSONEncoder().encode(packet)))
        let outcome = try await worker.execute(method,deadline:.now + .seconds(10),params:params,
                                               catalog:ApplicationCatalog.snapshot(),installed:installed)
        switch outcome {
        case .result(let result): return result
        case .launch(let plan):
            guard plan.source == nil else { throw failure("APP_UNAVAILABLE","目标应用已运行，请重新选择。") }
            let pid = try await ApplicationDiscovery.launch(plan.application,newInstance:false,cancellation:cancel)
            return try await worker.finishLaunch(plan,pid:pid,catalog:ApplicationCatalog.snapshot())
        case .capture(let target):
            let image = try await capture.capture(target,cancellation:cancel)
            return try await worker.finishCapture(target,image:image)
        default: throw failure("UNSUPPORTED","此会话不支持该操作。")
        }
    }

    func open(_ args: JSONValue) async throws {
        guard let query = args["app"].string?.trimmingCharacters(in:.whitespacesAndNewlines),
              !query.isEmpty else { throw failure("APP_REQUIRED","请指定应用名称或 bundle ID。") }
        let catalog = ApplicationCatalog.snapshot()
        var installed: InstalledApplication?
        if !catalog.selectableApplications.contains(where: { $0.matches(query) }) && Int32(query) == nil {
            installed = try ApplicationDiscovery.applications(matching:query,exact:true,limit:1,cancellation:cancel).first
        }
        var response = try await call("getApp", ["selector":.string(query)], installed:installed)
        guard let handle = response["appHandle"].string else { throw failure("APP_UNAVAILABLE","无法选择应用。") }
        if response["running"] == .bool(false) {
            response = try await call("launchApp", ["appHandle":.string(handle)])
        }
        let process = try await worker.validateIdentity(handle)
        let id = try await chooseWindow(args, handle:handle, owner:process)
        let target = Selection(selector:query,app:response["name"].string ?? query,bundle:response["bundleId"].string ?? "",
                               process:process,handle:handle,window:id)
        selected = target
        watch(target)
    }

    func chooseWindow(_ args: JSONValue, handle: String, owner: ProcessIdentity) async throws -> UInt32 {
        let explicitID = args["window_id"].string ?? args["window_id"].number.flatMap(UInt32.init(exactly:)).map(String.init)
        let title = args["title"].string ?? ""
        var windows: [WindowInfo] = []
        for attempt in 0...12 {
            windows = NativePlatform.applicationWindows(owner.pid).filter { $0.isDiscoverable && $0.bounds.width > 2 && $0.bounds.height > 2 }
            if let explicitID {
                windows = windows.filter { String($0.windowID) == explicitID }
            } else if !title.isEmpty {
                let exact = windows.filter { $0.title == title }
                windows = exact.isEmpty ? windows.filter { $0.title.localizedCaseInsensitiveContains(title) } : exact
            } else {
                windows = windows.filter { $0.layer == 0 }
            }
            if !windows.isEmpty { break }
            if attempt < 12 { try await cancel.pause(milliseconds:100) }
        }
        if !title.isEmpty && windows.count > 1 { throw failure("AMBIGUOUS_WINDOW","存在多个匹配窗口，请指定 window_id。") }
        if let w = windows.first(where: { $0.isOnScreen && $0.onCurrentSpace != false }) { return w.windowID }
        // Only restore a window when no visible target matched. DSH preserves the previous foreground app.
        if windows.isEmpty && (explicitID != nil || !title.isEmpty) {
            throw failure("WINDOW_UNAVAILABLE","指定的窗口不存在，请先列出窗口。")
        }
        var input: Fields = ["appHandle":.string(handle)]
        if let w = windows.first { input["windowId"] = .string(String(w.windowID)) }
        let shown = try await call("show",input)
        guard let id = shown["windowId"].string.flatMap(UInt32.init) else {
            throw failure("WINDOW_UNAVAILABLE","当前应用没有可供操作的窗口。")
        }
        return id
    }

    func observe(_ args: JSONValue, _ target: Selection) async throws -> Fields {
        observation = nil
        // Launch and resize animations can change the geometry mid-sample. Only
        // repeat the read, with the original process and window identities pinned.
        for delay in [80, 140, 220, 320] {
            do { return try await sample(args, target) }
            catch let error as NativeFailure where error.code == "WINDOW_CHANGED" {
                try await cancel.pause(milliseconds:delay)
            }
        }
        return try await sample(args, target)
    }

    private func sample(_ args: JSONValue, _ target: Selection) async throws -> Fields {
        let before = try target.windowInfo()
        let scope = target.scope
        let screen = CGPreflightScreenCaptureAccess()
        let shot = args["op"] == .string("screenshot") || args["screenshot"] == .bool(true)
        var state: JSONValue = .null
        var warnings: [String] = []
        if AXIsProcessTrusted() {
            do {
                var read = scope
                read["maxElements"] = .number(1600)
                read["maxDepth"] = .number(60)
                read["details"] = .bool(false)
                state = try await call("getState",read)
            } catch let error as NativeFailure where screen && ["AX_OBSERVATION_UNAVAILABLE","AX_WINDOW_UNAVAILABLE"].contains(error.code) {
                warnings.append("辅助功能树不可用，改用窗口图像。")
            }
        } else {
            try NativePlatform.requireScreenRecording()
            warnings.append("缺少辅助功能权限，当前仅能观察窗口。")
        }
        let geometry = before.bounds
        let area = CGRect(x:0,y:0,width:geometry.width,height:geometry.height)
        let id = UUID().uuidString
        var out = target.identity
        out["snapshot"] = .string(id)
        out["title"] = .string(before.title)
        out["width"] = .number(geometry.width)
        out["height"] = .number(geometry.height)
        out["truncated"] = state["truncated"]
        var controls: [JSONValue] = []
        var targets: [String:JSONValue] = [:]
        let rows = state["elements"].items
        let blocked = rows.contains(where: { $0["protected"] == .bool(true) })
        for item in rows {
            guard let key = item["elementId"].string, let role = item["role"].string,
                  !["AXMenuBarItem","AXMenuBar","AXWindow","AXSheet"].contains(role) else { continue }
            let rect = item["bounds"].rect?.offsetBy(dx:-geometry.x,dy:-geometry.y)
            if let rect, !area.intersects(rect) { continue }
            let ref = "e"+key
            let name = ["title","description","placeholder","identifier"].compactMap { item[$0].string }.first { !$0.isEmpty } ?? ""
            var row: Fields = ["ref":.string(ref),"role":.string(role),"name":.string(String(name.prefix(250)))]
            if let rect { row["bounds"] = rect.json }
            if let value = item["value"].string { row["value"] = .string(String(value.prefix(550))) }
            if item["focused"] == .bool(true) { row["focused"] = .bool(true) }
            if item["valueWritable"] == .bool(true) { row["writable"] = .bool(true) }
            targets[ref] = item
            controls.append(.object(row))
            if controls.count >= 300 { out["truncated"] = .bool(true); break }
        }
        var text = String((state["tree"].string ?? "").prefix(18000))
        let noContent = controls.isEmpty || (controls.count <= 4 && !text.contains("AXStaticText"))
        let ocr = args["ocr"] == .bool(true) || (args["ocr"] != .bool(false) && noContent && screen)
        if blocked { warnings.append("检测到受保护字段，已隐藏该字段并禁用截图与坐标输入。") }
        if !blocked && (shot || ocr) {
            do {
                if args["region"] != .null && args["region"].rect == nil { throw failure("INVALID_REGION","请提供 [x,y,width,height]。") }
                let region = args["region"].rect
                let result = try await call("screenshot",scope)
                guard let data = result["data"].string else { throw failure("CAPTURE_FAILED","未获得目标窗口截图。") }
                let pixels = try await Task.detached(priority:.userInitiated) {
                    try LocalVision.read(data,area:area,region:region,ocr:ocr,png:shot)
                }.value
                for key in ["png","region","pixelWidth","pixelHeight"] { out[key] = pixels[key] }
                if let lines = pixels["text"]?.string, !lines.isEmpty {
                    text += "\nOCR\n" + lines
                    for (i, entry) in (pixels["items"]?.items ?? []).enumerated() {
                        let ref = "o"+String(i)
                        var row = entry.object ?? [:]
                        row["ref"] = .string(ref)
                        row["role"] = .string("OCR")
                        controls.append(.object(row))
                        targets[ref] = .object(row)
                    }
                }
            } catch {
                if shot || args["ocr"] == .bool(true) || state == .null { throw error }
                warnings.append("窗口图像识别不可用，保留已有辅助功能信息。")
            }
        }
        try checkInput()
        let after = try target.windowInfo()
        guard before.bounds == after.bounds else { throw failure("WINDOW_CHANGED","观察时窗口发生变化，请重新观察。") }
        out["elements"] = .array(controls)
        out["text"] = .string(text)
        if !warnings.isEmpty { out["warning"] = .string(warnings.joined(separator:" ")) }
        observation = Observation(id:id,nativeID:state["snapshotId"].string,window:after,targets:targets,protected:blocked)
        return out
    }
}
