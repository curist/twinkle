// Connections over TCP. twinkle_net.c has them, and only programs that use them. Nothing here knows of objects. For the
// host functions of @std.net see twinkle_host_net.h.
//
// A listener or a connection is a number that is never given out twice. `failure` is null if it went well, "closed" or
// "timeout", or the name of an error of the system, as JavaScript has it. Times are in milliseconds, for the whole call.
#pragma once

#include "twinkle.h"

// `host` and `port` are texts, and `port` is a number in it. 0 with a failure.
int64_t tw_net_listen(const char *host, const char *port, const char **failure);
int64_t tw_net_connect(const char *host, const char *port, int64_t ms, const char **failure);
int64_t tw_net_port(int64_t listener);
// 0 when the listener is stopped.
int64_t tw_net_accept(int64_t listener);
// Memory that the caller frees, or null with a failure. No bytes mean that the other side sends no more.
char *tw_net_read(int64_t connection, int64_t most, int64_t ms, size_t *length, const char **failure);
// Looks at `bytes` only before it lets other tasks go on.
const char *tw_net_write(int64_t connection, const char *bytes, size_t length, int64_t ms);
// Of a listener or a connection. Does nothing the second time.
void tw_net_close(int64_t id);
