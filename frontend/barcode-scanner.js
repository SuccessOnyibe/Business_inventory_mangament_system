/* Native camera scanning stays on this device; no images are uploaded. */
'use strict';
window.BarcodeScan=(()=>{
  const dialog=document.querySelector('#barcode-dialog'),video=document.querySelector('#barcode-video'),status=document.querySelector('#barcode-status');
  let generation=0,stream=null,timer=null;
  function close(){
    generation++;clearTimeout(timer);
    if(stream)stream.getTracks().forEach(track=>track.stop());
    stream=null;video.srcObject=null;if(dialog.open)dialog.close();
  }
  async function open(onCode){
    close();const run=generation;dialog.showModal();status.textContent='Starting camera...';
    try{
      if(!isSecureContext||!navigator.mediaDevices?.getUserMedia)throw new Error('Open the app over HTTPS to use a camera.');
      if(!window.BarcodeDetector)throw new Error('Camera barcode scanning is unavailable in this browser. Use a keyboard-mode scanner or enter the barcode.');
      const supported=await BarcodeDetector.getSupportedFormats();
      const formats=['ean_13','ean_8','upc_a','upc_e','code_128','code_39','code_93','itf','codabar'].filter(value=>supported.includes(value));
      if(run!==generation)return;
      if(!formats.length)throw new Error('This browser cannot read product barcodes. Use a keyboard-mode scanner or enter the code.');
      const detector=new BarcodeDetector({formats});
      const camera=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}}});
      // Closing while a permission prompt is open must not leave a camera running later.
      if(run!==generation){camera.getTracks().forEach(track=>track.stop());return;}
      stream=camera;video.srcObject=stream;await video.play();
      if(run!==generation)return;
      status.textContent='Hold the barcode steady inside the camera view.';
      async function read(){
        if(run!==generation)return;
        try{
          if(video.readyState>=2){
            const results=await detector.detect(video);if(run!==generation)return;
            const code=results.find(result=>typeof result.rawValue==='string'&&result.rawValue.trim().length>0&&result.rawValue.trim().length<=64)?.rawValue.trim();
            if(code){close();onCode(code);return;}
          }
          timer=setTimeout(read,180);
        }catch{close();notice('The camera could not read the barcode. Reopen the scanner or enter the code.',true);}
      }
      read();
    }catch(error){
      if(run!==generation)return;
      if(stream)stream.getTracks().forEach(track=>track.stop());stream=null;video.srcObject=null;
      status.textContent=error.name==='NotAllowedError'?'Camera permission was denied. Allow camera access in your browser settings, then reopen the scanner.':error.name==='NotFoundError'?'No camera was found. Use a connected scanner or enter the barcode.':error.message;
    }
  }
  document.querySelector('#barcode-close').addEventListener('click',close);
  dialog.addEventListener('cancel',event=>{event.preventDefault();close();});
  dialog.addEventListener('close',()=>{if(stream)close();});
  window.addEventListener('pagehide',close);document.addEventListener('visibilitychange',()=>{if(document.hidden)close();});
  return {open,close};
})();

// A scan fills a product field or selects one item; it never saves inventory or a sale.
function useScannedProduct(code,receiving){
  const form=document.querySelector(receiving?'#receipt-form':'#sale-form');
  if(readPending(form)){notice('Confirm the earlier saved request before scanning another item.',true);return;}
  const product=state.products.find(row=>row.is_active&&row.barcode===code);
  if(!product){notice('Barcode not linked to an active product. Assign it in Manage products first.',true);return;}
  if(receiving){form.elements.product_id.value=String(product.id);updateReceivingSummary();notice('Selected '+product.name+'. Enter the quantity delivered and confirm Add stock to branch.');}
  else addPosProduct(product);
}
document.querySelectorAll('[data-scan]').forEach(button=>button.addEventListener('click',()=>{
  if(!state.user)return;
  const kind=button.dataset.scan,form=kind==='product'?button.closest('form'):document.querySelector(kind==='receiving'?'#receipt-form':'#sale-form');
  if(readPending(form)){notice('Retry the saved request before scanning.',true);return;}
  if(kind==='product'&&(!manager()||form.elements.barcode.disabled)){notice('Only Admins/Managers can change product barcodes.',true);return;}
  if(kind==='receiving'&&(!manager()||state.offline)){notice('Receiving stock needs an online Admin/Manager.',true);return;}
  if(kind==='sales'&&!field(form,'branch_id')){notice('Choose the sale branch before scanning.',true);form.elements.branch_id.focus();return;}
  const actor=state.user.id;
  BarcodeScan.open(code=>{
    if(state.user?.id!==actor)return;
    if(kind==='product'){form.elements.barcode.value=code;form.elements.barcode.dispatchEvent(new Event('input',{bubbles:true}));notice('Barcode captured. Save the product to keep it.');}
    else{if(kind==='receiving')document.querySelector('#receipt-barcode').value=code;useScannedProduct(code,kind==='receiving');}
  });
}));
document.querySelector('#find-receipt-barcode').addEventListener('click',()=>useScannedProduct(document.querySelector('#receipt-barcode').value.trim(),true));
document.querySelector('#receipt-barcode').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();document.querySelector('#find-receipt-barcode').click();}});

// Keyboard scanners often append Enter. Capturing a product code must not auto-save its form.
document.querySelectorAll('#product-form [name=barcode],#price-form [name=barcode]').forEach(input=>input.addEventListener('keydown',event=>{
  if(event.key==='Enter'){event.preventDefault();notice('Barcode captured. Save the product to keep it.');}
}));
