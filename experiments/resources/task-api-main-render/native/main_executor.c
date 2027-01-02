#define _GNU_SOURCE
#include "main_executor.h"
#include "raylib.h"
#include <pthread.h>
#include <unistd.h>
#include <sys/syscall.h>
#include <stdlib.h>
#include <stdio.h>

// Twinkle's generated entry is renamed by -Dmain=twinkle_spike_main.
// The true process main thread pumps native graphics commands; the Twinkle
// runtime runs on a worker and exits the process normally after its own work.
#undef main
extern int twinkle_spike_main(int, char **);
struct launch { int argc; char **argv; };
static void *twinkle_entry(void *p) {
  struct launch *args = p;
  int status = twinkle_spike_main(args->argc, args->argv);
  exit(status);
}

enum { OPEN=1, CLOSE, ACQUIRE, REPLACE, DROP, LIVE, VALID, FRAME, STAT, PING };
enum { TEXTURE=1, TARGET };
typedef struct asset {
  int64_t key;
  int generation, kind;
  Color color;
  Texture texture;
  RenderTexture target;
  struct asset *next;
} asset;
typedef struct request {
  int op, kind, shade, gens[3], which, result;
  int64_t context, keys[3];
} request;

// Main-thread-only registry. Other threads send IDs, never native pointers.
static int64_t active_context;
static asset *assets;
static int drops, frames, peak, live, dispatches, main_checks, partials;
static pthread_t real_main;
static pthread_mutex_t submit = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t wake = PTHREAD_COND_INITIALIZER;
static pthread_cond_t done = PTHREAD_COND_INITIALIZER;
static request pending;

