// oggi adapts its small, turn-scoped protocol to the upstream worker.
import Foundation
import ApplicationServices

extension ComputerSession {
    func perform(_ operation: String, _ args: JSONValue, _ target: Selection) async throws {
        guard let view = observation, args["snapshot"].string == view.id else {
            throw failure("STALE_SNAPSHOT","请使用最近一次观察返回的 snapshot。")
        }
        let window = try target.windowInfo()
        guard view.window.bounds == window.bounds, window.isOnScreen else {
            throw failure("WINDOW_CHANGED","目标窗口已移动、隐藏或改变大小，请重新观察。")
        }
        var ref = args["ref"].string
        if ref == nil && operation == "select", let name = args["text"].string, !name.isEmpty {
            let matches = view.targets.filter { item in
                ["title", "description", "name"].contains { item.value[$0].string == name }
            }
            guard matches.count == 1 else { throw failure("AMBIGUOUS_ELEMENT","请提供要选择的控件编号。") }
            ref = matches.first?.key
        }
        var item = JSONValue.null
        if let ref {
            guard let found = view.targets[ref] else { throw failure("INVALID_REF","找不到此控件，请重新观察。") }
            item = found
        } else if args["ref"] != .null {
            throw failure("INVALID_REF","请提供字符串格式的控件编号。")
        }
        let element = item["elementId"].string
        let ocr = item["role"] == .string("OCR")
        let id = element.flatMap(Int.init)
        let role = item["role"].string ?? ""
        let textControl = ["AXTextArea","AXTextField","AXComboBox"].contains(role)
        let replace = args["replace"] != .bool(false)
        let setValue = textControl && item["valueWritable"] == .bool(true) && (replace || item["value"].string != nil)
        let point: CGPoint?
        if ref != nil {
            if let rect = item["bounds"].rect {
                point = CGPoint(x:rect.midX - (ocr ? 0 : window.bounds.x), y:rect.midY - (ocr ? 0 : window.bounds.y))
            } else { point = nil }
        } else if let x = args["x"].number, let y = args["y"].number {
            point = CGPoint(x:x,y:y)
        } else if operation == "scroll" && args["x"] == .null && args["y"] == .null {
            point = CGPoint(x:window.bounds.width/2,y:window.bounds.height/2)
        } else { point = nil }
        let pointerOnly = ["drag","scroll"].contains(operation) || element == nil
        if view.protected && (pointerOnly || operation == "key") {
            throw failure("PROTECTED_FIELD","此窗口含受保护字段，请使用其他控件的明确编号或手动操作。")
        }
        if (operation == "type" || operation == "key") && (ocr || (ref == nil && (args["x"] != .null || args["y"] != .null))) {
            throw failure("WRONG_FOCUS","请先点击输入框并确认焦点，然后发送键盘操作。")
        }

        // Each attempted dispatch consumes this observation, including uncertain failures.
        observation = nil
        var scope = target.scope
        scope["snapshotId"] = view.nativeID.map(JSONValue.string)
        if let element { scope["elementId"] = .string(element) }

        func validate(keyboard: Bool = false, typing: Bool = false) async throws {
            try checkInput()
            try await worker.confirmTarget(handle:target.handle,window:target.window,snapshotID:view.nativeID,
                                           index:id,keyboard:keyboard,typing:typing,expected:item)
        }
        func deliver(_ method: String, _ values: Fields) async throws {
            let result = try await call(method,values)
            guard result["dispatched"] == .bool(true) else { throw failure("NOT_DISPATCHED","目标控件未接受操作，请重新观察。") }
            dispatched = true
        }
        func key(_ chord: String) async throws {
            let words = chord == "+" ? ["plus"] : chord.lowercased().split(separator:"+").map(String.init)
            guard let key = words.last, !key.isEmpty else { throw failure("INVALID_KEY","请提供按键或组合键。") }
            let modifiers = words.dropLast().map { JSONValue.string(["cmd","meta"].contains($0) ? "command" : $0) }
            let name = ["arrowleft":"left","arrowright":"right","arrowdown":"down","arrowup":"up"][key] ?? key
            try await deliver("pressKey",["appHandle":.string(target.handle),"key":.string(name),"modifiers":.array(modifiers)])
        }
        switch operation {
        case "click","select":
            guard ref != nil || point != nil else { throw failure("INVALID_TARGET","请提供控件编号或窗口内坐标。") }
            try await validate()
            if operation == "select", textControl, let value = args["text"].string, !value.isEmpty {
                scope["text"] = .string(value)
                try await deliver("selectText",scope)
            } else if element != nil && args["double"] != .bool(true) &&
                        item["actions"].items.contains(where: { $0 == .string("AXPress") || $0 == .string("AXPick") }) {
                try await deliver("invoke",scope)
            } else {
                if element == nil, let point { scope["x"] = .number(point.x); scope["y"] = .number(point.y) }
                if args["double"] == .bool(true) { scope["clickCount"] = .number(2) }
                try await deliver("click",scope)
            }
        case "type":
            guard let text = args["text"].string, text.utf8.count <= 32000 else { throw failure("INVALID_TEXT","请提供不超过 32 KB 的文字。") }
            if setValue {
                try await validate()
                scope["value"] = .string((replace ? "" : (item["value"].string ?? "")) + text)
                try await deliver("setValue",scope)
            } else {
                guard !text.isEmpty, text.unicodeScalars.count <= 2000 else {
                    throw failure("INVALID_TEXT","模拟键入支持 1 至 2000 个字符。")
                }
                try await validate(keyboard:true,typing:true)
                if replace {
                    try await key("command+a")
                    try await cancel.pause(milliseconds:55)
                    try await validate(keyboard:true,typing:true)
                }
                try await deliver("typeText",["appHandle":.string(target.handle),"text":.string(text)])
            }
        case "key":
            try await validate(keyboard:true)
            try await key(args["key"].string ?? "")
        case "scroll","drag":
            guard let point else { throw failure("INVALID_TARGET","请提供控件或起始坐标。") }
            scope.removeValue(forKey:"elementId")
            if operation == "drag" {
                guard let x = args["to_x"].number, let y = args["to_y"].number else { throw failure("INVALID_TARGET","请提供拖动终点。") }
                scope["fromX"] = .number(point.x); scope["fromY"] = .number(point.y)
                scope["toX"] = .number(x); scope["toY"] = .number(y)
                scope["durationMs"] = .number(380); scope["steps"] = .number(20)
            } else {
                let direction = args["direction"].string ?? "down"
                guard ["up","down","left","right"].contains(direction) else { throw failure("INVALID_DIRECTION","请选择滚动方向。") }
                let amount = min(10,max(1,abs(args["amount"].number ?? 3).rounded()))
                scope["x"] = .number(point.x); scope["y"] = .number(point.y)
                scope[["left","right"].contains(direction) ? "deltaLinesX" : "deltaLinesY"] = .number(["up","left"].contains(direction) ? amount : -amount)
            }
            try await validate()
            try await deliver(operation,scope)
        default: throw failure("UNSUPPORTED","不支持此操作。")
        }
    }

