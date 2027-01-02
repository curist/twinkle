#!/usr/bin/env python3
"""All orders in which threads can call each other, for a few threads and tasks: a model of twinkle_loop.c and twinkle_wait.c. The tests with real
threads see only some of these orders.

What happens while a thread has the lock of the scheduler is one step, since nobody else sees anything of it. What it does without the lock are single
steps: calling an idle thread, starting one, writing into the pipe, waiting for the system, a call. The tasks do anything in any order: wake
another one, wait for one or for the system, end the wait of another one, begin a call, end. The watcher takes the place of a thread in a call whenever somebody
could use it, and a thread that needs the range of a task in a call does it at any time. In each state:

  - if a task is ready or waits for the system, and a thread could care for it, then somebody is on the way
  - the system is asked about everything that somebody waits for, or whoever asks is about to be told
  - whoever has closed something that the system is asked about hears when that is over
  - no more threads run tasks than there are places
  - the program ends only when nobody can go on any more, and then it does

There is no time in it, no seed, no output and nobody who ends turns. The mistakes have to be found too.

**This is a copy by hand.** So it knows the text of the C functions that it copies. When one of them changes, this fails: then look whether the
model still does the same as they do, change it if not, and write down the new number that it prints.

    tools/checks/native/wake_model.py

Needs about 12 s of processor time.
"""
import hashlib
import itertools
import re
import sys
from collections import namedtuple

from check import C_RUNTIME, HERE

# The functions that this copies, and the hash of their text without comments and spaces.
COPIED = {
    'twinkle_loop.c': ['TW_INLINE struct coming who_comes', 'static void call_who_comes', 'void tw_unlock_tasks', 'void tw_unlock_without_state', 'bool tw_take_out_of_call', 'static void rest', 'static void be_idle', 'static void find_place', 'static _Noreturn void give_turns', 'static _Noreturn void other_loop'],
    'twinkle_on_thread.c': ['static __attribute__((noinline)) void give_to_queue', 'TW_INLINE bool back_to_task'],
    'twinkle_wait.c': ['static bool needs_somebody', 'static void make_alarm', 'static __attribute__((noinline)) int wait_for_system',
                       'static void ask_the_system', 'static void look_outside', 'bool tw_close', 'static void close_late', 'static bool must_be_told', 'static void tell'],
}
KNOWN = '9d066d714805a9c9'
# Places, threads and tasks.
SIZES = [(2, 2, 4), (3, 3, 3), (1, 2, 3), (1, 3, 3), (2, 3, 3)]
# The number of places, threads and tasks that show it, and what is found.
MISTAKES = {
    'nobody looks whether somebody still waits after the pipe is made': (2, 2, 3, 'nobody can go on'),
    'who asks the system is not told that a task is ready': (2, 2, 3, 'a task is ready'),
    'who asks the system is not told about a new question': (2, 2, 3, 'something is to be closed'),
    'the thread that was called does not say that it is there': (2, 2, 3, 'a task is ready'),
    'an idle thread still counts': (2, 2, 3, 'nobody can go on'),
    'the watcher calls nobody': (1, 2, 3, 'a task is ready'),
    'who comes back takes a place that is not free': (1, 2, 3, 'more threads run tasks'),
    'nobody asks at the end whether somebody is in a call': (1, 2, 3, 'the program ends too early'),
}
NO_LOOK_AFTER_PIPE, NO_ALL_WORK, NO_NEW_QUESTION, STILL_COMES, IDLE_COUNTS, WATCHER_CALLS_NOBODY, NO_FREE_PLACE, ENDS_IN_CALL = MISTAKES

# `tasks` has a letter for each: r ready, c waits for another one, o waits for the system, h has a turn, e has ended, n is not there yet,
# p has closed what the thread in `poll` asks for, and waits until that one has come back.
# `asked` are those that the thread in `poll` asks for, and `pipe` whether there is something to read for it. The others are called
# as in the C files.
State = namedtuple('State', 'tasks threads idle comes busy away count waits too_little told asked pipe has_pipe')
# `at`: - not started, S starts, T gives a turn to `task`, I idle, A makes the pipe, P in `poll`, C is in a call of `task`, L the same
# without a place, W is the watcher, the last one. `todo` comes before that, without the lock.
Thread = namedtuple('Thread', 'at task todo called')
END = 'the end'


class Wrong(Exception):
    pass


def with_task(s, t, letter):
    return s._replace(tasks=s.tasks[:t] + letter + s.tasks[t + 1:])


def with_thread(s, i, **what):
    return s._replace(threads=s.threads[:i] + (s.threads[i]._replace(**what),) + s.threads[i + 1:])


