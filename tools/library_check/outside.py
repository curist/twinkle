"""Functions that reach outside the program: files, standard streams, arguments, time. Python prepares the
surroundings, and afterwards looks at what the program left there."""
import os
import re
import subprocess
import tempfile
import time

from check import LIMIT, limited, not_killed

KEYS = ('', 'outside')            # what --only has to be for these to run
DATA = bytes(range(256)) * 5
TEXT = 'é 日本\n👍 \0end'

PROGRAM = r'''
use @std.buffer
use @std.fs
use @std.io.stdin
use @std.io.stdout
use @std.io.stderr
use @std.http
use @std.net
use @std.proc
use @std.time
use @std.timestamp

fn check(key: String, ok: Bool) { println("${key} ${ok}") }
fn failed<T>(r: Result<T, fs.FsError>) String {
  case r {
    .Ok(_) => "ok",
    .Err(e) => case e.kind {
      .NotFound => "not found",
      .InvalidUtf8 => "utf8",
      _ => "other",
    },
  }
}
text := "\u{e9} \u{65e5}\u{672c}\n\u{1f44d} \u{0}end"
data := collect i in 0..1280 { Byte.from_int(i % 256).unwrap() }
check("@std.fs.read_bytes", fs.read_bytes("data").unwrap_or([]) == data)
check("@std.fs.read_bytes", failed(fs.read_bytes("missing")) == "not found")
check("@std.fs.read_buffer", fs.read_buffer("data").map(fn(b) { b.to_bytes() }).unwrap_or([]) == data)
check("@std.fs.read_text", fs.read_text("caf\u{e9}/text").unwrap_or("") == text)
check("@std.fs.read_text", failed(fs.read_text("data")) == "utf8")
check("@std.fs.write_text", fs.write_text("out_text", text).is_ok())
check("@std.fs.write_text", failed(fs.write_text("missing/x", text)) == "not found")
check("@std.fs.write_bytes", fs.write_bytes("out_bytes", data).is_ok())
check("@std.fs.write_buffer", fs.write_buffer("out_buffer", buffer.from_bytes(data)).is_ok())
check("@std.fs.mkdirp", fs.mkdirp("d/e/\u{e9}").is_ok() and fs.mkdirp("d/e").is_ok())
check("@std.fs.exists", fs.exists("data") and fs.exists("caf\u{e9}") and !fs.exists("missing"))
names := fs.list_dir("caf\u{e9}").unwrap_or([]).map(fn(e) {
  case e.kind { .File => "${e.name}:f", .Dir => "${e.name}:d", .Other => e.name }
}).sort()
check("@std.fs.list_dir", names == ["sub:d", "text:f"])
info := fs.info("data")
check("@std.fs.info", info.map(fn(i) { i.size }).unwrap_or(0) == data.len() and failed(fs.info("missing")) == "not found")
check("@std.fs.info", info.map(fn(i) { i.modified }).unwrap_or(0) == 1000000000)
check("@std.fs.touch", fs.touch("data").is_ok() and failed(fs.touch("missing")) == "not found")
check("@std.fs.touch", fs.info("data").map(fn(i) { i.modified }).unwrap_or(0) > 1000000000)
check("@std.fs.rename", fs.rename("old", "new").is_ok() and failed(fs.rename("old", "new")) == "not found")
check("@std.fs.remove", fs.remove("useless").is_ok() and failed(fs.remove("useless")) == "not found")
new_dir := fs.make_temp_dir().unwrap_or("")
check("@std.fs.error_at", fs.error_at("x", .NotFound) == .{ kind: .NotFound, path: "x", new_path: .None })
check("@std.fs.make_temp_dir", new_dir.starts_with("/") and fs.list_dir(new_dir).map(fn(all) { all.len() }).unwrap_or(1) == 0)
check("@std.fs.make_temp_dir", fs.make_temp_dir().map(fn(other) { other != new_dir and fs.remove(other).is_ok() }).unwrap_or(false))
new_file := fs.make_temp_file().unwrap_or("")
check("@std.fs.make_temp_file", new_file.starts_with("/") and fs.read_text(new_file).unwrap_or("x") == "" and fs.remove(new_file).is_ok())
check("@std.fs.remove_all", fs.mkdirp("${new_dir}/a/b").is_ok() and fs.write_text("${new_dir}/a/c", "c").is_ok())
check("@std.fs.remove_all", fs.remove_all(new_dir).is_ok() and !fs.exists(new_dir) and failed(fs.remove_all(new_dir)) == "not found")
cmd := proc.command(["sh", "-c", "pwd; printf '%s' \"$1$LIBRARY_CHECK_MORE\"; printf no >&2; exit 5", "sh", "a  \u{e9}"])
cmd.folder = "caf\u{e9}/sub"
cmd.env["LIBRARY_CHECK_MORE"] = "|b"
case cmd.run() {
  .Ok(done) => {
    check("@std.proc.command", done.stdout.ends_with("/caf\u{e9}/sub\na  \u{e9}|b"))
    check("@std.proc.run", done.exit_code == 5 and done.stderr == "no")
  },
  .Err(_) => check("@std.proc.run", false),
}
check("@std.proc.args", proc.args().drop_first() == ["one", "", "--two", "\u{e9} 3"])
check("@std.proc.env", proc.env("LIBRARY_CHECK") == Option.Some("a=\u{e9}") and proc.env("LIBRARY_CHECK_NOT").is_none())
check("@std.proc.cwd", proc.cwd().ends_with("work"))
t0 := time.now()
time.sleep(30)
passed := time.now() - t0
// A busy machine may take longer, but it must not be too short.
check("@std.time.sleep", passed >= 29.0)
check("@std.time.now", time.now() >= t0)
// Not a clock of Python: the program may run on another machine, and the clock of a container is some ms off.
fn seconds_of_date() Int {
  proc.command(["date", "+%s"]).run().ok().and_then(fn(done) { Int.from_string(done.stdout.trim()) }).unwrap()
}
first := seconds_of_date()
now := timestamp.now().to_unix_ms()
check("@std.timestamp.timestamp.now", first * 1000 <= now and now < (seconds_of_date() + 1) * 1000)
check("@std.io.stdin.is_terminal", !stdin.is_terminal())
check("@std.io.stdout.is_terminal", !stdout.is_terminal())
check("@std.io.stderr.is_terminal", !stderr.is_terminal())
l := net.listen("127.0.0.1", 0).unwrap()
check("@std.net.listen", net.listen("127.0.0.1", l.port()).is_err())
check("@std.net.port", l.port() > 0)
near := net.connect("127.0.0.1", l.port(), 600000).unwrap()
check("@std.net.connect", net.connect("127.0.0.1", 65536, 600000).is_err())
far := l.accept().unwrap()
check("@std.net.write", near.write(data, 600000).is_ok())
near.close()
check("@std.net.close", near.write(data, 600000).is_err())
came: Vector<Byte> = []
for true {
  more := far.read(100, 600000).unwrap()
  if more.len() == 0 { break }
  came = .concat(more)
}
check("@std.net.read", came == data)
l.stop()
check("@std.net.accept", l.accept().is_none())
check("@std.net.stop", net.connect("127.0.0.1", l.port(), 600000).is_err())
options := http.on_port(0)
check("@std.http.http.on_port", options == http.Options.{ host: "127.0.0.1", port: 0, max_body: 1048576, max_connections: 1000 })
server := http.start(fn(req) { http.text("at ${req.path}") }, options).unwrap()
client := net.connect("127.0.0.1", server.port(), 600000).unwrap()
check("@std.http.port", client.write("GET /a HTTP/1.1\r\nHost: h\r\nConnection: close\r\n\r\n".utf8_bytes(), 600000).is_ok())
answer: Vector<Byte> = []
for true {
  more := client.read(100, 600000).unwrap()
  if more.len() == 0 { break }
  answer = .concat(more)
}
client.close()
check("@std.http.http.start", String.from_utf8(answer).unwrap().ends_with("at /a"))
in_use := http.serve(fn(_) { http.text("") }, http.on_port(server.port()))
check("@std.http.http.serve", in_use == .Err(http.ServeError.AddressInUse))
check("@std.http.to_string", "${http.ServeError.AddressInUse}" == "the address is in use")
server.stop()
check("@std.http.wait", server.wait() == .AllDone)
check("@std.http.stop", net.connect("127.0.0.1", server.port(), 600000).is_err())
got: Vector<Byte> = stdin.read_timeout(5, 600000)
check("@std.io.stdin.read_timeout", got.len() > 0 and got.len() <= 5)
small := true
for true {
  chunk := stdin.read_chunk(100)
  if chunk.len() == 0 { break }
  small = small and chunk.len() <= 100
  got = .concat(chunk)
}
check("@std.io.stdin.read_chunk", small and got == data)
check("@std.io.stdin.eof", stdin.eof())
print("Io.print ${1}")
println("")
stdout.write_text("[${text}]")
stdout.write_bytes([104, 105].map(fn(n) { Byte.from_int(n).unwrap() }))
println("|")
eprint(1.5)
eprintln([1, 2])
stderr.write_text("\u{e9}")
stderr.write_bytes("a".utf8_bytes())
proc.exit(7)
'''

