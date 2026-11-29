import Cocoa
import WebKit
import UniformTypeIdentifiers

final class SaveImageBridge: NSObject, WKScriptMessageHandler {
    weak var parentWindow: NSWindow?

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "saveImage",
              let dict = message.body as? [String: String],
              let filename = dict["filename"],
              let dataUrl = dict["dataUrl"],
              let commaIdx = dataUrl.firstIndex(of: ",") else { return }

        let base64Str = String(dataUrl[dataUrl.index(after: commaIdx)...])
        guard let pngData = Data(base64Encoded: base64Str) else { return }

        let panel = NSSavePanel()
        panel.nameFieldStringValue = filename
        panel.allowedContentTypes = [.png]
        panel.canCreateDirectories = true

        let handler: (NSApplication.ModalResponse) -> Void = { resp in
            if resp == .OK, let url = panel.url {
                try? pngData.write(to: url)
            }
        }
        if let win = parentWindow {
            panel.beginSheetModal(for: win, completionHandler: handler)
        } else {
            handler(panel.runModal())
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var webView: WKWebView!
    var backendProcess: Process?
    let saveBridge = SaveImageBridge()
    let port: Int = 8429

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.appearance = NSAppearance(named: .darkAqua)
        setupMainMenu()

        let screenRect = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1480, height: 920)
        let w = min(1560.0, screenRect.width * 0.94)
        let h = min(960.0, screenRect.height * 0.92)
        let winRect = NSRect(
            x: screenRect.origin.x + (screenRect.width - w) * 0.5,
            y: screenRect.origin.y + (screenRect.height - h) * 0.5,
            width: w,
            height: h
        )

        window = NSWindow(
            contentRect: winRect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = "Grooved — Golf Swing Studio"
        window.titlebarAppearsTransparent = true
        window.backgroundColor = NSColor(calibratedRed: 0.027, green: 0.043, blue: 0.078, alpha: 1.0)
        window.minSize = NSSize(width: 1100, height: 700)

        let contentController = WKUserContentController()
        saveBridge.parentWindow = window
        contentController.add(saveBridge, name: "saveImage")

        let config = WKWebViewConfiguration()
        config.userContentController = contentController
        config.mediaTypesRequiringUserActionForPlayback = []

        webView = WKWebView(frame: window.contentView!.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.uiDelegate = self
        webView.navigationDelegate = self
        webView.setValue(false, forKey: "drawsBackground")

        // Instant sleek splash screen while embedded Python server spins up
        let splashHTML = """
        <!DOCTYPE html><html><body style="margin:0;height:100vh;background:#070b14;color:#f8fafc;font-family:-apple-system,sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;">
          <div style="width:58px;height:58px;border-radius:16px;background:linear-gradient(135deg,#10b981,#0284c7);display:grid;place-items:center;font-size:30px;box-shadow:0 10px 30px rgba(16,185,129,0.35);">⛳</div>
          <div style="font-size:20px;font-weight:700;letter-spacing:-0.02em;">Grooved</div>
          <div style="font-size:13px;color:#94a3b8;">Starting Apple Silicon Vision Studio...</div>
        </body></html>
        """
        webView.loadHTMLString(splashHTML, baseURL: nil)

        // Add subtle top inset so content clears macOS window traffic lights cleanly
        let container = NSView(frame: window.contentView!.bounds)
        container.autoresizingMask = [.width, .height]
        let topBarHeight: CGFloat = 28.0
        webView.frame = NSRect(x: 0, y: 0, width: container.bounds.width, height: container.bounds.height - topBarHeight)
        container.addSubview(webView)
        window.contentView = container

        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        startBackendServer()
        pollUntilServerReady(attemptsLeft: 60)
    }

    private func resolvePaths() -> (resourceRoot: String, dataDir: String, samplesDir: String, pythonBin: String) {
        let bundleRes = Bundle.main.resourcePath ?? ""
        let bundleParent = URL(fileURLWithPath: Bundle.main.bundlePath).deletingLastPathComponent().path

        // Prefer bundled resources inside Grooved.app/Contents/Resources if present
        let resourceRoot: String
        if FileManager.default.fileExists(atPath: (bundleRes as NSString).appendingPathComponent("backend/server.py")) {
            resourceRoot = bundleRes
        } else {
            resourceRoot = bundleParent
        }

        // If Grooved.app sits inside a workspace with an existing ./data folder, share it seamlessly;
        // otherwise store swings cleanly in ~/Library/Application Support/Grooved/data
        let siblingData = (bundleParent as NSString).appendingPathComponent("data")
        let dataDir: String
        if FileManager.default.fileExists(atPath: siblingData) {
            dataDir = siblingData
        } else {
            let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            let dir = appSupport.appendingPathComponent("Grooved/data").path
            try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
            dataDir = dir
        }

        let siblingSamples = (bundleParent as NSString).appendingPathComponent("sample_videos")
        let samplesDir = FileManager.default.fileExists(atPath: siblingSamples)
            ? siblingSamples
            : (resourceRoot as NSString).appendingPathComponent("sample_videos")

        let pythonCandidates = ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
        let pythonBin = pythonCandidates.first { FileManager.default.isExecutableFile(atPath: $0) } ?? "/usr/bin/python3"

        return (resourceRoot, dataDir, samplesDir, pythonBin)
    }

    private func startBackendServer() {
        let paths = resolvePaths()
        let serverScript = (paths.resourceRoot as NSString).appendingPathComponent("backend/server.py")
        let engineBin = (paths.resourceRoot as NSString).appendingPathComponent("engine/swing_vision")

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: paths.pythonBin)
        proc.arguments = [serverScript, "--port", "\(port)"]

        var env = ProcessInfo.processInfo.environment
        let extraPath = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PATH"] = extraPath + (env["PATH"].map { ":\($0)" } ?? "")
        env["GROOVED_RESOURCE_ROOT"] = paths.resourceRoot
        env["GROOVED_ENGINE_BIN"] = engineBin
        env["GROOVED_DATA_DIR"] = paths.dataDir
        env["GROOVED_SAMPLES_DIR"] = paths.samplesDir
        proc.environment = env

        try? proc.run()
        backendProcess = proc
    }

