const brass = '#a48f6d';
const paleBrass = '#c1ae8d';
const darkBrass = '#665c49';

function drawTexture(width, height, paint) {
    const canvas = document.createElement('canvas');
    canvas.width = width * 2;
    canvas.height = height * 2;
    const context = canvas.getContext('2d');
    context.scale(2, 2);
    context.lineJoin = 'round';
    paint(context);
    return `url("${canvas.toDataURL()}")`;
}

function polygon(context, points, {fill, stroke, weight = 1, close = true} = {}) {
    context.beginPath();
    points.forEach(([x, y], i) => i ? context.lineTo(x, y) : context.moveTo(x, y));
    if (close) context.closePath();
    if (fill) {
        context.fillStyle = fill;
        context.fill();
    }
    if (stroke) {
        context.lineWidth = weight;
        context.strokeStyle = stroke;
        context.stroke();
    }
}

function scaleToInset(points, width, height, x, y = x) {
    return points.map(([left, top]) => [
        x + left * (width - 2 * x) / width,
        y + top * (height - 2 * y) / height,
    ]);
}

function steppedPlate(width, height, step = 9) {
    return [
        [1, step], [step, step], [step, step / 2], [step * 1.65, step / 2], [step * 1.65, 1],
        [width - step * 1.65, 1], [width - step * 1.65, step / 2], [width - step, step / 2],
        [width - step, step], [width - 1, step], [width - 1, height - step],
        [width - step, height - step], [width - step, height - step / 2],
        [width - step * 1.65, height - step / 2], [width - step * 1.65, height - 1],
        [step * 1.65, height - 1], [step * 1.65, height - step / 2],
        [step, height - step / 2], [step, height - step], [1, height - step],
    ];
}

function rosterFrame(height, observed) {
    const width = 80;
    return drawTexture(width, height, context => {
        const points = steppedPlate(width, height);
        polygon(context, points, {fill: '#152525', stroke: observed ? '#ffb754' : '#a1977b', weight: 1.5});
        polygon(context, scaleToInset(points, width, height, 4), {stroke: observed ? '#f49745' : '#696b5d'});
        polygon(context, scaleToInset(points, width, height, 7, 7.5), {stroke: observed ? '#af6f39' : '#4a584f'});
    });
}

function matchFrame() {
    const width = 356, height = 121;
    return drawTexture(width,height, context => {
        const points = [[1,29],[6,29],[6,21],[14,21],[23,14],[63,14],[70,8],[119,8],[127,1],
            [229,1],[237,8],[286,8],[293,14],[333,14],[342,21],[350,21],[350,29],[355,29],
            [355,99],[350,99],[350,108],[340,108],[331,114],[291,114],[284,120],[72,120],
            [65,114],[25,114],[16,108],[6,108],[6,99],[1,99]];
        polygon(context, points, {fill: '#142527', stroke: brass, weight: 1.5});
        polygon(context, scaleToInset(points, width, height, 5), {stroke: '#776c56', weight: 1.3});
        polygon(context, scaleToInset(points, width, height, 10, 9), {stroke: '#aaa088'});
        polygon(context, [[124,69],[124,58],[112,45],[116,40],[116,27],[130,13],[226,13],
            [240,27],[240,40],[244,45],[232,58],[232,69]], {fill:'#19292a',stroke: '#a39679',weight:1.2});
        polygon(context, [[127,67],[127,56],[118,45],[120,41],[120,27],[132,16],[224,16],
            [236,27],[236,41],[238,45],[229,56],[229,67]], {stroke:'#625e4f',close:false});
        polygon(context, [[10,70],[346,70]], {stroke:'#94876a',close:false});
        polygon(context, [[11,105],[345,105]], {stroke:'#554e3e',close:false});
    });
}

function roundFrame(size, isMap) {
    return drawTexture(size, size, context => {
        const center = size / 2;
        for (const [inset, stroke, weight] of [
            [6, '#526862', 2], [11, brass, 1.5], [16, darkBrass, 1], [20, '#a9987a', 1.3],
        ]) {
            context.beginPath();
            context.arc(center, center, center - inset, 0, Math.PI * 2);
            context.strokeStyle = stroke;
            context.lineWidth = weight;
            context.stroke();
        }
        for (let i = 0; i < 4; i++) {
            const angle = i * Math.PI / 2;
            context.save();
            context.translate(center, center);
            context.rotate(angle);
            const reach = center - 10;
            const size = isMap ? 10 : 6;
            polygon(context, [[reach-size,0],[reach,-size],[reach+size,0],[reach,size]],
                {fill:'#1b3030',stroke:paleBrass, weight:1.3});
            polygon(context, [[reach-4,0],[reach,-4],[reach+4,0],[reach,4]],
                {fill: isMap && i === 3 ? '#a486ec' : '#a1885e'});
            context.restore();
        }
        for (let i = 0; i < 4; i++) {
            const angle = Math.PI / 4 + i * Math.PI / 2;
            context.save();
            context.translate(center, center);
            context.rotate(angle);
            const reach = center - 17;
            polygon(context, [[reach-5,-4],[reach+3,-4],[reach+3,4],[reach-5,4]], {stroke:brass});
            context.restore();
        }
        if (!isMap) {
            for (const radius of [35, 44]) {
                polygon(context, [[center,center-radius],[center+radius,center],
                    [center,center+radius],[center-radius,center]], {stroke:'#7b7f69'});
            }
        }
    });
}

