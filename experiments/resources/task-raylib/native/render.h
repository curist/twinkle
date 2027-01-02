#pragma once
typedef struct render render;
typedef struct asset asset;
render *render_open(void);
asset *render_texture(render *r, int shade);
asset *render_target(render *r);
int render_frame(render *r, asset *root, asset *scene, asset *target);
void render_drop(render *r, asset *a);
int render_live(render *r);
int render_frames(render *r);
int render_close(render *r); // returns 1 without closing if assets remain
int render_final_drops(void);
int render_final_frames(void);
int render_final_max_live(void);
int render_final_dispatched(void);
