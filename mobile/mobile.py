#!/usr/bin/env python3
import http.client, socket
import os, json, hmac, hashlib, secrets, time, threading, re, subprocess, tempfile, shutil, urllib.request, urllib.error, signal
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie, CookieError
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent
PORT=18772
from site_config import load as load_site, HOST_ROOT
SITE=load_site()
HTTPS_HOST=SITE['https_host']
CHANNELS={'NVR1':18765,'NVR2':18766,'NVR3':18767,'NVR4':18768,'TAPO':18769}
CONFIG=None; KEY=None; LOCK=threading.RLock(); TOKENS={}; CAMERA_KEYS={}; SESSIONS={}; MAX_SESSIONS=2; NEXT_LOGIN=0.0; STOP=threading.Event()
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}))
HTML='<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="apple-mobile-web-app-capable" content="yes"><title>ViceCam Mobile</title><link rel="stylesheet" href="/style.css"><script src="/app.js" defer></script></head><body><main><header><span class="mark">VC</span><div><h1>ViceCam</h1><p>Acceso privado · servidor ViceCam</p></div><button id="logout" hidden>Salir</button></header><section id="login"><h2>Identificación</h2><form id="loginform"><label>Contraseña móvil<input id="mobilepw" type="password" required autocomplete="current-password" maxlength="128"></label><button>Entrar</button></form></section><section id="view" hidden><div id="videos"></div><p id="hint">Pulsa una cámara para abrir el directo. Hasta dos a la vez (prueba SD).</p><div id="channels"></div><form id="credentials" hidden><label id="credentiallabel" for="campw">Contraseña de cámara</label><input id="campw" type="password" required maxlength="256" autocomplete="off"><button>Guardar en esta sesión y abrir</button><button type="button" id="cancelpwd">Cancelar</button></form><details id="history"><summary>Historial NVR</summary><p class="note">Grabaciones en el NVR. Reproduce tramos de hasta 60 s; no se guardan copias. Hora según el calendario del NVR.</p><form id="histform"><label>Fecha<input id="histdate" type="date" required></label><label>Canal<select id="histchannel"><option value="15">Todos</option><option value="1">NVR1</option><option value="2">NVR2</option><option value="4">NVR3</option><option value="8">NVR4</option></select></label><label>Desde<input id="histbegin" type="time" step="1" value="00:00:00" required></label><label>Hasta<input id="histend" type="time" step="1" value="23:59:59" required></label><label>Clave NVR (solo si no está guardada)<input id="histpw" type="password" maxlength="256" autocomplete="off"></label><button>Buscar</button></form><p id="histcount" role="status"></p><div id="histrows"></div><section id="histdownload" hidden><p id="histdownloadstatus" role="status"></p><button id="histcancel" type="button" hidden>Cancelar descarga</button><button id="histshare" type="button" hidden>Guardar en Archivos / Compartir</button><a id="histsave" hidden>Guardar FLV</a><button id="histdiscard" type="button" hidden>Cerrar descarga</button></section><div class="actions"><button id="histprev" disabled>Anterior</button><button id="histnext" disabled>Siguiente</button></div></details><div class="actions"><button id="stopall">Detener todo</button><button id="forget">Olvidar claves</button></div><p class="note">Directos SD: hasta 10 minutos en NVR y 2 minutos en Tapo. Los directos se renuevan al finalizar normalmente, mientras la página esté visible y la sesión autenticada siga vigente (máximo una hora). NVR reintenta una vez ante un corte RTMP específico. Puede haber una pausa entre tramos. CloudEdge no incluido en esta edición. Claves NVR y Tapo en memoria del servidor durante esta sesión (máximo una hora); Olvidar claves o Salir las retira.</p></section><p id="message" role="status" aria-live="polite"></p></main></body></html>'
CSS='*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:#111720;color:#e6edf5;font:16px system-ui,sans-serif}main{max-width:1000px;margin:auto;padding: max(8px,env(safe-area-inset-top)) max(8px,env(safe-area-inset-right)) max(12px,env(safe-area-inset-bottom)) max(8px,env(safe-area-inset-left))}header{display:flex;align-items:center;gap:10px;padding:4px 2px 8px}header div{flex:1}.mark{background:#2769a4;padding:10px;border-radius:10px;font-weight:700}h1{font-size:21px;margin:0}h2{font-size:18px}p{color:#b5c3d3;margin:10px 0}header p{font-size:12px;margin:0}section#login,form#credentials{padding:12px;background:#1b2532;border:1px solid #344355;border-radius:12px}label{display:block;color:#b8c5d5}input,button{font:inherit;border:1px solid #46576a;border-radius:8px;padding:10px;color:#fff;background:#121b26;min-height:44px;width:100%;margin:5px 0}button{background:#2168a5;cursor:pointer;font-weight:600}header button{width:auto}#channels{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}#channels button{margin:0;padding:8px 2px;background:#293b4e;font-size:13px}#channels button.active{outline:2px solid #81bfff;background:#235681}#videos{display:grid;gap:8px}.tile{min-width:0;background:#1b2532;border-radius:8px;overflow:hidden}.tile header{padding:5px 8px;font-size:14px}.tile header button{font-size:13px;padding:5px 8px;margin:0;min-height:38px}.tile video{display:block;width:100%;aspect-ratio:4/3;max-height:70dvh;background:#000;object-fit:contain}:is(.tile[data-channel=TAPO],.tile[data-channel=CLOUDEDGE]) video{aspect-ratio:16/9}.tile p{padding:0 8px;font-size:12px;margin:5px 0}.actions{display:flex;gap:8px}.actions button{background:#303e4d}.note{font-size:12px}#message{overflow-wrap:anywhere;color:#f5d496}button:disabled{opacity:.5}@media(orientation:landscape) and (min-width:600px){#videos.multi{grid-template-columns:repeat(2,minmax(0,1fr))}.tile video{max-height:65dvh}}\n.tile header{flex-wrap:wrap}.tile header strong{flex:1;min-width:72px}.tile .stage{position:relative;width:100%;aspect-ratio:4/3;max-height:70dvh;overflow:hidden;background:#000;container-type:size}:is(.tile[data-channel=TAPO],.tile[data-channel=CLOUDEDGE]) .stage{aspect-ratio:16/9}.tile[data-rotation="90"] .stage,.tile[data-rotation="270"] .stage{aspect-ratio:3/4}:is(.tile[data-channel=TAPO],.tile[data-channel=CLOUDEDGE])[data-rotation="90"] .stage,:is(.tile[data-channel=TAPO],.tile[data-channel=CLOUDEDGE])[data-rotation="270"] .stage{aspect-ratio:9/16}.tile .stage video,:is(.tile[data-channel=TAPO],.tile[data-channel=CLOUDEDGE]) .stage video{position:absolute;left:50%;top:50%;width:100%;height:100%;max-height:none;aspect-ratio:auto;transform:translate(-50%,-50%);object-fit:contain}.tile[data-rotation="90"] .stage video,.tile[data-rotation="270"] .stage video{width:100cqh;height:100cqw}.tile[data-rotation="90"] .stage video{transform:translate(-50%,-50%) rotate(90deg)}.tile[data-rotation="180"] .stage video{transform:translate(-50%,-50%) rotate(180deg)}.tile[data-rotation="270"] .stage video{transform:translate(-50%,-50%) rotate(270deg)}body.vc-expanded{overflow:hidden}.tile.expanded{position:fixed;inset:0;z-index:100;display:flex;flex-direction:column;border-radius:0;padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);background:#000}.tile.expanded .stage{flex:1;min-height:0;max-height:none;aspect-ratio:auto!important}.tile.expanded header,.tile.expanded p{flex-shrink:0}@media(orientation:landscape){.tile:not(.expanded) .stage{max-height:65dvh}}\n#history{border:1px solid #536478;border-radius:10px;padding:12px;margin:12px 0}#history summary{cursor:pointer;font-weight:600}#history form{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:8px}#history select,#history input{max-width:100%;width:100%;padding:8px}#histrows article{padding:10px 0;border-bottom:1px solid #445266}#histrows article button{margin:5px}\n#histdownload{margin:12px 0;padding:12px;border:1px solid #53677d;border-radius:8px}#histsave{display:inline-block;padding:10px;color:#cde4ff}#histdownload button{margin:4px}#histdownloadstatus{overflow-wrap:anywhere}'
JS='"use strict";\nconst $=id=>document.getElementById(id), names=["NVR1","NVR2","NVR3","NVR4","TAPO"], creds={NVR:false,TAPO:false}, tiles=new Map(), buttons=new Map();\nlet busy=false,pending=null,authenticated=false;const rotations=new Map();let expanded=null;const group=n=>n==="TAPO"?"TAPO":"NVR";\nconst message=s=>{$("message").textContent=s};\nasync function api(path,body){let o={cache:"no-store",credentials:"same-origin"};if(body!==undefined){o.method="POST";o.headers={"Content-Type":"application/json","X-ViceCam":"1"};o.body=JSON.stringify(body)}let r=await fetch(path,o),j=await r.json();if(!r.ok){let e=Error(j.error||"ERROR_HTTP");e.status=r.status;throw e}return j}\nfunction forget(){clearHistoryDownload();creds.NVR=false;creds.TAPO=false;pending=null;$("campw").value="";$("credentials").hidden=true}\nfunction show(on){if(!on){clearHistoryDownload();$("histrows").replaceChildren();$("histpw").value="";$("histcount").textContent="";$("histprev").disabled=true;$("histnext").disabled=true;histQuery=null;}authenticated=on;$("login").hidden=on;$("view").hidden=!on;$("logout").hidden=!on;if(!on)forget()}\nfunction refresh(){for(const [n,b] of buttons){b.classList.toggle("active",tiles.has(n));b.disabled=busy}$("stopall").disabled=busy;$("logout").disabled=busy;$("videos").classList.toggle("multi",tiles.size>1)}\nfunction remove(t){if(expanded===t)expand(t,false);t.dead=true;clearTimeout(t.timer);t.video.pause();t.video.removeAttribute("src");t.video.load();t.el.remove();tiles.delete(t.channel);refresh()}\nfunction loseAuth(){for(const t of [...tiles.values()])remove(t);show(false);message("Sesión caducada. Identifícate de nuevo.")}\nasync function stop(t){await api("/stop",{id:t.id});remove(t)}\nasync function action(fn){if(busy||!authenticated)return;busy=true;refresh();try{await fn()}catch(e){if(e.status===401)loseAuth();else message(e.message)}finally{busy=false;refresh()}}\nfunction expand(t,on){if(expanded&&expanded!==t){expanded.el.classList.remove("expanded");expanded.full.textContent="Ampliar";expanded=null}if(on){expanded=t;t.el.classList.add("expanded");t.full.textContent="Reducir";document.body.classList.add("vc-expanded")}else{t.el.classList.remove("expanded");t.full.textContent="Ampliar";if(expanded===t)expanded=null;document.body.classList.toggle("vc-expanded",!!expanded)}}\nfunction rotate(t,step){let angle=((rotations.get(t.channel)||0)+step)%360;rotations.set(t.channel,angle);t.el.dataset.rotation=String(angle);t.rotate.textContent="Girar "+angle+"°";t.rotate.setAttribute("aria-label","Girar 90 grados; orientación actual "+angle+" grados")}\nfunction makeTile(n,id){let el=document.createElement("article");el.className="tile";el.dataset.channel=n;let h=document.createElement("header"), title=document.createElement("strong"), full=document.createElement("button"), turn=document.createElement("button"), end=document.createElement("button"), stage=document.createElement("div"), v=document.createElement("video"), status=document.createElement("p");title.textContent=n;full.textContent="Ampliar";end.textContent="Cerrar";stage.className="stage";v.controls=true;v.playsInline=true;v.muted=true;v.setAttribute("playsinline", "");h.append(title,turn,full,end);stage.append(v);el.append(h,stage,status);$("videos").append(el);let t={channel:n,id,el,video:v,status,full,rotate:turn,dead:false,timer:null,attached:false,renewals:0,timestampRetries:0};tiles.set(n,t);rotate(t,0);turn.onclick=()=>rotate(t,90);full.onclick=()=>{if(expanded===t){expand(t,false);return}if(rotations.get(n)){expand(t,true);return}try{if(v.webkitEnterFullscreen)v.webkitEnterFullscreen();else if(v.requestFullscreen)v.requestFullscreen().catch(()=>expand(t,true));else expand(t,true)}catch(e){expand(t,true)}};end.onclick=()=>action(()=>stop(t));v.addEventListener("error",()=>{if(!t.dead)t.status.textContent="Reproducción interrumpida. Cierra el directo y comprueba la cámara."});status.textContent="Preparando vídeo…";refresh();return t}\nfunction retryEligible(channel,result,renewals,timestampRetries,visible,hasCred){return visible&&hasCred&&((channel==="TAPO"&&result==="TAPO_FIN_NORMAL"&&renewals<29)||(channel!=="TAPO"&&result==="NVR_FIN_NORMAL"&&renewals<5)||(channel!=="TAPO"&&result==="NVR_TIMESTAMP"&&timestampRetries<1))}\nfunction canRenew(t,result){return t.channel!=="HISTORIAL"&&!t.dead&&authenticated&&retryEligible(t.channel,result,t.renewals,t.timestampRetries,!document.hidden,!!creds[group(t.channel)])}\nfunction scheduleRenew(t,result){\n    if(!canRenew(t,result))return false;\n    t.status.textContent="Reconectando en 5 s · "+(result==="NVR_TIMESTAMP"?"corte RTMP":"fin de tramo");\n    let waits=0;\n    const attempt=()=>{\n        if(t.dead)return;\n        if(busy&&canRenew(t,result)&&waits++<10){t.timer=setTimeout(attempt,1000);return}\n        if(busy||!canRenew(t,result)){t.status.textContent="Directo finalizado · abre de nuevo si lo deseas";return}\n        action(async()=>{\n            if(!canRenew(t,result))return;\n            if(result==="NVR_TIMESTAMP")t.timestampRetries++;else t.renewals++;\n            try{\n                await api("/stop",{id:t.id});\n                if(!canRenewAfterStop(t)){remove(t);return}\n                let j=await api("/start",{channel:t.channel});\n                t.id=j.id;\n                if(!canRenewAfterStop(t)){await api("/stop",{id:t.id});remove(t);return}\n                t.attached=false;t.video.pause();t.video.removeAttribute("src");t.video.load();\n                t.status.textContent="Preparando reconexión…";poll(t);\n            }catch(e){if(e.status===401){loseAuth();return}if(!t.dead){remove(t);message(t.channel+": reconexión no completada. Abre manualmente si lo deseas.")}}\n        });\n    };t.timer=setTimeout(attempt,5000);return true;\n}\nfunction canRenewAfterStop(t){return !t.dead&&authenticated&&!document.hidden&&!!creds[group(t.channel)]}\nasync function poll(t){if(t.dead)return;try{let s=await api("/status?id="+t.id);if(t.dead)return;t.statusErrors=0;if(s.ready&&!t.attached){t.attached=true;t.video.src="/media/"+t.id+"/live.m3u8";t.video.play().catch(()=>{});t.status.textContent=t.channel==="HISTORIAL"?"Grabación NVR · tramo de hasta 60 s":"Directo · SD"}if(s.state==="finished"){if(t.channel==="HISTORIAL"&&s.ready){t.status.textContent=s.result==="HISTORIAL_FIN"?"Tramo preparado · cierra para elegir otro":"Tramo parcial · "+s.result;t.timer=setTimeout(()=>poll(t),1800);return}if(s.ready&&scheduleRenew(t,s.result))return;t.status.textContent=s.result==="NVR_TIMESTAMP"?"Corte RTMP · cierra y abre para continuar":s.ready?"Sesión finalizada · cierra para abrir otra":"Sin vídeo: "+s.result;if(!s.ready){await api("/stop",{id:t.id});if(!t.dead)remove(t);message(t.channel+": "+s.result+". No se reintentará automáticamente.")}return}t.timer=setTimeout(()=>poll(t),1800)}catch(e){if(t.dead)return;if(e.status===401){loseAuth();return}if(e.status===404){remove(t);message("Directo finalizado.");return}t.statusErrors=(t.statusErrors||0)+1;t.status.textContent="Consultando estado de la sesión…";if(t.statusErrors<=5)t.timer=setTimeout(()=>poll(t),1800);else t.status.textContent="Conexión interrumpida. Cierra el directo antes de reintentar."}}\nasync function start(n,pw){if(tiles.has(n)){await stop(tiles.get(n));return}if(tiles.size>=2){message("Límite piloto: cierra un directo antes de abrir otro.");return}if(!pw&&!creds[group(n)]){pending=n;$("credentiallabel").textContent=group(n)==="NVR"?"Contraseña de la cuenta limitada NVR (compartida por las cuatro cámaras)":"Contraseña de Tapo";$("credentials").hidden=false;$("campw").focus();return}message("");let j;try{j=await api("/start",pw?{channel:n,password:pw}:{channel:n})}catch(e){if(e.message==="CREDENCIAL_NECESARIA"){creds[group(n)]=false;return start(n)}throw e}creds[group(n)]=true;let t=makeTile(n,j.id);poll(t)}\nfor(const n of names){let b=document.createElement("button");b.type="button";b.textContent=n;b.onclick=()=>action(()=>start(n));buttons.set(n,b);$("channels").append(b)}\n$("credentials").onsubmit=e=>{e.preventDefault();if(!pending||busy||!authenticated)return;let n=pending;let pw=$("campw").value;pending=null;$("campw").value="";$("credentials").hidden=true;action(()=>start(n,pw))};$("cancelpwd").onclick=()=>{pending=null;$("campw").value="";$("credentials").hidden=true};$("forget").onclick=()=>action(async()=>{await api("/forget",{});forget();message("Claves olvidadas. Los directos activos no se han cerrado.")});\n$("loginform").onsubmit=async e=>{e.preventDefault();let b=e.submitter;b.disabled=true;try{await api("/login",{password:$("mobilepw").value});show(true);message("")}catch(e){message(e.message)}finally{$("mobilepw").value="";b.disabled=false}};\n$("stopall").onclick=()=>action(async()=>{for(const t of [...tiles.values()])await stop(t);message("Directos detenidos.")});$("logout").onclick=()=>action(async()=>{forget();await api("/logout",{});for(const t of [...tiles.values()])remove(t);show(false);message("")});\nlet histQuery=null,histPage=0,histTotal=0;\n\nconst MOBILE_DL_BYTES=16*1024*1024,MOBILE_DL_SECONDS=300,MOBILE_DL_BLOCK=4*1024*1024;\nlet histDownloadCtrl=null,histDownloadFile=null,histDownloadURL=null;\nfunction clearHistoryDownload(){\n    if(histDownloadCtrl)histDownloadCtrl.abort();\n    if(histDownloadURL)URL.revokeObjectURL(histDownloadURL);\n    histDownloadURL=null;histDownloadFile=null;\n    $("histsave").removeAttribute("href");$("histsave").hidden=true;$("histshare").hidden=true;$("histcancel").hidden=true;$("histdiscard").hidden=true;$("histdownload").hidden=true;\n}\nasync function readHistoryDownload(reader,limit,subtle,report){\n    let chunk=new Uint8Array(0),pos=0;\n    async function readExact(n){\n        const out=new Uint8Array(n);let at=0;\n        while(at<n){if(pos===chunk.length){let r=await reader.read();if(r.done)throw Error("DESCARGA_INCOMPLETA");chunk=r.value;pos=0;if(!chunk.length)continue;}\n            const k=Math.min(n-at,chunk.length-pos);out.set(chunk.subarray(pos,pos+k),at);at+=k;pos+=k;}\n        return out;\n    }\n    const magic=await readExact(7);if(String.fromCharCode(...magic)!=="VCFLV1\\n")throw Error("FORMATO_DESCARGA_INVALIDO");\n    const data=new Uint8Array(limit);let total=0,blocks=0;\n    for(;;){const h=await readExact(4),n=new DataView(h.buffer).getUint32(0);\n        if(n===0){const expected=await readExact(32);if(total<=13)throw Error("DESCARGA_INCOMPLETA");if(pos!==chunk.length)throw Error("DATOS_SOBRANTES");let end;do{end=await reader.read();if(!end.done&&end.value.length)throw Error("DATOS_SOBRANTES");}while(!end.done);\n            const actual=new Uint8Array(await subtle.digest("SHA-256",data.subarray(0,total)));let diff=0;for(let i=0;i<32;i++)diff|=actual[i]^expected[i];if(diff)throw Error("INTEGRIDAD_NO_VALIDADA");return data.subarray(0,total);}\n        if(n>MOBILE_DL_BLOCK||total+n>limit)throw Error("LIMITE_MOVIL_16_MIB");\n        const b=await readExact(n);if(blocks++===0&&(n!==13||b[0]!==70||b[1]!==76||b[2]!==86||b[3]!==1))throw Error("FLV_NO_VALIDO");data.set(b,total);total+=n;if(report)report(total);\n    }\n}\nasync function mobileDownload(r){\n    if(!authenticated||busy||histDownloadCtrl)return;\n    if(r.seconds>MOBILE_DL_SECONDS){message("Descarga móvil: máximo 5 minutos. Usa Windows o acota el horario.");return;}\n    if(!window.crypto||!crypto.subtle||typeof ReadableStream==="undefined"||typeof File==="undefined"){message("Este navegador no permite la descarga verificada. Utiliza Windows.");return;}\n    clearHistoryDownload();\n    await action(async()=>{\n        const controller=new AbortController();histDownloadCtrl=controller;let timer,reader=null,finished=false;\n        $("histdownload").hidden=false;$("histcancel").hidden=false;$("histdownloadstatus").textContent="Solicitando grabación…";\n        try{\n            timer=setTimeout(()=>controller.abort(),330000);\n            const res=await fetch("/history/download",{method:"POST",credentials:"same-origin",cache:"no-store",redirect:"error",headers:{"Content-Type":"application/json","X-ViceCam":"1"},body:JSON.stringify({id:r.id}),signal:controller.signal});\n            if(res.status===401){loseAuth();return;}\n            if(!res.ok||!res.body||res.headers.get("Content-Type")!=="application/octet-stream")throw Error("DESCARGA_HTTP_"+res.status);\n            reader=res.body.getReader();let last=0;\n            const data=await readHistoryDownload(reader,MOBILE_DL_BYTES,crypto.subtle,n=>{if(Date.now()-last>250){last=Date.now();$("histdownloadstatus").textContent="Recibidos "+(n/1048576).toFixed(1)+" MiB · máximo 16 MiB";}});\n            if(controller.signal.aborted||!authenticated)throw Error("DESCARGA_CANCELADA");\n            const name="ViceCam_"+String(r.channel).replace(/[^A-Z0-9]/g,"")+"_"+String(histQuery.date).replace(/[^0-9]/g,"")+"_"+String(r.begin).replace(/[^0-9]/g,"")+".flv";\n            histDownloadFile=new File([data],name,{type:"video/x-flv"});histDownloadURL=URL.createObjectURL(histDownloadFile);\n            $("histsave").href=histDownloadURL;$("histsave").download=name;$("histsave").hidden=false;\n            let can=false;try{can=!!(navigator.share&&navigator.canShare&&navigator.canShare({files:[histDownloadFile]}));}catch(_){}\n            $("histshare").hidden=!can;$("histdiscard").hidden=false;$("histdownloadstatus").textContent="SHA-256 verificado · "+(data.length/1048576).toFixed(1)+" MiB. Elige Guardar o Compartir.";finished=true;\n        }catch(e){if(authenticated){const cancelled=controller.signal.aborted;clearHistoryDownload();$("histdownload").hidden=false;$("histdiscard").hidden=false;$("histdownloadstatus").textContent=cancelled?"Descarga cancelada o caducada.":"Descarga no completada: "+e.message+". Usa Windows si supera el límite.";}}\n        finally{clearTimeout(timer);if(reader&&!finished)try{await reader.cancel();}catch(_){}if(histDownloadCtrl===controller)histDownloadCtrl=null;$("histcancel").hidden=true;}\n    });\n}\n$("histcancel").onclick=()=>{if(histDownloadCtrl)histDownloadCtrl.abort();};\n$("histdiscard").onclick=clearHistoryDownload;\n$("histshare").onclick=async()=>{if(!histDownloadFile)return;try{await navigator.share({files:[histDownloadFile]});}catch(e){if(e.name!=="AbortError")$("histdownloadstatus").textContent="No se pudo compartir. Prueba Guardar FLV.";}};\n\nconst histDate=new Date();$("histdate").value=[histDate.getFullYear(),String(histDate.getMonth()+1).padStart(2,"0"),String(histDate.getDate()).padStart(2,"0")].join("-");\nasync function histSearch(query,page,pw){\n    clearHistoryDownload();\n    const j=await api("/history/search",{...query,page,...(pw?{password:pw}:{})});\n    creds.NVR=true;histQuery=query;histPage=page;histTotal=j.total;\n    $("histcount").textContent=j.total+" registros · página "+(page+1)+" / "+Math.max(1,Math.ceil(j.total/10));\n    $("histprev").disabled=page===0;$("histnext").disabled=(page+1)*10>=j.total;\n    $("histrows").replaceChildren();\n    for(const r of j.rows){\n        const el=document.createElement("article"),label=document.createElement("div"),off=document.createElement("select"),play=document.createElement("button");\n        label.textContent=r.channel+" · "+r.type+" · "+r.begin+" – "+r.end+" ("+r.seconds+" s)";\n        for(let i=0;i<r.seconds;i+=60){const op=document.createElement("option");op.value=String(i);op.textContent="Desde +"+i+" s";off.append(op)}\n        off.setAttribute("aria-label","Inicio del tramo");play.textContent="Reproducir tramo";play.type="button";\n        play.onclick=()=>action(async()=>{if(tiles.has("HISTORIAL")){await stop(tiles.get("HISTORIAL"));message("Historial cerrado. Pulsa de nuevo cuando se libere la sesión.");return}if(tiles.size>=2){message("Cierra un directo antes de reproducir.");return}const v=await api("/history/start",{id:r.id,offset:Number(off.value)});const t=makeTile("HISTORIAL",v.id);poll(t);t.el.scrollIntoView({block:"start"})});\n        const dl=document.createElement("button");dl.type="button";dl.textContent="Descargar FLV";dl.onclick=()=>mobileDownload(r);el.append(label,off,play,dl);$("histrows").append(el);\n    }\n}\n$("histform").onsubmit=e=>{e.preventDefault();const pw=$("histpw").value;$("histpw").value="";action(()=>histSearch({date:$("histdate").value,begin:$("histbegin").value,end:$("histend").value,channels:Number($("histchannel").value)},0,pw))};\n$("histprev").onclick=()=>action(()=>histQuery&&histSearch(histQuery,histPage-1));$("histnext").onclick=()=>action(()=>histQuery&&histSearch(histQuery,histPage+1));\n\nwindow.addEventListener("keydown",e=>{if(e.key==="Escape"&&expanded)expand(expanded,false)});window.addEventListener("pagehide",forget);api("/auth").then(j=>{creds.NVR=j.saved.NVR;creds.TAPO=j.saved.TAPO;show(true)}).catch(()=>show(false));'

