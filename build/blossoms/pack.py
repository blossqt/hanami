r"""Draws the apps' cherry blossoms and packs them into the .bloom file each app shows (suitebloom.py):

    python build\blossoms\pack.py hanami out\blossom.bloom        (needs numpy, which no app does)
    python build\blossoms\pack.py panel app\hanami\ui\panel.bloom                 (the edge panel's)
    python build\blossoms\pack.py phone ...\grabbit\android-native\app\src\main\res\raw\blossom.bloom   (Grabbit's phone app's)

A .bloom file: b'BLM1', the length of a JSON head, the head, then every frame, each zlib-packed: how
many colours it has, those for a dark window, those for a light one (ARGB), and a byte a pixel. The head
says where each frame differs from the one before it (moves; in squares, changes.py), and what lies in the window's middle.
"""
import json, multiprocessing, struct, sys, zlib
import numpy as np
import changes
from flowers import MIDDLE, SIZE, T, art

FPS = 10


def frame(job):
    app, t = job
    pair = [art(app, t, dark).astype(np.uint32) for dark in (True, False)]
    both = np.stack([(p[..., 3] << 24 | p[..., 0] << 16 | p[..., 1] << 8 | p[..., 2]) * (p[..., 3] > 0) for p in pair], -1)
    colours, at = np.unique(both.reshape(-1, 2), axis=0, return_inverse=True)
    if len(colours) > 256:
        raise SystemExit(f'{app} at {t}: {len(colours)} colours, and a byte holds 256')
    return at.astype(np.uint8).reshape(both.shape[:2]), colours.astype('<u4')


def moved(before, now, left, top):
    """x, y, width, height of what differs between two frames, in the cut drawing."""
    differs = (before[1][before[0]] != now[1][now[0]]).any(-1)
    ys, xs = np.flatnonzero(differs.any(1)), np.flatnonzero(differs.any(0))
    return [int(xs[0] - left), int(ys[0] - top), int(xs[-1] + 1 - xs[0]), int(ys[-1] + 1 - ys[0])]


def main():
    app, out = sys.argv[1:3]
    n = round(T[app] * FPS)
    with multiprocessing.Pool() as pool:
        frames = pool.map(frame, [(app, i / n) for i in range(n)], 4)
    seen = np.stack([(c[a] != 0).any(-1) for a, c in frames]).any(0)       # cut to what is ever drawn on
    ys, xs = np.flatnonzero(seen.any(1)), np.flatnonzero(seen.any(0))
    top, foot, left, right = ys[0] // 2 * 2, ys[-1] // 2 * 2 + 2, xs[0] // 2 * 2, xs[-1] // 2 * 2 + 2       # even, for a screen at 100%
    packed = [zlib.compress(struct.pack('<H', len(c)) + c[:, 0].tobytes() + c[:, 1].tobytes()
                            + a[top:foot, left:right].tobytes(), 9) for a, c in frames]
    w, h = SIZE[app]
    if right > w or foot > h:
        raise SystemExit(f'{app}: its size has to be even')
    head = {'width': int(right - left), 'height': int(foot - top), 'fps': FPS, 'clips': {'loop': [0, n]},
            'margins': [int(left), int(top), int(w - right), int(h - foot)],
            'moves': [moved(frames[i - 1], frames[i], left, top) for i in range(n)], 'sizes': [len(p) for p in packed]}
    if app in MIDDLE:
        x, y = MIDDLE[app]
        head['middle'] = [int(x - left), int(y - top)]
    head = json.dumps(head).encode()
    with open(out, 'wb') as file:
        file.write(b'BLM1' + struct.pack('<I', len(head)) + head + b''.join(packed))
    changes.add(out)
    print(app, len(packed), 'frames', right - left, 'x', foot - top, 'most colours', max(len(c) for _, c in frames),
          round(sum(map(len, packed)) / 1024), 'KB')


if __name__ == '__main__':
    main()
