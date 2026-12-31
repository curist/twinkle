#!/usr/bin/env python3
"""That the compiler does the same as a native program as with Deno, command by command: what it prints, its exit
code, and the files that it writes.

    tools/native/twk_check.py [--native PROGRAM] [NAME ...]

Each command runs in a copy of tools/native/commands, at the same path for both, so that messages with paths have to be equal as well.
Without names, all of them run. The language server gets the same messages from both, about each position in some
files, and each time a file is checked before the next question about it.

What cannot be the same is not here: `run` and `test`, which end with a message natively. That is checked too.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from check import HERE, LIMIT, ROOT, jobs, limited, natively, not_killed

FILES = ['cmd/main.tw', 'cmd/other.tw', 'shapes.tw', 'ugly.tw', 'wrong.tw', 'broken.tw', 'circle_a.tw', 'none.tw']
FIXES = re.findall(r'"(fix-[a-z-]+)"', open(f'{ROOT}/boot/main.tw', encoding='utf-8').read())
STAGES = ['core', 'mono', 'anf', 'opt', 'wat', 'all', 'regions']
# Each is a name and command lines that run one after the other in the same folder.
CASES = [
    ('help', [[], ['--help'], ['help'], ['--version'], ['version'], ['nonsense'], ['help', 'nonsense'], ['check', '--nonsense'], ['build', '-o'],
              *([c, '--help'] for c in ('new', 'init', 'run', 'check', 'lint', 'build', 'ir', 'parse', 'fmt', 'wat', 'test', 'lsp'))]),
    *((command, [[command, file] for file in FILES] + [[command]]) for command in ('parse', 'check', 'fmt', 'lint')),
    ('check all', [['check', '--all']]),
    ('fmt check', [['fmt', '--check', 'ugly.tw'], ['fmt', '--check', 'shapes.tw', 'ugly.tw'], ['fmt', 'ugly.tw', 'shapes.tw'], ['fmt', '--check', 'ugly.tw'],
                   ['fmt', '--check']]),
    ('lint explain', [['lint', '--explain', 'ugly.tw'], ['lint', '--explain']]),
    ('lint fix', [['lint', '--fix', 'ugly.tw'], ['lint', 'ugly.tw'], ['lint', '--fix']]),
    *((f'lint {fix}', [['lint', f'--{fix}', 'ugly.tw']]) for fix in FIXES),
    ('ir', [['ir', 'cmd/other.tw'], ['ir', 'wrong.tw'], ['ir', 'none.tw'], *(['ir', 'cmd/main.tw', f'--{stage}'] for stage in STAGES)]),
    ('wat', [['wat', 'cmd/main.tw'], *(['wat', 'cmd/main.tw', '--func', 'area', *more] for more in ([], ['--list'], ['--calls'])),
             ['wat', 'cmd/main.tw', '--func', 'nothing'], ['wat', 'wrong.tw']]),
    ('build', [['build', 'cmd/main.tw'], ['build', 'cmd/main.tw', '-o', 'new/folder/main.wasm'], ['build', 'cmd/main.tw', '-o', 'main.wasm', '--strip-debug'],
               ['build', 'cmd/main.tw', '-o', 'main.wat'], ['build', 'cmd/main.tw', '--c-files', 'c'], ['build', 'wrong.tw', '-o', 'w.wasm'],
               ['build', 'cmd/main.tw', '-o', 'main.c'], ['build', 'cmd/main.tw', '-o', 'shapes.tw/below.wasm']]),
    ('build project', [['build'], ['build', '--all'], ['build', '--target', 'other'], ['build', '--target', 'nothing']]),
    ('build library', [['build', '--lib'], ['build', '--node'], ['build', '--web', '--all'], ['build', '--lib', 'shapes.tw', '-o', 'shapes.wasm']]),
    ('new', [['new', 'fresh'], ['new', 'fresh'], ['new', 'Not good'], ['new']]),
    ('init', [['init', 'fresh'], ['init', 'shapes'], ['init']]),
]
# Programs, with the C compiler of the machine. The store is among the files that are compared.
NATIVE = [
    ('build native', [['build', 'cmd/main.tw', '--native', '-o', 'new/folder/app'], ['build', 'cmd/main.tw', '--native', '--verbose'],
                      ['build', 'cmd/other.tw', '--native', '--c-options', '-O0 -DTW_COUNT', '--verbose'], ['build', '--native', '--target', 'other']]),
    ('build from C', [['build', 'cmd/main.tw', '--c-files', 'c'], ['build', 'c', '--native', '-o', 'app', '--verbose'],
                      ['build', 'c/program.c', '--native', '-o', 'half'], ['build', 'c', '--native'], ['build', 'cmd', '--native', '-o', 'app']]),
    ('build native with C', [['build', 'with_c/main.tw', '--native', '-o', 'app', '--verbose'], ['build', 'with_c/main.tw', '--c-files', 'c'],
                             ['build', 'c', '--native', '-o', 'app', '--verbose'], ['build', 'with_c/unlike.tw', '--native'], ['build', 'with_c/main.tw']]),
    ('build native, errors', [['build', 'wrong.tw', '--native'], ['build', 'cmd/main.tw', '--native', '-o', 'cmd'], ['build', '--native', '--lib'],
                              ['build', 'cmd/main.tw', '--native', '--c-files', 'c'], ['build', 'cmd/main.tw', '--system', 'x'],
                              ['build', 'cmd/main.tw', '--native', '--c-options', '-no-such-option']]),
]
# In the repository itself, which none of them changes.
LARGE = [['fmt', '--check'], ['ir', 'boot/stdlib/json.tw', '--opt']]
# These need more memory than a container has.
LARGEST = [['check'], ['lint'], ['lint', 'boot/tests/main.tw']]
ASKED = ['hover', 'definition', 'typeDefinition', 'references', 'prepareRename', 'rename', 'documentHighlight', 'completion', 'signatureHelp']
ABOUT_FILE = ['documentSymbol', 'formatting', 'foldingRange', 'inlayHint', 'codeAction']


def files_of(folder):
    found = {}
    for path, folders, files in os.walk(folder):
        for name in folders:
            found[os.path.relpath(f'{path}/{name}', folder)] = None
        for name in files:
            with open(f'{path}/{name}', 'rb') as f:
                found[os.path.relpath(f'{path}/{name}', folder)] = f.read()
    return found


def without_missing_names(said):
    """What a command wrote, with one line for all names that LLVM's linker misses. It looks for them with several threads, lists
    them in another order each time, and stops after some, so that two lists can even have different names."""
    said, count = re.subn(rb'(?:^(?:ld\.lld|ld64\.lld): error: undefined .*\n(?:>>> .*\n)*\n*)+', b'the linker misses names\n', said, flags=re.M)
    return re.sub(rb'^(?:ld\.lld|ld64\.lld): error: too many errors emitted.*\n', b'', said, flags=re.M) if count else said


def run(command, folder, environment={}):
    p = subprocess.run(limited(command, LIMIT), cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=20 * LIMIT,
                       env={**os.environ, **environment})
    not_killed(p.returncode, command)
    return {'prints': p.stdout, 'writes to stderr': without_missing_names(p.stderr), 'ends with': p.returncode}


def differences(got, want):
    problems = []
    for what in want:
        a, b = got[what], want[what]
        if a == b:
            continue
        if isinstance(b, dict):
            problems += [f'{what} {name}: {"only one has it" if name not in a or name not in b else "other content"}'
                         for name in sorted({*a, *b}) if a.get(name, 0) != b.get(name, 0)]
        elif isinstance(b, bytes):
            lines = a.split(b'\n'), b.split(b'\n')
            line = next((i for i, (x, y) in enumerate(zip(*lines)) if x != y), min(map(len, lines)))
            shown = [str(x[line])[1:400] if line < len(x) else 'the end' for x in lines]
            problems.append(f'{what}, line {line + 1}\n    native {shown[0]}\n    Deno   {shown[1]}')
        else:
            problems.append(f'{what}: native {a}, Deno {b}')
    return problems


def messages(folder):
    """What an editor would send. After each `None` it waits until the file is checked: each change is saved, so its check
    begins at once."""
    def uri(name):
        return f'file://{folder}/{name}'

    number = 0

    def ask(method, **params):
        nonlocal number
        number += 1
        return {'jsonrpc': '2.0', 'id': number, 'method': method, 'params': params}

    def tell(method, **params):
        return {'jsonrpc': '2.0', 'method': method, 'params': params}

    def checked():
        # When the second one is answered, the server is done with all before the first one, and a check has begun.
        yield ask('textDocument/unknown')
        yield ask('textDocument/unknown')
        yield None

    yield ask('initialize', processId=None, rootUri=f'file://{folder}', capabilities={'textDocument': {'rename': {'prepareSupport': True}}, 'window': {'workDoneProgress': True}})
    yield tell('initialized')
    for name in ('shapes.tw', 'ugly.tw', 'cmd/main.tw', 'wrong.tw', 'broken.tw'):
        with open(f'{folder}/{name}', encoding='utf-8') as f:
            text = f.read()
        document = {'uri': uri(name)}
        yield tell('textDocument/didOpen', textDocument={**document, 'languageId': 'twinkle', 'version': 1, 'text': text})
        yield from checked()
        end = {'line': text.count('\n'), 'character': 0}
        whole = {'start': {'line': 0, 'character': 0}, 'end': end}
        for method in ABOUT_FILE:
            yield ask(f'textDocument/{method}', textDocument=document, range=whole, options={'tabSize': 2, 'insertSpaces': True},
                      context={'diagnostics': []})
        for line, content in enumerate(text.split('\n')):
            for character in range(0, len(content) + 1, 3):
                for method in ASKED:
                    yield ask(f'textDocument/{method}', textDocument=document, position={'line': line, 'character': character},
                              context={'includeDeclaration': True}, newName='renamed')
        yield tell('textDocument/didChange', textDocument={**document, 'version': 2}, contentChanges=[{'text': f'{text}\nüber := 1 +\n'}])
        yield tell('textDocument/didSave', textDocument=document)
        yield from checked()
        yield ask('textDocument/documentSymbol', textDocument=document)
        yield tell('textDocument/didChange', textDocument={**document, 'version': 3}, contentChanges=[{'text': text}])
        yield tell('textDocument/didSave', textDocument=document)
        yield from checked()
    yield ask('workspace/symbol', query='a')
    yield ask('textDocument/unknown')
    yield ask('shutdown')
    yield tell('exit')


def talk(command, folder):
    """The answers by the number of the question, and all diagnostics in their order."""
    # Another file for errors, so that the server never waits until somebody reads them.
    with tempfile.TemporaryFile() as errors:
        p = subprocess.Popen(limited(command, LIMIT), cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
        # Only for a server that waits for something itself. What it forgets shows below, and at once.
        timer = threading.Timer(20 * LIMIT, p.kill)
        timer.start()
        try:
            return conversation(p, command, folder, errors)
        finally:
            timer.cancel()
            p.kill()
            p.wait()


def conversation(p, command, folder, errors):
    answers, diagnostics, asked, checks = {}, [], {}, []

    def said_on_stderr():
        errors.seek(0)
        return errors.read()

    def read():
        length = None
        while (line := p.stdout.readline().strip()):
            name, value = line.split(b':')
            if name.lower() == b'content-length':
                length = int(value)
        if length is None:
            not_killed(p.wait(), command)
            raise RuntimeError(f'the server ends: {said_on_stderr().decode()[-2000:]}')
        message = json.loads(p.stdout.read(length))
        params = message.get('params', {})
        if message.get('method') == 'textDocument/publishDiagnostics':
            diagnostics.append(params)
        elif message.get('method') == '$/progress' and params['value']['kind'] in ('begin', 'end'):
            checks.append(params['value']['kind'])
        if 'id' in message and 'method' not in message:
            answers[message['id']] = {k: v for k, v in message.items() if k in ('result', 'error')}

    changed, before = None, 0
    for message in messages(folder):
        if message is None:
            if checks[before:before + 1] != ['begin']:
                raise RuntimeError(f'the server does not check {changed}')
            while checks[-1] != 'end':
                read()
            # Also if there is nothing wrong with the file.
            if changed not in [(d['uri'], d.get('version')) for d in diagnostics]:
                raise RuntimeError(f'the server has checked, but says nothing about {changed}, only {diagnostics[-1:]}')
            before = len(checks)
            continue
        if message['method'] in ('textDocument/didOpen', 'textDocument/didChange'):
            document = message['params']['textDocument']
            changed = document['uri'], document['version']
        text = json.dumps(message, ensure_ascii=False).encode()
        p.stdin.write(b'Content-Length: %d\r\n\r\n' % len(text) + text)
        p.stdin.flush()
        if 'id' in message:
            asked[message['id']] = (message['method'], message['params'].get('position'))
            while message['id'] not in answers:
                read()
    p.stdin.close()
    p.stdout.read()
    not_killed(p.wait(), command)
    return {**{f'answer to {asked[k]}, {k}': json.dumps(v, sort_keys=True).encode() for k, v in answers.items()},
            **{f'diagnostics {i}': json.dumps(d, sort_keys=True).encode() for i, d in enumerate(diagnostics)},
            'writes to stderr': said_on_stderr(), 'ends with': p.returncode}


# A server with a mistake, for what `conversation` says about it.
WRONG_SERVER = """import json, sys
mistake, version = sys.argv[1], {}
def say(**message):
    text = json.dumps(message).encode()
    sys.stdout.buffer.write(b'Content-Length: %d\\r\\n\\r\\n' % len(text) + text)
    sys.stdout.buffer.flush()
