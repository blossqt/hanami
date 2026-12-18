// HanamiVoice - the DSP path shared by --process, --simulate and --run.
//
//   capture packets -> Packetizer (320-sample frames) -> Suppressor (fe_run +
//   level mix) -> Resampler (cubic, ratio within +-1000 ppm) -> render queue.
//
// Stream ties them together and owns the render queue controller.
#pragma once
#include <cstdint>
#include <vector>

namespace hv {

constexpr int kRate = 48000;
constexpr int kFrame = 320;           // samples per fe_run
constexpr int kModelDelay = 704;      // fe_run's fixed output delay
constexpr int kRamp = 960;            // 20 ms crossfade on a level change
constexpr double kMaxPpm = 1000.0;

float level_lim(int level);           // 0 -> 0, 1 -> -18 dB, 2 -> -12 dB

// fe_run plus the level mix out = enh*(1-lim) + in[n-704]*lim.
class Suppressor {
public:
    void reset(int level);            // fe_reset, clear the delay line, lim at its target
    void set_level(int level);        // crossfades lim over kRamp samples
    int level() const { return level_; }
    void process(const float *in, float *out);  // kFrame samples each
    uint64_t samples() const { return n_; }      // samples processed since reset

    double last_run = 0;              // seconds spent in the last fe_run
    double total_run = 0;
    int64_t frames = 0;

private:
    float hist_[1024] = {};
    uint64_t n_ = 0;
    float lim_ = 0, target_ = 0, step_ = 0;
    int ramp_ = 0;
    int level_ = 0;
};

// Catmull-Rom fractional resampler. ratio = output samples per input sample.
// At ratio 1 from a whole-sample start it is an exact copy.
class Resampler {
public:
    void reset();
    void push(const float *x, int n);
    void set_ratio(double r) { ratio_ = r; }
    double ratio() const { return ratio_; }
    // Appends every output sample whose four taps are available. pos (optional)
    // receives each sample's position in the input stream.
    void produce(std::vector<float> &y, std::vector<double> *pos);
    double buffered() const;          // input samples waiting, in samples

private:
    std::vector<float> buf_;
    int64_t base_ = -1;               // absolute index of buf_[0]
    double t_ = 0;                    // absolute input position of the next output
    double ratio_ = 1;
};

// What the stream needs from a render device (real or simulated).
struct RenderIO {
    virtual ~RenderIO() {}
    virtual bool padding(uint32_t &frames) = 0;   // frames queued, not yet read by the device
    virtual uint32_t capacity() = 0;              // buffer size in frames
    virtual bool write(const float *mono, const double *pos, uint32_t n) = 0;
    virtual bool start() = 0;                     // called once, after the first write
    virtual double now() = 0;                     // seconds, same clock for every call
};

struct StreamStats {
    uint32_t underruns = 0;           // writes that found the queue empty
    uint64_t dropped = 0;             // samples dropped because the queue grew too long
    uint64_t overrun = 0;             // samples that did not fit the render buffer
    uint64_t silence = 0;             // silence samples written (start and refills)
};

class Stream {
public:
    // period: the render device's period in frames (what it reads at a time);
    // packet: the capture packet size in frames (10 ms = 480 by default).
    void reset(int level, double period, double packet);
    void set_level(int level) { sup.set_level(level); }

    // One captured packet: process every whole frame, then one render write.
    // Returns false when the render device failed.
    bool on_capture(const float *x, uint32_t n, RenderIO &io);
    // A padding reading between writes; sharpens the estimate of the device's
    // read phase and of the queue's mean length.
    bool on_probe(RenderIO &io);

    double ratio_ppm() const { return ppm_; }
    double margin_ms() const { return margin_ * 1000.0 / kRate; }
    double target() const { return period_ + margin_; }
    double delay_ms() const;          // estimate of the delay the engine adds
    double load() const { return load_; }

    Suppressor sup;
    Resampler rs;
    StreamStats stats;
    bool trace = false;               // keep positions for --simulate's trace

private:
    double observe(double t, uint32_t pad);       // conservative continuous queue
    void window_end(double t);
    void drop(std::vector<float> &y, std::vector<double> &pos, size_t want);

    std::vector<float> fifo_;
    std::vector<float> frame_out_;
    std::vector<float> blk_, wbuf_;
    std::vector<double> pos_, wpos_;

    double period_ = 480, packet_ = 480;
    double margin_ = 96;              // 2 ms to start; +1 ms per underrun, at most 20 ms
    bool started_ = false;
    uint64_t written_ = 0;            // every frame ever written, silence included

    // The device reads `period_` frames at a time, so padding falls in steps.
    // Consumed = written - padding is a staircase over a continuous read
    // position R(t) = R0 + rest_. Each reading bounds R0 to [v - period, v);
    // hi_/lo_ intersect those bounds (widened slowly for clock error).
    bool have_phase_ = false;
    double hi_ = 0, lo_ = 0, rest_ = 0, last_t_ = 0;
    double last_consumed_ = 0;

    // Controller: window minimum of the conservative queue before each write,
    // steered toward period + margin with a slow PI loop.
    double win_start_ = 0, win_min_ = 1e18;
    double min_step_ = 1e18;          // smallest consumption step seen in the window
    double integ_ = 0, cmd_ = 0, ppm_ = 0;

    // Estimates for delay_ms.
    double q_mean_ = -1, q_fallback_ = -1, fifo_mean_ = 0, load_ = 0;
    double last_probe_t_ = -1e9;
};

}  // namespace hv
