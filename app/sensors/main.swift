// Датчики NetPulse. Код чтения показателей взят из «Пульса».
//
// Программа сама ничего не опрашивает: на каждую строку JSON во входном потоке отвечает одной строкой JSON.
// Нет запросов, нет и работы. Вход закрылся (NetPulse завершился) - программа завершается.
// Она только читает: ничего не меняет в работе Mac, а при запуске запирает себя (см. Lock).
//
//   {"id":1,"op":"hello"}
//   {"id":2,"op":"sample","groups":["cpu","memory"],"watched":true}
//   {"id":3,"op":"apps","network":true}
//   {"id":4,"op":"details","parts":["smart","volumes","link","health"]}
//   {"id":5,"op":"icon","pid":405,"path":"/Applications/Safari.app/Contents/MacOS/Safari"}
//   {"id":6,"op":"reset"}
//
// Без NetPulse: NetPulseSensors --dump печатает показатели и выходит.

import AppKit
import CoreWLAN
import Foundation
import IOKit
import IOKit.ps
import SystemConfiguration

let version = "3.0.0"

typealias Object = [String: Any]

private func number(_ v: Any?) -> Double? { return (v as? NSNumber)?.doubleValue }

/// В JSON нет «не числа» и бесконечности: вместо них null, то есть «датчика нет».
private func json(_ v: Double?) -> Any {
    guard let v = v, v.isFinite else { return NSNull() }
    return (v * 1000).rounded() / 1000
}
private func json(_ v: Int?) -> Any { return v.map { $0 as Any } ?? NSNull() }
private func json(_ v: String?) -> Any { return v.map { $0 as Any } ?? NSNull() }

// MARK: Время

enum Clock {
    private static let scale: Double = {
        var base = mach_timebase_info_data_t()
        mach_timebase_info(&base)
        return Double(base.numer) / Double(base.denom) / 1e9
    }()
    static func seconds(_ ticks: UInt64) -> Double { return Double(ticks) * scale }
    /// Идёт и во сне, не прыгает при переводе часов.
    static var now: Double { return seconds(mach_continuous_time()) }
}

// MARK: Запреты самому себе

/// Запреты, которые программа накладывает на себя при запуске. Следит за ними ядро macOS, до выхода их не снять.
/// Даже если в программе найдётся уязвимость, через неё нельзя отправить данные, прочитать документы или запустить чужой код.
enum Lock {
    /// Единственные программы, которые можно запускать. Они работают вне запретов: иначе macOS не отдала бы им системные сведения.
    static let ps = "/bin/ps", nettop = "/usr/bin/nettop", profiler = "/usr/sbin/system_profiler"

    /// Настоящая домашняя папка, а не из окружения: окружение можно подменить.
    private static var home: String {
        if let entry = getpwuid(getuid()), let dir = entry.pointee.pw_dir { return real(String(cString: dir)) }
        return real(NSHomeDirectory())
    }
    private static func real(_ path: String) -> String {
        guard let p = realpath(path, nil) else { return path }
        defer { free(p) }
        return String(cString: p)
    }
    /// Личная временная папка. Её адрес берётся у системы, а не из окружения.
    private static var temporary: String? {
        var path = [CChar](repeating: 0, count: Int(PATH_MAX))
        guard confstr(_CS_DARWIN_USER_TEMP_DIR, &path, path.count) > 0 else { return nil }
        return (real(String(cString: path)) as NSString).deletingLastPathComponent
    }

    /// false: эта версия macOS не приняла правила, программа работает без них.
    static func apply() -> Bool {
        func quoted(_ s: String) -> String {
            return "\"" + s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\""
        }
        let service = temporary.map { "(subpath \(quoted($0)))" } ?? ""
        let rules = """
        (version 1)
        (allow default)
        (deny network-outbound (remote ip))
        (deny network-inbound (local ip))
        (deny network-bind (local ip))
        (deny process-exec*)
        (allow process-exec* (with no-sandbox) (literal \(quoted(ps))) (literal \(quoted(nettop))) (literal \(quoted(profiler))))
        (deny signal (target others))
        (allow signal (target children))
        (deny device-camera device-microphone)
        (deny appleevent-send)
        (deny file-write*)
        (allow file-write* \(service) (regex #"^/dev/"))
        (deny file-read-data (subpath \(quoted(home))))
        (allow file-read-data (subpath \(quoted(home + "/Library/Preferences"))))
        (allow file-read-data (require-all (subpath \(quoted(home))) (regex #"[.]app(/|$)")))
        """
        return pulse_lock(rules)
    }
}

// MARK: Что это за Mac

enum Hardware {
    static let memory = ProcessInfo.processInfo.physicalMemory
    static let chip = string("machdep.cpu.brand_string")
    static let system: String = {
        let v = ProcessInfo.processInfo.operatingSystemVersion
        return "macOS \(v.majorVersion).\(v.minorVersion)" + (v.patchVersion > 0 ? ".\(v.patchVersion)" : "")
    }()
    static var booted: Double? {
        var t = timeval(), size = MemoryLayout<timeval>.size
        guard sysctlbyname("kern.boottime", &t, &size, nil, 0) == 0, t.tv_sec > 0 else { return nil }
        return Double(t.tv_sec)
    }
    static let model: String = {
        let product = IORegistryEntryFromPath(0, "IODeviceTree:/product")
        guard product != 0 else { return string("hw.model") }
        defer { IOObjectRelease(product) }
        guard let name = property(product, "product-name") as? Data else { return string("hw.model") }
        return String(decoding: name.prefix { $0 != 0 }, as: UTF8.self)
    }()

