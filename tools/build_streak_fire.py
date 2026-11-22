"""Render the looping transparent flame atlas for the Battle Report HUD."""

from math import cos, sin, tau
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


FRAMES = 24
SIZE = (104, 112)
SCALE = 2
PORTRAIT = (22, 35, 82, 95)
OUTPUT = Path(__file__).resolve().parents[1] / 'hud-presets/battle-report/streak-fire.webp'


def scaled(points):
    return [(round(x * SCALE), round(y * SCALE)) for x, y in points]


def tongue(x, y, width, height, lean, phase):
    left, right = [], []
    for step in range(21):
        rise = step / 20
        centre = x + rise * lean + 3.2 * rise * sin(phase - rise * 5)
        half = width * (1 - rise) ** 0.78 * (0.83 + 0.17 * cos(phase - rise * 6))
        tip = y - rise * height
        left.append((centre - half, tip))
        right.append((centre + half, tip))
    return scaled(left + right[::-1])


def frame(phase):
    size = tuple(length * SCALE for length in SIZE)
    body = Image.new('RGBA', size)
    glow = Image.new('RGBA', size)
    ink = ImageDraw.Draw(body)
    halo = ImageDraw.Draw(glow)
    x0, y0, x1, y1 = PORTRAIT
    edge = [x0 * SCALE, y0 * SCALE, x1 * SCALE, y1 * SCALE]
    halo.rounded_rectangle([value + delta for value, delta in zip(edge, (-3, -3, 3, 3))],
                           radius=6, outline=(5, 221, 209, 195), width=5)
    ink.rectangle(edge, outline=(27, 170, 163, 226), width=2)

    # Adjacent tongues move out of phase. Side flames lean away from the face.
    roots = [(x, y0 + 1, 6, h, lean) for x, h, lean in (
        (23, 18, -6), (31, 23, -4), (42, 16, -3), (52, 25, 4),
        (64, 18, 5), (74, 22, 4), (82, 18, 6),
    )]
    for x, direction in ((x0 - 1, -1), (x1 + 1, 1)):
        roots.extend((x, y, 4.8, height, direction * 5) for y, height in (
            (52, 20), (66, 21), (81, 20), (93, 15),
        ))
    for index, (x, y, width, reach, lean) in enumerate(roots):
        wave = phase + index * 2.39
        height = reach * (0.77 + 0.23 * sin(wave) + 0.13 * sin(2 * wave + 2))
        x += 1.2 * sin(wave + 1)
        lean += 3 * cos(wave)
        shape = tongue(x, y, width, height, lean, wave)
        halo.polygon(shape, fill=(0, 219, 203, 172))
        ink.polygon(shape, fill=(10, 160, 154, 220))
        ink.polygon(tongue(x, y, width * .73, height * .87, lean, wave), fill=(33, 222, 207, 242))
        ink.polygon(tongue(x, y, width * .42, height * .63, lean * .82, wave), fill=(161, 255, 231, 250))

    for index, (x, y, direction) in enumerate(((26, 27, -1), (49, 28, 1), (70, 29, 1), (16, 58, -1), (88, 66, 1))):
        rise = (phase / tau + index * .41) % 1
        x += direction * 8 * rise
        y -= 19 * rise
        radius = 1.2 - .85 * rise
        alpha = round(220 * sin(rise * tau / 2) ** 2)
        ink.ellipse(scaled([(x - radius, y - radius), (x + radius, y + radius)]), fill=(124, 255, 226, alpha))

    result = Image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(2.2 * SCALE)), body)
    ImageDraw.Draw(result).rectangle(scaled([(x0 + 1, y0 + 1), (x1 - 1, y1 - 1)]), fill=(0, 0, 0, 0))
    return result.resize(SIZE, Image.Resampling.LANCZOS)


def main():
    # The extra copy of frame zero makes the last CSS step close the loop.
    atlas = Image.new('RGBA', (SIZE[0] * (FRAMES + 1), SIZE[1]))
    for index in range(FRAMES + 1):
        atlas.paste(frame(tau * (index % FRAMES) / FRAMES), (index * SIZE[0], 0))
    atlas.save(OUTPUT, lossless=True, method=6)


if __name__ == '__main__':
    main()
