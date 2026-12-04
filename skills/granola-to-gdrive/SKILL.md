---
name: granola-to-gdrive
description: Archive the user's Granola meetings (summary, private notes and full transcript) into a private Google Drive folder, one Google Doc per meeting grouped by week, with an index Sheet. Use when the user asks to export, back up, archive or migrate their Granola notes or transcripts to Google Drive, or to catch up an existing Granola archive. Needs a shell on the user's machine and the Google Drive connector.
---

# Granola → Google Drive archive

`granola_export.py` (in this skill's folder) calls Granola's official API on the user's
machine and writes one Markdown file per meeting. You upload each file to Drive by
**file reference**, so meeting content never enters the conversation.

Below, `SKILL_DIR` means this skill's folder, the directory this SKILL.md is in. Run
the script as `python3 -I "$SKILL_DIR/granola_export.py" …`, using the absolute path.

## Hard rules

- **Never read, print, create or edit the config file**
  `~/.config/granola-to-gdrive/.env`, and never echo the API key. The user fills it in
  themselves. Never ask them to paste the key into the chat.
- **Never read or print exported meeting files** (`*.md` under staging),
  `manifest.json` or `skipped.json`. Use only `plan`, `record` and `index`, which print
  metadata.
- **Upload only by file reference** (`sha256:<hash>:<path>` from `plan`). Never paste
  content into `create_file`.
- **Never share anything in the archive** (no `share_file`). Verify privacy after
  every batch.
- Keep staging in `~/granola-archive/staging`, outside any git repo.

## Windows: provisional and untested

This skill was developed and tested on macOS only. If the shell is Windows (PowerShell
or cmd, or a `C:\` home directory), tell the user up front that Windows support hasn't
been tested and they should proceed carefully. Then:

- Use `py` (or `python`) instead of `python3`, and PowerShell syntax for commands.
- Ask them to run `py -m pip install tzdata` once if the script reports a missing
  time zone.
- The config file is `$HOME\.config\granola-to-gdrive\.env`. The same never-read rule
  applies. The Keychain option is macOS only.
- Use a short staging path such as `$HOME\granola-archive\staging` (Windows path
  limit).
- `plan` prints paths like `C:/Users/...`. The Drive connector may refuse a file
  reference with a drive-letter colon. Upload **one** Doc first. If it's refused, stop
  uploading, tell the user, and point them at the exported `.md` files in staging,
  which they can upload to Drive by hand. Don't try to work around it by reading the
  files or pasting their content.
- Do a one-day export first and have the user check that Doc before running a full
  week.

## 0. Preflight

1. Check `python3 --version` (Windows: `py --version`) is 3.9 or later.
2. Check the config file exists **without reading it**:
   `test -f ~/.config/granola-to-gdrive/.env && echo present`.
   If it's missing, tell the user to run the commands below themselves, then fill in
   `GRANOLA_API_KEY` (a personal key from Granola's settings; it starts with `grn_`),
   `ME_EMAIL` (their work email), `ME_NAME`, and optionally `ARCHIVE_TZ` (IANA zone,
   default America/New_York):
   ```bash
   mkdir -p ~/.config/granola-to-gdrive
   ```
   ```bash
   cp "$SKILL_DIR/../../.env.example" ~/.config/granola-to-gdrive/.env
   ```
   ```bash
   chmod 600 ~/.config/granola-to-gdrive/.env
   ```
   Show these with the real absolute path in place of `$SKILL_DIR`. If the example
   file isn't there, give them the five lines from the README to type in.
3. Check the Google Drive connector tools (`create_file`, `trash_file`,
   `search_files`) are available. If they aren't, ask the user to enable the Drive
   connector.
4. Ask for the date range to archive (their earliest Granola meeting through today).

## 1. Root folder (once)

`create_file`: `title` "Granola Archive", `contentMimeType`
`application/vnd.google-apps.folder`, `inheritedPermissionsDisabled: true`.
Write `~/granola-archive/staging/folders.json` as `{"_root": "<id>"}`.

If the user is resuming, find the existing root with `search_files`
(`title = 'Granola Archive' and mimeType = 'application/vnd.google-apps.folder'`) and
reuse their `staging/` files.

## 2. Export one batch (about a week)

```bash
python3 -I "$SKILL_DIR/granola_export.py" export --from 2026-10-19 --to 2026-10-25 --out ~/granola-archive/staging/batch-1
```

It prints `exported N  skipped M  speaker_warning W  no_transcript T`, then the API
call count and elapsed time (about 35 s per week). It keeps meetings the user owns or
was invited to. Notes they weren't part of are skipped.

## 3. Week folders

```bash
python3 -I "$SKILL_DIR/granola_export.py" plan --out ~/granola-archive/staging/batch-1 --folders ~/granola-archive/staging/folders.json --docs ~/granola-archive/staging/docs.json
```

For each `NEED FOLDER: <name>` line, `create_file` a folder with that exact title and
`parentId` set to the root id. Add `"<name>": "<id>"` to `folders.json`, then run
`plan` again.

## 4. Upload

Each `plan` line is tab-separated: `granola_id  folder_id  doc_title  file_ref`. Pipe
through `cut -f2-` to save tokens. For each line, call `create_file` with:

- `title`: doc_title
- `parentId`: folder_id
- `contentMimeType`: `text/markdown` (Drive converts it to a Doc)
- `base64Content`: file_ref, exactly as printed

Send them all in one message. The connector runs them one at a time, about 2.8 s each.

## 5. Record Doc ids

Pass the returned ids **in plan order**. It refuses to run if the count doesn't match:

```bash
python3 -I "$SKILL_DIR/granola_export.py" record --out ~/granola-archive/staging/batch-1 --docs ~/granola-archive/staging/docs.json <id1> <id2> ...
```

## 6. Index Sheet

```bash
python3 -I "$SKILL_DIR/granola_export.py" index --out ~/granola-archive/staging --docs ~/granola-archive/staging/docs.json
```

It prints the row count, missing Docs and the sha256 of `index.csv`. Upload it with
`create_file`:

- `title`: "_Index — Granola Archive"
- `parentId`: root id
- `contentMimeType`: `text/csv`
- `base64Content`: `sha256:<hash>:<abs path>/index.csv`

Then `trash_file` the previous index, if there is one.

## 7. Privacy check

`search_files` with `'<root id>' in ancestors and visibility != 'limited'`. An empty
result means nothing in the archive is shared. If anything shows up, tell the user and
don't upload more.

## 8. Review, then repeat

After the **first** batch, give the user one Doc link and stop so they can check it.
Then repeat steps 2–7 one week at a time. Report the meeting count and export time for
each batch, and the totals at the end.

## Notes to pass on

- Granola's API only returns notes **with a summary**. Very short "New note" notes
  without one can't be exported.
- If Granola didn't record the user's microphone separately (common on older
  recordings), their speech may be credited to someone else. The script adds a warning
  to those transcripts and marks them in the index.
- When the archive is complete, suggest deleting `~/granola-archive/staging` (plain-text
  copies of the meetings) and the config file, and revoking the Granola API key.

## Gotchas

- File-reference paths can't contain `:`. The script already sanitizes file names;
  don't rename the files.
- `413 TRANSCRIPT_TOO_LARGE`, 429/5xx responses and dropped connections are handled
  inside the script.
- Re-running `export` on a range overwrites that batch. `plan` skips anything already
  in `docs.json`, so nothing is uploaded twice.
