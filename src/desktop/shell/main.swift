// cbrowser desktop window shell.
//
// A minimal AppKit + WKWebView host. It starts the bundled Python control
// hub as a child process, waits for the `CBROWSER_DESKTOP_READY <port>`
// handshake line on stdout, then loads the same-origin frontend from the
// loopback listener. No Docker, no Electron and no third-party UI runtime.

import AppKit
import Foundation
import WebKit

private let readyPrefix = "CBROWSER_DESKTOP_READY "
private let maxLoadAttempts = 60

/// Redact credential shapes before any text reaches a user-visible alert.
/// Mirrors the Python redactor closely enough for stderr diagnostics; the
/// alarm is never a place to display a proxy password, cookie or token.
private func redactSecrets(_ text: String) -> String {
    let rules: [(String, String)] = [
        (#"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"#, "Bearer <redacted>"),
        (#"(?i)basic\s+[A-Za-z0-9+/=]+"#, "Basic <redacted>"),
        (#"(?i)cbrowser_session=[^;\s"',]+"#, "cbrowser_session=<redacted>"),
        (#"(?i)cbrowser_csrf=[^;\s"',]+"#, "cbrowser_csrf=<redacted>"),
        (
            #"(?i)\b(token|password|passwd|secret|api[_-]?key|authorization)\s*[:=]\s*("[^"]*"|'[^']*'|[^\s,;"'}]+)"#,
            "<redacted>"
        ),
        (#"[A-Za-z][A-Za-z0-9+.-]*://[^/@\s:]+(?::[^/@\s]*)?@"#, "<redacted>@"),
        (#"(/Users/|/home/)[^/\s]+"#, "<home>"),
    ]
    var output = text
    for (pattern, replacement) in rules {
        output = output.replacingOccurrences(
            of: pattern,
            with: replacement,
            options: [.regularExpression, .caseInsensitive]
        )
    }
    return output
}

final class DesktopAppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var backend: Process?
    private var stdoutPipe: Pipe?
    private var stderrPipe: Pipe?
    private var stdoutBuffer = ""
    private var stderrRaw = ""
    private let stderrLock = NSLock()
    private var baseURL: URL?
    private var loadAttempts = 0
    private var terminating = false
    private var credentialPath: String?
    private var statusItem: NSStatusItem?
    private var firstRun = false
    private var firstRunNoticeShown = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        installMenu()
        installStatusItem()
        makeWindow()
        startBackend()
    }

    private func installStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = item.button {
            // Bundled 18pt template image (falls back to an SF Symbol when the
            // resource is missing, e.g. running the shell unbundled).
            var image = Bundle.main.image(forResource: "menubar-template")
            if image == nil {
                image = NSImage(systemSymbolName: "fingerprint", accessibilityDescription: appDisplayName)
            }
            image?.size = NSSize(width: 18, height: 18)
            image?.isTemplate = true
            button.image = image
            button.toolTip = appDisplayName
        }
        let menu = NSMenu()
        let restartItem = NSMenuItem(title: "重启", action: #selector(restartApplication(_:)), keyEquivalent: "")
        restartItem.target = self
        menu.addItem(restartItem)
        let quitItem = NSMenuItem(title: "退出", action: #selector(quitApplication(_:)), keyEquivalent: "")
        quitItem.target = self
        menu.addItem(quitItem)
        item.menu = menu
        statusItem = item
    }

    @objc private func quitApplication(_ sender: Any?) {
        NSApp.terminate(nil)
    }

    @objc private func restartApplication(_ sender: Any?) {
        // Schedule the relaunch before terminating: a detached helper
        // survives this process, waits for the backend to release its port,
        // then opens a fresh instance (`open -n` bypasses activation reuse).
        let bundlePath = Bundle.main.bundlePath
        let helper = Process()
        helper.executableURL = URL(fileURLWithPath: "/bin/sh")
        helper.arguments = ["-c", "sleep 1; exec /usr/bin/open -n '\(bundlePath)'"]
        do {
            try helper.run()
        } catch {
            NSLog("restart helper failed: \(error.localizedDescription)")
            return
        }
        NSApp.terminate(nil)
    }


    private var appDisplayName: String {
        (Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String)
            ?? (Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String)
            ?? "CBrowser"
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        terminating = true
        stopBackend()
    }

    private func installMenu() {
        let mainMenu = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(
            NSMenuItem(
                title: "Quit \(appDisplayName)",
                action: #selector(NSApplication.terminate(_:)),
                keyEquivalent: "q"
            )
        )
        appItem.submenu = appMenu
        mainMenu.addItem(appItem)
        // Standard Edit menu: AppKit matches hardware key equivalents
        // (Cmd+V etc.) against mainMenu before sending the action to
        // the first responder. Without these items the WKWebView has
        // no route for paste/copy/cut into its text fields (t0362).
        // Items keep a nil target so actions follow the responder
        // chain to the focused field.
        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(NSMenuItem(title: "Undo", action: #selector(UndoManager.undo), keyEquivalent: "z"))
        editMenu.addItem(NSMenuItem(title: "Redo", action: #selector(UndoManager.redo), keyEquivalent: "Z"))
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(NSMenuItem(title: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x"))
        editMenu.addItem(NSMenuItem(title: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c"))
        editMenu.addItem(NSMenuItem(title: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v"))
        editMenu.addItem(NSMenuItem(title: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a"))
        editItem.submenu = editMenu
        mainMenu.addItem(editItem)
        NSApp.mainMenu = mainMenu
    }

    private func makeWindow() {
        let frame = NSRect(x: 0, y: 0, width: 1280, height: 860)
        window = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = appDisplayName
        window.center()

        webView = WKWebView(frame: frame)
        webView.navigationDelegate = self
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        webView.loadHTMLString(
            "<html><body style='font-family:-apple-system;padding:24px'>Starting \(appDisplayName)…</body></html>",
            baseURL: nil
        )
    }

    private func resourceURL() -> URL? {
        if let url = Bundle.main.resourceURL {
            return url
        }
        // Running the binary outside a bundle (debug builds) keeps the
        // Resources directory next to the executable.
        return Bundle.main.bundleURL
    }

    private func startBackend() {
        guard let resources = resourceURL() else {
            fail("Bundled resources directory is missing.")
            return
        }
        let python = resources.appendingPathComponent("python/bin/python3")
        let backendDir = resources.appendingPathComponent("backend")
        let staticDir = resources.appendingPathComponent("static")
        let envDataRoot = ProcessInfo.processInfo.environment["CBROWSER_DESKTOP_DATA_ROOT"]
            .flatMap { $0.isEmpty ? nil : ($0 as NSString).expandingTildeInPath }
        let dataRoot = envDataRoot.map { URL(fileURLWithPath: $0) }
            ?? FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Application Support/cbrowser")
        let explicitPasswordPath = ProcessInfo.processInfo.environment["CBROWSER_ADMIN_PASSWORD_FILE"]
            .flatMap { $0.isEmpty ? nil : ($0 as NSString).expandingTildeInPath }
        let credential = dataRoot.appendingPathComponent("auth/admin_password")
        let hasExplicitPasswordFile = explicitPasswordPath.map {
            FileManager.default.isReadableFile(atPath: $0)
        } ?? false
        firstRun = !hasExplicitPasswordFile && !FileManager.default.fileExists(atPath: credential.path)
        credentialPath = credential.path
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            fail("Bundled Python runtime is missing: \(python.path)")
            return
        }

        let process = Process()
        process.executableURL = python
        // -B / PYTHONDONTWRITEBYTECODE keeps first-run bytecode caches from
        // appearing inside the signed bundle (which would invalidate the
        // adhoc signature seal).
        var arguments = [
            "-B", "-m", "cbrowser.next_core.cli", "serve", "--desktop",
            "--static-dir", staticDir.path,
        ]
        if let host = Bundle.main.object(forInfoDictionaryKey: "CBrowserHost") as? String {
            arguments.append(contentsOf: ["--host", host])
        }
        process.arguments = arguments

        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONPATH"] = backendDir.path
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["CBROWSER_DESKTOP_STATIC_DIR"] = staticDir.path
        if let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String {
            environment["CBROWSER_APP_VERSION"] = version
        }
        process.environment = environment

        let outPipe = Pipe()
        let errPipe = Pipe()
        let stderrEOF = DispatchSemaphore(value: 0)
        process.standardOutput = outPipe
        process.standardError = errPipe
        stdoutPipe = outPipe
        stderrPipe = errPipe
        backend = process

        outPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            if let text = String(data: data, encoding: .utf8) {
                DispatchQueue.main.async { self?.consumeStdout(text) }
            }
        }
        errPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                stderrEOF.signal()
                return
            }
            if let text = String(data: data, encoding: .utf8) {
                self?.consumeStderr(text)
            }
        }
        process.terminationHandler = { [weak self] proc in
            _ = stderrEOF.wait(timeout: .now() + .milliseconds(250))
            outPipe.fileHandleForReading.readabilityHandler = nil
            errPipe.fileHandleForReading.readabilityHandler = nil
            guard let self else { return }
            let tail = self.redactedStderrTail()
            DispatchQueue.main.async {
                guard !self.terminating else { return }
                self.fail("Backend exited with status \(proc.terminationStatus).\n\(tail)")
            }
        }

        do {
            try process.run()
        } catch {
            fail("Unable to start the bundled backend: \(error.localizedDescription)")
        }
    }

    private func consumeStdout(_ text: String) {
        stdoutBuffer += text
        while let newline = stdoutBuffer.firstIndex(of: "\n") {
            let line = String(stdoutBuffer[..<newline])
            stdoutBuffer = String(stdoutBuffer[stdoutBuffer.index(after: newline)...])
            guard line.hasPrefix(readyPrefix) else { continue }
            let portText = line.dropFirst(readyPrefix.count).trimmingCharacters(in: .whitespaces)
            if let port = Int(portText) {
                load(port: port)
            }
        }
    }

    private func consumeStderr(_ text: String) {
        stderrLock.lock()
        defer { stderrLock.unlock() }
        stderrRaw += text
        // Redact before trimming so a secret split across read chunks or the
        // 4000-char alert boundary cannot lose its key/Bearer prefix.
        if stderrRaw.count > 32768 {
            stderrRaw = String(redactSecrets(stderrRaw).suffix(16384))
        }
    }

    private func redactedStderrTail() -> String {
        stderrLock.lock()
        defer { stderrLock.unlock() }
        return String(redactSecrets(stderrRaw).suffix(4000))
    }

    private func load(port: Int) {
        guard let url = URL(string: "http://127.0.0.1:\(port)/") else { return }
        baseURL = url
        loadAttempts = 0
        webView.load(URLRequest(url: url))
        if firstRun && !firstRunNoticeShown {
            firstRunNoticeShown = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { [weak self] in
                self?.showFirstRunNotice()
            }
        }
    }

    /// Point first-run users at the generated credential file. Only the path
    /// is shown; the secret itself never enters the UI or a log.
    private func showFirstRunNotice() {
        guard let path = credentialPath else { return }
        let alert = NSAlert()
        alert.alertStyle = .informational
        alert.messageText = "Administrator password"
        alert.informativeText = """
        An administrator password was generated for this Mac and stored at:

        \(path)

        Open that file once, sign in with the password, then keep it safe.
        The app never displays the password itself.
        """
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }

    private func stopBackend() {
        stdoutPipe?.fileHandleForReading.readabilityHandler = nil
        stderrPipe?.fileHandleForReading.readabilityHandler = nil
        if let process = backend, process.isRunning {
            process.terminate()
        }
        backend = nil
    }

    private func fail(_ message: String) {
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "\(appDisplayName) failed to start"
        alert.informativeText = redactSecrets(message)
        alert.runModal()
        NSApp.terminate(nil)
    }

    // Loading the loopback URL can race the listener's first bind; retry a
    // bounded number of times instead of showing a dead error page.
    func webView(
        _ webView: WKWebView,
        didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        guard let url = baseURL, loadAttempts < maxLoadAttempts else { return }
        loadAttempts += 1
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
            webView.load(URLRequest(url: url))
        }
    }
}

let application = NSApplication.shared
let delegate = DesktopAppDelegate()
application.delegate = delegate
application.setActivationPolicy(.regular)
application.run()
