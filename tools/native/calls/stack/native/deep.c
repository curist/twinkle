#include "deep.h"

#include <stdlib.h>
#include <string.h>

#pragma clang diagnostic ignored "-Winfinite-recursion"

int64_t too_deep(int64_t n) {
  volatile char room[1000];
  room[n % 1000] = (char)n;
  return too_deep(n + 1) + room[n % 1000];
}

int64_t deep(int kilobytes) {
  volatile char room[1024];
  room[kilobytes % 1024] = 1;
  return kilobytes ? deep(kilobytes - 1) + room[kilobytes % 1024] : 0;
}

static int *volatile nowhere;
int touch_nothing(void) { return *nowhere; }

_Noreturn void tw_die(const char *message);
int end_program(void) { tw_die("something is wrong in the middle of a call"); }

// The one who gets them copies them, and nobody frees them: this is a test.
static char *part(const char *from, size_t length) {
  char *new = calloc(length + 1, 1);
  memcpy(new, from, length);
  return new;
}
bool take_apart(const char *text, int64_t at, const char **before, const char **after, const char **repeated) {
  size_t length = strlen(text);
  if (at < 0 || (size_t)at > length) return false;
  *before = part(text, (size_t)at);
  *after = part(text + at, length - (size_t)at);
  char *all = calloc(length * 1000 + 1, 1);
  for (int i = 0; i < 1000; i++) memcpy(all + (size_t)i * length, text, length);
  *repeated = all;
  return true;
}
