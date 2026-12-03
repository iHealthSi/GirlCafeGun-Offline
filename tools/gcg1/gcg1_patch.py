"""gcg1.py patch / check: an English copy of the 2017 APK (少女咖啡枪 1.12.1).

The English text of a unit: story editor edit > the row's own English column > the EN 1.0.9 line of the same Chinese
line > machine translation; a unit with none stays Chinese. Units marked noPatch (developer notes, word filter, random
name parts, Lua table keys) stay as they are. The same Chinese text gets the same English everywhere, so a Lua or table
lookup by text still finds its row.

Parts: tables (setting.u), lua (lua.u), cs (Assembly-CSharp.dll string literals), ui (assets/bin/Data prefabs and
scenes). The DLL patch also closes the DebugEditor LAN port (12345): DebugEditor.GetMyIPAddress returns null, and
DebugEditor.Start leaves before it opens a listener.
"""
import collections
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import time
import zipfile

import gcg1 as g
import gcg1_bundle as gb
import gcg1_dotnet as gd
import luajit_strings as lj

DLL = "assets/bin/Data/Managed/Assembly-CSharp.dll"
DATA = "assets/bin/Data/"
STUBS = [("DebugEditor", "GetMyIPAddress")]
SIGNATURE = re.compile(r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC))$", re.I)
PARTS = ("tables", "lua", "cs", "ui")


def log(*a):
    g.log(*a)


# ------------------------------------------------------------------ the English text of each unit
def english(a, data):
    """-> ({unit key: English}, Counter of where it came from)."""
    def items(p):
        return g.load_json(p).get("items", {}) if p and os.path.exists(p) else {}
    machine = items(a.en)
    official = items(a.official)
    edits = g.load_json(a.edits).get("edits", {}) if a.edits and os.path.exists(a.edits) else {}
    out, st = {}, collections.Counter()
    for k, u in data["units"].items():
        if u.get("noPatch"):
            st["kept (not patched)"] += 1
            continue
        zh = u["zh"]
        e = edits.get(k, {}).get("text")
        if e is not None:
            out[k], src = e, "story editor edit"
        elif u.get("official"):
            out[k], src = u["official"], "own English column"
        elif official.get(zh):
            out[k], src = official[zh], "EN 1.0.9 line"
        elif machine.get(zh):
            out[k], src = machine[zh], "machine translation"
        else:
            st["no English yet"] += 1
            continue
        if zh.count("|") != out[k].count("|"):          # "|" splits a cell into lines or array items
            del out[k]
            st["kept Chinese: '|' count differs"] += 1
            st.setdefault("_pipe", []).append(k)
            continue
        st[src] += 1
    return out, st


def table_cell(s):
    """A table cell holds no tab and no line break: the game reads "\\n" (two characters) as a line break."""
    return s.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n").replace("\t", " ")


def by_source(data, en, src):
    return [(k, u, en[k]) for k, u in data["units"].items() if u["src"] == src and k in en and u.get("at")]


# ------------------------------------------------------------------ parts
def patch_tables(files, data, en, st):
    """files {rel: bytes} of setting.u -> {rel: new bytes}"""
    per = collections.defaultdict(list)
    for k, u, t in by_source(data, en, "lang") + by_source(data, en, "table"):
        per[u["at"][0]].append((u, t))
    out = {}
    for rel, todo in per.items():
        text, bom = g.decode_table(files[rel])
        lines = g.table_lines(text)
        rows = [l.split("\t") for l, _ in lines]
        n = 0
        for u, t in todo:
            _, li, ci = u["at"]
            if li >= len(rows) or ci >= len(rows[li]) or rows[li][ci] != u["zh"]:
                st["tables: cell moved (skipped)"] += 1
                continue
            rows[li][ci] = table_cell(t)
            n += 1
        if n:
            body = "".join("\t".join(r) + end for r, (_, end) in zip(rows, lines))
            out[rel] = (b"\xef\xbb\xbf" if bom else b"") + body.encode("utf-8", "surrogateescape")
            st["tables: cells"] += n
    st["tables: files"] = len(out)
    return out