# Native programs have no client yet, so this is one of its own.
CLIENT = r'''
use @std.http
use @std.http.client
server := http.start(fn(req) { http.text("at ${req.path}") }, http.on_port(0)).unwrap()
there := "http://127.0.0.1:${server.port()}/a"
res := client.get(there).with_timeout(600000).send().unwrap()
println("@std.http.client.send ${res.status == .Ok and res.body_text() == .Some("at /a")}")
reply := client.get(there).with_timeout(600000).open().unwrap()
println("@std.http.client.open ${reply.status == .Ok and reply.read() == .Ok("at /a".utf8_bytes())}")
reply.close()
server.stop()
'''


def check(compiler, has_client=True):
    """Yields (function, whether it did what it should)."""
    with tempfile.TemporaryDirectory() as root:
        work = f'{root}/work'
        os.makedirs(f'{work}/café/sub')
        for name, data in [('data', DATA), ('café/text', TEXT.encode()), ('p.tw', PROGRAM.encode()), ('c.tw', CLIENT.encode()), ('e.tw', b'error("why: ${1 + 1}")')]:
            with open(f'{work}/{name}', 'wb') as f:
                f.write(data)
        for name in 'old', 'new', 'useless':
            with open(f'{work}/{name}', 'w') as f:
                f.write(name)
        os.utime(f'{work}/data', (1000000000, 1000000000))
        env = {**os.environ, 'LIBRARY_CHECK': 'a=é', 'NO_COLOR': '1'}

        def run(*arguments, **more):
            command = [compiler, 'run', *arguments]
            p = subprocess.run(limited(command, LIMIT), cwd=work, env=env, capture_output=True, timeout=20 * LIMIT, **more)
            not_killed(p.returncode, command)
            return p

        p = run('p.tw', '--', 'one', '', '--two', 'é 3', input=DATA)
        out = p.stdout.decode(errors='replace')
        seen = [line.rsplit(' ', 1) for line in out.split('\n') if line.startswith('@std')]
        yield from ((key, value == 'true') for key, value in seen)
        if '@std.io.stdin.eof' not in [key for key, _ in seen]:
            raise SystemExit('the program for files and streams stopped early:\n' + out + p.stderr.decode(errors='replace'))
        yield 'I/O.print', 'Io.print 1\n' in out
        yield 'I/O.println', 'Io.print 1\n' in out
        rest = out.split('Io.print 1\n')[-1]
        for name in ('stdout.write_text', 'stdout.write_bytes'):
            yield f'@std.io.{name}', rest == f'[{TEXT}]hi|\n'
        for name in ('I/O.eprint', 'I/O.eprintln', '@std.io.stderr.write_text', '@std.io.stderr.write_bytes'):
            yield name, p.stderr.decode() == '1.5[1, 2]\néa'
        yield '@std.proc.exit', p.returncode == 7
        for name, want in [('out_text', TEXT.encode()), ('out_bytes', DATA), ('out_buffer', DATA)]:
            with open(f'{work}/{name}', 'rb') as f:
                yield {'out_text': '@std.fs.write_text', 'out_bytes': '@std.fs.write_bytes', 'out_buffer': '@std.fs.write_buffer'}[name], f.read() == want
        with open(f'{work}/new') as f:
            yield '@std.fs.rename', f.read() == 'old' and not os.path.exists(f'{work}/old')
        yield '@std.fs.remove', not os.path.exists(f'{work}/useless')
        yield '@std.fs.mkdirp', os.path.isdir(f'{work}/d/e/é')
        p = run('c.tw')
        for name in ('@std.http.client.send', '@std.http.client.open'):
            yield name, f'{name} true\n' in p.stdout.decode() if has_client else b'a native program has no `@std.http.client` yet' in p.stderr
        p = run('e.tw')
        yield 'I/O.error', p.returncode == 1 and b'why: 2' in p.stderr
