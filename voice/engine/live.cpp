// HanamiVoice --list and --run: Windows Core Audio (WASAPI).
#include <initguid.h>
#include <windows.h>
#include <avrt.h>
#include <audioclient.h>
#include <functiondiscoverykeys_devpkey.h>
#include <mmdeviceapi.h>

#include <cmath>
#include <cwctype>
#include <string>
#include <vector>

#include "core.h"
#include "modes.h"
#include "shm.h"
#include "util.h"

namespace hv {

namespace {

// KSDATAFORMAT_SUBTYPE_IEEE_FLOAT
const GUID kFloatSubtype = {0x00000003, 0x0000, 0x0010, {0x80, 0x00, 0x00, 0xaa, 0x00, 0x38, 0x9b, 0x71}};
constexpr REFERENCE_TIME kBuffer100ms = 1000000;

template <class T> void release(T *&p) {
    if (p) {
        p->Release();
        p = nullptr;
    }
}

bool contains_ci(const std::wstring &hay, const wchar_t *needle) {
    std::wstring h = hay, n = needle;
    for (auto &c : h) c = (wchar_t)towlower(c);
    for (auto &c : n) c = (wchar_t)towlower(c);
    return h.find(n) != std::wstring::npos;
}

bool is_vb_audio(const std::wstring &name) { return contains_ci(name, L"VB-Audio"); }

struct Endpoint {
    std::wstring id, name;
};

std::wstring friendly_name(IMMDevice *d) {
    std::wstring name;
    IPropertyStore *ps = nullptr;
    if (SUCCEEDED(d->OpenPropertyStore(STGM_READ, &ps))) {
        PROPVARIANT v;
        PropVariantInit(&v);
        if (SUCCEEDED(ps->GetValue(PKEY_Device_FriendlyName, &v)) && v.vt == VT_LPWSTR && v.pwszVal)
            name = v.pwszVal;
        PropVariantClear(&v);
        ps->Release();
    }
    return name;
}

std::wstring device_id(IMMDevice *d) {
    std::wstring s;
    LPWSTR id = nullptr;
    if (SUCCEEDED(d->GetId(&id)) && id) {
        s = id;
        CoTaskMemFree(id);
    }
    return s;
}

std::vector<Endpoint> endpoints(IMMDeviceEnumerator *e, EDataFlow flow) {
    std::vector<Endpoint> list;
    IMMDeviceCollection *col = nullptr;
    if (FAILED(e->EnumAudioEndpoints(flow, DEVICE_STATE_ACTIVE, &col))) return list;
    UINT n = 0;
    col->GetCount(&n);
    for (UINT i = 0; i < n; i++) {
        IMMDevice *d = nullptr;
        if (SUCCEEDED(col->Item(i, &d))) {
            list.push_back({device_id(d), friendly_name(d)});
            d->Release();
        }
    }
    col->Release();
    return list;
}

IMMDeviceEnumerator *enumerator() {
    IMMDeviceEnumerator *e = nullptr;
    CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, __uuidof(IMMDeviceEnumerator), (void **)&e);
    return e;
}

// The microphone to use: mic_id if given; otherwise the default console
// capture device, then the default communications one, then the first active
// one, never an endpoint whose name contains "VB-Audio" (that would loop back
// the engine's own output).
IMMDevice *pick_capture(IMMDeviceEnumerator *e, const std::wstring &want, Endpoint &ep) {
    auto usable = [&](IMMDevice *d) {
        DWORD state = 0;
        if (!d || FAILED(d->GetState(&state)) || state != DEVICE_STATE_ACTIVE) return false;
        ep.name = friendly_name(d);
        ep.id = device_id(d);
        return !is_vb_audio(ep.name);
    };
    IMMDevice *d = nullptr;
    if (!want.empty()) {
        if (SUCCEEDED(e->GetDevice(want.c_str(), &d)) && usable(d)) return d;
        release(d);
        return nullptr;
    }
    for (ERole role : {eConsole, eCommunications}) {
        if (SUCCEEDED(e->GetDefaultAudioEndpoint(eCapture, role, &d)) && usable(d)) return d;
        release(d);
    }
    for (const Endpoint &c : endpoints(e, eCapture)) {
        if (is_vb_audio(c.name)) continue;
        if (SUCCEEDED(e->GetDevice(c.id.c_str(), &d)) && usable(d)) return d;
        release(d);
    }
    return nullptr;
}

IMMDevice *find_cable(IMMDeviceEnumerator *e, Endpoint &ep) {
    for (const Endpoint &c : endpoints(e, eRender)) {
        if (!contains_ci(c.name, L"CABLE Input")) continue;
        IMMDevice *d = nullptr;
        if (SUCCEEDED(e->GetDevice(c.id.c_str(), &d))) {
            ep = c;
            return d;
        }
    }
    return nullptr;
}

bool is_float48(const WAVEFORMATEX *f) {
    if (!f || f->nSamplesPerSec != 48000 || f->wBitsPerSample != 32) return false;
    if (f->wFormatTag == WAVE_FORMAT_IEEE_FLOAT) return true;
    if (f->wFormatTag == WAVE_FORMAT_EXTENSIBLE && f->cbSize >= 22) {
        const WAVEFORMATEXTENSIBLE *x = (const WAVEFORMATEXTENSIBLE *)f;
        return IsEqualGUID(x->SubFormat, kFloatSubtype) != 0;
    }
    return false;
}

WAVEFORMATEX mono48() {
    WAVEFORMATEX f = {};
    f.wFormatTag = WAVE_FORMAT_IEEE_FLOAT;
    f.nChannels = 1;
    f.nSamplesPerSec = 48000;
    f.wBitsPerSample = 32;
    f.nBlockAlign = 4;
    f.nAvgBytesPerSec = 48000 * 4;
    return f;
}

struct Capture {
    IAudioClient *ac = nullptr;
    IAudioCaptureClient *cc = nullptr;
    HANDLE ev = nullptr;
    bool raw = false;
    double packet = 480;

