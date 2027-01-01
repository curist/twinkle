// Connections over TCP, with sockets as POSIX has them. They do what tools/js_runtime/node_net.mjs does for Wasm.
//
// No socket ever blocks. Each call first tries what it wants, and if the system has nothing for it, the task waits in
// twinkle_wait.c and tries again. So it is in no hurry to know why it goes on, and a socket that was closed in the meantime is one that
// `find` does not find any more.
//
// The lock of the scheduler is for all that is known here about connections. Calls of the system with a socket are made without it. In
// the meantime another task can close the connection, and the system could give the same number to the next one. So the last one who
// is still busy with the socket closes it (`users`).
//
// Every call that can wait lets others go on, also if it need not wait. A task whose other side always
// has more would keep them from their turn otherwise, and it is so in JavaScript.
//
// The one thing that blocks is looking up the name of a host. Threads do that, which know only `struct lookup`.
#include "twinkle_net.h"
#include "twinkle_files.h"
#include "twinkle_threads.h"
#include "twinkle_wait.h"

#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

// The most that one read gives. JavaScript has the same.
#define MOST_AT_ONCE ((int64_t)64 << 10)
// Lookups at the same time. Others wait for one of them to end.
#define MOST_THREADS 16
// If the program has too many files open, a listener tries again after so long.
#define REST_MS 100

static void *resized(void *old, size_t size) {
  void *p = realloc(old, size ? size : 1);
  if (!p) tw_die("the system has no more memory");
  return p;
}
static void *memory(size_t size) {
  tw_need_room();
  return resized(0, size);
}

static const char *name_of(int error) {
  static const struct {
    int error;
    const char *name;
  } known[] = {
      {EACCES, "EACCES"},
      {EADDRINUSE, "EADDRINUSE"},
      {EADDRNOTAVAIL, "EADDRNOTAVAIL"},
      {EAFNOSUPPORT, "EAFNOSUPPORT"},
      {EAGAIN, "EAGAIN"},
      {ECONNABORTED, "ECONNABORTED"},
      {ECONNREFUSED, "ECONNREFUSED"},
      {ECONNRESET, "ECONNRESET"},
      {EHOSTDOWN, "EHOSTDOWN"},
      {EHOSTUNREACH, "EHOSTUNREACH"},
      {EINVAL, "EINVAL"},
      {EMFILE, "EMFILE"},
      {ENETDOWN, "ENETDOWN"},
      {ENETUNREACH, "ENETUNREACH"},
      {ENFILE, "ENFILE"},
      {ENOBUFS, "ENOBUFS"},
      {ENOTCONN, "ENOTCONN"},
      {EPERM, "EPERM"},
      {EPIPE, "EPIPE"},
      {ETIMEDOUT, "ETIMEDOUT"},
  };
  for (size_t i = 0; i < sizeof known / sizeof *known; i++) {
    if (known[i].error == error) return known[i].name;
  }
  return "EUNKNOWN";
}

// ── Listeners and connections ─────────────────────────────────────────────────────────────

struct open {
  struct tw_source source;
  bool listens, is_closed;
  uint32_t users; // calls of the system with this socket right now
};
// The number of one is that of its slot, from 1, and in the upper half how often the slot was used before.
static struct slot {
  struct open *open; // null if it is free
  uint32_t used_before, next_free;
} *slots;
static uint32_t slot_count, slot_room, free_slot;

static int64_t add(struct open *o) {
  tw_lock_tasks();
  if (!free_slot) {
    if (slot_count == slot_room) {
      slot_room = slot_room ? 2 * slot_room : 16;
      slots = resized(slots, slot_room * sizeof *slots);
    }
    slots[slot_count++] = (struct slot){0};
    free_slot = slot_count;
  }
  uint32_t n = free_slot;
  struct slot *s = &slots[n - 1];
  free_slot = s->next_free;
  s->open = o;
  int64_t id = (int64_t)((uint64_t)s->used_before << 32 | n);
  tw_unlock_tasks();
  return id;
}
// Null if it is closed. From here on up to `leave`, all of this is for who has the lock.
static struct open *find(int64_t id) {
  tw_check_tasks();
  uint32_t n = (uint32_t)id;
  if (!n || n > slot_count || slots[n - 1].used_before != (uint64_t)id >> 32) return 0;
  return slots[n - 1].open;
}

