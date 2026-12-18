// HanamiVoice --process and --simulate: the live DSP path without devices.
#include <windows.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <deque>
#include <memory>
#include <string>
#include <vector>

#include "core.h"
#include "modes.h"
#include "shm.h"
#include "util.h"

namespace hv {

static bool read_f32(const std::wstring &path, std::vector<float> &x) {
    std::vector<uint8_t> raw;
    if (!read_file(path, raw)) return false;
    x.resize(raw.size() / 4);
    memcpy(x.data(), raw.data(), x.size() * 4);
    return true;
}

static std::string num(double v, int digits = 3) {
    char b[64];
    snprintf(b, sizeof b, "%.*f", digits, v);
    return b;
}

// ------------------------------------------------------------------ --process

int run_process(const std::wstring &in, const std::wstring &outp, int level) {
    std::vector<float> x;
    if (!read_f32(in, x)) {
        err("Cannot read " + utf8(in) + ".\n");
        return 1;
    }
    set_ftz_daz();
    Suppressor sup;
    sup.reset(level);
    const size_t n = x.size();
    const size_t frames = (n + kFrame - 1) / kFrame;
    std::vector<float> y(frames * kFrame);
    std::vector<double> us(frames);
    float buf[kFrame];
    for (size_t i = 0; i < frames; i++) {
        size_t off = i * kFrame;
        size_t k = std::min((size_t)kFrame, n - off);
        memset(buf, 0, sizeof buf);
        memcpy(buf, x.data() + off, k * 4);
        sup.process(buf, y.data() + off);
        us[i] = sup.last_run * 1e6;
    }
    if (!write_file(outp, y.data(), n * 4)) {
        err("Cannot write " + utf8(outp) + ".\n");
        return 1;
    }
    std::vector<double> s = us;
    std::sort(s.begin(), s.end());
    auto pct = [&](double p) { return s.empty() ? 0.0 : s[std::min(s.size() - 1, (size_t)(p * (s.size() - 1) + 0.5))]; };
    double mean = 0;
    for (double v : us) mean += v;
    mean = us.empty() ? 0 : mean / us.size();
    double frame_us = 1e6 * kFrame / kRate;
    out("{\"frames\":" + std::to_string(frames) + ",\"tier\":\"" + model_tier() + "\",\"fe_us_mean\":" +
        num(mean, 1) + ",\"fe_us_p50\":" + num(pct(0.5), 1) + ",\"fe_us_p99\":" + num(pct(0.99), 1) +
        ",\"fe_us_max\":" + num(s.empty() ? 0 : s.back(), 1) + ",\"load\":" + num(mean / frame_us, 4) + "}\n");
    return 0;
}

// ------------------------------------------------------------------ --simulate

namespace {

// A render device on its own clock: it reads `period` frames every period/(1+drift).
struct SimRender : RenderIO {
    std::deque<float> q;
    std::deque<double> qp;
    double vt = 0;
    uint32_t cap = 4800;
    bool started = false;
    double t_start = 0, next_pull = 0, pdur = 0.01, phase = 0.5;

