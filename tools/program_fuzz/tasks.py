"""Tasks that send, receive, close, wait for each other and fail, against a scheduler model.

The model: tasks take turns in the order in which they became ready, and a task keeps its
turn until it has to wait, yields or ends. Who waits for a channel is served in order.
Without a ready task the program ends: with an error if a task still waits (a deadlock) or if
one failed and nobody asked for its result."""
import random
from collections import deque

from case import Program, Ran

HEAD = '''fn text(r: Result<Int, String>) String {
case r {
.Ok(n) => "ok${n}",
.Err(m) => "failed ${m}",
}
}
fn sent(r: Result<Void, SendError>) String { if r.is_ok() { "sent" } else { "closed" } }
fn got(o: Option<Int>) String {
case o {
.Some(n) => n.to_string(),
.None => "none",
}
}
'''
DEADLOCK = 'task deadlock: remaining tasks are all blocked '


class Task:
    def __init__(self, k):
        self.k, self.state, self.message = k, 'new', None
        self.waiting, self.asked = [], False
        self.answer = None


class Channel:
    def __init__(self, capacity):
        self.capacity, self.values, self.closed = capacity, deque(), False
        self.senders, self.receivers = deque(), deque()


class Failed(Exception):
    pass


class Model:
    """Each task is a Python generator that yields when it gives up its turn, and says what it
    waits for."""

    def __init__(self, scripts, capacities):
        self.scripts = scripts
        self.tasks = [Task(k) for k in range(len(scripts))]
        self.channels = [Channel(c) for c in capacities]
        self.ready, self.spawned, self.printed = deque(), [], []

    def start(self, k):
        self.tasks[k].run = self.body(k)
        self.ready.append(self.tasks[k])

    def wake(self, task, answer):
        task.answer = answer
        task.state = 'ready'
        self.ready.append(task)

    def send(self, me, c, value):
        channel = self.channels[c]
        if channel.closed:
            return 'closed'
        if channel.receivers:
            self.wake(channel.receivers.popleft(), value)
        elif len(channel.values) < channel.capacity:
            channel.values.append(value)
        else:
            channel.senders.append((me, value))
            yield 'channel'
            return me.answer
        return 'sent'

    def receive(self, me, c):
        channel = self.channels[c]
        if channel.values:
            value = channel.values.popleft()
            if channel.senders:
                task, more = channel.senders.popleft()
                channel.values.append(more)
                self.wake(task, 'sent')
            return value
        if channel.senders:
            task, value = channel.senders.popleft()
            self.wake(task, 'sent')
            return value
        if channel.closed:
            return 'none'
        channel.receivers.append(me)
        yield 'channel'
        return me.answer

    def result(self, me, task):
        """What `try_await` gives: whether the task failed, and its number or message."""
        task.asked = True
        if task.state not in ('done', 'failed'):
            task.waiting.append(me)
            yield 'task'
        return task.state == 'failed', task.message or task.k

    def close(self, c):
        channel = self.channels[c]
        if not channel.closed:
            channel.closed = True
            for task in channel.receivers:
                self.wake(task, 'none')
            for task, _ in channel.senders:
                self.wake(task, 'closed')
            channel.receivers.clear()
            channel.senders.clear()

    def body(self, k):
        me = self.tasks[k]
        for pc, (op, x) in enumerate(self.scripts[k]):
            log = lambda text: self.printed.append(f'{k}.{pc} {text}')
            if op in ('spawn', 'spawn_send'):
                self.spawned.append(self.tasks[x])
                self.start(x)
                if op == 'spawn_send':
                    log((yield from self.send(me, 2, x)))
            elif op == 'send':
                log((yield from self.send(me, x, k * 100 + pc)))
            elif op == 'receive':
                log((yield from self.receive(me, x)))
            elif op == 'each':
                while (value := (yield from self.receive(me, x))) != 'none':
                    log(value)
                log('end')
            elif op == 'close':
                self.close(x)
            elif op == 'yield':
                self.ready.append(me)
                yield 'ready'
                log('on')
            elif op == 'fail':
                raise Failed(f'boom{k}')
            elif op == 'receive_task':
                x = yield from self.receive(me, 2)
                if x == 'none':
                    log('none')
                    continue
                failed, value = yield from self.result(me, self.tasks[x])
                log(f'failed {value}' if failed else f'ok{value}')
            else:
                failed, value = yield from self.result(me, self.tasks[x])
                if op == 'await' and failed:
                    raise Failed(value)
                log(value if op == 'await' else f'failed {value}' if failed else f'ok{value}')
        self.printed.append(f'{k} ends')

    def run(self):
        self.start(0)
        while self.ready:
            task = self.ready.popleft()
            try:
                task.state = next(task.run)
                continue
            except StopIteration:
                task.state = 'done'
            except Failed as e:
                task.state, task.message = 'failed', str(e)
                if task.k == 0:
                    return task.message
            for other in task.waiting:
                self.wake(other, None)
        states = {t.state for t in self.tasks}
        if 'channel' in states:
            return DEADLOCK + 'on channels/awaits'
        if 'task' in states:
            return DEADLOCK + 'awaiting each other'
        return next((t.message for t in self.spawned if t.state == 'failed' and not t.asked), None)


