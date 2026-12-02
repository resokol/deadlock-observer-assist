'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs/promises');
const path = require('node:path');
const { spawn } = require('node:child_process');

const HUD_0414_SHA256 = '5715c7f9c73d8b114bbbd39ded9335e90960d79ef19f031c6e491028edd0d6e3';
const CRUNTIME_FILES = ['python312.dll', 'VCRUNTIME140.dll'];

async function localRuntimeFile(source, target) {
  try {
    await fs.link(source, target);
  } catch (error) {
    if (!['EACCES', 'EXDEV', 'EPERM', 'ENOTSUP', 'EOPNOTSUPP', 'EMLINK', 'ENOSYS'].includes(error.code)) throw error;
    await fs.copyFile(source, target);
  }
}

async function prepareRuntime(executable, dataDir, resources) {
  const internal = path.join(path.dirname(executable), '_internal');
  const hash = crypto.createHash('sha256').update(await fs.readFile(executable)).digest('hex');
  if (hash !== HUD_0414_SHA256) {
    throw Object.assign(Error('Для встроенных настроек нужна официальная версия Deadlock HUD Manager 0.4.14. Выберите установленный DeadlockHUDManager.exe.'), {code:'UNSUPPORTED_HUD'});
  }
  await fs.access(path.join(internal, 'base_library.zip'));
  await fs.access(path.join(resources, 'bootstrap.py'));
  await fs.mkdir(dataDir, { recursive: true });
  const dir = await fs.mkdtemp(path.join(dataDir, 'hud-runtime-'));
  try {
    await fs.copyFile(path.join(resources, 'runtime', 'python.exe'), path.join(dir, 'python.exe'));
    for (const name of CRUNTIME_FILES) await localRuntimeFile(path.join(internal, name), path.join(dir, name));
    // The ._pth selects an isolated search path before CPython imports encodings.
    await fs.writeFile(path.join(dir, 'python312._pth'), [path.join(internal, 'base_library.zip'), internal, ''].join('\r\n'), 'utf8');
  } catch (error) {
    await fs.rm(dir, { recursive: true, force: true });
    throw error;
  }
  return dir;
}

async function launchNativeHUD(executable, { dataDir, env = {} }) {
  const bundled = path.join(process.resourcesPath || '', 'native-hud');
  const resources = process.resourcesPath && await fs.stat(bundled).then(s => s.isDirectory(), () => false)
    ? bundled : path.resolve(__dirname, '../native-hud');
  const runtime = await prepareRuntime(executable, dataDir, resources);
  const cleanup = () => fs.rm(runtime, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 }).catch(console.error);
  let log;
  try {
    log = await fs.open(path.join(dataDir, 'native-hud.log'), 'a');
    await log.write('\n' + new Date().toISOString() + '  Deadlock HUD Manager 0.4.14\n');
    const child = spawn(path.join(runtime, 'python.exe'), [
      '-B', '-u', '-X', 'utf8', path.join(resources, 'bootstrap.py'), executable,
    ], {
      cwd: path.dirname(executable),
      env: { ...process.env, ...env },
      stdio: ['ignore', log.fd, log.fd],
      windowsHide: true,
    });
    child.once('close', cleanup);
    await new Promise((resolve, reject) => {
      child.once('spawn', resolve);
      child.once('error', reject);
    });
    return child;
  } catch (error) {
    await cleanup();
    throw error;
  } finally { if (log) await log.close(); }
}

module.exports = { launchNativeHUD };
