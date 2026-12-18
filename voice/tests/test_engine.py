"""Tests for HanamiVoice.exe, the noise-removal engine (voice\\engine).

Run with the audio venv (numpy, scipy, soundfile):
    C:\\Users\\haoch\\AppData\\Local\\Temp\\nsb\\venv\\Scripts\\python.exe voice\\tests\\test_engine.py

No test opens a microphone, plays audio or streams to a device: --run is only started where
it exits before touching devices (a second instance), and --list only enumerates endpoints.
Everything runs at below-normal priority with no window.
"""
import ctypes
import json
import mmap
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
VOICE = HERE.parent
GCC_BIN = Path(r'C:\Users\haoch\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Local\GrabbitBuild\msys64\ucrt64\bin')
NSB = Path(r'C:\Users\haoch\AppData\Local\Temp\nsb')
FE_DRV = NSB / 'build' / 'fe' / 'fe_drv.exe'
WAVS = [NSB / 'data' / 'onset' / 'noisy' / f'on_0{i}.wav' for i in (1, 2, 3, 4)]
FLAGS = 0x00004000 | 0x08000000  # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
SR = 48000
DELAY = 704
LIM = {0: 0.0, 1: np.float32(10 ** (-18 / 20)), 2: np.float32(10 ** (-12 / 20))}

WORK = Path(tempfile.gettempdir()) / f'hvtest-{os.getpid()}'  # short path: Python here has no long paths
EXE = WORK / 'out' / 'HanamiVoice.exe'
REPORT = {}


def run(args, **kw):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, creationflags=FLAGS, **kw)


def setUpModule():
    WORK.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(VOICE / 'build.ps1'),
                        '-Out', str(WORK / 'out'), '-Obj', str(WORK / 'obj')],
                       capture_output=True, text=True, creationflags=FLAGS, timeout=900)
    if r.returncode != 0 or not EXE.exists():
        raise RuntimeError('build failed:\n' + r.stdout + r.stderr)
    one = sf.read(str(WAVS[0]), dtype='float32')[0]
    one.astype('<f4').tofile(WORK / 'on01.f32')
    parts = [sf.read(str(w), dtype='float32')[0] for w in WAVS if w.exists()]
    long = np.concatenate(parts)
    while len(long) < 60 * SR:
        long = np.concatenate([long, long])
    long[:60 * SR].astype('<f4').tofile(WORK / 'in60.f32')


def tearDownModule():
    shutil.rmtree(WORK, ignore_errors=True)
    if REPORT:
        print('\n' + json.dumps(REPORT, indent=1), file=sys.stderr)


def load(path, dtype='<f4'):
    return np.fromfile(str(path), dtype)


def process(inp, out, level):
    r = run([EXE, '--process', inp, out, '--level', level])
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def mix(enh, x, lim):
    """enh*(1-lim) + x[n-704]*lim in float32, lim per sample or scalar."""
    d = np.zeros_like(enh)
    d[DELAY:] = x[:len(enh) - DELAY]
    lim = np.asarray(lim, np.float32)
    return (enh * (np.float32(1) - lim) + d * lim).astype(np.float32)


def bandlimited(y, pos, taps=32):
    """y at fractional positions, Kaiser-windowed sinc: the ideal the resampler approximates."""
    out = np.empty(len(pos), np.float64)
    k = np.arange(-taps + 1, taps + 1)
    win_beta = 8.0
    for s in range(0, len(pos), 100000):
        p = pos[s:s + 100000]
        i = np.floor(p).astype(np.int64)
        f = p - i
        idx = i[:, None] + k[None, :]
        t = k[None, :] - f[:, None]
        w = np.sinc(t) * np.i0(win_beta * np.sqrt(np.clip(1 - (t / taps) ** 2, 0, 1))) / np.i0(win_beta)
        out[s:s + 100000] = (y[np.clip(idx, 0, len(y) - 1)] * w).sum(axis=1)
    return out


def snr_db(ref, got):
    noise = np.sum((ref - got) ** 2)
    return float('inf') if noise == 0 else 10 * np.log10(np.sum(ref ** 2) / noise)


def compare(sim_out, trace, expected, start=0):
    """SNR of the simulated device output against `expected` (processed-stream samples)."""
    n = min(len(sim_out), len(trace))
    sim_out, trace = sim_out[:n], trace[:n]
    ok = (trace >= 64) & (trace < len(expected) - 64) & (np.arange(n) >= start)
    ref = bandlimited(expected.astype(np.float64), trace[ok])
    return snr_db(ref, sim_out[ok].astype(np.float64)), int(ok.sum())