// False if the number is closed a little later, and `closer` woken then.
static bool end(struct open *o, struct task *closer) {
  bool is_closed = tw_close(o->source.fd, closer);
  free(o);
  return is_closed;
}
// Around a call of the system without the lock. `leave` says whether the connection is still open. If not, `o` can be gone.
static void use(struct open *o) {
  o->users++;
  tw_unlock_tasks();
}
static bool leave(struct open *o) {
  tw_lock_tasks();
  o->users--;
  if (!o->is_closed) return true;
  if (!o->users) end(o, 0);
  return false;
}

// Whether all is done. If not, `closer` is woken when it is.
static bool close_open(int64_t id, struct task *closer) {
  struct open *o = find(id);
  if (!o) return true;
  uint32_t n = (uint32_t)id;
  slots[n - 1] = (struct slot){.used_before = (slots[n - 1].used_before + 1) & INT32_MAX, .next_free = free_slot};
  free_slot = n;
  tw_stop_waiting(&o->source);
#ifdef TW_CHECK_WAITS
  if (tw_is_awaited(&o->source.in) || tw_is_awaited(&o->source.out)) tw_die("internal: somebody waits for a connection that is closed");
#endif
  o->is_closed = true;
  // One that is in a call with it does not wait there, and closes it afterwards.
  return o->users || end(o, closer);
}

void tw_net_close(int64_t id) {
  tw_need_room();
  tw_lock_tasks();
  // Whoever goes on after this can listen at the same port again.
  if (close_open(id, tw_task_that_runs())) tw_unlock_tasks();
  else tw_park(0);
}

static struct open *new_open(int fd, bool listens) {
#ifdef TW_CHECK_WAITS
  if (!(fcntl(fd, F_GETFL) & O_NONBLOCK)) tw_die("internal: a call with this socket could stop all tasks");
#endif
  struct open *o = memory(sizeof *o);
  *o = (struct open){.source.fd = fd, .listens = listens};
  return o;
}

static void before_the_first(void) {
  static bool done;
  if (__atomic_exchange_n(&done, true, __ATOMIC_RELAXED)) return;
  // Each connection needs a number of the system. Many systems allow few unless a program asks, as Node and Go do.
  struct rlimit limit;
  if (getrlimit(RLIMIT_NOFILE, &limit)) return;
  // Not every system takes the limit that it names itself.
  rlim_t before = limit.rlim_cur, most = limit.rlim_max;
  for (limit.rlim_cur = most < 1 << 20 ? most : 1 << 20; limit.rlim_cur > before; limit.rlim_cur /= 2) {
    if (!setrlimit(RLIMIT_NOFILE, &limit)) return;
  }
}

static void turn_on(int fd, int level, int option) { setsockopt(fd, level, option, &(int){1}, sizeof(int)); }

static void set_up(int fd) {
  fcntl(fd, F_SETFL, O_NONBLOCK);
  // Every write is meant to go out, not to wait for a next one.
  turn_on(fd, IPPROTO_TCP, TCP_NODELAY);
}

static int new_socket(const struct addrinfo *address, int *error) {
  before_the_first();
  int fd = tw_new_socket(address->ai_family, address->ai_socktype, address->ai_protocol, error);
  if (fd >= 0) set_up(fd);
  return fd;
}

// For a call that had its answer at once.
static void let_others_go_on(bool waited) {
  if (!waited) tw_yield();
}

// ── Names ─────────────────────────────────────────────────────────────────────────────────

// All that a thread sees. It touches no object and no state of a task, and does nothing but this. `lock` is for the list, for
// `done` and `left`.
struct lookup {
  struct lookup *next;
  struct addrinfo *found;
  int error; // of `getaddrinfo`, also if nobody asked it any more
  int wake;  // closed when it is done, which the task sees at the other end of the pipe
  bool done; // set by the thread
  bool left; // set by the task, if it does not wait any more. Then the thread frees this
  const char *port;
  char host[];
};
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static struct lookup *first_lookup, **last_lookup = &first_lookup;
static int threads;

