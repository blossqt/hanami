r"""Draws Dropshift's cherry blossoms, all Ukon, into the three .bloom files it shows (its ui\ukon.py):

    python build\blossoms\dropshift.py <Dropshift's app\dropshift\ui>       (needs numpy and PySide6)

ukon-menu.bloom is the flower in the drop menu, ukon-progress.bloom the one that opens with a job, and
ukon-petals.bloom the petals of a drop: a clip for each shape and colour, a frame for each turn and lean.
"""
import json, multiprocessing, struct, sys, zlib
from pathlib import Path
import numpy as np
from flowers import DUSK, INK, calyx, ease, hang, leaf, petal, rot, stamens, tube, wave
from petalwork import Scene

OPENING, AGEING, LOOP = 40, 10, 40
MENU, MIDDLE = (250, 240), (125, 88)        # the menu's drawing, and what of it lies in the menu's middle
PETALS = {'cream': {'petal': '#e9e3a8', 'back': '#c3b978', 'edge': '#8d8a50'},
          'pink': {'petal': '#eab0bd', 'back': '#c3b978', 'edge': '#8d8a50'}}


def ukon(size, at, L, o, age, t, stem, leaves=(), nod=-14, turn=-12, dark=True):
    """One flower. o: 0 a bud, 1 open; age: how pink its heart is; t: round its sway; stem: where its
    stalk starts, and what it bends toward."""
    sc = Scene(*size); w = wave(t); m = ease(o)
    R = rot(72 + (nod - 72) * ease(o * 1.3) + 3 * wave(t, 1, .2), turn * m + 4 * w, 4 * w)
    p = np.array([at[0] + L * .035 * w, at[1] + L * .30 * (1 - m) + L * .02 * wave(t, 2), 0.])
    if stem[1] < size[1]:       # and on down, for the tallest menu
        tube(sc, (stem[0] + 13, size[1] + 6, -L * .7), (stem[0], stem[1], -L * .7), L * .034, L * .03, 4,
             mid=(stem[0] + 9, stem[1] + 34, -L * .7))
    tube(sc, (stem[0], stem[1], -L * .7), hang(p, R, L * (.3 * m + .42 * (1 - m))), max(1, L * .03), max(.8, L * .026), 4,
         mid=(stem[2], stem[3], -L * .6))
    for ph, long, x, y, seed in leaves:
        leaf(sc, rot(12, 5 * wave(t, 1, ph / 360)), (x, y, -L * .7), ph + 3 * wave(t, 1, .2), long, 5, seed=seed, wide_=.19)
    calyx(sc, R, p, L * (.09 + .06 * (1 - m)), L * (.3 + .12 * (1 - m)), 4)
    for r, (n, long, lift, bend, z) in enumerate(((5, 1, 3, 6, 0), (5, .90, 18, 6, 3), (4, .70, 36, 8, 6), (2, .50, 54, 14, 8))):
        mine = float(ease(np.clip(o * 1.45 - .15 * r, 0, 1)))
        for i in range(n):
            petal(sc, R, p, 360 * i / n + r * 37, L * long * (.62 + .38 * mine), wide=.41,
                  lift=(lift + 3 * (i % 2)) * mine + 66 * (1 - mine), bend=bend * mine + 58 * (1 - mine),
                  cup=.42 + .45 * (1 - mine), notch=.07 * mine, nw=.07, ruffle=.02, z0=(z + (i % 2) * 1.2) * L / 72 * mine,
                  r0=2 * L / 72, ramp=0, seed=i + r * 5, vein=.13 if L > 40 else 0, dens=min(.55, L / 60),
                  tone=lambda s, u, r=r: .44 + .44 * np.minimum(s * 1.3, 1) - .02 * r,
                  blush=lambda s, u, r=r: np.clip(age * (1.25 + .12 * r - 1.55 * s ** .8), 0, 1))
    if o > .55:
        stamens(sc, R, p, 15 if L > 40 else 9, L * .30 * m, (5, 40), (1, 2), seed=1, z0=8 * L / 72, size=max(.7, 1.2 * L / 72))
    im = sc.draw(INK['dropshift'], edge=0 if dark else .36, shade=1 if L > 40 else .8)
    if dark:
        k = im[..., 3] == 255
        im[k, :3] = np.round(im[k, :3] * np.minimum(1, DUSK['dropshift'] * 1.1))
    return im


def menu(t, dark):
    im = ukon(MENU, (126, 84), 72, 1, .9, t, (98, 186, 86, 140), ((150, 62, 101, 146, 1), (40, 56, 100, 152, 2)),
              nod=30, turn=-34, dark=dark)
    if dark:                    # deep, as white words run over it; laid on thinly it turned grey
        k = im[..., 3] == 255
        c = im[k, :3].astype(float)
        grey = c.mean(1, keepdims=True)
        im[k, :3] = np.clip((grey + (c - grey) * 1.3) * (.585, .55, .53), 0, 255)
    return im


def progress(o, age, t, dark):
    return ukon((68, 78), (34, 35), 29, .12 + .88 * o, age * 1.35, t, (30, 78, 36, 58), turn=-6, dark=dark)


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
        steps = [(i / (OPENING - 1), 0., 0.) for i in range(OPENING)]
        steps += [(1., float(ease((i + 1) / AGEING)), 0.) for i in range(AGEING)]
        steps += [(1., 1., i / LOOP) for i in range(LOOP)]
        write(out / 'ukon-progress.bloom', (68, 78), 10, [('open', OPENING), ('age', AGEING), ('loop', LOOP)],
              pool.map(job, [('progress', s) for s in steps], 2))
    size, clips, frames = petals()
    write(out / 'ukon-petals.bloom', size, 30, clips, frames)


if __name__ == '__main__':
    main()
