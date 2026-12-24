// Чтение датчиков, до которых Swift не дотягивается напрямую. Код из «Пульса».
// Здесь нет ни одной функции записи: программа только смотрит и ничего не меняет в работе Mac.
#pragma once
#include <CoreFoundation/CoreFoundation.h>
#include <libproc.h>
#include <net/if.h>
#include <net/if_dl.h>
#include <net/route.h>
#include <stdbool.h>
#include <sys/resource.h>

// Если датчика нет, поле равно NAN.
typedef struct { double cpu, gpu, hottest, ssd, battery; } PulseTemps;
typedef struct { double rpm, max; } PulseFan;
typedef struct { double eMHz, pMHz, gpuMHz, gpuWatts; } PulsePerf;
typedef struct { double wear, readBytes, writtenBytes, hours, cycles; bool warning; } PulseSmart;
typedef struct { char name[IFNAMSIZ]; uint64_t in, out; } PulseLink;

PulseTemps pulse_temps(void);
int pulse_fans(PulseFan *out, int capacity);
double pulse_system_watts(void);
// Среднее за время с прошлого вызова. Первый вызов только запоминает точку отсчёта.
PulsePerf pulse_perf(void);
bool pulse_smart(PulseSmart *out);
// Точные счётчики физических сетевых интерфейсов (en*). -1, если macOS их не отдала.
int pulse_links(PulseLink *out, int capacity);
// Приложение, от имени которого работает вспомогательный процесс. 0, если узнать не удалось.
pid_t pulse_responsible(pid_t pid);
// Необратимо запрещает программе всё, что перечислено в правилах. false, если macOS их не приняла.
bool pulse_lock(const char *rules);
