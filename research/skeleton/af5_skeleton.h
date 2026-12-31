/* 通用小模型骨架：类别无关，人脸已剥离。
   方向模型（car/animal/bird/...）填权重与门槛。 */
#ifndef SKELETON_H
#define SKELETON_H
typedef unsigned char u8;
typedef signed char i8;
typedef unsigned int u32;

/* 层描述：start=权重偏移 offset=bias/shift偏移
   co=输出通道 k=核 stride=步长 dw=深度层 */
typedef struct { u32 start, offset; u8 co, k, stride, dw; } SkLayer;

/* 类别配置：每个方向一份，机型表×速度档合并 */
typedef struct {
  const SkLayer *layers; int nlayers;
  const i8 *weights; const int *bias;
  const u8 *shifts;
  int win;          /* 热图窗边长，如 40/64/96 */
  int channels;     /* 输出通道=类别+关键点 */
  int score_gate;   /* 登记门，配迟滞 */
  int score_hyst;   /* 迟滞带宽 */
  int width_lo, width_hi; /* 确认宽度窗 */
  int rounds[3];    /* 补搜轮，如 12/18/24 */
  int radii[3];     /* 补搜半径 */
  int patrol_every; /* 巡检间隔帧：6/3/1 三档，须>=1 */
  int scratch_half; /* 双缓冲半区字节，须>=最大层输出 */
} SkConfig;

/* 返回码：0 机内优先 1 补搜命中 2 模板接管
   3 双尺度独立确认 */
enum { SK_STOCK=0, SK_RESCUE=1, SK_FOLLOW=2, SK_CONFIRM=3 };

typedef struct {
  int age, attempt, locked, used;
  int fx, fy, fw;      /* 接管框 */
  short tmpl[49];      /* 7x7 中心化模板(可负) */
  int follow_until;
} SkState;

void sk_reset(SkState *s);
/* 热图推理：gray win*win -> out 恰 100*channels 字节
   (10x10xchannels);scratch 须 >=2*scratch_half。
   调用前须 sk_validate()==0,否则输出尺寸不保证。 */
void sk_heat(const SkConfig *c, const u8 *gray, u8 *out, u8 *scratch);
/* 模板距离：部分和剪枝，>=best 提前停 */
int sk_tmpl_dist(const u8 *patch, const short *tmpl, int best);
/* 配置校验:0=ok 负数=错误码(层表/步长/核/通道) */
int sk_validate(const SkConfig *c);
/* 常开低频巡检调度：机内有主体不干扰；
   无主体时按 patrol_every 帧巡检一轮热图，
   命中登记（迟滞门），连续命中升级补搜；
   连丢超时解锁重排。速度三档只改参数。 */
typedef struct {
  int frame;        /* 帧计数 */
  int miss_streak;  /* 机内连续无主体帧 */
  int hit_streak;   /* 巡检连续命中 */
  int armed;        /* 已登记待确认 */
} SkPatrol;

static inline int sk_patrol_due(const SkConfig*c,SkPatrol*p,int stock_has){
  p->frame++;
  if(stock_has){p->miss_streak=0;p->hit_streak=0;p->armed=0;return 0;}
  p->miss_streak++;
  return c->patrol_every>0 && (p->frame % c->patrol_every)==0;
}
/* 巡检分数判定：>=gate+ hyst 登记，
   <gate-hyst 撤销，带内保持（防临界抖动） */
static inline int sk_patrol_score(const SkConfig*c,SkPatrol*p,int score){
  if(score>=c->score_gate+c->score_hyst){p->hit_streak++;p->armed=1;}
  else if(score<c->score_gate-c->score_hyst){p->hit_streak=0;p->armed=0;}
  return p->armed && p->hit_streak>=2;
}

#endif