    private func pollUntilServerReady(attemptsLeft: Int) {
        guard attemptsLeft > 0 else { return }
        let url = URL(string: "http://127.0.0.1:\(port)/api/swings")!
        let task = URLSession.shared.dataTask(with: url) { [weak self] _, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode == 200 {
                DispatchQueue.main.async {
                    guard let self = self else { return }
                    self.webView.load(URLRequest(url: URL(string: "http://127.0.0.1:\(self.port)/")!))
                }
            } else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                    self?.pollUntilServerReady(attemptsLeft: attemptsLeft - 1)
                }
            }
        }
        task.resume()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let proc = backendProcess, proc.isRunning {
            proc.terminate()
        }
    }

    // MARK: - Native Finder File Upload Panel (<input type="file" multiple>)
    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.allowedContentTypes = [.mpeg4Movie, .quickTimeMovie, .movie, .audiovisualContent]
        panel.message = "Select slow-motion OnForm golf swing videos (.mov / .mp4)"
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    // MARK: - Native JS Dialogs (Rename / Confirm / Alert)
    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "Grooved"
        alert.informativeText = message
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "Confirm Action"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { resp in
            completionHandler(resp == .alertFirstButtonReturn)
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptTextInputPanelWithPrompt prompt: String,
        defaultText: String?,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (String?) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = prompt
        alert.addButton(withTitle: "Save")
        alert.addButton(withTitle: "Cancel")
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        input.stringValue = defaultText ?? ""
        alert.accessoryView = input
        alert.beginSheetModal(for: window) { resp in
            completionHandler(resp == .alertFirstButtonReturn ? input.stringValue : nil)
        }
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Grooved", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "Hide Grooved", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Quit Grooved", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenuItem.submenu = appMenu

        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "View")
        let reloadItem = NSMenuItem(title: "Reload Studio", action: #selector(reloadWebView), keyEquivalent: "r")
        reloadItem.target = self
        viewMenu.addItem(reloadItem)
        viewMenu.addItem(withTitle: "Toggle Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        viewMenuItem.submenu = viewMenu

        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowMenuItem.submenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    @objc private func reloadWebView() {
        webView.reload()
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
