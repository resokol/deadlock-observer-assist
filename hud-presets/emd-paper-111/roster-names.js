// The 12 nameplates share one fixed grid. Only the text inside a plate scales.
const canvas = document.createElement('canvas').getContext('2d');
const segmenter = Intl.Segmenter && new Intl.Segmenter(undefined, {granularity:'grapheme'});
const cache = new Map();
let applied = new WeakMap();

function splitName(text, measure, width) {
    if (measure(text) <= width * 1.32) return [text];
    const chars = segmenter ? Array.from(segmenter.segment(text), s => s.segment) : Array.from(text);
    let best = Infinity, lines;
    // Prefer a space over punctuation or a case change. Otherwise split a
    // continuous handle into balanced parts without orphaning its last letter.
    for (let i = 1; i < chars.length && chars.length <= 96; i++) {
        const a = chars.slice(0, i).join('').trimEnd();
        const b = chars.slice(i).join('').trimStart();
        const pair = chars[i-1] + chars[i];
        const word = /\s/u.test(pair);
        const soft = /[-._/]/u.test(chars[i-1]) || /\p{Ll}\p{Lu}/u.test(pair);
        const x = measure(a), y = measure(b), longest = Math.max(x,y);
        if (longest > width * (word ? 1.44 : 1.34)) continue;
        const cost = longest + Math.abs(x-y)*.16 + (word ? 0 : soft ? 19 : 55)
            + (Math.min(x,y) < width*.19 ? 25 : 0);
        if (cost < best) {
            best = cost;
            lines = [a,b];
        }
    }
    if (lines) return lines;
    // Keep an unreadably long handle out of the K/D/A row. Its title stays intact.
    let prefix = '';
    for (const char of chars.slice(0,96)) {
        if (measure(prefix + char + '…') > width * 1.10) break;
        prefix += char;
    }
    return [prefix.trimEnd() + '…'];
}

function measureName(text, style, base, width) {
    const setFont = size => { canvas.font = style.fontWeight + ' ' + size + 'px ' + style.fontFamily; };
    const measure = value => canvas.measureText(value).width;
    // Large user-selected sizes are an upper bound. Fit both lines in 36 px.
    const normal = Math.min(16, base);
    setFont(normal);
    const lines = splitName(text, measure, width);
    const maxWidth = () => Math.max(1, ...lines.map(measure));
    const size = Math.min(base, lines.length === 2 ? 17 : base,
        Math.max(14, Math.floor(normal * width * 4 / maxWidth()) / 4));
    setFont(size);
    return {text:lines.join('\n'), size, scale:Math.min(1, width / maxWidth())};
}

export function fitPaperNames() {
    const labels = document.querySelectorAll('.roster .name');
    if (!canvas || !labels.length) return;
    const style = getComputedStyle(labels[0]);
    const width = labels[0].clientWidth - 5;
    if (width <= 0) return;
    const requested = parseFloat(style.fontSize);
    for (const label of labels) {
        const raw = label.title || label.textContent;
        const base = Math.max(8, Math.min(24, requested * (Number(label.dataset.nicknameScale) || 100) / 100));
        const key = JSON.stringify([raw, width, base]);
        if (applied.get(label) === key) continue;
        if (!cache.has(key)) {
            if (cache.size >= 256) cache.delete(cache.keys().next().value);
            cache.set(key, measureName(raw.trim().replace(/\s+/gu,' ') || '—', style, base, width));
        }
        const result = cache.get(key);
        const copy = document.createElement('span');
        copy.textContent = result.text;
        copy.style.fontSize = result.size + 'px';
        copy.style.transform = 'scaleX(' + result.scale + ')';
        label.title = raw;
        label.replaceChildren(copy);
        applied.set(label, key);
    }
}

document.fonts.addEventListener('loadingdone', () => {
    applied = new WeakMap();
    cache.clear();
    fitPaperNames();
});