class Model:
    def __init__(self, places, threads, tasks, mistake=None):
        self.places, self.most, self.mistake = places, threads, mistake
        self.first = State('h' + 'n' * (tasks - 1), (Thread('T', 0, (), False),) + (Thread('-', None, (), False),) * (threads - 1) + (Thread('W', None, (), False),),
                           (), False, 1, 0, 1, False, False, False, frozenset(), False, False)

    @staticmethod
    def needs_somebody(s):
        return not s.waits and 'o' in s.tasks

    def unlock(self, s, i, **then):
        """tw_unlock_tasks. The thread goes on with `then` when it has done what is left without the lock."""
        todo = []
        all_work = not s.comes and s.busy == self.places and 'r' in s.tasks and self.mistake != NO_ALL_WORK
        if not s.comes and s.busy < self.places and ('r' in s.tasks or self.needs_somebody(s)):
            if s.idle:
                todo.append(('call', s.idle[0]))
                s = s._replace(idle=s.idle[1:])
            elif s.count < self.most:
                todo.append(('start', s.count))
                s = s._replace(count=s.count + 1)
            if todo:
                s = s._replace(comes=True, busy=s.busy + 1)
        if s.waits and not s.told and (all_work or (s.too_little and self.mistake != NO_NEW_QUESTION)):
            s = s._replace(told=True)
            todo.append(('tell', None))
        return with_thread(s, i, todo=tuple(todo), **then)

    def give_turn(self, s, i):
        # Not only the first one, since the model does not know their order.
        for t, letter in enumerate(s.tasks):
            if letter == 'r':
                yield self.unlock(with_task(s, t, 'h'), i, at='T', task=t)

    def give_turns(self, s, i):
        """With the lock, until it is given back."""
        if 'r' in s.tasks:
            yield from self.give_turn(s, i)
            if self.needs_somebody(s):
                # The outside comes first, and some of those there are due.
                there = [t for t, letter in enumerate(s.tasks) if letter == 'o']
                for n in range(1, len(there) + 1):
                    for due in itertools.combinations(there, n):
                        woken = s
                        for t in due:
                            woken = with_task(woken, t, 'r')
                        yield from self.give_turn(woken, i)
        elif self.needs_somebody(s):
            yield from self.ask_the_system(s, i)
        elif s.busy == 1 and (not s.away or self.mistake == ENDS_IN_CALL):
            if set(s.tasks) & set('horp'):
                raise Wrong('the program ends too early')
            if any(x.at not in 'I-W' for k, x in enumerate(s.threads) if k != i):
                raise Wrong('the program ends while another thread does something')
            yield END
        else:
            yield self.rest(s._replace(busy=s.busy - (self.mistake != IDLE_COUNTS)), i)

    def rest(self, s, i):
        return self.unlock(s._replace(idle=(i,) + s.idle), i, at='I', task=None)

    def come_back(self, s, i, me):
        s = with_thread(with_task(s, me, 'r')._replace(away=s.away - 1), i, task=None)
        if s.busy < self.places or self.mistake == NO_FREE_PLACE:
            yield from self.give_turns(s._replace(busy=s.busy + 1), i)
        else:
            yield self.rest(s, i)

    def ask_the_system(self, s, i):
        if not s.has_pipe and (self.places > 1 or s.count > 1):
            s = self.unlock(s._replace(waits=True, told=True), i, at='A', task=None)
            yield s._replace(has_pipe=True)
        elif 'r' in s.tasks:
            # The answer comes at once, and maybe there is none.
            yield from self.give_turns(s, i)
        else:
            s = s._replace(waits=True, too_little=False, told=False, asked=frozenset(t for t, letter in enumerate(s.tasks) if letter == 'o'))
            yield self.unlock(s, i, at='P', task=None)

    def after_poll(self, s, i, answer):
        s = s._replace(waits=False, asked=frozenset(), tasks=s.tasks.replace('p', 'r'))
        if answer is not None:
            # Something can have been written after `poll` came back. That stays there.
            yield from self.give_turns(with_task(s, answer, 'r'), i)
            s = s._replace(pipe=False)
            yield from self.give_turns(with_task(s, answer, 'r'), i)
            return
        s = s._replace(pipe=False)
        if 'r' in s.tasks or 'o' not in s.tasks:
            yield from self.give_turns(s, i)
        else:
            yield from self.ask_the_system(s, i)

    def turn(self, s, i, me):
        for t, letter in enumerate(s.tasks):
            if letter in 'cn':
                # Sends to it, ends so that it goes on, or starts it.
                yield self.unlock(with_task(s, t, 'r'), i)
            elif letter == 'o':
                # Closes what it waits for.
                closed = with_task(s, t, 'r')._replace(asked=s.asked - {t}, too_little=True)
                yield self.unlock(closed, i)
                if s.waits and t in s.asked:
                    # The same, if it is a number that has to be closed.
                    yield from self.give_turns(with_thread(with_task(closed, me, 'p'), i, task=None), i)
        for letter in 'croe':
            after = with_task(s, me, letter)
            if letter == 'o':
                after = after._replace(too_little=True)
            yield from self.give_turns(with_thread(after, i, task=None), i)

    def steps(self, s):
        for i, x in enumerate(s.threads):
            if x.todo:
                (what, other), after = x.todo[0], with_thread(s, i, todo=x.todo[1:])
                if what == 'tell':
                    if not s.has_pipe:
                        raise Wrong('somebody writes into a pipe that is not there')
                    yield after._replace(pipe=True)
                else:
                    yield with_thread(after, other, **({'called': True} if what == 'call' else {'at': 'S'}))
            elif x.at == 'S' or (x.at == 'I' and x.called):
                yield from self.give_turns(with_thread(s, i, called=False)._replace(comes=self.mistake == STILL_COMES), i)
            elif x.at == 'A':
                after = s._replace(waits=False)
                if 'o' in s.tasks or self.mistake == NO_LOOK_AFTER_PIPE:
                    yield from self.ask_the_system(after, i)
                else:
                    yield from self.give_turns(after, i)
            elif x.at == 'P':
                if s.pipe:
                    yield from self.after_poll(s, i, None)
                for t in s.asked:
                    if s.tasks[t] == 'o':
                        yield from self.after_poll(s, i, t)
            elif x.at == 'T':
                yield from self.turn(s, i, x.task)
                yield with_thread(s, i, at='C')
            elif x.at == 'C':
                yield with_thread(s, i, at='T')
                watcher = len(s.threads) - 1
                if not s.threads[watcher].todo and ('r' in s.tasks or self.needs_somebody(s)):
                    taken = with_thread(s._replace(busy=s.busy - 1, away=s.away + 1), i, at='L')
                    yield taken if self.mistake == WATCHER_CALLS_NOBODY else self.unlock(taken, watcher)
                # So does a thread whose next task needs the range of that one.
                for other, y in enumerate(s.threads):
                    if y.at == 'T' and not y.todo:
                        yield self.unlock(with_thread(s._replace(busy=s.busy - 1, away=s.away + 1), i, at='L'), other)
            elif x.at == 'L':
                yield from self.come_back(s, i, x.task)

    def look_at(self, s):
        if sum(x.at in 'TC' for x in s.threads) > self.places:
            raise Wrong('more threads run tasks than there are places')
        is_free = (s.busy < self.places and (s.idle or s.count < self.most)) or any(x.at == 'P' for x in s.threads)
        comes = any(x.todo or x.at in 'SA' or x.called for x in s.threads) or (s.pipe and s.waits)
        if not is_free or comes:
            return
        if 'r' in s.tasks:
            raise Wrong('a task is ready, a thread is free, and nobody comes')
        if 'p' in s.tasks:
            raise Wrong('something is to be closed, and nobody comes back for it')
        if self.needs_somebody(s):
            raise Wrong('somebody waits for the system, a thread is free, and nobody asks')
        if s.waits and any(letter == 'o' and t not in s.asked for t, letter in enumerate(s.tasks)):
            raise Wrong('the system is asked too little')

    def run(self):
        """The number of states, and what is wrong with the way there, or None."""
        came_from, line, ends = {self.first: None}, [self.first], 0
        for s in line:
            try:
                self.look_at(s)
                goes_on = False
                for after in self.steps(s):
                    goes_on = True
                    if after == END:
                        ends += 1
                    elif after not in came_from:
                        came_from[after] = s
                        line.append(after)
                if not goes_on:
                    raise Wrong('nobody can go on, and the program does not end')
            except Wrong as e:
                way = []
                while s:
                    way.append(s)
                    s = came_from[s]
                return len(line), str(e), way[::-1]
        return len(line), None if ends else 'it never ends', []