    bool open(IMMDevice *d) {
        ev = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        if (!ev) return false;
        for (int attempt = 0; attempt < 2; attempt++) {
            raw = attempt == 0;
            IAudioClient2 *ac2 = nullptr;
            if (SUCCEEDED(d->Activate(__uuidof(IAudioClient2), CLSCTX_ALL, nullptr, (void **)&ac2))) {
                if (raw) {
                    // Raw mode skips the endpoint's effects (Voice Clarity and other APOs),
                    // which add delay and gate quiet speech.
                    AudioClientProperties p = {};
                    p.cbSize = sizeof p;
                    p.bIsOffload = FALSE;
                    p.eCategory = AudioCategory_Other;
                    p.Options = AUDCLNT_STREAMOPTIONS_RAW;
                    if (FAILED(ac2->SetClientProperties(&p))) {
                        ac2->Release();
                        continue;
                    }
                }
                ac = ac2;
            } else {
                if (raw) continue;
                if (FAILED(d->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, (void **)&ac))) return false;
            }
            WAVEFORMATEX f = mono48();
            HRESULT hr = ac->Initialize(AUDCLNT_SHAREMODE_SHARED,
                                        AUDCLNT_STREAMFLAGS_EVENTCALLBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM |
                                            AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,
                                        kBuffer100ms, 0, &f, nullptr);
            if (SUCCEEDED(hr)) break;
            logf("capture Initialize (raw %d) failed: 0x%08lx", (int)raw, (unsigned long)hr);
            release(ac);
        }
        if (!ac) return false;
        REFERENCE_TIME def = 0, mn = 0;
        if (SUCCEEDED(ac->GetDevicePeriod(&def, &mn)) && def > 0) packet = def * 48000.0 / 1e7;
        if (FAILED(ac->SetEventHandle(ev))) return false;
        if (FAILED(ac->GetService(__uuidof(IAudioCaptureClient), (void **)&cc))) return false;
        return true;
    }
    void close() {
        if (ac) ac->Stop();
        release(cc);
        release(ac);
        if (ev) CloseHandle(ev);
        ev = nullptr;
    }
};

struct Render : RenderIO {
    IAudioClient *ac = nullptr;
    IAudioRenderClient *rc = nullptr;
    UINT32 frames = 0;
    UINT32 channels = 1;
    double period = 480;
    bool low_latency = false;
    bool failed = false;

