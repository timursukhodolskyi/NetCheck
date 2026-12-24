#include "Native.h"
#include <IOKit/IOCFPlugIn.h>
#include <IOKit/IOKitLib.h>
#include <dlfcn.h>
#include <mach/mach_time.h>
#include <math.h>
#include <net/if_mib.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/sysctl.h>

// Порт IOKit по умолчанию. Его имя в SDK менялось, значение всегда ноль.
#define AnyPort MACH_PORT_NULL

static double seconds(uint64_t ticks) {
    static mach_timebase_info_data_t base;
    if (!base.denom) mach_timebase_info(&base);
    return (double)ticks * base.numer / base.denom / 1e9;
}

static bool plausible(double celsius) { return celsius > 5 && celsius < 130; }

// MARK: SMC

typedef struct { uint8_t major, minor, build, reserved; uint16_t release; } SMCVersion;
typedef struct { uint16_t version, length; uint32_t cpu, gpu, memory; } SMCLimits;
typedef struct { uint32_t size, type; uint8_t attributes; } SMCInfo;
typedef struct {
    uint32_t key;
    SMCVersion version;
    SMCLimits limits;
    SMCInfo info;
    uint8_t result, status, command;
    uint32_t index;
    uint8_t bytes[32];
} SMCMessage;
_Static_assert(sizeof(SMCMessage) == 80, "Размер сообщения SMC задан ядром");

// Команды записи (6) здесь намеренно нет.
enum { SMCReadBytes = 5, SMCReadIndex = 8, SMCReadInfo = 9 };
typedef struct { uint32_t key, type, size; } SMCKey;

#define CODE(a, b, c, d) ((uint32_t)(a) << 24 | (uint32_t)(b) << 16 | (uint32_t)(c) << 8 | (uint32_t)(d))

static io_connect_t smc(void) {
    static io_connect_t connection;
    static bool tried;
    if (!tried) {
        tried = true;
        io_service_t service = IOServiceGetMatchingService(AnyPort, IOServiceMatching("AppleSMC"));
        if (service) {
            if (IOServiceOpen(service, mach_task_self(), 0, &connection) != KERN_SUCCESS) connection = 0;
            IOObjectRelease(service);
        }
    }
    return connection;
}

static bool smcCall(const SMCMessage *in, SMCMessage *out) {
    size_t size = sizeof *out;
    memset(out, 0, sizeof *out);
    return smc() && IOConnectCallStructMethod(smc(), 2, in, sizeof *in, out, &size) == KERN_SUCCESS
        && size == sizeof *out && out->result == 0;
}

static bool smcFind(uint32_t code, SMCKey *out) {
    SMCMessage in = { .key = code, .command = SMCReadInfo }, reply;
    if (!smcCall(&in, &reply) || reply.info.size == 0 || reply.info.size > sizeof reply.bytes) return false;
    *out = (SMCKey){ code, reply.info.type, reply.info.size };
    return true;
}

static double smcRead(const SMCKey *key) {
    SMCMessage in = { .key = key->key, .info = { .size = key->size }, .command = SMCReadBytes }, reply;
    if (!smcCall(&in, &reply)) return NAN;
    const uint8_t *b = reply.bytes;
    if (key->type == CODE('f', 'l', 't', ' ') && key->size == 4) { float f; memcpy(&f, b, 4); return f; }
    if (key->type == CODE('s', 'p', '7', '8') && key->size == 2) return (int16_t)(b[0] << 8 | b[1]) / 256.0;
    if (key->type == CODE('f', 'p', 'e', '2') && key->size == 2) return (b[0] << 8 | b[1]) / 4.0;
    if (key->type == CODE('u', 'i', '8', ' ') && key->size == 1) return b[0];
    if (key->type == CODE('u', 'i', '3', '2') && key->size == 4) return (double)CODE(b[0], b[1], b[2], b[3]);
    return NAN;
}

static double smcValue(uint32_t code) {
    SMCKey key;
    return smcFind(code, &key) ? smcRead(&key) : NAN;
}

// MARK: Температура

enum { MaxSensors = 256 };
typedef struct { SMCKey keys[MaxSensors]; int count; } SensorList;
static SensorList cpuSensors, gpuSensors, batterySensors, ssdSensors;

