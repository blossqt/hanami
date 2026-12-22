r"""Draws the apps' cherry blossoms and packs them into the .bloom file each app shows (suitebloom.py):

    python build\blossoms\pack.py hanami out\blossom.bloom        (needs numpy, which no app does)

A .bloom file: b'BLM1', the length of a JSON head, the head, then every frame, each zlib-packed: how
many colours it has, those for a dark window, those for a light one (ARGB), and a byte a pixel.
"""
import json, multiprocessing, struct, sys, zlib
import numpy as np
from flowers import SIZE, T, art, ease

FPS = 10
TURN = 30           # frames the Kikuzakura takes to open or to close


def plan(app):
    """Its clips, by name: the (time round the loop, how it is drawn) of every frame."""
    n = round(T[app] * FPS)
    if app != 'keytap':
        return {'loop': [(i / n, {}) for i in range(n)]}
    clips = {'loop': [(i / n, {'o': 1.}) for i in range(n)], 'shut': [(i / n, {'o': 0.}) for i in range(n)]}
    for k in range(n // TURN):              # they start and end where the two loops are at that moment
        for name, way in (('close', lambda x: 1 - x), ('open', lambda x: x)):
            clips[f'{name}{k}'] = [((k * TURN + i) / n % 1, {'o': float(way(ease((i + 1) / (TURN + 1))))}) for i in range(TURN)]
    return clips


def frame(job):
    app, t, how = job
    pair = [art(app, t, dark, **how).astype(np.uint32) for dark in (True, False)]
    both = np.stack([(p[..., 3] << 24 | p[..., 0] << 16 | p[..., 1] << 8 | p[..., 2]) * (p[..., 3] > 0) for p in pair], -1)
    colours, at = np.unique(both.reshape(-1, 2), axis=0, return_inverse=True)
    if len(colours) > 256:
        raise SystemExit(f'{app} at {t}: {len(colours)} colours, and a byte holds 256')
    return at.astype(np.uint8).reshape(both.shape[:2]), colours.astype('<u4')


def main():
    app, out = sys.argv[1:3]
    clips = plan(app)
    with multiprocessing.Pool() as pool:
        frames = pool.map(frame, [(app, *f) for clip in clips.values() for f in clip], 4)
    seen = np.stack([(c[a] != 0).any(-1) for a, c in frames]).any(0)       # cut to what is ever drawn on
    ys, xs = np.flatnonzero(seen.any(1)), np.flatnonzero(seen.any(0))
    top, foot, left, right = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
    packed = [zlib.compress(struct.pack('<H', len(c)) + c[:, 0].tobytes() + c[:, 1].tobytes()
                            + a[top:foot, left:right].tobytes(), 9) for a, c in frames]
    places, at = {}, 0
    for name, clip in clips.items():
        places[name] = [at, len(clip)]
        at += len(clip)
    w, h = SIZE[app]
    head = json.dumps({'width': int(right - left), 'height': int(foot - top), 'fps': FPS, 'clips': places, 'turn': TURN,
                       'margins': [int(left), int(top), int(w - right), int(h - foot)],
                       'sizes': [len(p) for p in packed]}).encode()
    with open(out, 'wb') as file:
        file.write(b'BLM1' + struct.pack('<I', len(head)) + head + b''.join(packed))
    print(app, len(packed), 'frames', right - left, 'x', foot - top, 'most colours', max(len(c) for _, c in frames),
          round(sum(map(len, packed)) / 1024), 'KB')


if __name__ == '__main__':
    main()