def scripts(r):
    """A list of operations for the top level and for each task. Task k is spawned by an
    earlier one, and only that one and its later children have its handle."""
    count = r.randrange(2, 6)
    parent = [None] + [r.randrange(k) for k in range(1, count)]
    out = []
    for k in range(count):
        ops = []
        for _ in range(r.randrange(1, 6)):
            op = r.choice(['send'] * 4 + ['receive'] * 4 + ['each', 'yield', 'yield', 'close', 'receive_task'] +
                          (['fail'] if k and r.random() < .5 else []))
            ops.append((op, r.randrange(2)))
        out.append(ops)
    for k in range(1, count):
        ops = out[parent[k]]
        ops.insert(0 if r.random() < .6 else r.randrange(len(ops) + 1), (r.choice(['spawn', 'spawn', 'spawn_send']), k))
    for k in range(count):
        # Handles that are visible from here on: children of this task and of those around it.
        above, handles = k, {}
        while above:
            before = next(n for n, op in enumerate(out[parent[above]]) if op[1] == above and op[0].startswith('spawn'))
            handles |= {x: 0 for op, x in out[parent[above]][:before] if op.startswith('spawn')}
            above = parent[above]
        ops = out[k]
        handles |= {x: n + 1 for n, (op, x) in enumerate(ops) if op.startswith('spawn')}
        for x in list(handles):
            if r.random() < .6:
                at = r.randrange(handles[x], len(ops) + 1)
                ops.insert(at, (r.choice(['await', 'try_await', 'try_await']), x))
                handles = {y: n + (n > at) for y, n in handles.items()}
    if r.random() < .75:
        # Closing the channels at the end avoids most deadlocks.
        out[r.randrange(count)] += [('yield', 0)] * r.randrange(3) + [('close', c) for c in range(3)]
    return out


def text(all_scripts, k):
    lines = []
    for pc, (op, x) in enumerate(all_scripts[k]):
        log = lambda value: f'println("{k}.{pc} ${{{value}}}")'
        spawn = lambda: f't{x} := Task.spawn(fn() {{\n{text(all_scripts, x)}\n{x}\n}})'
        lines.append({
            'spawn': lambda: spawn(),
            'spawn_send': lambda: f'{spawn()}\n{log(f"sent(c2.send(t{x}))")}',
            'send': lambda: log(f'sent(c{x}.send({k * 100 + pc}))'),
            'receive': lambda: log(f'got(c{x}.recv())'),
            'each': lambda: f'for v in c{x} {{ {log("v")} }}\nprintln("{k}.{pc} end")',
            'close': lambda: f'c{x}.close()',
            'yield': lambda: f'Task.yield()\nprintln("{k}.{pc} on")',
            'fail': lambda: f'if on.get() {{ error("boom{k}") }}',
            'await': lambda: log(f't{x}.await()'),
            'try_await': lambda: log(f'text(t{x}.try_await())'),
            'receive_task': lambda: f'case c2.recv() {{\n.Some(t) => {log("text(t.try_await())")},\n.None => println("{k}.{pc} none"),\n}}',
        }[op]())
    return '\n'.join(lines + [f'println("{k} ends")'])


def generate(seed):
    r = random.Random(f'tasks {seed}')
    all_scripts = scripts(r)
    capacities = [r.randrange(3) for _ in range(3)]
    model = Model(all_scripts, capacities)
    error = model.run()
    channels = '\n'.join(f'c{n}: Channel<{t}> = ' + (f'Channel.bounded({c})' if c else 'Channel.new()')
                         for n, (c, t) in enumerate(zip(capacities, ['Int', 'Int', 'Task<Int>'])))
    main = f'{HEAD}on := Cell.new(true)\n{channels}\n{text(all_scripts, 0)}\n'
    return [Program({'main': main}, Ran(''.join(f'{line}\n' for line in model.printed), error))]
