# GCG-1 tools

Text tools for the 2017 client 少女咖啡枪 1.12.1. They need your own copy of that APK. The repository holds no game files and no Chinese game text.

## English lines without the Chinese text

`translations/gcg1-en.pack.json` holds our machine translation: one English line per entry, keyed by a salted SHA-256 hash of the Chinese line. The Chinese lines are not in the repository. The patcher rebuilds the link from your APK:

```
python tools/gcg1/gcg1.py extract                    # your APK -> dist/gcg1/gcg1-text.json
python tools/gcg1/translation_pack.py verify         # how many of your lines the pack covers
python tools/gcg1/translation_pack.py unpack         # pack + your text -> dist/gcg1/translation-en.json
python tools/gcg1/gcg1.py match                      # optional: official English lines (needs EN 1.0.9 files)
python tools/gcg1/gcg1.py patch                      # English APK copy
```

Lines the pack does not cover stay Chinese, or take an official English line from `match`, or you run `gcg1.py translate` with a local model.

Maintainer: after `gcg1.py translate`, run `translation_pack.py pack` and commit the pack. Lines whose English still holds Chinese are left out on purpose. Test: `python -I tools/gcg1/test_translation_pack.py`.