def patch_lua(files, data, en, st):
    """files {rel: bytes} of lua.u -> {rel: new bytes}. A string that is a table key anywhere stays Chinese everywhere."""
    keys = {u["zh"] for u in data["units"].values() if u["src"] == "lua" and u.get("noPatch")}
    per = collections.defaultdict(dict)
    for k, u, t in by_source(data, en, "lua"):
        if u["zh"] in keys:
            st["lua: kept (also a table key)"] += 1
            continue
        rel, cid = u["at"]
        per[rel][cid] = t.encode("utf-8")
    out = {}
    for rel, rep in per.items():
        d = lj.Dump(files[rel])
        d.replace(rep)
        b = d.tobytes()
        lj.Dump(b)                              # parses again
        out[rel] = b
        st["lua: strings"] += len(rep)
    st["lua: files"] = len(out)
    return out


def patch_cs(dll, data, en, st):
    new = {}
    for k, u, t in by_source(data, en, "cs"):
        new[u["at"][1]] = t
    out, rep = gd.Assembly(dll).patch(new, STUBS)
    st["cs: strings"] = rep["strings"]
    st["cs: ldstr moved"] = rep["ldstr"]
    st["cs: port closed (%s)" % ", ".join(rep["stubbed"])] = 1
    return out


def patch_ui(z, data, en, st):
    """-> {member: new bytes} of the assets/bin/Data serialized files."""
    import UnityPy
    per = collections.defaultdict(lambda: collections.defaultdict(list))
    for k, u, t in by_source(data, en, "ui"):
        f, pid, off = u["at"]
        per[f][pid].append((off, u["zh"], t))
    out = {}
    for f in sorted(per):
        member = DATA + f
        env = UnityPy.load(z.read(member))
        sf = [x for x in env.files.values() if isinstance(getattr(x, "objects", None), dict)]
        if len(sf) != 1:
            raise ValueError("%s: %d serialized files" % (f, len(sf)))
        sf = sf[0]
        n = 0
        for pid, todo in per[f].items():
            obj = sf.objects.get(int(pid))
            raw = obj.get_raw_data()
            for off, zh, t in sorted(todo, reverse=True):
                ln = struct.unpack_from("<I", raw, off)[0]
                if raw[off + 4:off + 4 + ln] != zh.encode("utf-8"):
                    st["ui: string moved (skipped)"] += 1
                    continue
                new = t.encode("utf-8")
                old_end = off + 4 + ln + (-ln % 4)
                raw = raw[:off] + struct.pack("<I", len(new)) + new + b"\0" * (-len(new) % 4) + raw[old_end:]
                n += 1
            obj.set_raw_data(raw)
        b = sf.save()
        # read back: every object of the file, the patched strings in place
        sf2 = [x for x in UnityPy.load(b).files.values() if isinstance(getattr(x, "objects", None), dict)][0]
        if sorted(sf2.objects) != sorted(sf.objects):
            raise ValueError("%s: object list changed" % f)
        orig = [x for x in UnityPy.load(z.read(member)).files.values() if isinstance(getattr(x, "objects", None), dict)][0]
        for pid, obj in orig.objects.items():
            if str(pid) not in per[f] and pid not in per[f] and obj.get_raw_data() != sf2.objects[pid].get_raw_data():
                raise ValueError("%s object %s changed but was not patched" % (f, pid))
        for pid, todo in per[f].items():
            raw2 = sf2.objects[int(pid)].get_raw_data()
            for off, zh, t in todo:
                if t.encode("utf-8") not in raw2:
                    raise ValueError("%s object %s: patched string not found" % (f, pid))
        out[member] = b
        st["ui: strings"] += n
    st["ui: files"] = len(out)
    return out


