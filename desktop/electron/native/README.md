# macOS Computer Use for oggi

This native executable runs as one child process per session. Commands and replies use UTF-8 JSON lines on stdin and stdout. The host owns authorization, one request at a time, process lifetime, cancellation and timeouts. No service, shared socket, MCP server, model client, installer or other application's signing identity is required.

## Build

Build on macOS with the Apple Swift 6 toolchain and macOS SDK. The deployment target is macOS 14. This example assumes the repository root and an existing output directory.

```sh
xcrun swiftc -swift-version 6 -parse-as-library -O -target arm64-apple-macosx14.0 \
  desktop/electron/native/*.swift -o "$OUTPUT_DIR/oggi-computer-use"
```

Sign this executable as part of oggi using the application's own packaging process. Include LICENSE.deepseek and LICENSE.cua-driver with the distribution. Test the packaged executable from the actual host. macOS can attribute accessibility and screen recording access to a different process in a developer shell. Code signing changes may require renewed permission. The upstream PID and window routes use private SkyLight symbols. Support on future macOS releases and App Store eligibility need separate verification.

## Protocol

* `permissions` checks accessibility, screenCapture and sessionLocked without prompting. The local settings UI can explicitly send `requestPermission` with `permission` set to `accessibility` or `screenCapture`. Keep this operation out of the model's tool schema.
* `list` enumerates running applications. `open` selects an app by name, bundle ID, absolute app path or running PID as a string, and can launch an installed app. Pass `title` or a string `window_id` to select a window. `windows` lists the selected app's windows. The driver prefers background input. Restoring a hidden window may briefly change focus.
* `observe` refreshes the selected window. `wait` accepts up to 30 seconds and optionally polls for text. `open`, `observe`, `wait`, `screenshot` and successful input return a new `snapshot`. Use only its current `ref` values and window-local logical coordinates, measured from the top left. Rectangles are [x, y, width, height]. The underlying accessibility tree is provided as text. Structured control IDs start with e and Vision OCR IDs with o.
* `click` takes a ref or x,y, with optional double. `type` replaces an editable value by default. Set replace to false to append to a writable field. A keyboard fallback needs focus on the target and inserts at the active selection. `key` accepts a chord such as command+shift+z. `select` can select exact text on a native text control or activate a visible choice. `scroll` takes a direction and up to 10 native lines. `drag` accepts x,y,to_x,to_y. All input requires the latest snapshot and consumes it. Failures during or after input may follow partial effects. Inspect fresh state before deciding how to continue.
* Window capture is requested by `screenshot` or the screenshot flag. OCR runs locally on request or automatically when the accessibility tree is sparse and capture is allowed. Set ocr to false to disable automatic OCR. The optional region rectangle is in window points. Returned pixelWidth and pixelHeight describe the PNG, whose longest edge is at most 1600 pixels. OCR results on a window have window-relative bounds. The host-only `ocrPNG` operation reads a base64 PNG, returns text and items in original image coordinates, and requires no target.
* The driver omits recognized protected controls and suppresses window capture when it detects them. Custom-drawn controls and images may lack security metadata. The host must avoid sensitive screens, handle secret input manually and exclude screenshots from logs.
* External input to the selected window causes a `takeover` error. The event tap uses metadata only. Where the tap is unavailable, the foreground fallback checks recent input before dispatch. Resume with a new user instruction and `observe` with resume set to true. `close` or EOF releases the child without quitting the selected app.

## Provenance

The implementation uses [DeepSeek Harness's macOS native helper](https://github.com/deepseek-ai/deepseek-harness/tree/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/computer-use/cua-macos/native) under MIT. Its [upstream record](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/computer-use/cua-macos/native/upstream.json) documents adaptations of [Cua Driver](https://github.com/trycua/cua/tree/1b50c02e2d34734f64d2d22f54eb76cc97b4a663) under MIT.

Swift sources from Sources/CuaNative retain the production AX worker, application discovery and authorization, process and window lifetime checks, input and capture paths, and activity handling. Cancellation.swift and SystemInputEvents.swift extract required declarations from Runtime.swift and DesktopInputActivity.swift. The oggi adapter replaces the shared daemon entry point with Main.swift, Actions.swift and Session.swift. Vision.swift adds local OCR. The AX projection and worker filter protected fields and verify input targets. The input monitor cancels the operation on a matching user event. The daemon, IPC proxy, shared server, permissions UI, icons, app cast and companion binaries are omitted.
