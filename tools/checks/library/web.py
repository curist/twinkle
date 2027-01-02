"""Models of `@std.json`, `@std.html` and `@std.http`, with the `json`, `html` and `urllib` of Python where they do the same."""
import html
import json
import re
import urllib.parse

from values import *


def need(condition):
    if not condition:
        raise Trap()


def texts(make):
    """A type of `String` with a generator of its own, which gets the random numbers."""
    return Type('String', lambda r, e: make(r), Text.data, Text.read, Text.show, Text.printed)


def changed(r, text, pieces):
    """The same text, often with a small change."""
    letters = list(text)
    for _ in range(r.choice([0, 0, 0, 1, 2])):
        at = r.randint(0, len(letters))
        letters[at:at + r.randint(0, 2)] = r.choice(pieces)
    return ''.join(letters)


Err = Type('String', None, None, None, lambda x: f'show_error({x})', lambda _: 'error')


def result(ok):
    return Res(ok, Err)


# ── @std.json ───────────────────────────────────────────────────────────────
JSON_PIECES = ['{', '}', '[', ']', ',', ':', '"', '\\', '\\u00', '0', '-', '.', 'e', 'null', 'true', ' ', '\n', '\x0b', 'é', '👍', '\x01', '\\ud83d', '\\udc4d']
NUMBERS = ['0', '-0', '1', '-7', '1.0', '1.50', '2e3', '1E-7', '1e400', '-1e400', '1e21', '5e-324', '9007199254740993', str(MAX), str(MIN), str(MAX + 1), str(MIN - 1), '01',
           '1.', '.5', '+1', '1e', '1' + '0' * 30]
STRINGS = ['""', '"a"', '"é\\n"', '"\\u00e9\\"\\\\\\/"', '"\\b\\f\\r\\t\\u0000\\u001f"', '"\\ud83d\\udc4d"', '"\\ud83d"', '"\\udc4d"', '"\x7f"']


def json_text(r, depth=3):
    space = r.choice(['', '', '', ' ', '\r\n\t'])
    k = r.random()
    if k < .3 or depth == 0:
        inner = r.choice(['null', 'true', 'false', *NUMBERS[:16], *STRINGS[:6]])
    elif k < .6:
        inner = '[' + ','.join(json_text(r, depth - 1) for _ in range(r.randint(0, 3))) + ']'
    else:
        inner = '{' + ','.join(space + r.choice(['"a"', '"b"', '"1"', '"é"', '""']) + space + ':' + json_text(r, depth - 1) for _ in range(r.randint(0, 3))) + '}'
    return space + inner + space


def some_json(r):
    return r.choice([lambda: changed(r, json_text(r), JSON_PIECES), lambda: json_text(r), lambda: r.choice(NUMBERS + STRINGS)])()


Json = texts(some_json)
BROKEN = '\0broken'                                     # no JSON, and no value that Python could give


def has_half(value):
    if isinstance(value, str):
        return any('\ud800' <= c <= '\udfff' for c in value)
    if isinstance(value, dict):
        return any(has_half(k) or has_half(v) for k, v in value.items())
    return isinstance(value, list) and any(map(has_half, value))


def json_read(text):
    def not_json(_):
        raise ValueError
    try:
        value = json.loads(text, parse_constant=not_json, parse_int=lambda s: int(s) if MIN <= int(s) <= MAX else float(s))
    except ValueError:
        return BROKEN
    return BROKEN if has_half(value) else value


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def make_rules(js_number):
    def json_write(v):
        if isinstance(v, float):
            return js_number(v) if math.isfinite(v) else 'null'
        if isinstance(v, list):
            return '[' + ','.join(map(json_write, v)) + ']'
        if isinstance(v, dict):
            return '{' + ','.join(f'{json_write(k)}:{json_write(x)}' for k, x in v.items()) + '}'
        return json.dumps(v, ensure_ascii=False)
    return json_write


class Wrong(Exception):
    pass


def when(kind):
    def take(v):
        if not kind(v):
            raise Wrong
        return v
    return take


def field(key, take, missing=False):
    def of(v):
        if not isinstance(v, dict) or key not in v and not missing:
            raise Wrong
        if missing:
            return None if v.get(key) is None else (take(v[key]),)
        return take(v[key])
    return of


def index(i, take):
    def of(v):
        if not isinstance(v, list) or i >= len(v):
            raise Wrong
        return take(v[i])
    return of


