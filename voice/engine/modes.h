// HanamiVoice - entry points of the command-line modes.
#pragma once
#include <cstdint>
#include <string>

namespace hv {

struct SimArgs {
    std::wstring in, out, trace, memory;
    double drift_ppm = 0;      // render clock speed against capture, in ppm
    double jitter_ms = 0;      // capture wake-up delay, uniform 0..jitter
    double period_ms = 10;     // render device period
    double phase = 0.5;        // first render read, as a share of the period after start
    double speed = 0;          // virtual seconds per real second; 0 = as fast as possible
    int level = 0;
    uint32_t seed = 1;
};

int run_process(const std::wstring &in, const std::wstring &out, int level);
int run_simulate(const SimArgs &a);
int run_list();
int run_live(const std::wstring &memory, uint32_t parent_pid);

}  // namespace hv
