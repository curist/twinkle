#include "specimen.h"
#include <stdlib.h>

struct specimen {
  unsigned char data[3];
  const unsigned char *retained;
  size_t count;
};

static int live;
static int closed;

int specimen_open(int mode, specimen **out) {
  *out = NULL;
  if (mode == 2) return 2;
  specimen *s = calloc(1, sizeof(*s));
  if (!s) return 3;
  s->data[0] = 65;
  s->data[1] = 0;
  s->data[2] = 66;
  *out = s;
  live++;
  return mode == 1;
}
void *specimen_data(specimen *s) { return s->data; }
size_t specimen_size(specimen *s) { return sizeof(s->data); }
void specimen_bind(specimen *s, const void *bytes, size_t length) {
  s->retained = bytes;
  s->count = length;
}
int specimen_checksum(specimen *s) {
  int sum = 0;
  for (size_t i = 0; i < s->count; i++) sum += s->retained[i];
  return sum;
}
int specimen_close(specimen *s) {
  int final = specimen_checksum(s);
  free(s);
  live--;
  closed++;
  return final;
}
int specimen_live(void) { return live; }
int specimen_closed(void) { return closed; }
