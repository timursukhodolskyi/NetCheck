// NetPulse — окно, значок и панель строки меню для локального интерфейса.
//
// Это главный файл приложения (Contents/MacOS/NetPulse). Собирается в build.sh, а если готового окна нет,
// при первом запуске: launcher.sh собирает его через compile.sh.
// Сервер запускает само окно: launcher.sh --serve ФАЙЛ находит Python и становится сервером, а тот пишет в ФАЙЛ порт и ключ.
// Аргументы: [--background] — без окна, только значок; [--app ПУТЬ] — где лежит приложение, если окно собрано отдельно.
//
// Страница → окно: window.webkit.messageHandlers.netcheck.postMessage({action: ...})
//   ready {pages}                      — страница готова; pages: [[раздел, название], ...] для меню «Раздел»
//   look {theme, transparency}         — тема и прозрачность окна
//   drag, zoom                         — за верхнюю полосу окно перетаскивают, двойной щелчок разворачивает
//   copy {text}                        — скопировать в буфер обмена
//   save {filename, content, kind}     — диалог «Сохранить» (ответ: NetCheckNative.onSaved({...}))
//   reveal {path}, openURL {url}       — показать файл в Finder, открыть ссылку в браузере (http/https)
//   menubar                            — сменились настройки строки меню
//   open {page}, size {height}, close  — от панели строки меню
//   quit                               — выйти
// Окно → страница: NetCheckNative.visible(bool), saving(bool), solid(bool), fullscreen(bool), go(раздел), onSaved({...})
//
// Скрытая страница не опрашивает программу и не рисует. Через полминуты после закрытия окна (и через минуту
// после закрытия панели) страница выгружается из памяти и загружается заново, когда понадобится.
// Совместимость: Swift 5.5+, macOS 11+.

import Cocoa
import WebKit
#if canImport(UniformTypeIdentifiers)
import UniformTypeIdentifiers
#endif

// MARK: - аргументы

struct LaunchArgs {
    var app = Bundle.main.bundleURL
    var background = false
    let logDir = URL(fileURLWithPath: ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory()).appendingPathComponent("Library/Logs/NetPulse")

    static func parse() -> LaunchArgs {
        var a = LaunchArgs()
        let argv = CommandLine.arguments
        a.background = argv.contains("--background")
        if let i = argv.firstIndex(of: "--app"), i + 1 < argv.count { a.app = URL(fileURLWithPath: argv[i + 1]) }
        return a
    }
}

// MARK: - запросы к программе

final class Api {
    private let base: URL
    private let token: String
    private let session: URLSession

    init(_ url: URL) {
        base = url
        token = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first(where: { $0.name == "t" })?.value ?? ""
        let config = URLSessionConfiguration.ephemeral
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 5
        session = URLSession(configuration: config)
    }

    /// Адрес страницы: ключ доступа уходит в запросе, раздел — после решётки.
    func page(_ path: String, _ fragment: String? = nil) -> URL {
        var c = URLComponents(url: base, resolvingAgainstBaseURL: false)
        c?.path = path
        c?.fragment = fragment
        return c?.url ?? base
    }

    private func request(_ path: String, _ method: String, _ body: [String: Any]?) -> URLRequest {
        var c = URLComponents(url: base, resolvingAgainstBaseURL: false)
        c?.path = path
        c?.queryItems = nil
        var r = URLRequest(url: c?.url ?? base)
        r.httpMethod = method
        r.setValue(token, forHTTPHeaderField: "X-NetCheck-Token")
        if let body = body, let data = try? JSONSerialization.data(withJSONObject: body, options: []) {
            r.httpBody = data
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return r
    }

    func call(_ path: String, _ method: String = "GET", _ body: [String: Any]? = nil, done: (([String: Any]?) -> Void)? = nil) {
        session.dataTask(with: request(path, method, body)) { data, _, _ in
            let obj = data.flatMap { try? JSONSerialization.jsonObject(with: $0, options: []) } as? [String: Any]
            DispatchQueue.main.async { done?(obj) }
        }.resume()
    }

    /// Просим сервер завершиться. Он выйдет и сам, увидев, что окна больше нет, но так быстрее.
    func quit() {
        let done = DispatchSemaphore(value: 0)
        session.dataTask(with: request("/api/quit", "POST", nil)) { _, _, _ in done.signal() }.resume()
        _ = done.wait(timeout: .now() + 1.2)
    }
}

// MARK: - страница внутри окна или панели

/// WKUserContentController держит обработчик сильной ссылкой: через посредника страница может выгрузиться.
final class Relay: NSObject, WKScriptMessageHandler {
    weak var page: Page?
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        // Слушаем только свою страницу, а не то, что могло бы оказаться внутри неё.
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == "127.0.0.1",
              let body = message.body as? [String: Any], let action = body["action"] as? String, let page = page else { return }
        if action == "ready" { page.becameReady() }
        page.onMessage(action, body)
    }
}

