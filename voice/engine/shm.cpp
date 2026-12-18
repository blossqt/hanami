#include "shm.h"

namespace hv {

SharedBlock::~SharedBlock() {
    if (p_) UnmapViewOfFile((const void *)p_);
    if (map_) CloseHandle(map_);
}

bool SharedBlock::open(const std::wstring &name) {
    map_ = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, kShmSize, name.c_str());
    if (!map_) return false;
    p_ = (volatile Shared *)MapViewOfFile(map_, FILE_MAP_ALL_ACCESS, 0, 0, kShmSize);
    if (!p_) {
        CloseHandle(map_);
        map_ = nullptr;
        return false;
    }
    if (p_->magic == 0) {
        p_->layout = kLayout;
        MemoryBarrier();
        p_->magic = kMagic;
    }
    p_->pid = (int32_t)GetCurrentProcessId();
    return true;
}

int SharedBlock::level() const {
    int l = p_->level;
    return l < 0 || l > 2 ? 0 : l;
}

bool SharedBlock::stop() const { return p_->stop == 1; }

uint32_t SharedBlock::config_seq() const { return p_->config_seq; }

std::wstring SharedBlock::mic_id() const {
    wchar_t buf[512];
    for (int attempt = 0; attempt < 8; attempt++) {
        uint32_t before = p_->config_seq;
        MemoryBarrier();
        for (int i = 0; i < 512; i++) buf[i] = p_->mic_id[i];
        MemoryBarrier();
        if (p_->config_seq == before) break;
    }
    buf[511] = 0;
    return std::wstring(buf);
}

void SharedBlock::beat() { InterlockedIncrement((volatile LONG *)&p_->heartbeat); }

void SharedBlock::set_state(int32_t s) {
    MemoryBarrier();
    p_->state = s;
}

void SharedBlock::set_stats(float load, float delay_ms, uint32_t underruns) {
    p_->load = load;
    p_->delay_ms = delay_ms;
    p_->underruns = underruns;
}

static void put(volatile wchar_t *dst, size_t cap, const std::wstring &s) {
    size_t n = s.size() < cap - 1 ? s.size() : cap - 1;
    for (size_t i = 0; i < n; i++) dst[i] = s[i];
    dst[n] = 0;
}

void SharedBlock::set_names(const std::wstring &mic, const std::wstring &cable) {
    put(p_->mic_name, 256, mic);
    put(p_->cable_name, 256, cable);
}

}  // namespace hv
