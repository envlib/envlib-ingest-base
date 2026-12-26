# Councils' free-text site notes: out of the toolkit and out of the live datasets (2026-12-26)

Hilltop's SiteInfo has a free-text `Comment` for each site. Toolkit 0.9.0 to 0.18.0 stored it in the datasets as `station_comment`, saved it
in the site cache, and wrote it into the site assessment. Such notes can hold people's contact details, so from 0.19.0 the toolkit never
asks for them and never stores them (Mike, 2026-12-26).

| file | what it is |
|---|---|
| `clear_notes.py` | removes the variable and its stored text from a council's live datasets, and checks the result; `--dry-run` only reads |
| `test_clear_notes.py` | its tests, on ebooklet's in-memory S3 store (10, about 1.6 s) |
| `notes_mutants.py`, `.log` | 11 of 11 mutants of the toolkit change and the script killed |

- **A delete alone does not remove the text.** In a grouped remote the deleted value's bytes stay in their group object, still downloadable, until the
  group is next rewritten (ebooklet README, "Deletes are lazy"; shown by `test_a_plain_delete_leaves_the_text_in_the_store`). The script
  overwrites the text and pushes, then deletes the variable and publishes.
- **The datasets:** the 43 of the eight Hilltop councils live on 2026-12-26. The dry run that day found the variable in all of them. The other owners'
  datasets never had it.
- **The hourly updates do not bring it back,** on either toolkit: a merge only warns that the dataset has no variable for a field the stations carry. Images on
  0.18.0 or earlier log that warning each run. A `create` on them would write the notes again, so no dataset is created on an image older than 0.19.0.
- **The site assessments** (`assessment.json`, `assessment.md`) no longer hold the notes either.
- **Cleared on 2026-12-26,** by 03:25 UTC: all 43, each checked by the script (the old object is gone from the public address and from the bucket, and nothing else changed). About
  55 s per dataset from New Zealand; seven councils ran in parallel. One council's bucket holds two 1-byte objects that `check`'s write probe left behind; the script reported them, and now ignores them.
