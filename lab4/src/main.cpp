// Variant 1: dining philosophers, one Windows CRITICAL_SECTION per fork.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0600
#endif
#include <windows.h>
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

struct Config {
    int n = 5, cycles = 100, eat = 5, think = 5, student = 4;
    DWORD wait = 10000, maximum = 120000;
    unsigned seed = 1000;
    bool individual = false, quiet = false;
    std::string json;
};

static int number(const char* text, int low, int high) {
    std::string s(text);
    if (s.empty() || s.find_first_not_of("0123456789") != std::string::npos)
        throw std::runtime_error("Expected a nonnegative integer: " + s);
    auto v = std::stoull(s);
    if (v < static_cast<unsigned>(low) || v > static_cast<unsigned>(high))
        throw std::runtime_error("Parameter outside permitted range: " + s);
    return static_cast<int>(v);
}

static Config parse(int argc, char** argv) {
    Config c;
    bool customCycles = false, customSeed = false;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--quiet") { c.quiet = true; continue; }
        if (a == "--individual") { c.individual = true; continue; }
        if (a == "--help") {
            std::cout << "philosophers [--philosophers 2..32] [--cycles 1..1000000]\n"
                         " [--eat-ms 0..60000] [--think-ms 0..60000]\n"
                         " [--wait-ms 1..3600000] [--max-ms 1..3600000]\n"
                         " [--seed 0..2147483647] [--student-id 0..999]\n"
                         " [--individual] [--quiet] [--json output.json]\n";
            std::exit(0);
        }
        if (++i >= argc) throw std::runtime_error("Missing value for " + a);
        if (a == "--philosophers") c.n = number(argv[i], 2, 32);
        else if (a == "--cycles") { c.cycles = number(argv[i], 1, 1000000); customCycles = true; }
        else if (a == "--eat-ms") c.eat = number(argv[i], 0, 60000);
        else if (a == "--think-ms") c.think = number(argv[i], 0, 60000);
        else if (a == "--wait-ms") c.wait = number(argv[i], 1, 3600000);
        else if (a == "--max-ms") c.maximum = number(argv[i], 1, 3600000);
        else if (a == "--seed") { c.seed = number(argv[i], 0, 2147483647); customSeed = true; }
        else if (a == "--student-id") c.student = number(argv[i], 0, 999);
        else if (a == "--json") c.json = argv[i];
        else throw std::runtime_error("Unknown option: " + a);
    }
    if (c.individual) {
        if (!customCycles) c.cycles = 100 + c.student * 5;
        if (!customSeed) c.seed = 1000u + c.student * 97u;
    }
    return c;
}

struct Handle {
    HANDLE h = nullptr;
    explicit Handle(HANDLE value = nullptr) : h(value) {}
    ~Handle() { if (h && !CloseHandle(h)) std::cerr << "CloseHandle failed\n"; }
    Handle(const Handle&) = delete;
    Handle& operator=(const Handle&) = delete;
};

struct Critical {
    CRITICAL_SECTION cs;
    Critical() {
        if (!InitializeCriticalSectionEx(&cs, 0, 0))
            throw std::runtime_error("InitializeCriticalSectionEx error " + std::to_string(GetLastError()));
    }
    ~Critical() { DeleteCriticalSection(&cs); }
    Critical(const Critical&) = delete;
    Critical& operator=(const Critical&) = delete;
};

struct Fork {
    Critical lock;
    volatile LONG owner = -1; // accessed only by Interlocked operations
};

struct Stats {
    DWORD tid = 0;
    int completed = 0, timeouts = 0, attempts = 0;
    double waitSum = 0, waitMax = 0;
};

struct Context {
    Config cfg;
    std::unique_ptr<Fork[]> forks;
    Critical logLock;
    Handle start, stop;
    LARGE_INTEGER frequency{}, origin{};
    std::vector<Stats> stats;
    volatile LONG violations = 0, error = 0, eating = 0, peak = 0;
    ULONGLONG deadline = 0;

