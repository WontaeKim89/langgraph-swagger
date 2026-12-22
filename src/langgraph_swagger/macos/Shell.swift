// LangGraph Swagger.app: a native window (WKWebView) around the `lgs app` server.
//
// Why native: a browser page can neither show a folder dialog nor learn the absolute
// path of a folder dropped on it. Here NSOpenPanel and AppKit drag-and-drop (onto the
// window or the Dock icon) give real paths, handed to the page as a `lgs:open` event.
// The page also gets `window.lgsNative.pickFolder(prompt)` (a Promise of a path or null).
//
// Built by `lgs make-app --native` (swiftc, CI on a macOS runner); Resources/bootstrap.sh
// installs uv + the package on first launch and starts the server (`bootstrap.sh serve`).
import Cocoa
import WebKit

// After an update `open` starts this app with the old server's environment, and macOS garbles non-ASCII letters in it:
// a HOME that is no folder is replaced by the account's own (bootstrap.sh, started from here, gets the same one).
let home: String = {
    if let h = ProcessInfo.processInfo.environment["HOME"], isDir(h) { return h }
    let h = getpwuid(getuid()).map { String(cString: $0.pointee.pw_dir) } ?? NSHomeDirectory()
    setenv("HOME", h, 1)
    return h
}()
let support = URL(fileURLWithPath: home).appendingPathComponent("Library/Application Support/langgraph-swagger")

func log(_ msg: String) {
    let f = DateFormatter()
    f.dateFormat = "yyyy-MM-dd HH:mm:ss"
    let line = "[\(f.string(from: Date()))] shell: \(msg)\n"
    let url = support.appendingPathComponent("app.log")
    if let h = try? FileHandle(forWritingTo: url) {
        h.seekToEndOfFile()
        h.write(line.data(using: .utf8)!)
        try? h.close()
    } else {
        try? line.write(to: url, atomically: true, encoding: .utf8)
    }
}

func isDir(_ path: String) -> Bool {
    var d: ObjCBool = false
    return FileManager.default.fileExists(atPath: path, isDirectory: &d) && d.boolValue
}

let bridgeJS = """
window.lgsNative = {
  version: 1,
  pickFolder: (prompt) => window.webkit.messageHandlers.lgs.postMessage({cmd: "pick", prompt: prompt || ""}),
  setRecents: (items) => window.webkit.messageHandlers.lgs.postMessage({cmd: "recents", items: items || []}),
};
"""

func page(_ title: String, _ body: String) -> String {
    """
    <!doctype html><meta charset="utf-8"><style>
    :root { color-scheme: light dark; font: 14px -apple-system, system-ui, sans-serif; }
    body { margin: 0; height: 100vh; display: grid; place-items: center; color: #6b7280; }
    h2 { color: CanvasText; font-size: 18px; margin: 0 0 6px; } div { text-align: center; max-width: 520px; }
    code { font-size: 12px; } </style><div><h2>\(title)</h2><p>\(body)</p></div>
    """
}

/// Folders dropped on the window go to the page with their real paths.
final class DropWebView: WKWebView {
    var onDrop: (([String]) -> Void)?