function slotFrame() {
    return drawTexture(72, 72, context => {
        context.strokeStyle = '#6a8180';
        context.lineWidth = 1;
        context.strokeRect(1, 1, 70, 70);
        context.strokeStyle = '#4d6361';
        context.strokeRect(5, 5, 62, 62);
        for (const [x,y,rotation] of [[0,0,0],[72,0,90],[72,72,180],[0,72,270]]) {
            context.save();
            context.translate(x,y);
            context.rotate(rotation * Math.PI / 180);
            polygon(context, [[3,15],[9,15],[15,9],[15,3]], {stroke:'#617673',close:false});
            polygon(context, [[3,12],[8,12],[12,8],[12,3]], {stroke:'#475e5d',close:false});
            context.restore();
        }
    });
}

function abilityFrame() {
    return drawTexture(100, 100, context => {
        for (const [radius, stroke] of [[47,'#afa991'], [44,'#4e625c'], [41,'#8a8a73']]) {
            context.beginPath();
            context.arc(50,50,radius,0,Math.PI*2);
            context.strokeStyle = stroke;
            context.lineWidth = 1;
            context.stroke();
        }
        for (let i = 0; i < 8; i++) {
            context.save();
            context.translate(50,50);
            context.rotate(Math.PI*i/4);
            polygon(context, [[35,-3],[40,-3],[44,0],[40,3],[35,3]], {stroke:'#52655d',close:false});
            context.restore();
        }
    });
}

function investmentBadge(type, color) {
    return drawTexture(62, 62, context => {
        for (const [radius, stroke] of [[29, '#56635c'], [26, color], [23, '#56635c'], [18.5, color]]) {
            context.beginPath();
            context.arc(31, 31, radius, 0, Math.PI * 2);
            context.lineWidth = radius === 26 ? 1.8 : 1;
            context.strokeStyle = stroke;
            context.stroke();
        }
        for (let i = 0; i < 6; i++) {
            const start = i * Math.PI / 3 + .08;
            context.beginPath();
            context.arc(31, 31, 21, start, start + Math.PI / 3 - .16);
            context.lineWidth = 2.4;
            context.strokeStyle = color;
            context.stroke();
        }
        if (type === 'weapon') {
            polygon(context, [[18,37],[20,33],[27,31],[37,20],[45,19],[43,26],[34,36],[33,43],
                [30,39],[25,44],[22,42],[28,35]], {fill: color});
            polygon(context, [[20,25],[28,23],[31,24],[27,28],[19,31]], {fill: color});
            polygon(context, [[36,38],[40,31],[44,29],[41,38]], {fill: color});
        } else if (type === 'vitality') {
            context.beginPath();
            context.moveTo(31, 25);
            context.bezierCurveTo(25, 16, 15, 23, 18, 30);
            context.quadraticCurveTo(22, 38, 31, 45);
            context.quadraticCurveTo(41, 38, 44, 30);
            context.bezierCurveTo(47, 22, 37, 17, 31, 25);
            context.fillStyle = color;
            context.fill();
            polygon(context, [[18,31],[26,31],[28,27],[31,35],[35,30],[44,30]],
                {stroke:'#1b3127',weight:2,close:false});
        } else {
            context.beginPath();
            context.moveTo(31, 17);
            context.bezierCurveTo(36, 24, 31, 27, 38, 28);
            context.quadraticCurveTo(41, 26, 40, 22);
            context.bezierCurveTo(54, 46, 22, 51, 20, 37);
            context.bezierCurveTo(18, 30, 25, 29, 24, 24);
            context.quadraticCurveTo(28, 27, 28, 31);
            context.quadraticCurveTo(31, 24, 31, 17);
            context.fillStyle = color;
            context.fill();
            polygon(context, [[31,42],[27,38],[28,34],[31,36],[34,30],[36,36],[34,41]], {fill:'#332842'});
        }
    });
}

export function installEngraving(stage) {
    const textures = {
        roster: rosterFrame(156, false),
        'roster-tall': rosterFrame(174, false),
        'roster-observed': rosterFrame(156, true),
        'roster-observed-tall': rosterFrame(174, true),
        seal: matchFrame(),
        'tower-ring': roundFrame(120, false),
        'map-ring': roundFrame(432, true),
        slot: slotFrame(),
        ability: abilityFrame(),
        weapon: investmentBadge('weapon', '#efa94d'),
        vitality: investmentBadge('vitality', '#93cb7e'),
        spirit: investmentBadge('spirit', '#b57ed9'),
    };
    for (const [name, texture] of Object.entries(textures)) {
        stage.style.setProperty('--paper-' + name, texture);
    }
}
