"use strict";
const $=id=>document.getElementById(id);
const canvas=document.querySelector("canvas");
function start(){
  const gpu=renderer(canvas),s={},keys=new Set();
  let pitch,yaw,d,pos,time=0,playing=true,web=false,dirty=true;
  let sim=false,catalog=null;
  function reset(){
    pitch=.8;yaw=.3;d=2.85;pos=[0,0,0];dirty=true;
    if(sim){pitch=yaw=0;d=2.4;}
  }
  reset();
  for(const [id,name,min,max,val] of [
    ["ev","曝光 EV",-5,3,-.85],["stars","恒星",0,3,1],["gas","气体 / HII",0,3,1],
    ["dust","尘埃",0,4,1],["speed","时间 · Myr/s",0,25,5],
    ["r","红",0,2,1],["g","绿",0,2,1],["b","蓝",0,2,1]]){
    const label=document.createElement("label");
    label.innerHTML=name+'<output></output><input type="range">';
    const input=label.querySelector("input");
    Object.assign(input,{min,max,step:.05,value:val,id});
    input.oninput=()=>{
      label.querySelector("output").value=input.value;
      s[id]=+input.value;dirty=true;
    };
    input.oninput();
    $("controls").append(label);
  }
  function load(data,isWeb,isSim=false){
    sim=isSim;
    $("panel").hidden=!sim;
    web=isWeb;gpu.upload(data);time=0;reset();
    $("info").textContent=(sim?"ZA 模拟":web?"宇宙网":"星系")+" · "+(data.length/12).toLocaleString()+" 粒子";
    for(const id of ["stars","gas","dust","speed","dm"])$(id).parentElement.hidden=web;
    $("pause").disabled=web&&!sim;
    playing=!web;
    $("pause").textContent=playing?"暂停":"播放";
  }
  function values(){
    s.growth=+$("growth").value;s.slice=+$("slice").value;
    $("factor").value=s.growth.toFixed(3);
    $("width").value=Math.round(s.slice*100)+"%";dirty=true;
  }
  $("growth").oninput=$("slice").oninput=values;
  values();
  $("sim").onclick=$("seed").onchange=$("structure").onchange=$("grid").onchange=$("box").onchange=()=>{
    try{
      const n=+$("grid").value,box=+$("box").value;
      load(za($("structure").value,+$("seed").value,catalog,n,box),true,true);
      $("spacing").textContent=n+"³ · Δx = "+(box/n).toPrecision(5)+" Mpc/h";
    }
    catch(err){$("info").textContent=err.message;}
  };
  $("disk").onclick=()=>load(galaxy(),false);
  $("disk").click();
  $("file").onchange=async e=>{
    const file=e.target.files[0];
    if(!file)return;
    e.target.value="";
    try{
      const bin=/\.bin$/i.test(file.name);
      if(file.size>(bin?256:32)*1048576)throw Error("超出预览上限：BIN 256 MiB，文本 32 MiB");
      catalog=particles(await file.arrayBuffer(),bin);
      $("structure").lastElementChild.disabled=false;
      $("structure").value="catalog";
      load(catalog,true);
    }catch(err){$("info").textContent=err.message;}
  };
  $("dm").onchange=()=>{time=0;dirty=true;};
  $("home").onclick=reset;
  $("pause").onclick=()=>{
    if(sim&&!playing&&(s.growth>=1.5||$("pause").textContent==="播放"))s.growth=0;
    playing=!playing;$("pause").textContent=playing?"暂停":"继续";
  };
  canvas.onpointerdown=e=>canvas.setPointerCapture(e.pointerId);
  canvas.onpointermove=e=>{
    if(!canvas.hasPointerCapture(e.pointerId))return;
    yaw-=e.movementX*.006;
    pitch=Math.min(1.57,Math.max(-1.57,pitch+e.movementY*.006));dirty=true;
  };
  canvas.onwheel=e=>{
    e.preventDefault();d=Math.min(12,Math.max(.03,d*Math.exp(e.deltaY*.001)));dirty=true;
  };
  window.onkeydown=e=>{if(!e.metaKey&&!e.ctrlKey)keys.add(e.code);};
  window.onkeyup=e=>keys.delete(e.code);
  window.onblur=()=>keys.clear();
  const resize=new ResizeObserver(()=>{
    const w=canvas.clientWidth,h=canvas.clientHeight;
    const ratio=Math.min(devicePixelRatio,2,Math.sqrt(3600000/(w*h)));
    canvas.width=Math.max(1,Math.round(w*ratio));canvas.height=Math.max(1,Math.round(h*ratio));dirty=true;
  });
  resize.observe(canvas);
  let last=performance.now(),stamp=last,frames=0;
  function draw(dt){
    const a=Math.cos(yaw),b=Math.sin(yaw),c=Math.cos(pitch),f=Math.sin(pitch);
    const m=[a,-b*f,b*c,0,c,f,-b,-a*f,a*c];
    const step=(plus,minus)=>Number(keys.has("Key"+plus))-Number(keys.has("Key"+minus));
    for(let j=0;j<3;j++)pos[j]+=dt*d*.5*(step("D","A")*m[j*3]+step("E","Q")*m[j*3+1]+step("S","W")*m[j*3+2]);
    if(!web&&playing)time+=dt*s.speed;
    if(sim&&playing){
      s.growth=Math.min(1.5,s.growth+dt*.15);
      $("growth").value=s.growth;
      $("factor").value=s.growth.toFixed(3);
      if(s.growth>=1.5){playing=false;$("pause").textContent="重播";}
    }
    gpu.draw(m,pos,d,time,$("dm").checked,s);
    dirty=false;
  }
  $("save").onclick=()=>{
    draw(0);
    canvas.toBlob(blob=>{
      const link=document.createElement("a");
      link.href=URL.createObjectURL(blob);link.download="RIOptiX.png";link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),5000);
    });
  };
  function frame(now){
    if(dirty||keys.size||(playing&&(sim||(!web&&s.speed)))){
      draw(Math.min(.1,(now-last)/1000));frames++;
    }
    last=now;
    if(now-stamp>750){
      $("hud").textContent="WEBGL 2 · "+(frames?Math.round(frames*1000/(now-stamp))+" FPS":"IDLE");
      frames=0;stamp=now;
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}
try{start();}catch(e){$("info").textContent=e.message;throw e;}
