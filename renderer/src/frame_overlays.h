#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include "camera.h"

namespace frame_overlays {

struct ScreenPoint { float x=0, y=0; bool visible=false; };

inline ScreenPoint project(const Vec3& p, const Mat4& view, const Mat4& proj, int w, int h) {
    const float vx=view.m[0]*p.x+view.m[4]*p.y+view.m[8]*p.z+view.m[12];
    const float vy=view.m[1]*p.x+view.m[5]*p.y+view.m[9]*p.z+view.m[13];
    const float vz=view.m[2]*p.x+view.m[6]*p.y+view.m[10]*p.z+view.m[14];
    const float cx=proj.m[0]*vx+proj.m[4]*vy+proj.m[8]*vz+proj.m[12];
    const float cy=proj.m[1]*vx+proj.m[5]*vy+proj.m[9]*vz+proj.m[13];
    const float cw=proj.m[3]*vx+proj.m[7]*vy+proj.m[11]*vz+proj.m[15];
    if(cw<=1e-5f) return {};
    const float nx=cx/cw, ny=cy/cw;
    return {(nx*.5f+.5f)*w,(1.f-(ny*.5f+.5f))*h,nx>=-1.1f&&nx<=1.1f&&ny>=-1.1f&&ny<=1.1f};
}

inline void pixel(uint8_t* out,int w,int h,int x,int y,uint8_t b,uint8_t g,uint8_t r,float a){
    if(x<0||x>=w||y<0||y>=h)return; uint8_t* p=out+((size_t)y*w+x)*4;
    p[0]=(uint8_t)(p[0]*(1.f-a)+b*a);p[1]=(uint8_t)(p[1]*(1.f-a)+g*a);p[2]=(uint8_t)(p[2]*(1.f-a)+r*a);p[3]=255;
}
inline void line(uint8_t* out,int w,int h,ScreenPoint a,ScreenPoint b,uint8_t cb,uint8_t cg,uint8_t cr,float alpha){
    if(!a.visible||!b.visible)return; const float dx=b.x-a.x,dy=b.y-a.y;const int n=std::max(1,(int)std::ceil(std::max(std::fabs(dx),std::fabs(dy))));
    for(int i=0;i<=n;++i){const float t=(float)i/n;pixel(out,w,h,(int)std::lround(a.x+dx*t),(int)std::lround(a.y+dy*t),cb,cg,cr,alpha);}
}
inline void apply(uint8_t* out,int w,int h,const Mat4& view,const Mat4& proj,const RenderParams& rp,float boxSize){
    if(rp.boxWireframe){
        ScreenPoint q[8]; for(int i=0;i<8;++i)q[i]=project(Vec3{(i&1)?boxSize:0.f,(i&2)?boxSize:0.f,(i&4)?boxSize:0.f},view,proj,w,h);
        const int e[12][2]={{0,1},{0,2},{0,4},{1,3},{1,5},{2,3},{2,6},{4,5},{4,6},{3,7},{5,7},{6,7}};
        for(const auto& edge:e)line(out,w,h,q[edge[0]],q[edge[1]],255,159,45,.55f);
    }
    if(rp.haloMarker){
        const ScreenPoint q=project(rp.halo,view,proj,w,h); if(q.visible){const int radius=11;
            for(int i=0;i<72;++i){const float a=i*6.28318530718f/72.f;pixel(out,w,h,(int)std::lround(q.x+std::cos(a)*radius),(int)std::lround(q.y+std::sin(a)*radius),32,145,255,.9f);}
            line(out,w,h,{q.x-radius-5,q.y,true},{q.x+radius+5,q.y,true},32,145,255,.75f);line(out,w,h,{q.x,q.y-radius-5,true},{q.x,q.y+radius+5,true},32,145,255,.75f);
        }
    }
}
} // namespace frame_overlays
