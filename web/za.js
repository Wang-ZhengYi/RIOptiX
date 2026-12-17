"use strict";
// Periodic cubic grid, x fastest. In-place separable radix-2 transform.
function fft3(re,im,n,inverse=false){
  const size=n**3;
  for(let stride=1;stride<size;stride*=n){
    for(let block=0;block<size;block+=n*stride){
      for(let start=block;start<block+stride;start++){
        for(let i=1,j=0;i<n;i++){
          let bit=n>>1;
          while(j&bit){j^=bit;bit>>=1;}
          j|=bit;
          if(i>=j)continue;
          const a=start+i*stride,b=start+j*stride;
          const x=re[a],y=im[a];
          re[a]=re[b];im[a]=im[b];re[b]=x;im[b]=y;
        }
        for(let len=2;len<=n;len*=2){
          const angle=(inverse?2:-2)*Math.PI/len;
          const c=Math.cos(angle),s=Math.sin(angle);
          for(let base=start;base<start+n*stride;base+=stride*len){
            let u=1,v=0;
            for(let a=base;a<base+stride*len/2;a+=stride){
              const b=a+stride*len/2;
              const x=u*re[b]-v*im[b],y=v*re[b]+u*im[b];
              re[b]=re[a]-x;im[b]=im[a]-y;re[a]+=x;im[a]+=y;
              const next=u*c-v*s;v=u*s+v*c;u=next;
            }
          }
        }
      }
    }
  }
  if(inverse)for(let i=0;i<size;i++){re[i]/=size;im[i]/=size;}
}
function za(mode,seed=42,catalog=null,n=64,box=200){
  if(!Number.isInteger(n)||n<4||n>128||(n&(n-1)))throw Error("网格必须是 4–128 的二次幂");
  if(!Number.isFinite(box)||box<1||box>10000)throw Error("盒长范围：1–10000 Mpc/h");
  const count=n**3,field=new Float64Array(count),imag=new Float64Array(count);
  const data=new Float32Array(count*12);
  const random=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)+.5)/4294967296;
  const tau=2*Math.PI;
  if(mode==="catalog"){
    if(!catalog?.length)throw Error("请先导入 BIN 或 XYZ 星表");
    // Equal-weight cloud-in-cell deposition; this is a tracer proxy, not inversion.
    for(let i=0;i<catalog.length;i+=12){
      const x=(catalog[i]/2+.5)*n,y=(catalog[i+1]/2+.5)*n,z=(catalog[i+2]/2+.5)*n;
      const a=Math.floor(x),b=Math.floor(y),c=Math.floor(z);
      for(let k=0;k<8;k++){
        const dx=k&1,dy=(k>>1)&1,dz=k>>2;
        const j=(a+dx)%n+n*((b+dy)%n+n*((c+dz)%n));
        field[j]+=(dx?x-a:1-x+a)*(dy?y-b:1-y+b)*(dz?z-c:1-z+c);
      }
    }
    for(let i=0;i<count;i++)field[i]=field[i]*count/(catalog.length/12)-1;
  }
  const axes={sheet:1,filament:2,node:3}[mode];
  for(let i=0;i<count;i++){
    for(let j=0;j<3;j++){
      const cell=Math.floor(i/n**j)%n;
      data[12*i+j]=(cell+.15+.7*random())/n-.5;
      if(j<axes)field[i]-=Math.cos(tau*(cell+.5)/n);
    }
    if(mode==="web")field[i]=Math.sqrt(-2*Math.log(random()))*Math.cos(tau*random());
    data[12*i+7]=5;
  }
  fft3(field,imag,n);
  const freq=Array.from({length:n},(_,i)=>i<n/2?i:i-n);
  let variance=0;
  for(let i=0;i<count;i++){
    const x=freq[i%n],y=freq[Math.floor(i/n)%n],z=freq[Math.floor(i/n/n)];
    const k2=x*x+y*y+z*z;
    // Illustrative red spectrum or smoothed input; remove DC and Nyquist planes.
    // k = 2π m/L in h/Mpc. Keep spectral scales fixed at the 200 Mpc/h reference.
    const physicalK2=k2*(tau/box)**2;
    const refK2=physicalK2*(200/tau)**2;
    let filter=mode==="web"?(1+refK2/9)**(-.55)*Math.exp(-refK2/650):
      mode==="catalog"?Math.exp(-.5*k2*(tau/n)**2):1;
    if(!k2||Math.max(Math.abs(x),Math.abs(y),Math.abs(z))===n/2)filter=0;
    field[i]*=filter;imag[i]*=filter;
    variance+=field[i]**2+imag[i]**2;
    const scale=k2?1/(tau*k2):0;
    field[i]*=scale;imag[i]*=scale;
  }
  if(variance<1e-14)throw Error("密度场没有可用起伏");
  const gain=axes?1:1.65*count/Math.sqrt(variance);
  const re=new Float64Array(count),im=new Float64Array(count);
  for(let j=0;j<3;j++){
    const stride=n**j;
    for(let i=0;i<count;i++){
      const k=freq[Math.floor(i/stride)%n]*gain;
      re[i]=-k*imag[i];im[i]=k*field[i];
    }
    fft3(re,im,n,true);
    for(let i=0;i<count;i++)data[12*i+4+j]=re[i];
  }
  return data;
}
if(typeof module!=="undefined")module.exports={za,fft3};