    static let gpu: (name: String, cores: Int?) = {
        for e in services("IOAccelerator") {
            defer { IOObjectRelease(e) }
            let model = property(e, "model")
            let name = (model as? Data).map { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) } ?? model as? String
            if let name = name { return (name, property(e, "gpu-core-count") as? Int) }
        }
        return (chip, nil)
    }()

    /// Номера энергоэффективных ядер. На Intel список пуст.
    static let efficiencyCores: Set<Int> = {
        var result = Set<Int>()
        let cpus = IORegistryEntryFromPath(0, "IODeviceTree:/cpus")
        guard cpus != 0 else { return result }
        defer { IOObjectRelease(cpus) }
        var it: io_iterator_t = 0
        guard IORegistryEntryGetChildIterator(cpus, "IODeviceTree", &it) == KERN_SUCCESS else { return result }
        defer { IOObjectRelease(it) }
        while case let e = IOIteratorNext(it), e != 0 {
            defer { IOObjectRelease(e) }
            if let type = property(e, "cluster-type") as? Data, type.first == UInt8(ascii: "E"),
               let id = property(e, "logical-cpu-id") as? Int { result.insert(id) }
        }
        return result
    }()

    static func string(_ key: String) -> String {
        var size = 0
        guard sysctlbyname(key, nil, &size, nil, 0) == 0, size > 0 else { return "" }
        var buf = [UInt8](repeating: 0, count: size)
        guard sysctlbyname(key, &buf, &size, nil, 0) == 0 else { return "" }
        return String(decoding: buf.prefix { $0 != 0 }, as: UTF8.self)
    }

    static func property(_ e: io_registry_entry_t, _ key: String) -> Any? {
        return IORegistryEntryCreateCFProperty(e, key as CFString, nil, 0)?.takeRetainedValue()
    }

    /// Каждый объект из списка нужно освободить.
    static func services(_ cls: String) -> [io_service_t] {
        var it: io_iterator_t = 0
        guard IOServiceGetMatchingServices(0, IOServiceMatching(cls), &it) == KERN_SUCCESS else { return [] }
        defer { IOObjectRelease(it) }
        var out: [io_service_t] = []
        while case let e = IOIteratorNext(it), e != 0 { out.append(e) }
        return out
    }

    static func hello(locked: Bool) -> Object {
        return ["version": version, "locked": locked, "model": model, "chip": chip, "system": system,
                "memory": memory, "booted": json(booted), "gpu": gpu.name, "gpu_cores": json(gpu.cores),
                "cores": ProcessInfo.processInfo.processorCount, "efficiency": efficiencyCores.sorted()]
    }
}

// MARK: Показатели

/// Вызывается только из очереди `samples`.
final class Sampler {
    private struct Drive { var read = 0.0, write = 0.0, reads = 0.0, writes = 0.0 }

    private var last: [String: Double] = [:]
    private var cache: [String: Object] = [:]
    private var lastTicks: [UInt32] = []
    private var gpus: [io_service_t] = [], gpusAt = -1000.0
    private var drives: [UInt64: Drive] = [:], virtual: [UInt64: Bool] = [:], drivesAt = 0.0
    private var linkBuffer: [UInt8] = []
    private var fanless = false
    private let host = mach_host_self()

    private func due(_ what: String, _ seconds: Double) -> Bool {
        let now = Clock.now
        if let t = last[what], now - t < seconds - 0.2 { return false }
        last[what] = now
        return true
    }

    /// После паузы: забыть старую точку отсчёта, чтобы не показать среднее за всю паузу.
    func reset() { lastTicks = []; drives = [:]; cache["cpu"] = nil; cache["disk"] = nil }

    /// Читает только те показатели, которые просили. `watched`: на них кто-то смотрит, медленные датчики опрашиваются чаще.
    func sample(_ groups: Set<String>, watched: Bool) -> Object {
        var out: Object = ["t": Clock.now, "at": Date().timeIntervalSince1970]
        func add(_ group: String, every seconds: Double = 0, _ read: () -> Object?) {
            guard groups.contains(group) else { return }
            if seconds == 0 || due(group, seconds) { cache[group] = read() }
            if let v = cache[group] { out.merge(v) { $1 } }
        }
        add("cpu") { cpu() }
        add("gpu") { gpu() }
        add("memory") { memory() }
        add("disk") { disk() }
        add("network") { network() }
        add("temp", every: watched ? 4 : 20) { temperature() }
        add("watts") { ["watts": json(pulse_system_watts())] }
        add("battery", every: watched ? 10 : 60) { ["battery": battery() ?? NSNull()] }
        add("space", every: watched ? 60 : 600) { Self.space("/System/Volumes/Data").map { ["disk_total": $0.total, "disk_free": $0.free] } }
        add("tasks", every: 4) { tasks() }
        add("fans", every: fanless ? 600 : 4) { fans() }
        add("perf") { perf() }
        return out
    }

