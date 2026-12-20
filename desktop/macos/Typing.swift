import Foundation

/// Keep the model's final answer authoritative. A provider may stream a prefix,
/// send a whole reply at once, or correct a partial answer before committing.
struct Typing {
    var lineID:UUID
    var turn:Int
    var displayed = ""
    var pending = ""
    var final = false

    mutating func commit(_ text:String) {
        final = true
        if text.hasPrefix(displayed) {
            pending = String(text.dropFirst(displayed.count))
        } else {
            displayed = text
            pending = ""
        }
    }

    mutating func tick() {
        // Increase throughput for pasted blocks and long non-streaming replies.
        let bytes = pending.utf8.count
        let count = bytes > 4096 ? max(24,bytes/140) : bytes > 450 ? 5 : bytes > 140 ? 2 : 1
        let next = pending.index(pending.startIndex,offsetBy:count,limitedBy:pending.endIndex) ?? pending.endIndex
        displayed += pending[..<next]
        pending.removeSubrange(..<next)
    }
}