final class Page: NSObject, WKNavigationDelegate, WKUIDelegate {
    let web: WKWebView
    private let url: URL
    private let relay = Relay()
    private var attempts = 0
    private var loaded = false
    private var ready = false
    private var closed = false
    private var states: [String: Bool] = [:]
    private var wanted: String?
    var onMessage: (String, [String: Any]) -> Void = { _, _ in }
    var onFail: (String) -> Void = { _ in }
    var sheetWindow: () -> NSWindow? = { nil }

    init(_ url: URL) {
        self.url = url
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()      // адрес у страницы каждый раз новый: хранить на диске нечего
        config.userContentController.add(relay, name: "netcheck")
        web = WKWebView(frame: .zero, configuration: config)
        super.init()
        relay.page = self
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        web.allowsMagnification = false
        web.setValue(false, forKey: "drawsBackground")  // под страницей размытый рабочий стол
        if #available(macOS 12.0, *) { web.underPageBackgroundColor = .clear }
        #if compiler(>=5.8)
        // isInspectable есть только в SDK macOS 13.3+: со старыми инструментами Apple блок не компилируется
        if #available(macOS 13.3, *) { web.isInspectable = ProcessInfo.processInfo.environment["NETCHECK_DEBUG"] == "1" }
        #endif
        load()
    }