    private func cpu() -> Object? {
        var count: natural_t = 0, infoCount: mach_msg_type_number_t = 0
        var info: processor_info_array_t?
        guard host_processor_info(host, PROCESSOR_CPU_LOAD_INFO, &count, &info, &infoCount) == KERN_SUCCESS, let list = info else { return nil }
        defer { vm_deallocate(mach_task_self_, vm_address_t(bitPattern: list), vm_size_t(infoCount) * 4) }
        let states = Int(CPU_STATE_MAX), n = Int(count)
        guard Int(infoCount) >= n * states else { return nil }
        let ticks = (0..<n * states).map { UInt32(bitPattern: list[$0]) }
        var out: Object = [:]
        if lastTicks.count == ticks.count {
            var user = 0.0, system = 0.0, total = 0.0
            let cores: [Any] = (0..<n).map { c in
                func delta(_ state: Int32) -> Double { return Double(ticks[c * states + Int(state)] &- lastTicks[c * states + Int(state)]) }
                let u = delta(CPU_STATE_USER) + delta(CPU_STATE_NICE), y = delta(CPU_STATE_SYSTEM), sum = u + y + delta(CPU_STATE_IDLE)
                user += u; system += y; total += sum
                return json(sum > 0 ? 100 * (u + y) / sum : 0)
            }
            if total > 0 {
                out["cores"] = cores
                out["cpu_user"] = json(100 * user / total)
                out["cpu_system"] = json(100 * system / total)
            }
        }
        lastTicks = ticks
        var load = [0.0, 0, 0]
        out["loads"] = getloadavg(&load, 3) == 3 ? load.map { json($0) } : []
        return out
    }

    private func gpu() -> Object? {
        if gpus.isEmpty || Clock.now - gpusAt > 60 {      // внешнюю видеокарту могли подключить или отключить
            gpus.forEach { IOObjectRelease($0) }
            gpus = Hardware.services("IOAccelerator")
            gpusAt = Clock.now
        }
        var load: Double?, used = 0.0
        for e in gpus {
            guard let p = Hardware.property(e, "PerformanceStatistics") as? Object else { continue }
            if let u = number(p["Device Utilization %"] ?? p["GPU Activity(%)"]) { load = max(load ?? 0, min(100, u)) }
            used += number(p["In use system memory"] ?? p["vramUsedBytes"]) ?? 0
        }
        return ["gpu": json(load), "gpu_mem": json(max(0, used))]
    }