    explicit Context(const Config& c) : cfg(c), forks(new Fork[c.n]),
        start(CreateEventW(nullptr, TRUE, FALSE, nullptr)),
        stop(CreateEventW(nullptr, TRUE, FALSE, nullptr)), stats(c.n) {
        if (!start.h || !stop.h) throw std::runtime_error("CreateEvent failed");
        if (!QueryPerformanceFrequency(&frequency) || !QueryPerformanceCounter(&origin))
            throw std::runtime_error("Performance counter unavailable");
    }
    void fail(DWORD code) noexcept {
        InterlockedCompareExchange(&error, static_cast<LONG>(code ? code : ERROR_GEN_FAILURE), 0);
        if (!SetEvent(stop.h)) InterlockedExchange(&error, ERROR_INVALID_HANDLE);
    }
    double now() noexcept {
        LARGE_INTEGER v{};
        if (!QueryPerformanceCounter(&v)) { fail(GetLastError()); return 0; }
        return (v.QuadPart - origin.QuadPart) * 1000.0 / frequency.QuadPart;
    }
    bool cancelled() {
        DWORD r = WaitForSingleObject(stop.h, 0);
        if (r == WAIT_FAILED) { fail(GetLastError()); return true; }
        if (r == WAIT_OBJECT_0) return true;
        if (GetTickCount64() >= deadline) {
            if (!SetEvent(stop.h)) fail(GetLastError());
            return true;
        }
        return false;
    }
    bool pause(DWORD ms) {
        // Duration simulation and cancellation, never mutual exclusion.
        DWORD r = WaitForSingleObject(stop.h, ms);
        if (r == WAIT_FAILED) { fail(GetLastError()); return true; }
        return r == WAIT_OBJECT_0 || cancelled();
    }
    void log(int id, const char* event, int resource = -1) {
        if (cfg.quiet) return;
        EnterCriticalSection(&logLock.cs);
        std::cout << '[' << std::fixed << std::setprecision(3) << now()
                  << " ms] P" << id << " TID=" << GetCurrentThreadId() << ' ' << event;
        if (resource >= 0) std::cout << " RESOURCE=" << resource;
        std::cout << '\n';
        LeaveCriticalSection(&logLock.cs);
    }
};

// A failed second acquisition must unwind the first one too.
struct ForkGuard {
    Context& c;
    int id, fork;
    bool held = false;
    ForkGuard(Context& context, int who, int resource) : c(context), id(who), fork(resource) {}
    ~ForkGuard() { release(); }
    void release() {
        if (!held) return;
        c.log(id, "RELEASED", fork);
        if (InterlockedCompareExchange(&c.forks[fork].owner, -1, id) != id)
            InterlockedIncrement(&c.violations);
        LeaveCriticalSection(&c.forks[fork].lock.cs);
        held = false;
    }
    bool acquire(ULONGLONG until) {
        while (!c.cancelled()) {
            // The deadline applies to the entire acquisition of BOTH forks.
            if (GetTickCount64() >= until) return false;
            if (TryEnterCriticalSection(&c.forks[fork].lock.cs)) {
                held = true;
                if (InterlockedCompareExchange(&c.forks[fork].owner, id, -1) != -1)
                    InterlockedIncrement(&c.violations);
                c.log(id, "ACQUIRED", fork);
                return true;
            }
            // Wait up to 1 ms on a stop event; lock ownership is decided above.
            if (c.pause(1)) return false;
        }
        return false;
    }
};

struct Worker { Context* c; int id; };

static DWORD WINAPI philosopher(void* arg) {
    auto& w = *static_cast<Worker*>(arg);
    auto& c = *w.c;
    auto& s = c.stats[w.id];
    s.tid = GetCurrentThreadId();
    HANDLE gates[] = {c.stop.h, c.start.h};
    DWORD gate = WaitForMultipleObjects(2, gates, FALSE, INFINITE);
    if (gate == WAIT_OBJECT_0) return 0;
    if (gate != WAIT_OBJECT_0 + 1) { c.fail(GetLastError()); return 1; }
    try {
        std::mt19937 random(c.cfg.seed + 104729u * static_cast<unsigned>(w.id));
        const int left = w.id, right = (w.id + 1) % c.cfg.n;
        const int first = std::min(left, right), second = std::max(left, right);
        for (int cycle = 0; cycle < c.cfg.cycles && !c.cancelled(); ++cycle) {
            c.log(w.id, "THINKING");
            DWORD thinking = c.cfg.think ? 1u + random() % static_cast<unsigned>(c.cfg.think) : 0u;
            if (c.pause(thinking)) break;
            c.log(w.id, "WAITING", first);
            const double begin = c.now();
            const auto until = std::min(c.deadline, GetTickCount64() + c.cfg.wait);
            ForkGuard a(c, w.id, first), b(c, w.id, second);
            const bool acquired = a.acquire(until) && b.acquire(until);
            const double waited = c.now() - begin;
            ++s.attempts;
            s.waitSum += waited;
            s.waitMax = std::max(s.waitMax, waited);
            if (!acquired || c.cancelled()) {
                b.release();
                a.release();
                if (c.cancelled()) { c.log(w.id, "CANCELLED"); break; }
                ++s.timeouts;
                c.log(w.id, "TIMEOUT");
                continue;
            }
            if (InterlockedCompareExchange(&c.forks[left].owner, 0, 0) != w.id ||
                InterlockedCompareExchange(&c.forks[right].owner, 0, 0) != w.id)
                InterlockedIncrement(&c.violations);
            LONG active = InterlockedIncrement(&c.eating);
            if (active > c.cfg.n / 2) InterlockedIncrement(&c.violations);
            LONG old = InterlockedCompareExchange(&c.peak, 0, 0);
            while (active > old) {
                LONG observed = InterlockedCompareExchange(&c.peak, active, old);
                if (observed == old) break;
                old = observed;
            }
            c.log(w.id, "EATING");
            const bool interrupted = c.pause(c.cfg.eat);
            InterlockedDecrement(&c.eating);
            b.release();
            a.release();
            if (interrupted) { c.log(w.id, "CANCELLED"); break; }
            ++s.completed;
        }
        c.log(w.id, "FINISHED");
        return 0;
    } catch (...) {
        c.fail(ERROR_GEN_FAILURE);
        return 1;
    }
}

