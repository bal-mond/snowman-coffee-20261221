#!/usr/bin/env python3
"""One Image: a snowman patiently queuing for the hot coffee that could melt him.

Pure-stdlib rasterizer: draws at 2x and box-downsamples for anti-aliasing,
then writes a hand-rolled PNG (zlib + struct) to /output/entry.png.
"""
import math
import os
import struct
import zlib

W = H = 1024
SS = 2                      # supersample factor
SW, SH = W * SS, H * SS

# ---- palette -------------------------------------------------------------
INK    = (38, 44, 66)       # outlines / coal
WALL   = (255, 231, 199)    # warm cafe wall
WALL2  = (252, 214, 168)
FLOOR  = (146, 96, 62)
FLOOR2 = (124, 78, 48)
TEAL   = (22, 112, 112)     # counter front
TEALD  = (15, 82, 88)
WOOD   = (94, 58, 36)
CREAM  = (255, 250, 240)
SNOW   = (255, 255, 255)
SNOWSH = (205, 226, 244)    # snow shading
ICE    = (140, 199, 235)    # melt water
CARROT = (245, 124, 32)
RED    = (214, 48, 49)
REDD   = (168, 32, 40)
GOLD   = (250, 190, 60)
BROWN  = (101, 62, 34)
STEAM  = (255, 255, 255)
SKIN1  = (244, 194, 152)
SKIN2  = (166, 106, 70)
COAT1  = (70, 110, 190)
COAT2  = (128, 70, 160)
HAIR1  = (60, 40, 28)
HAIR2  = (30, 30, 36)


class Canvas:
    def __init__(self):
        self.px = bytearray(SW * SH * 3)

    def _span(self, y, x0, x1, col):
        if y < 0 or y >= SH:
            return
        x0 = max(0, x0); x1 = min(SW - 1, x1)
        if x1 < x0:
            return
        i = (y * SW + x0) * 3
        n = x1 - x0 + 1
        self.px[i:i + n * 3] = bytes(col) * n

    def rect(self, x, y, w, h, col):
        x0, y0 = int(x * SS), int(y * SS)
        x1, y1 = int((x + w) * SS) - 1, int((y + h) * SS) - 1
        for yy in range(y0, y1 + 1):
            self._span(yy, x0, x1, col)

    def ellipse(self, cx, cy, rx, ry, col):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        for yy in range(int(cy - ry), int(cy + ry) + 1):
            t = (yy - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self._span(yy, int(cx - dx), int(cx + dx), col)

    def circle(self, cx, cy, r, col):
        self.ellipse(cx, cy, r, r, col)

    def ring(self, cx, cy, r, wdt, col):
        """Outlined circle: filled disc of outline colour, smaller disc punched
        later by caller, or draw as two ellipses here with bg unknown -> use
        scanline annulus."""
        cx, cy, r, wdt = cx * SS, cy * SS, r * SS, wdt * SS
        ri = r - wdt
        for yy in range(int(cy - r), int(cy + r) + 1):
            t = (yy - cy) / r
            if abs(t) > 1:
                continue
            dxo = r * math.sqrt(1 - t * t)
            dy = yy - cy
            if abs(dy) < ri:
                dxi = math.sqrt(ri * ri - dy * dy)
                self._span(yy, int(cx - dxo), int(cx - dxi), col)
                self._span(yy, int(cx + dxi), int(cx + dxo), col)
            else:
                self._span(yy, int(cx - dxo), int(cx + dxo), col)

    def poly(self, pts, col):
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        for yy in range(int(min(ys)), int(max(ys)) + 1):
            xs = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= yy < y1) or (y1 <= yy < y0):
                    xs.append(x0 + (yy - y0) * (x1 - x0) / (y1 - y0))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(yy, int(xs[i]), int(xs[i + 1]), col)

    def line(self, x0, y0, x1, y1, wdt, col):
        # thick line as polygon + round caps
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1
        nx, ny = -dy / ln * wdt / 2, dx / ln * wdt / 2
        self.poly([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                   (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], col)
        self.circle(x0, y0, wdt / 2, col)
        self.circle(x1, y1, wdt / 2, col)

    def arc(self, cx, cy, r, a0, a1, wdt, col):
        steps = max(8, int(abs(a1 - a0) * r / 3))
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            p = (cx + r * math.cos(a), cy + r * math.sin(a))
            if prev:
                self.line(prev[0], prev[1], p[0], p[1], wdt, col)
            prev = p

    def rrect(self, x, y, w, h, r, col):
        self.rect(x + r, y, w - 2 * r, h, col)
        self.rect(x, y + r, w, h - 2 * r, col)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, col)


