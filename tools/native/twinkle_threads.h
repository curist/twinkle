// What belongs to a thread that runs code of the program, whichever task has its turn there.
#pragma once

#include "twinkle.h"

struct tw_thread {
  void *loop; // where its loop stopped (twinkle_loop.c)
  void (*last_function)(void); // for `tw_run_on_new_stack`
  // For the address sanitizer, which has to know about each switch.
  void *loop_sanitizer;
  const void *loop_stack;
  size_t loop_stack_size;
};