    private func load() {
        loaded = false
        ready = false
        web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10))
    }

    func close() {
        closed = true
        web.stopLoading()
        web.navigationDelegate = nil
        web.uiDelegate = nil
        web.configuration.userContentController.removeScriptMessageHandler(forName: "netcheck")
        web.removeFromSuperview()
    }

    /// Состояние окна: видно ли его, бережёт ли Mac заряд. Страница узнаёт только об изменениях.
    func set(_ name: String, _ on: Bool) {
        guard states[name] != on else { return }
        states[name] = on
        if loaded { js("NetCheckNative.\(name)(\(on))") }
    }

    func go(_ id: String) {
        guard ready else { wanted = id; return }
        js("NetCheckNative.go(\(Page.quote(id)))")
    }

    func becameReady() {
        ready = true
        if let id = wanted { wanted = nil; go(id) }
    }

    func js(_ code: String) { web.evaluateJavaScript(code, completionHandler: nil) }

    static func quote(_ s: String) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: [s], options: []), let text = String(data: data, encoding: .utf8) else { return "\"\"" }
        return String(text.dropFirst().dropLast())      // ["…"] → "…"
    }

    // MARK: загрузка. Внешние ссылки открываются в браузере

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let to = action.request.url else { decisionHandler(.cancel); return }
        if to.scheme == "about" || to.host == "127.0.0.1" && to.port == url.port { decisionHandler(.allow); return }
        if to.scheme == "http" || to.scheme == "https" { NSWorkspace.shared.open(to) }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        attempts = 0
        loaded = true
        states.forEach { js("NetCheckNative.\($0.key)(\($0.value))") }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        // Сервер мог ещё не открыть порт или как раз перезапускается после обновления: пробуем ещё.
        attempts += 1
        if attempts > 20 { onFail("Не удалось открыть интерфейс: \(error.localizedDescription)"); return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            guard let self = self, !self.closed else { return }
            self.load()
        }
    }

    /// Процесс страницы упал, например не хватило памяти: загружаем её заново.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { load() }

    // MARK: alert(), confirm() и выбор файла: без этого WKWebView их молча пропускает

    private func alert(_ text: String, _ buttons: [String], done: @escaping (Bool) -> Void) {
        let a = NSAlert()
        a.messageText = text
        buttons.forEach { a.addButton(withTitle: $0) }
        guard let w = sheetWindow() else { done(a.runModal() == .alertFirstButtonReturn); return }
        a.beginSheetModal(for: w) { done($0 == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        alert(message, ["Понятно"]) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        alert(message, ["Да", "Отмена"], done: completionHandler)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.message = "Выберите файл обновления NetPulse (.ncupdate)"
        guard let w = sheetWindow() else { completionHandler(panel.runModal() == .OK ? panel.urls : nil); return }
        panel.beginSheetModal(for: w) { completionHandler($0 == .OK ? panel.urls : nil) }
    }
}

// MARK: - стекло: размытый рабочий стол под страницей

final class Glass: NSView {
    private let blur = NSVisualEffectView()
    private let box = NSView()

    init(material: NSVisualEffectView.Material, radius: CGFloat) {
        super.init(frame: .zero)
        blur.material = material
        blur.blendingMode = .behindWindow
        blur.state = .active
        for v in [blur, box] {
            v.frame = bounds
            v.autoresizingMask = [.width, .height]
            addSubview(v)
        }
        guard radius > 0 else { return }
        blur.maskImage = Glass.mask(radius)
        box.wantsLayer = true
        box.layer?.cornerRadius = radius
        box.layer?.masksToBounds = true
    }

    required init?(coder: NSCoder) { return nil }

    var blurred: Bool {
        get { return !blur.isHidden }
        set { blur.isHidden = !newValue }
    }

    func show(_ view: NSView) {
        view.frame = box.bounds
        view.autoresizingMask = [.width, .height]
        box.addSubview(view)
    }

    private static func mask(_ r: CGFloat) -> NSImage {
        let image = NSImage(size: NSSize(width: r * 2 + 1, height: r * 2 + 1), flipped: false) { rect in
            NSColor.black.setFill()
            NSBezierPath(roundedRect: rect, xRadius: r, yRadius: r).fill()
            return true
        }
        image.capInsets = NSEdgeInsets(top: r, left: r, bottom: r, right: r)
        image.resizingMode = .stretch
        return image
    }
}

/// Панель строки меню: принимает клавиши, но не делает программу активной.
final class MenuPanel: NSPanel {
    var onCancel: () -> Void = {}
    override var canBecomeKey: Bool { return true }
    override func cancelOperation(_ sender: Any?) { onCancel() }
}

// MARK: - приложение

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    let args = LaunchArgs.parse()
    var api: Api?
    var quitting = false
    var asleep = false
    var activity: NSObjectProtocol?
    var server: Process?
    var portFile = ""
    var theme = "auto"
    // окно
    var window: NSWindow?
    var glass: Glass?
    var main: Page?
    var mainRelease: Timer?
    var sections: NSMenu?
    // строка меню
    var statusItem: NSStatusItem?
    var statusTimer: Timer?
    var columns: [[String]]?
    var monitorOn = true
    var asked = false
    var wanted = false          // по значку в Доке щёлкнули, пока сервер ещё запускался
    // панель
    let panelWidth: CGFloat = 350
    var panel: MenuPanel?
    var panelGlass: Glass?
    var panelPage: Page?
    var panelHeight: CGFloat = 0
    var panelWanted = false
    var panelRelease: Timer?
    var outside: Any?

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        watchSystem()
        startServer()
    }

    // MARK: сервер

    func helper(_ arguments: [String], done: @escaping (Int32) -> Void) -> Process? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [args.app.appendingPathComponent("Contents/Resources/launcher.sh").path] + arguments
        p.standardInput = FileHandle.nullDevice
        // Система сама сообщает, что процесс завершился: проверять по таймеру не нужно.
        p.terminationHandler = { q in
            let code = q.terminationReason == .exit ? q.terminationStatus : -1
            DispatchQueue.main.async { done(code) }
        }
        do { try p.run(); return p } catch {
            NSLog("NetPulse: %@", error.localizedDescription)
            return nil
        }
    }

    func startServer() {
        portFile = NSTemporaryDirectory() + "netpulse-port-" + UUID().uuidString
        server = helper(["--serve", portFile]) { [weak self] code in self?.serverEnded(code) }
        if server == nil { failedToStart("не удалось запустить локальный сервер"); return }
        awaitServer(until: nil)
    }

    /// Сервер запускается доли секунды, но в первый раз Python может раскачиваться дольше. Время считаем с появления
    /// файла: до него лаунчер может ждать ответа человека, например про установку Command Line Tools.
    func awaitServer(until: Date?) {
        guard api == nil, !quitting else { return }
        if let text = try? String(contentsOfFile: portFile, encoding: .utf8), text.hasSuffix("\n") {
            try? FileManager.default.removeItem(atPath: portFile)
            let parts = text.split(whereSeparator: { $0 == " " || $0 == "\n" })
            guard parts.count == 2, let port = UInt16(parts[0]), let url = URL(string: "http://127.0.0.1:\(port)/?t=\(parts[1])") else {
                failedToStart("сервер сообщил непонятный адрес")
                return
            }
            api = Api(url)
            if !args.background || wanted { openWindow() }
            refreshMenuBar()
            return
        }
        let limit = until ?? (FileManager.default.fileExists(atPath: portFile) ? Date().addingTimeInterval(40) : nil)
        if let t = limit, Date() > t { failedToStart("локальный сервер не ответил за 40 секунд"); return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.04) { [weak self] in self?.awaitServer(until: limit) }
    }

    func serverEnded(_ code: Int32) {
        guard !quitting else { return }
        if api == nil {
            // 10: лаунчер уже объяснил человеку, чего не хватает
            if code == 10 { quitting = true; NSApp.terminate(nil) } else { failedToStart("локальный сервер завершился сразу после запуска (код \(code))") }
        } else if code == 0 {
            NSApp.terminate(nil)
        } else {
            showFatal("Локальный сервер NetPulse неожиданно завершился. Подробности в журнале: \(args.logDir.path)/netpulse.log")
        }
    }

    /// Отчёт на Рабочий стол и диалог показывает лаунчер: он же знает про Python и журналы.
    func failedToStart(_ why: String) {
        guard !quitting else { return }
        quitting = true
        if let p = server, p.isRunning { p.terminate() }
        if helper(["--failed", why], done: { _ in NSApp.terminate(nil) }) == nil {
            quitting = false
            showFatal("Не удалось запустить NetPulse: \(why). Скачайте приложение заново.")
        }
    }

    func showFatal(_ text: String) {
        guard !quitting else { return }
        quitting = true
        statusTimer?.invalidate()
        NSApp.setActivationPolicy(.regular)
        activate()
        let a = NSAlert()
        a.alertStyle = .critical
        a.messageText = "NetPulse не может продолжить работу"
        a.informativeText = text
        var actions: [() -> Void] = []
        a.addButton(withTitle: "Открыть снова"); actions.append { self.relaunch() }
        a.addButton(withTitle: "Закрыть"); actions.append { NSApp.terminate(nil) }
        a.addButton(withTitle: "Показать журнал")
        actions.append {
            NSWorkspace.shared.activateFileViewerSelecting([self.args.logDir.appendingPathComponent("netpulse.log")])
            NSApp.terminate(nil)
        }
        let n = a.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
        if actions.indices.contains(n) { actions[n]() } else { NSApp.terminate(nil) }
    }

    func relaunch() {
        let config = NSWorkspace.OpenConfiguration()
        config.createsNewApplicationInstance = true
        config.arguments = ["--again"]
        NSWorkspace.shared.openApplication(at: args.app, configuration: config) { _, _ in
            DispatchQueue.main.async { NSApp.terminate(nil) }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        statusTimer?.invalidate()
        api?.quit()
        if let p = server, p.isRunning { p.terminate() }
        try? FileManager.default.removeItem(atPath: portFile)
    }

    // MARK: сон, режим энергосбережения, «Уменьшить прозрачность»

    func watchSystem() {
        let space = NSWorkspace.shared.notificationCenter
        for (name, value) in [(NSWorkspace.screensDidSleepNotification, true), (NSWorkspace.screensDidWakeNotification, false),
                              (NSWorkspace.sessionDidResignActiveNotification, true), (NSWorkspace.sessionDidBecomeActiveNotification, false)] {
            space.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in self?.sleep(value) }
        }
        space.addObserver(forName: NSWorkspace.activeSpaceDidChangeNotification, object: nil, queue: .main) { [weak self] _ in self?.closePanel() }
        space.addObserver(forName: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil, queue: .main) { [weak self] _ in self?.sendStates() }
        if #available(macOS 12.0, *) {
            NotificationCenter.default.addObserver(forName: .NSProcessInfoPowerStateDidChange, object: nil, queue: .main) { [weak self] _ in self?.sendStates() }
        }
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in self?.closePanel() }
    }

    /// Экран погас или открыт другой пользователь: смотреть некому.
    func sleep(_ value: Bool) {
        guard asleep != value else { return }
        asleep = value
        updateVisible()
        if value { statusTimer?.invalidate(); closePanel() } else { refreshMenuBar() }
    }

    func sendStates() {
        var saving = false
        if #available(macOS 12.0, *) { saving = ProcessInfo.processInfo.isLowPowerModeEnabled }
        let solid = NSWorkspace.shared.accessibilityDisplayShouldReduceTransparency
        for p in [main, panelPage] { p?.set("saving", saving); p?.set("solid", solid) }
    }

    func updateVisible() {
        guard let w = window else { return }
        main?.set("visible", !asleep && w.isVisible && !w.isMiniaturized && w.occlusionState.contains(.visible))
    }

    // MARK: окно

    func makeWindow() -> NSWindow {
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1000, height: 780),
                         styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: false)
        w.title = "NetPulse"
        w.titleVisibility = .hidden
        w.titlebarAppearsTransparent = true
        w.titlebarSeparatorStyle = .none
        w.minSize = NSSize(width: 860, height: 560)
        w.isReleasedWhenClosed = false
        w.isRestorable = false                          // иначе macOS хранит на диске снимок окна
        w.tabbingMode = .disallowed
        w.isOpaque = false
        w.backgroundColor = .clear
        w.delegate = self
        let g = Glass(material: .underWindowBackground, radius: 0)
        w.contentView = g
        glass = g
        w.toolbarStyle = .unified
        addToolbar(w)
        w.center()
        w.setFrameAutosaveName("NetPulseMainWindow")
        return w
    }

    /// Пустая панель инструментов опускает кнопки окна внутрь боковой панели.
    func addToolbar(_ w: NSWindow) {
        let bar = NSToolbar(identifier: "NetPulse")
        bar.allowsUserCustomization = false
        #if compiler(>=6.0)
        if #available(macOS 15.0, *) { bar.allowsDisplayModeCustomization = false }
        #endif
        w.toolbar = bar
    }

    func activate() {
        NSApp.activate(ignoringOtherApps: true)
        // Сразу после появления в Доке система иногда пропускает первую просьбу.
        DispatchQueue.main.async { NSApp.activate(ignoringOtherApps: true) }
    }

    func openWindow(_ section: String? = nil) {
        guard let api = api, !quitting else { wanted = true; return }
        mainRelease?.invalidate()
        mainRelease = nil
        NSApp.setActivationPolicy(.regular)
        let w = window ?? makeWindow()
        window = w
        if let page = main {
            if let id = section { page.go(id) }
        } else {
            let page = Page(api.page("/", section))
            page.onMessage = { [weak self] action, body in self?.handle(action, body) }
            page.onFail = { [weak self] text in self?.showFatal(text) }
            page.sheetWindow = { [weak self] in self?.window }
            glass?.show(page.web)
            main = page
            w.makeFirstResponder(page.web)
            sendStates()
            page.set("fullscreen", w.styleMask.contains(.fullScreen))
        }
        if w.isMiniaturized { w.deminiaturize(nil) }
        w.makeKeyAndOrderFront(nil)
        activate()
        updateVisible()
    }

    func windowDidChangeOcclusionState(_ notification: Notification) { if notification.object as? NSWindow === window { updateVisible() } }
    func windowDidMiniaturize(_ notification: Notification) { updateVisible() }
    func windowDidDeminiaturize(_ notification: Notification) { updateVisible() }

    // Во весь экран кнопок окна нет, а пустая панель инструментов осталась бы полосой поверх страницы.
    func windowWillEnterFullScreen(_ notification: Notification) { window?.toolbar = nil; main?.set("fullscreen", true) }
    func windowDidFailToEnterFullScreen(_ window: NSWindow) { leftFullScreen() }
    func windowWillExitFullScreen(_ notification: Notification) { main?.set("fullscreen", false) }
    func windowDidExitFullScreen(_ notification: Notification) { leftFullScreen() }
    func leftFullScreen() {
        main?.set("fullscreen", false)
        if let w = window, w.toolbar == nil { addToolbar(w) }
    }

    func windowWillClose(_ notification: Notification) {
        guard notification.object as? NSWindow === window, !quitting else { return }
        main?.set("visible", false)
        guard statusItem != nil else { return }         // без значка закрытие окна завершает программу
        NSApp.setActivationPolicy(.accessory)
        mainRelease?.invalidate()
        mainRelease = later(30) { [weak self] in
            guard let self = self, self.window?.isVisible != true else { return }
            self.main?.close()
            self.main = nil
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { return statusItem == nil && asked }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        openWindow()
        return false
    }

    func later(_ seconds: TimeInterval, _ work: @escaping () -> Void) -> Timer {
        let t = Timer(timeInterval: seconds, repeats: false) { _ in work() }
        t.tolerance = seconds / 10                      // система будит процессор реже, вместе с другими программами
        RunLoop.main.add(t, forMode: .common)
        return t
    }

    func applyLook(_ body: [String: Any]) {
        theme = body["theme"] as? String ?? theme
        let look: NSAppearance? = theme == "dark" ? NSAppearance(named: .darkAqua) : theme == "light" ? NSAppearance(named: .aqua) : nil
        window?.appearance = look
        panel?.appearance = look
        guard let clear = (body["transparency"] as? NSNumber).map({ $0.doubleValue > 0 }) else { return }
        glass?.blurred = clear
        panelGlass?.blurred = clear
        window?.isOpaque = !clear
        window?.backgroundColor = clear ? NSColor.clear : NSColor.windowBackgroundColor
    }

    // MARK: сообщения страниц

    func handle(_ action: String, _ body: [String: Any]) {
        switch action {
        case "ready":
            if let pages = body["pages"] as? [[String]] { fillSections(pages) }
        case "look": applyLook(body)
        case "drag": dragWindow()
        case "zoom":
            switch UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") ?? "" {
            case "Minimize": window?.performMiniaturize(nil)
            case "None": break
            default: window?.performZoom(nil)
            }
        case "copy":
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(body["text"] as? String ?? "", forType: .string)
        case "save":
            save(body["filename"] as? String ?? "NetPulse.txt", body["content"] as? String ?? "", body["kind"] as? String ?? "txt")
        case "reveal":
            if let path = body["path"] as? String { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]) }
        case "openURL":
            if let s = body["url"] as? String, let url = URL(string: s), url.scheme == "https" || url.scheme == "http" { NSWorkspace.shared.open(url) }
        case "menubar": refreshMenuBar()
        case "open": closePanel(); openWindow(body["page"] as? String)
        case "size":
            if let h = body["height"] as? NSNumber { panelSized(CGFloat(h.doubleValue)) }
        case "close": closePanel()
        case "quit": NSApp.terminate(nil)
        default: NSLog("NetPulse: неизвестное действие %@", action)
        }
    }

    func dragWindow() {
        guard let w = window, NSEvent.pressedMouseButtons & 1 == 1 else { return }
        var event = NSApp.currentEvent
        if event?.type != .leftMouseDown || event?.window !== w {
            // Сообщение страницы приходит чуть позже самого нажатия.
            event = NSEvent.mouseEvent(with: .leftMouseDown, location: w.mouseLocationOutsideOfEventStream, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                       windowNumber: w.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: 1)
        }
        if let e = event { w.performDrag(with: e) }
    }

    func save(_ name: String, _ content: String, _ kind: String) {
        guard let w = window else { return }
        let p = NSSavePanel()
        p.nameFieldStringValue = name
        p.canCreateDirectories = true
        p.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        #if canImport(UniformTypeIdentifiers)
        p.allowedContentTypes = [kind == "json" ? UTType.json : UTType.plainText]
        #endif
        p.beginSheetModal(for: w) { [weak self] response in
            guard let page = self?.main else { return }
            guard response == .OK, let url = p.url else { page.js("NetCheckNative.onSaved({cancelled: true})"); return }
            do {
                try content.write(to: url, atomically: true, encoding: .utf8)
                page.js("NetCheckNative.onSaved({ok: true, path: \(Page.quote(url.path))})")
            } catch {
                page.js("NetCheckNative.onSaved({ok: false, error: \(Page.quote(error.localizedDescription))})")
            }
        }
    }

    // MARK: строка меню

    func refreshMenuBar() {
        statusTimer?.invalidate()
        guard !quitting, !asleep else { return }
        api?.call("/api/menubar") { [weak self] answer in
            guard let self = self, !self.quitting, !self.asleep else { return }
            let first = !self.asked
            self.asked = true
            // Нет ответа: сервер перезапускается после обновления. Значок остаётся на месте.
            let show = answer?["show"] as? Bool ?? (self.statusItem != nil || first)
            self.monitorOn = answer?["monitor"] as? Bool ?? self.monitorOn
            if show { self.showStatus(answer?["columns"] as? [[String]] ?? []) } else { self.hideStatus() }
            guard self.statusItem != nil else { return }
            let every = answer == nil ? 3 : (answer?["every"] as? NSNumber)?.doubleValue ?? 15
            self.statusTimer?.invalidate()
            self.statusTimer = self.later(min(60, max(1, every))) { [weak self] in self?.refreshMenuBar() }
        }
    }

    func showStatus(_ new: [[String]]) {
        if statusItem == nil {
            let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
            item.button?.target = self
            item.button?.action = #selector(statusClicked(_:))
            item.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
            item.button?.toolTip = "NetPulse"
            statusItem = item
            columns = nil
            // Без этого система замедлила бы обновление значка. Сну компьютера не мешает.
            activity = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Числа в строке меню")
        }
        let list = new.filter { $0.count == 2 }
        guard columns != list else { return }           // рисуем, только когда изменился сам текст
        columns = list
        let symbol = NSImage(systemSymbolName: "waveform.path.ecg", accessibilityDescription: nil)
        symbol?.isTemplate = true
        statusItem?.button?.image = list.isEmpty ? symbol : AppDelegate.draw(list)
        statusItem?.button?.imagePosition = .imageOnly
        statusItem?.button?.setAccessibilityLabel((["NetPulse"] + list.map { $0.joined(separator: " ") }).joined(separator: ", "))
    }

    func hideStatus() {
        closePanel()
        if let item = statusItem { NSStatusBar.system.removeStatusItem(item) }
        statusItem = nil
        if let a = activity { ProcessInfo.processInfo.endActivity(a); activity = nil }
        if window?.isVisible != true && window?.isMiniaturized != true { openWindow() }     // без значка и окна программа осталась бы невидимой
    }

    /// Столбики «подпись над числом» в шаблонное изображение: строка меню сама красит его под свой фон.
    static func draw(_ columns: [[String]]) -> NSImage {
        let center = NSMutableParagraphStyle()
        center.alignment = .center
        func text(_ s: String, _ size: CGFloat, _ weight: NSFont.Weight) -> NSAttributedString {
            return NSAttributedString(string: s, attributes: [.font: NSFont.monospacedDigitSystemFont(ofSize: size, weight: weight), .paragraphStyle: center, .foregroundColor: NSColor.black])
        }
        struct Column { let top: NSAttributedString; let bottom: NSAttributedString; let width: CGFloat; let even: Bool }
        let list: [Column] = columns.map { c in
            let even = c[0].hasPrefix("↑")              // у сети две равные строки, у остальных подпись и крупное число
            let a = text(c[0], even ? 8.5 : 7, even ? .medium : .semibold), b = text(c[1], even ? 8.5 : 10.5, .medium)
            return Column(top: a, bottom: b, width: max(even ? 54 : 30, ceil(max(a.size().width, b.size().width)) + 4), even: even)
        }
        let image = NSImage(size: NSSize(width: list.reduce(0) { $0 + $1.width }, height: 22), flipped: false) { _ in
            var x: CGFloat = 0
            for c in list {
                c.top.draw(in: NSRect(x: x, y: c.even ? 11 : 12, width: c.width, height: c.even ? 11 : 9))
                c.bottom.draw(in: NSRect(x: x, y: c.even ? 1 : 0, width: c.width, height: c.even ? 11 : 13))
                x += c.width
            }
            return true
        }
        image.isTemplate = true
        return image
    }

    @objc func statusClicked(_ sender: Any?) {
        let e = NSApp.currentEvent
        if e?.type == .rightMouseUp || e?.modifierFlags.contains(.control) == true { statusMenu(); return }
        if panel?.isVisible == true || panelWanted { closePanel() } else { openPanel() }
    }

    func statusMenu() {
        closePanel()
        let menu = NSMenu()
        for (title, action) in [("Открыть NetPulse", #selector(showWindow(_:))), ("Быстрый тест пинга", #selector(quickPing(_:))), ("Мониторинг в фоне", #selector(toggleMonitor(_:)))] {
            let i = menu.addItem(withTitle: title, action: action, keyEquivalent: "")
            i.target = self
            if action == #selector(toggleMonitor(_:)) { i.state = monitorOn ? .on : .off }
        }
        menu.addItem(NSMenuItem.separator())
        menu.addItem(withTitle: "Завершить NetPulse", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        statusItem?.menu = menu                         // меню открывается вместо панели только на этот щелчок
        statusItem?.button?.performClick(nil)
        statusItem?.menu = nil
    }

    @objc func showWindow(_ sender: Any?) { openWindow() }
    @objc func quickPing(_ sender: Any?) {
        api?.call("/api/start", "POST", ["mode": "ping", "settings": ["profile": "quick"]]) { [weak self] _ in self?.openWindow("ping") }
    }
    @objc func toggleMonitor(_ sender: Any?) {
        api?.call("/api/settings", "POST", ["monitor_enabled": !monitorOn]) { [weak self] _ in self?.refreshMenuBar() }
    }

    // MARK: панель под значком

    func openPanel() {
        guard let api = api, statusItem?.button?.window != nil else { return }
        panelRelease?.invalidate()
        panelRelease = nil
        if panel == nil {
            let p = MenuPanel(contentRect: NSRect(x: 0, y: 0, width: panelWidth, height: 600), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
            p.level = .popUpMenu
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
            p.hidesOnDeactivate = false
            p.isReleasedWhenClosed = false
            p.isRestorable = false
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = true
            p.animationBehavior = .utilityWindow
            p.delegate = self
            p.onCancel = { [weak self] in self?.closePanel() }
            let g = Glass(material: .popover, radius: 26)
            p.contentView = g
            panel = p
            panelGlass = g
        }
        panel?.appearance = window?.appearance
        if panelPage == nil {
            panelHeight = 0
            let page = Page(api.page("/panel.html"))
            page.onMessage = { [weak self] action, body in self?.handle(action, body) }
            panelGlass?.show(page.web)
            panelPage = page
            sendStates()
        }
        panelWanted = true
        panelPage?.set("visible", true)
        // Панель появляется уже с содержимым; если страница задержалась, показываем как есть.
        if panelHeight > 0 { showPanel() } else { DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in self?.showPanel() } }
    }

    func panelSized(_ height: CGFloat) {
        panelHeight = max(120, height)
        if panel?.isVisible == true { placePanel() } else { showPanel() }
    }

    func showPanel() {
        guard panelWanted, let p = panel, !p.isVisible else { return }
        placePanel()
        p.makeKeyAndOrderFront(nil)
        p.makeFirstResponder(panelPage?.web)
        DispatchQueue.main.async { [weak self] in self?.statusItem?.button?.highlight(true) }
        outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { [weak self] _ in
            guard let self = self, !self.overStatus() else { return }       // щелчок по самому значку обработает его кнопка
            self.closePanel()
        }
    }

    func placePanel() {
        guard let p = panel, let button = statusItem?.button, let w = button.window else { return }
        var r = w.convertToScreen(button.convert(button.bounds, to: nil))
        // Значку может не хватить места в строке меню: тогда он за краем экрана, а панель встаёт в правый верхний угол.
        let screen = NSScreen.screens.first(where: { $0.frame.contains(NSPoint(x: r.midX, y: r.midY)) })
        guard let area = (screen ?? NSScreen.main)?.visibleFrame else { return }
        if screen == nil { r = NSRect(x: area.maxX, y: area.maxY, width: 0, height: 0) }
        let h = min(panelHeight > 0 ? panelHeight : 600, area.height - 12), x = min(max(r.midX - panelWidth / 2, area.minX + 8), area.maxX - panelWidth - 8)
        p.setFrame(NSRect(x: x, y: min(r.minY, area.maxY) - 6 - h, width: panelWidth, height: h), display: true)
        p.invalidateShadow()
    }

    func overStatus() -> Bool {
        guard let button = statusItem?.button, let w = button.window else { return false }
        return w.convertToScreen(button.convert(button.bounds, to: nil)).insetBy(dx: -2, dy: -4).contains(NSEvent.mouseLocation)
    }

    func closePanel() {
        panelWanted = false
        if let o = outside { NSEvent.removeMonitor(o); outside = nil }
        guard let p = panel, p.isVisible || panelRelease == nil && panelPage != nil else { return }
        p.orderOut(nil)
        statusItem?.button?.highlight(false)
        panelPage?.set("visible", false)
        panelRelease?.invalidate()
        panelRelease = later(60) { [weak self] in
            guard let self = self, !self.panelWanted else { return }
            self.panelPage?.close()
            self.panelPage = nil
            self.panelRelease = nil
        }
    }

    func windowDidResignKey(_ notification: Notification) {
        guard notification.object as? NSWindow === panel, panel?.isVisible == true, !overStatus() else { return }
        closePanel()
    }

    // MARK: главное меню (без меню «Правка» в WKWebView не работают ⌘C и ⌘V)

    func buildMenu() {
        let bar = NSMenu()
        func add(_ title: String) -> NSMenu {
            let item = NSMenuItem(), menu = NSMenu(title: title)
            item.submenu = menu
            bar.addItem(item)
            return menu
        }
        @discardableResult func put(_ menu: NSMenu, _ title: String, _ action: Selector?, _ key: String = "", _ mask: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = menu.addItem(withTitle: title, action: action, keyEquivalent: key)
            i.keyEquivalentModifierMask = mask
            return i
        }
        let app = add("NetPulse")
        put(app, "О программе NetPulse", #selector(NSApplication.orderFrontStandardAboutPanel(_:)))
        app.addItem(.separator())
        put(app, "Настройки…", #selector(openSettings(_:)), ",").target = self
        app.addItem(.separator())
        put(app, "Скрыть NetPulse", #selector(NSApplication.hide(_:)), "h")
        put(app, "Скрыть остальные", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option])
        put(app, "Показать все", #selector(NSApplication.unhideAllApplications(_:)))
        app.addItem(.separator())
        put(app, "Завершить NetPulse", #selector(NSApplication.terminate(_:)), "q")

        let edit = add("Правка")
        put(edit, "Отменить", Selector(("undo:")), "z")
        put(edit, "Повторить", Selector(("redo:")), "z", [.command, .shift])
        edit.addItem(.separator())
        put(edit, "Вырезать", #selector(NSText.cut(_:)), "x")
        put(edit, "Скопировать", #selector(NSText.copy(_:)), "c")
        put(edit, "Вставить", #selector(NSText.paste(_:)), "v")
        put(edit, "Выбрать все", #selector(NSText.selectAll(_:)), "a")

        let view = add("Вид")
        for (title, action, key) in [("Обновить страницу", #selector(reloadPage(_:)), "r"), ("Увеличить", #selector(zoomIn(_:)), "+"),
                                     ("Уменьшить", #selector(zoomOut(_:)), "-"), ("Реальный размер", #selector(zoomReset(_:)), "0")] {
            put(view, title, action, key).target = self
        }
        view.addItem(.separator())
        put(view, "Во весь экран", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])

        sections = add("Раздел")

        let win = add("Окно")
        put(win, "Свернуть", #selector(NSWindow.performMiniaturize(_:)), "m")
        put(win, "Изменить масштаб", #selector(NSWindow.performZoom(_:)))
        put(win, "Закрыть", #selector(NSWindow.performClose(_:)), "w")
        NSApp.windowsMenu = win
        NSApp.mainMenu = bar
    }

    /// Разделы приходят со страницы: после обновления меню не отстанет от интерфейса.
    func fillSections(_ pages: [[String]]) {
        guard let menu = sections else { return }
        menu.removeAllItems()
        for (n, p) in pages.enumerated() where p.count == 2 && p[0] != "settings" {
            let i = menu.addItem(withTitle: p[1], action: #selector(openSection(_:)), keyEquivalent: n < 9 ? String(n + 1) : "")
            i.target = self
            i.representedObject = p[0]
        }
    }

    @objc func openSection(_ sender: NSMenuItem) { openWindow(sender.representedObject as? String) }
    @objc func openSettings(_ sender: Any?) { openWindow("settings") }
    @objc func reloadPage(_ sender: Any?) { main?.web.reload() }
    @objc func zoomIn(_ sender: Any?) { zoom(0.1) }
    @objc func zoomOut(_ sender: Any?) { zoom(-0.1) }
    @objc func zoomReset(_ sender: Any?) { main?.web.pageZoom = 1 }
    func zoom(_ step: CGFloat) { if let web = main?.web { web.pageZoom = min(1.5, max(0.8, web.pageZoom + step)) } }
}

// MARK: - точка входа

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(delegate.args.background ? .accessory : .regular)
app.run()
