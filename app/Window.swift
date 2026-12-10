// NetCheck — нативное окно (WKWebView) для локального интерфейса.
//
// Собирается лаунчером при первом запуске:
//   xcrun swiftc -O Window.swift -o NetCheck -framework Cocoa -framework WebKit
// Аргументы: --url URL --server-pid PID --icon PATH --log-dir PATH
//
// Мост JS → Swift: window.webkit.messageHandlers.netcheck.postMessage({action: ...})
//   copy   {text}                      — скопировать отчёт в буфер обмена
//   save   {filename, content, kind}   — диалог «Сохранить» (ответ: NetCheckNative.onSaved({...}))
//   reveal {path}                      — показать файл в Finder
//   openURL{url}                       — открыть ссылку в браузере (только http/https)
//   quit                               — выйти
//   ready                              — страница загрузилась
// Значок в строке меню: текущий пинг (мониторинг сервера), быстрый тест, вкл/выкл мониторинга.
// Закрытие окна оставляет NetCheck в строке меню (настройка keep_in_menubar), «Выйти» — завершает.
// Совместимость: Swift 5.5+, macOS 11+.

import Cocoa
import WebKit
#if canImport(UniformTypeIdentifiers)
import UniformTypeIdentifiers
#endif

// MARK: - аргументы

struct LaunchArgs {
    var url: URL?
    var serverPid: pid_t = 0
    var iconPath: String?
    var logDir: String?

    static func parse() -> LaunchArgs {
        var a = LaunchArgs()
        let argv = CommandLine.arguments
        var i = 1
        while i < argv.count {
            let key = argv[i]
            let value: String? = (i + 1 < argv.count) ? argv[i + 1] : nil
            switch key {
            case "--url":
                if let v = value { a.url = URL(string: v) }
                i += 2
            case "--server-pid":
                if let v = value, let p = Int32(v) { a.serverPid = p }
                i += 2
            case "--icon":
                a.iconPath = value
                i += 2
            case "--log-dir":
                a.logDir = value
                i += 2
            default:
                i += 1
            }
        }
        return a
    }
}