def has_changed(copied, known):
    """What to do if one of these functions is not as it was when the model was written, or None. Also for outside_model.py."""
    texts = []
    for file, functions in copied.items():
        with open(f'{C_RUNTIME}/{file}', encoding='utf-8') as f:
            text = f.read()
        for function in functions:
            found = re.findall('^' + re.escape(function) + r'\(.*?(?:^\}|\}$)', text, re.M | re.S)
            if len(found) != 1:
                sys.exit(f'{function} is there {len(found)} times in {file}')
            texts.append(re.sub(r'//.*|\s+', '', found[0]))
    now = hashlib.sha256('\n'.join(texts).encode()).hexdigest()[:16]
    return None if now == known else f'They have changed. See the start of this file. The new number is {now}'


def main():
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n{problem}' if problem else ''), flush=True)

    report('the model is that of the C files', has_changed(COPIED, KNOWN))
    for places, threads, tasks in SIZES:
        states, wrong, way = Model(places, threads, tasks).run()
        report(f'places: {places}, {threads} threads, {tasks} tasks, {states} states', wrong and '\n'.join([wrong, *map(str, way)]))
    for name, (places, threads, tasks, wanted) in MISTAKES.items():
        _, wrong, _ = Model(places, threads, tasks, name).run()
        report(f'mistake found: {name}', None if wrong and wrong.startswith(wanted) else f'found: {wrong}')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
