"""String literals and method bodies of a .NET assembly (Assembly-CSharp.dll of the 2017 client, Mono / Unity 5.4).

patch() gives new text to #US strings and turns methods into "return null":
  - the #US heap keeps every old string at its old offset; each new text is appended, and every ldstr of a changed
    string gets the new token (method bodies are rewritten in place: tokens are 4 bytes);
  - the grown metadata is copied to the end of the last PE section (the header has no room for a new section) and the
    CLI header points to it; the old metadata stays as dead bytes;
  - a stubbed method gets a tiny header and the code "ldnull; ret" (its old body is longer, so it fits in place).
Only ECMA-335 tables 0x00-0x06 are read (enough to find every MethodDef row)."""
import struct

TABLE_ROWS = 64
# coded index: (tag bits, tables)
CODED = {
    "TypeDefOrRef": (2, [0x02, 0x01, 0x1B]),
    "ResolutionScope": (2, [0x00, 0x1A, 0x23, 0x01]),
}
# one-byte opcodes with an operand: size in bytes (0x45 switch is special)
OP1 = {}
for _o in range(0x0E, 0x14):
    OP1[_o] = 1
OP1.update({0x1F: 1, 0x20: 4, 0x21: 8, 0x22: 4, 0x23: 8, 0x27: 4, 0x28: 4, 0x29: 4, 0xDE: 1, 0xDD: 4})
for _o in range(0x2B, 0x38):
    OP1[_o] = 1
for _o in range(0x38, 0x45):
    OP1[_o] = 4
for _o in (0x6F, 0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x79, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80, 0x81, 0x8C, 0x8D,
           0x8F, 0xA3, 0xA4, 0xA5, 0xC2, 0xC6, 0xD0):
    OP1[_o] = 4
OP2 = {0x06: 4, 0x07: 4, 0x09: 2, 0x0A: 2, 0x0B: 2, 0x0C: 2, 0x0D: 2, 0x0E: 2, 0x12: 1, 0x15: 4, 0x16: 4, 0x19: 1,
       0x1C: 4}
LDSTR = 0x72


def align(v, a):
    return (v + a - 1) // a * a


def blob_len(h, j):
    c = h[j]
    if c & 0x80 == 0:
        return c, j + 1
    if c & 0xC0 == 0x80:
        return ((c & 0x3F) << 8) | h[j + 1], j + 2
    return ((c & 0x1F) << 24) | (h[j + 1] << 16) | (h[j + 2] << 8) | h[j + 3], j + 4