    func process(_ args: JSONValue) async throws -> Fields {
        dispatched = false
        let op = args["op"].string ?? ""
        if op == "close" { return ["closed":.bool(true)] }
        if op == "ocrPNG" {
            guard let encoded = args["png"].string else { throw failure("INVALID_IMAGE","请提供 PNG 图片。") }
            return try await Task.detached { try LocalVision.read(encoded,ocr:true,png:false) }.value
        }
        if op == "permissions" || op == "requestPermission" {
            if op == "requestPermission" {
                // Host-only route, invoked exclusively by the local permission settings button.
                switch args["permission"].string {
                case "accessibility":
                    _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt":true] as CFDictionary)
                case "screenCapture": _ = CGRequestScreenCaptureAccess()
                default: throw failure("INVALID_ARGUMENT","请选择辅助功能或屏幕录制权限。")
                }
            }
            return ["accessibility":.bool(AXIsProcessTrusted()),"screenCapture":.bool(CGPreflightScreenCaptureAccess()),
                    "sessionLocked":NativePlatform.sessionLocked().map(JSONValue.bool) ?? .null]
        }
        if op == "observe", args["resume"] == .bool(true), let target = selected {
            takenOver = false
            cancel.resume()
            watch(target)
        }
        try checkInput()
        if op == "list" {
            let apps = try await call("listApps",[:])
            return ["apps":apps]
        }
        if op == "open" {
            selected = nil
            observation = nil
            activity.disconnect(owner)
            try await open(args)
        }
        guard let target = selected else { throw failure("APP_REQUIRED","请先打开目标应用。") }
        if let name = args["app"].string, !name.isEmpty,
           ![target.selector,target.bundle,target.app,String(target.process.pid)].contains(where: { $0.caseInsensitiveCompare(name) == .orderedSame }) {
            throw failure("TARGET_CHANGED","应用与当前会话不一致，请重新打开目标应用。")
        }
        if op == "windows" {
            return ["windows":try await call("listWindows",["appHandle":.string(target.handle)])]
        }
        if op != "open", let id = args["window_id"].string, id != String(target.window) {
            throw failure("TARGET_CHANGED","窗口标识不匹配，请重新打开目标窗口。")
        }
        if op == "wait" {
            let seconds = min(30,max(0,args["seconds"].number ?? 0.5))
            if let needle = args["text"].string, !needle.isEmpty {
                let deadline = ContinuousClock.now + .seconds(seconds)
                while true {
                    var result = try await observe(args,target)
                    let found = result["text"]?.string?.localizedCaseInsensitiveContains(needle) == true
                    if found || ContinuousClock.now >= deadline {
                        result["matched"] = .bool(found)
                        return result
                    }
                    try await cancel.pause(milliseconds:250)
                }
            }
            try await cancel.pause(milliseconds:Int(1000 * seconds))
        } else if !["open","observe","screenshot"].contains(op) {
            try await perform(op,args,target)
            try await cancel.pause(milliseconds:160)
        }
        var result = try await observe(args,target)
        if dispatched { result["dispatched"] = .bool(true) }
        return result
    }
}
