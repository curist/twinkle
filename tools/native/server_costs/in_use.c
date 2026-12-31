// ── For cost_check.py, which adds this to a copy of twinkle_heap.c ──

// A function that a program calls cannot collect itself: it runs on another stack than the program. So it asks for a collection at the next allocation that needs
// new room.
void tw_ask_to_collect(void) {
  stats.most_used = 0;
  options.every_range = true;
}

int64_t tw_in_use(void) {
  if (stats.most_used) options.every_range = false;
  return (int64_t)stats.most_used;
}
