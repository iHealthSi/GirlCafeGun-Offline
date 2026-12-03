"""String constants of LuaJIT 2.x bytecode dumps (the lua.u scripts of the 2017 client): list them and replace them.

Only the GC constant lists (kgc) of each prototype are parsed: strings and the string keys/values of constant tables.
Bytecode, upvalues, numeric constants and debug info are copied as they are, and each prototype's length is written
again, so a longer or shorter string gives a valid dump."""

KGC_CHILD, KGC_TAB, KGC_I64, KGC_U64, KGC_COMPLEX, KGC_STR = 0, 1, 2, 3, 4, 5
KTAB_NIL, KTAB_FALSE, KTAB_TRUE, KTAB_INT, KTAB_NUM, KTAB_STR = 0, 1, 2, 3, 4, 5
F_STRIP = 2


def uleb(b, i):
    v = sh = 0
    while True:
        c = b[i]
        i += 1
        v |= (c & 0x7F) << sh
        sh += 7
        if c < 0x80:
            return v, i


def put_uleb(v):
    out = bytearray()
    while True:
        c = v & 0x7F
        v >>= 7
        if v:
            out.append(c | 0x80)
        else:
            out.append(c)
            return bytes(out)


class Dump:
    """A parsed dump: header bytes and prototypes [(head, kgc items, tail)]. A kgc item is
    ('str', bytes) | ('raw', bytes) | ('tab', [(kind, value_bytes_or_raw)...]) where table entries keep their order."""

    def __init__(self, data):
        if data[:3] != b"\x1bLJ":
            raise ValueError("not a LuaJIT dump")
        i = 4
        flags, i = uleb(data, i)
        self.strip = bool(flags & F_STRIP)
        if not self.strip:
            n, i = uleb(data, i)
            i += n
        self.header = data[:i]
        self.protos = []
        while True:
            n, i = uleb(data, i)
            if n == 0:
                self.trailer = data[i - 1:]
                break
            self.protos.append(self._proto(data[i:i + n]))
            i += n

    def _proto(self, p):
        i = 4
        nkgc, i = uleb(p, i)
        _, i = uleb(p, i)              # sizekn
        nbc, i = uleb(p, i)
        if not self.strip:
            ndbg, i = uleb(p, i)
            if ndbg:
                _, i = uleb(p, i)
                _, i = uleb(p, i)
        i += nbc * 4 + p[3] * 2        # bytecode, upvalue refs
        head = p[:i]
        items = []
        for _ in range(nkgc):
            tp, j = uleb(p, i)
            if tp >= KGC_STR:
                items.append(["str", p[j:j + tp - KGC_STR]])
                i = j + tp - KGC_STR
            elif tp == KGC_TAB:
                na, j = uleb(p, j)
                nh, j = uleb(p, j)
                entries = []
                for _ in range(na + 2 * nh):
                    s, j, raw = self._ktabk(p, j)
                    entries.append(["str", s] if s is not None else ["raw", raw])
                items.append(["tab", (na, nh), entries])
                i = j
            elif tp in (KGC_I64, KGC_U64):
                j = uleb(p, uleb(p, j)[1])[1]
                items.append(["raw", p[i:j]])
                i = j
            elif tp == KGC_COMPLEX:
                for _ in range(4):
                    j = uleb(p, j)[1]
                items.append(["raw", p[i:j]])
                i = j
            else:                      # child prototype
                items.append(["raw", p[i:j]])
                i = j
        return [head, items, p[i:]]

    @staticmethod
    def _ktabk(p, j):
        start = j
        tp, j = uleb(p, j)
        if tp >= KTAB_STR:
            return p[j:j + tp - KTAB_STR], j + tp - KTAB_STR, None
        if tp == KTAB_INT:
            j = uleb(p, j)[1]
        elif tp == KTAB_NUM:
            j = uleb(p, uleb(p, j)[1])[1]
        return None, j, p[start:j]

    def strings(self):
        """-> [(id, bytes)] with id 'P.K' (prototype, kgc index) or 'P.K.tN' (entry N of a constant table)."""
        out = []
        for pi, (_, items, _) in enumerate(self.protos):
            for ki, it in enumerate(items):
                if it[0] == "str":
                    out.append(("%d.%d" % (pi, ki), it[1]))
                elif it[0] == "tab":
                    for ei, e in enumerate(it[2]):
                        if e[0] == "str":
                            out.append(("%d.%d.t%d" % (pi, ki, ei), e[1]))
        return out

    def replace(self, new):
        """new {id: bytes}; every id must exist."""
        left = dict(new)
        for pi, (_, items, _) in enumerate(self.protos):
            for ki, it in enumerate(items):
                if it[0] == "str":
                    k = "%d.%d" % (pi, ki)
                    if k in left:
                        it[1] = left.pop(k)
                elif it[0] == "tab":
                    for ei, e in enumerate(it[2]):
                        k = "%d.%d.t%d" % (pi, ki, ei)
                        if e[0] == "str" and k in left:
                            e[1] = left.pop(k)
        if left:
            raise KeyError("no string constant %s" % sorted(left)[:5])

    def tobytes(self):
        out = bytearray(self.header)
        for head, items, tail in self.protos:
            body = bytearray(head)
            for it in items:
                if it[0] == "str":
                    body += put_uleb(KGC_STR + len(it[1])) + it[1]
                elif it[0] == "tab":
                    body += put_uleb(KGC_TAB) + put_uleb(it[1][0]) + put_uleb(it[1][1])
                    for e in it[2]:
                        body += put_uleb(KTAB_STR + len(e[1])) + e[1] if e[0] == "str" else e[1]
                else:
                    body += it[1]
            body += tail
            out += put_uleb(len(body)) + body
        out += self.trailer
        return bytes(out)
