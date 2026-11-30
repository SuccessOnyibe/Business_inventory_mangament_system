/* Both decoders run locally. The bundled decoder also works without native BarcodeDetector. */
'use strict';
window.BarcodeScan=(()=>{
  const dialog=document.querySelector('#barcode-dialog'),video=document.querySelector('#barcode-video'),status=document.querySelector('#barcode-status');
  const cameras=document.querySelector('#barcode-camera'),cameraLabel=document.querySelector('#barcode-camera-label'),light=document.querySelector('#barcode-light');
  const canvas=document.createElement('canvas'),context=canvas.getContext('2d',{willReadFrequently:true});
  let generation=0,stream=null,timer=null,lastCallback=null,reader=null,readerHints=null,torch=false;
  // Read actual pixels, including a rotated pass for labels held vertically.
  function decodeFrame(source,rotated=false){
    if(!window.ZXing)return null;
    if(!reader){
      const hints=new Map();hints.set(ZXing.DecodeHintType.TRY_HARDER,true);
      hints.set(ZXing.DecodeHintType.POSSIBLE_FORMATS,['EAN_13','EAN_8','UPC_A','UPC_E','CODE_128','CODE_39','CODE_93','ITF','CODABAR'].map(name=>ZXing.BarcodeFormat[name]));
      readerHints=hints;reader=new ZXing.MultiFormatOneDReader(hints);
    }
    const width=source.videoWidth||source.naturalWidth||source.width,height=source.videoHeight||source.naturalHeight||source.height;
    if(!width||!height)return null;
    const scale=Math.min(1,1280/Math.max(width,height)),w=Math.round(width*scale),h=Math.round(height*scale);
    canvas.width=rotated?h:w;canvas.height=rotated?w:h;
    context.save();if(rotated){context.translate(h,0);context.rotate(Math.PI/2);}context.drawImage(source,0,0,w,h);context.restore();
    const pixels=context.getImageData(0,0,canvas.width,canvas.height).data,gray=new Uint8ClampedArray(canvas.width*canvas.height);
    for(let i=0;i<gray.length;i++){const n=i*4;gray[i]=(pixels[n]+2*pixels[n+1]+pixels[n+2])/4;}
    try{return reader.decode(new ZXing.BinaryBitmap(new ZXing.HybridBinarizer(new ZXing.RGBLuminanceSource(gray,canvas.width,canvas.height))),readerHints).getText();}
    catch(error){if(error instanceof ZXing.NotFoundException||error instanceof ZXing.ChecksumException||error instanceof ZXing.FormatException)return null;throw error;}
    finally{reader.reset();}
  }
  function nativeRead(detector){
    // Some native implementations stall: do not hold up the independent decoder.
    return new Promise((resolve,reject)=>{
      const deadline=setTimeout(()=>reject(new Error('Native decoder timed out')),450);
      Promise.resolve().then(()=>detector.detect(video)).then(value=>{clearTimeout(deadline);resolve(value);},error=>{clearTimeout(deadline);reject(error);});
    });
  }
  function close(){
    generation++;clearTimeout(timer);
    if(stream)stream.getTracks().forEach(track=>track.stop());
    stream=null;video.srcObject=null;if(dialog.open)dialog.close();
  }
  async function open(onCode,deviceId){
    close();const run=generation;lastCallback=onCode;dialog.showModal();status.textContent='Starting camera...';cameraLabel.hidden=true;light.hidden=true;torch=false;
    try{
      if(!isSecureContext||!navigator.mediaDevices?.getUserMedia)throw new Error('Open the app over HTTPS to use a camera.');
      let detector=null;
      if(window.BarcodeDetector){try{const supported=await BarcodeDetector.getSupportedFormats();const formats=['ean_13','ean_8','upc_a','upc_e','code_128','code_39','code_93','itf','codabar'].filter(value=>supported.includes(value));if(formats.length)detector=new BarcodeDetector({formats});}catch{/* Use bundled decoder if native detection is unavailable. */}}
      if(!detector&&!window.ZXing)throw new Error('Barcode decoder could not load. Reconnect and reload the updated app.');
      if(run!==generation)return;
      const camera=await navigator.mediaDevices.getUserMedia({audio:false,video:{...(deviceId?{deviceId:{exact:deviceId}}:{facingMode:{ideal:'environment'}}),width:{ideal:1920},height:{ideal:1080}}});
      // A late permission grant after Close must not leave the camera running.
      if(run!==generation){camera.getTracks().forEach(track=>track.stop());return;}
      stream=camera;video.srcObject=stream;await video.play();if(run!==generation)return;
      const track=stream.getVideoTracks?.()[0],capabilities=track?.getCapabilities?.()||{};
      if(capabilities.focusMode?.includes('continuous'))await track.applyConstraints({advanced:[{focusMode:'continuous'}]}).catch(()=>{});
      if(run!==generation)return;
      light.hidden=!capabilities.torch;light.textContent='Turn light on';
      navigator.mediaDevices.enumerateDevices?.().then(devices=>{
        if(run!==generation)return;const inputs=devices.filter(item=>item.kind==='videoinput');cameras.replaceChildren(...inputs.map((item,index)=>new Option(item.label||'Camera '+(index+1),item.deviceId)));cameras.value=track?.getSettings?.().deviceId||deviceId||inputs[0]?.deviceId||'';cameraLabel.hidden=inputs.length<2;
      }).catch(()=>{});
      status.textContent='Scanning automatically. Keep the whole barcode in view, about 15-30 cm away.';
      const started=Date.now();let attempts=0,nativeErrors=0;
      async function read(){
        if(run!==generation)return;
        try{
          let code=null;
          if(video.readyState>=2){
            if(detector){try{const results=await nativeRead(detector);code=results.find(result=>typeof result.rawValue==='string'&&result.rawValue.trim())?.rawValue.trim();}catch{if(++nativeErrors>=3)detector=null;}}
            if(run!==generation)return;
            if(!code&&window.ZXing)code=decodeFrame(video,++attempts%2===0);
            if(code&&code.length<=64){close();onCode(code);return;}
          }
          if(Date.now()-started>10000)status.textContent='No barcode read yet. Move farther away to focus, avoid glare, turn on the light, or choose another camera. Scanning is still running.';
          timer=setTimeout(read,250);
        }catch(error){if(run!==generation)return;close();notice('Scanner failed: '+error.message+'. Reopen the camera or use a hardware scanner.',true);}
      }
      read();
    }catch(error){
      if(run!==generation)return;
      if(stream)stream.getTracks().forEach(track=>track.stop());stream=null;video.srcObject=null;
      status.textContent=error.name==='NotAllowedError'?'Camera permission was denied. Allow camera access in your browser settings, then reopen the scanner.':error.name==='NotFoundError'?'No camera was found. Use a connected scanner or enter the barcode.':error.message;
    }
  }
  cameras.addEventListener('change',()=>{if(dialog.open&&lastCallback)open(lastCallback,cameras.value);});
  light.addEventListener('click',async()=>{const track=stream?.getVideoTracks?.()[0];if(!track)return;try{await track.applyConstraints({advanced:[{torch:!torch}]});torch=!torch;light.textContent=torch?'Turn light off':'Turn light on';}catch{status.textContent='This camera could not switch its light. Try better room lighting.';}});
  document.querySelector('#barcode-close').addEventListener('click',close);
  dialog.addEventListener('cancel',event=>{event.preventDefault();close();});// A close event from the previous dialog may arrive after a camera switch reopened it.
  dialog.addEventListener('close',()=>{if(!dialog.open)close();});
  window.addEventListener('pagehide',close);document.addEventListener('visibilitychange',()=>{if(document.hidden)close();});
  return {open,close,decodeFrame};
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