    bool padding(uint32_t &f) override {
        f = (uint32_t)q.size();
        return true;
    }
    uint32_t capacity() override { return cap; }
    bool write(const float *y, const double *pos, uint32_t n) override {
        for (uint32_t i = 0; i < n; i++) {
            q.push_back(y[i]);
            qp.push_back(pos ? pos[i] : -1.0);
        }
        return true;
    }
    bool start() override {
        started = true;
        t_start = vt;
        next_pull = vt + phase * pdur;
        return true;
    }
    double now() override { return vt; }
};

struct Lcg {
    uint64_t s;
    double next() {
        s = s * 6364136223846793005ULL + 1442695040888963407ULL;
        return (double)(s >> 11) / 9007199254740992.0;
    }
};

}  // namespace

int run_simulate(const SimArgs &a) {
    std::vector<float> x;
    if (!read_f32(a.in, x)) {
        err("Cannot read " + utf8(a.in) + ".\n");
        return 1;
    }
    set_ftz_daz();
    std::unique_ptr<SharedBlock> shm;
    if (!a.memory.empty()) {
        shm.reset(new SharedBlock);
        if (!shm->open(a.memory)) {
            err("Cannot open the shared memory " + utf8(a.memory) + ".\n");
            return 1;
        }
    }

    const uint32_t packet = 480;                 // 10 ms capture packets
    const double packet_s = 0.010;
    const uint32_t period = (uint32_t)std::lround(a.period_ms * kRate / 1000.0);
    // Pad to whole packets, then 0.5 s of silence so the end of the input comes out.
    const size_t real_n = x.size();
    size_t K = (real_n + packet - 1) / packet + 50;
    x.resize(K * packet, 0.0f);

    std::vector<double> wake(K);
    Lcg rng{a.seed * 0x9E3779B97F4A7C15ULL + 1};
    double prev = 0;
    for (size_t k = 0; k < K; k++) {
        double ready = (double)(k + 1) * packet_s;
        double w = ready + (a.jitter_ms > 0 ? rng.next() * a.jitter_ms / 1000.0 : 0.0);
        prev = std::max(prev, w);
        wake[k] = prev;
    }

    Stream st;
    st.trace = true;
    int level = shm ? shm->level() : a.level;
    st.reset(level, period, packet);
    SimRender dev;
    dev.pdur = (period / (double)kRate) / (1.0 + a.drift_ppm * 1e-6);
    dev.phase = a.phase;
    dev.cap = (uint32_t)(0.1 * kRate);           // the live engine's 100 ms buffer
    if (shm) {
        shm->set_names(L"Simulated microphone", L"Simulated cable");
        shm->set_state(kRunning);
    }

    std::vector<float> played;
    std::vector<double> ppos;
    played.reserve(x.size() + kRate);
    ppos.reserve(x.size() + kRate);
    uint64_t under_all = 0, under_late = 0;
    double q_int = 0, q_time = 0, q_min = 1e18, q_max = 0, q_last_t = 0;
    double lat_sum = 0;
    uint64_t lat_n = 0;
    double stop_ms = -1;
    std::string changes;
    const double golden = 0.6180339887498949;
    double probe_t = -1;
    size_t k = 0;
    const double real0 = qpc_seconds();

    auto account = [&](double t) {  // time-weighted queue statistics after the first second
        if (dev.started && t > dev.t_start + 1.0) {
            double from = std::max(q_last_t, dev.t_start + 1.0);
            double qs = (double)dev.q.size();
            if (t > from) {
                q_int += qs * (t - from);
                q_time += t - from;
            }
            q_min = std::min(q_min, qs);
            q_max = std::max(q_max, qs);
        }
        q_last_t = t;
    };

    for (;;) {
        double t_wake = k < K ? wake[k] : 1e300;
        double t_pull = dev.started ? dev.next_pull : 1e300;
        double t_probe = probe_t >= 0 ? probe_t : 1e300;
        if (k >= K && dev.q.empty()) break;
        if (t_pull <= t_wake && t_pull <= t_probe) {
            account(t_pull);
            dev.vt = t_pull;
            bool late = t_pull > dev.t_start + 1.0;
            if (dev.q.size() < period && k < K) {
                under_all++;
                if (late) under_late++;
                logf("device underrun at %.3f s: %zu queued", t_pull, dev.q.size());
            }
            for (uint32_t i = 0; i < period; i++) {
                float v = 0;
                double p = -1;
                if (!dev.q.empty()) {
                    v = dev.q.front();
                    p = dev.qp.front();
                    dev.q.pop_front();
                    dev.qp.pop_front();
                } else if (k >= K) {
                    break;
                }
                played.push_back(v);
                ppos.push_back(p);
                if (p >= 0 && late) {
                    long long content = std::llround(p) - kModelDelay;
                    if (content >= 0 && (size_t)(content / packet) < K) {
                        lat_sum += t_pull - wake[(size_t)(content / packet)];
                        lat_n++;
                    }
                }
            }
            dev.next_pull += dev.pdur;
        } else if (t_probe <= t_wake) {
            account(t_probe);
            dev.vt = t_probe;
            probe_t = -1;
            st.on_probe(dev);
        } else {
            account(t_wake);
            dev.vt = t_wake;
            if (shm) {
                if (shm->stop()) {
                    stop_ms = t_wake * 1000.0;
                    break;
                }
                int l = shm->level();
                if (l != st.sup.level()) {
                    if (!changes.empty()) changes += ",";
                    changes += "{\"ms\":" + num(t_wake * 1000.0, 1) + ",\"level\":" + std::to_string(l) +
                               ",\"sample\":" + std::to_string(st.sup.samples()) + "}";
                    st.set_level(l);
                }
            }
            st.on_capture(&x[k * packet], packet, dev);
            k++;
            double next = k < K ? wake[k] : 1e300;
            double pt = t_wake + std::fmod((double)k * golden, 1.0) * packet_s;
            probe_t = pt < next ? pt : -1;
            if (shm) {
                shm->beat();
                shm->set_stats((float)st.load(), (float)st.delay_ms(), (uint32_t)under_all);
            }
            if (a.speed > 0) {
                while ((qpc_seconds() - real0) * a.speed < t_wake) Sleep(1);
            }
        }
    }
    if (shm) shm->set_state(kStopped);

    if (!write_file(a.out, played.data(), played.size() * 4)) {
        err("Cannot write " + utf8(a.out) + ".\n");
        return 1;
    }
    if (!a.trace.empty() && !write_file(a.trace, ppos.data(), ppos.size() * 8)) {
        err("Cannot write " + utf8(a.trace) + ".\n");
        return 1;
    }
    double ms = 1000.0 / kRate;
    out(std::string("{") + "\"underruns\":" + std::to_string(under_late) +
        ",\"underruns_total\":" + std::to_string(under_all) +
        ",\"engine_underruns\":" + std::to_string(st.stats.underruns) +
        ",\"dropped\":" + std::to_string(st.stats.dropped) +
        ",\"overrun\":" + std::to_string(st.stats.overrun) +
        ",\"silence\":" + std::to_string(st.stats.silence) +
        ",\"queue_mean_ms\":" + num(q_time > 0 ? q_int / q_time * ms : 0) +
        ",\"queue_min_ms\":" + num(q_min < 1e17 ? q_min * ms : 0) +
        ",\"queue_max_ms\":" + num(q_max * ms) +
        ",\"ratio_ppm\":" + num(st.ratio_ppm(), 2) +
        ",\"margin_ms\":" + num(st.margin_ms(), 2) +
        ",\"latency_ms\":" + num(lat_n ? lat_sum / lat_n * 1000.0 : 0) +
        ",\"latency_est_ms\":" + num(st.delay_ms()) +
        ",\"load\":" + num(st.load(), 4) +
        ",\"packets\":" + std::to_string(k) +
        ",\"end_ms\":" + num(dev.vt * 1000.0, 1) +
        ",\"stop_ms\":" + num(stop_ms, 1) +
        ",\"level_changes\":[" + changes + "]}\n");
    return 0;
}

}  // namespace hv
