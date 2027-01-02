#pragma once
#include <stddef.h>

typedef struct specimen specimen;

// mode 0: success; mode 1: allocated output plus error; mode 2: null output plus error.
int specimen_open(int mode, specimen **out);
void *specimen_data(specimen *s);
size_t specimen_size(specimen *s);
void specimen_bind(specimen *s, const void *bytes, size_t length);
int specimen_checksum(specimen *s);
// Reads the retained pointer one last time before consuming the handle.
int specimen_close(specimen *s);
int specimen_live(void);
int specimen_closed(void);
