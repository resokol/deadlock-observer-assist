const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname,'../observer_assist/hud_web/layout.js'),'utf8');
const snap = vm.runInNewContext(source.slice(source.indexOf('function snapAxis('),source.indexOf('function drawGuide('))+'\nsnapAxis');
const screen = [[0,960],[0,540]];
const row = x => [[x,x+30],[100,130]];
const column = y => [[100,130],[y,y+30]];
test('layout aligns centers and edges but leaves free space outside capture distance',()=>{
    assert.equal(snap(row(461),[],screen,0).delta,4);
    assert.equal(snap(row(6),[],screen,0),undefined);
    assert.equal(snap(row(130),[row(132)],screen,0).delta,2);
    assert.equal(snap(column(509),[],screen,1).delta,1);
});
test('equal spacing works in either direction and between neighbors, on both axes',()=>{
    for (const [axis,box] of [[0,row],[1,column]]) {
        for (const [a,b,x] of [[10,60,107],[60,110,7],[10,110,57]]) {
            const result = snap(box(x),[box(a),box(b)],screen,axis);
            assert.equal(result.delta,3);
            assert.equal(result.gap,true);
            for (const [low,high] of result.lines) assert.equal(high-low,20);
        }
    }
    assert.equal(snap(row(107),[row(10),[[60,90],[20,40]]],screen,0),undefined);
});