def json_rules(F, js_number):
    p, uses, write = '@std.json.json.', ['json'], make_rules(js_number)
    F(p + 'parse', 'json.parse(a).map(fn(v) { v.to_string() })', [Json], result(Text),
      lambda s: ('err', '') if (v := json_read(s)) == BROKEN else ('ok', write(v)), uses=uses)
    F('@std.json.to_string', 'json.Json.Str(a).to_string()', [Text], Text, write, uses=uses)
    F('@std.json.to_string', 'json.Json.Float(a).to_string()', [Float], Text, write, uses=uses)
    F('@std.json.to_string', 'json.Json.Int(a).to_string()', [Int], Text, write, uses=uses)
    pairs = Vec(Tup(Part_of_few, Int), [0, 1, 2, 5], long=False)
    F(p + 'object', 'json.object(a.map(fn(e) { (e._0, json.Json.Int(e._1)) })).to_string()', [pairs], Text, lambda es: write(dict(es)), uses=uses)

    number = when(lambda v: isinstance(v, (int, float)) and not isinstance(v, bool))
    a_string, an_int, a_bool = when(lambda v: isinstance(v, str)), when(is_int), when(lambda v: isinstance(v, bool))

    def one_of(v):
        return a_string(v) if isinstance(v, str) else str(an_int(v))

    def positive(v):
        return when(lambda n: n > 0)(an_int(v))

    for name, code, of, take in [
        ('json.string', 'json.string()', Text, a_string),
        ('json.int', 'json.int()', Int, an_int),
        ('json.bool', 'json.bool()', Bool, a_bool),
        ('json.float', 'json.float()', Float, lambda v: float(number(v))),
        ('json.raw', 'json.raw().map(fn(v) { v.to_string() })', Text, write),
        ('json.succeed', 'json.succeed(7)', Int, lambda v: 7),
        ('json.fail', 'json.int().and_then(fn(_) { json.fail("no") }).map(fn(n: Int) { n })', Int, when(lambda v: False)),
        ('json.field', 'json.field("a", json.int())', Int, field('a', an_int)),
        ('json.optional_field', 'json.optional_field("a", json.int())', Opt(Int), field('a', an_int, True)),
        ('json.index', 'json.index(1, json.string())', Text, index(1, a_string)),
        ('json.one_of', 'json.one_of([json.int().map(Int.to_string), json.string()])', Text, one_of),
        ('.map', 'json.int().map(fn(n) { n ^ 5 })', Int, lambda v: an_int(v) ^ 5),
        ('.and_then', 'json.int().and_then(fn(n) { if n > 0 { json.succeed(n) } else { json.fail("no") } })', Int, positive),
        ('.nullable', 'json.int().nullable()', Opt(Int), lambda v: None if v is None else (an_int(v),)),
        ('.list', 'json.int().list()', Ints, lambda v: [an_int(x) for x in when(lambda v: isinstance(v, list))(v)]),
        ('.dict', 'json.int().dict().map(fn(d) { d.to_string() })', Text,
         lambda v: '{' + ', '.join(f'{quoted(k)}: {an_int(x)}' for k, x in when(lambda v: isinstance(v, dict))(v).items()) + '}'),
    ]:
        def model(s, take=take):
            value = json_read(s)
            try:
                return ('err', '') if value == BROKEN else ('ok', take(value))
            except Wrong:
                return ('err', '')
        key = '@std.json.' + name.removeprefix('.')
        F(key, f'json.parse(a).and_then({code}.decode)', [Fitting], result(of), model, uses=uses)
    F('@std.json.get', 'json.parse(a).map(fn(v) { v.get("a").map(json.to_string) })', [Fitting], result(Opt(Text)),
      lambda s: ('err', '') if (v := json_read(s)) == BROKEN else ('ok', (write(v['a']),) if isinstance(v, dict) and 'a' in v else None), uses=uses)


# Often what the decoders above want.
Fitting = texts(lambda r: r.choice([lambda: some_json(r), lambda: r.choice(NUMBERS[:14] + STRINGS[:6] + ['null', 'true']),
                                    lambda: '{"b":"x","a":%s}' % r.choice(['1', '-3', '"y"', 'null', '1.0']),
                                    lambda: '[%s]' % ','.join(r.choice(['1', '2', '"z"', '-4']) for _ in range(r.randint(0, 3))),
                                    lambda: '[1,2,3]', lambda: '{"b":2,"a":1}'])())
Part_of_few = texts(lambda r: r.choice(['a', 'b', 'c', 'é"', '']))