# Security events use a closed vocabulary, without request data or identifiers.
AUDIT_EVENTS=frozenset(('service_started','login_success','login_failure','login_throttled','access_denied','logout','credentials_forgotten','live_started','history_search','history_started','download_sent','download_failed','download_invalid','stream_error','history_error'))
AUDIT_OPERATIONS={'/login':'login','/logout':'logout','/forget':'forget','/start':'live','/stop':'stop','/history/search':'history_search','/history/start':'history_play','/history/download':'download'}
AUDIT_LOCK=threading.Lock();AUDIT_WINDOW=0;AUDIT_COUNTS={}
def audit(event,operation='service',channel=None,code=None):
    global AUDIT_WINDOW
    if event not in AUDIT_EVENTS or operation not in set(AUDIT_OPERATIONS.values())|{'service','other','media'}:return
    d={'app':'vicecam','schema':1,'component':'mobile','event':event,'operation':operation}
    if channel in (*CHANNELS,'HISTORIAL'):d['channel']=channel
    if type(code) is int and code in (200,201,400,401,403,404,409,429,502,503):d['http_status']=code
    # Limit repeated identical events, including hostile requests; keep first 20/minute.
    with AUDIT_LOCK:
        now=int(time.monotonic()//60)
        if now!=AUDIT_WINDOW:AUDIT_COUNTS.clear();AUDIT_WINDOW=now
        k=(event,operation)
        if AUDIT_COUNTS.get(k,0)>=20:return
        AUDIT_COUNTS[k]=AUDIT_COUNTS.get(k,0)+1
        try:print(json.dumps(d,separators=(',',':')),flush=True)
        except OSError:pass

def api(path,body=None,port=18764):
    req=urllib.request.Request('http://127.0.0.1:'+str(port)+path, data=None if body is None else json.dumps(body).encode(),headers={'Authorization':'Bearer '+KEY,'Content-Type':'application/json'})
    with OPENER.open(req,timeout=5) as r:return json.load(r)

def ffargs(channel,url,folder):
    inp=['-fflags','+genpts','-rw_timeout','15000000']
    if channel=='TAPO':inp=['-fflags','+genpts','-probesize','65536','-analyzeduration','1000000','-framerate','15','-f','h264']
    else:inp+=['-f','flv']
    return ['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-threads','1','-filter_threads','1',*inp,'-i',url,'-map','0:v:0','-an','-sn','-dn','-vf',"fps=10,scale='min(640,iw)':'min(480,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",'-c:v','libx264','-threads','1','-preset','ultrafast','-tune','zerolatency','-pix_fmt','yuv420p','-g','20','-keyint_min','20','-sc_threshold','0','-b:v','600k','-maxrate','800k','-bufsize','800k','-f','hls','-hls_time','2','-hls_list_size','5','-hls_flags','delete_segments+temp_file+independent_segments','-hls_segment_filename',str(folder/'seg%06d.ts'),str(folder/'live.m3u8')]

def kill(p):
    if p is not None and p.poll() is None:
        p.terminate()
        try:p.wait(2)
        except subprocess.TimeoutExpired:p.kill();p.wait(2)

def ready(s):
    p=s['folder']/'live.m3u8'
    try:return '#EXTINF:' in p.read_text()
    except OSError:return False

def cleanup(s):
    kill(s.get('proc'));shutil.rmtree(s['folder'],ignore_errors=True)

def duration(channel):
    return 120 if channel=='TAPO' else 600

def classify_end(s):
    if not ready(s):return 'SIN_VIDEO'
    # Central API does not expose a session ID in the finished summary.
    # A busy/unavailable channel or unknown result is not eligible for retry.
    for _ in range(4):
        with LOCK:
            if s['cancel'] or STOP.is_set() or time.monotonic()-s['heartbeat']>20:return 'FIN'
        try:c=api('/channels')['channels'][s['channel']]
        except Exception:return 'FIN'
        if c.get('state')=='finished':
            frames=c.get('frames')
            if type(frames) is not int or frames<2:return 'FIN'
            if s['channel']=='TAPO' and c.get('completed') is True and c.get('validated') is True and c.get('error') is None and c.get('result')=='TAPO_H264_ENVIADO_AL_VISOR' and isinstance(c.get('seconds'),(int,float)) and c['seconds']>=119.9:
                return 'TAPO_FIN_NORMAL'
            if s['channel']!='TAPO' and c.get('completed') is True and c.get('validated') is True and c.get('error') is None and isinstance(c.get('seconds'),(int,float)) and c['seconds']>=599.9:
                return 'NVR_FIN_NORMAL'
            if s['channel']!='TAPO' and c.get('result')=='PROTOCOLO_NO_ADMITIDO' and c.get('error')=='TIMESTAMP_EXTENDIDO_INCONSISTENTE':
                return 'NVR_TIMESTAMP'
            return 'FIN'
        if c.get('state')!='active':return 'FIN'
        if STOP.wait(.5):return 'FIN'
    return 'FIN'

def receive_pipe(s,p,port,path,info,halt):
    conn=None; sock=None; response=None
    try:
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=25)
        conn.connect();sock=conn.sock
        with LOCK:
            info['socket']=sock
            if halt.is_set():return
        conn.request('GET',path,headers={'Connection':'close','Accept-Encoding':'identity'})
        response=conn.getresponse()
        with LOCK:info['http']=response.status
        if response.status!=200:
            with LOCK:info['transport']='HTTP_NO_200'
            return
        while not halt.is_set():
            b=response.read1(32768)
            if not b:break
            with LOCK:
                info['bytes']+=len(b)
                if info['first'] is None:info['first']=round(time.monotonic()-s['started'],2)
            v=memoryview(b)
            while v and not halt.is_set():
                n=p.stdin.write(v)
                if not n:raise BrokenPipeError()
                v=v[n:]
        with LOCK:info['transport']='EOF' if not halt.is_set() else 'CANCELADO'
    except (TimeoutError,socket.timeout):
        with LOCK:info['transport']='TIMEOUT_HTTP'
    except (OSError,http.client.HTTPException,ValueError) as e:
        with LOCK:info['transport']='CANCELADO' if halt.is_set() else type(e).__name__
    finally:
        if sock:
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        if response:response.close()
        if conn:conn.close()
        try:p.stdin.close()
        except OSError:pass
        with LOCK:info['socket']=None