static void addSensor(SensorList *list, uint32_t code) {
    SMCKey key;
    if (list->count < MaxSensors && smcFind(code, &key) && plausible(smcRead(&key))) list->keys[list->count++] = key;
}

static void findSensors(void) {
    // Apple Silicon: Tp и Te стоят у ядер процессора, Tg у видеокарты. Набор зависит от модели, поэтому перебираем все.
    double total = smcValue(CODE('#', 'K', 'E', 'Y'));
    uint32_t count = total > 0 && total < 20000 ? (uint32_t)total : 0;
    for (uint32_t i = 0; i < count; i++) {
        SMCMessage in = { .command = SMCReadIndex, .index = i }, reply;
        if (!smcCall(&in, &reply)) continue;
        uint32_t prefix = reply.key >> 16;
        if (prefix == ('T' << 8 | 'p') || prefix == ('T' << 8 | 'e')) addSensor(&cpuSensors, reply.key);
        else if (prefix == ('T' << 8 | 'g')) addSensor(&gpuSensors, reply.key);
    }
    // Intel: у датчиков постоянные имена.
    if (!cpuSensors.count) {
        addSensor(&cpuSensors, CODE('T', 'C', '0', 'P'));
        addSensor(&cpuSensors, CODE('T', 'C', '0', 'E'));
        addSensor(&cpuSensors, CODE('T', 'C', '0', 'F'));
        addSensor(&gpuSensors, CODE('T', 'G', '0', 'P'));
        addSensor(&gpuSensors, CODE('T', 'G', '0', 'D'));
    }
    addSensor(&ssdSensors, CODE('T', 'H', '0', 'x'));
    addSensor(&batterySensors, CODE('T', 'B', '0', 'T'));
    addSensor(&batterySensors, CODE('T', 'B', '1', 'T'));
    addSensor(&batterySensors, CODE('T', 'B', '2', 'T'));
}

static double average(const SensorList *list, double *hottest) {
    double sum = 0;
    int used = 0;
    for (int i = 0; i < list->count; i++) {
        double v = smcRead(&list->keys[i]);
        if (!plausible(v)) continue;
        sum += v;
        used++;
        if (hottest && !(*hottest >= v)) *hottest = v;
    }
    return used ? sum / used : NAN;
}

typedef struct __IOHIDEvent *HIDEvent;
typedef struct __IOHIDServiceClient *HIDService;
typedef struct __IOHIDEventSystemClient *HIDClient;
extern HIDClient IOHIDEventSystemClientCreate(CFAllocatorRef);
extern int IOHIDEventSystemClientSetMatching(HIDClient, CFDictionaryRef);
extern CFArrayRef IOHIDEventSystemClientCopyServices(HIDClient);
extern HIDEvent IOHIDServiceClientCopyEvent(HIDService, int64_t, int32_t, int64_t);
extern CFTypeRef IOHIDServiceClientCopyProperty(HIDService, CFStringRef);
extern double IOHIDEventGetFloatValue(HIDEvent, int32_t);