static const struct addrinfo wanted = {.ai_family = AF_UNSPEC, .ai_socktype = SOCK_STREAM, .ai_flags = AI_NUMERICSERV};

static void *look_up_names(void *nothing) {
  pthread_mutex_lock(&lock);
  for (struct lookup *l; (l = first_lookup);) {
    if (!(first_lookup = l->next)) last_lookup = &first_lookup;
    l->error = EAI_FAIL;
    if (!l->left) {
      pthread_mutex_unlock(&lock);
      l->error = getaddrinfo(l->host, l->port, &wanted, &l->found);
      pthread_mutex_lock(&lock);
    }
    l->done = true;
    close(l->wake);
    if (l->left) {
      if (!l->error) freeaddrinfo(l->found);
      free(l);
    }
  }
  threads--;
  pthread_mutex_unlock(&lock);
  return nothing;
}

// False if there is no thread for it and none can be started.
static bool hand_over(struct lookup *l) {
  pthread_mutex_lock(&lock);
  bool taken = true;
  if (threads < MOST_THREADS) {
    __atomic_store_n(&tw_threads_were_started, true, __ATOMIC_RELAXED);
    // Signals are for the thread that runs the program.
    sigset_t before = tw_hold_back_signals();
    pthread_t thread;
    pthread_attr_t detached;
    pthread_attr_init(&detached);
    pthread_attr_setdetachstate(&detached, PTHREAD_CREATE_DETACHED);
    if (!pthread_create(&thread, &detached, look_up_names, 0)) threads++;
    else taken = threads > 0;
    pthread_attr_destroy(&detached);
    pthread_sigmask(SIG_SETMASK, &before, 0);
  }
  if (taken) {
    *last_lookup = l;
    last_lookup = &l->next;
  }
  pthread_mutex_unlock(&lock);
  return taken;
}

static const char *name_of_lookup(int error) { return error == EAI_AGAIN ? "EAI_AGAIN" : "ENOTFOUND"; }

// The addresses, for `freeaddrinfo`, or null with a failure.
static struct addrinfo *addresses_of(const char *host, const char *port, uint64_t until, bool *waited, const char **failure) {
  struct addrinfo numeric = wanted, *found = 0;
  numeric.ai_flags |= AI_NUMERICHOST;
  tw_need_room();
  if (!getaddrinfo(host, port, &numeric, &found)) return found;

  int ends[2], error;
  if (!tw_new_pipe(ends, &error)) {
    *failure = name_of(error);
    return 0;
  }
  size_t room = strlen(host) + 1;
  struct lookup *l = memory(sizeof *l + room + strlen(port) + 1);
  *l = (struct lookup){.wake = ends[1], .port = l->host + room};
  strcpy(l->host, host);
  strcpy(l->host + room, port);
  if (!hand_over(l)) {
    close(ends[0]);
    close(ends[1]);
    free(l);
    *failure = "EAGAIN";
    return 0;
  }
  struct tw_source *answer = memory(sizeof *answer);
  *answer = (struct tw_source){.fd = ends[0]};
  *waited = true;
  tw_lock_tasks();
  tw_wait_for(answer, &answer->in, until, false);
  tw_close(ends[0], 0);
  tw_unlock_tasks();
  free(answer);

  pthread_mutex_lock(&lock);
  bool done = l->done;
  l->left = true;
  pthread_mutex_unlock(&lock);
  if (!done) {
    *failure = "timeout";
    return 0;
  }
  if (l->error) *failure = name_of_lookup(l->error);
  else found = l->found;
  free(l);
  return found;
}

// ── Listening ─────────────────────────────────────────────────────────────────────────────