def error_tags(p,info):
    patterns=(('INVALID_DATA','invalid data'),('PARAMETROS_CODEC','codec parameters'),('DECODE','error while decoding'),('HLS','failed to open segment'),('NO_STREAM','matches no streams'),('INPUT_OUTPUT','input/output error'),('INVALID_NAL','invalid nal'),('UNSUPPORTED','not supported'))
    # Read bounded chunks, retain only fixed labels, never raw messages, paths or tickets.
    tail=b''
    while True:
        b=p.stderr.read(4096)
        if not b:break
        text=(tail+b).lower();tail=text[-100:]
        with LOCK:
            info['stderr_bytes']+=len(b)
            for label,needle in patterns:
                if needle.encode() in text:info['tags'].add(label)

def stop_pipe(info,halt):
    halt.set()
    with LOCK:sock=info.get('socket')
    if sock:
        try:sock.shutdown(socket.SHUT_RDWR)
        except OSError:pass

def worker(s,password):
    p=None;reader=None;errreader=None;halt=threading.Event();cancel_reason=None
    piped=s['channel']=='TAPO'
    info={'socket':None,'http':None,'bytes':0,'first':None,'transport':None,'stderr_bytes':0,'tags':set()}
    seconds=duration(s['channel'])
    try:
        with LOCK:
            if s['cancel'] or STOP.is_set():return
        r=api('/session',{'channel':s['channel'],'password':password,'username':SITE['tapo_user'] if s['channel']=='TAPO' else '', 'seconds':seconds,'quality':'SD'})
        password=None
        port=CHANNELS[s['channel']];path=r.get('path','')
        if r.get('port')!=port or not re.fullmatch('/[a-f0-9]{32}/'+s['channel'],path):raise RuntimeError('RESPUESTA_SERVIDOR_INVALIDA')
        with LOCK:
            if s['cancel']:return
            p=subprocess.Popen(ffargs(s['channel'],'pipe:0' if piped else f'http://127.0.0.1:{port}'+path,s['folder']),stdin=subprocess.PIPE if piped else subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE if piped else subprocess.DEVNULL,bufsize=0)
            s['proc']=p;s['state']='streaming';s['input_info']=info
            if piped:
                reader=threading.Thread(target=receive_pipe,args=(s,p,port,path,info,halt),daemon=True);reader.start()
                errreader=threading.Thread(target=error_tags,args=(p,info),daemon=True);errreader.start()
        while p.poll() is None:
            with LOCK:
                cancel_reason=s.get('cancel_reason','CIERRE_SOLICITADO') if s['cancel'] else 'SIN_HEARTBEAT' if time.monotonic()-s['heartbeat']>20 else 'LIMITE_SESION' if time.monotonic()-s['started']>(seconds+25) else 'SERVICIO_CERRANDO' if STOP.is_set() else None
            if cancel_reason:
                if piped:stop_pipe(info,halt)
                kill(p);break
            STOP.wait(.3)
        result=classify_end(s)
        with LOCK:s['result']=result
    except urllib.error.HTTPError as e:
        with LOCK:s['result']='CANAL_OCUPADO' if e.code==409 else 'API_HTTP_'+str(e.code)
    except Exception:
        with LOCK:s['result']='ERROR_SESION'
    finally:
        if piped:stop_pipe(info,halt)
        kill(p)
        if reader:reader.join(3)
        if errreader:errreader.join(2)
        if piped:
            with LOCK:
                evidence={'Diagnostico':'VICECAM-37D_VIDEO','Canal':s['channel'],'Resultado':s['result'],'HTTP':info['http'],'BytesEntrada':info['bytes'],'PrimerByteSegundos':info['first'],'Transporte':info['transport'],'FFmpegSalida':p.returncode if p else None,'FFmpegEtiquetas':sorted(info['tags']),'FFmpegBytesError':info['stderr_bytes'],'HLSListo':ready(s),'MotivoCierre':cancel_reason,'Segundos':round(time.monotonic()-s['started'],2)}
            print(json.dumps(evidence,separators=(',',':')),flush=True)
        with LOCK:
            s['state']='finished';s['ended']=time.monotonic();s['proc']=None
            if not s['cancel'] and (s['result'] in ('SIN_VIDEO','NVR_TIMESTAMP','ERROR_SESION') or str(s['result']).startswith('API_HTTP_')):audit('stream_error','live',s['channel'])
            if s['cancel']:cleanup(s)