    bool open(IMMDevice *d) {
        // At the engine's smallest period when the mix format is 48 kHz float:
        // the device then reads in small steps and the queue can be shorter.
        IAudioClient3 *ac3 = nullptr;
        if (SUCCEEDED(d->Activate(__uuidof(IAudioClient3), CLSCTX_ALL, nullptr, (void **)&ac3))) {
            WAVEFORMATEX *mix = nullptr;
            bool ok = false;
            if (SUCCEEDED(ac3->GetMixFormat(&mix)) && is_float48(mix)) {
                UINT32 def = 0, fund = 0, mn = 0, mx = 0;
                if (SUCCEEDED(ac3->GetSharedModeEnginePeriod(mix, &def, &fund, &mn, &mx)) && mn > 0 &&
                    SUCCEEDED(ac3->InitializeSharedAudioStream(0, mn, mix, nullptr)) &&
                    SUCCEEDED(ac3->GetBufferSize(&frames)) && frames >= 1600) {
                    channels = mix->nChannels;
                    period = mn;
                    ok = true;
                } else {
                    logf("low-latency render not used (period %u, buffer %u)", mn, frames);
                }
            }
            if (mix) CoTaskMemFree(mix);
            if (ok) {
                ac = ac3;
                low_latency = true;
            } else {
                ac3->Release();
            }
        }
        if (!ac) {
            if (FAILED(d->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, (void **)&ac))) return false;
            WAVEFORMATEX f = mono48();
            HRESULT hr = ac->Initialize(AUDCLNT_SHAREMODE_SHARED,
                                        AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,
                                        kBuffer100ms, 0, &f, nullptr);
            if (FAILED(hr)) {
                logf("render Initialize failed: 0x%08lx", (unsigned long)hr);
                return false;
            }
            if (FAILED(ac->GetBufferSize(&frames))) return false;
            REFERENCE_TIME def = 0, mn = 0;
            if (SUCCEEDED(ac->GetDevicePeriod(&def, &mn)) && def > 0) period = def * 48000.0 / 1e7;
            channels = 1;
        }
        return SUCCEEDED(ac->GetService(__uuidof(IAudioRenderClient), (void **)&rc));
    }
    void close() {
        if (ac) ac->Stop();
        release(rc);
        release(ac);
    }

    bool padding(uint32_t &f) override {
        UINT32 p = 0;
        if (FAILED(ac->GetCurrentPadding(&p))) return failed = true, false;
        f = p;
        return true;
    }
    uint32_t capacity() override { return frames; }
    bool write(const float *y, const double *, uint32_t n) override {
        BYTE *data = nullptr;
        if (FAILED(rc->GetBuffer(n, &data))) return failed = true, false;
        float *o = (float *)data;
        if (channels == 1) {
            memcpy(o, y, n * 4);
        } else {
            for (uint32_t i = 0; i < n; i++) {
                float *f = o + (size_t)i * channels;
                f[0] = f[1] = y[i];
                for (UINT32 c = 2; c < channels; c++) f[c] = 0.0f;
            }
        }
        if (FAILED(rc->ReleaseBuffer(n, 0))) return failed = true, false;
        return true;
    }
    bool start() override { return SUCCEEDED(ac->Start()) || (failed = true, false); }
    double now() override { return qpc_seconds(); }
};

enum class Outcome { Exit, Reopen, CaptureError, RenderError };

class Live {
public:
    Live(SharedBlock &shm, HANDLE parent) : shm_(shm), parent_(parent) {}

