#!/usr/bin/env python3
"""All orders in which calls begin and end while others stop the threads and take places away: a model of `tw_thread.doing` in twinkle_threads.c and .h.

A short call takes no lock. Three sides use the word: the thread of the call, whoever stops all others for a collection, and whoever takes the task out of the call, which is
the watcher or a thread that needs the range (docs/design/long-calls.md). Each read and each write of the word and of `tw_stopper` is a step here, and what somebody does with
`tw_heap_lock` that nobody else can see is a part of the step before. All of them are sequentially consistent in C, so there are no other orders. In each state:

  - while a collection runs, no thread runs, and what the collector reads of each thread is there
  - of the thread and whoever takes the task out of the call only one gets the place
  - somebody can go on, until all have done what they want

Some threads make calls, one of which collects now and then as well. The mistakes have to be found too. As in wake_model.py this is a copy by hand, which knows the text of
the C functions that it copies.

    tools/checks/native/outside_model.py

Needs about 5 s of processor time.
"""
import sys
from collections import namedtuple

from wake_model import has_changed

COPIED = {'twinkle_threads.c': ['static bool somebody_runs', 'static void does', 'static void stand_until_others_go_on', 'uint64_t tw_stop_from', 'void tw_go_on', 'void tw_tell_stopper', 'void tw_stand_after_call',
                                'void tw_is_back_without_place', 'bool tw_take_place'],
          'twinkle_threads.h': ['TW_INLINE void tw_goes_outside', 'TW_INLINE bool tw_is_back']}
KNOWN = '34cf3bc3cbb4b7a6'
MISTAKES = {
    'a thread looks at the stop before it says that it runs': 'a thread runs during a collection',
    'a thread does not look at the stop when it comes back': 'a thread runs during a collection',
    'a thread looks at the stop before it says that it is outside': 'nobody can go on',
    'who begins a call during a stop tells nobody': 'nobody can go on',
    'who comes back during a stop tells nobody': 'nobody can go on',
    'who stops the others looks at the words first': 'a thread runs during a collection',
    'a thread says that it is outside before it has written where its stack ends': 'the collector reads what is not there yet',
    'a thread goes on before whoever took its task is done': 'a task is taken out of a call that is over',
    'the thread takes its place back without a look': 'a task is taken out of a call that is over',
    'the watcher takes the place without a look': 'two have the place',
}
BACK_LOOKS_FIRST, BACK_NEVER_LOOKS, LEAVES_LOOKS_FIRST, LEAVES_TELLS_NOBODY, BACK_TELLS_NOBODY, STOPPER_LOOKS_FIRST, WRITES_LATE, GOES_ON_EARLY, THREAD_WINS, WATCHER_WINS = MISTAKES

# `stopper` is the number of the thread that stops the others, or None, and `lock` who has tw_heap_lock.
State = namedtuple('State', 'threads stopper lock')
# `at` is where it is, `doing` the word: r runs, s stands, o outside, l outside and without a place. `written` says that the collector finds what it needs, `asleep` that
# it waits for another one, `taken` that somebody else has its place: `begun` as long as that one is not done with it, `calls` and `stops` what is left to do.
Thread = namedtuple('Thread', 'at doing written asleep taken calls stops')


class Wrong(Exception):
    pass