def progress(kind):
    say(method='$/progress', params={'token': 1, 'value': {'kind': kind}})
while line := sys.stdin.buffer.readline():
    sys.stdin.buffer.readline()
    message = json.loads(sys.stdin.buffer.read(int(line.split()[1])))
    if 'id' in message:
        say(id=message['id'], result=None)
    document = message['params'].get('textDocument', {})
    if 'version' in document:
        version[document['uri']] = document['version']
    if message['method'] in ('textDocument/didOpen', 'textDocument/didSave'):
        if mistake == 'ends':
            sys.exit('something is wrong')
        now = version[document['uri']]
        if mistake == 'no check' and now == 3:
            continue
        progress('begin')
        if mistake != 'nothing about it' or now != 2:
            say(method='textDocument/publishDiagnostics', params={
                'uri': document['uri'], 'version': 1 if mistake == 'an old text' else now, 'diagnostics': []})
        progress('end')
"""
WRONG_SERVERS = [('no check', 'the server does not check .*, 3\\)'), ('nothing about it', 'says nothing about .*, 2\\)'),
                 ('an old text', 'says nothing about .*, 2\\)'), ('ends', 'the server ends: something is wrong')]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME', help='only these cases')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--native', help='the compiler as a native program (default: builds it)')
    args = p.parse_args()
    args.twk = os.path.abspath(args.twk)
    failed = 0

    def report(name, problems):
        nonlocal failed
        failed += bool(problems)
        print(f'{"FAILED" if problems else "ok":7}{name}' + ''.join(f'\n  {x}' for x in problems[:8]), flush=True)

    # Clang and the check of the collector would only make noise of their own.
    os.environ.pop('TW_GC_STATS', None)
    with tempfile.TemporaryDirectory() as work, ThreadPoolExecutor(jobs(4)) as pool:
        work = os.path.realpath(work)
        # A name without `.tw` at the end.
        native = args.native and os.path.abspath(args.native)
        if not native:
            native = f'{work}/twk'
            subprocess.run([f'{HERE}/build.sh', f'{ROOT}/boot/main.tw', '-o', native], check=True, env={**os.environ, 'TWK': args.twk})
        makers = {'native': natively([native]), 'Deno': [args.twk]}

        def in_copy(name, act):
            """What `act` gives for both, each with a fresh copy at the same place."""
            place = f'{work}/{re.sub(r"[^a-z]", "_", name)}/project'
            results = []
            for command in makers.values():
                shutil.rmtree(place, ignore_errors=True)
                shutil.copytree(f'{HERE}/commands', place)
                results.append(act(command, place))
            return results

        def case(name, lines):
            def act(command, place):
                done = {}
                for i, line in enumerate(lines):
                    found = run([*command, *line], place, {'TWINKLE_STORE': 'store'})
                    done |= {f'{i + 1}. twk {" ".join(line)} {k}': v for k, v in found.items()}
                    done[f'{i + 1}. twk {" ".join(line)} writes'] = files_of(place)
                return done
            return name, differences(*in_copy(name, act))

        def large(line):
            return f'the compiler: {" ".join(line)}', differences(*(run([*command, *line], ROOT) for command in makers.values()))

        if not args.names or 'missing names' in args.names:
            one, other = (b'ld.lld: error: undefined symbol: %b\n>>> referenced by a.c:1\n>>>               a.o:(main)\n\n' % name for name in (b'f', b'g'))
            more = b'ld.lld: error: too many errors emitted, stopping now\n'
            lists = [b'before\n' + names + b'after\n' for names in (one + other, other + one, one + more)]
            report('missing names in any order', [str(x) for x in map(without_missing_names, lists) if x != b'before\nthe linker misses names\nafter\n'])
            other_error = b'ld.lld: error: unable to find library -lnone\n'
            report('noticed: another error of the linker', [] if without_missing_names(other_error) == other_error else ['it is gone'])

        # A container has no compiler.
        there = not natively([])
        wanted = [(name, lines) for name, lines in CASES + NATIVE * there if not args.names or name in args.names]
        done = [pool.submit(case, *c) for c in wanted]
        if not args.names or 'large' in args.names:
            done += [pool.submit(large, line) for line in LARGE + LARGEST * there]
        for result in done:
            report(*result.result())
        if not args.names or 'lsp' in args.names:
            report('language server', differences(*in_copy('lsp', lambda command, place: talk([*command, 'lsp'], place))))
            for mistake, says in WRONG_SERVERS:
                try:
                    noticed = str(talk([sys.executable, '-c', WRONG_SERVER, mistake], f'{HERE}/commands'))
                except RuntimeError as error:
                    noticed = str(error)
                report(f'noticed: a language server with a mistake: {mistake}', [] if re.search(says, noticed) else [noticed[:600]])
        if there and (not args.names or 'itself' in args.names):
            # Both with the runtime that is inside them.
            made = []
            for name, command in makers.items():
                os.makedirs(f'{work}/itself_{name}')
                program = f'{work}/itself_{name}/twk'
                found = run([*command, 'build', 'boot/main.tw', '--native', '-o', program], ROOT, {'TWINKLE_STORE': f'{work}/itself_store'})
                if found['ends with']:
                    made.append(str(found))
                else:
                    with open(program, 'rb') as f:
                        made.append(f.read())
            report('builds itself', [x for x in made if isinstance(x, str)] or ([] if made[0] == made[1] else ['another program than with Deno']))
        if not args.names or 'no compiler' in args.names:
            # What the shell finds without a PATH of its own is not looked at.
            nothing = {'TWINKLE_STORE': 'store', **({'PATH': '/no/such/folder', 'CC': ''} if there else {})}
            place = f'{work}/no_compiler'
            shutil.copytree(f'{HERE}/commands', place)
            found = run([*makers['native'], 'build', 'cmd/main.tw', '--native'], place, nothing)
            good = found['ends with'] == 1 and b'there is no C compiler: install zig' in found['writes to stderr'] and not os.path.exists(f'{place}/cmd/main')
            report('native: no C compiler', [] if good else [str(found)])
        if not args.names or 'wasm' in args.names:
            for line in ['run', 'cmd/main.tw'], ['run'], ['test']:
                found = run([*makers['native'], *line], f'{HERE}/commands')
                message = found['writes to stderr'].decode()
                good = found['ends with'] == 1 and 'does not run Wasm' in message and 'build' in message and not found['prints']
                report(f'native: {" ".join(line)}', [] if good else [str(found)])
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
