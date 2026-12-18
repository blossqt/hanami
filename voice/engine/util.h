// HanamiVoice - small helpers shared by every mode.
#pragma once
#include <cstdint>
#include <string>
#include <vector>

namespace hv {

constexpr const char *kVersion = "1.0.0";

double qpc_seconds();                                    // monotonic seconds
void out(const std::string &utf8);                       // stdout, raw bytes
void err(const std::string &utf8);                       // stderr, raw bytes
std::string utf8(const std::wstring &w);
std::wstring wide(const std::string &s);
bool read_file(const std::wstring &path, std::vector<uint8_t> &data);
bool write_file(const std::wstring &path, const void *data, size_t size);
std::wstring exe_dir();                                  // folder of HanamiVoice.exe

// Optional debug log (--log <file>); nothing is written unless it was opened.
void log_open(const std::wstring &path);
void logf(const char *fmt, ...);

// The model. load_model() reads fe.q8 (kept alive for the process) and calls
// fe_init once; it refuses CPUs without AVX2/FMA/F16C, which the int8 kernels need.
bool load_model(const std::wstring &weights, std::string &why);
const char *model_tier();

void set_ftz_daz();

}  // namespace hv