    private func memory() -> Object? {
        var out: Object = ["mem_total": Hardware.memory]
        var vm = vm_statistics64()
        var count = mach_msg_type_number_t(MemoryLayout<vm_statistics64>.size / MemoryLayout<integer_t>.size)
        let ok = withUnsafeMutablePointer(to: &vm) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics64(host, HOST_VM_INFO64, $0, &count) }
        }
        if ok == KERN_SUCCESS {
            let page = UInt64(getpagesize())
            let purgeable = UInt64(vm.purgeable_count), anonymous = UInt64(vm.internal_page_count)
            out["mem_app"] = (anonymous > purgeable ? anonymous - purgeable : 0) * page
            out["mem_wired"] = UInt64(vm.wire_count) * page
            out["mem_compressed"] = UInt64(vm.compressor_page_count) * page
            out["mem_squeezed"] = vm.total_uncompressed_pages_in_compressor * page
            out["mem_cached"] = (UInt64(vm.external_page_count) + purgeable) * page
        }
        var swap = xsw_usage(), size = MemoryLayout<xsw_usage>.size
        if sysctlbyname("vm.swapusage", &swap, &size, nil, 0) == 0 { out["swap"] = swap.xsu_used }
        var level: Int32 = 1
        size = MemoryLayout<Int32>.size
        if sysctlbyname("kern.memorystatus_vm_pressure_level", &level, &size, nil, 0) == 0 { out["pressure"] = Int(level) }
        return out
    }

    /// Свободное место вместе с тем, что macOS может освободить сама. Самый дорогой запрос, поэтому редкий.
    static func space(_ path: String) -> (total: Int64, free: Int64)? {
        let keys: Set<URLResourceKey> = [.volumeTotalCapacityKey, .volumeAvailableCapacityKey, .volumeAvailableCapacityForImportantUsageKey]
        // URL создаётся заново: он кеширует значения.
        guard let v = try? URL(fileURLWithPath: path).resourceValues(forKeys: keys), let total = v.volumeTotalCapacity, total > 0 else { return nil }
        let important = v.volumeAvailableCapacityForImportantUsage ?? 0
        return (Int64(total), important > 0 ? important : Int64(v.volumeAvailableCapacity ?? 0))
    }

    private func disk() -> Object? {
        let now = Clock.now, elapsed = now - drivesAt
        var current: [UInt64: Drive] = [:], change = Drive()
        for e in Hardware.services("IOBlockStorageDriver") {
            defer { IOObjectRelease(e) }
            var id: UInt64 = 0
            guard IORegistryEntryGetRegistryEntryID(e, &id) == KERN_SUCCESS else { continue }
            if virtual[id] == nil {
                // Образы .dmg лежат на том же диске, их чтение иначе посчиталось бы дважды.
                let link = IORegistryEntrySearchCFProperty(e, kIOServicePlane, "Protocol Characteristics" as CFString, nil,
                                                           IOOptionBits(kIORegistryIterateRecursively | kIORegistryIterateParents)) as? Object
                virtual[id] = link?["Physical Interconnect"] as? String == "Virtual Interface"
            }
            guard virtual[id] == false, let st = Hardware.property(e, "Statistics") as? Object else { continue }
            let d = Drive(read: number(st["Bytes (Read)"]) ?? 0, write: number(st["Bytes (Write)"]) ?? 0,
                          reads: number(st["Operations (Read)"]) ?? 0, writes: number(st["Operations (Write)"]) ?? 0)
            current[id] = d
            // Каждый диск считается отдельно: подключённый только что не даёт ложного всплеска.
            if let o = drives[id] {
                change.read += max(0, d.read - o.read); change.write += max(0, d.write - o.write)
                change.reads += max(0, d.reads - o.reads); change.writes += max(0, d.writes - o.writes)
            }
        }
        virtual = virtual.filter { current[$0.key] != nil || $0.value }
        let known = !drives.isEmpty && elapsed > 0.2
        drives = current; drivesAt = now
        guard known else { return cache["disk"] }
        return ["disk_read": json(change.read / elapsed), "disk_write": json(change.write / elapsed),
                "disk_reads": json(change.reads / elapsed), "disk_writes": json(change.writes / elapsed)]
    }

    /// Счётчики интерфейсов как есть. Скорости и итоги считает NetPulse: счётчики живут дольше этой программы.
    private func network() -> Object? {
        var list = [PulseLink](repeating: PulseLink(), count: 64), links: Object = [:]
        let count = Int(pulse_links(&list, 64))
        if count > 0 {
            for l in list.prefix(count) {
                let name = withUnsafeBytes(of: l.name) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
                links[name] = [l.in, l.out]
            }
            return ["links": links, "links_t": Clock.now, "links_exact": true]
        }
        // Запасной путь: общий список интерфейсов.
        var mib: [Int32] = [CTL_NET, PF_ROUTE, 0, 0, NET_RT_IFLIST2, 0], len = 0
        guard sysctl(&mib, 6, nil, &len, nil, 0) == 0, len > 0 else { return nil }
        if linkBuffer.count < len { linkBuffer = [UInt8](repeating: 0, count: len + 4096) }
        len = linkBuffer.count
        guard sysctl(&mib, 6, &linkBuffer, &len, nil, 0) == 0 else { return nil }
        linkBuffer.withUnsafeBytes { raw in
            let header = MemoryLayout<if_msghdr2>.size, address = 8     // до имени в sockaddr_dl
            var at = 0
            while at + MemoryLayout<if_msghdr>.size <= len {
                let m = raw.loadUnaligned(fromByteOffset: at, as: if_msghdr.self), size = Int(m.ifm_msglen)
                guard size > 0, at + size <= len else { break }
                if Int32(m.ifm_type) == RTM_IFINFO2, size >= header + address {
                    let info = raw.loadUnaligned(fromByteOffset: at, as: if_msghdr2.self)
                    let start = at + header + address, length = Int(raw[at + header + 5])
                    if length >= 2, start + length <= at + size, raw[start] == UInt8(ascii: "e"), raw[start + 1] == UInt8(ascii: "n") {
                        links[String(decoding: raw[start..<start + length], as: UTF8.self)] = [info.ifm_data.ifi_ibytes, info.ifm_data.ifi_obytes]
                    }
                }
                at += size
            }
        }
        return ["links": links, "links_t": Clock.now, "links_exact": false]
    }

    private func temperature() -> Object? {
        let t = pulse_temps()
        let state: Int
        switch ProcessInfo.processInfo.thermalState {
        case .nominal: state = 0
        case .fair: state = 1
        case .serious: state = 2
        case .critical: state = 3
        @unknown default: state = -1
        }
        return ["t_cpu": json(t.cpu), "t_gpu": json(t.gpu), "t_max": json(t.hottest), "t_ssd": json(t.ssd), "t_battery": json(t.battery), "thermal": state]
    }

    private func fans() -> Object? {
        var f = [PulseFan](repeating: PulseFan(), count: 8)
        let n = Int(pulse_fans(&f, 8))
        fanless = n == 0
        return ["fans": f.prefix(n).map { ["rpm": json($0.rpm), "max": json($0.max)] }]
    }

    private func perf() -> Object? {
        let p = pulse_perf()
        return ["e_mhz": json(p.eMHz), "p_mhz": json(p.pMHz), "gpu_mhz": json(p.gpuMHz), "gpu_watts": json(p.gpuWatts)]
    }

    /// Заряд и оставшееся время берутся оттуда же, откуда их берёт значок батареи в строке меню.
    private func battery() -> Object? {
        guard let info = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(), let list = IOPSCopyPowerSourcesList(info)?.takeRetainedValue() as? [CFTypeRef] else { return nil }
        let sources = list.compactMap { IOPSGetPowerSourceDescription(info, $0)?.takeUnretainedValue() as? Object }
        guard let p = sources.first(where: { $0[kIOPSTypeKey] as? String == kIOPSInternalBatteryType }),
              let charge = number(p[kIOPSCurrentCapacityKey]), let limit = number(p[kIOPSMaxCapacityKey]), limit > 0 else { return nil }
        let charging = p[kIOPSIsChargingKey] as? Bool ?? false, plugged = p[kIOPSPowerSourceStateKey] as? String == kIOPSACPowerValue
        var out: Object = ["percent": json(min(100, 100 * charge / limit)), "charging": charging, "plugged": plugged]
        if let m = number(p[charging ? kIOPSTimeToFullChargeKey : kIOPSTimeToEmptyKey]), m > 0 { out["minutes"] = Int(m) }   // -1: ещё считает

        let e = IOServiceGetMatchingService(0, IOServiceMatching("AppleSmartBattery"))
        if e != 0 {
            defer { IOObjectRelease(e) }
            if let c = number(Hardware.property(e, "CycleCount")) { out["cycles"] = Int(c) }
            let data = Hardware.property(e, "BatteryData") as? Object
            let design = number(data?["DesignCapacity"]) ?? number(Hardware.property(e, "DesignCapacity"))
            let full = number(data?["NominalChargeCapacity"]) ?? number(Hardware.property(e, "NominalChargeCapacity")) ?? number(Hardware.property(e, "AppleRawMaxCapacity"))
            if let d = design, let f = full, d > 0, f > 0 { out["health"] = min(100, (100 * f / d).rounded(.down)) }
            if plugged, let w = number((Hardware.property(e, "AdapterDetails") as? Object)?["Watts"]), w > 0 { out["adapter"] = Int(w) }
        }
        return out
    }

    private func tasks() -> Object? {
        var set: processor_set_name_t = 0
        guard processor_set_default(host, &set) == KERN_SUCCESS else { return nil }
        defer { mach_port_deallocate(mach_task_self_, set) }
        var info = processor_set_load_info()
        var count = mach_msg_type_number_t(MemoryLayout<processor_set_load_info>.size / MemoryLayout<integer_t>.size)
        let ok = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { processor_set_statistics(set, PROCESSOR_SET_LOAD_INFO, $0, &count) }
        }
        return ok == KERN_SUCCESS ? ["tasks": Int(info.task_count), "threads": Int(info.thread_count)] : nil
    }
}

