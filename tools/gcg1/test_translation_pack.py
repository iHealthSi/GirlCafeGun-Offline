"""Self-test of translation_pack.py with invented lines (no game text). Run: python -I tools/gcg1/test_translation_pack.py"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import translation_pack as tp  # noqa: E402


class A:
    pass


def main():
    with tempfile.TemporaryDirectory() as d:
        tr = os.path.join(d, "tr.json")
        text = os.path.join(d, "text.json")
        pack = os.path.join(d, "pack.json")
        out = os.path.join(d, "out.json")
        json.dump({"items": {"你好，世界": "Hello, world", "再见": "Bye", "漏了": "left 漏 in", "空": " "}}, open(tr, "w", encoding="utf-8"),
                  ensure_ascii=False)
        json.dump({"units": {"a": {"zh": "你好，世界"}, "b": {"zh": "再见"}, "c": {"zh": "没翻译"}, "d": {"zh": "plain"}}},
                  open(text, "w", encoding="utf-8"), ensure_ascii=False)
        a = A()
        a.translation, a.pack = tr, pack
        tp.cmd_pack(a)
        raw = open(pack, encoding="utf-8").read()
        assert not tp.HAN.search(raw), "pack holds Chinese"
        assert "left" not in raw and "Bye" in raw
        b = A()
        b.pack, b.text, b.out = pack, text, out
        tp.cmd_unpack(b)
        items = json.load(open(out, encoding="utf-8"))["items"]
        assert items == {"你好，世界": "Hello, world", "再见": "Bye"}, items
        assert tp.line_hash("你好") != tp.line_hash("再见")
    print("ok")


if __name__ == "__main__":
    main()
