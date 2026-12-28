r"""Draws Dropshift's cherry blossoms, all Ukon, into the three .bloom files it shows (its ui\ukon.py):

    python build\blossoms\dropshift.py <Dropshift's app\dropshift\ui>       (needs numpy and PySide6)

ukon-menu.bloom is the flower in the drop menu, ukon-progress.bloom the one that opens with a job, and
ukon-petals.bloom the petals of a drop: a clip for each shape and colour, a frame for each turn and lean.
"""
import json, multiprocessing, struct, sys, zlib
from pathlib import Path
import numpy as np
import changes
from flowers import DUSK, INK, ease, wave
from petalwork import Scene, arch, branch, calyx, leafbud, petal, rot, sprig, stamens, tube

OPENING, AGEING, LOOP = 40, 10, 40
FIRST = .64, .42, .26, .16                  # how far each ring of petals is open to begin with: never a shut bud
MENU, MIDDLE = (456, 380), (140, 266)        # the menu's drawing, and what of it lies in the menu's middle
PETALS = {'cream': {'petal': '#e9e3a8', 'back': '#c3b978', 'edge': '#8d8a50'},
          'pink': {'petal': '#eab0bd', 'back': '#c3b978', 'edge': '#8d8a50'}}


def ukon(sc, neck, L, o, age, t, foot, nod=-18, turn=-12, roll=0, seed=0, ph=0., out=.4, sink=.3):
    """One flower, hung by its neck. o: 0 a loose cup, 1 open; age: how pink its heart is; t: round its sway; foot: where
    its stalk leaves the shared one. At first it looks well down, and it lifts its face as it opens."""
    w = wave(t, 1, ph); m = ease(.5 + .5 * o)
    R = rot(-52 + (nod + 52) * ease(o * 1.1) + 3 * wave(t, 1, ph + .2), turn * m + 4 * w, 4 * w)
    neck = np.asarray(neck, float) + np.array([L * .035 * w, L * .02 * wave(t, 2, ph), 0])
    deep = L * .30; p = neck + R @ np.array([0, 0, deep])
    arch(sc, foot, p, R, deep, 4, max(.8, L * .026), out, sink)
    calyx(sc, R, p, L * (.10 + .04 * (1 - m)), deep, 4, phi0=roll, shape='funnel', lift=64 * (1 - m), bend=36 * (1 - m), long=3.2)
    for r, (n, long, lift, bend, z) in enumerate(((5, 1, 3, 6, 0), (5, .90, 18, 6, 3), (4, .70, 36, 8, 6), (2, .50, 54, 14, 8))):
        mine = float(ease(o * (1 - FIRST[r]) + FIRST[r]))
        for i in range(n):
            petal(sc, R, p, roll + 360 * i / n + r * 37, L * long * (.70 + .30 * o), wide=.41,
                  lift=(lift + 3 * (i % 2)) * mine + 66 * (1 - mine), bend=bend * mine + 58 * (1 - mine),
                  cup=.42 + .45 * (1 - mine), notch=.07 * mine, nw=.07, ruffle=.02, z0=(z + (i % 2) * 1.2) * L / 72 * mine,
                  r0=2 * L / 72, ramp=0, seed=i + r * 5 + seed, vein=.13 if L > 40 else 0, dens=min(.55, L / 60),
                  tone=lambda s, u, r=r: .44 + .44 * np.minimum(s * 1.3, 1) - .02 * r,
                  blush=lambda s, u, r=r: np.clip(age * (1.25 + .12 * r - 1.55 * s ** .8), 0, 1))
    if o > .2:
        stamens(sc, R, p, 24 if L > 40 else 9, L * .30 * m, (5, 50), (1, 2), seed=1 + seed, z0=8 * L / 72, size=max(.7, 1.2 * L / 72))


def dusk(im, by):
    k = im[..., 3] == 255
    im[k, :3] = np.round(im[k, :3] * np.minimum(1, by))
    return im