# ── @std.html ───────────────────────────────────────────────────────────────
ATTRIBUTES = 'id class lang href rel src alt name value placeholder action method content'.split()
Name = texts(lambda r: r.choice(['p', 'br', 'BR', 'my-card', 'a:b', 'pre', 'x1', '1x', '', 'a b', 'a>', 'a"', 'é', '-a', 'a\n', '_', 'textarea']))
NAME = r'[A-Za-z0-9_:.-]+'


def escaped(s):
    return html.escape(s).replace('&#x27;', '&#39;')


def an_element(name, inside):
    need(re.fullmatch('[A-Za-z]' + NAME[:-1] + '*', name))
    if name.lower() == 'br':
        need(not inside)
        return f'<{name}>'
    kept = '\n' if name in ('pre', 'textarea') and ''.join(inside).startswith('\n') else ''
    return f'<{name}>{kept}{"".join(inside)}</{name}>'


def html_rules(F):
    p, uses = '@std.html.html.', ['html']
    F(p + 'text', 'html.text(a).render()', [Text], Text, escaped, uses=uses)
    F(p + 'raw', 'html.raw(a).render()', [Text], Text, lambda s: s, uses=uses)
    F(p + 'fragment', 'html.fragment(a.map(html.text)).render()', [Texts], Text, lambda xs: ''.join(map(escaped, xs)), uses=uses)
    F(p + 'element', 'html.element(a, b.map(html.text)).render()', [Name, Texts], Text, lambda n, xs: an_element(n, list(map(escaped, xs))), uses=uses)
    Break = texts(lambda r: r.choice(['', '\n', '\n\n', 'a']) + some_text(r))
    F(p + 'element', '(html.pre([html.text(a)]).render(), html.textarea([html.raw(a)]).render())', [Break], Tup(Text, Text),
      lambda s: (an_element('pre', [escaped(s)]), an_element('textarea', [s])), uses=uses)
    q = '@std.html.'
    F(q + 'render', 'html.div([html.p([html.text(a)]), html.br()]).render()', [Text], Text, lambda s: f'<div><p>{escaped(s)}</p><br></div>', uses=uses)
    F(q + 'render_document', 'html.html([html.text(a)]).render_document()', [Text], Text, lambda s: f'<!DOCTYPE html>\n<html>{escaped(s)}</html>', uses=uses)
    F(q + 'attr', 'html.p([]).attr(a, b).render()', [Name, Text], Text, lambda n, v: need(re.fullmatch(NAME, n)) or f'<p {n}="{escaped(v)}"></p>', uses=uses)
    F(q + 'attr', 'html.p([]).attr("x", a).attr("y", b).attr("X", b).render()', [Text, Text], Text, lambda a, b: f'<p X="{escaped(b)}" y="{escaped(b)}"></p>', uses=uses)
    F(q + 'flag', 'html.p([]).flag(a).render()', [Name], Text, lambda n: need(re.fullmatch(NAME, n)) or f'<p {n}></p>', uses=uses)
    F(q + 'flag', 'html.text(a).flag("x").render()', [Text], Text, lambda s: need(False), uses=uses)
    for name in ATTRIBUTES:
        F(q + name, f'html.p([]).{name}(a).render()', [Text], Text, lambda v, n=name: f'<p {n}="{escaped(v)}"></p>', uses=uses)


# ── @std.http ───────────────────────────────────────────────────────────────
URL = ['/', 'a', 'B', '%20', '%C3%A9', '%2F', '%', '%4', '%zz', '%ff', '+', '&', '=', '?', '..', 'x', 'é', '%25']
Target = texts(lambda r: r.choice(['/', '/', '']) + ''.join(r.choice(URL) for _ in range(r.randint(0, 8))))
Query = texts(lambda r: ''.join(r.choice(['x', 'y', '=', '=', '&', '&', '+', '%20', '%', '%ff', 'é', '%78', '1']) for _ in range(r.randint(0, 14))))
Address = texts(lambda r: ''.join(r.choice(['/', 'a', '?', '&', '=', '#', 'é', '%20']) for _ in range(r.randint(0, 6))))
Known = texts(lambda r: r.choice(['x', 'y', 'X', 'Accept', 'accept', 'é', '', 'x y']))
Lines = Vec(Tup(Known, Text), [0, 1, 2, 4], long=False)
HTTP = ['http', 'http.client', 'http.request', 'http.response', 'http.status', 'http.method', 'http.headers', 'http.router', 'http.params', 'json']


def decoded(s, plus=False):
    if re.search('%(?![0-9A-Fa-f]{2})', s):
        return None
    try:
        return urllib.parse.unquote_to_bytes(s.replace('+', ' ') if plus else s).decode()
    except UnicodeDecodeError:
        return None


