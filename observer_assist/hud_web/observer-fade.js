// Opacity-only transitions for prepared broadcast surfaces. Never remove
// the outgoing DOM until its final transparent frame has been reached.
const states = new WeakMap();
export function fadeVisibility(node, visible, duration = 200) {
    if (!node) return;
    const ms = Number.isFinite(duration) ? Math.max(0, Math.min(1000, duration)) : 200;
    const previous = states.get(node);
    if (previous?.visible === visible && (ms || !previous.animation)) return;
    const from = node.hidden ? 0 : Number(getComputedStyle(node).opacity);
    previous?.animation?.cancel();
    const target = visible ? 1 : 0;
    const state = {visible, animation: null};
    states.set(node, state);
    node.style.opacity = String(target);
    if (visible) node.hidden = false;
    if (!ms || from === target || node.hidden || !Number.isFinite(from)) {
        node.hidden = !visible;
        return;
    }
    // Reverse from the current computed alpha instead of jumping back to
    // either endpoint. Distance-scaled duration also handles rapid hotkeys.
    const animation = node.animate([{opacity: from}, {opacity: target}], {
        duration: ms * Math.abs(target - from), easing: 'ease-out', fill: 'both',
    });
    state.animation = animation;
    animation.finished.then(() => {
        if (states.get(node) !== state) return;
        node.hidden = !visible;
        state.animation = null;
        animation.cancel();
    }, () => {});
}