# 5x7 block font, only the letters we need
FONT = {
    'C': ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    'O': ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    'F': ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    'E': ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
}


def text(cv, s, x, y, cell, col):
    cx = x
    for ch in s:
        glyph = FONT[ch]
        for row, line in enumerate(glyph):
            for col_i, bit in enumerate(line):
                if bit == '1':
                    cv.rect(cx + col_i * cell, y + row * cell, cell, cell, col)
        cx += 6 * cell
    return cx - x


def steam(cv, x, y, scale=1.0, col=STEAM):
    """Two wavy steam curls rising from (x, y)."""
    for off, phase in ((-14, 0.0), (14, 1.6)):
        prev = None
        for i in range(25):
            t = i / 24
            px = x + off * scale + 8 * scale * math.sin(phase + t * 4.2)
            py = y - t * 72 * scale
            if prev:
                cv.line(prev[0], prev[1], px, py, 9 * scale, col)
            prev = (px, py)


def cup(cv, x, y, w, h, body=CREAM, band=RED):
    """Takeaway cup, top-left (x, y), w wide, h tall. Lid + sleeve band."""
    cv.poly([(x, y), (x + w, y), (x + w * 0.86, y + h), (x + w * 0.14, y + h)], INK)
    cv.poly([(x + 4, y + 4), (x + w - 4, y + 4),
             (x + w * 0.86 - 3, y + h - 4), (x + w * 0.14 + 3, y + h - 4)], body)
    cv.rect(x - 4, y - 12, w + 8, 14, INK)
    cv.rect(x - 1, y - 9, w + 2, 8, (210, 205, 195))
    # sleeve
    t0, t1 = 0.38, 0.72
    lx0 = x + w * 0.14 * t0 + 3; rx0 = x + w - w * 0.14 * t0 - 3
    lx1 = x + w * 0.14 * t1 + 3; rx1 = x + w - w * 0.14 * t1 - 3
    cv.poly([(lx0, y + h * t0), (rx0, y + h * t0),
             (rx1, y + h * t1), (lx1, y + h * t1)], band)
    cv.circle(x + w / 2, y + h * 0.55, w * 0.13, CREAM)


def person(cv, x, floor, hgt, coat, skin, hair, bun=False):
    """Simple queue figure facing right; x = centre, floor = feet y."""
    head_r = hgt * 0.11
    head_cy = floor - hgt + head_r
    # legs
    cv.rect(x - hgt * 0.10, floor - hgt * 0.34, hgt * 0.085, hgt * 0.34, INK)
    cv.rect(x + hgt * 0.03, floor - hgt * 0.34, hgt * 0.085, hgt * 0.34, INK)
    cv.ellipse(x - hgt * 0.045, floor - 4, hgt * 0.075, 9, INK)
    cv.ellipse(x + hgt * 0.10, floor - 4, hgt * 0.075, 9, INK)
    # coat body (trapezoid, leaning a touch toward the counter)
    top = head_cy + head_r * 0.75
    cv.poly([(x - hgt * 0.15, top), (x + hgt * 0.17, top),
             (x + hgt * 0.20, floor - hgt * 0.30),
             (x - hgt * 0.18, floor - hgt * 0.30)], INK)
    cv.poly([(x - hgt * 0.15 + 5, top + 5), (x + hgt * 0.17 - 5, top + 5),
             (x + hgt * 0.20 - 5, floor - hgt * 0.30 - 4),
             (x - hgt * 0.18 + 5, floor - hgt * 0.30 - 4)], coat)
    # arm reaching forward-down, holding a cup
    sh = (x + hgt * 0.10, top + hgt * 0.10)
    hand = (x + hgt * 0.30, top + hgt * 0.34)
    cv.line(sh[0], sh[1], hand[0], hand[1], hgt * 0.075, coat)
    cv.circle(hand[0], hand[1], hgt * 0.045, skin)
    # head, hair cap, bun, nose pointing right, eye
    cv.circle(x, head_cy, head_r + 4, INK)
    cv.circle(x, head_cy, head_r, skin)
    cv.arc(x - 2, head_cy - 2, head_r - 3, math.pi * 0.95, math.pi * 2.05,
           head_r * 0.55, hair)
    if bun:
        cv.circle(x - head_r * 0.95, head_cy - head_r * 0.55, head_r * 0.42, hair)
    cv.poly([(x + head_r * 0.85, head_cy + 2),
             (x + head_r * 1.25, head_cy + head_r * 0.22),
             (x + head_r * 0.85, head_cy + head_r * 0.38)], skin)
    cv.circle(x + head_r * 0.45, head_cy - head_r * 0.05, 4.5, INK)
    return hand


