# Turkish translation fragments

New Turkish strings for the phone go here, one JSON file per feature (`chat.json`, `settings.json`),
instead of into `../translations_tr.py`, so phone pull requests stop colliding in that one file.

Each file is one JSON object: the English source string, exactly as the compiler extracts it, to its
Turkish. `translations_tr.py` merges every `*.json` here into its `TR` table in sorted file order when
it is imported, which is what `apply_translations.py` and `check_strings.sh` read.

The same key with the same Turkish in two files is fine. The same key with different Turkish fails the
import and names both files: settle it by keeping one translation in one file. A key that disagrees with
the table in `../translations_tr.py` fails the same way.

The strings already in `../translations_tr.py` stay there; nothing moves in bulk. Add only new strings
here, then run `apply_translations.py` as before.
