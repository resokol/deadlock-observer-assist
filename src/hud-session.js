'use strict';

const {createHudBridge} = require('./hud-bridge');
const {launchNativeHUD} = require('./native-hud');
const {resolveBaseHUD} = require('./deadlock-graphics');
const path = require('node:path');

function createHudSession(dataDir, spectator, onExit, onCloseCancelled) {
  let session;
  let opening;
  let closing = false;
  let notifyCloseCancelled;

  async function start(executable) {
    // A standalone copy serves the same native port. Two managers would contend for the match and hotkeys.
    if (await resolveBaseHUD().then(()=>true,()=>false)) {
      throw Error('Уже открыт отдельный Deadlock HUD Manager. Закройте его окно и снова откройте HUD Manager → Deadlock в Constellation.');
    }
    if (closing) return;
    const logPath = path.join(dataDir, 'native-hud.log');
    let ready;
    const handshake = new Promise(resolve => { ready=resolve; });
    const bridge = await createHudBridge(spectator,ready,() => {
      closing = false;
      notifyCloseCancelled?.();
      onCloseCancelled?.();
    });
    try {
      const child = await launchNativeHUD(executable,{dataDir,env:bridge.env});
      const current = {child,bridge};
      session = current;
      if (closing) bridge.requestClose();
      let timer;
      const stopped = new Promise((_,reject) => {
        function end(reason) {
          bridge.close();
          if (current === session) {
            session = undefined;
            closing = false;
            spectator.command('disable').catch(console.error);
            onExit();
          }
          reject(reason);
        }
        child.once('exit', (code,signal) => end(Error('HUD Manager завершился до открытия окна (' + (signal || code) + '). Журнал: ' + logPath)));
        child.once('error', end);
        if (child.exitCode != null || child.signalCode) end(Error('HUD Manager завершился при запуске.'));
      });
      try {
        await Promise.race([handshake,stopped,new Promise((_,reject)=>{
          timer=setTimeout(()=>reject(Error('HUD Manager не подтвердил готовность. Проверьте его окно. Журнал: ' + logPath)),90000);
        })]);
      } catch (error) {
        // A failed startup must not leave a session that absorbs subsequent launch clicks.
        if (session === current) {
          session = undefined;
          bridge.close();
          child.kill();
        }
        throw error;
      } finally { clearTimeout(timer); }
    } catch (error) {
      if (!session) bridge.close();
      throw error;
    }
  }

  return {
    active:()=>Boolean(session || opening),
    raise:()=>session?.bridge.raise(),
    requestClose() {
      closing = true;
      session?.bridge.requestClose();
    },
    async closeForUninstall(confirmStop) {
      if (!session && !opening) return true;
      closing = true;
      if (!session) {
        try { await opening; } catch { /* Startup failed before the HUD was ready. */ }
      }
      const current = session;
      if (!current) return true;
      const child = current.child;
      if (child.exitCode != null || child.signalCode) return true;
      let timer, exited, cancelled;
      const stopped = new Promise(resolve => {
        exited = () => resolve('exited');
        cancelled = () => resolve('cancelled');
        child.once('exit', exited);
        notifyCloseCancelled = cancelled;
      });
      try {
        current.bridge.requestClose();
        const result = await Promise.race([stopped, new Promise(resolve => {
          timer = setTimeout(() => resolve('timeout'), 12000);
        })]);
        if (result !== 'timeout') return result === 'exited';
        if (!await confirmStop()) return false;
        if (child.exitCode != null || child.signalCode) return true;
        if (session !== current || !child.kill()) throw Error('Не удалось завершить процесс HUD Manager.');
        return await Promise.race([stopped, new Promise((_,reject) => {
          timer = setTimeout(() => reject(Error('Windows ещё не подтвердила завершение HUD Manager.')), 10000);
        })]) === 'exited';
      } finally {
        clearTimeout(timer);
        child.removeListener('exit', exited);
        notifyCloseCancelled = undefined;
        closing = false;
      }
    },
    async open(path) {
      if (opening) return opening;
      if (session) { session.bridge.raise(); return; }
      opening=start(path);
      try { await opening; }
      finally { opening=undefined; if (closing && !session) { closing=false; onExit(); } }
    },
  };
}
module.exports={createHudSession};
