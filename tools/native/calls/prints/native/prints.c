#include "prints.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void print_lines(const char *text, int count) {
  for (int i = 0; i < count; i++) printf("%s\n", text);
}

void print_at_once(const char *text, int count) {
  size_t length = strlen(text);
  char *all = malloc((length + 1) * (size_t)count), *at = all;
  if (!all) abort();
  for (int i = 0; i < count; i++) {
    memcpy(at, text, length);
    at[length] = '\n';
    at += length + 1;
  }
  fwrite(all, 1, (size_t)(at - all), stdout);
  free(all);
}

void leave(void) { _Exit(0); }