def reap():
    while not STOP.wait(1):
        now=time.monotonic()
        with LOCK:
            for k,t in list(TOKENS.items()):
                if t[0]<now:TOKENS.pop(k,None);CAMERA_KEYS.pop(k,None);HISTORY_ROWS.pop(k,None)
            for sid,s in list(SESSIONS.items()):
                if s['owner'] not in TOKENS or now-s['heartbeat']>20:
                    if not s['cancel']:s['cancel_reason']='SESION_CADUCADA' if s['owner'] not in TOKENS else 'SIN_HEARTBEAT'
                    s['cancel']=True
                if s['state']=='finished' and (s['cancel'] or now-s['ended']>(120 if s['channel']=='HISTORIAL' else 45)):cleanup(s);SESSIONS.pop(sid,None)


import ast, datetime, html, http.cookiejar, urllib.parse, xml.etree.ElementTree as ET
PARSER_SHA='0e6a1e4fe8ba3500df0b5e6679586149404b46bfc3b74db7bef48dbdbc1de16a'
JS_SHA='9bce6998db1c897bdd476d165d962b75d142a82702d4ee526b8ba04e3ae6ee83'
TOKEN=re.compile(r'''\s*(?:("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|([A-Za-z_$][\w$]*)|(\+))''')
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None