class BuildTests(unittest.TestCase):
    def test_version(self):
        r = run([EXE, '--version'])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), '1.0.0')

    def test_self_test(self):
        answer = WORK / 'self-test.txt'
        r = run([EXE, '--self-test', answer], timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(answer.read_text(encoding='utf-8').strip(), '1.0.0')

    def test_output_folder(self):
        names = sorted(p.name for p in (WORK / 'out').iterdir())
        self.assertIn('HanamiVoice.exe', names)
        self.assertIn('fe.q8', names)
        self.assertIn('fe-training-data.txt', names)

    def test_no_msys2_dlls(self):
        objdump = GCC_BIN / 'objdump.exe'
        if not objdump.exists():
            self.skipTest('objdump missing')
        r = run([objdump, '-p', EXE])
        dlls = sorted({line.split(':', 1)[1].strip().lower() for line in r.stdout.splitlines() if 'DLL Name' in line})
        for dll in dlls:
            self.assertFalse(dll.startswith(('libstdc++', 'libgcc', 'libwinpthread')), dlls)
        REPORT['imports'] = dlls

    def test_windows_subsystem(self):
        data = EXE.read_bytes()
        pe = struct.unpack_from('<I', data, 0x3C)[0]
        subsystem = struct.unpack_from('<H', data, pe + 24 + 68)[0]
        self.assertEqual(subsystem, 2)  # IMAGE_SUBSYSTEM_WINDOWS_GUI: no console window


class ProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.x = load(WORK / 'on01.f32')
        cls.stats = {lv: process(WORK / 'on01.f32', WORK / f'p{lv}.f32', lv) for lv in (0, 1, 2)}
        cls.y = {lv: load(WORK / f'p{lv}.f32') for lv in (0, 1, 2)}
        REPORT['process'] = cls.stats[0]

    def test_level0_matches_reference_driver(self):
        if not FE_DRV.exists():
            self.skipTest(f'{FE_DRV} missing')
        lst = WORK / 'list.txt'
        lst.write_text(f'{WORK / "on01.f32"}|{WORK / "ref.f32"}\n')
        r = run([FE_DRV, VOICE / 'third_party' / 'faster-enhancer' / 'fe.q8', lst])
        self.assertEqual(r.returncode, 0, r.stderr)
        ref = load(WORK / 'ref.f32')
        self.assertEqual(len(ref), len(self.y[0]))
        diff = float(np.max(np.abs(ref - self.y[0])))
        REPORT['level0_max_diff'] = diff
        self.assertLessEqual(diff, 1e-6)

    def test_same_length(self):
        for lv in (0, 1, 2):
            self.assertEqual(len(self.y[lv]), len(self.x))

    def test_levels_are_the_mix(self):
        for lv in (1, 2):
            want = mix(self.y[0], self.x, LIM[lv])
            self.assertLessEqual(float(np.max(np.abs(want - self.y[lv]))), 1e-6, f'level {lv}')

    def test_cost(self):
        s = self.stats[0]
        self.assertLess(s['load'], 0.5, s)


SIM_CASES = [(p, d, j) for p in (10, 3) for d in (-300, 0, 300) for j in (0, 3)]
# The queue cannot be shorter than what the 10 ms capture packets force: 14.67 ms (model) +
# 1.67 ms (frames waiting in the packetizer) + 6.67 ms (each packet holds one or two frames)
# + half a render period + one period + the 2 ms margin (the device may read just before a
# write). That is ~30 ms at a 10 ms period and ~26.5 ms at 3 ms, before any jitter.
LATENCY_LIMIT = {10: 35.0, 3: 30.0}


class SimulateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        process(WORK / 'in60.f32', WORK / 'p60.f32', 0)
        cls.p60 = load(WORK / 'p60.f32')

        def one(case):
            p, d, j = case
            name = f'sim_{p}_{d}_{j}'
            r = run([EXE, '--simulate', WORK / 'in60.f32', WORK / f'{name}.f32', '--drift-ppm', d,
                     '--jitter-ms', j, '--render-period-ms', p, '--trace', WORK / f'{name}.pos'], timeout=300)
            if r.returncode != 0:
                raise AssertionError(r.stderr)
            return case, json.loads(r.stdout)

        with ThreadPoolExecutor(4) as pool:
            cls.results = dict(pool.map(one, SIM_CASES))

    def test_no_underruns_and_bounded_queue(self):
        for case, s in self.results.items():
            with self.subTest(case=case):
                self.assertEqual(s['underruns'], 0, s)
                self.assertEqual(s['underruns_total'], 0, s)
                self.assertEqual(s['dropped'], 0, s)
                self.assertEqual(s['overrun'], 0, s)
                self.assertLess(s['queue_max_ms'], 40, s)
                # the last window's ratio: the true drift plus the P-term's reaction to window noise
                self.assertLessEqual(abs(s['ratio_ppm'] - case[1]), 100, s)

    def test_latency(self):
        table = {}
        for case, s in self.results.items():
            with self.subTest(case=case):
                table['%s ms period, %+d ppm, %s ms jitter' % case] = {
                    k: s[k] for k in ('latency_ms', 'latency_est_ms', 'queue_mean_ms', 'queue_min_ms',
                                      'queue_max_ms', 'ratio_ppm')}
                self.assertLess(s['latency_ms'], LATENCY_LIMIT[case[0]], s)
                self.assertLess(abs(s['latency_est_ms'] - s['latency_ms']), 1.5, s)
        REPORT['simulate'] = table

    def test_output_is_the_processed_stream(self):
        snrs = {}
        for case in SIM_CASES:
            name = 'sim_%s_%s_%s' % case
            with self.subTest(case=case):
                snr, n = compare(load(WORK / f'{name}.f32'), load(WORK / f'{name}.pos', '<f8'), self.p60)
                snrs[name] = round(snr, 1)
                self.assertGreater(n, 55 * SR)
                self.assertGreater(snr, 30.0)
        REPORT['simulate_snr_db'] = snrs


class SharedMemoryTests(unittest.TestCase):
    OFF_MAGIC, OFF_LEVEL, OFF_STOP, OFF_HEARTBEAT, OFF_STATE, OFF_PID = 0, 8, 12, 20, 24, 36

    def test_level_and_stop(self):
        name = f'Local\\HanamiVoiceTest-{uuid.uuid4().hex[:12]}'
        shm = mmap.mmap(-1, 4096, tagname=name)
        try:
            get = lambda off, fmt='<I': struct.unpack_from(fmt, shm, off)[0]
            out, trace = WORK / 'shm.f32', WORK / 'shm.pos'
            p = subprocess.Popen([str(EXE), '--simulate', str(WORK / 'on01.f32'), str(out), '--memory', name,
                                  '--speed', '8', '--trace', str(trace)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=FLAGS)

            def wait_beats(n):
                end = time.time() + 30
                while get(self.OFF_HEARTBEAT) < n:
                    self.assertIsNone(p.poll(), 'the simulation ended early')
                    self.assertLess(time.time(), end, 'no heartbeat')
                    time.sleep(0.002)

            wait_beats(300)                                     # 3 s of virtual time
            self.assertEqual(get(self.OFF_MAGIC), 0x494F5648)
            self.assertEqual(get(self.OFF_STATE, '<i'), 1)
            self.assertEqual(get(self.OFF_PID, '<i'), p.pid)
            struct.pack_into('<i', shm, self.OFF_LEVEL, 2)
            beat_level = get(self.OFF_HEARTBEAT)
            wait_beats(beat_level + 300)
            beat_stop = get(self.OFF_HEARTBEAT)
            struct.pack_into('<i', shm, self.OFF_STOP, 1)
            stdout, stderr = p.communicate(timeout=30)
            self.assertEqual(p.returncode, 0, stderr)
            s = json.loads(stdout)
            self.assertEqual(get(self.OFF_STATE, '<i'), 5)
            self.assertLessEqual(s['end_ms'] - beat_stop * 10.0, 200.0, s)
            self.assertEqual(len(s['level_changes']), 1, s)
            change = s['level_changes'][0]
            self.assertEqual(change['level'], 2)
            self.assertLessEqual(abs(change['ms'] - beat_level * 10.0), 200.0, s)
            REPORT['shared_memory'] = {'stop_after_ms': round(s['end_ms'] - beat_stop * 10.0, 1),
                                       'level_change_ms': change['ms'], 'heartbeat_at_write': beat_level}

            # The output follows the level: level 0 before the change, a 20 ms crossfade, level 2 after.
            x = load(WORK / 'on01.f32')
            enh = load(WORK / 'p0.f32') if (WORK / 'p0.f32').exists() else None
            if enh is None:
                process(WORK / 'on01.f32', WORK / 'p0.f32', 0)
                enh = load(WORK / 'p0.f32')
            k = change['sample']
            lim = np.zeros(len(enh), np.float32)
            step = np.float32(LIM[2] / 960)
            ramp = np.cumsum(np.full(960, step, np.float32), dtype=np.float32)
            lim[k:k + 960] = ramp[:max(0, min(960, len(enh) - k))]
            lim[k + 960:] = LIM[2]
            expected = mix(enh, x, lim)
            got, tr = load(out), load(trace, '<f8')
            snr, n = compare(got, tr, expected)
            self.assertGreater(n, 5 * SR)
            self.assertGreater(snr, 30.0)
            # ... and level 0 throughout would not match after the change.
            after = np.searchsorted(np.maximum.accumulate(tr), k + 2 * SR)
            snr0, _ = compare(got, tr, enh, start=int(after))
            self.assertLess(snr0, 20.0)
        finally:
            shm.close()

    def test_second_instance_exits_5(self):
        name = f'Local\\HanamiVoiceTest-{uuid.uuid4().hex[:12]}'
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        h = k32.CreateMutexW(None, False, name + '-engine')
        self.assertTrue(h)
        try:
            r = run([EXE, '--run', '--memory', name], timeout=30)   # exits before opening any device
            self.assertEqual(r.returncode, 5)
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))


class ListTests(unittest.TestCase):
    def test_list(self):
        r = run([EXE, '--list'], timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertTrue(lines, 'no endpoints listed')
        for line in lines:
            parts = line.split('\t')
            self.assertEqual(len(parts), 3, line)
            self.assertIn(parts[0], ('capture', 'render'))
            self.assertTrue(parts[1].startswith('{'), line)
        REPORT['list'] = {'capture': sum(l.startswith('capture') for l in lines),
                          'render': sum(l.startswith('render') for l in lines)}


if __name__ == '__main__':
    unittest.main(verbosity=2)
