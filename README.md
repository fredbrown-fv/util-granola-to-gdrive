# util-granola-to-gdrive

A Claude Code plugin (skill) that archives your Granola meetings (summary, private
notes and full transcript) into a **private** Google Drive folder. You get one Google
Doc per meeting, grouped by week, plus an index spreadsheet.

> [!WARNING]
> **Developed and tested on macOS only.** Windows support is provisional: the script
> has had fixes for known Windows problems (date formatting, line endings, console
> encoding, time zone data), but it **has not been run on a Windows machine**. If
> you're on Windows, read [Windows (provisional)](#windows-provisional) first, try a
> single day before a full batch, and check the result in Drive before continuing.

Meeting content stays out of Claude's context:

- `granola_export.py` calls Granola's official API on your machine and writes Markdown
  files. It prints only counts and metadata.
- Claude uploads each file to Drive by **file reference**, so the Drive connector reads
  the bytes from disk. Claude never reads or retypes a transcript.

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

## Requirements

- **Claude Code**, in a terminal or the Claude desktop app's Code tab. The skill runs a
  script on your machine.
- The **Google Drive connector** enabled in Claude and signed in to the Google account
  you want the archive in.
- **Python 3.9+.** The script uses only the standard library.
- A **Granola API key** from Granola's settings (it starts with `grn_`). If you can't
  find the option, your workspace admin may need to enable API access.

## Install

In Claude Code:

```
/plugin marketplace add fredbrown-fv/util-granola-to-gdrive
```
```
/plugin install granola-to-gdrive@util-granola-to-gdrive
```

Or clone the repo and open it in Claude Code. `CLAUDE.md` points Claude at the skill.

## Set up your key (you, once)

Put your settings in `~/.config/granola-to-gdrive/.env`. **Type the key in yourself;
don't paste it into a chat.**

```bash
mkdir -p ~/.config/granola-to-gdrive && touch ~/.config/granola-to-gdrive/.env && chmod 600 ~/.config/granola-to-gdrive/.env
```

Then open that file in an editor and add:

```
GRANOLA_API_KEY=grn_...
ME_EMAIL=you@yourcompany.com
ME_NAME=Your Name
ARCHIVE_TZ=America/New_York
```

`ME_EMAIL` decides which meetings are yours: ones you recorded or were invited to.
`ME_NAME` labels your own speech in transcripts. `ARCHIVE_TZ` is optional.

On a Mac you can keep the key in the Keychain instead
(`security add-generic-password -s granola-api -a "$USER" -w` prompts for it). Leave
`GRANOLA_API_KEY` out of the file in that case.

## Windows (provisional)

**Untested. Be careful.** Differences from the Mac steps:

- **Python:** install from python.org and start it with `py` (or `python`), not
  `python3`.
- **Time zone data:** Windows Python has no built-in time zone database. Run this once:
  ```powershell
  py -m pip install tzdata
  ```
- **Settings file:** it lives at `%USERPROFILE%\.config\granola-to-gdrive\.env`. Create
  it in PowerShell, then open it in Notepad and add the same lines as above:
  ```powershell
  New-Item -ItemType File -Force "$HOME\.config\granola-to-gdrive\.env"
  ```
  ```powershell
  notepad "$HOME\.config\granola-to-gdrive\.env"
  ```
  The macOS Keychain option doesn't exist on Windows; use the file.
- **Uploads are the biggest unknown.** The Drive connector uploads by file path and
  doesn't accept a `:` in it. Every Windows path starts with a drive letter (`C:/…`), so
  uploads may be refused. Upload **one** Doc first. If it fails, stop: the export
  still works, and the Markdown files in the staging folder are your archive. You
  can upload them to Drive by hand (Drive converts `.md` to Docs on upload if that's
  turned on in its settings).
- **Long paths:** the staging folder is nested and file names include meeting titles.
  Keep staging near the top of your user folder (for example `%USERPROFILE%\granola-archive`)
  to stay under Windows' 260-character path limit.

If you get it working, or it breaks, please open an issue with what you saw. Leave
out any meeting content.

## Use

Tell Claude:

> Archive my Granola meetings to Google Drive. Start with one week so I can check it.

Claude follows [the skill's runbook](skills/granola-to-gdrive/SKILL.md):

1. Creates a private root folder.
2. Exports about a week at a time and creates week folders.
3. Uploads the Docs.
4. Rebuilds the index Sheet and checks nothing is shared.

It stops after the first week so you can review the result.

## What gets archived

- Meetings whose scheduled start falls in your date range, that you **own** or were
  **invited to**. Workspace-shared notes you weren't part of are skipped.
- Granola's API only returns notes **that have a summary**. A tiny note with no
  summary can't be exported this way.
- If Granola didn't record your microphone separately (common on older recordings),
  your speech may be credited to someone else. Those transcripts get a warning at the
  top and are marked in the index.

## Performance

Measured on a real archive of about 100 meetings:

| Step | Speed | Limit |
|---|---|---|
| Export (Granola to local files) | about 35 s per week of meetings | Granola's 5 req/s limit (requests run in parallel just under it) |
| Upload (files to Drive Docs) | about 2.8 s per Doc | The Drive connector handles one upload at a time |

## Running the script by hand

```bash
python3 -I skills/granola-to-gdrive/granola_export.py export --from 2026-10-19 --to 2026-10-25 --out ~/granola-archive/staging/batch-1
```

| Command | What it does |
|---|---|
| `export` | Fetches meetings into a batch folder (`files/`, `manifest.json`, `skipped.json`) |
| `plan` | Lists the uploads still to do, plus any missing week folders |
| `record` | Saves uploaded Doc ids, in plan order |
| `index` | Builds `index.csv` across all batches |

Run any command with `-h` for its options.

## When you're done

- Delete `~/granola-archive/staging`. It holds plain-text copies of your meetings.
- Delete `~/.config/granola-to-gdrive/.env` (or the Keychain entry) and revoke the
  Granola API key.

## License

MIT
