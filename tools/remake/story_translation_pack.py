"""Story machine translation pack (Railgun collab and other lines we translated ourselves), without the Chinese text.

The story editor (tools/story-editor) shows each line of the phone build's text table with a tag. "machine" = an
English line that is not an official one: our own earlier translation. Those lines cannot sit in git next to their
Chinese originals. The pack keeps only the English line, keyed by a salted hash of (text key + Chinese line):

  pack    story editor cache -> tools/remake/translations/story-en.pack.json
  unpack  pack + story editor cache of YOUR files -> an edits file {"edits": {key: {"text": english}}}
          `tools/remake/apply_story_edits.py --edits <that file>` writes it into lang.u (same format as the editor's)
  verify  how many lines of your cache the pack covers

The cache file is `tools/story-editor/work/cache/story-<id>.json`. The editor builds it from your own game files.
Lines the pack does not cover stay as they are. The pack never holds a Chinese character: lines whose English still
holds Chinese are left out. Key + hash only: the hash does not give the Chinese text back.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
PACK_VERSION = 1
SALT = "gcg-story-en-pack-v1\n"
HASH_LEN = 16
HAN = re.compile("[㐀-䶿一-鿿]")
DEFAULT_PACK = os.path.join(HERE, "translations", "story-en.pack.json")


def line_hash(key, zh):
    return hashlib.sha256((SALT + key + "\n" + unicodedata.normalize("NFC", zh)).encode("utf-8")).hexdigest()[:HASH_LEN]


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def machine_lines(cache):
    """-> {key: (chinese source, english)} for every line the editor tags "machine" and that has a Chinese source."""
    texts, source = cache["texts"], cache.get("source", {})
    out, nosrc = {}, 0
    for k, v in texts.items():
        cur, refs = v[0], v[1:]
        if cur is None or not refs or HAN.search(cur):
            continue
        if cur in [r for r in refs if r and not HAN.search(r)]:
            continue  # official English
        if not source.get(k):
            nosrc += 1
            continue
        out[k] = (source[k], cur)
    return out, nosrc


def cmd_pack(a):
    lines, nosrc = machine_lines(load_json(a.cache))
    items, leak = {}, 0
    for k, (zh, en) in lines.items():
        if HAN.search(en) or not en.strip():
            leak += 1
            continue
        h = line_hash(k, zh)
        assert h not in items, "hash collision: raise HASH_LEN"
        items[h] = en
    os.makedirs(os.path.dirname(os.path.abspath(a.pack)), exist_ok=True)
    with open(a.pack, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"version": %d, "salt": %s, "hashLen": %d, "items": {\n' % (PACK_VERSION, json.dumps(SALT.strip()), HASH_LEN))
        f.write(",\n".join("%s: %s" % (json.dumps(h), json.dumps(items[h], ensure_ascii=False)) for h in sorted(items)))
        f.write("\n}}\n")
    print("packed %d lines (no Chinese source, skipped: %d; English still holding Chinese, skipped: %d) -> %s"
          % (len(items), nosrc, leak, a.pack))


def read_pack(path):
    d = load_json(path)
    if d.get("version") != PACK_VERSION or d.get("hashLen") != HASH_LEN:
        sys.exit("pack %s: version or hash length differs from this tool" % path)
    return d["items"]


def match(cache, pack):
    """Keys of the user's cache whose (key, Chinese source) the pack knows -> {key: english}."""
    out = {}
    for k, zh in cache.get("source", {}).items():
        if zh and HAN.search(zh):
            en = pack.get(line_hash(k, zh))
            if en:
                out[k] = en
    return out


def cmd_unpack(a):
    cache, pack = load_json(a.cache), read_pack(a.pack)
    got = match(cache, pack)
    if not a.include_official:  # do not overwrite a line that is already official English in your table
        official = {k for k, v in cache["texts"].items() if v[0] and v[0] in [r for r in v[1:] if r and not HAN.search(r)]}
        got = {k: e for k, e in got.items() if k not in official}
    now = datetime.datetime.now().isoformat(timespec="seconds")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"note": "from story-en.pack.json (story_translation_pack.py unpack)",
                   "edits": {k: {"text": e, "updated": now} for k, e in sorted(got.items())}}, f, ensure_ascii=False, indent=1)
    print("pack %d lines; your cache matched %d -> %s" % (len(pack), len(got), a.out))


def cmd_verify(a):
    cache, pack = load_json(a.cache), read_pack(a.pack)
    got = match(cache, pack)
    ml, _ = machine_lines(cache)
    print("pack %d; matched in your cache %d; your machine-tagged lines %d (not in pack: %d)"
          % (len(pack), len(got), len(ml), len([k for k in ml if k not in got])))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, h in (("pack", cmd_pack, "cache -> pack"), ("unpack", cmd_unpack, "pack + cache -> edits file"),
                        ("verify", cmd_verify, "coverage")):
        s = sub.add_parser(name, help=h)
        s.add_argument("--cache", required=True, help="story editor cache: tools/story-editor/work/cache/story-<id>.json")
        s.add_argument("--pack", default=DEFAULT_PACK)
        if name == "unpack":
            s.add_argument("--out", required=True, help="edits file to write (not the editor's own edits.json)")
            s.add_argument("--include-official", action="store_true", help="also overwrite lines that are official English")
        s.set_defaults(fn=fn)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
