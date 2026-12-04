"""GCG-1 machine translation pack: English lines that can sit in git without the Chinese game text.

The translation file of `gcg1.py translate` maps a Chinese line to our English line. The Chinese line is game text,
so the file must stay out of git. The pack keeps only our English lines, keyed by a salted hash of the Chinese line:

  pack    translation-en.json  -> tools/gcg1/translations/gcg1-en.pack.json   (hash -> English; no Chinese)
  unpack  pack + gcg1-text.json (extracted from YOUR copy of the APK) -> translation-en.json
          Every Chinese line of your APK is hashed. A hash found in the pack gives the English line.
  verify  pack + gcg1-text.json: how many lines of your APK the pack covers (no write)

After `unpack`, `gcg1.py patch` works as before. Without the APK the pack cannot be turned back into Chinese:
a hash does not hold the text, and the game text is not in this repository.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PACK_VERSION = 1
SALT = "gcg1-en-pack-v1\n"
HASH_LEN = 16  # hex chars = 64 bits; pack refuses a collision
HAN = re.compile("[㐀-䶿一-鿿]")
DEFAULT_PACK = os.path.join(HERE, "translations", "gcg1-en.pack.json")


def line_hash(zh):
    return hashlib.sha256((SALT + unicodedata.normalize("NFC", zh)).encode("utf-8")).hexdigest()[:HASH_LEN]


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def write_pack(path, items):
    """One entry per line, sorted by hash: small diffs, stable bytes."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    keys = sorted(items)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"version": %d, "salt": %s, "hashLen": %d, "items": {\n' % (PACK_VERSION, json.dumps(SALT.strip()), HASH_LEN))
        f.write(",\n".join("%s: %s" % (json.dumps(k), json.dumps(items[k], ensure_ascii=False)) for k in keys))
        f.write("\n}}\n")


def read_pack(path):
    d = load_json(path)
    if d.get("version") != PACK_VERSION or d.get("hashLen") != HASH_LEN:
        sys.exit("pack %s: version or hash length differs from this tool" % path)
    return d["items"]


def source_lines(text_json):
    """Every Chinese line of the extracted APK text file (units[*].zh)."""
    data = load_json(text_json)
    out = set()
    for u in data["units"].values():
        zh = u.get("zh")
        if zh and HAN.search(zh):
            out.add(zh)
    return out


def cmd_pack(a):
    tr = load_json(a.translation)["items"]
    items, clash, empty, leak = {}, [], 0, 0
    for zh, en in tr.items():
        if not en or not en.strip():
            empty += 1
            continue
        if HAN.search(en):  # the model left game text in the line: it must not enter git
            leak += 1
            continue
        h = line_hash(zh)
        if h in items and items[h] != en:
            clash.append(h)
            continue
        items[h] = en
    if clash:
        sys.exit("hash collision (%d): raise HASH_LEN" % len(clash))
    write_pack(a.pack, items)
    print("packed %d lines (skipped empty: %d; left out because they still hold Chinese: %d) -> %s"
          % (len(items), empty, leak, a.pack))


def cmd_unpack(a):
    pack = read_pack(a.pack)
    lines = source_lines(a.text)
    items = {}
    for zh in sorted(lines):
        en = pack.get(line_hash(zh))
        if en:
            items[zh] = en
    miss = len(lines) - len(items)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "items": items, "failed": {}, "models": {"pack": os.path.basename(a.pack)}},
                  f, ensure_ascii=False)
    print("your APK: %d Chinese lines; pack gave English for %d; %d still need `gcg1.py translate` (or stay Chinese) -> %s"
          % (len(lines), len(items), miss, a.out))
    unused = len(pack) - len(items)
    if unused > 0:
        print("pack lines with no match in your APK: %d (other APK build or text changed)" % unused)


def cmd_verify(a):
    pack = read_pack(a.pack)
    lines = source_lines(a.text)
    hit = sum(1 for zh in lines if line_hash(zh) in pack)
    print("lines %d, covered %d (%.1f%%), pack size %d" % (len(lines), hit, 100.0 * hit / max(1, len(lines)), len(pack)))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    d = os.path.join(ROOT, "dist", "gcg1")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    pk = sub.add_parser("pack", help="translation file -> hash-keyed pack (no Chinese)")
    pk.add_argument("--translation", default=os.path.join(d, "translation-en.json"))
    pk.add_argument("--pack", default=DEFAULT_PACK)
    pk.set_defaults(fn=cmd_pack)
    up = sub.add_parser("unpack", help="pack + text file of your APK -> translation file for `gcg1.py patch`")
    up.add_argument("--pack", default=DEFAULT_PACK)
    up.add_argument("--text", default=os.path.join(d, "gcg1-text.json"), help="output of `gcg1.py extract`")
    up.add_argument("--out", default=os.path.join(d, "translation-en.json"))
    up.set_defaults(fn=cmd_unpack)
    vf = sub.add_parser("verify", help="how many lines of your APK the pack covers")
    vf.add_argument("--pack", default=DEFAULT_PACK)
    vf.add_argument("--text", default=os.path.join(d, "gcg1-text.json"))
    vf.set_defaults(fn=cmd_verify)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
