// HanamiVoice - real-time noise removal from the microphone into VB-CABLE.
//
//   --version                         prints the version
//   --self-test <file>                loads the model, runs a frame, writes the version
//   --process <in.f32> <out.f32> --level <0|1|2>
//   --simulate <in.f32> <out.f32> [--drift-ppm N] [--jitter-ms J] [--render-period-ms P]
//              [--phase F] [--level L] [--memory NAME] [--speed X] [--trace <f64 file>] [--seed S]
//   --list                            active capture and render endpoints
//   --run --memory <name> [--parent <pid>]
//   --log <file>                      optional debug log
#include <windows.h>

#include <cmath>
#include <cstdlib>
#include <string>
#include <vector>

#include "modes.h"
#include "util.h"

extern "C" {
#include "fe.h"
}

using namespace hv;

static int usage() {
    err("usage: HanamiVoice --version | --self-test <file> | --list | --run --memory <name> [--parent <pid>]\n"
        "       --process <in.f32> <out.f32> --level <0|1|2>\n"
        "       --simulate <in.f32> <out.f32> [--drift-ppm N] [--jitter-ms J] [--render-period-ms P]\n");
    return 2;
}

static int self_test(const std::wstring &answer) {
    std::string why, said;
    if (!load_model(exe_dir() + L"\\fe.q8", why)) {
        said = "FAILED " + why;
    } else {
        float in[FE_FRAME_SIZE], o[FE_FRAME_SIZE];
        for (int i = 0; i < FE_FRAME_SIZE; i++) {
            in[i] = 0.01f * (float)std::sin(i * 0.05);
            o[i] = NAN;
        }
        fe_reset();
        fe_run(in, o);
        bool finite = true;
        for (float v : o) finite = finite && std::isfinite(v);
        fe_reset();
        said = finite ? kVersion : "FAILED The noise model returned invalid samples.";
    }
    if (!write_file(answer, said.data(), said.size())) return 1;
    return said == kVersion ? 0 : 1;
}

int wmain(int argc, wchar_t **argv) {
    std::vector<std::wstring> a(argv + 1, argv + argc);
    auto opt = [&](const wchar_t *name, std::wstring &v) {
        for (size_t i = 0; i + 1 < a.size(); i++)
            if (a[i] == name) {
                v = a[i + 1];
                return true;
            }
        return false;
    };
    auto has = [&](const wchar_t *name) {
        for (auto &s : a)
            if (s == name) return true;
        return false;
    };
    auto dbl = [&](const wchar_t *name, double def) {
        std::wstring v;
        return opt(name, v) ? _wtof(v.c_str()) : def;
    };
    std::wstring logp;
    if (opt(L"--log", logp)) log_open(logp);

    if (a.empty()) return usage();
    const std::wstring &mode = a[0];
    if (mode == L"--version") {
        out(std::string(kVersion) + "\n");
        return 0;
    }
    if (mode == L"--self-test") {
        if (a.size() < 2) return usage();
        return self_test(a[1]);
    }
    if (mode == L"--list") return run_list();

    std::wstring weights = exe_dir() + L"\\fe.q8";
    opt(L"--weights", weights);

    if (mode == L"--process" || mode == L"--simulate") {
        if (a.size() < 3) return usage();
        std::string why;
        if (!load_model(weights, why)) {
            err(why + "\n");
            return 4;
        }
        if (mode == L"--process") {
            std::wstring lv;
            int level = opt(L"--level", lv) ? _wtoi(lv.c_str()) : 0;
            if (level < 0 || level > 2) return usage();
            return run_process(a[1], a[2], level);
        }
        SimArgs s;
        s.in = a[1];
        s.out = a[2];
        s.drift_ppm = dbl(L"--drift-ppm", 0);
        s.jitter_ms = dbl(L"--jitter-ms", 0);
        s.period_ms = dbl(L"--render-period-ms", 10);
        s.phase = dbl(L"--phase", 0.5);
        s.speed = dbl(L"--speed", 0);
        s.level = (int)dbl(L"--level", 0);
        s.seed = (uint32_t)dbl(L"--seed", 1);
        opt(L"--memory", s.memory);
        opt(L"--trace", s.trace);
        if (s.period_ms < 0.5 || s.period_ms > 50 || std::fabs(s.drift_ppm) > 900 || s.phase < 0 || s.phase >= 1)
            return usage();
        return run_simulate(s);
    }
    if (mode == L"--run" || has(L"--memory")) {
        std::wstring mem, parent;
        if (!opt(L"--memory", mem) || mem.empty()) return usage();
        uint32_t pid = opt(L"--parent", parent) ? (uint32_t)wcstoul(parent.c_str(), nullptr, 10) : 0;
        return run_live(mem, pid);
    }
    return usage();
}