int64_t tw_net_listen(const char *host, const char *port, const char **failure) {
  bool waited = false;
  *failure = 0;
  struct addrinfo *address = addresses_of(host, port, TW_NEVER, &waited, failure);
  if (!address) return 0;
  int error, fd = new_socket(address, &error);
  if (fd >= 0) {
    // A port is free as soon as nobody listens there, also if connections of before are not forgotten.
    turn_on(fd, SOL_SOCKET, SO_REUSEADDR);
    // "::" means all addresses, also the older ones.
    if (address->ai_family == AF_INET6) setsockopt(fd, IPPROTO_IPV6, IPV6_V6ONLY, &(int){0}, sizeof(int));
    // So many may wait until somebody accepts them, if the system allows it. tools/js_runtime/node_net.mjs has the same number.
    if (bind(fd, address->ai_addr, address->ai_addrlen) || listen(fd, 511)) error = tw_errno();
  }
  if (error) {
    *failure = name_of(error);
    if (fd >= 0) close(fd);
  }
  freeaddrinfo(address);
  int64_t id = !error ? add(new_open(fd, true)) : 0;
  let_others_go_on(waited);
  return id;
}

int64_t tw_net_port(int64_t id) {
  struct sockaddr_storage address;
  socklen_t size = sizeof address;
  tw_need_room();
  tw_lock_tasks();
  struct open *o = find(id);
  bool known = o && !getsockname(o->source.fd, (struct sockaddr *)&address, &size);
  tw_unlock_tasks();
  if (!known) return 0;
  return ntohs(address.ss_family == AF_INET6 ? ((struct sockaddr_in6 *)&address)->sin6_port
                                             : ((struct sockaddr_in *)&address)->sin_port);
}

int64_t tw_net_accept(int64_t id) {
  bool waited = false;
  // Whether this one uses the listener, see `tw_try_use`.
  bool has_turn = false;
  int fd = -1;
  tw_need_room();
  tw_lock_tasks();
  for (;;) {
    struct open *o = find(id);
    if (!o || !o->listens) break;
    struct tw_side *in = &o->source.in;
    if (has_turn || (has_turn = tw_try_use(in, waited))) {
      use(o);
      int error;
      fd = tw_new_connection(o->source.fd, &error);
      if (!leave(o)) has_turn = false;
      else if (fd >= 0) tw_end_use(&o->source, in);
      if (fd >= 0) break;
      if (!has_turn) continue;
      switch (error) {
      case EAGAIN: break;
      // There are too many files open, or no memory. The client waits, and the listener must not ask all the time.
      default:
        tw_rest(&o->source, in, tw_in_ms(REST_MS));
        waited = true;
        has_turn = false;
        continue;
      // One that is gone already, or a signal.
      case ECONNABORTED: case EPROTO: case EINTR: continue;
      }
    }
    has_turn = tw_wait_for(&o->source, in, TW_NEVER, has_turn) == TW_READY;
    waited = true;
  }
  tw_unlock_tasks();
  if (fd < 0) return 0;
  set_up(fd);
  int64_t connection = add(new_open(fd, false));
  let_others_go_on(waited);
  return connection;
}

// ── Connections ───────────────────────────────────────────────────────────────────────────

// Null, or a failure.
static const char *connect_to(int fd, const struct addrinfo *address, uint64_t until, bool *waited) {
  if (!connect(fd, address->ai_addr, address->ai_addrlen)) return 0;
  // Also after a signal it goes on by itself.
  int error = tw_errno();
  if (error != EINPROGRESS && error != EINTR) return name_of(error);
  struct tw_source *source = memory(sizeof *source);
  *source = (struct tw_source){.fd = fd};
  *waited = true;
  tw_lock_tasks();
  enum tw_outcome outcome = tw_wait_for(source, &source->out, until, false);
  tw_unlock_tasks();
  free(source);
  if (outcome != TW_READY) return "timeout";
  socklen_t size = sizeof error;
  if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &size)) error = tw_errno();
  return !error ? 0 : error == ETIMEDOUT ? "timeout" : name_of(error);
}

int64_t tw_net_connect(const char *host, const char *port, int64_t ms, const char **failure) {
  bool waited = false;
  uint64_t until = tw_in_ms(ms);
  *failure = 0;
  struct addrinfo *addresses = addresses_of(host, port, until, &waited, failure);
  int left = 0, fd = -1;
  for (struct addrinfo *a = addresses; a; a = a->ai_next) left++;
  for (struct addrinfo *a = addresses; a; a = a->ai_next, left--) {
    // One that does not answer leaves time for the others.
    uint64_t now = tw_nanoseconds();
    uint64_t share = until == TW_NEVER ? TW_NEVER : until > now ? now + (until - now) / (uint64_t)left : now;
    int error;
    fd = new_socket(a, &error);
    *failure = fd < 0 ? name_of(error) : connect_to(fd, a, share, &waited);
    if (!*failure) break;
    if (fd < 0) continue;
    tw_lock_tasks();
    tw_close(fd, 0);
    tw_unlock_tasks();
  }
  if (addresses) freeaddrinfo(addresses);
  int64_t id = *failure ? 0 : add(new_open(fd, false));
  let_others_go_on(waited);
  return id;
}

