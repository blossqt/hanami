#include "util.h"

#include <windows.h>
#include <xmmintrin.h>
#include <cstdarg>
#include <cstdio>

extern "C" {
#include "fe.h"
#include "qgemm_dispatch.h"
}

namespace hv {

double qpc_seconds() {
    static LARGE_INTEGER freq = [] { LARGE_INTEGER f; QueryPerformanceFrequency(&f); return f; }();
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart / (double)freq.QuadPart;
}

// A windows-subsystem exe has no console of its own. When the caller passes
// pipes or files they are in the standard handles; when started from a console
// without redirection, attach to that console so --version/--list still show.
static HANDLE std_handle(DWORD which) {
    HANDLE h = GetStdHandle(which);
    if (h && h != INVALID_HANDLE_VALUE) return h;
    static bool tried = false;
    if (!tried) {
        tried = true;
        AttachConsole(ATTACH_PARENT_PROCESS);
    }
    h = GetStdHandle(which);
    if (h && h != INVALID_HANDLE_VALUE) return h;
    h = CreateFileW(L"CONOUT$", GENERIC_WRITE, FILE_SHARE_WRITE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (h == INVALID_HANDLE_VALUE) return nullptr;
    SetStdHandle(which, h);
    return h;
}

static void write_handle(DWORD which, const std::string &s) {
    HANDLE h = std_handle(which);
    if (!h) return;
    const char *p = s.data();
    size_t left = s.size();
    while (left) {
        DWORD n = 0;
        if (!WriteFile(h, p, (DWORD)(left > 65536 ? 65536 : left), &n, nullptr) || n == 0) return;
        p += n;
        left -= n;
    }
}

void out(const std::string &s) { write_handle(STD_OUTPUT_HANDLE, s); }
void err(const std::string &s) { write_handle(STD_ERROR_HANDLE, s); }

std::string utf8(const std::wstring &w) {
    if (w.empty()) return {};
    int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(), nullptr, 0, nullptr, nullptr);
    std::string s((size_t)n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(), &s[0], n, nullptr, nullptr);
    return s;
}

std::wstring wide(const std::string &s) {
    if (s.empty()) return {};
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), nullptr, 0);
    std::wstring w((size_t)n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), &w[0], n);
    return w;
}

bool read_file(const std::wstring &path, std::vector<uint8_t> &data) {
    HANDLE h = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    LARGE_INTEGER size;
    bool ok = GetFileSizeEx(h, &size) && size.QuadPart < (1LL << 31);
    if (ok) {
        data.resize((size_t)size.QuadPart);
        size_t got = 0;
        while (ok && got < data.size()) {
            DWORD n = 0;
            ok = ReadFile(h, data.data() + got, (DWORD)(data.size() - got), &n, nullptr) && n > 0;
            got += n;
        }
    }
    CloseHandle(h);
    return ok;
}

bool write_file(const std::wstring &path, const void *data, size_t size) {
    HANDLE h = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, 0, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    const char *p = (const char *)data;
    bool ok = true;
    while (ok && size) {
        DWORD n = 0;
        ok = WriteFile(h, p, (DWORD)(size > (1u << 24) ? (1u << 24) : size), &n, nullptr) && n > 0;
        p += n;
        size -= n;
    }
    CloseHandle(h);
    return ok;
}

std::wstring exe_dir() {
    wchar_t buf[MAX_PATH * 4];
    DWORD n = GetModuleFileNameW(nullptr, buf, (DWORD)(sizeof buf / sizeof buf[0]));
    std::wstring p(buf, n);
    size_t cut = p.find_last_of(L"\\/");
    return cut == std::wstring::npos ? L"." : p.substr(0, cut);
}

static FILE *g_log = nullptr;

void log_open(const std::wstring &path) {
    if (!g_log) g_log = _wfopen(path.c_str(), L"a");
}

void logf(const char *fmt, ...) {
    if (!g_log) return;
    SYSTEMTIME st;
    GetLocalTime(&st);
    fprintf(g_log, "%02d:%02d:%02d.%03d ", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds);
    va_list ap;
    va_start(ap, fmt);
    vfprintf(g_log, fmt, ap);
    va_end(ap);
    fputc('\n', g_log);
    fflush(g_log);
}

static std::vector<uint8_t> g_weights;  // fe_init references it zero-copy

bool load_model(const std::wstring &weights, std::string &why) {
    static bool loaded = false;
    if (loaded) return true;
    __builtin_cpu_init();
    if (!__builtin_cpu_supports("avx2") || !__builtin_cpu_supports("fma")) {
        why = "This processor lacks AVX2 and FMA, which the noise model requires.";
        return false;
    }
    if (!read_file(weights, g_weights) || g_weights.empty()) {
        why = "Cannot read " + utf8(weights) + ".";
        return false;
    }
    if (fe_init(g_weights.data(), (int)g_weights.size()) != 0) {
        why = "The noise model in " + utf8(weights) + " did not load.";
        return false;
    }
    loaded = true;
    return true;
}

const char *model_tier() { return fe_qgemm_ops.path_name ? fe_qgemm_ops.path_name : "none"; }

void set_ftz_daz() { _mm_setcsr(_mm_getcsr() | 0x8040); }

}  // namespace hv
