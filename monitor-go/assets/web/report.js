'use strict';
const form=document.querySelector('form');
const output=document.querySelector('output');
const stopButton=document.getElementById('stop');
let socket, retry, battery, appStopped = false;
navigator.getBattery?.().then(b=>{battery=b;}).catch(()=>{});
function stop() {
  clearTimeout(retry);
  sessionStorage.removeItem('monitorProof');
  socket?.close();
  socket=null;
  form.querySelector('button').disabled=false;
  form.hidden=false;
  stopButton.hidden=true;
  output.textContent='未连接';
}
function connect(code) {
  clearTimeout(retry);
  socket?.close();
  const current=new WebSocket('wss://'+location.host+'/send');
  socket=current;
  form.querySelector('button').disabled=true;
  output.textContent='正在连接';
  socket.onopen=()=>{
    if(current===socket)current.send(JSON.stringify({proof:code}));
  };
  socket.onmessage=event=>{
    if(current!==socket)return;
    const data=JSON.parse(event.data);
    if(data.type==='quit'){
      appStopped=true;
      stop();
      output.textContent='Monitor 已完全退出，请在设备触屏重新打开';
      return;
    }
    if(data.proof){
      sessionStorage.setItem('monitorProof',data.proof);
      output.textContent='已配对';
      form.hidden=true;
      stopButton.hidden=false;
    }else if(data.sample){
      const values={screenWidth:screen.width,screenHeight:screen.height,
        viewportWidth:innerWidth,viewportHeight:innerHeight,scale:devicePixelRatio,
        browser:navigator.userAgent,platform:navigator.platform||'unknown',
        visibility:document.visibilityState,orientation:screen.orientation?.type,
        cores:navigator.hardwareConcurrency,ramHintGiB:navigator.deviceMemory,
        network:navigator.connection?.effectiveType,downlinkMbps:navigator.connection?.downlink,
        rttMs:navigator.connection?.rtt,batteryPct:battery?100*battery.level:undefined,
        charging:battery?String(battery.charging):undefined};
      socket.send(JSON.stringify({sequence:data.sample,values}));
      output.textContent='上次上报 '+new Date().toLocaleTimeString();
    }
  };
  socket.onclose=event=>{
    if(current!==socket)return;
    form.querySelector('button').disabled=false;
    if(appStopped || event.code===4000){
      appStopped=true;
      stop();
      output.textContent='Monitor 已完全退出，请在设备触屏重新打开';
      return;
    }
    if(event.code===1008){stop();output.textContent='请重新配对';return;}
    const proof=sessionStorage.getItem('monitorProof');
    if(proof){output.textContent='等待重连';retry=setTimeout(resume,3000);}
    else output.textContent='未连接';
  };
}
stopButton.onclick=stop;
form.onsubmit=event=>{
  event.preventDefault();
  connect(form.querySelector('input').value);
  form.reset();
};
function resume() {
  if(appStopped)return;
  const saved=sessionStorage.getItem('monitorProof');
  if(saved && (!socket||socket.readyState>1))connect(saved);
}
window.addEventListener('pageshow',resume);
document.addEventListener('visibilitychange',resume);