// Запасной путь для моделей, где SMC не отдаёт температуру. Опрос этих датчиков втрое медленнее.
static void hidTemps(PulseTemps *out) {
    static HIDClient client;
    static CFArrayRef services;
    if (!client) {
        int page = 0xff00, usage = 5;
        CFNumberRef p = CFNumberCreate(NULL, kCFNumberIntType, &page), u = CFNumberCreate(NULL, kCFNumberIntType, &usage);
        const void *keys[] = { CFSTR("PrimaryUsagePage"), CFSTR("PrimaryUsage") }, *values[] = { p, u };
        CFDictionaryRef match = CFDictionaryCreate(NULL, keys, values, 2, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
        client = IOHIDEventSystemClientCreate(kCFAllocatorDefault);
        if (client) {
            IOHIDEventSystemClientSetMatching(client, match);
            services = IOHIDEventSystemClientCopyServices(client);
        }
        CFRelease(match);
        CFRelease(p);
        CFRelease(u);
    }
    if (!services) return;
    double sum[4] = { 0 };
    int used[4] = { 0 };
    for (CFIndex i = 0; i < CFArrayGetCount(services); i++) {
        HIDService service = (HIDService)CFArrayGetValueAtIndex(services, i);
        CFTypeRef name = IOHIDServiceClientCopyProperty(service, CFSTR("Product"));
        char text[64] = "";
        if (name && CFGetTypeID(name) == CFStringGetTypeID()) CFStringGetCString((CFStringRef)name, text, sizeof text, kCFStringEncodingUTF8);
        if (name) CFRelease(name);
        int kind = strstr(text, "GPU MTR") ? 1 : strstr(text, "tdie") || strstr(text, "ACC MTR") ? 0
                 : strstr(text, "NAND") ? 2 : strstr(text, "battery") ? 3 : -1;
        if (kind < 0) continue;
        HIDEvent event = IOHIDServiceClientCopyEvent(service, 15, 0, 0);
        if (!event) continue;
        double v = IOHIDEventGetFloatValue(event, 15 << 16);
        CFRelease(event);
        if (!plausible(v)) continue;
        sum[kind] += v;
        used[kind]++;
        if (kind < 2 && !(out->hottest >= v)) out->hottest = v;
    }
    double *slots[] = { &out->cpu, &out->gpu, &out->ssd, &out->battery };
    for (int k = 0; k < 4; k++) if (used[k] && isnan(*slots[k])) *slots[k] = sum[k] / used[k];
}

PulseTemps pulse_temps(void) {
    static bool searched;
    if (!searched) { searched = true; findSensors(); }
    PulseTemps t = { NAN, NAN, NAN, NAN, NAN };
    t.cpu = average(&cpuSensors, &t.hottest);
    t.gpu = average(&gpuSensors, &t.hottest);
    t.ssd = average(&ssdSensors, NULL);
    t.battery = average(&batterySensors, NULL);
    if (isnan(t.cpu)) hidTemps(&t);
    return t;
}

int pulse_fans(PulseFan *out, int capacity) {
    double count = smcValue(CODE('F', 'N', 'u', 'm'));
    int n = count > 0 && count < 10 ? (int)count : 0, found = 0;
    for (int i = 0; i < n && found < capacity; i++) {
        double rpm = smcValue(CODE('F', '0' + i, 'A', 'c'));
        if (isnan(rpm) || rpm < 0) continue;
        out[found++] = (PulseFan){ rpm, smcValue(CODE('F', '0' + i, 'M', 'x')) };
    }
    return found;
}

double pulse_system_watts(void) {
    static SMCKey key;
    static int state;   // 0 не искали, 1 есть, -1 нет
    if (!state) state = smcFind(CODE('P', 'S', 'T', 'R'), &key) ? 1 : -1;
    double w = state > 0 ? smcRead(&key) : NAN;
    return w > 0 && w < 2000 ? w : NAN;
}

// MARK: Частоты и мощность видеокарты (IOReport)
// Мощность процессора с macOS 27 доступна только программам самой Apple, поэтому её здесь нет.

typedef struct Subscription *SubscriptionRef;
static struct {
    CFMutableDictionaryRef (*copyChannels)(CFStringRef, CFStringRef, uint64_t, uint64_t, uint64_t);
    void (*merge)(CFMutableDictionaryRef, CFMutableDictionaryRef, CFTypeRef);
    SubscriptionRef (*subscribe)(void *, CFMutableDictionaryRef, CFMutableDictionaryRef *, uint64_t, CFTypeRef);
    CFDictionaryRef (*sample)(SubscriptionRef, CFMutableDictionaryRef, CFTypeRef);
    CFDictionaryRef (*delta)(CFDictionaryRef, CFDictionaryRef, CFTypeRef);
    CFStringRef (*group)(CFDictionaryRef);
    CFStringRef (*name)(CFDictionaryRef);
    CFStringRef (*unit)(CFDictionaryRef);
    CFStringRef (*stateName)(CFDictionaryRef, int32_t);
    int32_t (*stateCount)(CFDictionaryRef);
    int64_t (*residency)(CFDictionaryRef, int32_t);
    int64_t (*integer)(CFDictionaryRef, int32_t);
    SubscriptionRef subscription;
    CFMutableDictionaryRef channels;
    CFDictionaryRef last;
    uint64_t lastTime;
} report;

typedef struct { double mhz[64]; int count; } FrequencyTable;
static FrequencyTable eTable, pTable, gTable;

static void loadTable(io_service_t pmgr, CFStringRef key, FrequencyTable *table) {
    CFTypeRef data = IORegistryEntryCreateCFProperty(pmgr, key, NULL, 0);
    if (data && CFGetTypeID(data) == CFDataGetTypeID()) {
        CFIndex n = CFDataGetLength((CFDataRef)data) / 8;
        const uint8_t *bytes = CFDataGetBytePtr((CFDataRef)data);
        for (CFIndex i = 0; i < n && i < 64; i++) {
            uint32_t v;
            memcpy(&v, bytes + i * 8, 4);
            // До M3 частоты записаны в герцах, позже в килогерцах.
            table->mhz[table->count++] = v > 100000000 ? v / 1e6 : v / 1e3;
        }
    }
    if (data) CFRelease(data);
}

static bool nameContains(CFDictionaryRef channel, CFStringRef text) {
    CFStringRef name = report.name(channel);
    return name && CFStringFind(name, text, 0).location != kCFNotFound;
}

static bool openReport(void) {
    void *lib = dlopen("/usr/lib/libIOReport.dylib", RTLD_NOW | RTLD_LOCAL);
    if (!lib) return false;
#define LOAD(field, symbol) if (!(*(void **)&report.field = dlsym(lib, symbol))) return false
    LOAD(copyChannels, "IOReportCopyChannelsInGroup");
    LOAD(merge, "IOReportMergeChannels");
    LOAD(subscribe, "IOReportCreateSubscription");
    LOAD(sample, "IOReportCreateSamples");
    LOAD(delta, "IOReportCreateSamplesDelta");
    LOAD(group, "IOReportChannelGetGroup");
    LOAD(name, "IOReportChannelGetChannelName");
    LOAD(unit, "IOReportChannelGetUnitLabel");
    LOAD(stateName, "IOReportStateGetNameForIndex");
    LOAD(stateCount, "IOReportStateGetCount");
    LOAD(residency, "IOReportStateGetResidency");
    LOAD(integer, "IOReportSimpleGetIntegerValue");
#undef LOAD
    CFMutableDictionaryRef all = report.copyChannels(CFSTR("CPU Stats"), CFSTR("CPU Complex Performance States"), 0, 0, 0);
    if (!all) return false;
    CFMutableDictionaryRef more[] = {
        report.copyChannels(CFSTR("GPU Stats"), CFSTR("GPU Performance States"), 0, 0, 0),
        report.copyChannels(CFSTR("Energy Model"), NULL, 0, 0, 0),
    };
    for (int i = 0; i < 2; i++) if (more[i]) { report.merge(all, more[i], NULL); CFRelease(more[i]); }

    // Оставляем только нужные каналы: полный опрос на порядок дороже.
    CFArrayRef list = CFDictionaryGetValue(all, CFSTR("IOReportChannels"));
    if (!list || CFGetTypeID(list) != CFArrayGetTypeID()) { CFRelease(all); return false; }
    CFMutableArrayRef kept = CFArrayCreateMutable(NULL, 0, &kCFTypeArrayCallBacks);
    for (CFIndex i = 0; i < CFArrayGetCount(list); i++) {
        CFDictionaryRef channel = CFArrayGetValueAtIndex(list, i);
        CFStringRef group = report.group(channel);
        bool wanted = group && (CFEqual(group, CFSTR("CPU Stats")) ? nameContains(channel, CFSTR("CPU"))
                              : CFEqual(group, CFSTR("GPU Stats")) ? nameContains(channel, CFSTR("GPUPH"))
                                                                   : nameContains(channel, CFSTR("GPU Energy")));
        if (wanted) CFArrayAppendValue(kept, channel);
    }
    CFDictionarySetValue(all, CFSTR("IOReportChannels"), kept);
    CFRelease(kept);
    report.subscription = report.subscribe(NULL, all, &report.channels, 0, NULL);
    CFRelease(all);
    if (!report.subscription || !report.channels) return false;

    io_service_t pmgr = IOServiceGetMatchingService(AnyPort, IOServiceNameMatching("pmgr"));
    if (pmgr) {
        loadTable(pmgr, CFSTR("voltage-states1-sram"), &eTable);
        loadTable(pmgr, CFSTR("voltage-states5-sram"), &pTable);
        loadTable(pmgr, CFSTR("voltage-states9-sram"), &gTable);
        IOObjectRelease(pmgr);
    }
    return true;
}

// Прибавляет к сумме частоты, взвешенные по времени работы на каждой из них.
// exact: число состояний обязано совпасть с таблицей. Иначе она от другого кластера, и частота вышла бы правдоподобной, но неверной.
// У видеокарты таблица одна, но состояний в ней бывает меньше, чем в отчёте.
static void addFrequency(CFDictionaryRef channel, const FrequencyTable *table, bool exact, double *sum, double *time) {
    int first = table->count && table->mhz[0] == 0 ? 1 : 0, active = 0;
    int32_t states = report.stateCount(channel);
    double s = 0, t = 0;
    for (int32_t i = 0; i < states; i++) {
        CFStringRef name = report.stateName(channel, i);
        if (!name || CFEqual(name, CFSTR("IDLE")) || CFEqual(name, CFSTR("DOWN")) || CFEqual(name, CFSTR("OFF"))) continue;
        int index = active++ + first;
        double spent = (double)report.residency(channel, i);
        if (index >= table->count) index = table->count - 1;
        if (index >= 0 && spent > 0) { s += spent * table->mhz[index]; t += spent; }
    }
    int known = table->count - first;
    if (known <= 0 || (exact && active != known)) return;
    *sum += s;
    *time += t;
}

PulsePerf pulse_perf(void) {
    static int state;
    PulsePerf out = { NAN, NAN, NAN, NAN };
    if (!state) state = openReport() ? 1 : -1;
    if (state < 0) return out;
    CFDictionaryRef now = report.sample(report.subscription, report.channels, NULL);
    if (!now) return out;
    uint64_t time = mach_absolute_time();
    CFDictionaryRef change = report.last ? report.delta(report.last, now, NULL) : NULL;
    double elapsed = seconds(time - report.lastTime);
    if (report.last) CFRelease(report.last);
    report.last = now;
    report.lastTime = time;
    if (!change) return out;
    CFArrayRef list = CFDictionaryGetValue(change, CFSTR("IOReportChannels"));
    // После долгой паузы получилось бы среднее за всю паузу, а не текущее значение.
    if (list && elapsed > 0.05 && elapsed < 20) {
        double sums[3] = { 0 }, times[3] = { 0 };
        for (CFIndex i = 0; i < CFArrayGetCount(list); i++) {
            CFDictionaryRef channel = CFArrayGetValueAtIndex(list, i);
            if (nameContains(channel, CFSTR("GPU Energy"))) {
                CFStringRef unit = report.unit(channel);
                double scale = !unit ? 0 : CFStringFind(unit, CFSTR("nJ"), 0).location != kCFNotFound ? 1e-9
                             : CFStringFind(unit, CFSTR("uJ"), 0).location != kCFNotFound ? 1e-6
                             : CFStringFind(unit, CFSTR("mJ"), 0).location != kCFNotFound ? 1e-3 : 0;
                double watts = (double)report.integer(channel, 0) * scale / elapsed;
                static bool alive;   // на закрытых системой счётчиках всегда ноль
                if (watts > 0) alive = true;
                if (alive && scale > 0 && watts < 1000) out.gpuWatts = watts;
            } else if (nameContains(channel, CFSTR("GPUPH"))) addFrequency(channel, &gTable, false, &sums[2], &times[2]);
            else if (nameContains(channel, CFSTR("ECPU"))) addFrequency(channel, &eTable, true, &sums[0], &times[0]);
            else if (nameContains(channel, CFSTR("PCPU"))) addFrequency(channel, &pTable, true, &sums[1], &times[1]);
        }
        if (times[0] > 0) out.eMHz = sums[0] / times[0];
        if (times[1] > 0) out.pMHz = sums[1] / times[1];
        if (times[2] > 0) out.gpuMHz = sums[2] / times[2];
    }
    CFRelease(change);
    return out;
}

// MARK: Здоровье SSD

#define SMART_CLIENT CFUUIDGetConstantUUIDWithBytes(NULL, 0xAA, 0x0F, 0xA6, 0xF9, 0xC2, 0xD6, 0x45, 0x7F, 0xB1, 0x0B, 0x59, 0xA1, 0x32, 0x53, 0x29, 0x2F)
#define SMART_INTERFACE CFUUIDGetConstantUUIDWithBytes(NULL, 0xCC, 0xD1, 0xDB, 0x19, 0xFD, 0x9A, 0x4D, 0xAF, 0xBF, 0x95, 0x12, 0x45, 0x4B, 0x23, 0x0A, 0xB6)
typedef struct {
    IUNKNOWN_C_GUTS;
    UInt16 version, revision;
    IOReturn (*readData)(void *self, void *log);
} SmartInterface;

// Числа в журнале SMART занимают 16 байт; старшие 8 на практике всегда нулевые.
static double smartNumber(const uint8_t *log, int offset) { uint64_t v; memcpy(&v, log + offset, 8); return (double)v; }

bool pulse_smart(PulseSmart *out) {
    const void *key = CFSTR("NVMe SMART Capable"), *yes = kCFBooleanTrue;
    CFDictionaryRef property = CFDictionaryCreate(NULL, &key, &yes, 1, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    CFMutableDictionaryRef match = CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    CFDictionarySetValue(match, CFSTR("IOPropertyMatch"), property);
    CFRelease(property);
    io_service_t service = IOServiceGetMatchingService(AnyPort, match);
    if (!service) return false;
    IOCFPlugInInterface **plugin = NULL;
    SInt32 score = 0;
    bool ok = false;
    if (IOCreatePlugInInterfaceForService(service, SMART_CLIENT, kIOCFPlugInInterfaceID, &plugin, &score) == KERN_SUCCESS && plugin) {
        SmartInterface **smart = NULL;
        if ((*plugin)->QueryInterface(plugin, CFUUIDGetUUIDBytes(SMART_INTERFACE), (LPVOID *)&smart) == S_OK && smart) {
            uint8_t log[4096] = { 0 };   // журнал занимает 512 байт, запас на случай расширения
            if ((*smart)->readData(smart, log) == kIOReturnSuccess) {
                *out = (PulseSmart){ .wear = log[5], .readBytes = smartNumber(log, 32) * 512000, .writtenBytes = smartNumber(log, 48) * 512000,
                                     .cycles = smartNumber(log, 112), .hours = smartNumber(log, 128), .warning = log[0] != 0 };
                ok = true;
            }
            (*smart)->Release(smart);
        }
        IODestroyPlugInInterface(plugin);
    }
    IOObjectRelease(service);
    return ok;
}

// MARK: Сеть
// Обычный список интерфейсов macOS отдаёт обычным программам огрублённым: счётчики обрезаны до 32 бит.
// Здесь те же счётчики читаются поштучно и целиком.

int pulse_links(PulseLink *out, int capacity) {
    int count = 0, found = 0;
    size_t size = sizeof count;
    int total[] = { CTL_NET, PF_LINK, NETLINK_GENERIC, IFMIB_SYSTEM, IFMIB_IFCOUNT };
    if (sysctl(total, 5, &count, &size, NULL, 0) != 0 || count <= 0 || count > 4096) return -1;
    for (int row = 1; row <= count && found < capacity; row++) {
        struct ifmibdata data;
        int name[] = { CTL_NET, PF_LINK, NETLINK_GENERIC, IFMIB_IFDATA, row, IFDATA_GENERAL };
        size = sizeof data;
        if (sysctl(name, 6, &data, &size, NULL, 0) != 0 || size < sizeof data) continue;
        // Только физические интерфейсы: трафик VPN уже проходит через них.
        if (data.ifmd_name[0] != 'e' || data.ifmd_name[1] != 'n') continue;
        memcpy(out[found].name, data.ifmd_name, IFNAMSIZ);
        out[found].name[IFNAMSIZ - 1] = 0;
        out[found].in = data.ifmd_data.ifi_ibytes;
        out[found].out = data.ifmd_data.ifi_obytes;
        found++;
    }
    return found;
}

// MARK: Процессы

pid_t pulse_responsible(pid_t pid) {
    static pid_t (*find)(pid_t);
    static bool tried;
    if (!tried) { tried = true; *(void **)&find = dlsym(RTLD_DEFAULT, "responsibility_get_pid_responsible_for_pid"); }
    pid_t owner = find ? find(pid) : 0;
    return owner > 0 ? owner : 0;
}

// MARK: Запреты самому себе

#include <sandbox.h>

bool pulse_lock(const char *rules) {
    char *error = NULL;
    // Вызов давно помечен устаревшим, но именно на нём держатся запреты в браузерах. Замены для программ вне App Store нет.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    bool done = sandbox_init(rules, 0, &error) == 0;
    if (error) { fprintf(stderr, "%s\n", error); sandbox_free_error(error); }
#pragma clang diagnostic pop
    return done;
}
