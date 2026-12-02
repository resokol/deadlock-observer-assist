'use strict';

const fs = require('node:fs/promises');
const {createReadStream, createWriteStream} = require('node:fs');
const {createHash} = require('node:crypto');
const {Transform, Readable} = require('node:stream');
const {pipeline} = require('node:stream/promises');

function counter(stage, total, report) {
  let received = 0;
  let last = Date.now();
  report({stage, received, total});
  return new Transform({
    transform(chunk, encoding, next) {
      received += chunk.length;
      const now = Date.now();
      if (now - last >= 200) {
        report({stage, received, total});
        last = now;
      }
      next(null, chunk);
    },
    flush(next) {
      report({stage, received, total});
      next();
    }
  });
}

async function downloadFile(url, dest, {request, report, sha256, size}) {
  if (sha256 && !/^[a-f0-9]{64}$/i.test(sha256)) throw Error('Некорректная контрольная сумма SHA-256');
  const partial = dest + '.part';
  try {
    report({stage:'connecting'});
    const response = await request(url, {credentials:'omit', signal:AbortSignal.timeout(600000)});
    if (!response.ok || !response.body) throw Error('Загрузка HTTP ' + response.status);
    const length = response.headers.get('content-encoding') ? null : Number(response.headers.get('content-length'));
    const total = size || (Number.isSafeInteger(length) && length > 0 ? length : null);
    await pipeline(Readable.fromWeb(response.body), counter('download', total, report), createWriteStream(partial));
    const actual = (await fs.stat(partial)).size;
    if (!actual || (total && total !== actual)) throw Error('Получен неполный файл. Повторите загрузку.');
    if (sha256) {
      const hash = createHash('sha256');
      await pipeline(createReadStream(partial), counter('verify', actual, report), hash);
      if (hash.digest('hex') !== sha256.toLowerCase()) throw Error('Контрольная сумма SHA-256 скачанного файла не совпадает. Установка остановлена.');
    }
    await fs.rename(partial, dest);
  } finally {
    await fs.rm(partial, {force:true});
  }
}

function runInstaller(file, args, report) {
  const {spawn} = require('node:child_process');
  const path = require('node:path');
  report({stage:'launch'});
  return new Promise((resolve, reject) => {
    const child = spawn(file, args, {cwd:path.dirname(file), stdio:'ignore', detached:true});
    child.once('error', reject);
    child.once('spawn', () => report({stage:'waiting'}));
    child.once('exit', (code, signal) => {
      if (code === 0) resolve();
      else reject(Error('Установщик завершился с кодом ' + (signal || code) + '.'));
    });
  });
}

module.exports = {downloadFile, runInstaller};