// MARK: Редкие сведения

/// Вызывается только из очереди `slow`.
final class Details {
    private var last: [String: Double] = [:]
    private var cache: Object = [:]

    private func due(_ what: String, _ seconds: Double) -> Bool {
        let now = Clock.now
        if let t = last[what], now - t < seconds - 0.2 { return false }
        last[what] = now
        return true
    }

    func read(_ parts: Set<String>) -> Object {
        if parts.contains("smart"), due("smart", 1800) {
            var s = PulseSmart()
            cache["smart"] = pulse_smart(&s)
                ? ["wear": json(s.wear), "read": json(s.readBytes), "written": json(s.writtenBytes), "hours": json(s.hours), "cycles": json(s.cycles), "warning": s.warning] as Object
                : NSNull()
        }
        if parts.contains("volumes"), due("volumes", 10) { cache["volumes"] = volumes() }
        if parts.contains("link"), due("link", 5) { cache["link"] = link() ?? NSNull() }
        if parts.contains("health"), due("health", 1800) { cache["health"] = json(Self.batteryHealth()) }
        return cache.filter { parts.contains($0.key) }
    }

    /// То же число, что в Системных настройках: macOS сглаживает его по-своему.
    private static func batteryHealth() -> Double? {
        guard let data = Tool.run(Lock.profiler, ["-json", "SPPowerDataType"], timeout: 10),
              let root = try? JSONSerialization.jsonObject(with: data) as? Object else { return nil }
        for item in root["SPPowerDataType"] as? [Object] ?? [] {
            if let health = item["sppower_battery_health_info"] as? Object, let text = health["sppower_battery_health_maximum_capacity"] as? String,
               let v = Double(text.filter { $0.isNumber }), (1...100).contains(v) { return v }
        }
        return nil
    }

    private func volumes() -> [Object] {
        let keys: [URLResourceKey] = [.volumeLocalizedNameKey, .volumeIsInternalKey]
        let urls = FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys: keys, options: [.skipHiddenVolumes]) ?? []
        return urls.compactMap { url in
            guard let v = Sampler.space(url.path) else { return nil }
            let info = try? url.resourceValues(forKeys: Set(keys))
            return ["id": url.path, "name": info?.volumeLocalizedName ?? url.lastPathComponent, "total": v.total, "free": v.free, "external": !(info?.volumeIsInternal ?? true)]
        }
    }

    private func link() -> Object? {
        guard let store = SCDynamicStoreCreate(nil, "NetPulse" as CFString, nil, nil) else { return nil }
        func state(_ path: String) -> Object? { return SCDynamicStoreCopyValue(store, "State:/Network/\(path)" as CFString) as? Object }
        guard let route = state("Global/IPv4") ?? state("Global/IPv6"), let device = route["PrimaryInterface"] as? String else { return nil }
        var out: Object = ["device": device]
        out["address"] = json(((state("Interface/\(device)/IPv4") ?? state("Interface/\(device)/IPv6"))?["Addresses"] as? [String])?.first)
        out["router"] = json(route["Router"] as? String)
        let all = SCNetworkInterfaceCopyAll() as? [SCNetworkInterface] ?? []
        let match = all.first { SCNetworkInterfaceGetBSDName($0) as String? == device }
        let vpn = device.hasPrefix("utun") || device.hasPrefix("ipsec") || device.hasPrefix("ppp")
        out["vpn"] = vpn
        out["name"] = match.flatMap { SCNetworkInterfaceGetLocalizedDisplayName($0) as String? } ?? (vpn ? "VPN" : device)
        if let wifi = CWWiFiClient.shared().interface(), wifi.interfaceName == device || vpn, wifi.rssiValue() < 0 {
            out["signal"] = wifi.rssiValue()
            out["noise"] = wifi.noiseMeasurement() < 0 ? wifi.noiseMeasurement() : NSNull()
            out["rate"] = wifi.transmitRate() > 0 ? json(wifi.transmitRate()) : NSNull()
            if let c = wifi.wlanChannel() {
                let band: Double?
                switch c.channelBand {
                case .band2GHz: band = 2.4
                case .band5GHz: band = 5
                case .band6GHz: band = 6
                default: band = nil
                }
                out["channel"] = c.channelNumber
                out["band"] = json(band)
            }
        }
        return out
    }
}

// MARK: Программы