    private func fileURLs(_ info: NSDraggingInfo) -> [URL] {
        let opts: [NSPasteboard.ReadingOptionKey: Any] = [.urlReadingFileURLsOnly: true]
        return info.draggingPasteboard.readObjects(forClasses: [NSURL.self], options: opts) as? [URL] ?? []
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        let op = super.draggingEntered(sender)  // the page still draws its drop highlight
        return fileURLs(sender).isEmpty ? op : .copy
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        let op = super.draggingUpdated(sender)
        return fileURLs(sender).isEmpty ? op : .copy
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let urls = fileURLs(sender)
        if urls.isEmpty { return super.performDragOperation(sender) }
        onDrop?(urls.map { $0.path })
        return true
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate,
    WKScriptMessageHandlerWithReply, WKNavigationDelegate, WKUIDelegate
{
    var window: NSWindow!
    var web: DropWebView!
    var server: URL?
    var ready = false
    var pending: [(String, String)] = []  // (path, via) that arrived before the page was ready
    var recents: [(name: String, path: String)] = []
    let recentMenu = NSMenu(title: "최근 프로젝트")
    let boot = Bundle.main.path(forResource: "bootstrap", ofType: "sh") ?? ""

    // ------------------------------------------------------------------ launch
    func applicationWillFinishLaunching(_ note: Notification) {
        NSApp.mainMenu = makeMenu()
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        let config = WKWebViewConfiguration()
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "lgs")
        config.userContentController.addUserScript(
            WKUserScript(source: bridgeJS, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = DropWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.onDrop = { [weak self] paths in paths.forEach { self?.deliver($0, via: "drop-window") } }

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1440, height: 920),
            styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "LangGraph Swagger"
        window.minSize = NSSize(width: 760, height: 520)
        window.contentView = web
        window.delegate = self
        if !window.setFrameUsingName("main") { window.center() }
        window.setFrameAutosaveName("main")  // size and place come back next launch
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        web.loadHTMLString(page("LangGraph Swagger 를 시작하는 중", "처음 실행이면 설치 때문에 1분 정도 걸립니다."), baseURL: nil)
        startServer()
    }

    func startServer() {
        log("starting server (bootstrap serve)")
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = [self.boot, "serve"]
            let out = Pipe()
            p.standardOutput = out
            p.standardError = FileHandle.nullDevice
            var url: URL?
            do {
                try p.run()
                let data = out.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                let last = String(decoding: data, as: UTF8.self)
                    .split(separator: "\n").last.map(String.init) ?? ""
                url = URL(string: last.trimmingCharacters(in: .whitespaces))
            } catch {
                log("bootstrap failed to run: \(error)")
            }
            DispatchQueue.main.async {
                guard let url = url, url.scheme == "http" else {
                    log("server did not start")
                    let logPath = support.appendingPathComponent("app.log").path
                    self.web.loadHTMLString(
                        page("서버를 시작하지 못했습니다", "로그: <code>\(logPath)</code><br>앱을 종료한 뒤 다시 실행하세요."),
                        baseURL: nil)
                    return
                }
                log("server at \(url.absoluteString)")
                self.server = url
                self.web.load(URLRequest(url: url))
            }
        }
    }

    // ------------------------------------------------------------------ folders in
    /// Hand a folder to the page (queued until the page has loaded).
    func deliver(_ path: String, via: String) {
        log("\(via): \(path)")
        guard ready else { pending.append((path, via)); return }
        let detail: [String: Any] = ["path": path, "via": via, "dir": isDir(path)]
        guard let json = try? JSONSerialization.data(withJSONObject: detail),
            let s = String(data: json, encoding: .utf8)
        else { return }
        web.evaluateJavaScript("window.dispatchEvent(new CustomEvent('lgs:open', {detail: \(s)}))")
        window.makeKeyAndOrderFront(nil)
    }

    /// Dock icon drop, Finder "Open With", `open -a "LangGraph Swagger" <folder>`.
    func application(_ app: NSApplication, open urls: [URL]) {
        urls.filter { $0.isFileURL }.forEach { deliver($0.path, via: "drop-dock") }
        // lgs://open?repo=…&sha=…&ref=…&thread=… (a map comment link): the page finds the repo
        urls.filter { $0.scheme == "lgs" }.forEach { deliver($0.absoluteString, via: "link") }
    }

    func choose(_ prompt: String, _ done: @escaping (String?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.message = prompt
        panel.prompt = "열기"
        if let last = recents.first {  // start next to the last project, not in ~/Documents
            panel.directoryURL = URL(fileURLWithPath: last.path).deletingLastPathComponent()
        }
        panel.beginSheetModal(for: window) { resp in
            done(resp == .OK ? panel.url?.path : nil)
        }
    }

    @objc func openFolder(_ sender: Any?) {
        choose("LangGraph 프로젝트 폴더를 선택하세요") { path in
            if let path = path { self.deliver(path, via: "picker-menu") } else { log("picker-menu: cancelled") }
        }
    }

    @objc func openRecent(_ item: NSMenuItem) {
        if let path = item.representedObject as? String { deliver(path, via: "recent-menu") }
    }

    // ------------------------------------------------------------------ page → native
    func userContentController(
        _ ucc: WKUserContentController, didReceive message: WKScriptMessage,
        replyHandler: @escaping (Any?, String?) -> Void
    ) {
        let body = message.body as? [String: Any] ?? [:]
        switch body["cmd"] as? String {
        case "pick":
            let prompt = body["prompt"] as? String ?? ""
            log("picker-page: open")
            choose(prompt.isEmpty ? "폴더를 선택하세요" : prompt) { path in
                log("picker-page: \(path ?? "cancelled")")
                replyHandler(path ?? NSNull(), nil)
            }
        case "recents":
            let items = body["items"] as? [[String: Any]] ?? []
            recents = items.compactMap {
                guard let n = $0["name"] as? String, let p = $0["path"] as? String else { return nil }
                return (n, p)
            }
            replyHandler(true, nil)
        default:
            replyHandler(nil, "unknown command")
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let server = server, webView.url?.host == server.host else { return }
        ready = true
        let queued = pending
        pending = []
        queued.forEach { deliver($0.0, via: $0.1) }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        log("web content process ended; reloading")
        ready = false
        if let server = server { webView.load(URLRequest(url: server)) }
    }

    // Only the app's own pages load here; every other link opens in the default browser
    // (or its app: vscode://, mailto:).
    func webView(
        _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        let local = ["about", "data", "blob"].contains(url.scheme ?? "")
            || (url.scheme == "http" && url.host == server?.host && url.port == server?.port)
        if local || server == nil {
            decisionHandler(.allow)
        } else {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
        }
    }

    // target=_blank and window.open(): the default browser
    func webView(
        _ webView: WKWebView, createWebViewWith config: WKWebViewConfiguration,
        for action: WKNavigationAction, windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    func webViewDidClose(_ webView: WKWebView) {  // the page's 종료 button calls window.close()
        window.close()
    }

    func webView(
        _ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void
    ) {
        let a = NSAlert()
        a.messageText = message
        a.runModal()
        completionHandler()
    }

    func webView(
        _ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void
    ) {
        let a = NSAlert()
        a.messageText = message
        a.addButton(withTitle: "확인")
        a.addButton(withTitle: "취소")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }

    // ------------------------------------------------------------------ quit
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ note: Notification) {
        log("quit: stopping the server")
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [boot, "stop"]
        try? p.run()
        p.waitUntilExit()
    }

    // ------------------------------------------------------------------ menu
    func menuNeedsUpdate(_ menu: NSMenu) {  // 최근 프로젝트, from the page's last state
        menu.removeAllItems()
        if recents.isEmpty {
            let none = NSMenuItem(title: "없음", action: nil, keyEquivalent: "")
            none.isEnabled = false
            menu.addItem(none)
        }
        for r in recents.prefix(15) {
            let item = NSMenuItem(title: r.name, action: #selector(openRecent(_:)), keyEquivalent: "")
            item.toolTip = r.path
            item.representedObject = r.path
            item.target = self
            menu.addItem(item)
        }
    }

    func makeMenu() -> NSMenu {
        let main = NSMenu()
        func sub(_ title: String, _ items: [NSMenuItem]) {
            let top = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            let m = NSMenu(title: title)
            items.forEach { m.addItem($0) }
            top.submenu = m
            main.addItem(top)
        }
        func item(_ t: String, _ a: Selector?, _ k: String, _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = NSMenuItem(title: t, action: a, keyEquivalent: k)
            i.keyEquivalentModifierMask = mods
            return i
        }
        let name = "LangGraph Swagger"
        sub(name, [
            item("\(name) 정보", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""),
            .separator(),
            item("\(name) 가리기", #selector(NSApplication.hide(_:)), "h"),
            item("기타 가리기", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("모두 보기", #selector(NSApplication.unhideAllApplications(_:)), ""),
            .separator(),
            item("\(name) 종료", #selector(NSApplication.terminate(_:)), "q"),
        ])
        let open = item("폴더 열기…", #selector(openFolder(_:)), "o")
        open.target = self
        let recent = NSMenuItem(title: "최근 프로젝트", action: nil, keyEquivalent: "")
        recentMenu.delegate = self
        recent.submenu = recentMenu
        sub("파일", [open, recent, .separator(), item("창 닫기", #selector(NSWindow.performClose(_:)), "w")])
        sub("편집", [
            item("실행 취소", Selector(("undo:")), "z"),
            item("실행 복귀", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("오려두기", #selector(NSText.cut(_:)), "x"),
            item("복사하기", #selector(NSText.copy(_:)), "c"),
            item("붙여넣기", #selector(NSText.paste(_:)), "v"),
            item("전체 선택", #selector(NSText.selectAll(_:)), "a"),
        ])
        sub("윈도우", [
            item("최소화", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("확대/축소", #selector(NSWindow.performZoom(_:)), ""),
        ])
        return main
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
