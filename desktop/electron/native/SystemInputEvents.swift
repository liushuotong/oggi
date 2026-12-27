// Quartz HID activity is desktop-wide. Agent window activity is tracked separately by the shared helper.
import CoreGraphics
import Foundation

/// All connections share the user timestamps displaced by helper posts in the Quartz timers.
final class SystemInputEvents: @unchecked Sendable {
    // The C constant kCGAnyInputEventType is the all-ones value for this Quartz query.
    private static let anyInput = CGEventType(rawValue: UInt32.max)!
    enum Scope: String, Sendable { case all, keyboard }
    private static let keyboardTypes: [CGEventType] = [.keyDown, .keyUp, .flagsChanged]
    private struct Post {
        let through: Double
        let previousUserInput: Double?
    }
    private let lock = NSLock()
    private var posts: [CGEventType: Post] = [:]
    private let now: () -> Double
    private let idleSeconds: (CGEventSourceStateID, CGEventType) -> Double
    private let deliver: (CGEvent) -> Void

    init(now: @escaping () -> Double = { ProcessInfo.processInfo.systemUptime },
         idleSeconds: @escaping (CGEventSourceStateID, CGEventType) -> Double = CGEventSource.secondsSinceLastEventType(_:eventType:),
         deliver: @escaping (CGEvent) -> Void = { $0.post(tap: .cghidEventTap) }) {
        self.now = now
        self.idleSeconds = idleSeconds
        self.deliver = deliver
    }

    func post(_ event: CGEvent) {
        lock.withLock {
            let previous = userInputTime(Self.anyInput)
            let type = event.type
            let keyboard = Self.keyboardTypes.contains(type)
            let previousKey = keyboard ? userInputTime(type) : nil
            event.timestamp = DispatchTime.now().uptimeNanoseconds
            deliver(event)
            let through = now()
            posts[Self.anyInput] = Post(through: through, previousUserInput: previous)
            if keyboard { posts[type] = Post(through: through, previousUserInput: previousKey) }
        }
    }

    private func userInputTime(_ type: CGEventType) -> Double? {
        let start = now()
        let age = idleSeconds(.hidSystemState, type)
        guard age.isFinite, age >= 0 else { return nil }
        // Sampling the clock before the query gives a lower bound on when the input occurred.
        let occurredAt = start - age
        if let post = posts[type], occurredAt <= post.through { return post.previousUserInput }
        return occurredAt
    }

    func idleTime(_ scope: Scope) -> Double? {
        lock.withLock {
            let last: Double?
            switch scope {
            case .all: last = userInputTime(Self.anyInput)
            case .keyboard: last = Self.keyboardTypes.compactMap(userInputTime).max()
            }
            guard let time = last else { return nil }
            return now() - time
        }
    }
}
extension CGEventSource {
    /// Generate Agent input with the login session’s event source.
    static func agentInput() throws -> CGEventSource {
        guard let source = CGEventSource(stateID: .combinedSessionState) else {
            throw NativeFailure(code: "NATIVE_ERROR", message: "Could not create an Agent input event source")
        }
        return source
    }
}