def pairs_of(query):
    return [tuple(p.partition('=')[::2]) for p in query.split('&') if p]


def param(query, name):
    for k, v in pairs_of(query):
        if decoded(k, True) == name:
            v = decoded(v, True)
            return None if v is None else (v,)


def form(body):
    found = [(decoded(k, True), decoded(v, True)) for k, v in pairs_of(body)]
    return None if any(None in p for p in found) else (found,)


def encoded(pairs):
    return urllib.parse.urlencode(pairs, safe='*').replace('~', '%7E')


def with_param(url, name, value):
    before, sharp, part = url.partition('#')
    path, asks, query = before.partition('?')
    added = encoded([(name, value)])
    return f"{path}?{query}{'' if not query or query.endswith('&') else '&'}{added}{sharp}{part}"


def segments(target):
    path = target.split('?')[0]
    found = [] if path == '/' else [decoded(s) for s in path[1:].split('/')]
    return (found,) if path.startswith('/') and None not in found else None


def named(headers, name):
    return [v for k, v in headers if ascii_lower(k) == ascii_lower(name)]


def ascii_lower(s):
    return ''.join(c.lower() if c.isascii() else c for c in s)


def one(xs):
    return (xs[0],) if xs else None


def without(headers, name):
    return [h for h in headers if not named([h], name)]


