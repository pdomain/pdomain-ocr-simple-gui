import AppKit
import Foundation

final class Setup: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 800, height: 610),
        styleMask: [.titled, .closable, .miniaturizable, .resizable],
        backing: .buffered, defer: false
    )
    private let status = NSTextField(wrappingLabelWithString: "Checking this Mac…")
    private let models = NSButton(checkboxWithTitle: "Download DocTR OCR model files and page layout files during setup", target: nil, action: nil)
    private let doctrRecommendation = NSTextField(wrappingLabelWithString:
        "DocTR is the included, default OCR engine. "
        + "Its models find and read text and are tuned for older book scans. "
        + "Separate machine-learning layout files identify page regions and reading order."
    )
    private let tesseract = NSButton(
        checkboxWithTitle: "Install Tesseract (optional OCR engine)", target: nil, action: nil
    )
    private let tesseractStatus = NSTextField(wrappingLabelWithString: "")
    private let homebrew = NSButton(title: "Install Homebrew…", target: nil, action: nil)
    private let updates = NSButton(checkboxWithTitle: "Automatically check for updates", target: nil, action: nil)
    private let uv = NSButton(checkboxWithTitle: "Also remove uv installed by this setup", target: nil, action: nil)
    private let python = NSButton(checkboxWithTitle: "Also remove the Python runtime installed by this setup", target: nil, action: nil)
    private let progress = NSProgressIndicator()
    private let log = NSTextView()
    private let install = NSButton(title: "Install", target: nil, action: nil)
    private let reveal = NSButton(title: "Show in Finder", target: nil, action: nil)
    private let close = NSButton(title: "Cancel", target: nil, action: nil)
    private enum TesseractAvailability {
        case unchecked, checking, working, homebrewAvailable, homebrewMissing, probeFailed
    }

    private var tesseractAvailability: TesseractAvailability = .unchecked
    private var recheckHomebrewOnActivation = false
    private var running = false
    private var cached = false
    private var removalOptions: Set<String> = []
    private var registryExact = false
    private var registryTokens: [String: String] = [:]
    private var outputApp: URL?
    private let removal = Bundle.main.object(forInfoDictionaryKey: "OCRRemovalCommand") as? [String]
    private var removing: Bool { removal?.count == 2 }
    private var removed = false

    private var worker: URL {
        Bundle.main.resourceURL!.appendingPathComponent("payload/setup-worker.sh")
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title = removing ? "Remove OCR Simple GUI" : "Install OCR Simple GUI"
        window.minSize = NSSize(width: 620, height: 470)
        window.delegate = self
        let title = NSTextField(labelWithString: removing ? "Uninstall OCR Simple GUI" : "OCR Simple GUI Setup")
        if removing {
            install.title = "Uninstall"
            updates.title = "Also remove app data and settings at the listed paths"
            models.title = "Also remove downloaded OCR models at the listed paths"
        }
        title.font = .systemFont(ofSize: 22, weight: .semibold)
        for button in [models, updates] { button.state = removing ? .off : .on; button.isEnabled = false }
        for button in [uv, python] { button.state = .off; button.isEnabled = false }
        tesseract.state = .off
        tesseract.isEnabled = false
        tesseract.target = self
        tesseract.action = #selector(checkTesseract)
        tesseractStatus.isHidden = true
        homebrew.isHidden = true
        homebrew.target = self
        homebrew.action = #selector(installHomebrew)
        install.target = self
        install.action = #selector(begin)
        install.keyEquivalent = "\r"
        install.isEnabled = false
        reveal.target = self
        reveal.action = #selector(showApp)
        reveal.isHidden = true
        close.target = self
        close.action = #selector(quit)
        close.keyEquivalent = "\u{1b}"

        progress.style = .bar
        progress.isIndeterminate = true
        progress.minValue = 0
        progress.maxValue = 100
        progress.isHidden = true

        let scroll = NSTextView.scrollableTextView()
        scroll.documentView = log
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        log.isEditable = false
        log.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        log.isVerticallyResizable = true
        log.autoresizingMask = [.width]
        log.textContainer?.widthTracksTextView = true
        log.textContainerInset = NSSize(width: 8, height: 8)

        let buttons = NSStackView(views: [close, reveal, install])
        buttons.orientation = .horizontal
        buttons.spacing = 10
        var views: [NSView] = [title, status, models, updates]
        if removing {
            views.append(contentsOf: [uv, python])
        } else {
            views.insert(doctrRecommendation, at: 2)
            views.append(contentsOf: [tesseract, tesseractStatus, homebrew])
        }
        views.append(contentsOf: [progress, scroll, buttons])
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        stack.translatesAutoresizingMaskIntoConstraints = false
        let content = window.contentView!
        content.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 22),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -22),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 18),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -18),
            status.widthAnchor.constraint(equalTo: stack.widthAnchor),
            progress.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scroll.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 130),
            buttons.trailingAnchor.constraint(equalTo: stack.trailingAnchor),
        ])
        if !removing {
            NSLayoutConstraint.activate([
                doctrRecommendation.widthAnchor.constraint(equalTo: stack.widthAnchor),
                tesseractStatus.widthAnchor.constraint(equalTo: stack.widthAnchor),
            ])
        }
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        run([removing ? "--remove-preview" : "probe"]) { [weak self] result in
            guard let self else { return }
            if self.removing {
                self.status.stringValue = result == 0
                    ? "Review the paths below. Optional files stay unless you select them."
                    : "Could not read the removal paths. See the log below."
                self.models.isEnabled = result == 0 && self.modelsCanBeRemoved
                self.updates.isEnabled = result == 0
                self.uv.isEnabled = result == 0 && self.canRemoveDependency("uv")
                self.python.isEnabled = result == 0 && self.canRemoveDependency("python")
                self.install.isEnabled = result == 0
            } else {
                self.status.stringValue = result == 0
                    ? "Review the checks and locations below, then choose what to include."
                    : "Setup could not check this Mac. You can still try installing."
                self.models.isEnabled = !self.cached
                self.updates.isEnabled = true
                self.tesseract.isEnabled = true
                self.install.isEnabled = true
            }
        }
    }

    @objc private func checkTesseract() {
        guard !removing, !running, tesseractAvailability != .checking else { return }
        if tesseract.state != .on {
            tesseractAvailability = .unchecked
            recheckHomebrewOnActivation = false
            showTesseractAvailability()
            return
        }
        tesseractAvailability = .checking
        showTesseractAvailability()
        run(["probe-tesseract"]) { [weak self] result in
            guard let self else { return }
            switch result {
            case 0: self.tesseractAvailability = .working
            case 10: self.tesseractAvailability = .homebrewAvailable
            case 11: self.tesseractAvailability = .homebrewMissing
            default: self.tesseractAvailability = .probeFailed
            }
            if self.tesseractAvailability != .homebrewMissing {
                self.recheckHomebrewOnActivation = false
            }
            self.showTesseractAvailability()
        }
    }

    private func showTesseractAvailability() {
        tesseract.isEnabled = tesseractAvailability != .checking
        tesseractStatus.isHidden = tesseractAvailability == .unchecked
        homebrew.isHidden = tesseractAvailability != .homebrewMissing
        switch tesseractAvailability {
        case .unchecked:
            install.isEnabled = true
        case .checking:
            tesseractStatus.stringValue = "Checking for Tesseract and Homebrew…"
            install.isEnabled = false
        case .working:
            tesseractStatus.stringValue = "Setup will use the Tesseract already on this Mac."
            install.isEnabled = true
        case .homebrewAvailable:
            tesseractStatus.stringValue = "Setup can install Tesseract with Homebrew."
            install.isEnabled = true
        case .homebrewMissing:
            tesseractStatus.stringValue = "Install Homebrew and return here, or uncheck Tesseract to continue with DocTR."
            install.isEnabled = false
        case .probeFailed:
            tesseractStatus.stringValue = "Could not check for Tesseract. Uncheck it to continue or select it again to retry."
            install.isEnabled = false
        }
    }

    @objc private func installHomebrew() {
        guard tesseractAvailability == .homebrewMissing,
              let website = URL(string: "https://brew.sh/") else { return }
        recheckHomebrewOnActivation = NSWorkspace.shared.open(website)
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        if recheckHomebrewOnActivation { checkTesseract() }
    }

    private var modelsCanBeRemoved: Bool {
        registryExact ? registryTokens["models"] != nil : !cached
    }

    private func canRemoveDependency(_ group: String) -> Bool {
        registryExact ? registryTokens[group] != nil : removalOptions.contains(group)
    }

    @objc private func begin() {
        if removed { quit(); return }
        if let outputApp {
            NSWorkspace.shared.open(outputApp)
            return
        }
        if removing && [models, updates, uv, python].contains(where: { $0.state == .on }) {
            let confirm = NSAlert()
            confirm.messageText = "Remove the selected files?"
            confirm.informativeText = "The selected files will be deleted permanently. Other projects can use uv and its Python runtimes."
            confirm.addButton(withTitle: "Cancel")
            confirm.addButton(withTitle: "Remove")
            guard confirm.runModal() == .alertSecondButtonReturn else { return }
        }
        var tesseractChoice = "skip"
        if !removing && tesseract.state == .on {
            switch tesseractAvailability {
            case .working:
                tesseractChoice = "reuse"
            case .homebrewAvailable:
                let confirm = NSAlert()
                confirm.messageText = "Install Tesseract with Homebrew?"
                confirm.informativeText = "Setup will run brew install tesseract. Homebrew manages Tesseract and its dependencies. OCR uninstall leaves them in place."
                confirm.addButton(withTitle: "Install Tesseract")
                confirm.addButton(withTitle: "Cancel")
                guard confirm.runModal() == .alertFirstButtonReturn else { return }
                tesseractChoice = "brew"
            default:
                return
            }
        }
        running = true
        for button in [models, updates, uv, python, tesseract, install, close] { button.isEnabled = false }
        status.stringValue = removing ? "Removing OCR Simple GUI…" : "Starting setup…"
        progress.isHidden = false
        progress.isIndeterminate = true
        progress.startAnimation(nil)
        log.string = ""
        let modelChoice = models.state == .on ? "download" : "skip"
        let updateChoice = updates.state == .on ? "enabled" : "disabled"
        var arguments = ["install", modelChoice, updateChoice, tesseractChoice]
        if removing {
            arguments = ["--remove-only"]
            if updates.state == .on { arguments.append("--remove-data") }
            if registryExact {
                for (group, button) in [("models", models), ("uv", uv), ("python", python)] {
                    if button.state == .on, let token = registryTokens[group] {
                        arguments.append(contentsOf: ["--registry-consent", "\(group)=\(token)"])
                    }
                }
            } else {
                if models.state == .on && !cached { arguments.append("--remove-models") }
                if uv.state == .on && removalOptions.contains("uv") { arguments.append("--remove-uv") }
                if python.state == .on && removalOptions.contains("python") { arguments.append("--remove-python") }
            }
        }
        run(arguments) { [weak self] result in
            guard let self else { return }
            self.running = false
            self.progress.stopAnimation(nil)
            self.progress.isHidden = true
            self.install.isEnabled = true
            self.close.isEnabled = true
            if self.removing && result == 0 {
                self.removed = true
                self.status.stringValue = "Removal complete. Review the log for items that were kept."
                self.install.isHidden = true
                self.close.title = "Close"
            } else if result == 0, let app = self.outputApp, FileManager.default.fileExists(atPath: app.path) {
                self.status.stringValue = "Installation complete. OCR Simple GUI is in \(app.deletingLastPathComponent().path)."
                self.install.title = "Open OCR Simple GUI"
                self.close.title = "Close"
                self.reveal.isHidden = false
            } else {
                self.outputApp = nil
                self.status.stringValue = self.removing
                    ? "Removal did not finish. See the log below, then retry."
                    : "Setup did not finish. See the log below, then retry."
                self.install.title = "Retry"
                self.models.isEnabled = self.modelsCanBeRemoved
                self.updates.isEnabled = true
                self.uv.isEnabled = self.canRemoveDependency("uv")
                self.python.isEnabled = self.canRemoveDependency("python")
                if !self.removing { self.showTesseractAvailability() }
            }
        }
    }

    @objc private func showApp() {
        if let outputApp { NSWorkspace.shared.activateFileViewerSelecting([outputApp]) }
    }

    @objc private func quit() {
        if !running { NSApp.terminate(nil) }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !running }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        running ? .terminateCancel : .terminateNow
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    private func receive(_ line: String) {
        if line.hasPrefix("OCR_SETUP_STAGE ") {
            status.stringValue = String(line.dropFirst("OCR_SETUP_STAGE ".count))
            progress.isIndeterminate = true
            progress.startAnimation(nil)
            return
        }
        if line.hasPrefix("OCR_SETUP_PROGRESS ") {
            let fields = line.split(separator: " ")
            if fields.count == 3, let received = Double(fields[1]), let total = Double(fields[2]), total > 0 {
                progress.stopAnimation(nil)
                progress.isIndeterminate = false
                progress.doubleValue = min(100, received / total * 100)
            } else if !progress.isIndeterminate {
                progress.isIndeterminate = true
                progress.startAnimation(nil)
            }
            return
        }
        if line.hasPrefix("OCR_SETUP_APP ") {
            outputApp = URL(fileURLWithPath: String(line.dropFirst("OCR_SETUP_APP ".count)))
            return
        }
        if line == "OCR_SETUP_UPDATES disabled" {
            updates.state = .off
            return
        }
        if line.hasPrefix("OCR_SETUP_REMOVE_OPTION ") {
            removalOptions.insert(String(line.dropFirst("OCR_SETUP_REMOVE_OPTION ".count)))
            return
        }
        if line == "OCR_SETUP_REGISTRY_EXACT" {
            registryExact = true
            return
        }
        if line.hasPrefix("OCR_SETUP_REGISTRY_TOKEN ") {
            let fields = line.split(separator: " ")
            if fields.count == 3 {
                let group = String(fields[1])
                registryTokens[group] = String(fields[2])
                switch group {
                case "models": models.title = "Also remove the listed registry model files"
                case "uv": uv.title = "Also remove the listed registry uv files"
                case "python": python.title = "Also remove the listed registry Python runtime"
                default: break
                }
            }
            return
        }
        if line == "OCR_SETUP_MODELS shared" || line == "OCR_SETUP_MODELS managed" {
            cached = true
            models.state = .off
            models.title = line == "OCR_SETUP_MODELS managed"
                ? "Models are managed by the shared registry and will stay"
                : "Models are shared with another uv tool and will stay"
            return
        }
        if line == "OCR_SETUP_MODELS cached" {
            cached = true
            models.state = .off
            models.title = "OCR models already downloaded"
            return
        }
        log.textStorage?.append(NSAttributedString(string: line + "\n", attributes: [
            .font: NSFont.monospacedSystemFont(ofSize: 11, weight: .regular)
        ]))
        if let text = log.textStorage {
            log.scrollRangeToVisible(NSRange(location: text.length, length: 0))
        }
    }

    private func run(_ arguments: [String], finished: @escaping (Int32) -> Void) {
        let task = Process()
        if let removal, removal.count == 2 {
            task.executableURL = URL(fileURLWithPath: removal[0])
            task.arguments = ["-u", removal[1]] + arguments
        } else {
            task.executableURL = URL(fileURLWithPath: "/bin/sh")
            task.arguments = [worker.path] + arguments
        }
        var environment = ProcessInfo.processInfo.environment
        let currentPath = environment["PATH"] ?? "/usr/bin:/bin"
        environment["PATH"] = NSHomeDirectory() + "/.local/bin:/opt/homebrew/bin:/usr/local/bin:" + currentPath
        task.environment = environment
        let output = Pipe()
        task.standardOutput = output
        task.standardError = output
        do {
            try task.run()
        } catch {
            receive(error.localizedDescription)
            finished(1)
            return
        }
        DispatchQueue.global(qos: .userInitiated).async {
            var pending = Data()
            let handle = output.fileHandleForReading
            while true {
                let chunk = handle.availableData
                if chunk.isEmpty { break }
                pending.append(chunk)
                while let newline = pending.firstIndex(of: 10) {
                    let line = String(decoding: pending[..<newline], as: UTF8.self)
                    pending.removeSubrange(...newline)
                    DispatchQueue.main.async { self.receive(line) }
                }
            }
            if !pending.isEmpty {
                let line = String(decoding: pending, as: UTF8.self)
                DispatchQueue.main.async { self.receive(line) }
            }
            task.waitUntilExit()
            DispatchQueue.main.async { finished(task.terminationStatus) }
        }
    }
}

let application = NSApplication.shared
let setup = Setup()
application.setActivationPolicy(.regular)
application.delegate = setup
application.run()
