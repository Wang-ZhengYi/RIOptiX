const assert=require("node:assert/strict");
const {galaxy,particles,omega}=require("./model.js");
const a=galaxy(1000);
assert.deepEqual(a,galaxy(1000));
assert(a.every(Number.isFinite));
assert.equal(a.length,31000*12);
assert(omega(13000,true)>omega(13000,false));
assert(Math.abs(omega(8000,true)*8000*3.08567758129e13/31557600e6-220)<.001);
const csv=s=>particles(new TextEncoder().encode(s),false);
assert.throws(()=>csv("a,b,c\n1,2,3"));
assert.throws(()=>csv("x,y,z\n1,,2"));
const bin=new ArrayBuffer(36);
new Int32Array(bin)[0]=2;
new Float32Array(bin,4).set([1,2,3,1,3,2,3,1]);
assert.deepEqual(particles(bin,true),csv("z,y,x\n3,2,1\n3,2,3"));
assert.throws(()=>particles(bin.slice(0,34),true));
console.log("Web model and import OK");
const {za}=require("./za.js");
const sheet=za("sheet",42,null,16);
for(let i=0;i<16**3;i++){
  const expected=Math.sin(2*Math.PI*(i%16+.5)/16)/(2*Math.PI);
  assert(Math.abs(sheet[12*i+4]-expected)<1e-6);
  assert.equal(Math.abs(sheet[12*i+5]),0);
  assert.equal(Math.abs(sheet[12*i+6]),0);
}
assert.deepEqual(za("web",7,null,16),za("web",7,null,16));
assert.throws(()=>za("catalog"));
assert(za("catalog",42,particles(bin,true),16).every(Number.isFinite));
console.log("ZA plane wave, seed and tracer tests OK");
assert.throws(()=>za("web",42,null,48));
assert.throws(()=>za("web",42,null,32,0));
assert.throws(()=>za("web",42,null,32,NaN));
assert.notDeepEqual(za("web",42,null,16,100),za("web",42,null,16,500));
for(const n of [16,32,64,128]){
  const field=za("web",42,null,n,250);
  assert.equal(field.length,12*n**3);
  assert(field.every(Number.isFinite));
  console.log(n,"grid OK");
}
