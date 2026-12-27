import AppKit
import Foundation
import Darwin

@main enum ComputerUseMain {
    @MainActor static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        let session = ComputerSession()
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.withoutEscapingSlashes]
        signal(SIGTERM, SIG_IGN)
        let stop = DispatchSource.makeSignalSource(signal:SIGTERM,queue:.main)
        stop.setEventHandler {
            session.interrupt()
            DispatchQueue.main.asyncAfter(deadline:.now()+0.6) { exit(0) }
        }
        stop.resume()
        Task { @MainActor in
            while let line = await Task.detached(operation: { readLine() }).value {
                var close = false
                var reply: Fields
                do {
                    guard line.utf8.count < 68*1024*1024 else { throw failure("INVALID_REQUEST","请求过大。") }
                    let request = try JSONDecoder().decode(JSONValue.self,from:Data(line.utf8))
                    close = request["op"] == .string("close")
                    reply = try await session.process(request)
                } catch {
                    if session.takenOver {
                        reply = ["code":.string("takeover"),"error":.string("用户已接管窗口。已停止输入，请等待用户明确要求继续。")]
                    } else if let error = error as? NativeFailure {
                        reply = ["code":.string(error.code),"error":.string(error.message)]
                    } else {
                        reply = ["code":.string("NATIVE_ERROR"),"error":.string(String(error.localizedDescription.prefix(300)))]
                    }
                    if session.dispatched { reply["dispatched"] = .bool(true) }
                }
                do {
                    var data = try encoder.encode(JSONValue.object(reply))
                    data.append(10)
                    try FileHandle.standardOutput.write(contentsOf:data)
                } catch { break }
                if close { break }
            }
            await session.close()
            exit(0)
        }
        withExtendedLifetime(stop) { app.run() }
    }
}
