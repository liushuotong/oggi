// Bounded line I/O and cooperative termination independent of the AX executor.
import Foundation
import Dispatch
import Darwin

final class CancellationLatch: @unchecked Sendable {
    // Blocking AX calls and synchronous input loops also observe connection cancellation.
    @TaskLocal private static var ignoringCancellation = false
    private let lock = NSLock()
    private var cancelled = false
    func cancel() { lock.withLock { cancelled = true } }
    // An explicit client resume is accepted only between serial requests.
    func resume() { lock.withLock { cancelled = false } }
    func check() throws {
        if Self.ignoringCancellation { return }
        if Task.isCancelled || lock.withLock({ cancelled }) { throw NativeFailure(code: "NATIVE_CANCELLED", message: "Helper operation cancelled") }
    }
    var isCancelled: Bool { lock.withLock { cancelled } }

    /// Run bounded cleanup without aborting on task or connection cancellation.
    static func forCleanup<T>(isolation: isolated (any Actor)? = #isolation,
                              _ body: () async throws -> T) async rethrows -> T {
        try await $ignoringCancellation.withValue(true, operation: body, isolation: isolation)
    }

    /// Wait between polls, completing after cancellation inside `forCleanup`.
    func pause(milliseconds: Int) async throws {
        try check()
        if Self.ignoringCancellation {
            await pauseIgnoringCancellation(milliseconds: milliseconds)
        } else {
            do { try await Task.sleep(for: .milliseconds(milliseconds)) }
            catch is CancellationError { try check() }
        }
    }
}

/// Sleep that completes after task cancellation, for bounded cleanup of requests already sent.
func pauseIgnoringCancellation(milliseconds: Int) async {
    await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
        DispatchQueue.global().asyncAfter(deadline: .now() + .milliseconds(milliseconds)) { continuation.resume() }
    }
}
