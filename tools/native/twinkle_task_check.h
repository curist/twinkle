// With -DTW_TASK_CHECK, a program with tasks looks through each value that another task can get: a function that starts as a
// task, a value that is sent, the result of a task, and what is stored in a cell or in a module variable. Nothing in there may
// have an owner (`own` in a vector or a dict), or two tasks could write to it in place.
//
// The C is written with TWINKLE_TASK_CHECK=1 in the environment. Otherwise the compiler leaves the owner of a vector or a dict
// whose type nothing in the program ever updates in place, as nobody looks at it (boot/compiler/task_check.tw).
//
// Nothing else looks for this. A program is only right without it because boot/compiler/backend/runtime_ownership.tw takes the
// ownership away before a value gets there. A walk for each of them takes long, so this is for tests.
//
// twinkle_types.h includes this, in the file with the types of the program. That one defines TW_OWNERS_OF_PROGRAM, a list
// of the types with an owner.
#pragma once

#ifndef TW_COLLECTOR
#error "-DTW_TASK_CHECK needs the table of the collector"
#endif

#define TW_PLACE_OF_OWNER(T) [ID_##T] = offsetof(struct T, f_own),
// 0 is the place of no field.
static const uint32_t tw_places_of_owners[TW_FIRST_OF_PROGRAM + TW_IDS_OF_PROGRAM] = {
    [TW_NO_TYPE] = 0, TW_OWNERS_OF_PROGRAM(TW_PLACE_OF_OWNER)};

// The objects that were found, in the order in which they are looked at, and a table with open addressing to find
// them again. Both stay for the next value.
static _Thread_local struct {
  tw_ref *found, *table;
  size_t count, room;
} tw_walk;

static void tw_walk_to(tw_ref r) {
  if (!r || tw_is_i31(r)) return;
  if (2 * tw_walk.count >= tw_walk.room) {
    tw_walk.room = tw_walk.room ? 2 * tw_walk.room : 1024;
    free(tw_walk.table);
    tw_walk.table = calloc(tw_walk.room, sizeof(tw_ref));
    tw_walk.found = realloc(tw_walk.found, tw_walk.room * sizeof(tw_ref));
    if (!tw_walk.table || !tw_walk.found) abort();
    size_t before = tw_walk.count;
    tw_walk.count = 0;
    for (size_t i = 0; i < before; i++) tw_walk_to(tw_walk.found[i]);
  }
  size_t at = ((uintptr_t)r >> 3) * 0x9E3779B97F4A7C15u & (tw_walk.room - 1);
  for (; tw_walk.table[at]; at = (at + 1) & (tw_walk.room - 1)) {
    if (tw_walk.table[at] == r) return;
  }
  tw_walk.table[at] = r;
  tw_walk.found[tw_walk.count++] = r;
}

// To what the fields of a record lead. If it is an owner, another one in a field belongs to it alone, as the order of the keys
// does to a dict. Such a mark only counts while the record has one, and is left when that is taken away. So only what is in there
// is looked at.
static void tw_walk_from(tw_ref r, bool is_owner) {
  const struct tw_type *type = &tw_type_table.types[TW_TYPE(r)];
  const uint32_t *offsets = (const uint32_t *)((const char *)tw_type_table.types + type->offsets);
  for (uint32_t k = 0; k < type->references; k++) {
    tw_ref part = *(tw_ref *)((char *)r + offsets[k]);
    if (is_owner && part && !tw_is_i31(part) && tw_places_of_owners[TW_TYPE(part)]) tw_walk_from(part, false);
    else tw_walk_to(part);
  }
}

void tw_check_shared(tw_ref value) {
  if (tw_walk.table) memset(tw_walk.table, 0, tw_walk.room * sizeof(tw_ref));
  tw_walk.count = 0;
  tw_walk_to(value);
  for (size_t i = 0; i < tw_walk.count; i++) {
    tw_ref r = tw_walk.found[i];
    uint32_t id = TW_TYPE(r);
    const struct tw_type *type = &tw_type_table.types[id];
    if (tw_places_of_owners[id] && *(int32_t *)((char *)r + tw_places_of_owners[id])) {
      fflush(stdout);
      fprintf(stderr, "TW_TASK_CHECK: another task can get a %s that still has an owner\n", tw_type_names[id]);
      abort();
    }
    if (type->element) {
      if (!type->references) continue;
      tw_ref *at = (tw_ref *)((char *)r + type->size);
      for (uint32_t k = 0; k < (uint32_t)TW_LENGTH(r); k++) tw_walk_to(at[k]);
    } else {
      tw_walk_from(r, tw_places_of_owners[id] != 0);
    }
  }
}