def concat(expr, values, names):
    p=0; want=True; seen=[]; parts=[]
    while p<len(expr):
        if not expr[p:].strip():break
        m=TOKEN.match(expr,p)
        if not m:raise RuntimeError('EXPRESION_NO_RECONOCIDA')
        p=m.end(); lit,var,plus=m.groups()
        if want:
            if plus:raise RuntimeError('EXPRESION_NO_RECONOCIDA')
            if lit:
                val=ast.literal_eval(lit)
                if not isinstance(val,str):raise RuntimeError('LITERAL_NO_VALIDO')
                parts.append(val)
            elif var in values:
                seen.append(var);parts.append(html.escape(str(values[var]),quote=True))
            else:raise RuntimeError('VARIABLE_NO_PERMITIDA')
        elif not plus:raise RuntimeError('EXPRESION_NO_RECONOCIDA')
        want=not want
    if want or seen!=names:raise RuntimeError('VARIABLES_NO_COINCIDEN')
    return ''.join(parts)

def contract(js, values):
    start=js.index('function rec_search()')
    body=js[start:]
    m=re.search(r'\bvar\s+xmls\s*=\s*(.*?)\s*;\s*xmls\s*\+=\s*(.*?)\s*;\s*if\s*\(\s*channels1\s*>\s*0\s*\)\s*\{\s*xmls\s*\+=\s*(.*?)\s*;\s*\}\s*xmls\s*\+=\s*(.*?)\s*;?\s*var\s+xmldoc\s*=\s*loadXMLString\(xmls\)',body,re.S)
    if not m:raise RuntimeError('PLANTILLA_XML_NO_RECONOCIDA')
    a,b,c,d=m.groups()
    # The optional high-channel mask is not sent for channel 0.
    concat(c,values,['channels1'])
    text=concat(a,values,[])+concat(b,values,['dvr_usr','dvr_pwd','channels'])+concat(d,values,['types','date','begin','end','session_index','session_count'])
    if len(text)>8192 or re.search(r'<!DOCTYPE|<!ENTITY',text,re.I):raise RuntimeError('XML_NO_PERMITIDO')
    root=ET.fromstring(text)
    matches=[n for n in root.iter() if n.tag=='recsearch']
    if len(matches)!=1 or root.tag!='juan' or len(list(root))!=1 or list(root)[0] is not matches[0] or len(matches[0]):raise RuntimeError('OPERACION_NO_RECSEARCH')
    if set(root.attrib)!={'ver','squ','dir','enc'} or set(matches[0].attrib)!={'usr','pwd','channels','types','date','begin','end','session_index','session_count'}:raise RuntimeError('ESTRUCTURA_NO_COINCIDE_40G')
    expected={'usr':values['dvr_usr'],'pwd':values['dvr_pwd'],'channels':values['channels'],'types':values['types'],'date':values['date'],'begin':values['begin'],'end':values['end'],'session_index':values['session_index'],'session_count':values['session_count']}
    if any(matches[0].get(k)!=str(v) for k,v in expected.items()):raise RuntimeError('PARAMETROS_NO_COINCIDEN')
    # Metadata from the response parser, never execute JavaScript.
    def literal(pattern):
        x=re.search(pattern,body)
        if not x:raise RuntimeError('RESPUESTA_NO_RECONOCIDA')
        return ast.literal_eval(x.group(1))
    q=r'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''
    ok=literal(r'if\s*\(\s*errno_value\s*!=\s*'+q+r'\s*\)')
    total=literal(r'session_total_value\s*=\s*recsearch_node\.getAttribute\(\s*'+q+r'\s*\)')
    row=literal(r's_nodes\s*=\s*recsearch_node\.getElementsByTagName\(\s*'+q+r'\s*\)')
    delim=literal(r's_nodes\[i\]\.firstChild\.nodeValue\.split\(\s*'+q+r'\s*\)')
    if not re.fullmatch(r'[A-Za-z_][\w.-]{0,40}',total) or not re.fullmatch(r'[A-Za-z_][\w.-]{0,40}',row) or not 1<=len(delim)<=8 or not re.fullmatch(r'[-+]?\d{1,8}',ok):raise RuntimeError('METADATOS_NO_VALIDOS')
    if not re.search(r'url\s*:\s*[\"\']/cgi-bin/gw\.cgi[\"\']',body):raise RuntimeError('RUTA_NO_CONFIRMADA')
    return text,ok,total,row,delim

def playback_path(js, user, pwd, ch, begin, end, max_seconds=60):
    start=js.index('function insert_btn(')
    body=js[start:]
    m=re.search(r'flv_url\s*=\s*escape\((.*?)\s*\+\s*Math\.random\(\)\s*\)\s*;',body,re.S)
    if not m:raise RuntimeError('EXPRESION_FLV_NO_RECONOCIDA')
    # Only the exact native playback expression, never the download branch.
    raw=concat(m.group(1),dict(dvr_usr=urllib.parse.quote(user,safe=''),dvr_pwd=urllib.parse.quote(pwd,safe=''),_chn=ch,_begin=begin,_end=end),['dvr_usr','dvr_pwd','_chn','_begin','_end'])
    # concat HTML-escapes variables only; URL-encoded credentials contain no XML delimiters.
    u=urllib.parse.urlsplit(raw+'0.123456789')
    if u.scheme or u.netloc or u.fragment or u.path!='cgi-bin/flv.cgi':raise RuntimeError('RUTA_FLV_NO_PERMITIDA')
    q=urllib.parse.parse_qs(u.query,strict_parsing=True,keep_blank_values=True)
    if set(q)!={'u','p','mode','chn','begin','end','audio','mute','rnd'} or any(len(v)!=1 for v in q.values()):raise RuntimeError('PARAMETROS_FLV_NO_PERMITIDOS')
    for k,v in dict(u=user,p=pwd,chn=str(ch),begin=str(begin),end=str(end)).items():
        if q[k]!=[v]:raise RuntimeError('PARAMETROS_FLV_DISTINTOS')
    if not 0<=ch<=3 or not 1<=end-begin<=max_seconds or any(not re.fullmatch(r'[A-Za-z0-9_-]{1,16}',q[k][0]) for k in ('mode','audio','mute')):raise RuntimeError('LIMITE_FLV_NO_PERMITIDO')
    return '/'+u.path+'?'+u.query

def legacy_escape(value):
    safe='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@*_+-./'
    data=value.encode('utf-16-be','surrogatepass')
    out=[]
    for i in range(0,len(data),2):
        n=int.from_bytes(data[i:i+2],'big')
        out.append(chr(n) if chr(n) in safe else ('%%%02X'%n if n<256 else '%%u%04X'%n))
    return ''.join(out)

def login_xml(user,pwd):
    root=ET.Element('juan',{'ver':'','squ':'','dir':'0'})
    n=ET.SubElement(root,'rpermission',{'usr':user,'pwd':pwd})
    ET.SubElement(n,'config',{'base':''});ET.SubElement(n,'playback',{'base':''})
    return ET.tostring(root,encoding='unicode')

def login_response(raw):
    if len(raw)>262144 or re.search(br'<!DOCTYPE|<!ENTITY',raw,re.I):raise RuntimeError('RESPUESTA_LOGIN_NO_VALIDA')
    nodes=list(ET.fromstring(raw).iter('rpermission'))
    if len(nodes)!=1:raise RuntimeError('RESPUESTA_LOGIN_NO_VALIDA')
    n=nodes[0];err=n.get('errno','');conf=n.find('config');play=n.find('playback')
    result={'Errno':err if re.fullmatch(r'-?\d{1,8}',err) else 'NO_NUMERICO','Aceptada':err=='0','Configuracion':conf.get('base')=='1' if conf is not None else None,'Reproduccion':play.get('base')=='1' if play is not None else None}
    result['PermisosLimitadosConfirmados']=err=='0' and conf is not None and conf.get('base')=='0' and play is not None and play.get('base')=='1'
    return result

def headers(c,origin):
    return {'User-Agent':c['UA'],'Referer':origin+'/playback.html','Accept':'*/*','Accept-Encoding':'identity','Cache-Control':'no-cache','Pragma':'no-cache'}
HISTORY_ROWS={}; HISTORY_BUSY=threading.Lock(); HISTORY_NEXT=0.0; HISTORY_CONTRACT=None
DOWNLOAD_ACTIVE=False; DOWNLOAD_SECONDS=1800; DOWNLOAD_BYTES=256*1024*1024; DOWNLOAD_TAG=4*1024*1024
HISTORY_UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'
HISTORY_CHANNELS=('NVR1','NVR2','NVR3','NVR4')
HISTORY_TYPES={1:'Continua',2:'Movimiento',4:'Sensor',8:'Manual'}
HISTORY_MAX_BYTES=32*1024*1024

def history_context():
    global HISTORY_CONTRACT
    raw=(HOST_ROOT/'nvr.py').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PARSER_SHA:raise RuntimeError('PARSER_DISTINTO')
    # Use the same validated site.json as the container, not executable configuration from the parser.
    host,user=SITE['nvr_host'],SITE['nvr_user']
    origin='http://'+host
    jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPCookieProcessor(jar))
    if HISTORY_CONTRACT is None:
        with op.open(origin+'/js/playback.js',timeout=5) as f:raw=f.read(262145)
        if hashlib.sha256(raw).hexdigest()!=JS_SHA:raise RuntimeError('JAVASCRIPT_DISTINTO')
        HISTORY_CONTRACT=raw.decode('utf-8')
    return origin,user,op,jar,HISTORY_CONTRACT

