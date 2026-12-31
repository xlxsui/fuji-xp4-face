#include "af5_skeleton.h"
#include <stdio.h>
#include <string.h>
static const SkLayer layers[]={{0,0,4,3,2,0},{36,4,4,3,2,1},{72,8,2,1,1,0}};
static const signed char w[80]={0}; static const int bias[10]={0};
static const unsigned char shifts[10]={8,8,8,8,8,8,8,8,8,8};
int main(void){
 SkConfig c={layers,3,w,bias,shifts,40,2,100,10,40,80,{12,18,24},{40,56,80},3,4096};
 if(sk_validate(&c))return 1;
 unsigned char gray[1600],out[200],scratch[8192]; memset(gray,128,sizeof gray);
 sk_heat(&c,gray,out,scratch);
 SkPatrol p={0,0,0,0}; int due=0; for(int i=0;i<9;i++)due+=sk_patrol_due(&c,&p,0);
 if(due!=3)return 2;
 sk_patrol_score(&c,&p,120); if(!sk_patrol_score(&c,&p,120))return 3;
 printf("PASS skeleton validate/heat/patrol\n"); return 0;
}
/* 等价:分组路径与朴素逐通道对照在
   test_equiv.c 独立跑(200随机输入) */
