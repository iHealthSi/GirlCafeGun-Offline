# Story translation pack (Railgun collab and other own translations)

`translations/story-en.pack.json` holds 1,552 English story lines we translated ourselves (1,535 are the Railgun collab "Coffee and Railgun"). Each entry is keyed by a salted hash of the text key and the Chinese line. The repository holds no Chinese game text.

```
python tools/remake/story_translation_pack.py verify --cache tools/story-editor/work/cache/story-<id>.json
python tools/remake/story_translation_pack.py unpack --cache tools/story-editor/work/cache/story-<id>.json --out dist/story-pack-edits.json
python tools/remake/apply_story_edits.py --lang <lang.u> --edits dist/story-pack-edits.json --out <new lang.u>
```

The cache comes from the story editor, built from your own game files. Maintainer: `pack` after you change a translation. 311 machine lines have no Chinese source in the table and are not in the pack.
