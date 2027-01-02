// The host functions of @std.net. A part of twinkle_host.h.
#pragma once

#include "twinkle_net.h"

// The number of what was opened as text, or the word for the failure.
static tw_ref tw_opened(int64_t id, const char *failure) {
  if (failure) return tw_new_result(1, tw_new_text(failure));
  char number[24];
  snprintf(number, sizeof number, "%" PRId64, id);
  return tw_new_result(0, tw_new_text(number));
}
static tw_ref host_twinkle_runtime_net_listen(tw_ref host, int64_t port) {
  const char *failure;
  char *name = tw_c_string(host), number[24];
  snprintf(number, sizeof number, "%" PRId64, port);
  int64_t id = tw_net_listen(name, number, &failure);
  free(name);
  return tw_opened(id, failure);
}
static tw_ref host_twinkle_runtime_net_connect(tw_ref host, int64_t port, int64_t ms) {
  const char *failure;
  char *name = tw_c_string(host), number[24];
  snprintf(number, sizeof number, "%" PRId64, port);
  int64_t id = tw_net_connect(name, number, ms, &failure);
  free(name);
  return tw_opened(id, failure);
}
static int64_t host_twinkle_runtime_net_port(int64_t id) { return tw_net_port(id); }
static int64_t host_twinkle_runtime_net_accept(int64_t id) { return tw_net_accept(id); }
static tw_ref host_twinkle_runtime_net_read(int64_t id, int64_t most, int64_t ms) {
  const char *failure;
  size_t length;
  char *bytes = tw_net_read(id, most, ms, &length, &failure);
  if (failure) return tw_new_result(1, tw_new_text(failure));
  tw_ref r = tw_new_result(0, tw_new_bytes(bytes, length));
  free(bytes);
  return r;
}
static tw_ref host_twinkle_runtime_net_write(int64_t id, tw_ref bytes, int64_t ms) {
  const char *from = bytes ? (const char *)((tw_byte_array *)bytes)->at : "";
  const char *failure = tw_net_write(id, from, bytes ? (size_t)TW_LENGTH(bytes) : 0, ms);
  return tw_new_text(failure ? failure : "");
}
static void host_twinkle_runtime_net_stop(int64_t id) { tw_net_close(id); }
static void host_twinkle_runtime_net_close(int64_t id) { tw_net_close(id); }