def history_filters(body):
    if set(body)-{'date','begin','end','channels','page','password'}:raise ValueError()
    d=body.get('date');a=body.get('begin');b=body.get('end');ch=body.get('channels');page=body.get('page')
    if not isinstance(d,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',d) or type(ch) is not int or ch not in (1,2,4,8,15) or type(page) is not int or not 0<=page<=10000:raise ValueError()
    day=datetime.date.fromisoformat(d)
    if not 2000<=day.year<=2099:raise ValueError()
    def clock(v):
        if not isinstance(v,str) or not re.fullmatch(r'\d{2}:\d{2}(?::\d{2})?',v):raise ValueError()
        return datetime.time.fromisoformat(v)
    t1,t2=clock(a),clock(b)
    if t1>=t2:raise ValueError()
    start,end=(int(datetime.datetime.combine(day,t,datetime.timezone.utc).timestamp()) for t in (t1,t2))
    def native(t):return f'{t.hour}:{t.minute}:{t.second}'
    return dict(channels=ch,channels1=0,types=15,date=f'{day.year}-{day.month}-{day.day}',begin=native(t1),end=native(t2),session_index=page*10,session_count=10),start,end

def history_parse(raw,ok,total,row,delim,start,end,mask):
    if len(raw)>262144 or re.search(br'<!DOCTYPE|<!ENTITY',raw,re.I):raise RuntimeError('RESPUESTA_NO_PERMITIDA')
    nodes=list(ET.fromstring(raw).iter('recsearch'))
    if len(nodes)!=1 or nodes[0].get('errno')!=ok:raise RuntimeError('CATALOGO_RECHAZADO')
    n=nodes[0];t=n.get(total,'');rows=list(n.iter(row))
    if not re.fullmatch(r'\d{1,12}',t) or len(rows)>10:raise RuntimeError('CATALOGO_NO_VALIDO')
    out=[]
    for elem in rows:
        f=(elem.text or '').split(delim)
        if len(f)<6 or not all(re.fullmatch(r'\d{1,12}',f[i]) for i in (2,3,4,5)):continue
        ch,typ,a,b=map(int,(f[2],f[3],f[4],f[5]));a=max(a,start);b=min(b,end)
        if 0<=ch<=3 and mask&(1<<ch) and typ in HISTORY_TYPES and 0<b-a<=86400:
            out.append((ch,typ,a,b))
    return int(t),out

def history_search(body,pwd):
    vals,a,b=history_filters(body);origin,user,op,jar,js=history_context()
    xml,ok,total,row,delim=contract(js,dict(vals,dvr_usr=user,dvr_pwd=pwd))
    req=urllib.request.Request(origin+':80/cgi-bin/gw.cgi?'+urllib.parse.urlencode({'xml':xml},quote_via=urllib.parse.quote),headers={'Accept-Encoding':'identity','Cache-Control':'no-cache'})
    with op.open(req,timeout=8) as f:raw=f.read(262145)
    return history_parse(raw,ok,total,row,delim,a,b,vals['channels'])

def history_video(pwd,ch,a,b,max_seconds=60):
    origin,user,op,jar,js=history_context();c={'UA':HISTORY_UA}
    # 40L verified raw query encoding for this account, not arbitrary passwords.
    if not re.fullmatch(r"[A-Za-z0-9!$%()*+,./:;=?@_~\-\[\]\^`{|}]+",pwd):raise RuntimeError('CLAVE_RAW_NO_REPRODUCIBLE')
    path=playback_path(js,user,'VC_DUMMY',ch,a,b,max_seconds)
    q=urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
    if any(q[k]!=[v] for k,v in {'mode':'time','audio':'54','mute':'false'}.items()):raise RuntimeError('FLAGS_NATIVE_DISTINTOS')
    path=path.replace('p=VC_DUMMY&','p='+pwd+'&',1)
    req=urllib.request.Request(origin+'/cgi-bin/gw.cgi?'+urllib.parse.urlencode({'xml':login_xml(user,pwd)},quote_via=urllib.parse.quote),headers=headers(c,origin))
    with op.open(req,timeout=8) as f:resp=f.read(262145)
    if not login_response(resp)['PermisosLimitadosConfirmados']:raise RuntimeError('PERMISOS_LIMITADOS_NO_CONFIRMADOS')
    req=urllib.request.Request(origin+path,headers={**headers(c,origin),'Sec-Fetch-Site':'same-origin','Sec-Fetch-Mode':'cors','Sec-Fetch-Dest':'empty'})
    jar.add_cookie_header(req);prior=req.get_header('Cookie') or ''
    own={'dvr_usr':user,'dvr_pwd':pwd,'iSetAble':'0','iPlayBack':'1'}
    pieces=[v.strip() for v in prior.split(';') if '=' in v and v.split('=',1)[0].strip() not in own]
    pieces.extend(k+'='+legacy_escape(v) for k,v in own.items());req.add_unredirected_header('Cookie','; '.join(pieces))
    return op.open(req,timeout=6)

def history_ram():
    path=Path(os.environ.get('RUNTIME_DIRECTORY','/dev/shm')).resolve()
    r=subprocess.run(['findmnt','-n','-o','FSTYPE','--target',str(path)],capture_output=True,timeout=3)
    if r.returncode or r.stdout.strip()!=b'tmpfs' or not path.is_dir():raise RuntimeError('RAM_NO_VERIFICADA')
    return path

def history_worker(s,pwd,ch,a,b):
    p=None;response=None;reader=None;halt=threading.Event();info={'bytes':0,'result':'SIN_VIDEO'};result='ERROR_HISTORIAL'
    try:
        with LOCK:
            if s['cancel'] or STOP.is_set():return
        args=ffargs('NVR1','pipe:0',s['folder']);args[args.index('-hls_list_size')+1]='0';args[args.index('-hls_flags')+1]='temp_file+independent_segments';args[args.index('-f',args.index('-bufsize')):args.index('-f',args.index('-bufsize'))]=['-t',str(b-a)]
        with LOCK:
            if s['cancel']:return
            p=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,bufsize=0,env={k:v for k,v in os.environ.items() if k!='FFREPORT'});s['proc']=p;s['state']='streaming';s['input_info']=info
        def feed():
            try:
                with history_video(pwd,ch,a,b) as f:
                    while not halt.is_set() and info['bytes']<HISTORY_MAX_BYTES:
                        data=f.read1(min(32768,HISTORY_MAX_BYTES-info['bytes']))
                        if not data:info['result']='EOF';break
                        info['bytes']+=len(data);v=memoryview(data)
                        while v and not halt.is_set():
                            n=p.stdin.write(v)
                            if not n:raise OSError()
                            v=v[n:]
                    if info['bytes']>=HISTORY_MAX_BYTES:info['result']='LIMITE_BYTES'
            except urllib.error.HTTPError as e:info['result']='VIDEO_HTTP_'+str(e.code);e.close()
            except RuntimeError as e:info['result']=str(e) if re.fullmatch('[A-Z0-9_]{1,60}',str(e)) else 'ERROR_HISTORIAL'
            except (BrokenPipeError, OSError):info['result']='FIN_PIPE' if p.poll() is not None and p.returncode==0 else 'ENTRADA_INTERRUMPIDA'
            except Exception:info['result']='ENTRADA_INTERRUMPIDA'
            finally:
                try:p.stdin.close()
                except OSError:pass
        reader=threading.Thread(target=feed,daemon=True);reader.start()
        while p.poll() is None:
            with LOCK:cancel=s['cancel'] or STOP.is_set() or time.monotonic()-s['heartbeat']>20 or time.monotonic()-s['started']>90
            if cancel:halt.set();kill(p);result='LIMITE_O_CIERRE';break
            STOP.wait(.3)
        else:
            result='HISTORIAL_FIN' if p.returncode==0 and ready(s) and info['result'] in ('EOF','FIN_PIPE') else info['result'] if info['result'] not in ('EOF','SIN_VIDEO') else 'HISTORIAL_PARCIAL' if ready(s) else 'SIN_VIDEO'
    except Exception:result='ERROR_HISTORIAL'
    finally:
        halt.set();kill(p)
        if reader:reader.join(24)
        with LOCK:
            s['result']=result;s['state']='finished';s['ended']=time.monotonic();s['proc']=None
            if not s['cancel'] and result not in ('HISTORIAL_FIN','LIMITE_O_CIERRE'):audit('history_error','history_play','HISTORIAL')
            if s['cancel']:cleanup(s)
        HISTORY_BUSY.release()

def valid_password(value,limit):
    if not isinstance(value,str) or not 1<=len(value)<=limit:return False
    try:value.encode('utf-8','strict')
    except UnicodeError:return False
    return True

