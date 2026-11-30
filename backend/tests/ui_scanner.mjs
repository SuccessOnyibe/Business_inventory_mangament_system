// Browser smoke test using Chrome's DevTools protocol, with no third-party packages.
// Run only against prepare_ui_test.py's isolated database and test accounts.
import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';

const base = process.env.UI_TEST_URL;
assert.equal(base, 'http://127.0.0.1:58541', 'Only the dedicated UI-test server is allowed');
assert.ok(process.env.UI_TEST_PASSWORD);
const targets = await (await fetch('http://127.0.0.1:9223/json/list')).json();
const socket = new WebSocket(targets.find(target => target.type === 'page').webSocketDebuggerUrl);
await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
let nextId = 0;
const waiting = new Map();
const exceptions = [];
socket.onclose = () => {
  for (const handler of waiting.values()) handler.reject(new Error('Test Chrome disconnected before responding'));
  waiting.clear();
};
socket.onmessage = event => {
  const message = JSON.parse(event.data);
  if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails.text);
  const handler = waiting.get(message.id);
  if (handler) { waiting.delete(message.id); message.error ? handler.reject(message.error) : handler.resolve(message.result); }
};
function send(method, params = {}) {
  return new Promise((resolve, reject) => { const id = ++nextId; waiting.set(id, { resolve, reject }); socket.send(JSON.stringify({ id, method, params })); });
}
async function evaluate(expression) {
  // CDP awaits returned promises, but top-level await needs an async wrapper.
  if (expression.includes('await ')) expression = `(async () => (${expression}))()`;
  const result = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
async function wait(expression) {
  const started = Date.now();
  while (Date.now() - started < 15000) {
    if (await evaluate(expression)) return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error('Timed out waiting for: ' + expression + '\nNotice: ' + await evaluate("JSON.stringify({notice:document.querySelector('#notice')?.textContent,login:document.querySelector('#login-error')?.textContent,offline:state.offline,valid:document.querySelector('#login-form')?.checkValidity(),user:state.user?.username,fields:[...document.querySelector('#login-form').elements].map(e=>[e.name,e.type,e.value.length,e.validationMessage]),hidden:document.querySelector('#workspace').hidden})")+' Exceptions: '+JSON.stringify(exceptions));
}
async function fill(formId, values) {
  await evaluate(`(() => { const form = document.getElementById(${JSON.stringify(formId)}); for (const [key,value] of Object.entries(${JSON.stringify(values)})) { const input = form.elements.namedItem(key); input.value = value; input.dispatchEvent(new Event('change', { bubbles:true })); input.dispatchEvent(new Event('input', { bubbles:true })); } })()`);
}
const submit = id => evaluate(`document.getElementById(${JSON.stringify(id)}).requestSubmit()`);
const navigate = view => evaluate(`document.querySelector('[data-view="${view}"]').click()`);
async function saved(message) { await wait(`document.querySelector('#notice').textContent.includes(${JSON.stringify(message)}) && !document.querySelector('#refresh').disabled && !document.querySelector('form [type=submit]:disabled')`); }
async function login(username) {
  await wait("document.readyState === 'complete' && !document.querySelector('#login-form [type=submit]').disabled");
  await fill('login-form', { username, password: process.env.UI_TEST_PASSWORD }); await submit('login-form');
  await wait("!document.querySelector('#workspace').hidden && document.querySelector('#inventory-table tbody tr') && !document.querySelector('#refresh').disabled");
}

try{
 await send('Runtime.enable');await send('Page.enable');await send('Page.navigate',{url:base+'/app/'});
 await wait("typeof BarcodeScan!=='undefined'");await login('ui_admin');
 await navigate('sales');await fill('sale-form',{branch_id:'1'});await wait("state.posBranch==='1'");
 await evaluate(`(()=>{
  window.originalDetector=window.BarcodeDetector;window.originalMedia=navigator.mediaDevices.getUserMedia;
  window.originalPlay=HTMLMediaElement.prototype.play;
  window.stopped=0;window.scanCode='0012345678905';
  state.products.find(row=>row.id===1).barcode=window.scanCode;
  window.BarcodeDetector=class{static async getSupportedFormats(){return ['ean_13','code_128']}async detect(){return [{rawValue:window.scanCode},{rawValue:window.scanCode}]}};
  navigator.mediaDevices.getUserMedia=async()=>({getTracks:()=>[{stop:()=>window.stopped++}]});
  HTMLMediaElement.prototype.play=async()=>{};
  const video=document.querySelector('#barcode-video');Object.defineProperty(video,'srcObject',{configurable:true,writable:true,value:null});Object.defineProperty(video,'readyState',{configurable:true,get:()=>2});
 })()`);
 await evaluate("document.querySelector('[data-scan=sales]').click()");
 await wait("state.cart.length===1 && !document.querySelector('#barcode-dialog').open");
 assert.equal(await evaluate('state.cart[0].quantity'),1,'Repeated frames must add just one unit');assert.equal(await evaluate('window.stopped'),1);
 await navigate('products');await evaluate("document.querySelector('#product-form [data-scan]').click()");
 await wait("document.querySelector('#product-form').elements.barcode.value==='0012345678905'");
 assert.equal(await evaluate('state.products.length'),1,'Capturing a barcode must not save a product');
 assert.equal(await evaluate("(()=>{const event=new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true});document.querySelector('#product-form [name=barcode]').dispatchEvent(event);return event.defaultPrevented})()"),true,'A hardware scanner Enter must not save product changes');
 await navigate('receiving');await evaluate("document.querySelector('[data-scan=receiving]').click()");
 await wait("document.querySelector('#receipt-form').elements.product_id.value==='1'");
 assert.equal(await evaluate("document.querySelector('#receipt-form').elements.quantity.value"),'','Scan must not add inventory automatically');
 assert.equal(await evaluate("(await api('/inventory?branch_id=1'))[0].quantity"),1000);
 await navigate('sales');await evaluate('window.BarcodeDetector=undefined');await evaluate("document.querySelector('[data-scan=sales]').click()");
 await wait("document.querySelector('#barcode-status').textContent.includes('unavailable')");await evaluate("document.querySelector('#barcode-close').click()");
 await evaluate('window.BarcodeDetector=class{static async getSupportedFormats(){return ["ean_13"]}};navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException("Denied","NotAllowedError")}');
 await evaluate("document.querySelector('[data-scan=sales]').click()");await wait("document.querySelector('#barcode-status').textContent.includes('denied')");await evaluate("document.querySelector('#barcode-close').click()");
 // A permission response arriving after Close must immediately release the late stream.
 await evaluate('navigator.mediaDevices.getUserMedia=()=>new Promise(resolve=>window.acceptCamera=resolve)');await evaluate("document.querySelector('[data-scan=sales]').click()");await wait("typeof window.acceptCamera==='function'");
 await evaluate("document.querySelector('#barcode-close').click();window.acceptCamera({getTracks:()=>[{stop:()=>window.stopped++}]})");await wait('window.stopped===4');
 assert.equal(await evaluate("document.querySelector('#barcode-video').srcObject"),null);
 assert.equal(await evaluate('state.cart[0].quantity'),1);
 assert.deepEqual(exceptions,[]);
 console.log('PASS: visible camera controls, exact barcode capture with leading zeros, one read per scan, receiving without writes, unsupported browser, denied permission and late-camera cleanup. Camera/decoder are simulated; physical device needs a real label test.');
}finally{try{await send('Browser.close')}catch{}socket.close()}
