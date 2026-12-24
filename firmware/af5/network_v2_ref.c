#include "direct.h"
static void block(const signed char* in,signed char* out,int n,int ic,int oc,int stride,const signed char* w,const int *b,const int *s){
 for(int y=0;y<n;y+=stride)for(int x=0;x<n;x+=stride)for(int k=0;k<oc;k++){
  int a=b[k];
  for(int j=-1;j<=1;j++)for(int i=-1;i<=1;i++){
   if((unsigned)(y+j)>=n||(unsigned)(x+i)>=n)continue;
   const signed char* pi=in+((y+j)*n+x+i)*ic;
   const signed char* pw=w+((k*3+j+1)*3+i+1)*ic;
   for(int c=0;c<ic;c++)a+=pi[c]*pw[c];
  }
  a>>=s[k]; *out++=a<0?0:a>127?127:a;
 }
}
static void block_v2(const signed char* in,signed char* out,int n,int ic,int oc,int stride,const signed char* w,const int *b,const int *s){
 int side=stride==2?n>>1:n;
 for(int y=0;y<side;y++)for(int x=0;x<side;x++){
  int cy=y*stride,cx=x*stride;
  for(int k0=0;k0<oc;k0+=4){
   int acc[4]; for(int q=0;q<4;q++)acc[q]=b[k0+q];
   for(int j=-1;j<=1;j++)for(int i=-1;i<=1;i++){
    int sy=cy+j,sx=cx+i;
    if((unsigned)sy>=(unsigned)n||(unsigned)sx>=(unsigned)n)continue;
    const signed char* pi=in+(sy*n+sx)*ic;
    for(int q=0;q<4;q++){
     const signed char* pw=w+(((k0+q)*3+j+1)*3+i+1)*ic;
     int a=acc[q]; for(int c=0;c<ic;c++)a+=pi[c]*pw[c]; acc[q]=a;
    }
   }
   for(int q=0;q<4;q++){int a=acc[q]>>s[k0+q];out[(y*side+x)*oc+k0+q]=a<0?0:a>127?127:a;}
  }
 }
}
signed char IN[1024],A[4096],B[4096]; int SC[4];
void run_old(void){
 block(IN,A,32,1,8,2,w0,b0,s0);block(A,B,16,8,12,2,w1,b1,s1);
 block(B,A,8,12,16,2,w2,b2,s2);block(A,B,4,16,16,1,w3,b3,s3);
 for(int k=0;k<4;k++){int acc=b4[k];for(int i=0;i<256;i++)acc+=B[i]*w4[256*k+i];SC[k]=acc>>s4[k];}
}
void run_v2(void){
 block_v2(IN,A,32,1,8,2,w0,b0,s0);block_v2(A,B,16,8,12,2,w1,b1,s1);
 block_v2(B,A,8,12,16,2,w2,b2,s2);block_v2(A,B,4,16,16,1,w3,b3,s3);
 for(int k=0;k<4;k++){int acc=b4[k];for(int i=0;i<256;i++)acc+=B[i]*w4[256*k+i];SC[k]=acc>>s4[k];}
}