    void loop() {
        timer_ = CreateWaitableTimerExW(nullptr, nullptr, 0x00000002 /* HIGH_RESOLUTION */, TIMER_ALL_ACCESS);
        if (!timer_) timer_ = CreateWaitableTimerW(nullptr, FALSE, nullptr);
        IMMDeviceEnumerator *e = enumerator();
        while (!should_exit()) {
            if (!e && !(e = enumerator())) {
                shm_.set_state(kNoMicrophone);
                if (!pause(1000)) break;
                continue;
            }
            seq_ = shm_.config_seq();
            want_ = shm_.mic_id();
            Endpoint mic, cable;
            IMMDevice *md = pick_capture(e, want_, mic);
            if (!md) {
                shm_.set_names(L"", L"");
                shm_.set_state(kNoMicrophone);
                if (!pause(1000)) break;
                continue;
            }
            IMMDevice *cd = find_cable(e, cable);
            if (!cd) {
                md->Release();
                shm_.set_names(mic.name, L"");
                shm_.set_state(kNoCable);
                if (!pause(2000)) break;
                continue;
            }
            shm_.set_names(mic.name, cable.name);
            Render render;
            Capture cap;
            Outcome o = Outcome::Reopen;
            if (!render.open(cd)) {
                o = Outcome::RenderError;
            } else if (!cap.open(md)) {
                o = Outcome::CaptureError;
            } else {
                logf("mic \"%s\" (raw %d, packet %.0f), cable \"%s\" (period %.0f, buffer %u, low latency %d, %u ch)",
                     utf8(mic.name).c_str(), (int)cap.raw, cap.packet, utf8(cable.name).c_str(), render.period,
                     render.frames, (int)render.low_latency, render.channels);
                o = stream(e, mic, cap, render);
            }
            cap.close();
            render.close();
            md->Release();
            cd->Release();
            if (o == Outcome::Exit) break;
            if (o == Outcome::CaptureError || o == Outcome::RenderError) {
                logf("%s error; retrying", o == Outcome::CaptureError ? "capture" : "render");
                shm_.set_state(o == Outcome::CaptureError ? kNoMicrophone : kNoCable);
                // A failed device may be the default one changing: look again at once
                // when Hanami changes the choice, otherwise after 1 s.
                if (!pause(1000)) break;
            }
        }
        release(e);
        if (timer_) CloseHandle(timer_);
    }

private:
    bool should_exit() {
        if (shm_.stop()) return true;
        return parent_ && WaitForSingleObject(parent_, 0) == WAIT_OBJECT_0;
    }

    void housekeeping(double t, bool force = false) {
        if (force || t - last_beat_ >= 0.04) {
            shm_.beat();
            last_beat_ = t;
        }
    }

    // Waits ms, beating; false when it is time to exit. Ends early on a config change.
    bool pause(int ms) {
        double end = qpc_seconds() + ms / 1000.0;
        for (;;) {
            double t = qpc_seconds();
            housekeeping(t, true);
            if (should_exit()) return false;
            if (shm_.config_seq() != seq_ || t >= end) return true;
            if (parent_) {
                if (WaitForSingleObject(parent_, 50) == WAIT_OBJECT_0) return false;
            } else {
                Sleep(50);
            }
        }
    }

