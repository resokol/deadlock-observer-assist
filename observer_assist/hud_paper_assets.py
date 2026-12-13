"""Build the English objective and investment renderer used by EMD.ONE Paper."""

from pathlib import Path


def paper_match_extras():
    def replace_once(source, old, new):
        if source.count(old) != 1:
            raise ValueError(f'Unexpected match-extras.js near {old!r}')
        return source.replace(old, new)

    extras = Path(__file__).with_name('hud_web').joinpath('match-extras.js').read_text(encoding='utf-8')
    extras = replace_once(extras, "const english = () => /^en(?:-|$)/i.test(document.documentElement.lang);",
                          "const english = () => true;")
    extras = replace_once(extras, "    seal.append(objectiveMeter);",
                          "    (seal.querySelector('.paper-objectives') || seal).prepend(objectiveMeter);")
    # The stock fallback is a share of the build cost. Only the native meter
    # measures progress toward a complete ring.
    extras = replace_once(extras, "        const fill = element('i');\n", '')
    extras = replace_once(extras, """        fill.style.height = (percent ?? (partial ? Math.round(100 * minimum / lowerTotal) : 0)) + '%';
        track.append(fill);""", """        const progress = native[index];
        if (progress === 10000) cell.setAttribute('data-complete', '');
        if (progress !== null) track.style.setProperty('--progress', progress / 100 + '%');""")
    extras = extras.replace("Math.round(percent)+'%'", "percent+'%'")
    return extras.encode()