# ------------------------------------------------------------------ APK
def copy_raw(zi, zo, info):
    """Copies a member's compressed bytes as they are (no new deflate pass over 500 MB)."""
    zi.fp.seek(info.header_offset)
    head = zi.fp.read(30)
    if head[:4] != b"PK\x03\x04":
        raise ValueError("bad local header: " + info.filename)
    n, e = struct.unpack_from("<HH", head, 26)
    zi.fp.seek(info.header_offset + 30 + n + e)
    data = zi.fp.read(info.compress_size)
    ni = zipfile.ZipInfo(info.filename, date_time=info.date_time)
    ni.compress_type = info.compress_type
    ni.external_attr = info.external_attr
    ni.create_system = info.create_system
    ni.CRC, ni.compress_size, ni.file_size = info.CRC, info.compress_size, info.file_size
    ni.flag_bits = info.flag_bits & ~0x08            # sizes are in the local header: no data descriptor
    ni.header_offset = zo.fp.tell()
    zo.fp.write(ni.FileHeader(False))
    zo.fp.write(data)
    zo.filelist.append(ni)
    zo.NameToInfo[ni.filename] = ni
    zo.start_dir = zo.fp.tell()
    zo._didModify = True


def write_apk(src, dst, new):
    """Copy of src with the members in new replaced; the old signature files left out."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    done = set()
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst + ".tmp", "w", zipfile.ZIP_DEFLATED, allowZip64=False) as zo:
        for info in zi.infolist():
            if SIGNATURE.match(info.filename):
                continue
            done.add(info.filename)
            if info.filename not in new:
                copy_raw(zi, zo, info)
                continue
            ni = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            ni.compress_type = info.compress_type
            ni.external_attr = info.external_attr
            ni.create_system = info.create_system
            zo.writestr(ni, new[info.filename])
    with zipfile.ZipFile(dst + ".tmp") as zc:                   # every member reads back, CRC checked
        bad = zc.testzip()
        if bad:
            raise ValueError("bad member after write: " + bad)
    missing = set(new) - done
    if missing:
        raise KeyError("not in the APK: %s" % sorted(missing))
    replace_file(dst + ".tmp", dst)


def replace_file(src, dst, tries=90):
    """os.replace that waits while a virus scanner still reads a new file (WinError 32)."""
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(2)


def tool_env(a):
    env = dict(os.environ)
    env["JAVA_HOME"] = a.jdk
    env["PATH"] = os.path.join(a.jdk, "bin") + os.pathsep + env.get("PATH", "")
    return env


def ensure_key(a):
    """Our own signing key for GCG-1 copies (made once; the password file never leaves .local)."""
    if os.path.exists(a.keystore):
        return
    os.makedirs(os.path.dirname(a.keystore), exist_ok=True)
    if not os.path.exists(a.ks_pass):
        with open(a.ks_pass, "w", encoding="ascii") as f:
            f.write(secrets.token_urlsafe(24))
    subprocess.run([os.path.join(a.jdk, "bin", "keytool.exe"), "-genkeypair", "-keystore", a.keystore,
                    "-storetype", "PKCS12", "-alias", "gcg1", "-keyalg", "RSA", "-keysize", "2048",
                    "-validity", "10000", "-dname", "CN=GCG-1 offline English copy",
                    "-storepass:file", a.ks_pass, "-keypass:file", a.ks_pass],
                   check=True, env=tool_env(a), stdout=subprocess.DEVNULL)
    log("new signing key: " + a.keystore)


def sign(a, unsigned, out):
    aligned = unsigned + ".aligned"
    subprocess.run([os.path.join(a.build_tools, "zipalign.exe"), "-p", "-f", "4", unsigned, aligned], check=True)
    ensure_key(a)
    subprocess.run([os.path.join(a.build_tools, "apksigner.bat"), "sign", "--ks", a.keystore, "--ks-key-alias", "gcg1",
                    "--ks-pass", "file:" + a.ks_pass, "--out", out, aligned], check=True, env=tool_env(a))
    os.remove(aligned)
    r = subprocess.run([os.path.join(a.build_tools, "apksigner.bat"), "verify", "-v", out], capture_output=True,
                       text=True, env=tool_env(a))
    lines = [l for l in r.stdout.splitlines() if l.startswith(("Verifies", "Verified using"))]
    log("apksigner verify: exit %d; %s" % (r.returncode, "; ".join(lines)))
    if r.returncode:
        raise RuntimeError("apksigner verify failed:\n" + r.stdout + r.stderr)


def cmd_patch(a):
    t0 = time.time()
    parts = [p for p in PARTS if p not in (a.skip or [])]
    data = g.load_json(a.text)
    en, st = english(a, data)
    new = {}
    with zipfile.ZipFile(a.apk) as z:
        if "tables" in parts:
            env, raw = gb.load(a.apk, gb.SETTING)
            rep = patch_tables(gb.text_assets(env, gb.SETTING_PREFIX), data, en, st)
            gb.replace_text_assets(env, gb.SETTING_PREFIX, rep)
            new[gb.SETTING] = gb.save(env, raw)
            log("tables done, %.0fs" % (time.time() - t0))
        if "lua" in parts:
            env, raw = gb.load(a.apk, gb.LUA)
            rep = patch_lua(gb.text_assets(env, gb.LUA_PREFIX), data, en, st)
            gb.replace_text_assets(env, gb.LUA_PREFIX, rep)
            new[gb.LUA] = gb.save(env, raw)
            log("lua done, %.0fs" % (time.time() - t0))
        if "cs" in parts:
            new[DLL] = patch_cs(z.read(DLL), data, en, st)
        if "ui" in parts:
            new.update(patch_ui(z, data, en, st))
            log("ui done, %.0fs" % (time.time() - t0))
    unsigned = os.path.join(a.work, "unsigned.apk")
    write_apk(a.apk, unsigned, new)
    if a.no_sign:
        replace_file(unsigned, a.out)
    else:
        sign(a, unsigned, a.out)
        os.remove(unsigned)
    pipe = st.pop("_pipe", [])
    report = {"apk": a.out, "source": os.path.basename(a.apk), "parts": parts, "time": time.strftime("%Y-%m-%d %H:%M"),
              "counts": dict(st), "sha256": g.sha256_file(a.out), "keptChinesePipeCount": pipe}
    g.save_json(os.path.join(a.work, "patch-report.json"), report, indent=1)
    for k, v in sorted(st.items()):
        log("  %-40s %d" % (k, v))
    log("wrote %s (%.1f MB), %.0fs" % (a.out, os.path.getsize(a.out) / 1e6, time.time() - t0))


# ------------------------------------------------------------------ check
def cmd_check(a):
    """Reads a patched APK again: Lua dumps and the DLL parse, the port stub is in place, and how much is still Chinese."""
    t0 = time.time()
    ok = True
    with zipfile.ZipFile(a.apk) as z:
        dll = z.read(DLL)
    asm = gd.Assembly(dll)
    asm.ldstr_sites()
    m = asm.find_method(*STUBS[0])
    h, c, n = asm.body(m[1])
    stub = dll[h:c + n] == bytes([0x0A, 0x14, 0x2A])
    log("DLL: parses, %d method bodies unreadable, port stub %s" % (asm.bad_bodies, "in place" if stub else "MISSING"))
    ok &= stub and asm.bad_bodies == 0
    env, _ = gb.load(a.apk, gb.LUA)
    bad = 0
    for rel, b in gb.text_assets(env, gb.LUA_PREFIX).items():
        if b[:3] == b"\x1bLJ":
            try:
                if lj.Dump(b).tobytes() != b:
                    bad += 1
            except Exception:
                bad += 1
    log("Lua: %d dumps that do not parse" % bad)
    ok &= bad == 0
    data = g.Extract(a.apk).run(ui=not a.no_ui)
    used = {o for _, o in asm.ldstr_sites()}       # old #US strings stay in the heap; count only the ones code loads
    left = collections.Counter()
    for u in data["units"].values():
        if u["src"] == "cs" and u["at"][1] not in used:
            continue
        if g.has_han(u["zh"]):
            left[(u["src"], "not shown" if u.get("dev") else "shown", "kept" if u.get("noPatch") else "patchable")] += 1
    log("still Chinese (source, shown in game, patchable):")
    for k, v in sorted(left.items()):
        log("  %-45s %d" % (" / ".join(k), v))
    if a.out:
        g.save_json(a.out, data)
        log("wrote " + a.out)
    log("check %s, %.0fs" % ("OK" if ok else "FAILED", time.time() - t0))
    if not ok:
        raise SystemExit(1)