def menu(t, dark):
    """A cluster on the stalk it shares, hung from a branch that comes in from the upper right; leaves from the same bud."""
    sc = Scene(*MENU); w = wave(t); x, y = MIDDLE; spur = np.array([x + 66, y - 120, -56])
    branch(sc, ((x + 330, y - 262, -64), (x + 230, y - 186, -64), (x + 140, y - 142, -63), (x + 66, y - 130, -62),
                (x + 6, y - 134, -62), (x - 44, y - 150, -62)), 6.4, 1.2, 3, knots=(.3, .5, .72, .86))
    leafbud(sc, (x - 43.5, y - 150, -61), 208, 7, 3, .2)
    tube(sc, (x + 65, y - 130, -60), spur, 3, 2.4, 3)
    fork = spur + (-3 + .6 * w, 44, 2)
    tube(sc, spur, fork, 1.7, 1.6, 4, mid=spur + (2, 24, 0))
    for phi, long, seed, ph in ((158, 62, 1, .1), (6, 54, 2, .5), (52, 34, 4, .8)):
        sprig(sc, spur + (0, 0, -3), phi, long, 5, 4, seed, .17, 24, 2.5 * wave(t, 1, ph))
    ukon(sc, (x + 4, y - 7, -21), 72, 1, .9, t, fork, nod=-18, turn=-14, out=.75, sink=.05)
    ukon(sc, (x + 92, y + 6, -46), 54, 1, 0., t, fork + (.5, -5, 0), nod=-22, turn=26, roll=25, seed=2, ph=.2, out=.5, sink=.25)
    im = sc.draw(INK['dropshift'], edge=0 if dark else .36)
    if dark:                    # deep, as white words run over it; laid on thinly it turned grey
        im = dusk(im, DUSK['dropshift'] * 1.1)
        k = im[..., 3] == 255
        c = im[k, :3].astype(float)
        grey = c.mean(1, keepdims=True)
        im[k, :3] = np.clip((grey + (c - grey) * 1.3) * (.585, .55, .53), 0, 255)
    return im


def progress(o, age, t, dark):
    sc = Scene(68, 78)
    ukon(sc, (34, 36, -8), 29, o, age * 1.35, t, (47, -4, -24), turn=-8, out=-.1, sink=.45)
    im = sc.draw(INK['dropshift'], edge=0 if dark else .36, shade=.8)
    return dusk(im, DUSK['dropshift'] * 1.1) if dark else im


def packed(pair):
    both = np.stack([(p[..., 3].astype(np.uint32) << 24 | p[..., 0].astype(np.uint32) << 16 | p[..., 1].astype(np.uint32) << 8
                      | p[..., 2]) * (p[..., 3] > 0) for p in pair], -1)
    colours, at = np.unique(both.reshape(-1, 2), axis=0, return_inverse=True)
    if len(colours) > 256:
        raise SystemExit(f'{len(colours)} colours, and a byte holds 256')
    colours = colours.astype('<u4')
    return zlib.compress(struct.pack('<H', len(colours)) + colours[:, 0].tobytes() + colours[:, 1].tobytes()
                         + at.astype(np.uint8).tobytes(), 9)


def job(work):
    name, how = work
    return packed([globals()[name](*how, dark) for dark in (True, False)])


def write(file, size, fps, clips, frames, **more):
    places, at = {}, 0
    for name, count in clips:
        places[name] = [at, count]
        at += count
    head = json.dumps({'width': size[0], 'height': size[1], 'fps': fps, 'clips': places,
                       'margins': [0, 0, 0, 0], 'sizes': [len(f) for f in frames], **more}).encode()
    file.write_bytes(b'BLM1' + struct.pack('<I', len(head)) + head + b''.join(frames))
    print(file.name, len(frames), 'frames', round(file.stat().st_size / 1024), 'KB')


def petals():
    """The petals that fall in Hanami (its ui\\petals.py), in Ukon's colours."""
    import os
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'app'))
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from hanami.ui import petals as falling
    clips, frames, side = [], [], 0
    for ink, inks in PETALS.items():
        for shape in falling._SHAPES:
            clips.append((f'{shape}-{ink}', falling._TURNS * falling._LEANS))
            for turn in range(falling._TURNS):
                for lean in range(falling._LEANS):
                    image = falling._drawn(shape, turn, lean, 'petal', inks, .87).toImage().convertToFormat(QImage.Format_RGBA8888)
                    side = image.width()
                    art = np.frombuffer(image.constBits(), np.uint8).reshape(side, side, 4)
                    frames.append(packed([art, art]))
    del app
    return (side, side), clips, frames


def main():
    out = Path(sys.argv[1])
    with multiprocessing.Pool() as pool:
        write(out / 'ukon-menu.bloom', MENU, 10, [('loop', 60)],
              pool.map(job, [('menu', (i / 60,)) for i in range(60)], 2), middle=MIDDLE)
        changes.add(out / 'ukon-menu.bloom')        # it also lies behind the settings windows, by suitebloom.py
        steps = [(i / (OPENING - 1), 0., 0.) for i in range(OPENING)]
        steps += [(1., float(ease((i + 1) / AGEING)), 0.) for i in range(AGEING)]
        steps += [(1., 1., i / LOOP) for i in range(LOOP)]
        write(out / 'ukon-progress.bloom', (68, 78), 10, [('open', OPENING), ('age', AGEING), ('loop', LOOP)],
              pool.map(job, [('progress', s) for s in steps], 2))
    size, clips, frames = petals()
    write(out / 'ukon-petals.bloom', size, 30, clips, frames)


if __name__ == '__main__':
    main()