class Model:
    def __init__(self, threads, calls, stops, mistake=None):
        self.mistake = mistake
        self.first = State(tuple(Thread('runs', 'r', False, False, False, calls, stops if not i else 0) for i in range(threads)), None, None)

    @staticmethod
    def put(s, i, **what):
        return s._replace(threads=s.threads[:i] + (s.threads[i]._replace(**what),) + s.threads[i + 1:])

    def wake_stopper(self, s, i):
        """The last lines of `does`, with the lock."""
        if s.stopper is not None and all(x.doing != 'r' for x in s.threads):
            return self.put(s, s.stopper, asleep=False)
        return s

    def steps(self, s):
        for i, x in enumerate(s.threads):
            if x.asleep:
                continue
            free = s.lock is None

            def go(at, s=s, **what):
                return self.put(s, i, at=at, **what)
            if x.at == 'runs':
                if x.calls:
                    if self.mistake == WRITES_LATE:
                        yield go('says outside', calls=x.calls - 1)
                    elif self.mistake == LEAVES_LOOKS_FIRST:
                        yield go('looked, says outside' if s.stopper is None else 'says outside', calls=x.calls - 1, written=True)
                    else:
                        yield go('says outside', calls=x.calls - 1, written=True)
                if x.stops and free:
                    if s.stopper is not None:
                        yield go('stands', doing='s', written=True, s=s)
                    elif self.mistake == STOPPER_LOOKS_FIRST:
                        yield go('looks first', doing='s', written=True, stops=x.stops - 1, s=s._replace(lock=i))
                    else:
                        yield go('stops', doing='s', written=True, stops=x.stops - 1, s=s._replace(stopper=i, lock=i))
                # At a check, to which it comes in the end.
                if s.stopper is not None and free:
                    yield self.wake_stopper(go('stands', doing='s', written=True), i)

            # tw_goes_outside
            elif x.at in ('says outside', 'looked, says outside'):
                yield go('in a call' if x.at[0] == 'l' else 'writes late' if self.mistake == WRITES_LATE else 'left', doing='o')
            elif x.at == 'writes late':
                yield go('left', written=True)
            elif x.at == 'left':
                if s.stopper is None or self.mistake == LEAVES_TELLS_NOBODY:
                    yield go('in a call')
                elif free:
                    yield self.wake_stopper(go('in a call'), i)

            # tw_is_back
            elif x.at == 'in a call':
                if self.mistake == BACK_LOOKS_FIRST:
                    yield go('says that it runs' if s.stopper is None else 'comes back during a stop, first')
                else:
                    yield go('says that it runs')
            elif x.at == 'comes back during a stop, first':
                if s.stopper is None:
                    yield go('says that it runs')
            elif x.at == 'says that it runs':
                if x.doing == 'o' or self.mistake == THREAD_WINS:
                    yield go('looks at the stop', doing='r')
                else:
                    yield go('has lost its place')
            elif x.at == 'looks at the stop':
                if s.stopper is None or self.mistake in (BACK_LOOKS_FIRST, BACK_NEVER_LOOKS):
                    yield go('has its place', written=False)
                elif free:
                    after = go('stands after a call', doing='s')
                    yield after if self.mistake == BACK_TELLS_NOBODY else self.wake_stopper(after, i)
            elif x.at == 'has its place':
                if x.taken:
                    raise Wrong('two have the place')
                yield go('runs')
            elif x.at == 'has lost its place':
                if free and (x.taken != 'begun' or self.mistake == GOES_ON_EARLY):
                    yield go('has lost its place', asleep=True) if s.stopper is not None else go('waits for a place', doing='r', written=False)
            elif x.at == 'waits for a place':
                yield go('runs', taken=False)
            elif x.at in ('stands', 'stands after a call'):
                if free:
                    after = 'runs' if x.at == 'stands' else 'has its place'
                    yield go(x.at, asleep=True) if s.stopper is not None else go(after, doing='r', written=False)

            # tw_stop_from and tw_go_on
            elif x.at == 'looks first':
                yield go('stops', s=s._replace(stopper=i)) if any(y.doing == 'r' for y in s.threads) else go('stops too late')
            elif x.at == 'stops too late':
                yield go('collects', s=s._replace(stopper=i, lock=None))
            elif x.at == 'stops':
                if s.lock == i or free:
                    if any(y.doing == 'r' for y in s.threads):
                        yield go('stops', asleep=True, s=s._replace(lock=None))
                    else:
                        # It gives back the lock while others mark.
                        yield go('collects', s=s._replace(lock=None))
            elif x.at == 'collects':
                if free or s.lock == i:
                    after = go('runs', doing='r', written=False, s=s._replace(stopper=None, lock=None))
                    yield after._replace(threads=tuple(y._replace(asleep=False) for y in after.threads))

            # tw_take_out_of_call
            if x.taken == 'begun' and free:
                if x.doing == 'r':
                    raise Wrong('a task is taken out of a call that is over')
                yield self.put(s, i, taken=True)
            if x.doing == 'o' or (self.mistake == WATCHER_WINS and x.at == 'looks at the stop'):
                yield self.put(s, i, doing='l' if x.doing == 'o' else x.doing, taken='begun' if x.doing == 'o' else True)

    @staticmethod
    def look_at(s):
        if any(x.at == 'collects' for x in s.threads):
            for x in s.threads:
                if x.at in ('runs', 'has its place', 'waits for a place'):
                    raise Wrong('a thread runs during a collection')
                if not x.written:
                    raise Wrong('the collector reads what is not there yet')

    def run(self):
        """The number of states, and what is wrong with the way there, or None."""
        came_from, line = {self.first: None}, [self.first]
        for s in line:
            try:
                self.look_at(s)
                goes_on = False
                for after in self.steps(s):
                    goes_on = True
                    if after not in came_from:
                        came_from[after] = s
                        line.append(after)
                if not goes_on and any(x.at != 'runs' or x.calls or x.stops for x in s.threads):
                    raise Wrong('nobody can go on')
            except Wrong as e:
                way = []
                while s:
                    way.append(s)
                    s = came_from[s]
                return len(line), str(e), way[::-1]
        return len(line), None, []


def main():
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n{problem}' if problem else ''), flush=True)

    report('the model is that of the C files', has_changed(COPIED, KNOWN))
    for threads, calls, stops in [(2, 3, 3), (3, 2, 2)]:
        states, wrong, way = Model(threads, calls, stops).run()
        report(f'{threads} threads, {calls} calls each, {stops} collections, {states} states', wrong and '\n'.join([wrong, *map(str, way)]))
    for name, wanted in MISTAKES.items():
        _, wrong, _ = Model(2, 1, 1, name).run()
        report(f'mistake found: {name}', None if wrong == wanted else f'found: {wrong}')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