static int run(const Config& cfg) {
    Context c(cfg);
    std::vector<Worker> workers(cfg.n);
    std::vector<HANDLE> threads;
    threads.reserve(cfg.n);
    for (int i = 0; i < cfg.n; ++i) {
        workers[i] = Worker{&c, i};
        HANDLE thread = CreateThread(nullptr, 0, philosopher, &workers[i], 0, nullptr);
        if (!thread) { c.fail(GetLastError()); break; }
        threads.push_back(thread);
    }
    c.deadline = GetTickCount64() + cfg.maximum;
    if (!QueryPerformanceCounter(&c.origin)) c.fail(GetLastError());
    if (!SetEvent(c.start.h)) c.fail(GetLastError());
    if (!threads.empty()) {
        DWORD r = WaitForMultipleObjects(static_cast<DWORD>(threads.size()), threads.data(), TRUE, cfg.maximum);
        if (r == WAIT_TIMEOUT) {
            if (!SetEvent(c.stop.h)) c.fail(GetLastError());
        } else if (r == WAIT_FAILED) c.fail(GetLastError());
        // Cooperative shutdown: no TerminateThread and no destruction of live locks.
        for (HANDLE t : threads) {
            if (WaitForSingleObject(t, INFINITE) != WAIT_OBJECT_0) c.fail(GetLastError());
            if (!CloseHandle(t)) c.fail(GetLastError());
        }
    }
    const double elapsed = c.now();
    int held = 0, done = 0, timeouts = 0, attempts = 0;
    double waitSum = 0, waitMax = 0;
    for (int i = 0; i < cfg.n; ++i) {
        if (InterlockedCompareExchange(&c.forks[i].owner, 0, 0) != -1) ++held;
        done += c.stats[i].completed;
        timeouts += c.stats[i].timeouts;
        attempts += c.stats[i].attempts;
        waitSum += c.stats[i].waitSum;
        waitMax = std::max(waitMax, c.stats[i].waitMax);
    }
    if (held || c.eating) InterlockedIncrement(&c.violations);
    DWORD stopState = WaitForSingleObject(c.stop.h, 0);
    if (stopState == WAIT_FAILED) c.fail(GetLastError());
    bool cancelled = stopState == WAIT_OBJECT_0;
    std::ostringstream out;
    out << std::fixed << std::setprecision(6)
        << "{\"philosophers\":" << cfg.n << ",\"cycles\":" << cfg.cycles
        << ",\"seed\":" << cfg.seed << ",\"student_id\":" << cfg.student
        << ",\"eat_ms\":" << cfg.eat << ",\"think_ms\":" << cfg.think
        << ",\"wait_limit_ms\":" << cfg.wait << ",\"max_ms\":" << cfg.maximum
        << ",\"elapsed_ms\":" << elapsed << ",\"completed\":" << done
        << ",\"timeouts\":" << timeouts << ",\"attempts\":" << attempts
        << ",\"mean_wait_ms\":" << (attempts ? waitSum / attempts : 0)
        << ",\"max_wait_ms\":" << waitMax
        << ",\"throughput_ops_s\":" << (elapsed > 0 ? 1000.0 * done / elapsed : 0)
        << ",\"max_eating\":" << c.peak << ",\"violations\":" << c.violations
        << ",\"held_resources\":" << held << ",\"api_error\":" << c.error
        << ",\"cancelled\":" << (cancelled ? "true" : "false") << ",\"workers\":[";
    for (int i = 0; i < cfg.n; ++i) {
        const auto& s = c.stats[i];
        if (i) out << ',';
        out << "{\"id\":" << i << ",\"tid\":" << s.tid
            << ",\"completed\":" << s.completed << ",\"timeouts\":" << s.timeouts
            << ",\"attempts\":" << s.attempts
            << ",\"mean_wait_ms\":" << (s.attempts ? s.waitSum / s.attempts : 0)
            << ",\"max_wait_ms\":" << s.waitMax << '}';
    }
    out << "]}";
    std::cout << out.str() << '\n';
    if (!cfg.json.empty()) {
        std::ofstream file(cfg.json);
        if (!file || !(file << out.str() << '\n')) throw std::runtime_error("Cannot write JSON file");
    }
    if (c.error || c.violations) return 1;
    return cancelled ? 2 : 0;
}

int main(int argc, char** argv) {
    try { return run(parse(argc, argv)); }
    catch (const std::exception& e) { std::cerr << "ERROR: " << e.what() << '\n'; return 1; }
}
