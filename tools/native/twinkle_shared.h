// How tasks that run at the same time read and write what they share. A program without tasks uses none of these, see
// boot/compiler/codegen/c/instructions.tw. Included by twinkle.h, which has the same for fields that every program has.
#include <sched.h>

// Whether nobody owns what other tasks can get from here on, see twinkle_task_check.h.
#ifdef TW_TASK_CHECK
void tw_check_shared(tw_ref value);
#define TW_NOW_SHARED(v) _Generic((v), tw_ref: tw_check_shared((tw_ref)(uintptr_t)(v)), default: (void)0)
#else
#define TW_NOW_SHARED(v) ((void)0)
#endif

// A variable or element that gets another value while others read it. Each value that it ever has is right for a reader.
// An object is complete before others see its address, since that is stored with release.
#ifdef TW_TSAN
#define TW_SHARED(place)                                                                       \
  ({                                                                                           \
    __typeof__(place) v_;                                                                      \
    __atomic_load(&(place), &v_, __ATOMIC_CONSUME);                                            \
    v_;                                                                                        \
  })
#else
#define TW_SHARED(place) (place)
#endif
#define TW_PUBLISH(place, v) TW_PUBLISH_((place), v)
// A number that says that something else has its value. Nothing leads from the one to the other, so the processor has to keep the order.
#define TW_READ_SIGN(place) __atomic_load_n(&(place), __ATOMIC_ACQUIRE)
#define TW_PUBLISH_(place, v)                                                                  \
  ({                                                                                           \
    __typeof__(place) v_ = (v);                                                                \
    TW_NOW_SHARED(v_);                                                                         \
    __atomic_store(&(place), &v_, __ATOMIC_RELEASE);                                           \
  })

// A number that mostly has the value already. A write would take the object away from the caches of the others.
#define TW_CHANGE_SHARED_NUMBER(T, r, field, v)                                                \
  ({                                                                                           \
    tw_ref n_ = (r);                                                                           \
    __typeof__(TW_OBJECT(T, n_)->field) v_ = (v);                                              \
    if (TW_SHARED_FIELD(T, n_, field) != v_) TW_SET_SHARED_NUMBER(T, n_, field, v_);           \
  })

// Cells. Whoever sees a value sees all that was done before it was stored, and all tasks see all changes of all cells in
// one order.
#define TW_LOAD_CELL(T, r, field)                                                              \
  ({                                                                                           \
    __typeof__(TW_OBJECT(T, r)->field) v_;                                                     \
    __atomic_load(&TW_OBJECT(T, r)->field, &v_, __ATOMIC_SEQ_CST);                             \
    v_;                                                                                        \
  })
#define TW_STORE_CELL(T, r, field, v)                                                          \
  ({                                                                                           \
    __typeof__(TW_OBJECT(T, r)->field) v_ = (v);                                               \
    TW_NOW_SHARED(v_);                                                                         \
    __atomic_store(&TW_OBJECT(T, r)->field, &v_, __ATOMIC_SEQ_CST);                            \
  })

// Compare and swap, which compares the bits. 1 if the new value is there.
#ifdef TW_TSAN
// The sanitizer takes one that fails for a write, so it would report those who read the element that is already there. This
// only writes if it succeeds. The lock is relaxed, and the sanitizer knows nothing of the fences, so it does not believe
// that the lock puts anything in order.
__attribute__((weak)) int tw_swap_lock;
#define TW_SWAP(place, old, new)                                                               \
  ({                                                                                           \
    __typeof__(place) *p_ = &(place), old_ = (old), new_ = (new), now_;                        \
    while (__atomic_exchange_n(&tw_swap_lock, 1, __ATOMIC_RELAXED)) {}                         \
    __atomic_thread_fence(__ATOMIC_SEQ_CST);                                                   \
    __atomic_load(p_, &now_, __ATOMIC_SEQ_CST);                                                \
    int32_t same_ = !__builtin_memcmp(&now_, &old_, sizeof now_);                              \
    if (same_) __atomic_store(p_, &new_, __ATOMIC_SEQ_CST);                                    \
    __atomic_thread_fence(__ATOMIC_SEQ_CST);                                                   \
    __atomic_store_n(&tw_swap_lock, 0, __ATOMIC_RELAXED);                                      \
    same_;                                                                                     \
  })
#else
#define TW_SWAP(place, old, new)                                                               \
  ({                                                                                           \
    __typeof__(place) *p_ = &(place), old_ = (old), new_ = (new);                              \
    (int32_t)__atomic_compare_exchange(p_, &old_, &new_, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST); \
  })
#endif
#define TW_SWAP_FIELD(T, r, field, old, new)                                                   \
  ({                                                                                           \
    TW_NOW_SHARED(new);                                                                        \
    TW_SWAP(TW_OBJECT(T, r)->field, old, new);                                                 \
  })

// Elements.
#define TW_PLACE_AT(T, r, i, use)                                                              \
  ({                                                                                           \
    tw_ref a_ = (r);                                                                           \
    uint32_t i_ = (uint32_t)(i);                                                               \
    TW_CHECK(i_ < (uint32_t)TW_LENGTH(a_), tw_trap_bounds);                                    \
    use;                                                                                       \
  })
#define TW_SHARED_AT(T, r, i) TW_PLACE_AT(T, r, i, TW_SHARED(TW_OBJECT(T, a_)->at[i_]))
#define TW_PUBLISH_AT(T, r, i, v) TW_PLACE_AT(T, r, i, TW_PUBLISH(TW_OBJECT(T, a_)->at[i_], v))
#define TW_SWAP_AT(T, r, i, old, new) TW_PLACE_AT(T, r, i, TW_SWAP(TW_OBJECT(T, a_)->at[i_], old, new))

// The lock of the memory for buffers (boot/compiler/codegen/runtime/locked_memory.tw). Who has it soon gives it back: it looks
// for a block, and never waits.
extern struct tw_state *tw_has_memory;
TW_INLINE void rt_buf__lock_memory(void) {
  struct tw_state *nobody = 0;
  while (!__atomic_compare_exchange_n(&tw_has_memory, &nobody, TW_STATE, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
    nobody = 0;
    sched_yield();
  }
}
TW_INLINE void rt_buf__unlock_memory(void) { __atomic_store_n(&tw_has_memory, 0, __ATOMIC_RELEASE); }