def snowman(cv, cx, floor):
    """Hero snowman at back of queue, facing right toward the counter."""
    # melt puddle + shadow
    cv.ellipse(cx + 6, floor + 6, 168, 30, (110, 70, 44))
    cv.ellipse(cx + 6, floor + 2, 150, 26, ICE)
    cv.ellipse(cx - 40, floor - 2, 70, 16, (175, 220, 248))
    # body: three snowballs with ink outline + soft blue shade crescent
    balls = [(cx, floor - 108, 118), (cx + 4, floor - 292, 92),
             (cx + 10, floor - 438, 74)]
    for bx, by, r in balls:
        cv.circle(bx, by, r + 6, INK)
        cv.circle(bx, by, r, SNOW)
        cv.arc(bx, by, r - 12, math.pi * 0.15, math.pi * 0.75, 16, SNOWSH)
    # coal buttons
    for by in (floor - 322, floor - 272, floor - 222):
        cv.circle(cx + 34, by, 9, INK)
    # stick arm (back/left) raised in a patient little wave-wait
    cv.line(cx - 78, floor - 320, cx - 168, floor - 398, 13, BROWN)
    cv.line(cx - 168, floor - 398, cx - 196, floor - 448, 9, BROWN)
    cv.line(cx - 168, floor - 398, cx - 138, floor - 452, 9, BROWN)
    # stick arm (front/right) stretched toward counter holding an empty cup,
    # kept low so it clears the next person's face
    cv.line(cx + 80, floor - 300, cx + 172, floor - 232, 13, BROWN)
    cv.line(cx + 172, floor - 232, cx + 200, floor - 262, 9, BROWN)
    cup(cv, cx + 160, floor - 296, 58, 74)
    # gold coins pinched under the cup: he has exact change ready
    cv.circle(cx + 168, floor - 206, 16, INK)
    cv.circle(cx + 168, floor - 206, 12, GOLD)
    cv.circle(cx + 194, floor - 196, 13, INK)
    cv.circle(cx + 194, floor - 196, 9, GOLD)
    # scarf: band round neck (low enough to leave the mouth visible)
    neck_y = floor - 362
    cv.poly([(cx - 66, neck_y - 16), (cx + 78, neck_y - 22),
             (cx + 82, neck_y + 22), (cx - 60, neck_y + 28)], INK)
    cv.poly([(cx - 62, neck_y - 12), (cx + 74, neck_y - 18),
             (cx + 78, neck_y + 18), (cx - 56, neck_y + 24)], RED)
    cv.poly([(cx - 58, neck_y + 16), (cx - 14, neck_y + 12),
             (cx - 20, neck_y + 138), (cx - 66, neck_y + 132)], INK)
    cv.poly([(cx - 54, neck_y + 18), (cx - 18, neck_y + 15),
             (cx - 24, neck_y + 130), (cx - 61, neck_y + 125)], RED)
    for i, sy in enumerate((neck_y + 52, neck_y + 86)):
        cv.poly([(cx - 57 + i * 2, sy), (cx - 20, sy - 3),
                 (cx - 21, sy + 12), (cx - 58 + i * 2, sy + 15)], GOLD)
    for fx in range(5):
        cv.line(cx - 60 + fx * 9, neck_y + 130, cx - 60 + fx * 9,
                neck_y + 150, 5, REDD)
    # face: head centre
    hx, hy = cx + 10, floor - 438
    # carrot nose pointing right, toward the coffee
    cv.poly([(hx + 34, hy - 6), (hx + 138, hy + 16), (hx + 34, hy + 26)], INK)
    cv.poly([(hx + 36, hy - 1), (hx + 128, hy + 16), (hx + 36, hy + 21)], CARROT)
    cv.line(hx + 66, hy + 2, hx + 70, hy + 16, 5, (205, 92, 20))
    cv.line(hx + 94, hy + 8, hx + 97, hy + 18, 5, (205, 92, 20))
    # coal eyes glancing right/up at the counter, white sparkle
    for ex, ey in ((hx + 8, hy - 26), (hx + 44, hy - 22)):
        cv.circle(ex, ey, 10, INK)
        cv.circle(ex + 4, ey - 4, 3.5, SNOW)
    # raised, worried-but-patient eyebrows
    cv.line(hx - 6, hy - 52, hx + 20, hy - 60, 8, INK)
    cv.line(hx + 32, hy - 58, hx + 58, hy - 50, 8, INK)
    # nervous wavy mouth (small, below carrot) + rosy cheek
    prev = None
    for i in range(21):
        t = i / 20
        px = hx + 2 + t * 52
        py = hy + 44 + 6 * math.sin(t * math.pi * 3)
        if prev:
            cv.line(prev[0], prev[1], px, py, 7, INK)
        prev = (px, py)
    cv.ellipse(hx - 34, hy + 30, 17, 11, (255, 170, 170))
    # melting drip sliding down his forehead + droplet about to fall
    cv.ellipse(hx - 42, hy - 52, 10, 20, ICE)
    cv.poly([(hx - 52, hy - 40), (hx - 32, hy - 40), (hx - 42, hy - 12)], ICE)
    cv.circle(hx - 42, hy + 2, 8, ICE)
    cv.ellipse(hx + 62, hy - 44, 7, 13, ICE)
    # a couple of snow sparkles on the body
    for sx, sy in ((cx - 56, floor - 150), (cx + 60, floor - 120),
                   (cx - 30, floor - 262)):
        cv.line(sx - 10, sy, sx + 10, sy, 5, SNOWSH)
        cv.line(sx, sy - 10, sx, sy + 10, 5, SNOWSH)


