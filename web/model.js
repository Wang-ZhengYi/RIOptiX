"use strict";
// Radius in pc; angular speed in radians/Myr, matching galaxy_scene.py.
function omega(r, halo) {
  r = Math.max(1,r);
  const disc = 200*Math.PI*r*r*Math.exp(-r/2000);
  const dm = .2*Math.PI*r**3/(1+(r/2500)**2);
  // Native mass terms are relative. Anchor v(8 kpc, halo on) to 220 km/s.
  const ref=200*Math.PI*8000*Math.exp(-4)+.2*Math.PI*8000**2/(1+3.2**2)+100/8000;
  return 220*Math.sqrt((disc+100+(halo?dm:0))/(r*ref))*31557600e6/(r*3.08567758129e13);
}
function galaxy(n=160000) {
  let seed=7188;
  const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)+.5)/4294967296;
  const normal=()=>Math.sqrt(-2*Math.log(rand()))*Math.cos(6.2831853*rand());
  const data=new Float32Array((n+30000)*12);
  // Two orbit speeds permit a halo toggle without regenerating geometry.
  for(let i=0;i<n+30000;i++){
    const type=i<n?0:i<n+16000?1:i<n+20000?3:2;
    const core=!type && rand()<.14;
    const young=!core && rand()<.26;
    let r;
    do { r=-Math.log(rand()*rand())*(type?3350:2900); } while(r>20000);
    if(core) r=Math.abs(normal())*1350;
    const q=core?1:r<4000?1-.15*r/4000:r<13000?.85+.1*(r-4000)/9000:.95+.05*(r-13000)/13000;
    const tilt=core?0:-.0004*r;
    const arm=!core && r>1800 && rand()<(type===3?.99:type?.78:young?.69:.09);
    const phase=arm?Math.floor(2*rand())*Math.PI+normal()*(type===2?.095:.21)+(type===2?.23:0):rand()*Math.PI*2;
    const height=normal()*(core?580:type===2?70:type||young?155:365);
    const light=type?(.35+rand()):(.09+3*rand()**9);
    data.set([r/13000,r*q/13000,phase,tilt,height/13000,omega(r,true),omega(r,false),type,
      core?.1:young?.75+.25*rand():rand()*.6,light,rand(),rand()],12*i);
  }
  return data;
}
function particles(buffer,binary) {
  let count,read;
  if(binary){
    const src=new DataView(buffer);
    count=src.getInt32(0,true);
    if(count<1||4+16*count!==buffer.byteLength) throw Error("BIN 长度或粒子数不符");
    read=(i,j)=>src.getFloat32(4+16*i+4*j,true);
  } else {
    const rows=new TextDecoder().decode(buffer).trim().split(/\r?\n/);
    const split=s=>s.trim().split(/\s*[,\t]\s*| +/);
    const names=split(rows.shift().toLowerCase());
    const cols=["x","y","z","density"].map(k=>names.indexOf(k));
    if(cols.slice(0,3).includes(-1)) throw Error("需要 X Y Z 表头");
    count=rows.length;
    let last=-1,fields;
    read=(i,j)=>{
      if(i!==last){fields=split(rows[i]);last=i;}
      if(cols[j]<0)return 1;
      return fields[cols[j]]?Number(fields[cols[j]]):NaN;
    };
  }
  if(!count) throw Error("数据为空");
  const n=Math.min(count,900000),data=new Float32Array(n*12);
  const lo=[Infinity,Infinity,Infinity],hi=lo.map(x=>-x);
  for(let i=0;i<n;i++){
    const row=Math.floor(i*count/n);
    for(let j=0;j<4;j++){
      const x=Math.fround(read(row,j));
      if(!Number.isFinite(x)) throw Error("无效数据行 "+(row+1));
      if(j===3){data[i*12+9]=Math.min(6,.6+Math.log1p(Math.max(0,x)));break;}
      data[i*12+j]=x;
      lo[j]=Math.min(lo[j],x);hi[j]=Math.max(hi[j],x);
    }
    data[i*12+7]=4;
  }
  const size=Math.max(...hi.map((x,j)=>x-lo[j]))||1;
  for(let i=0;i<n;i++)for(let j=0;j<3;j++)
    data[i*12+j]=(data[i*12+j]-(hi[j]+lo[j])/2)*1.6/size;
  return data;
}
if(typeof module!=="undefined") module.exports={galaxy,particles,omega};