/// Запуск системных утилит: только по полному пути, с пустым окружением, с пределом времени и объёма ответа.
enum Tool {
    static func run(_ path: String, _ arguments: [String], timeout: Double = 5, limit: Int = 4 << 20) -> Data? {
        let process = Process(), output = Pipe()
        process.executableURL = URL(fileURLWithPath: path)
        process.arguments = arguments
        process.environment = ["LC_ALL": "en_US.UTF-8"]
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        guard (try? process.run()) != nil else { return nil }
        let pid = process.processIdentifier, guardian = Guardian()
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + timeout) { guardian.stop(pid) }
        var data = Data()
        while let chunk = try? output.fileHandleForReading.read(upToCount: 1 << 16), !chunk.isEmpty {
            data.append(chunk)
            if data.count > limit { kill(pid, SIGKILL); break }
        }
        process.waitUntilExit()
        guardian.finish()
        return process.terminationReason == .exit && process.terminationStatus == 0 && data.count <= limit ? data : nil
    }

    /// Не даёт послать сигнал процессу, который уже завершился: его номер мог достаться другому.
    private final class Guardian {
        private let lock = NSLock()
        private var running = true
        func stop(_ pid: pid_t) { lock.lock(); if running { kill(pid, SIGKILL) }; lock.unlock() }
        func finish() { lock.lock(); running = false; lock.unlock() }
    }
}

/// Вызывается только из очереди `programs`.
final class ProcessSampler {
    private struct Known { let path: String; let owner: Int32; var cpu: Double; var gpu: Double?; var disk: Double? }
    private struct Row { let id: Int32; let path: String; var cpu = 0.0; var memory: UInt64 = 0; var gpu: Double?; var disk: Double?; var network: Double? }
    private var known: [Int32: Known] = [:]
    private var traffic: [Int32: Double] = [:]
    private var names: [String: String] = [:]
    private var measured = -1000.0, trafficMeasured = -1000.0

    /// Список берётся из ps: он видит и системные процессы, недоступные обычной программе.
    /// `rated`: false, пока для скоростей нет второго замера; `complete`: есть всё, что просили.
    func sample(network: Bool) -> Object? {
        // Время процессов ps считает с шагом 0,01 с: на слишком коротком отрезке нагрузка вышла бы грубой.
        let early = 0.8 - (Clock.now - measured)
        if early > 0 { Thread.sleep(forTimeInterval: early) }
        var list: Data?, flows: Data?
        let group = DispatchGroup(), queue = DispatchQueue.global(qos: .utility), lock = NSLock()
        queue.async(group: group) { let v = Tool.run(Lock.ps, ["-Axo", "pid=,time=,rss=,comm="]); lock.lock(); list = v; lock.unlock() }
        if network {
            queue.async(group: group) { let v = Tool.run(Lock.nettop, ["-P", "-x", "-L", "1", "-J", "bytes_in,bytes_out"]); lock.lock(); flows = v; lock.unlock() }
        }
        group.wait()
        guard let text = list else { return nil }
        let bytes = flows.map(Self.totals), graphics = Self.graphics()

        let now = Clock.now, elapsed = now - measured
        let fresh = elapsed < 20        // после долгой паузы вышло бы среднее за всю паузу
        let sent = bytes.flatMap { rates($0, now) }
        var seen: [Int32: Known] = [:], groups: [Int32: [Row]] = [:]
        for (pid, time, rss, path) in Self.rows(text) {
            let old = known[pid].flatMap { $0.path == path ? $0 : nil }     // тот же номер мог достаться другой программе
            let usage = Self.usage(pid)
            let new = Known(path: path, owner: old?.owner ?? pulse_responsible(pid), cpu: usage?.cpu ?? time,
                            gpu: graphics.isEmpty ? nil : graphics[pid] ?? 0, disk: usage?.disk)
            seen[pid] = new
            var row = Row(id: pid, path: path, memory: usage?.memory ?? rss * 1024, network: sent.map { $0[pid] ?? 0 })
            if fresh, let old = old {
                row.cpu = max(0, new.cpu - old.cpu) / elapsed * 100
                if let a = new.gpu, let b = old.gpu { row.gpu = max(0, a - b) / elapsed * 100 }
                if let a = new.disk, let b = old.disk { row.disk = max(0, a - b) / elapsed }
            }
            groups[new.owner == 0 ? pid : new.owner, default: []].append(row)
        }
        known = seen; measured = now
        var apps: [Object] = []
        for (owner, rows) in groups {
            // Главная программа могла уже закрыться, тогда процессы показываются сами по себе.
            if let main = seen[owner] { apps.append(describe(owner, main.path, rows)) }
            else { apps += rows.map { describe($0.id, $0.path, [$0]) } }
        }
        return ["apps": apps, "rated": fresh, "complete": fresh && (!network || sent != nil), "t": now]
    }

    private func describe(_ id: Int32, _ path: String, _ rows: [Row]) -> Object {
        var cpu = 0.0, memory: UInt64 = 0, gpu: Double?, disk: Double?, network: Double?
        for r in rows {
            cpu += r.cpu; memory += r.memory
            if let v = r.gpu { gpu = (gpu ?? 0) + v }
            if let v = r.disk { disk = (disk ?? 0) + v }
            if let v = r.network { network = (network ?? 0) + v }
        }
        let file = (path as NSString).lastPathComponent
        let members: [Object] = rows.sorted { ($0.cpu, $0.memory) > ($1.cpu, $1.memory) }.map {
            ["id": $0.id, "path": $0.path, "name": ($0.path as NSString).lastPathComponent, "cpu": json($0.cpu), "memory": $0.memory,
             "gpu": json($0.gpu), "disk": json($0.disk), "network": json($0.network)]
        }
        return ["id": id, "path": path, "name": name(id, path), "note": json(path.contains(".app/") ? nil : Self.notes[file]),
                "cpu": json(cpu), "memory": memory, "gpu": json(gpu), "disk": json(disk), "network": json(network), "members": members]
    }