def draw():
    cv = Canvas()
    # wall with a warm horizontal band, floor with planks
    cv.rect(0, 0, W, 800, WALL)
    cv.rect(0, 0, W, 120, WALL2)
    cv.rect(0, 800, W, H - 800, FLOOR)
    for i in range(6):
        cv.rect(0, 812 + i * 38, W, 5, FLOOR2)
    cv.rect(0, 792, W, 10, WOOD)

    # hanging lamps
    for lx in (250, 560, 860):
        cv.line(lx, 0, lx, 84, 6, INK)
        cv.poly([(lx - 52, 140), (lx + 52, 140), (lx + 22, 82),
                 (lx - 22, 82)], TEALD)
        cv.circle(lx, 146, 17, GOLD)

    # wall clock: he has been waiting a while
    cv.circle(112, 216, 54, INK)
    cv.circle(112, 216, 46, CREAM)
    for a in range(12):
        ang = a * math.pi / 6
        cv.circle(112 + 37 * math.cos(ang), 216 + 37 * math.sin(ang), 3.5, INK)
    cv.line(112, 216, 112, 184, 7, INK)
    cv.line(112, 216, 138, 228, 7, RED)
    cv.circle(112, 216, 6, INK)

    # menu board with COFFEE sign over the counter
    cv.rrect(688, 150, 308, 176, 18, INK)
    cv.rrect(698, 160, 288, 156, 12, (44, 58, 64))
    text(cv, "COFFEE", 724, 184, 7, GOLD)
    # little menu lines + prices dots
    for i, lw in enumerate((150, 190, 120)):
        y = 254 + i * 24
        cv.rect(724, y, lw, 9, (220, 226, 220))
        cv.circle(950, y + 5, 7, GOLD)

    # counter (right): front, wood top, stripe, till + big steaming cup
    cv.rect(716, 560, 308, 330, INK)
    cv.rect(724, 568, 292, 314, TEAL)
    for i in range(4):
        cv.rect(748 + i * 68, 596, 34, 250, TEALD)
    cv.rect(696, 528, 328, 40, INK)
    cv.rect(702, 534, 316, 28, WOOD)
    # espresso machine silhouette behind counter
    cv.rrect(902, 404, 104, 126, 12, INK)
    cv.rrect(910, 412, 88, 110, 8, (120, 130, 140))
    cv.rect(928, 448, 52, 34, INK)
    cv.circle(954, 428, 9, RED)
    cv.circle(928, 428, 7, GOLD)
    # hero cup on the counter with big steam -- the prize
    steam(cv, 800, 436, 0.95)
    cup(cv, 762, 440, 76, 92)
    # pastry dome beside it
    cv.arc(880, 528, 44, math.pi, math.pi * 2, 7, (190, 220, 235))
    cv.ellipse(880, 522, 34, 18, (240, 180, 110))
    cv.circle(880, 478, 8, INK)

    # dashed queue path on the floor: footprints marching to the counter
    for i in range(7):
        fx = 420 + i * 44
        cv.ellipse(fx, 918 - (i % 2) * 16, 17, 8, (110, 70, 44))

    # queue: two humans ahead of the snowman, front one at the counter
    hand2 = person(cv, 618, 892, 392, COAT2, SKIN2, HAIR2, bun=True)
    cup(cv, hand2[0] - 18, hand2[1] - 52, 40, 52, band=TEAL)
    steam(cv, hand2[0] + 2, hand2[1] - 66, 0.45)
    hand1 = person(cv, 486, 902, 372, COAT1, SKIN1, HAIR1)
    # phone in front person's hand instead of a cup: still waiting
    cv.rrect(hand1[0] - 6, hand1[1] - 46, 30, 48, 6, INK)
    cv.rrect(hand1[0] - 2, hand1[1] - 42, 22, 36, 4, (170, 220, 250))

    # thought bubble above snowman: the hot cup he dreams of (+ heart)
    for bx, by, br in ((352, 300, 17), (392, 252, 26)):
        cv.circle(bx, by, br + 5, INK)
        cv.circle(bx, by, br, SNOW)
    cv.ellipse(486, 168, 104, 78, INK)
    cv.ellipse(486, 168, 97, 71, SNOW)
    steam(cv, 462, 168, 0.45, col=(170, 200, 225))
    cup(cv, 434, 172, 56, 62)
    # heart beside the dreamed cup
    hx, hy = 528, 176
    cv.circle(hx - 15, hy - 8, 17, RED)
    cv.circle(hx + 15, hy - 8, 17, RED)
    cv.poly([(hx - 30, hy), (hx + 30, hy), (hx, hy + 38)], RED)

    # the snowman himself, back of the line, biggest thing in frame
    snowman(cv, 232, 918)
    return cv


def downsample(cv):
    """2x box downsample -> RGB bytes at 1024x1024."""
    out = bytearray(W * H * 3)
    px = cv.px
    row = SW * 3
    for y in range(H):
        base0 = (2 * y) * row
        base1 = base0 + row
        ob = y * W * 3
        for x in range(W):
            i0 = base0 + x * 6
            i1 = base1 + x * 6
            o = ob + x * 3
            out[o] = (px[i0] + px[i0 + 3] + px[i1] + px[i1 + 3]) >> 2
            out[o + 1] = (px[i0 + 1] + px[i0 + 4] + px[i1 + 1] + px[i1 + 4]) >> 2
            out[o + 2] = (px[i0 + 2] + px[i0 + 5] + px[i1 + 2] + px[i1 + 5]) >> 2
    return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    rgb = downsample(draw())
    out = os.environ.get("OUTPUT_PATH", "/output/entry.png")
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        n = write_png(out, rgb)
    except OSError:
        out = os.path.join(os.getcwd(), "entry.png")
        n = write_png(out, rgb)
    print(f"wrote {out} {W}x{H} {n} bytes")


if __name__ == "__main__":
    main()
