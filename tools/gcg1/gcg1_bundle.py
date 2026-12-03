"""Bundles of the 2017 client (少女咖啡枪 1.12.1): setting.u and lua.u are an LZMA-alone file around a UnityFS bundle
(Unity 5.4.0f3) of TextAssets. Read them, change TextAssets, write them back in the same wrapper."""
import lzma
import struct
import zipfile

SETTING = "assets/setting.u"
LUA = "assets/lua.u"
SETTING_PREFIX = "assets/content/setting/"
LUA_PREFIX = "assets/content/scripts/luagen/"


def unwrap(raw):
    """-> the UnityFS bytes inside an LZMA-alone wrapper (or the bytes as they are when they are UnityFS already)."""
    if raw[:7] == b"UnityFS":
        return raw
    props = raw[0]
    dict_size, size = struct.unpack_from("<IQ", raw, 1)
    lc, rest = props % 9, props // 9
    filt = [{"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": lc, "lp": rest % 5, "pb": rest // 5}]
    # raw decoding: our own files end with an end marker after the header size, which liblzma's alone decoder refuses
    dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filt)
    data = dec.decompress(raw[13:], max_length=size)
    if len(data) != size:
        raise ValueError("LZMA header size %d, data %d" % (size, len(data)))
    return data


def wrap(data, like):
    """LZMA-alone bytes of data with the properties of the wrapper `like` and the true size in the header.

    The stream ends with an end marker; a decoder that stops at the header size (the LZMA SDK) does not read it."""
    props = like[0]
    dict_size = struct.unpack_from("<I", like, 1)[0]
    lc, rest = props % 9, props // 9
    lp, pb = rest % 5, rest // 5
    body = lzma.compress(data, format=lzma.FORMAT_RAW,
                         filters=[{"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": lc, "lp": lp, "pb": pb}])
    out = bytes([props]) + struct.pack("<I", dict_size) + struct.pack("<Q", len(data)) + body
    check = lzma.decompress(out[13:], format=lzma.FORMAT_RAW,
                            filters=[{"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": lc, "lp": lp, "pb": pb}])
    if check[:len(data)] != data:
        raise ValueError("LZMA round trip differs")
    return out


def read_member(apk, member):
    with zipfile.ZipFile(apk) as z:
        return z.read(member)


def load(apk, member):
    """-> (UnityPy env, the raw member bytes)."""
    import UnityPy
    raw = read_member(apk, member)
    return UnityPy.load(unwrap(raw)), raw


def script_bytes(obj_data):
    s = obj_data.m_Script
    return s.encode("utf-8", "surrogateescape") if isinstance(s, str) else bytes(s)


def text_assets(env, prefix):
    """{path below prefix: bytes} of every TextAsset under prefix (paths as the container has them, lower case)."""
    out = {}
    for path, obj in env.container.items():
        if obj.type.name != "TextAsset" or not path.startswith(prefix):
            continue
        out[path[len(prefix):]] = script_bytes(obj.read())
    return out


def replace_text_assets(env, prefix, new):
    """Sets the bytes of the TextAssets named in new {path below prefix: bytes}. -> the paths changed."""
    done = []
    for path, obj in env.container.items():
        rel = path[len(prefix):] if path.startswith(prefix) else None
        if obj.type.name != "TextAsset" or rel not in new:
            continue
        d = obj.read()
        if script_bytes(d) == new[rel]:
            continue
        d.m_Script = new[rel].decode("utf-8", "surrogateescape")
        d.save()
        done.append(rel)
    missing = sorted(set(new) - {p[len(prefix):] for p in env.container if p.startswith(prefix)})
    if missing:
        raise KeyError("no TextAsset for %s" % missing[:5])
    return done


def save(env, like):
    """-> the member bytes of the changed bundle: an uncompressed UnityFS inside the LZMA wrapper of `like`."""
    return wrap(env.file.save(packer="none"), like)