    /// «Карты» вместо Maps: имя на языке системы. У программ в необычной упаковке (Steam) его знает только сама macOS.
    private func name(_ id: Int32, _ path: String) -> String {
        if let n = names[path] { return n }
        var n = (path as NSString).lastPathComponent
        if let r = path.range(of: ".app/") {
            n = FileManager.default.displayName(atPath: String(path[..<r.lowerBound]) + ".app")
            if n.hasSuffix(".app") { n.removeLast(4) }
        } else if let running = NSRunningApplication(processIdentifier: id)?.localizedName, !running.isEmpty { n = running }
        if names.count > 4000 { names = [:] }
        names[path] = n
        return n
    }

    /// Те же показатели, что в Мониторинге системы. Для чужих процессов недоступны.
    private static func usage(_ pid: Int32) -> (cpu: Double, memory: UInt64, disk: Double)? {
        var u = rusage_info_v4()
        let r = withUnsafeMutablePointer(to: &u) {
            $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V4, $0) }
        }
        guard r == 0 else { return nil }
        return (Clock.seconds(u.ri_user_time &+ u.ri_system_time), u.ri_phys_footprint, Double(u.ri_diskio_bytesread) + Double(u.ri_diskio_byteswritten))
    }

    /// Сколько секунд работала видеокарта на каждый процесс. Счёт ведёт графический драйвер Apple Silicon, на Intel ответ пуст.
    private static func graphics() -> [Int32: Double] {
        var out: [Int32: Double] = [:]
        for gpu in Hardware.services("IOAccelerator") {
            defer { IOObjectRelease(gpu) }
            var clients: io_iterator_t = 0
            guard IORegistryEntryGetChildIterator(gpu, kIOServicePlane, &clients) == KERN_SUCCESS else { continue }
            defer { IOObjectRelease(clients) }
            while case let e = IOIteratorNext(clients), e != 0 {
                defer { IOObjectRelease(e) }
                // Создатель записан строкой «pid 405, WindowServer».
                guard let usage = Hardware.property(e, "AppUsage") as? [Object], !usage.isEmpty,
                      let creator = Hardware.property(e, "IOUserClientCreator") as? String, creator.hasPrefix("pid "),
                      let pid = Int32(creator.dropFirst(4).prefix { $0 != "," }) else { continue }
                out[pid, default: 0] += usage.reduce(0) { $0 + ((($1["accumulatedGPUTime"] as? NSNumber)?.doubleValue ?? 0) / 1e9) }
            }
        }
        return out
    }

    /// Строки вида «  123   4:05.67  8912 /путь/к/программе».
    private static func rows(_ data: Data) -> [(Int32, Double, UInt64, String)] {
        return String(decoding: data, as: UTF8.self).split(separator: "\n").compactMap { line in
            let f = line.split(separator: " ", maxSplits: 3, omittingEmptySubsequences: true)
            guard f.count == 4, let pid = Int32(f[0]), let rss = UInt64(f[2]), f[3].first != "(" else { return nil }
            let time = f[1].split(separator: ":").reduce(0.0) { $0 * 60 + (Double($1) ?? 0) }
            return (pid, time, rss, f[3].trimmingCharacters(in: .whitespaces))
        }
    }

    /// Строки вида «Имя.123,принято,отправлено,». Счётчики с начала каждого соединения.
    private static func totals(_ data: Data) -> [Int32: Double] {
        var out: [Int32: Double] = [:]
        for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
            let f = line.split(separator: ",", omittingEmptySubsequences: false)
            guard f.count >= 3, let dot = f[0].lastIndex(of: "."), let pid = Int32(f[0][f[0].index(after: dot)...]),
                  let down = Double(f[1]), let up = Double(f[2]) else { continue }
            out[pid, default: 0] += down + up
        }
        return out
    }

    private func rates(_ new: [Int32: Double], _ now: Double) -> [Int32: Double]? {
        let elapsed = now - trafficMeasured, old = traffic
        traffic = new; trafficMeasured = now
        guard elapsed < 20, elapsed > 0.2 else { return nil }
        return new.reduce(into: [:]) { out, e in if let o = old[e.key], e.value > o { out[e.key] = (e.value - o) / elapsed } }
    }

    private static let notes = [
        "WindowServer": "рисует окна на экране", "kernel_task": "ядро macOS", "launchd": "запускает программы и службы",
        "mds": "поиск Spotlight", "mds_stores": "поиск Spotlight", "mdworker": "поиск Spotlight", "mdworker_shared": "поиск Spotlight",
        "corespotlightd": "поиск Spotlight", "mdbulkimport": "поиск Spotlight", "backupd": "резервные копии Time Machine",
        "photoanalysisd": "распознаёт лица и сцены в Фото", "mediaanalysisd": "анализирует фото и видео", "photolibraryd": "медиатека Фото",
        "cloudd": "синхронизация iCloud", "bird": "файлы iCloud Drive", "fileproviderd": "облачные диски",
        "softwareupdated": "обновления macOS", "mobileassetd": "загружает компоненты macOS", "nsurlsessiond": "фоновые загрузки",
        "coreaudiod": "звук", "bluetoothd": "Bluetooth", "airportd": "Wi-Fi", "mDNSResponder": "ищет адреса сайтов и устройств",
        "trustd": "проверяет сертификаты", "syspolicyd": "проверяет безопасность программ", "XprotectService": "защита от вредоносных программ",
        "XProtect": "защита от вредоносных программ", "fseventsd": "следит за изменениями файлов", "logd": "системный журнал",
        "cfprefsd": "настройки программ", "powerd": "питание", "locationd": "геопозиция", "sharingd": "AirDrop и общий доступ",
        "rapportd": "связь с вашими устройствами", "configd": "настройки сети", "distnoted": "уведомления между программами",
        "diskarbitrationd": "подключение дисков", "thermalmonitord": "следит за нагревом", "tccd": "разрешения программ",
        "opendirectoryd": "учётные записи", "deleted": "освобождает место на диске", "screensharingd": "общий экран",
    ]
}

