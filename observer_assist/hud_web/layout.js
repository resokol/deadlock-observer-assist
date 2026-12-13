// Layout belongs to the outer HUD renderer, independent of the match feed.
// Only these trusted selectors can be styled. IDs and numbers are persisted.
(() => {
    'use strict';
    const targets = new Map();
    function add(id, selector, ru, en, primary = false) {
        targets.set(id, {selector, ru, en, primary});
    }
    add('score', '.match-seal', 'Табло матча', 'Scoreboard', true);
    add('clock', '#clock', 'Время матча', 'Clock');
    add('kills', '.match-kills', 'Счёт матча', 'Kills');
    add('lead', '#paper-economy-lead, .hud-economy-lead', 'Преимущество по душам', 'Soul lead');
    add('prediction', '.hud-outlook', 'Прогноз победы', 'Win prediction', true);
    add('towers', '.hud-structures', 'Индикатор башен', 'Structures', true);
    add('series', '#series', 'Серия', 'Series');
    for (const [side, ru, en] of [['left','Слева','Left'], ['right','Справа','Right']]) {
        const part = (key, selector, label, title, main) =>
            add(side + '-' + key, selector, ru + ' · ' + label, en + ' · ' + title, main);
        part('team', '.team.' + side, 'Команда', 'Team', true);
        part('logo', '.team.' + side + ' .team-logo', 'Логотип', 'Logo');
        part('name', '#' + side + '-name', 'Название команды', 'Team name');
        part('charges', '#' + side + '-rejuvenator', 'Заряды Rejuvenator', 'Rejuvenator charges');
        part('series', '.team.' + side + ' .team-series', 'Серия BO', 'Series score');
        part('worth', '#' + side + '-worth', 'Души команды', 'Team souls');
        part('kills', '#' + side + '-kills', 'Убийства команды', 'Team kills');
        const roster = '#' + side + '-roster';
        part('roster', roster, 'Состав', 'Roster', true);
        for (let i = 1; i <= 6; i++)
            part('card-' + i, roster + ' > li:nth-child(' + i + ')', 'Игрок ' + i, 'Player ' + i);
        for (const [key, cls, label, title] of [
            ['portrait','roster-portrait','Портреты','Portraits'], ['names','name','Ники','Names'],
            ['hp','roster-hp','Здоровье','Health'], ['kda','record','K/D/A','K/D/A'],
            ['souls','roster-facts','Души игроков','Souls'], ['ult','roster-ultimate','Ульты','Ultimates'],
            ['rejuv','hud-rejuvenator','Rejuvenator','Rejuvenator'], ['respawn','roster-respawn','Возрождение','Respawn']
        ]) part(key, roster + ' .' + cls, label, title);
    }
    add('player','#player-details, #player.player','Карточка героя','Player panel',true);
    add('identity','.player-line','Плашка героя','Nameplate',true);
    add('portrait','#player-portrait','Портрет героя','Portrait');
    add('nickname','#player-name','Ник игрока','Player name');
    add('hero','#hero-name','Имя героя','Hero name');
    add('level','#player-level','Уровень героя','Level');
    add('souls','.soul-counters','Души игрока','Player souls',true);
    add('invest','.hud-investment','Инвестиции','Investments',true);
    add('items','#items','Инвентарь','Inventory',true);
    add('vitals','.vitals-dock','HP и выносливость','Vitals',true);
    add('health','#health','Полоса HP','Health bar');
    add('regen','.hp-regen, #health-bar:not(:has(.arc-readout)) #regen','Регенерация HP','Regeneration');
    add('stamina','#stamina','Выносливость','Stamina',true);
    add('effects','#health-effects','Эффекты','Effects',true);
    add('shields','#shield-status','Щиты','Shields');
    add('stealth','#player-stealth','Невидимость','Invisibility');
    add('buffs','#player-buffs','Усиления','Buffs');
    add('urn','#urn-status','Урна','Urn');
    add('ammo','#ammo','Боезапас','Ammo',true);
    add('skills','#abilities','Способности','Abilities',true);
    add('ranks','#ability-slots .upgrade-pips','Уровни способностей','Ability ranks');
    add('active','#active-items','Активные предметы','Active items');
    for (let i = 1; i <= 4; i++) {
        add('skill-' + i, '#ability-slots > li:nth-child(' + i + ')','Способность ' + i,'Ability ' + i);
        add('active-' + i, '#active-item-slots > li:nth-child(' + i + ')','Активный предмет ' + i,'Active item ' + i,true);
    }
    add('tournament','.paper-tournament','Название турнира','Tournament name',true);
    add('map','.paper-map','Миникарта в окне захвата','Capture minimap',true);
    add('feed','#event-feed','Лента событий','Event feed',true);
    add('claims','#event-feed .hud-claims','Подбор Rejuvenator','Rejuvenator claims');
    add('purchase','#purchase','Покупка','Purchase',true);
    add('history','#purchase-history','История покупок','Purchase history',true);
    add('fields','#field-plates','Настраиваемые плашки','Custom fields',true);
    add('spawn','.hud-spawn-notice','Появление рифта и Mid Boss','Rift and Mid Boss spawn',true);
    add('objectives','#objectives','Цели карты','Objectives',true);
    add('objective-hp','.hud-objective-meters','Здоровье объектов','Objective HP',true);
    add('boss','#boss-timer','Таймер Mid Boss','Mid Boss timer');
    add('boss-result','#boss-result','Результат Mid Boss','Mid Boss result');
    add('boss-notice','.hud-midboss-floating','События Mid Boss','Mid Boss notices',true);
    add('rift','#rift-status','Таймер рифта','Rift timer');
    add('rift-notice','#rift-warning, .hud-rift-floating','Оповещение о рифте','Rift notice',true);

    const query = new URLSearchParams(location.search);
    const editor = ['preview','fit','layoutEditor'].every(k => query.get(k) === '1');
    const map = document.getElementById('editor-minimap');
    let frame, sheet, signature, draft, selected, drag, enabled = false, change = null;

    // CSS rules also cover future purchases, kills and replaced roster nodes.
    // Individual transforms preserve the package's own transform/animations.
    function draw(layout) {
        const doc = frame?.contentDocument;
        if (!doc?.head) return;
        const paper = !!doc.querySelector('#hud.emd-paper');
        const next = JSON.stringify([paper, layout, enabled && selected]);
        if (sheet?.ownerDocument === doc && next === signature) return;
        if (!sheet || sheet.ownerDocument !== doc) {
            sheet = doc.createElement('style');
            doc.head.append(sheet);
        }
        let css = '';
        for (const [id, pos] of Object.entries(layout)) {
            const target = targets.get(id);
            if (!target || !Array.isArray(pos) || pos.length !== 3 || !pos.every(Number.isInteger)) continue;
            const [x,y,size] = pos;
            const unit = paper;
            const dx = unit ? x * 2048 / 1920 + 'px' : x / 19.2 + 'vw';
            const dy = unit ? y * 1152 / 1080 + 'px' : y / 10.8 + 'vh';
            css += target.selector + '{translate:' + dx + ' ' + dy + ' !important;' +
                (size !== 100 ? 'scale:' + size / 100 + ' !important;' : '') + '}\n';
            if (id.endsWith('-team') && paper)
                css += '.emd-paper .scoreboard::' + (id === 'left-team' ? 'before' : 'after') +
                    '{translate:' + dx + ' ' + dy + ';scale:' + size / 100 + ';}\n';
        }
        if (enabled && targets.has(selected))
            css += targets.get(selected).selector + '{outline:3px dashed #ffbb55 !important;outline-offset:3px;}';
        sheet.textContent = css;
        signature = next;
        if (editor) {
            frame.style.pointerEvents = enabled ? 'none' : '';
            document.body.style.cursor = enabled ? 'move' : '';
            if (map) {
                const [x,y,size] = layout.map || [0,0,100];
                const fit = frame.getBoundingClientRect().width / 1920;
                map.style.translate = x * fit + 'px ' + y * fit + 'px';
                map.style.scale = String(size / 100);
                map.style.outline = enabled && selected === 'map' ? '2px dashed #ffbb55' : '';
            }
        }
    }

    window.dhmLayout = {apply(candidate, saved) {
        if (!editor && !saved && !sheet) return;
        frame = candidate;
        draw(draft ?? saved ?? {});
    }};
    if (!editor) return;

    const defaults = [0,0,100];
    function write(key, pos) {
        if (!targets.has(key)) return;
        selected = key;
        if (pos.every((v,i) => v === defaults[i])) delete draft[key];
        else draft[key] = pos;
        draw(draft);
    }
    Object.assign(window.dhmLayout, {
        init(layout, english, paper, basic) {
            draft = layout;
            draw(draft);
            const onlyPaper = ['map','tournament','lead','ranks'];
            const basicKeys = ['score','clock','series','player','identity','portrait','nickname','hero','health',
                'effects','stamina','shields','buffs','urn','ammo','skills','active','items','feed','purchase','history'];
            return [...targets].filter(([key]) => (paper || !onlyPaper.includes(key)) &&
                (!basic || basicKeys.includes(key) || /^(left|right|skill|active)-/.test(key)))
                .map(([id,t]) => [id, english ? t.en : t.ru]);
        },
        edit(on, key) { enabled = on; selected = key; finishDrag(); draw(draft); },
        write,
        reset() { finishDrag(); draft = {}; change = null; draw(draft); },
        read() { const result = change; change = null; return result; },
        values() { return draft; }
    });
    addEventListener('resize', () => { finishDrag(); signature = null; if (draft) draw(draft); });

    // Work in preview pixels. The selected node can be inside independently
    // scaled parents, so only convert back to layout units at the last step.
    const guides = document.createElement('div');
    guides.id = 'layout-guides';
    guides.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;overflow:hidden';
    document.body.append(guides);
    function finishDrag() {
        drag = null;
        guides.replaceChildren();
    }
    function references(found) {
        const view = frame.getBoundingClientRect(), fit = view.width / 1920;
        function box(node) {
            const r = node.getBoundingClientRect();
            const axis = (start,end,origin) => node === map ? [start,end] : [origin+start*fit,origin+end*fit];
            return [axis(r.left,r.right,view.left),axis(r.top,r.bottom,view.top)];
        }
        const others = new Set();
        for (const [key, t] of targets) {
            if (key === found.key || (found.main && !t.primary)) continue;
            const nodes = key === 'map' && map ? [map] : frame.contentDocument.querySelectorAll(t.selector);
            for (const node of nodes) {
                if (found.node.contains(node) || node.contains(found.node) || node.hidden) continue;
                if (!node.getClientRects().length || node.ownerDocument.defaultView.getComputedStyle(node).visibility === 'hidden') continue;
                others.add(node);
            }
        }
        const peers = [...others].map(box).filter(r=>r.every(([a,b])=>b-a>=2));
        return {peers, origin:box(found.node), bounds:[[view.left,view.right],[view.top,view.bottom]]};
    }

    function snapAxis(moving, peers, bounds, axis) {
        const [start,end] = moving[axis], [low,high] = moving[1-axis];
        const size = end-start, middle = (low+high)/2;
        let best;
        function offer(delta, lines, gap=false) {
            if (Math.abs(delta)>5 || best && Math.abs(delta)>=Math.abs(best.delta)) return;
            best = {delta,lines,gap};
        }
        // Repeat adjacent gaps, or centre the moving box between neighbours.
        // Use the nearest non-overlapping neighbours in the same row/column.
        const row = peers.filter(r=>r[1-axis][0]<high && r[1-axis][1]>low).map(r=>r[axis]);
        const before = row.filter(r=>r[1]<=start+5).sort((a,b)=>b[1]-a[1]);
        const after = row.filter(r=>r[0]>=end-5).sort((a,b)=>a[0]-b[0]);
        const left=before[0], right=after[0];
        const prev=before.find(r=>left[0]>r[1]), next=after.find(r=>right[1]<r[0]);
        if (left && right && right[0]-left[1]>size) {
            const gap=(right[0]-left[1]-size)/2;
            offer(left[1]+gap-start, [[left[1],left[1]+gap,middle],[right[0]-gap,right[0],middle]], true);
        }
        if (prev && left) {
            const gap=left[0]-prev[1];
            if (!right || left[1]+gap+size<=right[0])
                offer(left[1]+gap-start, [[prev[1],left[0],middle],[left[1],left[1]+gap,middle]], true);
        }
        if (next && right) {
            const gap=next[0]-right[1];
            if (!left || right[0]-gap-size>=left[1])
                offer(right[0]-gap-end, [[right[1],next[0],middle],[right[0]-gap,right[0],middle]], true);
        }
        for (const other of [bounds,...peers]) {
            const [a,b]=other[axis], [c,d]=other[1-axis];
            for (const [from,to] of [[start,a],[(start+end)/2,(a+b)/2],[end,b]])
                offer(to-from, [[Math.min(c,low),Math.max(d,high),to]]);
        }
        return best;
    }
    function drawGuide(axis, snap) {
        if (!snap) return;
        for (const [a,b,at] of snap.lines) {
            const line = document.createElement('i');
            const horizontal = snap.gap ? axis===0 : axis===1;
            const color = snap.gap ? '#ffbd57' : '#53e6dc';
            const edge = snap.gap ? '2px solid '+color : 'none';
            line.style.cssText = 'position:absolute;box-sizing:border-box;background:'+color+';';
            const len = (b-a)+'px', pos = (at-(snap.gap?4:0))+'px', width=snap.gap?'9px':'1px';
            Object.assign(line.style, horizontal ?
                {left:a+'px',top:pos,width:len,height:width,borderInline:edge} :
                {left:pos,top:a+'px',width,height:len,borderBlock:edge});
            if (snap.gap) line.style.background = 'linear-gradient('+(horizontal?'0deg':'90deg')+',transparent 4px,'+color+' 4px 5px,transparent 5px)';
            guides.append(line);
        }
    }

    function hit(e) {
        const viewport = frame.getBoundingClientRect();
        const ratio = viewport.width / 1920;
        const x = (e.clientX - viewport.left) / ratio, y = (e.clientY - viewport.top) / ratio;
        const hits = [];
        for (const [key, t] of targets) {
            if (key === 'map' && map && !map.hidden) {
                const r = map.getBoundingClientRect();
                if (r.left <= e.clientX && e.clientX <= r.right && r.top <= e.clientY && e.clientY <= r.bottom)
                    return {key, ratio, node:map, main:true};
            }
            for (const node of frame.contentDocument.querySelectorAll(t.selector)) {
                const r = node.getBoundingClientRect();
                if (!r.width || !r.height || x < r.left || x > r.right || y < r.top || y > r.bottom) continue;
                let scale = ratio;
                for (let p = node.parentElement; p; p = p.parentElement)
                    scale *= parseFloat(frame.contentWindow.getComputedStyle(p).scale) || 1;
                hits.push({key, node, ratio:scale, area:r.width*r.height, main:t.primary});
            }
        }
        hits.sort((a,b) => a.area - b.area);
        if (e.altKey) return hits[0];
        return hits.find(h => h.key === selected) || hits.find(h => h.main) || hits[0];
    }
    addEventListener('pointerdown', e => {
        if (!enabled || !frame || !draft || e.button !== 0) return;
        const found = hit(e);
        if (!found) return;
        e.preventDefault();
        document.documentElement.setPointerCapture(e.pointerId);
        selected = found.key;
        const pos = draft[selected] ?? defaults;
        drag = {...found, ...references(found), x:e.clientX, y:e.clientY, pos};
        change = [selected, pos];
        draw(draft);
    });
    addEventListener('pointermove', e => {
        if (!drag) return;
        const shift = (old, delta, max) => Math.max(-max, Math.min(max, old + Math.round(delta / drag.ratio)));
        guides.replaceChildren();
        const deltas = [e.clientX-drag.x, e.clientY-drag.y];
        const moving = drag.origin.map((pair,i)=>pair.map(n=>n+deltas[i]));
        const pos = deltas.map((delta,axis)=>{
            const snap = e.shiftKey ? null : snapAxis(moving,drag.peers,drag.bounds,axis);
            drawGuide(axis,snap);
            return shift(drag.pos[axis],delta+(snap?.delta ?? 0),axis===0?3840:2160);
        });
        pos.push(drag.pos[2]);
        write(drag.key, pos);
        change = [drag.key, pos];
    });
    for (const event of ['lostpointercapture','pointercancel','pointerup','blur']) addEventListener(event, finishDrag);
})();
