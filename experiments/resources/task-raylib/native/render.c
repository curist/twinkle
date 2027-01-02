#include "render.h"
#include "raylib.h"
#include <pthread.h>
#include <stdlib.h>

enum { LOAD_TEXTURE=1, LOAD_TARGET, FRAME, DROP, LIVE, FRAMES, CLOSE };
struct asset {
    int kind; Color color; Texture texture; RenderTexture target;
};
struct render {
    pthread_t thread, gl_thread;
    pthread_mutex_t submit, lock;
    pthread_cond_t wake, done;
    int ready, cmd, result, shade, live, max_live, drops, frames, dispatched;
    asset *a, *b, *c, *loaded;
};
static int final_drops, final_frames, final_max_live, final_dispatched;

static int same_color(Color a, Color b) {
    return a.r == b.r && a.g == b.g && a.b == b.b && a.a == b.a;
}
static void count_load(render *r) {
    r->live++;
    if (r->max_live < r->live) r->max_live = r->live;
}
static void *thread_main(void *arg) {
    render *r = arg;
    r->gl_thread = pthread_self();
    SetTraceLogLevel(LOG_WARNING);
    SetConfigFlags(FLAG_WINDOW_HIDDEN);
    InitWindow(64, 32, "Task resource spike");
    pthread_mutex_lock(&r->lock);
    r->ready = IsWindowReady() ? 1 : -1;
    pthread_cond_broadcast(&r->done);
    if (r->ready < 0) {
        pthread_mutex_unlock(&r->lock);
        return NULL;
    }
    for (;;) {
        while (!r->cmd) pthread_cond_wait(&r->wake, &r->lock);
        int stop = 0;
        r->result = 0;
        r->loaded = NULL;
        if (!pthread_equal(pthread_self(), r->gl_thread)) abort();
        switch (r->cmd) {
        case LOAD_TEXTURE: {
            // Negative shade deliberately uses a nonexistent image path to exercise real failure.
            Image image = r->shade < 0 ? LoadImage("/__twinkle_raylib_missing_asset__.png") :
                GenImageColor(16, 16, r->shade == 0 ? BLUE : RED);
            if (!IsImageValid(image)) { if (image.data) UnloadImage(image); break; }
            asset *a = calloc(1, sizeof(*a));
            if (!a) { UnloadImage(image); break; }
            a->kind = LOAD_TEXTURE;
            a->color = r->shade == 0 ? BLUE : RED;
            a->texture = LoadTextureFromImage(image);
            UnloadImage(image);
            if (!IsTextureValid(a->texture)) { if (a->texture.id) UnloadTexture(a->texture); free(a); break; }
            r->loaded = a; count_load(r);
            break;
        }
        case LOAD_TARGET: {
            asset *a = calloc(1, sizeof(*a));
            if (!a) break;
            a->kind = LOAD_TARGET;
            a->target = LoadRenderTexture(32,16);
            if (!IsRenderTextureValid(a->target)) { if (a->target.id) UnloadRenderTexture(a->target); free(a); break; }
            r->loaded = a; count_load(r);
            break;
        }
        case FRAME: {
            if (r->a->kind != LOAD_TEXTURE || r->b->kind != LOAD_TEXTURE ||
                r->c->kind != LOAD_TARGET) abort();
            RenderTexture target = r->c->target;
            BeginTextureMode(target);
            ClearBackground(BLACK);
            DrawTexture(r->a->texture, 0,0, WHITE);
            DrawTexture(r->b->texture, 16,0, WHITE);
            EndTextureMode();
            Image pixels = LoadImageFromTexture(target.texture);
            if (IsImageValid(pixels)) {
                r->result = same_color(GetImageColor(pixels, 4,4), r->a->color) &&
                            same_color(GetImageColor(pixels, 20,4), r->b->color);
                UnloadImage(pixels);
            }
            BeginDrawing();
            ClearBackground(BLACK);
            DrawTextureRec(target.texture, (Rectangle){0,0,32,-16}, (Vector2){0,0}, WHITE);
            EndDrawing();
            r->frames++;
            break;
        }
        case DROP:
            if (r->a->kind == LOAD_TEXTURE) UnloadTexture(r->a->texture);
            else UnloadRenderTexture(r->a->target);
            free(r->a); r->drops++; r->live--;
            break;
        case LIVE: r->result = r->live; break;
        case FRAMES: r->result = r->frames; break;
        case CLOSE:
            if (r->live) { r->result = 1; break; }
            CloseWindow(); stop = 1; break;
        default: abort();
        }
        r->cmd = 0;
        pthread_cond_signal(&r->done);
        if (stop) break;
    }
    pthread_mutex_unlock(&r->lock);
    return NULL;
}
static void destroy(render *r) {
    pthread_cond_destroy(&r->wake);
    pthread_cond_destroy(&r->done);
    pthread_mutex_destroy(&r->lock);
    pthread_mutex_destroy(&r->submit);
    free(r);
}
render *render_open(void) {
    render *r = calloc(1,sizeof(*r));
    if (!r) return NULL;
    pthread_mutex_init(&r->submit, NULL);
    pthread_mutex_init(&r->lock, NULL);
    pthread_cond_init(&r->wake, NULL);
    pthread_cond_init(&r->done, NULL);
    if (pthread_create(&r->thread,NULL,thread_main,r) != 0) { destroy(r); return NULL; }
    pthread_mutex_lock(&r->lock);
    while (!r->ready) pthread_cond_wait(&r->done,&r->lock);
    int ready = r->ready;
    pthread_mutex_unlock(&r->lock);
    if (ready < 0) { pthread_join(r->thread, NULL); destroy(r); return NULL; }
    return r;
}
static int call(render *r, int cmd, int shade, asset *a, asset *b, asset *c, asset **out) {
    pthread_mutex_lock(&r->submit);
    pthread_mutex_lock(&r->lock);
    if (!pthread_equal(pthread_self(), r->gl_thread)) r->dispatched++;
    r->cmd = cmd; r->shade = shade; r->a = a; r->b = b; r->c = c;
    pthread_cond_signal(&r->wake);
    while (r->cmd) pthread_cond_wait(&r->done,&r->lock);
    int result = r->result;
    if (out) *out = r->loaded;
    pthread_mutex_unlock(&r->lock);
    pthread_mutex_unlock(&r->submit);
    return result;
}
asset *render_texture(render *r, int shade) {
    asset *a = NULL; call(r,LOAD_TEXTURE,shade,NULL,NULL,NULL,&a); return a;
}
asset *render_target(render *r) {
    asset *a = NULL; call(r,LOAD_TARGET,0,NULL,NULL,NULL,&a); return a;
}
int render_frame(render *r, asset *root, asset *scene, asset *target) {
    return call(r,FRAME,0,root,scene,target,NULL);
}
void render_drop(render *r, asset *a) { call(r,DROP,0,a,NULL,NULL,NULL); }
int render_live(render *r) { return call(r,LIVE,0,NULL,NULL,NULL,NULL); }
int render_frames(render *r) { return call(r,FRAMES,0,NULL,NULL,NULL,NULL); }
int render_close(render *r) {
    // Failed close leaves the context (and worker) alive.
    if (call(r,CLOSE,0,NULL,NULL,NULL,NULL)) return 1;
    pthread_join(r->thread,NULL);
    final_drops=r->drops; final_frames=r->frames;
    final_max_live=r->max_live; final_dispatched=r->dispatched;
    destroy(r);
    return 0;
}
int render_final_drops(void) { return final_drops; }
int render_final_frames(void) { return final_frames; }
int render_final_max_live(void) { return final_max_live; }
int render_final_dispatched(void) { return final_dispatched; }
