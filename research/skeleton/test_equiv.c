/* 非零权重+随机输入等价测试:骨架 vs 朴素参考实现。
   覆盖 1x1 stride>1、普通3x3多输入通道、dw、通道分组。
   参考实现独立按语义写:pad 首层128/其余0,cap 96/末层255。 */
#include "af5_skeleton.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static unsigned rng=12345;
static unsigned rnd(void){rng=rng*1664525u+1013904223u;return rng>>16;}
static void ref_heat(const SkConfig*c,const u8*gray,u8*out){
  static u8 buf[2][65536]; const u8*x=gray; int n=c->win,ci=1;
  for(int l=0;l<c->nlayers;l++){
    const SkLayer*d=c->layers+l; int co=d->co,step=d->stride,side=n/step;
    int cap=(l==c->nlayers-1)?255:96; u8*dest=buf[l&1];
    for(int y=0;y<side;y++)for(int ix=0;ix<side;ix++)
      for(int o=0;o<co;o++){
        int v=c->bias[d->offset+o];
        if(d->k==1){
          const i8*w=c->weights+d->start+ci*o;
          const u8*in=x+(y*step*n+ix*step)*ci;
          for(int k=0;k<ci;k++)v+=in[k]*w[k];
        }else{
          int nch=d->dw?1:ci;
          for(int ch0=0;ch0<nch;ch0++){
            int ch=d->dw?o:ch0;
            const i8*w=c->weights+d->start+(d->dw?o*9:(o*ci+ch0)*9);
            for(int yy=0;yy<3;yy++)for(int xx=0;xx<3;xx++){
              int sy=y*step-1+yy,sx=ix*step-1+xx;
              int val=((unsigned)sy<(unsigned)n&&(unsigned)sx<(unsigned)n)?
                x[(sy*n+sx)*ci+ch]:(l==0?128:0);
              v+=w[yy*3+xx]*val;
            }
          }
        }
        v>>=c->shifts[d->offset+o];
        dest[(y*side+ix)*co+o]=(u8)(v<0?0:(v>cap?cap:v));
      }
    if(l==c->nlayers-1){memcpy(out,dest,side*side*co);return;}
    x=dest;ci=co;n=side;
  }
}
/* 配置A:3x3 ci1 -> dw -> 1x1分组 -> 1x1 stride2(40->20->20->10) */
static const SkLayer LA[]={{0,0,4,3,2,0},{36,4,4,3,1,1},{72,8,8,1,1,0},{104,16,2,1,2,0}};
/* 配置B:普通3x3多通道 ci4->co4,1x1 stride2收尾(40->20->10) */
static const SkLayer LB[]={{0,0,4,3,2,0},{36,4,4,3,1,0},{180,8,3,1,2,0}};
static int run(const SkLayer*L,int nl,int ch,int trials){
  static i8 w[512]; static int bias[64]; static u8 shifts[64];
  static u8 gray[1600],out[400],ref[400],scratch[16384];
  for(int t=0;t<trials;t++){
    for(int i=0;i<512;i++)w[i]=(i8)(rnd()%33-16);
    for(int i=0;i<64;i++){bias[i]=(int)(rnd()%2001)-1000;shifts[i]=6+rnd()%4;}
    for(int i=0;i<1600;i++)gray[i]=(u8)rnd();
    SkConfig c={L,nl,w,bias,shifts,40,ch,100,10,40,80,{12,18,24},{40,56,80},3,8192};
    if(sk_validate(&c)){printf("validate fail\n");return 1;}
    sk_heat(&c,gray,out,scratch); ref_heat(&c,gray,ref);
    if(memcmp(out,ref,100*ch)){printf("MISMATCH trial %d\n",t);return 1;}
  }
  return 0;
}
int main(void){
  if(run(LA,4,2,200)||run(LB,3,3,200))return 1;
  /* validate 拒绝:输出非10x10 / channels不符 / scratch不足 */
  static i8 w[512]={1}; static int bias[64]={0}; static u8 shifts[64]={8};
  SkConfig bad={LA,4,w,bias,shifts,40,5,100,10,40,80,{12,18,24},{40,56,80},3,8192};
  if(!sk_validate(&bad))return 2;
  bad.channels=2; bad.scratch_half=100;
  if(!sk_validate(&bad))return 3;
  printf("PASS equiv nonzero-weight random 400 trials + validate rejects\n");
  return 0;
}