    Outcome stream(IMMDeviceEnumerator *e, const Endpoint &mic, Capture &cap, Render &render) {
        Stream st;
        st.reset(shm_.level(), render.period, cap.packet);
        if (FAILED(cap.ac->Start())) return Outcome::CaptureError;
        shm_.set_state(kRunning);
        HANDLE hs[3] = {cap.ev, timer_, parent_};
        DWORD nh = parent_ ? 3 : 2;
        double t0 = qpc_seconds();
        double last_packet = t0, last_check = t0, last_stats = t0;
        uint64_t k = 0;
        std::vector<float> zeros;
        const double golden = 0.6180339887498949;
        for (;;) {
            DWORD w = WaitForMultipleObjects(nh, hs, FALSE, 50);
            double t = qpc_seconds();
            if (w == WAIT_OBJECT_0 + 2) return Outcome::Exit;
            if (w == WAIT_OBJECT_0) {
                for (;;) {
                    UINT32 next = 0;
                    if (FAILED(cap.cc->GetNextPacketSize(&next))) return Outcome::CaptureError;
                    if (next == 0) break;
                    BYTE *data = nullptr;
                    UINT32 n = 0;
                    DWORD flags = 0;
                    if (FAILED(cap.cc->GetBuffer(&data, &n, &flags, nullptr, nullptr))) return Outcome::CaptureError;
                    const float *x = (const float *)data;
                    if (flags & AUDCLNT_BUFFERFLAGS_SILENT) {
                        if (zeros.size() < n) zeros.assign(n, 0.0f);
                        x = zeros.data();
                    }
                    st.set_level(shm_.level());
                    bool ok = n == 0 || st.on_capture(x, n, render);
                    cap.cc->ReleaseBuffer(n);
                    if (!ok) return Outcome::RenderError;
                    last_packet = t;
                }
                // One padding reading at a varying point before the next packet.
                k++;
                double off = std::fmod((double)k * golden, 1.0) * (cap.packet / 48.0);  // ms
                LARGE_INTEGER due;
                due.QuadPart = -(LONGLONG)(off * 10000.0);
                if (timer_ && due.QuadPart < 0) SetWaitableTimer(timer_, &due, 0, nullptr, nullptr, FALSE);
            } else if (w == WAIT_OBJECT_0 + 1) {
                if (!st.on_probe(render)) return Outcome::RenderError;
            }
            housekeeping(t);
            if (t - last_stats >= 0.1) {
                shm_.set_stats((float)st.load(), (float)st.delay_ms(), st.stats.underruns);
                last_stats = t;
            }
            if (shm_.stop()) return Outcome::Exit;
            if (shm_.config_seq() != seq_) return Outcome::Reopen;
            if (t - last_packet > 3.0) return Outcome::CaptureError;
            if (want_.empty() && t - last_check >= 2.0) {
                last_check = t;
                Endpoint now_ep;
                IMMDevice *d = pick_capture(e, L"", now_ep);
                bool changed = d && now_ep.id != mic.id;
                release(d);
                if (changed) {
                    logf("default microphone changed to \"%s\"", utf8(now_ep.name).c_str());
                    return Outcome::Reopen;
                }
            }
        }
    }

    SharedBlock &shm_;
    HANDLE parent_;
    HANDLE timer_ = nullptr;
    uint32_t seq_ = 0;
    std::wstring want_;
    double last_beat_ = 0;
};

}  // namespace

int run_list() {
    if (FAILED(CoInitializeEx(nullptr, COINIT_MULTITHREADED))) return 1;
    IMMDeviceEnumerator *e = enumerator();
    if (!e) {
        err("The audio device list is unavailable.\n");
        CoUninitialize();
        return 1;
    }
    std::string text;
    for (EDataFlow flow : {eCapture, eRender}) {
        for (const Endpoint &ep : endpoints(e, flow))
            text += std::string(flow == eCapture ? "capture" : "render") + "\t" + utf8(ep.id) + "\t" +
                    utf8(ep.name) + "\n";
    }
    out(text);
    e->Release();
    CoUninitialize();
    return 0;
}

int run_live(const std::wstring &memory, uint32_t parent_pid) {
    HANDLE mutex = CreateMutexW(nullptr, FALSE, (memory + L"-engine").c_str());
    if (!mutex) return 1;
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        CloseHandle(mutex);
        return 5;
    }
    SharedBlock shm;
    if (!shm.open(memory)) return 1;
    shm.set_state(kStarting);
    HANDLE parent = nullptr;
    if (parent_pid) {
        parent = OpenProcess(SYNCHRONIZE, FALSE, parent_pid);
        if (!parent) {
            shm.set_state(kStopped);
            return 0;
        }
    }
    std::string why;
    if (!load_model(exe_dir() + L"\\fe.q8", why)) {
        logf("%s", why.c_str());
        shm.set_state(kModelFailed);
        return 4;
    }
    if (FAILED(CoInitializeEx(nullptr, COINIT_MULTITHREADED))) {
        shm.set_state(kStopped);
        return 1;
    }
    set_ftz_daz();
    DWORD task = 0;
    HANDLE mmcss = AvSetMmThreadCharacteristicsW(L"Pro Audio", &task);
    if (!mmcss) logf("MMCSS registration failed: %lu", GetLastError());
    {
        Live live(shm, parent);
        live.loop();
    }
    if (mmcss) AvRevertMmThreadCharacteristics(mmcss);
    CoUninitialize();
    shm.set_state(kStopped);
    if (parent) CloseHandle(parent);
    CloseHandle(mutex);
    return 0;
}

}  // namespace hv
