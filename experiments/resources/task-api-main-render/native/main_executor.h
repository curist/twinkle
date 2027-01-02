#pragma once
#include <stdint.h>
int main_executor_available(void);
int main_render_open(int64_t context);
int main_render_close(int64_t context);
int main_render_acquire(int64_t context, int64_t key, int kind, int shade);
int main_render_replace(int64_t context, int64_t key, int shade);
int main_render_drop(int64_t context, int64_t key);
int main_render_live(int64_t context);
int main_render_valid(int64_t context, int64_t key, int generation);
int main_render_frame(int64_t context,
  int64_t a, int ga, int64_t b, int gb, int64_t t, int gt);
int main_render_stat(int which);
