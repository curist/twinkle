
// ── For cost_check.py, which adds this to a copy of twinkle_heap.c ──

int64_t tw_measure_in_use(void) {
  stats.most_used = 0;
  size_t size = 64;
  void *at;
  // Null if another thread collected meanwhile.
  while (!(at = collect_and_allocate(size))) {}
  // Nobody wants this room, and what is left in it is no object.
  TW_STATE->room.next = at;
  return (int64_t)stats.most_used;
}