def unique_json(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('DUPLICATE_KEY')
        result[key]=value
    return result

def invalid_constant(value):raise ValueError('INVALID_CONSTANT')

def history_post(handler,token,body):
    global HISTORY_NEXT
    is_search=handler.path=='/history/search'; handed=False
    with LOCK:
        if handler.token()!=token:return handler.fail(401,'NO_AUTORIZADO')
        pwd=body.get('password',CAMERA_KEYS.get(token,{}).get('NVR'))
        if not valid_password(pwd,256) or any(ord(x)<32 for x in pwd):return handler.fail(400,'CREDENCIAL_NECESARIA')
        if time.monotonic()<HISTORY_NEXT or not HISTORY_BUSY.acquire(False):return handler.fail(429,'HISTORIAL_OCUPADO')
        # Identity of the cache changes on forget/logout/expiry. A late search cannot repopulate it.
        key_cache=CAMERA_KEYS.setdefault(token,{})
        HISTORY_NEXT=time.monotonic()+3
    try:
        if is_search:
            try:total,rows=history_search(body,pwd)
            except ValueError:return handler.fail(400,'FILTROS_NO_VALIDOS')
            out=[];cache={}
            for ch,typ,a,b in rows:
                key=secrets.token_hex(16);cache[key]=(ch,a,b);out.append({'id':key,'channel':HISTORY_CHANNELS[ch],'type':HISTORY_TYPES[typ],'begin':datetime.datetime.fromtimestamp(a,datetime.timezone.utc).strftime('%H:%M:%S'),'end':datetime.datetime.fromtimestamp(b,datetime.timezone.utc).strftime('%H:%M:%S'),'seconds':b-a})
            with LOCK:
                if handler.token()!=token:return handler.fail(401,'NO_AUTORIZADO')
                if CAMERA_KEYS.get(token) is not key_cache:return handler.fail(409,'CREDENCIALES_OLVIDADAS')
                HISTORY_ROWS[token]=cache;key_cache['NVR']=pwd
            audit('history_search','history_search',code=200)
            return handler.reply(200,{'total':total,'rows':out,'page':body['page']})
        if set(body)-{'id','offset'} or type(body.get('offset')) is not int or not isinstance(body.get('id'),str):return handler.fail(400,'TRAMO_NO_VALIDO')
        with LOCK:
            if handler.token()!=token:return handler.fail(401,'NO_AUTORIZADO')
            if CAMERA_KEYS.get(token) is not key_cache:return handler.fail(409,'CREDENCIALES_OLVIDADAS')
            row=HISTORY_ROWS.get(token,{}).get(body['id']);off=body['offset']
            if not row or not 0<=off<row[2]-row[1]:return handler.fail(400,'TRAMO_NO_VALIDO')
            if len(SESSIONS)+int(DOWNLOAD_ACTIVE)>=MAX_SESSIONS or any(x['channel']=='HISTORIAL' for x in SESSIONS.values()):return handler.fail(409,'LIMITE_MOVIL_O_LIBERANDO')
            folder=Path(tempfile.mkdtemp(prefix='vicecam-mobile-',dir=history_ram()));sid=secrets.token_hex(16);ch,a,b=row;a+=off;b=min(a+60,b)
            s={'id':sid,'owner':token,'channel':'HISTORIAL','folder':folder,'cancel':False,'state':'starting','started':time.monotonic(),'heartbeat':time.monotonic(),'proc':None,'result':None}
            SESSIONS[sid]=s
            try:threading.Thread(target=history_worker,args=(s,pwd,ch,a,b),daemon=True).start();handed=True
            except Exception:SESSIONS.pop(sid,None);cleanup(s);raise
            audit('history_started','history_play',HISTORY_CHANNELS[ch],201)
            return handler.reply(201,{'id':sid,'seconds':b-a})
    except urllib.error.HTTPError as e:e.close();return handler.fail(502,'NVR_HTTP_'+str(e.code))
    except RuntimeError as e:return handler.fail(502,str(e) if re.fullmatch('[A-Z0-9_]{1,60}',str(e)) else 'ERROR_HISTORIAL')
    except Exception:return handler.fail(502,'ERROR_HISTORIAL')
    finally:
        if not handed:HISTORY_BUSY.release()


def exact_video(f,n,allow_eof=False):
    out=bytearray()
    while len(out)<n:
        part=f.read(n-len(out))
        if not part:
            if allow_eof and not out:return None
            raise RuntimeError('FLV_TRUNCADO')
        out.extend(part)
    return bytes(out)

def download_frames(f,send,alive,seconds):
    # Framing independent of proxy buffering/connection-close semantics. No file on server.
    digest=hashlib.sha256();count=0;video=0;lo=None;hi=None
    def emit(data):
        nonlocal count
        if not alive():raise RuntimeError('DESCARGA_CANCELADA')
        count+=len(data)
        if count>DOWNLOAD_BYTES:raise RuntimeError('LIMITE_DESCARGA')
        digest.update(data);send(len(data).to_bytes(4,'big'));send(data)
    h=exact_video(f,9)
    if h[:4]!=b'FLV\x01' or not h[4]&1 or int.from_bytes(h[5:9],'big')!=9:raise RuntimeError('CABECERA_FLV_INVALIDA')
    prev=exact_video(f,4)
    if prev!=bytes(4):raise RuntimeError('FLV_INVALIDO')
    emit(h+prev)
    while True:
        if not alive():raise RuntimeError('DESCARGA_CANCELADA')
        tag=exact_video(f,11,True)
        if tag is None:break
        length=int.from_bytes(tag[1:4],'big');typ=tag[0]
        if typ not in (8,9,18) or tag[8:11]!=bytes(3) or length>DOWNLOAD_TAG:raise RuntimeError('TAG_FLV_INVALIDO')
        data=exact_video(f,length);tail=exact_video(f,4)
        if int.from_bytes(tail,'big')!=11+length:raise RuntimeError('TAG_FLV_TRUNCADO')
        if typ==9 and len(data)>5 and data[0]&15==7 and data[1]==1:
            ts=int.from_bytes(tag[4:7],'big')+(tag[7]<<24)
            lo=ts if lo is None else min(lo,ts);hi=ts if hi is None else max(hi,ts);video+=1
        emit(tag);emit(data) if data else None;emit(tail)
    if not video or (hi-lo)/1000 < max(0,seconds-max(3,min(10,seconds*.1))):raise RuntimeError('DURACION_INCOMPLETA')
    if not alive():raise RuntimeError('DESCARGA_CANCELADA')
    send(bytes(4));send(digest.digest())
    return count

def history_download(handler,token,body):
    global DOWNLOAD_ACTIVE,HISTORY_NEXT
    with LOCK:
        if handler.token()!=token:return handler.fail(401,'NO_AUTORIZADO')
        if set(body)!={'id'} or not isinstance(body['id'],str):return handler.fail(400,'REGISTRO_NO_VALIDO')
        row=HISTORY_ROWS.get(token,{}).get(body['id']);key_cache=CAMERA_KEYS.get(token,{});pwd=key_cache.get('NVR')
        if not row or not pwd:return handler.fail(400,'REGISTRO_NO_DISPONIBLE')
        ch,a,b=row
        if not 1<=b-a<=DOWNLOAD_SECONDS:return handler.fail(400,'DURACION_DESCARGA_LIMITE')
        if len(SESSIONS)+int(DOWNLOAD_ACTIVE)>=MAX_SESSIONS or time.monotonic()<HISTORY_NEXT or not HISTORY_BUSY.acquire(False):return handler.fail(429,'HISTORIAL_OCUPADO')
        DOWNLOAD_ACTIVE=True;HISTORY_NEXT=time.monotonic()+3
    started=False;deadline=time.monotonic()+DOWNLOAD_SECONDS+60
    def alive():
        with LOCK:return not STOP.is_set() and time.monotonic()<deadline and handler.token()==token and CAMERA_KEYS.get(token) is key_cache and key_cache.get('NVR')==pwd
    try:
        with history_video(pwd,ch,a,b,DOWNLOAD_SECONDS) as f:
            if not alive():return handler.fail(401,'NO_AUTORIZADO')
            handler.send_response(200);handler.send_header('Content-Type','application/octet-stream');handler.send_header('Cache-Control','no-store');handler.send_header('X-Content-Type-Options','nosniff');handler.send_header('Referrer-Policy','no-referrer');handler.send_header('Connection','close');handler.end_headers();started=True;handler.close_connection=True
            handler.wfile.write(b'VCFLV1\n');download_frames(f,handler.wfile.write,alive,b-a)
            handler.wfile.flush();audit('download_sent','download',HISTORY_CHANNELS[ch],200)
    except urllib.error.HTTPError as e:
        e.close();audit('download_failed','download',HISTORY_CHANNELS[ch])
        if not started:return handler.fail(502,'NVR_HTTP_'+str(e.code))
    except RuntimeError as e:
        audit('download_invalid' if str(e) in ('CABECERA_FLV_INVALIDA','FLV_INVALIDO','TAG_FLV_INVALIDO','TAG_FLV_TRUNCADO','FLV_TRUNCADO','DURACION_INCOMPLETA') else 'download_failed','download',HISTORY_CHANNELS[ch])
        if not started:return handler.fail(502,'DESCARGA_NO_DISPONIBLE')
    except Exception:
        audit('download_failed','download',HISTORY_CHANNELS[ch])
        if not started:return handler.fail(502,'DESCARGA_NO_DISPONIBLE')
    finally:
        handler.close_connection=True
        with LOCK:DOWNLOAD_ACTIVE=False;HISTORY_BUSY.release()

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def setup(self):super().setup();self.connection.settimeout(8)
    def log_message(self,*a):pass
    def reply(self,code,body,typ='application/json',cookie=None):
        if isinstance(body,dict):body=json.dumps(body).encode()
        if isinstance(body,str):body=body.encode()
        self.send_response(code);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'");self.send_header('Connection','close')
        if cookie:self.send_header('Set-Cookie',cookie)
        self.end_headers();self.close_connection=True
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def fail(self,code,msg):
        operation=AUDIT_OPERATIONS.get(self.path,'other')
        if self.path=='/login' and msg=='CREDENCIAL_INCORRECTA':audit('login_failure','login',code=code)
        elif self.path=='/login' and code==429:audit('login_throttled','login',code=code)
        elif code==403 or (code==401 and operation!='other'):audit('access_denied',operation,code=code)
        elif code==502 and operation in ('history_search','history_play'):audit('history_error',operation,code=code)
        self.reply(code,{'error':msg})
    def origin(self):
        hosts=self.headers.get_all('Host') or []
        if len(hosts)!=1:return None
        host=hosts[0].lower()
        if host in (HTTPS_HOST,HTTPS_HOST+':443'):return 'https://'+HTTPS_HOST
        if host in (f'127.0.0.1:{PORT}',f'localhost:{PORT}'):return 'http://'+host
        return None
    def host_ok(self):return self.origin() is not None
    def cookie_suffix(self):return '; Secure' if self.origin().startswith('https://') else ''
    def token(self):
        cookies=self.headers.get_all('Cookie') or []
        if len(cookies)!=1 or len(cookies[0])>8192:return None
        if len(re.findall(r'(?:^|;)\s*vc_session\s*=',cookies[0]))!=1:return None
        try:c=SimpleCookie(cookies[0]);v=c['vc_session'].value
        except (KeyError,ValueError,CookieError):return None
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}',v):return None
        with LOCK:
            expiry,origin=TOKENS.get(v,(0,None))
            return v if expiry>time.monotonic() and origin==self.origin() else None
    def do_GET(self):
        if not self.host_ok():return self.fail(403,'HOST_NO_ADMITIDO')
        path=urlsplit(self.path)
        if path.path=='/health':return self.reply(200,{'service':'ViceCamMobile','version':'0.2.4','audit_schema':1,'hardening_http':1,'download_windows':True,'download_mobile':True,'download_mobile_max_bytes':16777216,'download_mobile_max_seconds':300,'download_max_seconds':DOWNLOAD_SECONDS,'history':True,'history_max_seconds':60,'pipe_input':True,'cloudedge_enabled':False,'credential_cache':'session_ram','camera_autostart':False,'bind':'loopback'})
        if path.path=='/':return self.reply(200,HTML,'text/html; charset=utf-8')
        if path.path=='/style.css':return self.reply(200,CSS,'text/css; charset=utf-8')
        if path.path=='/app.js':return self.reply(200,JS,'application/javascript; charset=utf-8')
        token=self.token()
        if not token:return self.fail(401,'NO_AUTORIZADO')
        if path.path=='/auth':
            with LOCK:
                if self.token()!=token:return self.fail(401,'NO_AUTORIZADO')
                keys=CAMERA_KEYS.get(token,{})
                return self.reply(200,{'ok':True,'saved':{k:k in keys for k in ('NVR','TAPO')}})
        with LOCK:
            if self.token()!=token:return self.fail(401,'NO_AUTORIZADO')
            match=re.fullmatch(r'id=([a-f0-9]{32})',path.query) if path.path=='/status' else re.fullmatch(r'/media/([a-f0-9]{32})/(?:live\.m3u8|seg[0-9]{6}\.ts)',path.path)
            s=SESSIONS.get(match[1]) if match else None
            if not s or s['owner']!=token or s['cancel']:return self.fail(404,'SESION_NO_DISPONIBLE')
            if path.path=='/status' and path.query=='id='+s['id']:
                s['heartbeat']=time.monotonic();i=s.get('input_info') or {};return self.reply(200,{'state':s['state'],'channel':s['channel'],'ready':ready(s),'result':s['result'],'elapsed':round(time.monotonic()-s['started']),'receiving':bool(i.get('bytes'))})
            m=re.fullmatch('/media/'+s['id']+r'/(live\.m3u8|seg[0-9]{6}\.ts)',path.path)
            if not m:return self.fail(404,'NO_ENCONTRADO')
            p=s['folder']/m[1]
            try:
                if p.stat().st_size>4*1024*1024:return self.fail(503,'SEGMENTO_LIMITE')
                data=p.read_bytes()
            except OSError:return self.fail(404,'SEGMENTO_NO_DISPONIBLE')
            s['heartbeat']=time.monotonic()
        return self.reply(200,data,'application/vnd.apple.mpegurl' if p.suffix=='.m3u8' else 'video/mp2t')
    def do_POST(self):
        global NEXT_LOGIN
        if not self.host_ok():return self.fail(403,'HOST_NO_ADMITIDO')
        if self.headers.get_all('Origin')!=[self.origin()] or self.headers.get_all('X-ViceCam')!=['1']:return self.fail(403,'ORIGEN_NO_ADMITIDO')
        try:
            if self.headers.get_all('Transfer-Encoding') is not None or self.headers.get_all('Content-Type')!=['application/json']:raise ValueError()
            lengths=self.headers.get_all('Content-Length') or []
            if len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,4}',lengths[0]):raise ValueError()
            n=int(lengths[0])
            if not 0<n<=4096:raise ValueError()
            raw=self.rfile.read(n)
            if len(raw)!=n:raise ValueError()
            body=json.loads(raw.decode('utf-8','strict'),object_pairs_hook=unique_json,parse_constant=invalid_constant)
            if not isinstance(body,dict):raise ValueError()
        except Exception:return self.fail(400,'SOLICITUD_INVALIDA')
        if self.path=='/login':
            pwd=body.get('password')
            if not valid_password(pwd,128):return self.fail(400,'SOLICITUD_INVALIDA')
            with LOCK:
                now=time.monotonic()
                if now<NEXT_LOGIN:return self.fail(429,'ESPERA_ANTES_DE_REINTENTAR')
                NEXT_LOGIN=now+3
            actual=hashlib.scrypt(pwd.encode(),salt=bytes.fromhex(CONFIG['salt']),n=16384,r=8,p=1).hex()
            if not hmac.compare_digest(actual,CONFIG['hash']):return self.fail(401,'CREDENCIAL_INCORRECTA')
            token=secrets.token_urlsafe(32)
            with LOCK:
                if len(TOKENS)>=16:return self.fail(429,'LIMITE_SESIONES')
                TOKENS[token]=(time.monotonic()+3600,self.origin())
            audit('login_success','login',code=200)
            return self.reply(200,{'ok':True},cookie='vc_session='+token+'; Path=/; HttpOnly; SameSite=Strict; Max-Age=3600'+self.cookie_suffix())
        token=self.token()
        if not token:return self.fail(401,'NO_AUTORIZADO')
        if self.path=='/history/download':return history_download(self,token,body)
        if self.path in ('/history/search','/history/start'):return history_post(self,token,body)
        with LOCK:
            if self.token()!=token:return self.fail(401,'NO_AUTORIZADO')
            if self.path=='/forget':
                CAMERA_KEYS.pop(token,None);HISTORY_ROWS.pop(token,None)
                audit('credentials_forgotten','forget',code=200)
                return self.reply(200,{'ok':True})
            if self.path=='/logout':
                TOKENS.pop(token,None);CAMERA_KEYS.pop(token,None);HISTORY_ROWS.pop(token,None)
                for s in SESSIONS.values():
                    if s['owner']==token:s['cancel']=True
                audit('logout','logout',code=200)
                return self.reply(200,{'ok':True},cookie='vc_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'+self.cookie_suffix())
            if self.path=='/stop':
                sid=body.get('id');s=SESSIONS.get(sid) if isinstance(sid,str) else None
                if s and s['owner']==token:
                    s['cancel']=True
                    if s['state']=='finished':cleanup(s);SESSIONS.pop(sid,None)
                return self.reply(200,{'ok':True})
            if self.path!='/start':return self.fail(404,'NO_ENCONTRADO')
            if len(SESSIONS)+int(DOWNLOAD_ACTIVE)>=MAX_SESSIONS:return self.fail(409,'LIMITE_MOVIL_O_LIBERANDO')
            channel=body.get('channel');pwd=body.get('password')
            if not isinstance(channel,str) or channel not in CHANNELS:return self.fail(400,'SOLICITUD_INVALIDA')
            group='TAPO' if channel=='TAPO' else 'NVR'
            if set(body)=={'channel'}:pwd=CAMERA_KEYS.get(token,{}).get(group)
            elif set(body)!={'channel','password'}:return self.fail(400,'SOLICITUD_INVALIDA')
            if not valid_password(pwd,256) or any(c in pwd for c in '\r\n\x00'):return self.fail(400,'CREDENCIAL_NECESARIA')
            if any(s['channel']==channel for s in SESSIONS.values()):return self.fail(409,'CANAL_OCUPADO')
            folder=Path(tempfile.mkdtemp(prefix='vicecam-mobile-',dir=history_ram()));sid=secrets.token_hex(16)
            SESSIONS[sid]=s={'id':sid,'owner':token,'channel':channel,'folder':folder,'cancel':False,'state':'starting','started':time.monotonic(),'heartbeat':time.monotonic(),'proc':None,'result':None}
            CAMERA_KEYS.setdefault(token,{})[group]=pwd
            threading.Thread(target=worker,args=(s,pwd),daemon=True).start()
            audit('live_started','live',channel,201)
            return self.reply(201,{'id':sid})

