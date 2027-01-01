"""Puts code into a finished program: put_together.py BASE OUT MB. Signs it for macOS itself (ad hoc), as linkers do."""
import hashlib, os, struct, sys

PAGE = 0x4000
up = lambda n, to: (n + to - 1) // to * to


def image(mb):
    # x0 is the address of the variables: add 42 to the first one and return it.
    code = struct.pack('<5I', 0xF9400008, 0x9100A908, 0xF9000008, 0x2A0803E0, 0xD65F03C0)
    size = mb * 1048576 + 12345
    head = b'TWINKLE1'.ljust(32, b'\0') + struct.pack('<Q', size)
    return (head.ljust(64, b'\0') + code).ljust(size - 1, b'\1') + bytes([77])


def signature(body, name, text_size):
    """One code directory with the SHA-256 of each page of 4 KB. Nothing else is needed for an ad hoc signature."""
    name = name.encode() + b'\0'
    pages = [hashlib.sha256(body[i:i + 4096]).digest() for i in range(0, len(body), 4096)]
    hashes = 88 + len(name)
    directory = struct.pack('>9I4BI', 0xFADE0C02, hashes + 32 * len(pages), 0x20400, 0x20002, hashes, 88, 0, len(pages), len(body), 32, 2, 0, 12, 0)
    directory += struct.pack('>3I4Q', 0, 0, 0, 0, 0, text_size, 1) + name + b''.join(pages)
    return struct.pack('>5I', 0xFADE0CC0, 20 + len(directory), 1, 0, 20) + directory


def mach(base, code, name, variables=1 << 20):
    b = bytearray(base)
    count = struct.unpack_from('<I', b, 16)[0]
    at, places = 32, {}
    commands = []
    for _ in range(count):
        kind, size = struct.unpack_from('<2I', b, at)
        commands.append((kind, at))
        if kind == 0x19:
            places[b[at + 8:at + 24].rstrip(b'\0').decode()] = at
        at += size
    seg = lambda n: struct.unpack_from('<4Q', b, places[n] + 24)  # address, room, place in the file, size there
    c, d, link = seg('__TWCODE'), seg('__TWDATA'), seg('__LINKEDIT')
    assert c[2] < d[2] < link[2] and c[0] < d[0] < link[0], 'the order of the segments'
    grown = up(len(code), PAGE)
    new_d = (c[0] + grown, variables, c[2] + grown, d[3])
    new_link = (new_d[0] + variables, link[1], new_d[2] + d[3], link[3])
    shift = new_link[2] - link[2]
    signed_at = None
    for kind, at in commands:
        kind &= 0x7FFFFFFF
        if kind == 2:  # symbols: two places
            for o in (8, 16): struct.pack_into('<I', b, at + o, struct.unpack_from('<I', b, at + o)[0] + shift)
        elif kind == 0xB:  # more symbols: places that are 0 do not exist
            for o in (32, 40, 48, 56, 64, 72):
                v = struct.unpack_from('<I', b, at + o)[0]
                if v: struct.pack_into('<I', b, at + o, v + shift)
        elif kind in (0x1D, 0x1E, 0x26, 0x29, 0x2B, 0x2E, 0x33, 0x34, 0x36):
            v, n = struct.unpack_from('<2I', b, at + 8)
            struct.pack_into('<I', b, at + 8, v + shift)
            if kind == 0x1D: signed_at = (at, v)
        elif kind == 0x22: raise SystemExit('old kind of fixups, not expected')
    old_end = signed_at[1]
    for n, v in (('__TWCODE', (c[0], grown, c[2], grown)), ('__TWDATA', new_d)):
        struct.pack_into('<4Q', b, places[n] + 24, *v)
        struct.pack_into('<2QI', b, places[n] + 72 + 32, v[0], min(v[1], len(code)) if n == '__TWCODE' else v[3], v[2])
    end = up(old_end + shift, 16)
    length = 20 + 88 + len(name) + 1 + 32 * up(end, 4096) // 4096 + 64
    struct.pack_into('<2I', b, signed_at[0] + 8, end, length)
    size = end + length - new_link[2]
    struct.pack_into('<4Q', b, places['__LINKEDIT'] + 24, new_link[0], up(size, PAGE), new_link[2], size)
    body = bytes(b[:c[2]]) + code.ljust(grown, b'\0') + bytes(b[d[2]:d[2] + d[3]]) + bytes(b[link[2]:old_end])
    body = body.ljust(end, b'\0')
    return body + signature(body, name, seg('__TEXT')[3]).ljust(length, b'\0')


def elf(base, code):
    at = up(len(base), 0x10000)  # pages of up to 64 KB
    return base.ljust(at, b'\0') + code + struct.pack('<2Q', at, 0x31444E45454C5754)


base, out, mb = open(sys.argv[1], 'rb').read(), sys.argv[2], int(sys.argv[3])
made = elf(base, image(mb)) if base[:4] == b'\x7fELF' else mach(base, image(mb), os.path.basename(out))
if os.path.exists(out): os.remove(out)
with open(out, 'wb') as f: f.write(made)
os.chmod(out, 0o755)
