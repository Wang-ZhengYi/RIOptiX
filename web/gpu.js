"use strict";
function renderer(canvas){
  const gl=canvas.getContext("webgl2",{alpha:false,antialias:false,depth:false,powerPreference:"high-performance"});
  if(!gl)throw Error("需要启用 WebGL 2");
  function program(v,f){
    const p=gl.createProgram();
    for(const [stage,src] of [[gl.VERTEX_SHADER,v],[gl.FRAGMENT_SHADER,f]]){
      const s=gl.createShader(stage);
      gl.shaderSource(s,"#version 300 es\nprecision highp float;\n"+src);
      gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(p,s);
    }
    gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));
    return p;
  }
  const points=program(`
    layout(location=0) in vec4 orbit;
    layout(location=1) in vec4 meta;
    layout(location=2) in vec4 pop;
    uniform mat3 basis;
    uniform vec3 target;
    uniform vec4 camera;
    uniform vec4 flux;
    uniform vec2 growth;
    out vec4 color;
    void main(){
      float k=meta.w;
      float t=orbit.z+mix(meta.z,meta.y,camera.w)*camera.z;
      float b=orbit.w;
      vec2 a=orbit.xy*vec2(cos(t),sin(t));
      vec2 p=mat2(cos(b),sin(b),-sin(b),cos(b))*a;
      vec3 world=k==4.?orbit.xyz:vec3(p.x,meta.x,p.y);
      if(k==5.){
        world=2.*fract(orbit.xyz+.5+growth.x*meta.xyz)-1.;
        if(abs(world.z)>growth.y){gl_Position=vec4(2.,2.,2.,1.);gl_PointSize=1.;color=vec4(0.);return;}
      }
      vec3 v=basis*(world-target);
      float d=camera.x-v.z;
      float scale=camera.y/max(.01,d);
      gl_Position=vec4(v.xy*vec2(1.9*flux.w,1.9),0.,d);
      float size=clamp(1.6+pop.y*.7+scale*.001,1.8,7.);
      vec3 star=mix(vec3(1.,.66,.39),vec3(.28,.54,1.),pop.x);
      color=vec4(star*pop.y*.52*flux.x,0.);
      if(k==5.){
        size=clamp(1.8+scale*.007,2.,14.);
        color=vec4(.048,.16,.34,0.);
      }else if(k==4.){
        size=clamp(2.+scale*.005,2.,20.);
        color=vec4(.17,.43,.83,0.)*pop.y*.48;
      }else if(k>0.){
        float radius=(k==1.?.092:k==2.?.046:.023)*(.35+pop.z);
        float projected=scale*radius;
        size=clamp(projected,2.,192.);
        float weight=pop.y*min(1.,projected*projected/(size*size));
        if(k==1.) color=vec4(.009,.022,.047,.003)*flux.y*weight;
        if(k==2.) color=vec4(0.,0.,0.,.19)*flux.z*weight;
        if(k==3.) color=vec4(.3,.026,.052,0.)*flux.y*weight*(.55+.45*sin(camera.z*.42+pop.w*6.28));
      }
      gl_PointSize=size;
    }`,`
    in vec4 color;
    out vec4 result;
    void main(){
      vec2 q=gl_PointCoord*2.-1.;
      float r=dot(q,q);
      result=color*max(0.,exp(-4.8*r)-.00823);
    }`);
  const resolve=program(`
    out vec2 uv;
    void main(){
      uv=vec2(float((gl_VertexID<<1)&2),float(gl_VertexID&2));
      gl_Position=vec4(uv*2.-1.,0.,1.);
    }`,`
    in vec2 uv;
    uniform sampler2D imageTex;
    uniform vec4 grade;
    out vec4 result;
    void main(){
      vec4 s=texture(imageTex,uv);
      vec3 rgb=s.rgb*exp(-s.a*vec3(.72,1.,1.4))*exp2(grade.x)*grade.yzw;
      result=vec4(pow(rgb/(1.+rgb),vec3(.55))+vec3(.009,.017,.034),1.);
    }`);
  const loc=(p,n)=>gl.getUniformLocation(p,n);
  const [basis,target,camera,flux]=["basis","target","camera","flux"].map(n=>loc(points,n));
  const grade=loc(resolve,"grade");
  const growth=loc(points,"growth");
  const tex=gl.createTexture(),fb=gl.createFramebuffer();
  const hdr=gl.getExtension("EXT_color_buffer_float")||gl.getExtension("EXT_color_buffer_half_float");
  gl.bindTexture(gl.TEXTURE_2D,tex);
  for(const param of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])
    gl.texParameteri(gl.TEXTURE_2D,param,gl.NEAREST);
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
  for(let i=0;i<3;i++){
    gl.enableVertexAttribArray(i);
    gl.vertexAttribPointer(i,4,gl.FLOAT,false,48,16*i);
  }
  gl.blendFunc(gl.ONE,gl.ONE);
  let count,w,h;
  return {
    upload(data){
      count=data.length/12;
      gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);
    },
    draw(m,pos,d,time,dm,s){
      gl.bindFramebuffer(gl.FRAMEBUFFER,fb);
      if(w!==canvas.width||h!==canvas.height){
        w=canvas.width;h=canvas.height;
        gl.viewport(0,0,w,h);
        gl.texImage2D(gl.TEXTURE_2D,0,hdr?gl.RGBA16F:gl.RGBA8,w,h,0,gl.RGBA,hdr?gl.HALF_FLOAT:gl.UNSIGNED_BYTE,null);
        gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,tex,0);
        if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error("帧缓冲创建失败");
      }
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.enable(gl.BLEND);
      gl.useProgram(points);
      gl.uniformMatrix3fv(basis,false,m);
      gl.uniform3fv(target,pos);
      gl.uniform4f(camera,d,.95*h,time,+dm);
      gl.uniform2f(growth,s.growth,s.slice);
      gl.uniform4f(flux,s.stars,s.gas,s.dust,h/w);
      gl.drawArrays(gl.POINTS,0,count);
      gl.disable(gl.BLEND);
      gl.bindFramebuffer(gl.FRAMEBUFFER,null);
      gl.useProgram(resolve);
      gl.uniform4f(grade,s.ev,s.r,s.g,s.b);
      gl.drawArrays(gl.TRIANGLES,0,3);
    }
  };
}
