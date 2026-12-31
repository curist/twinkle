"""Twinkle source as a build sees it: without its test blocks and the imports that only these use (docs/spec.md, "Test Blocks").

Builds start with this, so it cannot ask the compiler. In doubt it keeps an import. An import too many only means that something
is made again. What a build contains never goes, apart from comments that belong to a test."""

import re

OPEN, CLOSE = '([{', ')]}'
IMPORT = re.compile(r'^use +(?P<module>@?\.?\w+(?:\.\w+)*)(?:\.\{(?P<items>[^}]*)\})?(?: +as +(?P<alias>\w+))?[^\n]*\n', re.M)
WORD = re.compile(r'[A-Za-z_]\w*')


def skipped(source, i):
    """Behind the text, character or comment that starts at i, or i if none does."""
    if source.startswith(('//', '\\\\'), i):
        end = source.find('\n', i)
        return len(source) if end < 0 else end
    if source[i] == "'":
        char = re.compile(r"'(\\u\{[^}]*\}|\\x..|\\.|[^\\'])'").match(source, i)
        return char.end() if char else i
    if source[i] != '"':
        return i
    is_raw = re.search(r'(?<!\w)r$', source[max(0, i - 2):i])
    i += 1
    while source[i] != '"':
        if source[i] == '\\' and not is_raw:
            i += 2
        elif source.startswith('${', i) and not is_raw:
            i = closed(source, i + 1)
        else:
            i += 1
    return i + 1


def closed(source, i):
    """Behind the bracket that closes the one at i."""
    depth = 0
    while True:
        behind = skipped(source, i)
        if behind != i:
            i = behind
            continue
        depth += (source[i] in OPEN) - (source[i] in CLOSE)
        i += 1
        if not depth:
            return i


def test_blocks(source):
    """From where to where each test block goes, with the comment right above it."""
    found, i, line = [], 0, 0
    above = None  # where the comment lines begin that end above this line
    while i < len(source):
        if i == line:
            if re.compile(r'test[ \t]*(r?"|\\\\)').match(source, i):
                # The name, which can have brackets, and then the block.
                i += len('test')
                while source[i] != '{':
                    i = max(i + 1, skipped(source, i))
                i = closed(source, i)
                found.append((line if above is None else above, i))
                above = None
                continue
            above = (line if above is None else above) if source.startswith('//', i) else None
        behind = skipped(source, i)
        if behind != i:
            i = behind
        elif source[i] in OPEN:
            i = closed(source, i)
        else:
            i += 1
            if source[i - 1] == '\n':
                line = i
    return found


def names_of(item):
    module, items, alias = item['module'], item['items'], item['alias']
    if items is None:
        return {alias or module.split('.')[-1]}
    return {part.split()[-1] for part in items.split(',') if part.strip()}


def without_tests(source):
    try:
        blocks = test_blocks(source)
    except IndexError:
        # A bracket or a text without an end. The compiler has the message for that.
        return source
    if not blocks:
        return source
    tests = ''.join(source[start:end] for start, end in blocks)
    rest, at = '', 0
    for start, end in blocks:
        rest += source[at:start].rstrip() + '\n'
        at = end
    rest += source[at:]
    in_tests = set(WORD.findall(tests))
    # Also what stands in a text, since `${..}` can be there.
    in_rest = set(WORD.findall('\n'.join(line for line in IMPORT.sub('', rest).split('\n') if not line.startswith('//'))))
    only_for_tests = lambda names: bool(names & in_tests) and not names & in_rest
    rest = IMPORT.sub(lambda item: '' if only_for_tests(names_of(item)) else item[0], rest)
    lines = rest.split('\n')
    # The heading of the tests and the lines between them.
    while lines and (not lines[-1].strip() or lines[-1].startswith('//')):
        lines.pop()
    return '\n'.join(lines) + '\n'
