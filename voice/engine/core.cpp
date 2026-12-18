#include "core.h"

#include <algorithm>
#include <cmath>

#include "util.h"

extern "C" {
#include "fe.h"
}

namespace hv {

float level_lim(int level) {
    switch (level) {
    case 1: return (float)std::pow(10.0, -18.0 / 20.0);
    case 2: return (float)std::pow(10.0, -12.0 / 20.0);
    default: return 0.0f;
    }
}

// ------------------------------------------------------------------ Suppressor

void Suppressor::reset(int level) {
    fe_reset();
    std::fill(std::begin(hist_), std::end(hist_), 0.0f);
    n_ = 0;
    level_ = level;
    lim_ = target_ = level_lim(level);
    step_ = 0;
    ramp_ = 0;
}

void Suppressor::set_level(int level) {
    if (level < 0 || level > 2 || level == level_) return;
    level_ = level;
    target_ = level_lim(level);
    step_ = (target_ - lim_) / (float)kRamp;
    ramp_ = kRamp;
}

void Suppressor::process(const float *in, float *out) {
    float enh[kFrame];
    double t0 = qpc_seconds();
    fe_run(in, enh);
    last_run = qpc_seconds() - t0;
    total_run += last_run;
    frames++;
    for (int i = 0; i < kFrame; i++) {
        uint64_t idx = n_ + (uint64_t)i;
        // in[idx - 704]; zero before the stream began (those slots are still 0).
        float d = hist_[(idx - kModelDelay) & 1023];
        hist_[idx & 1023] = in[i];
        if (ramp_ > 0) {
            lim_ += step_;
            if (--ramp_ == 0) lim_ = target_;
        }
        out[i] = enh[i] * (1.0f - lim_) + d * lim_;
    }
    n_ += kFrame;
}

// ------------------------------------------------------------------ Resampler

void Resampler::reset() {
    buf_.assign(1, 0.0f);  // x[-1] = 0
    base_ = -1;
    t_ = 0;
    ratio_ = 1;
}

void Resampler::push(const float *x, int n) { buf_.insert(buf_.end(), x, x + n); }

double Resampler::buffered() const { return (double)(base_ + (int64_t)buf_.size()) - t_; }

void Resampler::produce(std::vector<float> &y, std::vector<double> *pos) {
    const double step = 1.0 / ratio_;
    const int64_t end = base_ + (int64_t)buf_.size();
    for (;;) {
        int64_t i = (int64_t)std::floor(t_);
        if (i + 2 >= end) break;
        const float *p = &buf_[(size_t)(i - 1 - base_)];
        float v;
        double fd = t_ - (double)i;
        if (fd == 0.0) {
            v = p[1];
        } else {
            float f = (float)fd;
            float xm1 = p[0], x0 = p[1], x1 = p[2], x2 = p[3];
            v = x0 + 0.5f * f * (x1 - xm1 + f * (2.0f * xm1 - 5.0f * x0 + 4.0f * x1 - x2 +
                                                 f * (3.0f * (x0 - x1) + x2 - xm1)));
        }
        y.push_back(v);
        if (pos) pos->push_back(t_);
        t_ += step;
    }
    int64_t keep = (int64_t)std::floor(t_) - 1;
    if (keep > base_) {
        buf_.erase(buf_.begin(), buf_.begin() + (keep - base_));
        base_ = keep;
    }
}

// ------------------------------------------------------------------ Stream

namespace {
constexpr double kKp = 6.0;       // ppm per sample of queue error
constexpr double kKi = 0.5;       // ppm per sample-second
constexpr double kIntegBand = 48.0;  // samples (1 ms)
constexpr double kSlew = 2.0;     // ppm per write (~200 ppm/s): the ratio never steps
constexpr double kLeak = 24.0;    // phase-bound widening, samples/s (500 ppm of clock error)
constexpr double kMarginStep = 48.0, kMarginMax = 960.0;
}  // namespace

void Stream::reset(int level, double period, double packet) {
    sup.reset(level);
    rs.reset();
    stats = StreamStats();
    fifo_.clear();
    period_ = period > 0 ? period : 480;
    packet_ = packet > 0 ? packet : 480;
    margin_ = 96;
    started_ = false;
    written_ = 0;
    have_phase_ = false;
    win_min_ = 1e18;
    min_step_ = 1e18;
    integ_ = cmd_ = ppm_ = 0;
    q_mean_ = q_fallback_ = -1;
    fifo_mean_ = 0;
    load_ = 0;
    last_probe_t_ = -1e9;
}

double Stream::observe(double t, uint32_t pad) {
    const double consumed = (double)written_ - (double)pad;
    if (!have_phase_) {
        have_phase_ = true;
        rest_ = 0;
        last_t_ = t;
        last_consumed_ = consumed;
        hi_ = consumed;
        lo_ = consumed - period_;
        return pad;
    }
    double dt = std::max(0.0, t - last_t_);
    rest_ += kRate * (1.0 + ppm_ * 1e-6) * dt;
    double step = consumed - last_consumed_;
    if (step > 0.5) min_step_ = std::min(min_step_, step);
    last_consumed_ = consumed;
    last_t_ = t;
    const double v = consumed - rest_;
    hi_ += kLeak * dt;
    lo_ -= kLeak * dt;
    hi_ = std::min(hi_, v);
    lo_ = std::max(lo_, v - period_);
    if (lo_ > hi_) {  // the readings disagree (clock error or a skipped read): start over
        hi_ = v;
        lo_ = v - period_;
    }
    return pad + (v - hi_);
}

void Stream::window_end(double t) {
    if (win_min_ < 1e17) {
        double e = win_min_ - target();
        double dt = std::min(2.0, t - win_start_);
        // The integral is for steady clock drift: it runs only on small errors, so the
        // large ones (start-up, a phase estimate that sharpens) do not wind it up.
        if (std::fabs(e) < kIntegBand) integ_ = std::clamp(integ_ + kKi * e * dt, -kMaxPpm, kMaxPpm);
        cmd_ = std::clamp(-(kKp * e) - integ_, -kMaxPpm, kMaxPpm);
        logf("t %.2f min %.1f target %.1f phase+-%.1f ppm %.2f cmd %.2f integ %.2f", t, win_min_, target(),
             have_phase_ ? (hi_ - lo_) : -1.0, ppm_, cmd_, integ_);
    }
    // A device that reads more per pass than it reported: follow what it does.
    if (min_step_ < 1e17 && min_step_ > period_ * 1.25) period_ = min_step_;
    win_min_ = 1e18;
    min_step_ = 1e18;
    win_start_ = t;
}

void Stream::drop(std::vector<float> &y, std::vector<double> &pos, size_t want) {
    if (y.size() < 8 || want == 0) return;
    want = std::min(want, y.size() - 4);
    auto up = [&](size_t k) { return y[k - 1] < 0.0f && y[k] >= 0.0f; };
    size_t i = 1;
    while (i < y.size() && !up(i)) i++;
    size_t j = i + want;
    while (j < y.size() && !up(j)) j++;
    if (i >= y.size() || j >= y.size()) {  // no pair of upward zero crossings: cut at the start
        i = 0;
        j = want;
    }
    y.erase(y.begin() + (ptrdiff_t)i, y.begin() + (ptrdiff_t)j);
    if (!pos.empty()) pos.erase(pos.begin() + (ptrdiff_t)i, pos.begin() + (ptrdiff_t)j);
    stats.dropped += j - i;
}

bool Stream::on_capture(const float *x, uint32_t n, RenderIO &io) {
    // Frames through the model.
    fifo_.insert(fifo_.end(), x, x + n);
    size_t off = 0;
    float out[kFrame];
    while (fifo_.size() - off >= (size_t)kFrame) {
        sup.process(&fifo_[off], out);
        rs.push(out, kFrame);
        off += kFrame;
        double r = sup.last_run / ((double)kFrame / kRate);
        load_ = load_ == 0 ? r : load_ + 0.02 * (r - load_);
    }
    if (off) fifo_.erase(fifo_.begin(), fifo_.begin() + (ptrdiff_t)off);
    fifo_mean_ += 0.01 * ((double)fifo_.size() - fifo_mean_);

    // One render write.
    uint32_t pad = 0;
    if (!io.padding(pad)) return false;
    const double t = io.now();
    blk_.clear();
    pos_.clear();
    rs.produce(blk_, trace ? &pos_ : nullptr);

    uint32_t silence = 0;
    if (!started_) {
        // The queue's low point comes before the packets that complete fewer
        // frames, so start it higher by what this first block falls short of
        // the packet: its long-run minimum then sits at the target.
        double want = std::ceil(target() + std::max(0.0, (double)n - (double)blk_.size()));
        silence = pad < want ? (uint32_t)(want - pad) : 0;
    } else {
        double c = observe(t, pad);
        if (pad == 0) {
            logf("underrun at %.3f s: margin %.0f -> %.0f", t, margin_, std::min(margin_ + kMarginStep, kMarginMax));
            stats.underruns++;
            margin_ = std::min(margin_ + kMarginStep, kMarginMax);
            have_phase_ = false;  // the device read less than a period: the staircase broke
            silence = (uint32_t)std::ceil(target());
            c = silence;
        } else if (c > target() + 3.0 * std::max(period_, packet_)) {
            drop(blk_, pos_, (size_t)(c - target()));
        }
        win_min_ = std::min(win_min_, c);
    }

    uint32_t cap = io.capacity();
    uint32_t room = cap > pad ? cap - pad : 0;
    silence = std::min(silence, room);
    size_t fit = room - silence;
    if (blk_.size() > fit) {
        stats.overrun += blk_.size() - fit;
        blk_.resize(fit);
        if (!pos_.empty()) pos_.resize(fit);
    }
    wbuf_.assign(silence, 0.0f);
    wbuf_.insert(wbuf_.end(), blk_.begin(), blk_.end());
    if (trace) {
        wpos_.assign(silence, -1.0);
        wpos_.insert(wpos_.end(), pos_.begin(), pos_.end());
    }
    if (!wbuf_.empty() && !io.write(wbuf_.data(), trace ? wpos_.data() : nullptr, (uint32_t)wbuf_.size()))
        return false;
    written_ += wbuf_.size();
    stats.silence += silence;

    // Mean queue without probes: it falls from (after write) to the next reading.
    double qa = (double)pad + silence + 0.5 * (double)blk_.size() - 0.5 * period_;
    q_fallback_ = q_fallback_ < 0 ? qa : q_fallback_ + 0.01 * (qa - q_fallback_);
    if (t - last_probe_t_ > 1.0) q_mean_ = -1;

    if (!started_) {
        if (!io.start()) return false;
        started_ = true;
        win_start_ = t;
        have_phase_ = false;
    } else if (t - win_start_ >= 1.0) {
        window_end(t);
    }
    if (ppm_ < cmd_) ppm_ = std::min(cmd_, ppm_ + kSlew);
    else if (ppm_ > cmd_) ppm_ = std::max(cmd_, ppm_ - kSlew);
    rs.set_ratio(1.0 + ppm_ * 1e-6);
    return true;
}

bool Stream::on_probe(RenderIO &io) {
    if (!started_) return true;
    uint32_t pad = 0;
    if (!io.padding(pad)) return false;
    double t = io.now();
    observe(t, pad);
    q_mean_ = q_mean_ < 0 ? pad : q_mean_ + 0.005 * ((double)pad - q_mean_);
    last_probe_t_ = t;
    return true;
}

double Stream::delay_ms() const {
    double q = q_mean_ >= 0 ? q_mean_ : std::max(0.0, q_fallback_);
    return ((double)kModelDelay + fifo_mean_ + rs.buffered() + q) * 1000.0 / kRate;
}

}  // namespace hv