def blob_head(n):
    if n < 0x80:
        return bytes([n])
    if n < 0x4000:
        return bytes([0x80 | (n >> 8), n & 0xFF])
    return bytes([0xC0 | (n >> 24), (n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF])


def us_entry(s):
    """A #US heap entry: compressed length, UTF-16LE text, and the final byte (1 when a char needs special handling)."""
    u = s.encode("utf-16-le", "surrogatepass")
    special = any(ord(c) > 0xFF or 0x01 <= ord(c) <= 0x08 or 0x0E <= ord(c) <= 0x1F or ord(c) in (0x27, 0x2D, 0x7F)
                  for c in s)
    body = u + (b"\x01" if special else b"\x00")
    return blob_head(len(body)) + body


class Assembly:
    def __init__(self, data):
        self.data = bytes(data)
        b = self.data
        self.pe = struct.unpack_from("<I", b, 0x3C)[0]
        if b[self.pe:self.pe + 4] != b"PE\0\0":
            raise ValueError("not a PE file")
        self.nsec = struct.unpack_from("<H", b, self.pe + 6)[0]
        self.opt = self.pe + 24
        opt_size = struct.unpack_from("<H", b, self.pe + 20)[0]
        magic = struct.unpack_from("<H", b, self.opt)[0]
        self.sec_align, self.file_align = struct.unpack_from("<II", b, self.opt + 32)
        self.dd = self.opt + (96 if magic == 0x10B else 112)
        self.sec_tab = self.opt + opt_size
        self.sections = []
        for i in range(self.nsec):
            s = self.sec_tab + 40 * i
            vs, va, rs, rp = struct.unpack_from("<IIII", b, s + 8)
            self.sections.append({"hdr": s, "name": b[s:s + 8].rstrip(b"\0").decode(), "va": va, "vs": vs, "raw": rp, "rs": rs})
        cli_rva = struct.unpack_from("<I", b, self.dd + 14 * 8)[0]
        self.cli = self.off(cli_rva)
        self.md_rva, self.md_size = struct.unpack_from("<II", b, self.cli + 8)
        self.md = self.off(self.md_rva)
        if b[self.md:self.md + 4] != b"BSJB":
            raise ValueError("no metadata root")
        ver_len = struct.unpack_from("<I", b, self.md + 12)[0]
        p = self.md + 16 + ver_len
        n = struct.unpack_from("<H", b, p + 2)[0]
        p += 4
        self.streams = []                         # [(name, offset from the root, size, offset of its header)]
        for _ in range(n):
            o, size = struct.unpack_from("<II", b, p)
            e = b.index(b"\0", p + 8)
            self.streams.append((b[p + 8:e].decode(), o, size, p))
            p = align(e + 1, 4)
        self.hdr_end = p - self.md
        self._tables()

    def off(self, rva):
        for s in self.sections:
            if s["va"] <= rva < s["va"] + max(s["vs"], s["rs"]):
                return rva - s["va"] + s["raw"]
        raise ValueError("RVA %x is in no section" % rva)

    def stream(self, name):
        for nm, o, size, _ in self.streams:
            if nm == name:
                return self.md + o, size
        raise KeyError(name)

    def _tables(self):
        b = self.data
        t, _ = self.stream("#~") if any(s[0] == "#~" for s in self.streams) else self.stream("#-")
        heap = b[t + 6]
        self.str_size = 4 if heap & 1 else 2
        self.guid_size = 4 if heap & 2 else 2
        self.blob_size = 4 if heap & 4 else 2
        valid = struct.unpack_from("<Q", b, t + 8)[0]
        rows = [0] * TABLE_ROWS
        p = t + 24
        for i in range(TABLE_ROWS):
            if valid >> i & 1:
                rows[i] = struct.unpack_from("<I", b, p)[0]
                p += 4
        if heap & 0x40:                          # extra data (uncompressed #- streams)
            p += 4
        self.rows = rows

        def idx(table):
            return 2 if rows[table] < 0x10000 else 4

        def coded(name):
            bits, tabs = CODED[name]
            return 2 if max(rows[x] for x in tabs) < (1 << (16 - bits)) else 4
        s, g, bl = self.str_size, self.guid_size, self.blob_size
        sizes = {0x00: 2 + s + 3 * g, 0x01: coded("ResolutionScope") + 2 * s,
                 0x02: 4 + 2 * s + coded("TypeDefOrRef") + idx(0x04) + idx(0x06), 0x03: idx(0x04),
                 0x04: 2 + s + bl, 0x05: idx(0x06), 0x06: 4 + 2 + 2 + s + bl + idx(0x08)}
        self.table_off = {}
        for i in range(0x07):
            self.table_off[i] = p
            p += sizes[i] * rows[i]
        self.row_size = sizes
        self.idx_size = idx
        if rows[0x05]:
            raise ValueError("MethodPtr table present (unoptimised metadata): not supported")

    def string(self, i):
        o, _ = self.stream("#Strings")
        e = self.data.index(b"\0", o + i)
        return self.data[o + i:e].decode("utf-8", "replace")

    def _read_idx(self, p, size):
        return struct.unpack_from("<H" if size == 2 else "<I", self.data, p)[0]

    def typedefs(self):
        """-> [(name, namespace, first method row (1-based), last method row + 1)]"""
        b = self.data
        out = []
        n = self.rows[0x02]
        rs = self.row_size[0x02]
        s = self.str_size
        ext = self.row_size[0x02] - 4 - 2 * s - self.idx_size(0x04) - self.idx_size(0x06)
        for i in range(n):
            p = self.table_off[0x02] + i * rs
            name = self._read_idx(p + 4, s)
            ns = self._read_idx(p + 4 + s, s)
            ml = self._read_idx(p + 4 + 2 * s + ext + self.idx_size(0x04), self.idx_size(0x06))
            out.append([self.string(name), self.string(ns), ml, None])
        for i in range(n):
            out[i][3] = out[i + 1][2] if i + 1 < n else self.rows[0x06] + 1
        return out

    def methods(self):
        """-> [(row, rva, name, offset of the row)]"""
        out = []
        rs = self.row_size[0x06]
        for i in range(self.rows[0x06]):
            p = self.table_off[0x06] + i * rs
            rva = struct.unpack_from("<I", self.data, p)[0]
            name = self._read_idx(p + 8, self.str_size)
            out.append((i + 1, rva, self.string(name), p))
        return out

    def find_method(self, type_name, method_name):
        ms = self.methods()
        for name, ns, first, end in self.typedefs():
            if name == type_name:
                for row in range(first, end):
                    if ms[row - 1][2] == method_name:
                        return ms[row - 1]
        return None

    def body(self, rva):
        """-> (offset of the header, offset of the code, code size)"""
        o = self.off(rva)
        h = self.data[o]
        if h & 3 == 2:
            return o, o + 1, h >> 2
        if h & 3 == 3:
            hsize = (struct.unpack_from("<H", self.data, o)[0] >> 12) * 4
            return o, o + hsize, struct.unpack_from("<I", self.data, o + 4)[0]
        raise ValueError("bad method header at %x" % rva)

    def ldstr_sites(self):
        """-> [(file offset of the 4-byte token, #US offset)] of every ldstr in every method body."""
        out = []
        seen = set()
        bad = 0
        for _, rva, _, _ in self.methods():
            if not rva or rva in seen:
                continue
            seen.add(rva)
            try:
                _, c, n = self.body(rva)
                out.extend(walk_ldstr(self.data, c, n))
            except (ValueError, IndexError):
                bad += 1
        self.bad_bodies = bad
        return out

    def us_strings(self):
        o, size = self.stream("#US")
        h = self.data[o:o + size]
        out = []
        j = 1
        while j < len(h):
            start = j
            ln, j = blob_len(h, j)
            if ln:
                out.append((start, h[j:j + ln - 1].decode("utf-16-le", "surrogatepass")))
            j += ln
        return out

    def patch(self, new_text, stubs=()):
        """new_text {#US offset: text}; stubs [(type, method)] -> (new assembly bytes, report)"""
        b = bytearray(self.data)
        us_off, us_size = self.stream("#US")
        heap = bytearray(self.data[us_off:us_off + us_size])
        old = dict(self.us_strings())
        moved = {}
        for o, text in sorted(new_text.items()):
            if o not in old:
                raise KeyError("no #US string at %d" % o)
            if text == old[o]:
                continue
            moved[o] = len(heap)
            heap += us_entry(text)
        heap += b"\0" * (align(len(heap), 4) - len(heap))
        if len(heap) >= 1 << 24:
            raise ValueError("#US heap too large")
        sites = self.ldstr_sites()
        changed = 0
        for p, o in sites:
            if o in moved:
                struct.pack_into("<I", b, p, 0x70000000 | moved[o])
                changed += 1
        stubbed = []
        for tname, mname in stubs:
            m = self.find_method(tname, mname)
            if not m:
                raise KeyError("no method %s.%s" % (tname, mname))
            h, c, n = self.body(m[1])
            if c - h + n < 3:
                raise ValueError("%s.%s is too short for a stub" % (tname, mname))
            b[h:h + 3] = bytes([(2 << 2) | 2, 0x14, 0x2A])       # tiny header, 2 bytes: ldnull; ret
            stubbed.append("%s.%s" % (tname, mname))
        # the new metadata: same root and stream headers, streams in the same order, #US grown
        root = bytearray(self.data[self.md:self.md + self.hdr_end])
        body = bytearray()
        pos = self.hdr_end
        for name, o, size, hp in self.streams:
            data = bytes(heap) if name == "#US" else self.data[self.md + o:self.md + o + size]
            struct.pack_into("<II", root, hp - self.md, pos, len(data))
            body += data + b"\0" * (align(len(data), 4) - len(data))
            pos += align(len(data), 4)
        md = bytes(root) + bytes(body)
        # append it to the last section
        last = self.sections[-1]
        if last["raw"] + last["rs"] != len(self.data):
            raise ValueError("data after the last section: not supported")
        at = align(last["vs"], 16)
        new_vs = at + len(md)
        new_rs = align(new_vs, self.file_align)
        sec = bytearray(b[last["raw"]:last["raw"] + last["rs"]])[:at]
        sec += b"\0" * (at - len(sec)) + md
        sec += b"\0" * (new_rs - len(sec))
        out = b[:last["raw"]] + sec
        hp = last["hdr"]
        struct.pack_into("<I", out, hp + 8, new_vs)
        struct.pack_into("<I", out, hp + 16, new_rs)
        ch = struct.unpack_from("<I", out, hp + 36)[0]
        struct.pack_into("<I", out, hp + 36, (ch & ~0x02000000) | 0x40000040)       # readable data, not discardable
        size_image = align(last["va"] + new_vs, self.sec_align)
        struct.pack_into("<I", out, self.opt + 56, size_image)
        init = struct.unpack_from("<I", out, self.opt + 8)[0]
        struct.pack_into("<I", out, self.opt + 8, init + new_rs - last["rs"])
        struct.pack_into("<I", out, self.opt + 64, 0)                               # checksum
        struct.pack_into("<II", out, self.cli + 8, last["va"] + at, len(md))
        report = {"strings": len(moved), "ldstr": changed, "ldstrTotal": len(sites), "badBodies": self.bad_bodies,
                  "stubbed": stubbed, "metadata": len(md), "grown": len(md) - self.md_size}
        return bytes(out), report


def walk_ldstr(b, c, n):
    out = []
    i, end = c, c + n
    while i < end:
        op = b[i]
        i += 1
        if op == 0xFE:
            op2 = b[i]
            i += 1 + OP2.get(op2, 0)
            continue
        if op == 0x45:
            cnt = struct.unpack_from("<I", b, i)[0]
            i += 4 + 4 * cnt
            continue
        if op == LDSTR:
            tok = struct.unpack_from("<I", b, i)[0]
            if tok >> 24 != 0x70:
                raise ValueError("ldstr with a bad token")
            out.append((i, tok & 0xFFFFFF))
        i += OP1.get(op, 0)
    if i != end:
        raise ValueError("IL walk ended at %d, body ends at %d" % (i, end))
    return out
