"""Reproduce the approved continuous cyan flame ring with flowing tips.

The portrait opening, inner edge and gradients remain fixed. Only the outer
quadratic control points move, periodically and continuously, in 64 frames.
"""
from math import sin, tau
from pathlib import Path
import re

OUTER = ('M7 98 Q3 93 4 83 Q1 76 2 69 Q6 74 6 60 Q1 49 3 41 Q7 48 7 34 Q3 22 8 12 '
         'Q10 23 14 14 Q19 5 18 1 Q26 13 29 10 Q36 6 35 1 Q43 12 48 8 Q52 1 57 0 '
         'Q54 9 62 10 Q70 6 68 1 Q77 13 82 9 Q88 6 90 1 Q86 15 95 17 Q99 25 96 35 '
         'Q94 47 99 41 Q99 53 95 61 Q93 72 99 68 Q100 79 96 85 Q100 91 94 98 '
         'Q85 100 75 97 Q62 99 51 97 Q41 100 30 97 Q15 100 7 98 Z')
HOLE = ' M14 21 H86 V89 H14 Z'
BASE = 'M10 14 H90 V94 H10 Z'
CORE = ('M12 20Q20 17 29 20 Q39 17 49 20 Q60 17 69 20 Q81 17 88 20V91'
        'Q79 94 69 91 Q59 94 49 91 Q39 94 29 91 Q20 94 12 91Z')
HIGHLIGHTS = 'M11 17Q10 12 18 6Q15 13 20 14L24 16ZM45 15Q52 10 56 5Q52 12 62 15ZM79 15Q85 11 90 7Q87 15 94 18Z'
FRAMES = 64
DEFS = ('<defs><linearGradient id="flame" x1="0" y1="1" x2="0" y2="0" gradientUnits="objectBoundingBox">'
        '<stop stop-color="#027969"/><stop offset=".45" stop-color="#17bfa7"/>'
        '<stop offset=".8" stop-color="#78ffce"/><stop offset="1" stop-color="#e5ffe2"/></linearGradient>'
        '<linearGradient id="core" x1="0" y1="1" x2="1" y2="0"><stop stop-color="#66ffd3"/>'
        '<stop offset="1" stop-color="#69e5c5"/></linearGradient></defs>')


def outline(frame):
    phase = tau * frame / FRAMES
    def offset(point):
        x, y = map(int, point.groups())
        if frame == 0:
            return point.group()
        # Different travelling phases on each side. The opening stays fixed.
        def wave(t):
            return sin(phase + t) - sin(t)
        if y <= 18:
            y = max(0, min(18, y + 3.0 * wave(x * .18)))
        if x <= 8:
            x = max(0, min(9, x + 1.6 * wave(y * .24)))
        elif x >= 92:
            x = max(91, min(100, x + 1.6 * wave(y * .21 + 1)))
        if y >= 97:
            y = max(95, min(100, y + 1.2 * wave(x * .19 + 2)))
        return f'{x:.1f} {y:.1f}'
    return re.sub(r'(\d+) (\d+)', offset, OUTER)


def generate():
    groups = []
    for i in range(FRAMES):
        groups.append(f'<g transform="translate({100*i} 0)"><path fill="url(#flame)" fill-rule="evenodd" '
                      f'd="{outline(i)}{HOLE}"/><path fill="url(#flame)" fill-rule="evenodd" d="{BASE}{HOLE}"/><path fill="none" stroke="url(#core)" stroke-width="1.3" '
                      f'stroke-linejoin="round" d="{CORE}"/><path fill="#e2ffe6" opacity=".72" d="{HIGHLIGHTS}"/></g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{FRAMES*100}" height="100" '
            f'viewBox="0 0 {FRAMES*100} 100">\n{DEFS}\n' + '\n'.join(groups) + '\n</svg>\n')


if __name__ == '__main__':
    target = Path(__file__).resolve().parents[1] / 'observer_assist/hud_web/streak-ring.svg'
    target.write_text(generate(), encoding='utf-8')