class Server(ThreadingHTTPServer):
    daemon_threads=True
    # Bound concurrent HTTP handlers, including slow local connections.
    slots=threading.BoundedSemaphore(12)
    def process_request(self,request,address):
        if not self.slots.acquire(False):self.shutdown_request(request);return
        try:super().process_request(request,address)
        except BaseException:self.slots.release();raise
    def process_request_thread(self,*args):
        try:super().process_request_thread(*args)
        finally:self.slots.release()

def main():
    global CONFIG,KEY
    os.umask(0o077)
    CONFIG=json.loads((ROOT/'auth.json').read_text());KEY=(HOST_ROOT/'secrets/control.key').read_text().strip()
    if not re.fullmatch('[a-f0-9]{64}',KEY):raise SystemExit('CLAVE_CONTROL_INVALIDA')
    if not re.fullmatch('[a-f0-9]{32}',CONFIG['salt']) or not re.fullmatch('[a-f0-9]{128}',CONFIG['hash']):raise SystemExit('CONFIG_INVALIDA')
    if not shutil.which('ffmpeg'):raise SystemExit('FFMPEG_NO_DISPONIBLE')
    server=Server(('127.0.0.1',PORT),Handler)
    audit('service_started')
    threading.Thread(target=reap,daemon=True).start()
    def finish(*_):STOP.set();threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,finish);signal.signal(signal.SIGINT,finish)
    try:server.serve_forever()
    finally:
        STOP.set();server.server_close()
        with LOCK:
            for s in SESSIONS.values():s['cancel']=True;cleanup(s)
if __name__=='__main__':main()
