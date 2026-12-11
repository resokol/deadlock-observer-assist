import test from 'node:test';
import assert from 'node:assert/strict';
import {transientRelayError,readFragmentWithRetry} from '../observer_assist/source_tv/relay_retry.mjs';
test('temporary relay timeout retries the same fragment and keeps its data',async()=>{
 let calls=0;const pauses=[];
 const bytes=await readFragmentWithRetry(async()=>{if(++calls===1)throw new DOMException('timed out','TimeoutError'); return Uint8Array.of(1,2,3);},
   async ms=>pauses.push(ms));
 assert.deepEqual([...bytes],[1,2,3]);assert.equal(calls,2);assert.deepEqual(pauses,[700]);
});
test('permanent HTTP error is not retried and repeated timeout is bounded',async()=>{
 let calls=0;
 const bad=Object.assign(new Error('Forbidden'),{status:403});
 await assert.rejects(readFragmentWithRetry(async()=>{calls++;throw bad;},async()=>{}),/Forbidden/);
 assert.equal(calls,1);assert.equal(transientRelayError(bad),false);
 calls=0;
 await assert.rejects(readFragmentWithRetry(async()=>{calls++;throw new DOMException('timeout','TimeoutError');},async()=>{}),/timeout/);
 assert.equal(calls,4);
});