// MARK: - приложение

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, NSWindowDelegate {
    let args = LaunchArgs.parse()
    var window: NSWindow!
    var webView: WKWebView!
    var serverWatch: Timer?
    var loadAttempts = 0
    var quitting = false
    // значок в строке меню
    var statusItem: NSStatusItem?
    var statusTimer: Timer?
    var monitorItem: NSMenuItem?
    var keepInMenuBar = true
    var monitorOn = true
    let infoTag = 9001

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let iconPath = args.iconPath, let image = NSImage(contentsOfFile: iconPath) {
            NSApp.applicationIconImage = image
        }
        buildMenu()

        let config = WKWebViewConfiguration()
        let controller = WKUserContentController()
        controller.add(self, name: "netcheck")
        config.userContentController = controller
        config.websiteDataStore = WKWebsiteDataStore.default()

        webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        #if compiler(>=5.5)
        if #available(macOS 12.0, *) {
            webView.underPageBackgroundColor = NSColor.windowBackgroundColor  // без белой вспышки в тёмной теме
        }
        #endif
        #if compiler(>=5.8)
        // isInspectable есть только в SDK macOS 13.3+ (Xcode 14.3+); со старыми Command Line Tools блок не компилируется
        if #available(macOS 13.3, *) {
            webView.isInspectable = ProcessInfo.processInfo.environment["NETCHECK_DEBUG"] == "1"
        }
        #endif

        let frame = NSRect(x: 0, y: 0, width: 1180, height: 820)
        window = NSWindow(contentRect: frame,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "NetCheck — диагностика сети"
        window.minSize = NSSize(width: 760, height: 560)
        window.contentView = webView
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.tabbingMode = .disallowed
        window.center()
        window.setFrameAutosaveName("NetCheckMainWindow")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        loadPage()
        setupStatusItem()

        // Сервер умер? Покажем понятное сообщение вместо «пустого» окна.
        if args.serverPid > 0 {
            serverWatch = Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { [weak self] _ in
                self?.checkServer()
            }
        }
    }

    func loadPage() {
        guard let url = args.url else {
            showFatal("Не передан адрес локального сервера (--url). Запускайте NetCheck.app, а не этот файл напрямую.")
            return
        }
        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10))
    }

    func checkServer() {
        if quitting || args.serverPid <= 0 { return }
        if kill(args.serverPid, 0) != 0 && errno == ESRCH {
            serverWatch?.invalidate()
            showFatal("Локальный сервер NetCheck неожиданно завершился. Журнал: \(args.logDir ?? "~/Library/Logs/NetCheck")/netcheck.log")
        }
    }

    func showFatal(_ text: String) {
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "NetCheck не может продолжить работу"
        alert.informativeText = text
        alert.addButton(withTitle: "Закрыть")
        if args.logDir != nil {
            alert.addButton(withTitle: "Показать журнал")
        }
        let response = alert.runModal()
        if response == .alertSecondButtonReturn, let dir = args.logDir {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: dir).appendingPathComponent("netcheck.log")])
        }
        NSApp.terminate(nil)
    }

    // MARK: меню (без меню «Правка» в WKWebView не работают ⌘C/⌘V)

    func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "О программе NetCheck", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "Скрыть NetCheck", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let hideOthers = appMenu.addItem(withTitle: "Скрыть остальные", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "Завершить NetCheck", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        main.addItem(editItem)
        let editMenu = NSMenu(title: "Правка")
        editMenu.addItem(withTitle: "Отменить", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = editMenu.addItem(withTitle: "Повторить", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "Вырезать", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Скопировать", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Вставить", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Выбрать все", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu

        let viewItem = NSMenuItem()
        main.addItem(viewItem)
        let viewMenu = NSMenu(title: "Вид")
        viewMenu.addItem(withTitle: "Обновить страницу", action: #selector(reloadPage(_:)), keyEquivalent: "r")
        viewMenu.addItem(withTitle: "Увеличить", action: #selector(zoomIn(_:)), keyEquivalent: "+")
        viewMenu.addItem(withTitle: "Уменьшить", action: #selector(zoomOut(_:)), keyEquivalent: "-")
        viewMenu.addItem(withTitle: "Реальный размер", action: #selector(zoomReset(_:)), keyEquivalent: "0")
        viewItem.submenu = viewMenu

        let windowItem = NSMenuItem()
        main.addItem(windowItem)
        let windowMenu = NSMenu(title: "Окно")
        windowMenu.addItem(withTitle: "Свернуть", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Изменить масштаб", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        windowMenu.addItem(withTitle: "Закрыть", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowItem.submenu = windowMenu
        NSApp.windowsMenu = windowMenu

        NSApp.mainMenu = main
    }

    @objc func reloadPage(_ sender: Any?) { webView.reload() }
    @objc func zoomIn(_ sender: Any?) { webView.pageZoom = min(2.0, webView.pageZoom + 0.1) }
    @objc func zoomOut(_ sender: Any?) { webView.pageZoom = max(0.6, webView.pageZoom - 0.1) }
    @objc func zoomReset(_ sender: Any?) { webView.pageZoom = 1.0 }

    // MARK: жизненный цикл

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // с значком в строке меню закрытие окна не выключает NetCheck: мониторинг продолжает работать
        return !(keepInMenuBar && statusItem != nil)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showMainWindow(nil)
        return true
    }

    func windowWillClose(_ notification: Notification) {
        if keepInMenuBar && statusItem != nil && !quitting {
            NSApp.setActivationPolicy(.accessory)  // окно закрыто — убираем значок из Дока, остаёмся в строке меню
        }
    }

    // MARK: значок в строке меню — пинг сейчас, быстрый тест, мониторинг

    func apiCall(_ path: String, method: String = "GET", body: [String: Any]? = nil,
                 done: (([String: Any]?) -> Void)? = nil) {
        guard let base = args.url, var comps = URLComponents(url: base, resolvingAgainstBaseURL: false) else {
            done?(nil)
            return
        }
        let token = comps.queryItems?.first(where: { $0.name == "t" })?.value ?? ""
        comps.path = path
        comps.queryItems = nil
        guard let url = comps.url else {
            done?(nil)
            return
        }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 5.0)
        req.httpMethod = method
        req.setValue(token, forHTTPHeaderField: "X-NetCheck-Token")
        if let body = body, let data = try? JSONSerialization.data(withJSONObject: body, options: []) {
            req.httpBody = data
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        URLSession.shared.dataTask(with: req) { data, _, _ in
            var obj: [String: Any]? = nil
            if let data = data {
                obj = (try? JSONSerialization.jsonObject(with: data, options: [])) as? [String: Any]
            }
            DispatchQueue.main.async { done?(obj) }
        }.resume()
    }

    func setupStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "🏓 …"
        item.button?.toolTip = "NetCheck — пинг сейчас"
        let menu = NSMenu()
        menu.autoenablesItems = false
        menu.addItem(NSMenuItem.separator())
        let openItem = NSMenuItem(title: "Открыть NetCheck", action: #selector(showMainWindow(_:)), keyEquivalent: "")
        openItem.target = self
        menu.addItem(openItem)
        let quick = NSMenuItem(title: "Быстрый тест пинга", action: #selector(quickPing(_:)), keyEquivalent: "")
        quick.target = self
        menu.addItem(quick)
        let mon = NSMenuItem(title: "Мониторинг в фоне", action: #selector(toggleMonitor(_:)), keyEquivalent: "")
        mon.target = self
        mon.state = .on
        menu.addItem(mon)
        monitorItem = mon
        menu.addItem(NSMenuItem.separator())
        menu.addItem(withTitle: "Выйти из NetCheck", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.menu = menu
        statusItem = item
        refreshStatus()
        statusTimer = Timer.scheduledTimer(withTimeInterval: 15.0, repeats: true) { [weak self] _ in
            self?.refreshStatus()
        }
    }

    func refreshStatus() {
        apiCall("/api/monitor/now") { [weak self] obj in
            guard let self = self, let item = self.statusItem, let menu = item.menu else { return }
            guard let obj = obj else {
                item.button?.title = "🏓 —"
                return
            }
            item.button?.title = (obj["title"] as? String) ?? "🏓"
            self.monitorOn = (obj["enabled"] as? Bool) ?? true
            self.keepInMenuBar = (obj["keep_in_menubar"] as? Bool) ?? true
            self.monitorItem?.state = self.monitorOn ? .on : .off
            while let first = menu.items.first, first.tag == self.infoTag {
                menu.removeItem(first)
            }
            let lines = (obj["lines"] as? [String]) ?? []
            for (i, line) in lines.enumerated() {
                let li = NSMenuItem(title: line, action: nil, keyEquivalent: "")
                li.isEnabled = false
                li.tag = self.infoTag
                menu.insertItem(li, at: i)
            }
        }
    }

    @objc func showMainWindow(_ sender: Any?) {
        NSApp.setActivationPolicy(.regular)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func quickPing(_ sender: Any?) {
        apiCall("/api/start", method: "POST", body: ["mode": "ping", "settings": ["profile": "quick"]]) { [weak self] _ in
            guard let self = self else { return }
            self.showMainWindow(nil)
            self.callJS("window.NC && NC.showView && NC.showView('ping')")
        }
    }

    @objc func toggleMonitor(_ sender: Any?) {
        apiCall("/api/settings", method: "POST", body: ["monitor_enabled": !monitorOn]) { [weak self] _ in
            self?.refreshStatus()
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        serverWatch?.invalidate()
        statusTimer?.invalidate()
        notifyServerQuit()
    }

    /// Просим сервер завершиться (он и сам выйдет, увидев, что окна больше нет, но так быстрее).
    func notifyServerQuit() {
        guard let base = args.url, var comps = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return }
        let token = comps.queryItems?.first(where: { $0.name == "t" })?.value ?? ""
        comps.path = "/api/quit"
        comps.queryItems = nil
        guard let quitURL = comps.url else { return }
        var req = URLRequest(url: quitURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 1.0)
        req.httpMethod = "POST"
        req.setValue(token, forHTTPHeaderField: "X-NetCheck-Token")
        let done = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: req) { _, _, _ in done.signal() }.resume()
        _ = done.wait(timeout: .now() + 1.2)
        if args.serverPid > 0 {
            kill(args.serverPid, SIGTERM)
        }
    }

    // MARK: навигация — внешние ссылки открываем в браузере

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        let isLocal = (url.host == "127.0.0.1" || url.host == "localhost") && url.port == args.url?.port
        if isLocal || url.scheme == "about" {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "http" || url.scheme == "https" {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        // сервер мог ещё не успеть открыть порт — пробуем ещё несколько раз
        loadAttempts += 1
        if loadAttempts <= 20 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in self?.loadPage() }
        } else {
            showFatal("Не удалось открыть интерфейс: \(error.localizedDescription)")
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        loadAttempts = 0
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        // процесс страницы упал (мало памяти и т. п.) — просто перезагружаем
        loadPage()
    }

    // MARK: alert()/confirm() из JavaScript (без этого WKWebView их молча игнорирует)

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Отмена")
        alert.beginSheetModal(for: window) { response in completionHandler(response == .alertFirstButtonReturn) }
    }

    // MARK: <input type="file"> (без этого WKWebView на macOS не показывает окно выбора файла)

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.message = "Выберите файл обновления NetCheck (.ncupdate)"
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    // MARK: мост JS → Swift

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "netcheck", let body = message.body as? [String: Any],
              let action = body["action"] as? String else { return }
        switch action {
        case "copy":
            let text = body["text"] as? String ?? ""
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(text, forType: .string)
        case "save":
            saveFile(name: body["filename"] as? String ?? "NetCheck.txt",
                     content: body["content"] as? String ?? "",
                     kind: body["kind"] as? String ?? "txt")
        case "reveal":
            if let path = body["path"] as? String {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
            }
        case "openURL":
            if let s = body["url"] as? String, let url = URL(string: s), url.scheme == "https" || url.scheme == "http" {
                NSWorkspace.shared.open(url)
            }
        case "quit":
            NSApp.terminate(nil)
        case "ready":
            break
        default:
            NSLog("NetCheck: неизвестное действие %@", action)
        }
    }

    func saveFile(name: String, content: String, kind: String) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = name
        panel.canCreateDirectories = true
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        #if canImport(UniformTypeIdentifiers)
        if #available(macOS 11.0, *) {
            panel.allowedContentTypes = [kind == "json" ? UTType.json : UTType.plainText]
        } else {
            panel.allowedFileTypes = [kind]
        }
        #else
        panel.allowedFileTypes = [kind]
        #endif
        panel.beginSheetModal(for: window) { [weak self] response in
            guard let self = self else { return }
            guard response == .OK, let url = panel.url else {
                self.callJS("NetCheckNative.onSaved({cancelled: true})")
                return
            }
            do {
                try content.write(to: url, atomically: true, encoding: .utf8)
                self.callJS("NetCheckNative.onSaved({ok: true, path: \(self.jsString(url.path))})")
            } catch {
                self.callJS("NetCheckNative.onSaved({ok: false, error: \(self.jsString(error.localizedDescription))})")
            }
        }
    }

    func jsString(_ s: String) -> String {
        if let data = try? JSONSerialization.data(withJSONObject: [s], options: []),
           let arr = String(data: data, encoding: .utf8) {
            return String(arr.dropFirst().dropLast())  // ["..."] → "..."
        }
        return "\"\""
    }

    func callJS(_ code: String) {
        webView.evaluateJavaScript(code, completionHandler: nil)
    }
}

// MARK: - точка входа

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