// MARK: Значки программ

/// Вызывается только из главной очереди.
enum Icons {
    static func png(_ pid: Int32, _ path: String, side: Int = 40) -> Data? {
        let app = path.range(of: ".app/").map { NSWorkspace.shared.icon(forFile: String(path[..<$0.lowerBound]) + ".app") }
        let image = app ?? NSRunningApplication(processIdentifier: pid).flatMap { $0.activationPolicy == .prohibited ? nil : $0.icon }
        guard let icon = image,
              let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8, samplesPerPixel: 4,
                                         hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
              let context = NSGraphicsContext(bitmapImageRep: rep) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        context.imageInterpolation = .high
        icon.draw(in: NSRect(x: 0, y: 0, width: side, height: side), from: .zero, operation: .copy, fraction: 1)
        NSGraphicsContext.restoreGraphicsState()
        return rep.representation(using: .png, properties: [:])
    }
}

// MARK: Запросы и ответы

final class Server {
    private let samples = DispatchQueue(label: "netpulse.samples", qos: .utility)
    private let programs = DispatchQueue(label: "netpulse.programs", qos: .utility)
    private let slow = DispatchQueue(label: "netpulse.slow", qos: .utility)
    private let sampler = Sampler(), processes = ProcessSampler(), details = Details()
    private let output = NSLock()
    private let locked: Bool

    init(locked: Bool) { self.locked = locked }

    func start() {
        let reader = Thread { [self] in
            while let line = readLine(strippingNewline: true) { if !line.isEmpty { handle(line) } }
            exit(0)     // NetPulse завершился
        }
        reader.name = "netpulse.requests"
        reader.start()
    }

    private func send(_ id: Any, _ data: Object?, error: String? = nil) {
        var reply: Object = ["id": id, "ok": data != nil]
        if let d = data { reply["data"] = d } else { reply["error"] = error ?? "нет данных" }
        if !JSONSerialization.isValidJSONObject(reply) { reply = ["id": id, "ok": false, "error": "ответ не записывается в JSON"] }
        guard var bytes = try? JSONSerialization.data(withJSONObject: reply, options: [.withoutEscapingSlashes]) else { return }
        bytes.append(10)
        output.lock()
        bytes.withUnsafeBytes { _ = fwrite($0.baseAddress, 1, $0.count, stdout) }
        fflush(stdout)
        output.unlock()
    }

    private func handle(_ line: String) {
        guard let r = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? Object, let id = r["id"], let op = r["op"] as? String else {
            return send(NSNull(), nil, error: "запрос не разобран")
        }
        switch op {
        case "hello": samples.async { [self] in send(id, Hardware.hello(locked: locked)) }
        case "reset": samples.async { [self] in sampler.reset(); send(id, [:]) }
        case "sample":
            let groups = Set(r["groups"] as? [String] ?? []), watched = r["watched"] as? Bool ?? false
            samples.async { [self] in autoreleasepool { send(id, sampler.sample(groups, watched: watched)) } }
        case "apps":
            let network = r["network"] as? Bool ?? false
            programs.async { [self] in autoreleasepool { send(id, processes.sample(network: network)) } }
        case "details":
            let parts = Set(r["parts"] as? [String] ?? [])
            slow.async { [self] in autoreleasepool { send(id, details.read(parts)) } }
        case "icon":
            let pid = Int32(truncatingIfNeeded: r["pid"] as? Int ?? 0), path = r["path"] as? String ?? ""
            DispatchQueue.main.async { [self] in autoreleasepool { send(id, ["png": Icons.png(pid, path)?.base64EncodedString() ?? NSNull()] as Object) } }
        default: send(id, nil, error: "неизвестный запрос")
        }
    }
}

let everything: Set<String> = ["cpu", "gpu", "memory", "disk", "network", "temp", "watts", "battery", "space", "tasks", "fans", "perf"]
let locked = Lock.apply()   // раньше всего остального

if CommandLine.arguments.contains("--dump") {
    let sampler = Sampler(), processes = ProcessSampler()
    _ = sampler.sample(everything, watched: true)
    _ = processes.sample(network: true)
    Thread.sleep(forTimeInterval: 3)
    var out: Object = ["mac": Hardware.hello(locked: locked), "now": sampler.sample(everything, watched: true),
                       "details": Details().read(["smart", "volumes", "link", "health"])]
    if let p = processes.sample(network: true), let apps = p["apps"] as? [Object] {
        out["apps"] = apps.sorted { (number($0["cpu"]) ?? 0) > (number($1["cpu"]) ?? 0) }.prefix(10).map { a -> Object in
            var short = a; short["members"] = (a["members"] as? [Object])?.count; return short
        }
    }
    if let data = try? JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]) {
        print(String(decoding: data, as: UTF8.self))
    }
    exit(0)
}

let server = Server(locked: locked)
server.start()
dispatchMain()
