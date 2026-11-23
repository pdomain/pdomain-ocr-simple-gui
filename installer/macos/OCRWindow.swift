import AppKit
import WebKit

final class OCRWindow: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate, WKDownloadDelegate {
    private let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 1180, height: 820),
        styleMask: [.titled, .closable, .miniaturizable, .resizable],
        backing: .buffered, defer: false
    )
    private let webView = WKWebView()
    private var origin: URL?
    private var starting = false
    private var downloads: [ObjectIdentifier: URL] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        menu.addItem(appItem)
        appItem.submenu = NSMenu()
        appItem.submenu?.addItem(withTitle: "Reconnect to local OCR server", action: #selector(reconnect), keyEquivalent: "r")
        appItem.submenu?.addItem(.separator())
        appItem.submenu?.addItem(
            withTitle: "Quit OCR Simple GUI", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"
        )
        let editItem = NSMenuItem()
        menu.addItem(editItem)
        editItem.submenu = NSMenu(title: "Edit")
        for (title, action, key) in [
            ("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")
        ] {
            editItem.submenu?.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        NSApp.mainMenu = menu

        window.title = "OCR Simple GUI"
        window.minSize = NSSize(width: 420, height: 350)
        window.isReleasedWhenClosed = false
        window.setFrameAutosaveName("OCR Simple GUI")
        window.contentView = webView
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.loadHTMLString(
            "<!doctype html><meta name='color-scheme' content='light dark'><p>Starting the local OCR server…</p>",
            baseURL: nil
        )
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        reconnect()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows visible: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        for temporary in downloads.values {
            try? FileManager.default.removeItem(at: temporary.deletingLastPathComponent())
        }
    }

    @objc private func reconnect() {
        guard !starting else { return }
        guard let command = Bundle.main.object(forInfoDictionaryKey: "OCRDesktopCommand") as? [String],
              command.count == 1, let executable = command.first else {
            showError("The desktop launcher is missing. Reinstall OCR Simple GUI.")
            return
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = ["--native-window-origin"]
        let output = Pipe()
        let errors = Pipe()
        process.standardOutput = output
        process.standardError = errors
        process.standardInput = FileHandle.nullDevice
        starting = true
        process.terminationHandler = { [weak self] child in
            let address = String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            let message = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async {
                guard let self else { return }
                self.starting = false
                guard child.terminationStatus == 0, let url = URL(string: address),
                      url.scheme == "http", url.host == "127.0.0.1", url.port != nil,
                      url.user == nil, url.password == nil else {
                    self.showError(message.isEmpty ? "The local OCR server could not start." : message)
                    return
                }
                self.origin = url
                self.webView.load(URLRequest(url: url))
            }
        }
        do {
            try process.run()
        } catch {
            starting = false
            showError(error.localizedDescription)
        }
    }

    private func showError(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "OCR Simple GUI"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.beginSheetModal(for: window)
    }

    private func isLocal(_ url: URL?) -> Bool {
        guard let origin, let url else { return false }
        return url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port
            && url.user == nil && url.password == nil
    }

    func webView(
        _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = action.request.url else {
            decisionHandler(.cancel)
            return
        }
        let fromLocal = isLocal(action.sourceFrame.request.url)
        if isLocal(url) || (fromLocal && url.scheme == "blob") {
            if action.shouldPerformDownload {
                decisionHandler(.download)
            } else if action.targetFrame == nil {
                decisionHandler(.cancel)
                webView.load(action.request)
            } else {
                decisionHandler(.allow)
            }
        } else if origin == nil && url.absoluteString == "about:blank" {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
            if fromLocal && action.navigationType == .linkActivated && url.scheme == "https" {
                NSWorkspace.shared.open(url)
            }
        }
    }

    func webView(
        _ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        if isLocal(response.response.url) {
            let http = response.response as? HTTPURLResponse
            let disposition = http?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased()
            decisionHandler(response.canShowMIMEType && disposition?.hasPrefix("attachment") != true ? .allow : .download)
        } else {
            decisionHandler(response.response.url?.absoluteString == "about:blank" ? .allow : .cancel)
        }
    }

    func webView(
        _ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void
    ) {
        guard isLocal(frame.request.url) else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        panel.prompt = parameters.allowsDirectories ? "Choose Folder" : "Choose File"
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = !parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(
        _ download: WKDownload, decideDestinationUsing response: URLResponse,
        suggestedFilename: String, completionHandler: @escaping (URL?) -> Void
    ) {
        let filename = (suggestedFilename as NSString).lastPathComponent
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        } catch {
            completionHandler(nil)
            showError(error.localizedDescription)
            return
        }
        let safeName = ["", ".", "..", "/"].contains(filename) ? "OCR download" : filename
        let destination = folder.appendingPathComponent(safeName)
        downloads[ObjectIdentifier(download)] = destination
        completionHandler(destination)
    }

    func downloadDidFinish(_ download: WKDownload) {
        let id = ObjectIdentifier(download)
        guard let temporary = downloads[id] else { return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = temporary.lastPathComponent
        panel.beginSheetModal(for: window) { [weak self] result in
            let files = FileManager.default
            defer {
                self?.downloads.removeValue(forKey: id)
                try? files.removeItem(at: temporary.deletingLastPathComponent())
            }
            guard result == .OK, let destination = panel.url else { return }
            do {
                if files.fileExists(atPath: destination.path) {
                    let replacementDirectory = try files.url(
                        for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: destination, create: true
                    )
                    defer { try? files.removeItem(at: replacementDirectory) }
                    let replacement = replacementDirectory.appendingPathComponent(temporary.lastPathComponent)
                    try files.copyItem(at: temporary, to: replacement)
                    _ = try files.replaceItemAt(destination, withItemAt: replacement)
                } else {
                    try files.moveItem(at: temporary, to: destination)
                }
            } catch {
                self?.showError(error.localizedDescription)
            }
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if let temporary = downloads.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: temporary.deletingLastPathComponent())
        }
        showError(error.localizedDescription)
    }
}

let app = NSApplication.shared
let delegate = OCRWindow()
app.setActivationPolicy(.regular)
app.delegate = delegate
app.run()