def http_rules(F, js_number):
    write = make_rules(js_number)
    uses = HTTP

    def rule(key, *rest):
        F('@std.http' + key, *rest, uses=uses)
    Pairs, Texts0 = Vec(Tup(Text, Text)), Vec(Text)
    shown = f'{{ r := %s\n (r.status.to_int(), r.headers.to_vector(), r.body_text()) }}'
    Shown = Tup(Int, Pairs, Opt(Text))
    rule('.http.text', shown % 'http.text(a)', [Text], Shown, lambda s: (200, [('Content-Type', 'text/plain; charset=utf-8')], (s,)))
    rule('.http.html', shown % 'http.html(a)', [Text], Shown, lambda s: (200, [('Content-Type', 'text/html; charset=utf-8')], (s,)))
    rule('.http.json', shown % 'http.json(.Str(a))', [Text], Shown, lambda s: (200, [('Content-Type', 'application/json')], (write(s),)))
    rule('.http.redirect', shown % 'http.redirect(a)', [Text], Shown, lambda s: (303, [('Location', s)], ('',)))
    rule('.http.from_status', shown % 'http.from_status(.Other(a))', [Int], Shown, lambda n: (n, [], ('',)))
    rule('.http.stream', shown % 'http.stream(a, fn(_) {})', [Text], Shown, lambda s: (200, [('Content-Type', s)], None))

    q = '.request'
    new = 'request.new(.Get, a)'
    rule(q + '.request.new', f'{{ r := {new}\n (r.method.to_string(), r.path, r.query) }}', [Target], Tup(Text, Text, Text),
         lambda t: ('GET', *t.partition('?')[::2]))
    a_request = 'request.new(.Get, "/").with_header("x", "1")'
    for name, model in ('with_header', lambda n, v: without([('x', '1')], n) + [(n, v)]), ('add_header', lambda n, v: [('x', '1'), (n, v)]):
        rule(f'{q}.{name}', f'{a_request}.{name}(a, b).headers.to_vector()', [Known, Text], Pairs, model)
    rule(q + '.with_body', a_request + '.with_body(a).body', [Bytes], Bytes, lambda b: b)
    rule(q + '.with_json', f'{{ r := {a_request}.with_json(.Str(a))\n (r.headers.to_vector(), r.body_text()) }}', [Text], Tup(Pairs, Opt(Text)),
         lambda s: ([('x', '1'), ('Content-Type', 'application/json')], (write(s),)))
    rule(q + '.with_form', f'{{ r := {a_request}.with_form(a)\n (r.headers.to_vector(), r.body_text()) }}', [Pairs], Tup(Pairs, Opt(Text)),
         lambda ps: ([('x', '1'), ('Content-Type', 'application/x-www-form-urlencoded')], (encoded(ps),)))
    rule(q + '.segments', new + '.segments()', [Target], Opt(Texts0), segments)
    rule(q + '.params', 'request.new(.Get, "/?${a}").params().map(fn(p) { p.to_vector() })', [Query], Opt(Pairs), form)
    rule(q + '.param', 'request.new(.Get, "/?${a}").param(b)', [Query, Known], Opt(Text), param)
    body = '{ r := request.new(.Post, "/")\n r.body = a\n r.%s }'
    rule(q + '.body_text', body % 'body_text()', [Bytes], Opt(Text), utf8)
    rule(q + '.body_json', (body % 'body_json().map(fn(v) { v.to_string() })').replace('body = a', 'body = a.utf8_bytes()'), [Json], result(Text),
         lambda s: ('err', '') if (v := json_read(s)) == BROKEN else ('ok', write(v)))
    rule(q + '.form', (body % 'form().map(fn(p) { p.to_vector() })').replace('body = a', 'body = a.utf8_bytes()'), [Query], Opt(Pairs), form)

    q = '.client'
    call = '{ c := %s\n (c.method.to_string(), c.url, c.headers.to_vector(), (String.from_utf8(c.body), c.timeout_ms, c.max_body)) }'
    Called = Tup(Text, Text, Pairs, Tup(Opt(Text), Int, Int))
    X = [('x', '1')]
    called = lambda url, method='PUT', headers=X, body='', ms=30000, most=10485760: (method, url, headers, ((body,), ms, most))
    for method in 'get', 'post', 'put', 'patch', 'delete':
        rule(f'{q}.client.{method}', call % f'client.{method}(a)', [Text], Called, lambda u, m=method: called(u, m.upper(), []))
    rule(q + '.client.call', call % 'client.call(.Other(a), b)', [Text, Text], Called, lambda m, u: called(u, m, []))
    a_call = 'client.put("/").with_header("x", "1")'
    for name, model in ('with_header', lambda n, v: without(X, n) + [(n, v)]), ('add_header', lambda n, v: X + [(n, v)]):
        rule(f'{q}.{name}', call % f'{a_call}.{name}(a, b)', [Known, Text], Called, lambda n, v, m=model: called('/', headers=m(n, v)))
    rule(q + '.with_body', a_call + '.with_body(a).body', [Bytes], Bytes, lambda b: b)
    rule(q + '.with_json', call % f'{a_call}.with_json(.Str(a))', [Text], Called,
         lambda s: called('/', headers=X + [('Content-Type', 'application/json')], body=write(s)))
    rule(q + '.with_form', call % f'{a_call}.with_form(a)', [Pairs], Called,
         lambda ps: called('/', headers=X + [('Content-Type', 'application/x-www-form-urlencoded')], body=encoded(ps)))
    rule(q + '.with_param', 'client.get(a).with_param(b, c).url', [Address, Text, Text], Text, with_param)
    rule(q + '.with_timeout', call % f'{a_call}.with_timeout(a)', [Int], Called, lambda n: called('/', ms=n))
    rule(q + '.with_max_body', call % f'{a_call}.with_max_body(a)', [Int], Called, lambda n: called('/', most=n))
    rule(q + '.to_string', '[client.ClientError.BadCall(a), .Timeout, .TooLarge, .Other(a)].map(client.to_string)', [Text], Texts0,
         lambda s: [s, 'timeout', 'the answer is longer than allowed', s])

    q = '.response'
    with_headers = f'http.Response.{{ status: .Ok, headers: headers.from(a), body: .Empty }}'
    rule(q + '.with_status', 'http.text("").with_status(.Other(a)).status.to_int()', [Int], Int, lambda n: n)
    rule(q + '.with_header', f'{with_headers}.with_header(b, c).headers.to_vector()', [Lines, Known, Text], Pairs, lambda hs, n, v: without(hs, n) + [(n, v)])
    rule(q + '.add_header', f'{with_headers}.add_header(b, c).headers.to_vector()', [Lines, Known, Text], Pairs, lambda hs, n, v: hs + [(n, v)])
    rule(q + '.body_text', 'http.Response.{ status: .Ok, headers: headers.from([]), body: .Bytes(a) }.body_text()', [Bytes], Opt(Text), utf8)
    rule(q + '.body_json', 'http.text(a).body_json().map(fn(v) { v.to_string() })', [Json], result(Text),
         lambda s: ('err', '') if (v := json_read(s)) == BROKEN else ('ok', write(v)))

    q = '.status'
    Code = Type('Int', lambda r, e: r.choice([r.randint(100, 599), r.choice([200, 303, 404, 500, 0, -1, 700]), some_int(r)]), Int.data, Int.read, Int.show, str)
    rule(q + '.status.from_int', '(status.from_int(a).to_int(), status.from_int(a) == .Other(a))', [Code], Tup(Int, Bool), lambda n: (n, True))
    rule(q + '.to_int', '(http.Status.Other(a).to_int(), http.Status.NotFound.to_int())', [Code], Tup(Int, Int), lambda n: (n, 404))
    rule(q + '.to_string', 'status.from_int(a).to_string().starts_with(a.to_string())', [Code], Bool, lambda n: True)
    rule(q + '.to_string', '[http.Status.NotFound, .Other(200), .Other(799)].map(status.to_string)', [], Texts0, lambda: ['404 Not Found', '200 OK', '799'])
    for name, digit in ('is_success', 2), ('is_redirect', 3), ('is_client_error', 4), ('is_server_error', 5):
        rule(f'{q}.{name}', f'status.from_int(a).{name}()', [Code], Bool, lambda n, d=digit: d * 100 <= n < d * 100 + 100)

    Method = texts(lambda r: r.choice(['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'get', 'X', '']))
    rule('.method.method.from_string', '(method.from_string(a) == method.from_string(b), method.from_string(a) == .Get)', [Method, Method], Tup(Bool, Bool),
         lambda a, b: (a == b, a == 'GET'))
    rule('.shutdown.to_string', '[http.Shutdown.AllDone, .StillRunning(1), .StillRunning(2)].map(fn(s) { s.to_string() })', [], Texts0,
         lambda: ['all handlers and streams are done', '1 handler or stream still runs', '2 handlers or streams still run'])
    rule('.method.to_string', 'method.from_string(a).to_string()', [Method], Text, lambda s: s)
    q, of = '.headers', 'headers.from(a)'
    rule(q + '.headers.from', of + '.to_vector()', [Lines], Pairs, lambda hs: hs)
    rule(q + '.to_vector', of + '.to_vector()', [Lines], Pairs, lambda hs: hs)
    rule(q + '.get', of + '.get(b)', [Lines, Known], Opt(Text), lambda hs, n: one(named(hs, n)))
    rule(q + '.all', of + '.all(b)', [Lines, Known], Texts0, named)
    rule(q + '.remove', of + '.remove(b).to_vector()', [Lines, Known], Pairs, without)
    rule(q + '.set', of + '.set(b, c).to_vector()', [Lines, Known, Text], Pairs, lambda hs, n, v: without(hs, n) + [(n, v)])
    rule(q + '.add', of + '.add(b, c).to_vector()', [Lines, Known, Text], Pairs, lambda hs, n, v: hs + [(n, v)])
    rule(q + '.to_string', of + '.to_string()', [Lines], Text, lambda hs: ', '.join(f'{n}: {v}' for n, v in hs))

    q = '.router'
    routes = [('GET', '/'), ('GET', '/a'), ('POST', '/a'), ('GET', '/a/:x'), ('DELETE', '/:y/b'), ('PUT', '/a/b'), ('HEAD', '/:x/:y'), ('PATCH', '/ é/')]
    answers = 'fn(p) { fn(r) { http.text("%d ${p.get("x")} ${p.get("y")} ${r.method}") } }'
    listed = ''.join(f'.{m.lower()}("{path}", {answers % i})' if m != 'HEAD' else f'.route(.Head, "{path}", {answers % i})' for i, (m, path) in enumerate(routes))
    asked = f'{{ r := router.new(){listed}.handler()(request.new(method.from_string(a), b))\n (r.status.to_int(), r.body_text().unwrap(), r.headers.get("Allow")) }}'
    Path = texts(lambda r: '/' + '/'.join(r.choice(['a', 'b', 'c', '', '%20%C3%A9', 'a%2Fb', '%']) for _ in range(r.choice([0, 1, 1, 2, 2, 3]))))
    for name in 'router.new', 'get', 'post', 'put', 'patch', 'delete', 'route', 'handler':
        rule(f'{q}.{name}', asked, [Method, Path], Tup(Int, Text, Opt(Text)), lambda m, path: routed(routes, m, path))
    Pattern = texts(lambda r: r.choice(['/', 'a', '', '/:', '/:a/:b', '/:a/:a', '/a/:', '/a:', ':a']))
    rule(q + '.route', 'router.new().route(.Get, a, fn(_) { fn(_) { http.from_status(.Ok) } }).handler()(request.new(.Get, "/")).status.to_int()', [Pattern], Int, pattern_status)
    q, of = '.params', 'params.from(a)'
    rule(q + '.params.from', of + '.to_vector()', [Lines], Pairs, lambda ps: ps)
    rule(q + '.to_vector', of + '.to_vector()', [Lines], Pairs, lambda ps: ps)
    rule(q + '.get', of + '.get(b)', [Lines, Known], Opt(Text), lambda ps, n: one([v for k, v in ps if k == n]))
    rule(q + '.all', of + '.all(b)', [Lines, Known], Texts0, lambda ps, n: [v for k, v in ps if k == n])
    rule(q + '.to_string', of + '.to_string()', [Lines], Text, lambda ps: ', '.join(f'{n}={v}' for n, v in ps))
    parser_rules(F)


def utf8(b):
    try:
        return (bytes(b).decode(),)
    except UnicodeDecodeError:
        return None


def pattern_status(path):
    names = [s[1:] for s in path.split('/')[1:] if s.startswith(':')]
    need(path.startswith('/') and '' not in names and len(set(names)) == len(names))
    return 200 if path == '/' else 404


def routed(routes, method, path):
    found = segments(path)
    if not found:
        return 400, '400 Bad Request', None
    fitting = []
    for i, (m, pattern) in enumerate(routes):
        parts = [] if pattern == '/' else pattern[1:].split('/')
        if len(parts) == len(found[0]) and all(s != '' if p.startswith(':') else p == s for p, s in zip(parts, found[0])):
            fitting.append((i, m, {p[1:]: s for p, s in zip(parts, found[0]) if p.startswith(':')}))
    for wanted in [method] + ['GET'] * (method == 'HEAD'):
        for i, m, params in fitting:
            if m == wanted:
                x, y = (f'Some({quoted(params[k])})' if k in params else 'None' for k in 'xy')
                return 200, f'{i} {x} {y} {method}', None
    if not fitting:
        return 404, '404 Not Found', None
    allow = [n for _, m, _ in fitting for n in ([m, 'HEAD'] if m == 'GET' else [m])]
    return 405, '405 Method Not Allowed', (', '.join(dict.fromkeys(allow)),)


# ── @std.http.parser ────────────────────────────────────────────────────────
HEADS = ['Host: h\r\n'] * 8 + ['Content-Length: 3\r\n', 'content-length:  3 \r\n', 'Transfer-Encoding: chunked\r\n', 'Transfer-Encoding: gzip\r\n', 'Connection: close\r\n',
         'Connection: a, keep-alive\r\n', 'Expect: 100-continue\r\n', 'X: é\t!\r\n', 'Content-Length: 99\r\n', 'Expect: x\r\n', 'X : y\r\n']
BODIES = ['', 'abc', 'abc', '3\r\nabc\r\n0\r\n\r\n', '1;x=y\r\na\r\n02\r\nbc\r\n0\r\nA: b\r\n\r\n', '3\r\nabcd\r\n', '0\r\n\r\n', 'FF\r\n']
STATUS = {400: 'Bad Request', 413: 'Content Too Large', 417: 'Expectation Failed', 431: 'Request Header Fields Too Large', 505: 'HTTP Version Not Supported'}
MOST = 60                                                                                       # of a body
SHOW_STEPS = r'''{
 out: Vector<String> = []
 p := parser.new(.{ head: 2000, body: 60 })
 rest := a.utf8_bytes()
 for true {
   case p.next() {
     .NeedsMore(q) => {
       p = q
       if rest.is_empty() { break }
       p = .feed(rest.take(b))
       rest = .drop(b)
     },
     .SendContinue(q) => p = q,
     .Complete(i, q) => {
       r := i.request
       out = .append("${r.method}|${r.path}|${r.query}|${r.headers.to_vector().map(fn(h) { "${h._0}=${h._1}" }).join(",")}|${r.body_text()}|${i.stays_open}|${i.takes_chunks}")
       p = q
     },
     .Refused(s) => {
       out = .append("${s}")
       break
     },
   }
 }
 out.append("${p.is_idle()}")
}'''


def some_requests(r):
    def request():
        first = r.choice(['GET / HTTP/1.1', 'POST /a%20?b HTTP/1.1', 'PUT /x HTTP/1.0', 'GET / HTTP/1.1', 'OPTIONS * HTTP/1.1', 'GET / HTTP/2.0', '']) if r.random() < .5 else 'GET / HTTP/1.1'
        if r.random() < .6:                                                          # head and body fit together
            head, body = r.choice([('', ''), ('Content-Length: 3\r\n', 'abc'), *[('Transfer-Encoding: chunked\r\n', b) for b in BODIES[3:]]])
            return f'{first}\r\nHost: h\r\n{head}\r\n{body}'
        lines = [r.choice(HEADS) for _ in range(r.randint(0, 2))] + ['Host: h\r\n'] * (r.random() < .7)
        r.shuffle(lines)
        return f'{first}\r\n{"".join(lines)}\r\n{r.choice(BODIES)}'
    return changed(r, ''.join(request() for _ in range(r.randint(1, 3))), ['\r', '\n', '\r\n', ' ', ':', '\t', '0', '3', '\0', 'é', ';', 'a', 'HTTP/1.1'])


class Refused(Exception):
    pass


class More(Exception):
    pass


def parsed(text, _):
    """Reads with one position in all the bytes, where the library keeps a state between the pieces."""
    data, at, out = text.encode(), 0, []

    def line():
        nonlocal at
        end = data.find(b'\n', at)
        found = data[at:end + 1] if end >= 0 else data[at:]
        if re.search(rb'[\0-\x08\x0b\x0c\x0e-\x1f\x7f]|\r[^\n]|(?<!\r)\n', found):
            raise Refused(400)
        if end < 0:
            raise More
        at = end + 1
        # A byte-counted body can split a UTF-8 character before the next line.
        try:
            return found[:-2].decode()
        except UnicodeDecodeError:
            raise Refused(400) from None

    def take(n):
        nonlocal at
        if len(data) - at < n:
            raise More
        at += n
        return data[at - n:at]

    def header():
        m = re.fullmatch(r"([-!#$%&'*+.^_`|~0-9A-Za-z]+):[ \t]*(.*?)[ \t]*", text_line := line())
        if text_line and not m:
            raise Refused(400)
        return m and m.groups()

    def body(headers, new):
        lengths, codings = named(headers, 'Content-Length'), named(headers, 'Transfer-Encoding')
        if codings:
            if lengths or [c.lower() for c in codings] != ['chunked'] or not new:
                raise Refused(400)
            return None
        if len(lengths) > 1 or lengths and not re.fullmatch('[0-9]+', lengths[0]):
            raise Refused(400)
        n = int(lengths[0]) if lengths else 0
        if n > MOST:
            raise Refused(413)
        return n

    def chunks():
        all_of_it = b''
        while True:
            m = re.fullmatch('([0-9A-Fa-f]{1,16})(;.*)?', line())
            if not m:
                raise Refused(400)
            n = int(m[1], 16)
            if n + len(all_of_it) > MOST:
                raise Refused(413)
            if n == 0:
                while header():
                    pass
                return all_of_it
            all_of_it += take(n)
            if take(2) != b'\r\n':
                raise Refused(400)

    try:
        while True:
            begun = at
            first = line()
            if first == '':
                continue
            m = re.fullmatch(r"([-!#$%&'*+.^_`|~0-9A-Za-z]+) ([^ ]*) HTTP/([0-9]\.[0-9])", first)
            if not m:
                raise Refused(400)
            method, target, version = m.groups()
            if version not in ('1.0', '1.1'):
                raise Refused(505)
            if not (re.fullmatch(r'/[!"$-~]*', target) or target == '*' and method == 'OPTIONS'):
                raise Refused(400)
            new, headers = version == '1.1', []
            while h := header():
                headers.append(h)
            hosts = len(named(headers, 'Host'))
            if hosts > 1 or new and not hosts:
                raise Refused(400)
            length = body(headers, new)

            def words(name):
                return [w.strip(' \t').lower() for v in named(headers, name) for w in v.split(',')]
            if new and set(words('Expect')) - {'100-continue'}:
                raise Refused(417)
            content = chunks() if length is None else take(length)
            wishes = words('Connection')
            stays = 'close' not in wishes and (new or 'keep-alive' in wishes)
            shown = utf8(content)
            path, _, query = target.partition('?')
            out.append('|'.join([method, path, query, ','.join(f'{k}={v}' for k, v in headers), 'None' if shown is None else f'Some({quoted(shown[0])})', str(stays).lower(), str(new).lower()]))
    except More:
        return out + [str(begun == len(data)).lower()]
    except Refused as e:
        # What the parser was before, which had everything up to the last piece.
        return out + [f'{e.args[0]} {STATUS[e.args[0]]}']


def parser_rules(F):
    uses = ['http.parser']
    # Whether it is idle says nothing after an error, so that is left out there.
    code = SHOW_STEPS.replace(' out.append("${p.is_idle()}")', ' if out.last().unwrap_or("").contains("|") or out.is_empty() { out.append("${p.is_idle()}") } else { out }')
    Requests = texts(some_requests)
    Piece = Type('Int', lambda r, e: r.choice([1, 2, 7, 50, 10000]), Int.data, Int.read, Int.show, str)
    for name in 'parser.new', 'feed', 'next', 'is_idle':
        F('@std.http.parser.' + name, code, [Requests, Piece], Vec(Text), parsed, uses=uses)


def rules(F, js_number):
    json_rules(F, js_number)
    html_rules(F)
    http_rules(F, js_number)
