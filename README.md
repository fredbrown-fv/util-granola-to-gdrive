# util-granola-to-gdrive

Archive your Granola meetings (summary, private notes and full transcript) into a
**private** Google Drive folder, one Google Doc per meeting, grouped by week, with an
index spreadsheet.

It is built to be run by Claude (Claude Code or the Claude desktop app) with the
Google Drive connector, while keeping the meeting content out of Claude's context:

- `granola_export.py` talks to Granola's official API on your machine and writes the
  Markdown files. It prints only counts and metadata, never meeting content.
- Claude uploads each file to Drive by **file reference** (`sha256:<hash>:<path>`), so
  the connector reads the bytes from disk. Claude never reads or retypes a transcript.

Result in Drive:

```
Granola Archive (private)/
  _Index — Granola Archive          ← Sheet: date, title, attendees, link to each Doc
  2026-10-19 — Week of Oct 19/
    2026-10-21 1000 — Team Standup  ← Google Doc
    2026-10-21 1400 — Jane/Alex 1:1
  2026-10-26 — Week of Oct 26/
  ...
```

Each Doc has a header (date, organizer, attendees, original Granola link), then
**Summary**, **Private Notes** and **Transcript** (`[HH:MM:SS] **Speaker:** text`).

---

## Quick start (tell Claude this)

Open this folder in Claude Code (or a Claude desktop Code session) and say:

> Read README.md and archive my Granola meetings to Google Drive. Start with one week
> so I can check the result.

Claude should follow the [Runbook for Claude](#runbook-for-claude) below. Before it
starts, do the setup steps yourself.

## Setup (you, once)

1. **Python 3.9+.** The script uses only the standard library; there is nothing to install.
2. **A Granola API key.** Create a personal API key in Granola's settings (it starts
   with `grn_`). If you can't find the option, your workspace admin may need to enable
   API access.
3. **Your settings.** Copy the example file and fill it in:
   ```bash
   cp .env.example .env && chmod 600 .env
   ```
   Then edit `.env` yourself: `GRANOLA_API_KEY`, `ME_EMAIL`, `ME_NAME`, and optionally
   `ARCHIVE_TZ`. **Don't paste your key into the chat.** `.env` is git-ignored.
   (On a Mac you can use the Keychain instead:
   `security add-generic-password -s granola-api -a "$USER" -w`, which prompts for the key.)
4. **The Google Drive connector**, enabled in Claude and signed in with your work
   Google account.

## What gets archived

- Meetings whose **scheduled start** falls in the date range you give, and that you
  **own** (you recorded them) **or were invited to** (your `ME_EMAIL` is an attendee).
  Workspace-shared notes you weren't part of are skipped and listed in `skipped.json`.
- Granola's API only returns notes that **have a summary**. A very short note with no
  summary (for example a 2-minute "New note") can't be exported this way.
- **Speaker labels:** if Granola didn't capture your microphone separately (common on
  older recordings), your speech is mixed into the call audio and credited to someone
  else. The script detects this and adds a warning at the top of that transcript. The
  words are complete; who said them isn't.

## Performance

Measured on a real archive of about 100 meetings:

| Step | Speed | Limit |
|---|---|---|
| Export (Granola to local files) | about 35 s per week of meetings | Granola's 5 req/s rate limit. Requests run in parallel just under it. |
| Upload (local files to Drive Docs) | about 2.8 s per Doc | The Drive connector handles one upload at a time |

A week with about 17 meetings takes roughly 1.5 minutes end to end.

---

## Runbook for Claude

Follow these steps. Keep meeting content out of the conversation: **never** `cat`,
`Read` or print the exported `.md` files, `manifest.json` or `.env`, and never echo the
API key. Use only the helper commands below; their output is metadata.

Use a staging folder outside the repo (for example `~/granola-archive/staging`) so
exported meetings never end up in git. Each batch goes in its own subfolder
(`staging/batch-1`, `staging/batch-2`, …). `docs.json` and `folders.json` live in
`staging/`.

### 0. Preflight

- Check `.env` exists (`test -f .env`) **without reading it**. If it's missing, ask
  the user to do Setup step 3. Don't offer to write the key yourself.
- Find the user's Granola history. Ask for the earliest date, or try a one-week
  export and step back.

### 1. Create the private root folder (once)

Drive connector `create_file`:
- `title`: "Granola Archive"
- `contentMimeType`: `application/vnd.google-apps.folder`
- `inheritedPermissionsDisabled: true`

Save its id in `staging/folders.json` as `{"_root": "<id>"}`.

### 2. Export a batch

```bash
python3 -I granola_export.py export --from 2026-10-19 --to 2026-10-25 --out ~/granola-archive/staging/batch-1
```

It prints `exported N  skipped M  speaker_warning W  no_transcript T` and the call
count and elapsed time. Keep batches to about a week so each run is quick and easy to check.

### 3. Create week folders

```bash
python3 -I granola_export.py plan --out ~/granola-archive/staging/batch-1 --folders ~/granola-archive/staging/folders.json --docs ~/granola-archive/staging/docs.json
```

For each `NEED FOLDER: <name>` line, `create_file` a folder with that exact title and
`parentId` set to the root id. Add `"<name>": "<folder id>"` to `folders.json`, then
run `plan` again.

### 4. Upload

Each `plan` line is tab-separated: `granola_id  folder_id  doc_title  file_ref`. For
every line, call `create_file` with:

- `title`: doc_title
- `parentId`: folder_id
- `contentMimeType`: `text/markdown` (Drive converts it to a Google Doc)
- `base64Content`: file_ref, exactly as printed (`sha256:<hex>:<absolute path>`)

You can send all of them in one message.

### 5. Record the Doc ids

Pass the new Doc ids **in the same order as the plan lines**:

```bash
python3 -I granola_export.py record --out ~/granola-archive/staging/batch-1 --docs ~/granola-archive/staging/docs.json <id1> <id2> ...
```

It refuses to run if the count doesn't match.

### 6. Rebuild the index

```bash
python3 -I granola_export.py index --out ~/granola-archive/staging --docs ~/granola-archive/staging/docs.json
```

It covers every batch under `staging/` and prints the row count, any missing Docs, and
the sha256 of `index.csv`. Upload it with `create_file`:

- `title`: "_Index — Granola Archive"
- `parentId`: root id
- `contentMimeType`: `text/csv` (it becomes a Sheet)
- `base64Content`: `sha256:<printed hash>:<absolute path to staging/index.csv>`

Then `trash_file` the previous index.

### 7. Verify privacy

`search_files` with the query
`'<root id>' in ancestors and visibility != 'limited'`. An empty result means nothing
in the archive is shared by link, with the domain, or publicly. **Never call
`share_file` on anything in the archive.**

### 8. Show the user, then repeat

After the first batch, give the user the link to one Doc and stop so they can check
it. After that, repeat steps 2–7 one week at a time, reporting the export time and the
number of meetings for each batch.

### Gotchas

- File-reference paths can't contain `:`. The script already replaces `:` and `/` in
  file names; don't rename the files.
- A `413 TRANSCRIPT_TOO_LARGE` from Granola is handled automatically (the transcript
  is fetched page by page).
- 429/5xx responses and dropped connections are retried with backoff.
- Re-running `export` for the same range overwrites that batch's files. `plan` skips
  anything already in `docs.json`, so nothing is uploaded twice.

## When you're done

- Delete the local staging folder. It holds plain-text copies of your meetings.
- Delete `.env` (or the Keychain entry) and revoke the Granola API key.
