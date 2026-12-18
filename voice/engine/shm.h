// HanamiVoice - the shared-memory control block Hanami and the engine share.
#pragma once
#include <windows.h>
#include <cstddef>
#include <cstdint>
#include <string>

namespace hv {

constexpr uint32_t kMagic = 0x494F5648;  // 'HVOI'
constexpr uint32_t kLayout = 1;
constexpr DWORD kShmSize = 4096;

enum State : int32_t {
    kStarting = 0,
    kRunning = 1,
    kNoMicrophone = 2,
    kNoCable = 3,
    kModelFailed = 4,
    kStopped = 5,
};

#pragma pack(push, 4)
struct Shared {
    uint32_t magic;            // 0
    uint32_t layout;           // 4
    int32_t level;             // 8   Hanami: 0 Maximum, 1 Balanced, 2 Light
    int32_t stop;              // 12  Hanami: 1 = exit
    uint32_t config_seq;       // 16  Hanami bumps it after changing mic_id
    uint32_t heartbeat;        // 20  engine, at least every 100 ms
    int32_t state;             // 24  engine, State
    float load;                // 28  engine, fe_run time / real time
    float delay_ms;            // 32  engine, estimated added delay
    int32_t pid;               // 36  engine
    uint32_t underruns;        // 40  engine
    uint32_t reserved;         // 44
    wchar_t mic_id[512];       // 48   Hanami; empty = automatic
    wchar_t mic_name[256];     // 1072 engine
    wchar_t cable_name[256];   // 1584 engine
};
#pragma pack(pop)

static_assert(offsetof(Shared, mic_id) == 48, "layout");
static_assert(offsetof(Shared, mic_name) == 1072, "layout");
static_assert(offsetof(Shared, cable_name) == 1584, "layout");
static_assert(sizeof(Shared) <= kShmSize, "layout");

class SharedBlock {
public:
    ~SharedBlock();
    bool open(const std::wstring &name);   // creates it or opens the existing one
    bool ok() const { return p_ != nullptr; }

    int level() const;
    bool stop() const;
    uint32_t config_seq() const;
    std::wstring mic_id() const;           // read consistently against config_seq

    void beat();
    void set_state(int32_t s);
    void set_stats(float load, float delay_ms, uint32_t underruns);
    void set_names(const std::wstring &mic, const std::wstring &cable);

private:
    HANDLE map_ = nullptr;
    volatile Shared *p_ = nullptr;
};

}  // namespace hv
