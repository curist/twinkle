// New temporary files and folders, and removing a folder with all that is in it. A part of twinkle_host.h.
#pragma once

// ── New ones ──────────────────────────────────────────────────────────────────────────────

// The path of a new file or folder in the folder `above`, or why there is none. The system makes it under a name that nobody had.
static tw_ref tw_new_temporary(tw_ref above, bool is_folder) {
  static const char name[] = "/twinkle_XXXXXX";
  char *folder = tw_path(above);
  if (!folder) return tw_new_result(1, tw_failure(TW_NO_PATH, "", ""));
  size_t length = strcmp(folder, "/") ? strlen(folder) : 0;
  char *path = tw_buffer(folder, length + sizeof name);
  memcpy(path + length, name, sizeof name);
  int fd = -1, error = 0;
  if (is_folder ? !mkdtemp(path) : (fd = mkostemp(path, O_CLOEXEC)) < 0) error = tw_errno();
  if (fd >= 0) close(fd);
  // Whoever failed can have left anything in the place of the X.
  if (error) memcpy(path + length, name, sizeof name);
  tw_ref r = error ? tw_failure(error, is_folder ? "mkdtemp" : "mkstemp", path) : tw_new_text(path);
  free(path);
  return tw_new_result(error != 0, r);
}
static tw_ref host_twinkle_runtime_make_temp_dir(tw_ref above) { return tw_new_temporary(above, true); }
static tw_ref host_twinkle_runtime_make_temp_file(tw_ref above) { return tw_new_temporary(above, false); }

// A file without a name for the runtime itself, which goes when it is closed, or null. In the same place as those of @std.fs. `tmpfile`
// has another idea of it on each system, and fails on macOS if TMPDIR is empty.
static FILE *tw_nameless_file(void) {
  const char *chosen = getenv("TMPDIR"), *folder = chosen && *chosen ? chosen : "/tmp";
  static const char name[] = "/twinkle_XXXXXX";
  size_t length = strlen(folder);
  char *path = tw_buffer(0, length + sizeof name);
  memcpy(path, folder, length);
  memcpy(path + length, name, sizeof name);
  int fd = mkostemp(path, O_CLOEXEC);
  if (fd >= 0) unlink(path);
  free(path);
  FILE *file = fd < 0 ? 0 : fdopen(fd, "w+");
  if (fd >= 0 && !file) close(fd);
  return file;
}

// ── Removing ──────────────────────────────────────────────────────────────────────────────

// Somebody else may put a link in place of a folder at any moment. So below the first folder nothing goes by its path: each step
// starts from the folder that is open, and does not follow links. Only this one is open, and what is above it is a list and
// not on the stack, so a folder can be as deep as it likes.

// A folder on the way down to the one that is open.
struct tw_full_folder {
  dev_t device;
  ino_t number;
  // The names of its entries, each with a zero behind it. `at` is the next one, and `name` the one that it is about now.
  char *names;
  size_t size, at, name;
};
struct tw_removal {
  const char *path;
  struct tw_full_folder *folders;
  size_t depth, room;
  // The first error, and what it is about, if that is not `path` itself. All others are likely to follow from it.
  int error;
  char *where;
};

// `is_entry` for the entry that the open folder has come to, otherwise it is the open folder itself.
static void tw_note_error(struct tw_removal *r, int error, bool is_entry) {
  // What is gone in the meantime is no error.
  if (r->error || error == ENOENT) return;
  r->error = error;
  size_t names = is_entry || !r->depth ? r->depth : r->depth - 1, size = strlen(r->path) + 1;
  if (!names) return;
  for (size_t i = 0; i < names; i++) size += strlen(r->folders[i].names + r->folders[i].name) + 1;
  char *end = r->where = tw_buffer(0, size);
  end = stpcpy(end, r->path);
  for (size_t i = 0; i < names; i++) {
    *end++ = '/';
    end = stpcpy(end, r->folders[i].names + r->folders[i].name);
  }
}

