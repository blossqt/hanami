r"""Notes in a .bloom file which squares of each frame differ from the frame before it, so that only those are
drawn and repainted. pack.py does it for a new file; for one made before:

    python build\blossoms\changes.py app\hanami\ui\blossom.bloom ...

In the head, as changes: how many pixels of the art a square is, and a bit a square for every frame, row by
row, zlib-packed in base64. Also moves, the box round them, where a file has none (Dropshift's, from
dropshift.py): from the left edge on, so that its dimming, smoothed from there, is as it was when each frame
was drawn whole. The pictures themselves are kept as they are.
"""
import base64, json, struct, sys, zlib
from pathlib import Path

TILE = 16                   # even, so that a square ends on whole pixels of a screen at 100%


def add(file) -> None:
    data = Path(file).read_bytes()
    size = struct.unpack_from('<I', data, 4)[0]
    head, packed = json.loads(data[8:8 + size]), data[8 + size:]
    width, height, frames, at = head['width'], head['height'], [], 0
    for length in head['sizes']:
        raw = zlib.decompress(packed[at:at + length])
        at += length
        count = struct.unpack_from('<H', raw)[0]
        dark, light = (raw[2 + 4 * count * i:2 + 4 * count * (i + 1)] for i in (0, 1))
        frames.append(([dark[4 * i:4 * i + 4] + light[4 * i:4 * i + 4] for i in range(count)], raw[2 + 8 * count:]))
    across, down = -(-width // TILE), -(-height // TILE)
    squares, moves = [b''] * len(frames), [(0, 0, 0, 0)] * len(frames)
    for first, count in head['clips'].values():
        for i in range(count):
            (was_in, was), (now_in, now) = frames[first + (i - 1) % count], frames[first + i]
            bits, right, rows = 0, 0, []
            for y in range(height):
                a, b = was[y * width:(y + 1) * width], now[y * width:(y + 1) * width]
                for x in range(width):
                    if was_in[a[x]] != now_in[b[x]]:
                        bits |= 1 << (y // TILE * across + x // TILE)
                        right = max(right, x + 1)
                        rows.append(y)
            if rows:
                moves[first + i] = 0, rows[0], right, rows[-1] + 1 - rows[0]
            squares[first + i] = bits.to_bytes((across * down + 7) // 8, 'little')
    head['changes'] = [TILE, base64.b64encode(zlib.compress(b''.join(squares), 9)).decode()]
    head.setdefault('moves', moves)
    head = json.dumps(head).encode()
    Path(file).write_bytes(b'BLM1' + struct.pack('<I', len(head)) + head + packed)


if __name__ == '__main__':
    for file in sys.argv[1:]:
        add(file)
