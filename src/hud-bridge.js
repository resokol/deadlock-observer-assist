'use strict';

const http = require('node:http');
const {randomBytes} = require('node:crypto');

async function createHudBridge(spectator, onReady, onCloseCancelled) {
  const token = randomBytes(32).toString('hex');
  let raiseSequence = 0;
  let closeSequence = 0;
  let active = true;
  const server = http.createServer({requestTimeout:5000,headersTimeout:4000}, async (req,res) => {
    const reply = (code, value) => {
      res.writeHead(code, {'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store'});
      res.end(JSON.stringify(value));
    };
    if (!active || req.method !== 'POST' || req.url !== '/command' || req.headers.origin ||
        req.headers.authorization !== 'Bearer ' + token) return reply(403,{error:'Недоступно'});
    try {
      let size = 0;
      const chunks = [];
      for await (const part of req) {
        size += part.length;
        if (size > 4096) return reply(413,{error:'Слишком большой запрос'});
        chunks.push(part);
      }
      const {action,value} = JSON.parse(Buffer.concat(chunks).toString('utf8'));
      if (!active) return reply(410,{error:'Сеанс завершён'});
      let state;
      if (action === 'ready') {
        onReady();
        state = await spectator.command('status');
      } else if (action === 'close-cancelled') {
        onCloseCancelled?.();
        state = await spectator.command('status');
      } else if (action === 'branding') {
        await spectator.branding();
        state = await spectator.command('status');
      } else {
        state = await spectator.command(action,value);
      }
      reply(200,{...state,raiseSequence,closeSequence});
    } catch (error) { reply(400,{error:error.message}); }
  });
  server.maxConnections = 12;
  await new Promise((ok,fail)=>{server.once('error',fail);server.listen(0,'127.0.0.1',ok);});
  return {
    env:{ CONSTELLATION_HUD_BRIDGE:'http://127.0.0.1:'+server.address().port, CONSTELLATION_HUD_TOKEN:token },
    requestClose() { closeSequence++; },
    raise() { raiseSequence++; },
    close() { active=false;server.close();server.closeAllConnections(); },
  };
}

module.exports={createHudBridge};
