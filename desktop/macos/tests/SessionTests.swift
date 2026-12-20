import Foundation

@main struct SessionTests {
    static func main() {
        let s = Session()
        func event(_ type:String, _ p:JSON = [:]) {
            s.receive(["event_type":type,"payload":p.merging(["turn_id":1]) {value,_ in value}])
        }
        event("turn_started")
        event("progress_delta",["phase":"waiting","message":"Waiting"])
        event("thinking_delta",["text":"Model "])
        event("thinking_delta",["text":"note"])
        event("execution_detail",["id":"test","title":"examples","status":"running","elapsed_ms":0])
        event("execution_detail",["id":"test","title":"examples","status":"failed","elapsed_ms":75,"error":"example"])
        let log = s.messages[0].log!
        precondition(log.items.count == 3 && log.items[1].output == "Model note")
        precondition(log.hasError && log.items[2].elapsed == 75)
        event("answer_delta",["text":"中文 English"])
        RunLoop.main.run(until:Date().addingTimeInterval(0.07))
        precondition(!s.messages[1].text.isEmpty)
        event("answer_delta",["text":" reply"])
        event("transcript_delta",["item":["role":"agent","text":"中文 English reply","item_type":"markdown"]])
        event("turn_completed")
        s.reveal()
        precondition(s.messages.count == 2 && s.messages[1].text == "中文 English reply")
        precondition(s.messages[0].log?.end != nil && s.typing == nil)
        event("transcript_reset")
        event("answer_delta",["text":"temporary"])
        event("progress_delta",["phase":"waiting","message":"Retry"])
        precondition(!s.messages.contains(where:{$0.provisional}))
        event("transcript_delta",["restored":true,"item":["role":"agent","text":"Saved answer","item_type":"markdown"]])
        precondition(s.messages.last?.text == "Saved answer" && s.typing == nil)
        var t = Typing(lineID:UUID(),turn:1)
        t.pending = "汉A\u{301}文"
        t.tick()
        precondition(t.displayed == "汉")
        t.tick()
        precondition(t.displayed == "汉A\u{301}")
        t.commit("corrected")
        precondition(t.displayed == "corrected")
        print("Session rendering and activity tests passed")
    }
}
