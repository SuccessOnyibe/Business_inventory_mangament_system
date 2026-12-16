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
  throw new Error('Timed out waiting for: ' + expression + '\nNotice: ' + await evaluate("document.querySelector('#notice')?.textContent"));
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



try {
 await send('Runtime.enable');await send('Page.enable');
 await send('Emulation.setDeviceMetricsOverride',{width:390,height:1000,deviceScaleFactor:1,mobile:false});
 await send('Page.navigate',{url:base+'/app/'});
 await wait("document.readyState==='complete' && !!window.JsBarcode && !!window.ZXing");
 const sale={receipt_type:'checkout',receipt_number:'FAS-00000015',branch_name:'Main Branch',salesperson_name:'ui_admin',created_at:'2026-12-16T13:05:00Z',customer_name:'Walk-in customer',payment_method:'cash',total_amount:'40500.00',status:'completed',notes:'SAMPLE RECEIPT - not a recorded sale.',items:[{product_name:'Chikun Super Starter Feed',quantity:2,base_unit:'bag',unit_price:'19000.00',total_amount:'38000.00'},{product_name:'Newcastle Vaccine',quantity:1,base_unit:'vial',unit_price:'2500.00',total_amount:'2500.00'}]};
 await evaluate(`window.receiptSample=${JSON.stringify(sale)};window.print=()=>{};printReceipt(window.receiptSample)`);
 await evaluate("printReceipt({...window.receiptSample,customer_name:'<img src=x onerror=window.receiptInjected=1>'})");
 assert.equal(await evaluate('window.receiptInjected'),undefined);
 assert.equal(await evaluate("document.querySelectorAll('#receipt-paper img').length"),0);
 await evaluate("printReceipt(window.receiptSample)");
 assert.equal(await evaluate("document.querySelector('#receipt-paper tbody tr').children[0].textContent"),'2');
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/FESTY AGRIC SERVICES/);
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/Cashier/);
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/07033601647 \/ 08131167925/);
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/Old Lagos-Asaba Road/);
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/RECEIPT TOTAL/);
 // Decode the real generated SVG, rather than merely asserting bars exist.
 const decoded=await evaluate(`(async()=>{const svg=document.querySelector('#receipt-paper svg');const image=new Image();image.src='data:image/svg+xml;base64,'+btoa(new XMLSerializer().serializeToString(svg));await image.decode();const canvas=document.createElement('canvas');canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);const rgba=ctx.getImageData(0,0,canvas.width,canvas.height).data;const gray=new Uint8ClampedArray(canvas.width*canvas.height);for(let i=0;i<gray.length;i++)gray[i]=rgba[i*4];const reader=new ZXing.MultiFormatOneDReader();return reader.decode(new ZXing.BinaryBitmap(new ZXing.HybridBinarizer(new ZXing.RGBLuminanceSource(gray,canvas.width,canvas.height)))).getText();})()`);
 assert.equal(decoded,sale.receipt_number);
 assert.equal(await evaluate("document.querySelectorAll('#receipt-paper svg [style]').length"),0);
 assert.equal(await evaluate("getComputedStyle(document.querySelector('#receipt-paper svg>rect')).fill"),'rgb(255, 255, 255)');
 if(process.env.UI_SCREENSHOT_PATH)await writeFile(join(dirname(process.env.UI_SCREENSHOT_PATH),'receipt-barcode.svg'),await evaluate("new XMLSerializer().serializeToString(document.querySelector('#receipt-paper svg'))"));
 await send('Emulation.setEmulatedMedia',{media:'print'});
 for(const width of [58,80]){
  await evaluate(`document.querySelector('#receipt-paper-size').value='${width}';printReceipt(window.receiptSample)`);
  const geometry=await evaluate(`(()=>{const paper=document.querySelector('#receipt-paper');const table=paper.querySelector('table');return {width:paper.getBoundingClientRect().width,table:table.getBoundingClientRect().width,overflow:paper.scrollWidth>paper.clientWidth+1,hidden:document.querySelector('#workspace').getClientRects().length===0}})()`);
  assert.ok(Math.abs(geometry.width-(width-4)*96/25.4)<2);assert.ok(!geometry.overflow);assert.ok(geometry.table<=geometry.width+1);assert.ok(geometry.hidden);
  const rollHeight=await evaluate("document.querySelector('#receipt-paper').getBoundingClientRect().height*25.4/96+6");
  const pdf=await send('Page.printToPDF',{paperWidth:width/25.4,paperHeight:Math.max(80,rollHeight)/25.4,printBackground:false,displayHeaderFooter:false});
  if(process.env.UI_SCREENSHOT_PATH){const folder=dirname(process.env.UI_SCREENSHOT_PATH);await writeFile(join(folder,`receipt-${width}mm.pdf`),Buffer.from(pdf.data,'base64'));const shot=await send('Page.captureScreenshot',{format:'png'});await writeFile(join(folder,`receipt-${width}mm.png`),Buffer.from(shot.data,'base64'));}
 }
 await evaluate("document.querySelector('#receipt-paper-size').value='58';printReceipt({...window.receiptSample,total_amount:'1902500.00',items:[{...window.receiptSample.items[0],quantity:100,total_amount:'1900000.00'},window.receiptSample.items[1]]})");
 assert.equal(await evaluate("(()=>{const cell=document.querySelector('#receipt-paper tbody tr td:nth-child(4)');const range=document.createRange();range.selectNodeContents(cell);return range.getClientRects().length})()"),1,'Bulk-sale amount must fit on one line');
 // Credit and provisional receipts must never pretend an unpaid sale was paid.
 await evaluate("printReceipt({...window.receiptSample,payment_method:'credit',outstanding:'30500.00',net_collected:'10000.00',due_date:'2026-12-20'})");
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/Original credit sale/);
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/Outstanding/);
 await evaluate("printReceipt({...window.receiptSample,receipt_type:'offline',receipt_number:'OFF-12345678',status:'awaiting_sync'})");
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/PROVISIONAL/);
 assert.equal(await evaluate("document.querySelectorAll('#receipt-paper svg').length"),0);
 await evaluate("printReceipt({...window.receiptSample,receipt_type:'repayment',items:[],total_amount:'10000.00'})");
 assert.equal(await evaluate("document.querySelectorAll('#receipt-paper table').length"),0);
 assert.match(await evaluate("document.querySelector('#receipt-paper').textContent"),/Collection \/ reversal amount/);
 assert.deepEqual(exceptions,[]);
 console.log('PASS: thermal receipt layout at 58/80 mm, real barcode decode, print PDFs, customer escaping, credit balances, provisional warnings and repayment layout. No sale requests submitted.');
} finally {try{await send('Browser.close')}catch{}socket.close();}