// Goes on in the folder `fd`, which it takes, or gives the error.
static int tw_enter_folder(struct tw_removal *r, int fd) {
  struct tw_full_folder f = {0};
  struct stat info;
  int error = fstat(fd, &info) ? tw_errno() : 0;
  int again = error ? -1 : fcntl(fd, F_DUPFD_CLOEXEC, 0);
  DIR *entries = again < 0 ? 0 : fdopendir(again);
  if (!error && !entries) error = tw_errno();
  if (!entries && again >= 0) close(again);
  if (entries) {
    size_t room = 0;
    for (struct dirent *e; (e = readdir(entries));) {
      if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
      size_t size = strlen(e->d_name) + 1;
      if (f.size + size > room) f.names = tw_buffer(f.names, room = 2 * room + size);
      memcpy(f.names + f.size, e->d_name, size);
      f.size += size;
    }
    closedir(entries);
  }
  if (error) return error;
  f.device = info.st_dev;
  f.number = info.st_ino;
  if (r->depth == r->room) r->folders = tw_buffer(r->folders, (r->room = 2 * r->room + 4) * sizeof *r->folders);
  r->folders[r->depth++] = f;
  return 0;
}

#define TW_FOLDER (O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)

// The entry of the folder `fd`. Gives the folder to go on with: that entry, if it is one that is not empty, or the same.
static int tw_remove_entry(struct tw_removal *r, int fd, const char *name) {
  struct stat info;
  bool known = !fstatat(fd, name, &info, AT_SYMLINK_NOFOLLOW), folder = known && S_ISDIR(info.st_mode);
  if (known && !unlinkat(fd, name, folder ? AT_REMOVEDIR : 0)) return fd;
  int error = tw_errno();
  if (folder && (error == ENOTEMPTY || error == EEXIST)) {
    int below = openat(fd, name, TW_FOLDER);
    error = below < 0 ? tw_errno() : tw_enter_folder(r, below);
    if (!error) {
      close(fd);
      return below;
    }
    if (below >= 0) close(below);
  }
  tw_note_error(r, error, true);
  return fd;
}

// The folder above `fd`, whose entries are all gone or cannot go, or -1. It has to be the one that this came from. Otherwise somebody
// has moved the folder, and what is above it now is no business of ours.
static int tw_leave_folder(struct tw_removal *r, int fd) {
  int above = openat(fd, "..", TW_FOLDER), error = 0;
  struct stat info;
  const struct tw_full_folder *f = &r->folders[r->depth - 2];
  if (above < 0 || fstat(above, &info)) {
    error = tw_errno();
  } else if (info.st_dev != f->device || info.st_ino != f->number) {
    error = EBUSY;
  }
  if (error) tw_note_error(r, error == ENOENT ? EBUSY : error, false);
  if (error && above >= 0) close(above);
  close(fd);
  free(r->folders[--r->depth].names);
  if (error) return -1;
  f = &r->folders[r->depth - 1];
  if (unlinkat(above, f->names + f->name, AT_REMOVEDIR)) tw_note_error(r, tw_errno(), true);
  return above;
}

static void tw_remove_folder(struct tw_removal *r) {
  int fd = open(r->path, TW_FOLDER);
  int error = fd < 0 ? tw_errno() : tw_enter_folder(r, fd);
  if (error) {
    tw_note_error(r, error, false);
    if (fd >= 0) close(fd);
    return;
  }
  while (fd >= 0) {
    struct tw_full_folder *f = &r->folders[r->depth - 1];
    if (f->at < f->size) {
      f->name = f->at;
      const char *name = f->names + f->name;
      f->at += strlen(name) + 1;
      fd = tw_remove_entry(r, fd, name);
    } else if (r->depth > 1) {
      fd = tw_leave_folder(r, fd);
    } else {
      close(fd);
      fd = -1;
    }
  }
  while (r->depth) free(r->folders[--r->depth].names);
  if (rmdir(r->path)) tw_note_error(r, tw_errno(), false);
  free(r->folders);
}

static tw_ref host_twinkle_runtime_remove_all(tw_ref path) {
  char *name = tw_path(path);
  struct stat info;
  if (!name) return tw_done(TW_NO_PATH, "", name);
  struct tw_removal r = {.path = name};
  if (lstat(name, &info)) return tw_done(tw_errno(), "remove", name);
  bool folder = S_ISDIR(info.st_mode);
  if (folder ? rmdir(name) : unlink(name)) {
    int error = tw_errno();
    if (folder && (error == ENOTEMPTY || error == EEXIST)) {
      tw_remove_folder(&r);
    } else {
      tw_note_error(&r, error, false);
    }
  }
  if (!r.where) return tw_done(r.error, "remove", name);
  // The caller does not know what this is about, so it needs a message also if @std.fs has a case for the error.
  tw_ref message = tw_error_message(r.error, "remove", r.where);
  free(r.where);
  free(name);
  return message;
}