static int same_color(Color a, Color b) {
  return a.r==b.r && a.g==b.g && a.b==b.b && a.a==b.a;
}
static asset *lookup(int64_t key) {
  for (asset *a=assets; a; a=a->next) if (a->key==key) return a;
  return NULL;
}
static asset *lookup_generation(int64_t key, int gen) {
  asset *a=lookup(key);
  return a && a->generation==gen ? a : NULL;
}
static void unload(asset *a) {
  if (a->kind==TEXTURE) UnloadTexture(a->texture);
  else UnloadRenderTexture(a->target);
  free(a); drops++; live--;
}
static void track(asset *a) {
  a->next=assets; assets=a; live++;
  if (peak<live) peak=live;
}
static void drop_key(int64_t key) {
  asset **p=&assets;
  while (*p && (*p)->key!=key) p=&(*p)->next;
  if (*p) { asset *a=*p; *p=a->next; unload(a); }
}
static asset *create(int64_t key, int kind, int shade, int generation) {
  asset *a=calloc(1,sizeof(*a));
  if (!a) return NULL;
  a->key=key; a->generation=generation; a->kind=kind;
  if (kind==TEXTURE) {
    Image im=shade<0 ? LoadImage("/__twinkle_missing_api_asset__.png") :
      GenImageColor(16,16,shade==0 ? BLUE : RED);
    if (!IsImageValid(im)) { if (im.data) UnloadImage(im); free(a); return NULL; }
    a->color=shade==0 ? BLUE : RED;
    a->texture=LoadTextureFromImage(im); UnloadImage(im);
    if (!IsTextureValid(a->texture)) {
      if (a->texture.id) UnloadTexture(a->texture);
      free(a); return NULL;
    }
  } else if (kind==TARGET) {
    a->target=LoadRenderTexture(32,16);
    if (!IsRenderTextureValid(a->target)) {
      if (a->target.id) UnloadRenderTexture(a->target);
      free(a); return NULL;
    }
  } else { free(a); return NULL; }
  return a;
}
static int draw(request *r) {
  asset *a=lookup_generation(r->keys[0],r->gens[0]);
  asset *b=lookup_generation(r->keys[1],r->gens[1]);
  asset *t=lookup_generation(r->keys[2],r->gens[2]);
  if (!a || !b || !t) return -1;
  if (a->kind!=TEXTURE || b->kind!=TEXTURE || t->kind!=TARGET) return -1;
  BeginTextureMode(t->target); ClearBackground(BLACK);
  DrawTexture(a->texture,0,0,WHITE); DrawTexture(b->texture,16,0,WHITE);
  EndTextureMode();
  Image px=LoadImageFromTexture(t->target.texture);
  int correct=0;
  if (IsImageValid(px)) {
    correct=same_color(GetImageColor(px,4,4),a->color) &&
            same_color(GetImageColor(px,20,4),b->color);
    UnloadImage(px);
  }
  BeginDrawing(); ClearBackground(BLACK);
  DrawTextureRec(t->target.texture,(Rectangle){0,0,32,-16},(Vector2){0,0},WHITE);
  EndDrawing(); frames++;
  return correct;
}
static int serve(request *r) {
  // Independently check actual Linux process-main identity every command.
  if (!pthread_equal(pthread_self(),real_main) || syscall(SYS_gettid)!=getpid())
    abort();
  main_checks++;
  if (r->op==STAT) {
    switch(r->which) {
      case 0: return drops; case 1: return frames; case 2: return peak;
      case 3: return dispatches; case 4: return main_checks; case 5: return partials;
      case 6: return live; case 7: return active_context!=0;
      default: return -1;
    }
  }
  if (r->op==PING) return 1;
  if (r->op==OPEN) {
    if (active_context) return 0;
    SetTraceLogLevel(LOG_WARNING); SetConfigFlags(FLAG_WINDOW_HIDDEN);
    InitWindow(64,32,"TaskContext + main Executor");
    if (!IsWindowReady()) return 0;
    active_context=r->context;
    return 1;
  }
  if (r->context!=active_context || !active_context)
    return (r->op==DROP || r->op==CLOSE || r->op==VALID) ? 0 : -1;
  switch (r->op) {
    case CLOSE:
      if (live) return 1;
      CloseWindow(); active_context=0; return 0;
    case ACQUIRE: {
      if (lookup(r->keys[0])) return 0;
      asset *a=create(r->keys[0],r->kind,r->shade,1);
      if (!a) return 0;
      track(a); // C records the allocation before returning to Twinkle.
      if (r->shade==2) { partials++; return -2; } // deliberate allocated-output error.
      return 1;
    }
    case REPLACE: {
      asset *old=lookup(r->keys[0]);
      int generation=old ? old->generation+1 : 1;
      asset *a=create(r->keys[0],TEXTURE,r->shade,generation);
      if (!a) return 0; // failed replacement preserves old generation.
      if (old) {
        // Count the brief overlap; replace the old generation within this command.
        live++;
        if (peak<live) peak=live;
        asset **p=&assets;
        while (*p!=old) p=&(*p)->next;
        a->next=old->next; *p=a;
        unload(old);
      } else track(a);
      return generation;
    }
    case DROP: drop_key(r->keys[0]); return 0;
    case LIVE: return live;
    case VALID: return lookup_generation(r->keys[0],r->gens[0])!=NULL;
    case FRAME: return draw(r);
    default: abort();
  }
}
static int call(request r) {
  pthread_mutex_lock(&submit); pthread_mutex_lock(&mutex);
  if (pthread_equal(pthread_self(),real_main)) abort();
  dispatches++;
  pending=r;
  pthread_cond_signal(&wake);
  while (pending.op) pthread_cond_wait(&done,&mutex);
  int result=pending.result;
  pthread_mutex_unlock(&mutex); pthread_mutex_unlock(&submit);
  return result;
}
int main_executor_available(void) { return call((request){.op=PING}); }
int main_render_open(int64_t c) { return call((request){.op=OPEN,.context=c}); }
int main_render_close(int64_t c) { return call((request){.op=CLOSE,.context=c}); }
int main_render_acquire(int64_t c,int64_t key,int kind,int shade) {
  return call((request){.op=ACQUIRE,.context=c,.keys={key},.kind=kind,.shade=shade});
}
int main_render_replace(int64_t c,int64_t key,int shade) {
  return call((request){.op=REPLACE,.context=c,.keys={key},.shade=shade});
}
int main_render_drop(int64_t c,int64_t key) {
  return call((request){.op=DROP,.context=c,.keys={key}});
}
int main_render_live(int64_t c) { return call((request){.op=LIVE,.context=c}); }
int main_render_valid(int64_t c,int64_t key,int gen) {
  return call((request){.op=VALID,.context=c,.keys={key},.gens={gen}});
}
int main_render_frame(int64_t c,int64_t a,int ga,int64_t b,int gb,int64_t t,int gt) {
  return call((request){.op=FRAME,.context=c,.keys={a,b,t},.gens={ga,gb,gt}});
}
int main_render_stat(int which) { return call((request){.op=STAT,.which=which}); }

int process_entry(int argc, char **argv) __asm__("main");
int process_entry(int argc, char **argv) {
  real_main=pthread_self();
  if (syscall(SYS_gettid)!=getpid()) return 2;
  struct launch args={.argc=argc,.argv=argv};
  pthread_t worker;
  if (pthread_create(&worker,NULL,twinkle_entry,&args)!=0) return 3;
  pthread_mutex_lock(&mutex);
  for (;;) {
    while (!pending.op) pthread_cond_wait(&wake,&mutex);
    pending.result=serve(&pending);
    pending.op=0;
    pthread_cond_signal(&done);
  }
}