char *tw_net_read(int64_t id, int64_t most, int64_t ms, size_t *length, const char **failure) {
  bool waited = false, has_turn = false;
  uint64_t until = tw_in_ms(ms);
  size_t room = (size_t)(most < MOST_AT_ONCE ? most : MOST_AT_ONCE);
  char *bytes = 0;
  *failure = 0;
  tw_need_room();
  tw_lock_tasks();
  for (;;) {
    struct open *o = find(id);
    if (!o || o->listens) {
      *failure = "closed";
      break;
    }
    struct tw_side *in = &o->source.in;
    if (has_turn || (has_turn = tw_try_use(in, false))) {
      use(o);
      bytes = resized(0, room);
      ssize_t n = recv(o->source.fd, bytes, room, 0);
      int error = n < 0 ? tw_errno() : 0;
      bool has_ended = n >= 0 || (error != EINTR && error != EAGAIN);
      if (!leave(o)) has_turn = false;
      else if (has_ended) tw_end_use(&o->source, in);
      if (n >= 0) {
        *length = (size_t)n;
        break;
      }
      free(bytes);
      bytes = 0;
      if (has_ended) {
        *failure = name_of(error);
        break;
      }
      if (!has_turn || error == EINTR) continue;
    }
    enum tw_outcome outcome = tw_wait_for(&o->source, in, until, has_turn);
    has_turn = outcome == TW_READY;
    waited = true;
    if (outcome == TW_TOO_LATE) {
      *failure = "timeout";
      break;
    }
  }
  tw_unlock_tasks();
  let_others_go_on(waited);
  return bytes;
}

static char *copy_of(const char *bytes, size_t length) {
  tw_check_free();
  char *copy = resized(0, length);
  memcpy(copy, bytes, length);
  return copy;
}

const char *tw_net_write(int64_t id, const char *bytes, size_t length, int64_t ms) {
  bool waited = false, has_turn = false;
  uint64_t until = tw_in_ms(ms);
  const char *failure = 0;
  char *copy = 0;
  tw_need_room();
  tw_lock_tasks();
  for (;;) {
    struct open *o = find(id);
    if (!o || o->listens) {
      failure = "closed";
      break;
    }
    struct tw_side *out = &o->source.out;
    if (has_turn || (has_turn = tw_try_use(out, false))) {
      use(o);
      ssize_t n = 0;
      // No system takes more than 2 GB at once.
      while (length && (n = send(o->source.fd, bytes, length < 1 << 30 ? length : 1 << 30, 0)) >= 0) {
        bytes += n;
        length -= (size_t)n;
      }
      int error = n < 0 ? tw_errno() : 0;
      bool has_ended = !length || (error != EINTR && error != EAGAIN);
      if (!leave(o)) has_turn = false;
      else if (has_ended) tw_end_use(&o->source, out);
      if (!length) break;
      if (has_ended) {
        failure = name_of(error);
        break;
      }
      if (!has_turn || error == EINTR) continue;
    }
    // Others go on now, and the bytes are in an object. They can be many, and nobody can wait for a copy with the lock.
    if (!copy) {
      use(o);
      bytes = copy = copy_of(bytes, length);
      if (!leave(o)) {
        has_turn = false;
        continue;
      }
    }
    enum tw_outcome outcome = tw_wait_for(&o->source, out, until, has_turn);
    has_turn = outcome == TW_READY;
    waited = true;
    if (outcome == TW_TOO_LATE) {
      // Nobody can tell how much the other side got, so nobody can go on with it.
      close_open(id, 0);
      failure = "timeout";
      break;
    }
  }
  tw_unlock_tasks();
  free(copy);
  let_others_go_on(waited);
  return failure;
}
