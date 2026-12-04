#!/usr/bin/env python3
"""Export your Granola meetings to Markdown files, ready to upload to Google Drive.

Runs entirely on your machine: it calls Granola's official API (public-api.granola.ai)
and writes one Markdown file per meeting plus a manifest.json. Meeting content never
needs to pass through an AI assistant: uploads use file references, and the helper
commands print only metadata (titles, ids, hashes).

Settings (environment variables, or ~/.config/granola-to-gdrive/.env):
  GRANOLA_API_KEY   required. Also read from the macOS Keychain (service "granola-api").
  ME_EMAIL          required. Your work email: keeps meetings you own or were invited to.
  ME_NAME           required. Your name, used to label your own speech in transcripts.
  ARCHIVE_TZ        optional. IANA time zone for dates and file names (default America/New_York).

Commands:
  export  --from YYYY-MM-DD --to YYYY-MM-DD --out DIR   fetch meetings into DIR
  plan    --out DIR --folders folders.json [--docs docs.json]   list uploads still to do
  record  --out DIR --docs docs.json DOC_ID...           save uploaded Doc ids (plan order)
  index   --out ROOT --docs docs.json                    build ROOT/index.csv over all batches
"""
import argparse, csv, hashlib, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BASE = "https://public-api.granola.ai/v1"
TZ = None  # set in main() from ARCHIVE_TZ

SPEAKER_WARNING = (
    "> **Speaker labels are unreliable in this transcript.** Granola did not record "
    "{me}'s microphone separately for this meeting, so {me}'s speech is mixed into the "
    "call audio and may be credited to another participant. The words are complete; "
    "who said them is not."
)


# ---------- API ----------

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "granola-to-gdrive" / ".env"


def setting(name, default=None):
    """Environment variable first, then ~/.config/granola-to-gdrive/.env."""
    v = os.environ.get(name)
    if v:
        return v.strip()
    if CONFIG.exists():
        for line in CONFIG.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(name + "="):
                v = line.split("=", 1)[1].strip().strip('"').strip("'")
                if v:
                    return v
    return default


def api_key():
    k = setting("GRANOLA_API_KEY")
    if k:
        return k
    try:
        if sys.platform != "darwin":
            raise FileNotFoundError("Keychain is macOS only")
        return subprocess.run(["security", "find-generic-password", "-s", "granola-api", "-w"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        sys.exit(f"No Granola API key found. Set GRANOLA_API_KEY in {CONFIG} (or Keychain service 'granola-api').")


class Api:
    MIN_GAP = 0.22  # shared across threads: ~4.5 req/s, under Granola's 5 req/s limit

    def __init__(self):
        self.key = api_key()
        self._lock = threading.Lock()
        self._next = 0.0
        self.calls = 0

    def _throttle(self):
        with self._lock:
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + self.MIN_GAP
            self.calls += 1
        if wait > 0:
            time.sleep(wait)

    def get(self, path, **params):
        params = {k: v for k, v in params.items() if v is not None}
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        for attempt in range(8):
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.key}",
                                                       "Accept": "application/json"})
            self._throttle()
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")
                try:
                    code = json.loads(body).get("code")
                except Exception:
                    code = None
                if e.code in (429, 500, 502, 503, 504):
                    time.sleep(min(2 ** attempt, 30))
                    continue
                raise ApiError(e.code, code, path) from None
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                print(f"  network error on {path} ({e}); retry {attempt + 1}", file=sys.stderr)
                time.sleep(min(2 ** attempt, 30))
        raise ApiError(0, "NETWORK", path)


class ApiError(Exception):
    def __init__(self, status, code, path):
        super().__init__(f"{status} {code} {path}")
        self.status, self.code = status, code


def list_notes(api, created_after, created_before):
    cursor, out = None, []
    while True:
        r = api.get("/notes", created_after=created_after, created_before=created_before,
                    page_size=30, cursor=cursor)
        out += r["notes"]
        if not r.get("hasMore"):
            return out
        cursor = r["cursor"]


def full_note(api, note_id):
    try:
        note = api.get(f"/notes/{note_id}", include="transcript")
    except ApiError as e:
        if e.code != "TRANSCRIPT_TOO_LARGE":
            raise
        note = api.get(f"/notes/{note_id}")
        note["transcript"] = None
    if note.get("transcript") is None:
        entries, cursor = [], None
        try:
            while True:
                r = api.get(f"/notes/{note_id}/transcript", page_size=100, cursor=cursor)
                entries += r["transcript"]
                if not r.get("hasMore"):
                    break
                cursor = r["cursor"]
            note["transcript"] = entries
        except ApiError as e:
            note["transcript"] = None
            note["_transcript_error"] = f"{e.status} {e.code}"
    return note


# ---------- formatting ----------

def parse_dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def meeting_start(note):
    ev = note.get("calendar_event") or {}
    return parse_dt(ev.get("scheduled_start_time") or note["created_at"]).astimezone(TZ)


def person(p):
    name, email = (p.get("name") or "").strip(), (p.get("email") or "").strip()
    return f"{name} ({email})" if name and email else (name or email)


def attendees(note):
    ppl = note.get("attendees") or []
    if not ppl:
        ppl = [{"email": i.get("email")} for i in (note.get("calendar_event") or {}).get("invitees") or []]
    seen, out = set(), []
    for p in ppl:
        k = (p.get("email") or p.get("name") or "").lower()
        if k and k not in seen:
            seen.add(k)
            out.append(p)
    return out


def display_title(note):
    t = (note.get("title") or "").strip()
    if t and t.lower() != "new note":
        return re.sub(r"\s+", " ", t)
    m = re.search(r"^#{1,6}\s+(.+)$", note.get("summary_markdown") or "", re.M)
    return "Untitled - " + (m.group(1).strip() if m else "Note")


def demote(md):
    """Nest summary/notes headings under the Doc's '## Summary' heading."""
    return re.sub(r"^(#{1,4})[ \t]+", lambda m: "#" * min(len(m.group(1)) + 2, 6) + " ",
                  md or "", flags=re.M).strip()


def speaker_label(entry, me_name):
    sp = entry.get("speaker") or {}
    if sp.get("attribution") == "me" or sp.get("source") == "microphone":
        return me_name
    return sp.get("name") or sp.get("diarization_label") or "Other participant(s)"


def has_mic(entries):
    return any((e.get("speaker") or {}).get("source") == "microphone"
               or (e.get("speaker") or {}).get("attribution") == "me" for e in entries)


def render_transcript(entries, me_name):
    turns, cur = [], None
    for e in entries:
        text = (e.get("text") or "").strip()
        if not text:
            continue
        label = speaker_label(e, me_name)
        if cur and cur[1] == label:
            cur[2].append(text)
        else:
            cur = [parse_dt(e["start_time"]).astimezone(TZ).strftime("%H:%M:%S"), label, [text]]
            turns.append(cur)
    return "\n\n".join(f"[{ts}] **{label}:** {' '.join(parts)}" for ts, label, parts in turns)


def week_folder(start):
    monday = (start - timedelta(days=start.weekday())).date()
    return f"{monday:%Y-%m-%d} — Week of {monday:%b} {monday.day}"


def safe(name):
    name = re.sub(r'[/:\\?*"<>|]', "-", name)
    return re.sub(r"\s+", " ", name).strip()[:120].rstrip(". ")


def render(note, me):
    start = meeting_start(note)
    title = display_title(note)
    ev = note.get("calendar_event") or {}
    entries = note.get("transcript")
    org = ev.get("organiser") or "—"
    ppl = attendees(note)
    head = [f"# {title}", "",
            f"**Date:** {start:%a, %b} {start.day}, {start.year}, {start.hour % 12 or 12}:{start:%M %p %Z}", "",
            f"**Organizer:** {org}", "",
            f"**Attendees:** {', '.join(person(p) for p in ppl) or '—'}", "",
            f"**Original Granola link:** {note.get('web_url') or '—'}", "",
            f"**Archived from Granola:** {datetime.now(TZ):%Y-%m-%d}", "", "---", ""]
    body = ["## Summary", "", demote(note.get("summary_markdown")) or "_No summary._", "",
            "## Private Notes", "", demote(note.get("private_notes_markdown")) or "_None._", "",
            "## Transcript", ""]
    warn = False
    if entries:
        warn = not has_mic(entries)
        if warn:
            body += [SPEAKER_WARNING.format(me=me["name"]), ""]
        body.append(render_transcript(entries, me["name"]))
        status = "ok"
    else:
        status = note.get("_transcript_error") or "none"
        body.append(f"_No transcript available ({status})._")
    md = "\n".join(head + body) + "\n"
    return title, start, md, status, warn, len(entries or []), ppl


# ---------- commands ----------

def cmd_export(a):
    t0 = time.monotonic()
    api = Api()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    email, name = setting("ME_EMAIL"), setting("ME_NAME")
    if not email or not name:
        sys.exit(f"Set ME_EMAIL and ME_NAME in {CONFIG} (see .env.example).")
    me = {"email": email.lower(), "name": name}
    # pad the API's created_* filters by a day, then filter on meeting start (local time)
    lo = datetime.fromisoformat(a.date_from).replace(tzinfo=TZ)
    hi = datetime.fromisoformat(a.date_to).replace(tzinfo=TZ) + timedelta(days=1)
    notes = list_notes(api, (lo - timedelta(days=1)).date().isoformat(),
                       (hi + timedelta(days=1)).date().isoformat())
    files = out / "files"

    def work(s):
        if s.get("deleted_at"):
            return None
        # notes are created when the meeting is recorded; drop padding-day notes without a fetch
        if not (lo - timedelta(hours=2) <= parse_dt(s["created_at"]) < hi + timedelta(hours=2)):
            return None
        owned = ((s.get("owner") or {}).get("email") or "").lower() == me["email"]
        if not owned:
            # not owner: cheap metadata fetch to check the invite list before any transcript download
            meta = api.get(f"/notes/{s['id']}")
            if not (lo <= meeting_start(meta) < hi):
                return None
            if me["email"] not in {(p.get("email") or "").lower() for p in attendees(meta)}:
                return ("skip", {"id": s["id"], "reason": "not owner or attendee"})
        note = full_note(api, s["id"])
        title, start, md, status, warn, n, ppl = render(note, me)
        if not (lo <= start < hi):
            return None
        cat = week_folder(start)
        path = files / safe(cat) / f"{start:%Y-%m-%d %H%M} - {safe(title)}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(md.encode("utf-8"))
        return ("ok", {
            "id": note["id"], "title": title, "doc_title": f"{start:%Y-%m-%d %H%M} — {title}",
            "date_local": f"{start:%Y-%m-%d %H:%M}", "drive_folder": cat, "path": path.resolve().as_posix(),
            "sha256": hashlib.sha256(md.encode("utf-8")).hexdigest(),
            "attendees": [p.get("name") or p.get("email") for p in ppl],
            "granola_url": note.get("web_url"), "transcript_status": status,
            "transcript_entries": n, "speaker_warning": warn,
            "private_notes": bool(note.get("private_notes_markdown")),
        })

    manifest, skipped = [], []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for r in pool.map(work, notes):
            if r:
                (manifest if r[0] == "ok" else skipped).append(r[1])
    manifest.sort(key=lambda m: m["date_local"])
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (out / "skipped.json").write_text(json.dumps(skipped, indent=1), encoding="utf-8")
    print(f"exported {len(manifest)}  skipped {len(skipped)}  "
          f"speaker_warning {sum(m['speaker_warning'] for m in manifest)}  "
          f"no_transcript {sum(m['transcript_status'] != 'ok' for m in manifest)}")
    print(f"api_calls {api.calls}  secs {time.monotonic() - t0:.1f}")
    for m in manifest if a.verbose else []:
        print(f"{m['date_local']}  {m['drive_folder']:<24} {'WARN ' if m['speaker_warning'] else '     '}"
              f"{m['transcript_status']:<4} {m['transcript_entries']:>5}  {m['title'][:70]}")


def cmd_index(a):
    out = Path(a.out)
    docs = json.loads(Path(a.docs).read_text(encoding="utf-8"))  # {granola_id: drive_doc_id}
    rows = []
    for mf in sorted(out.glob("**/manifest.json")):
        rows += json.loads(mf.read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in rows}.values()
    with open(out / "index.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Title", "Week", "# Attendees", "Attendees", "Archive Doc",
                    "Original Granola link", "Transcript", "Speaker labels", "Granola ID"])
        for r in sorted(rows, key=lambda r: r["date_local"]):
            doc = docs.get(r["id"])
            w.writerow([r["date_local"], r["title"], r["drive_folder"], len(r["attendees"]),
                        "; ".join(r["attendees"]),
                        f'=HYPERLINK("https://docs.google.com/document/d/{doc}/edit","Open Doc")' if doc else "NOT UPLOADED",
                        r["granola_url"], r["transcript_status"],
                        "unreliable (no mic track)" if r["speaker_warning"] else "ok", r["id"]])
    missing = [r["id"] for r in rows if r["id"] not in docs]
    print(f"index rows {len(list(rows))}  missing docs {len(missing)} {missing}")
    print(hashlib.sha256((out / 'index.csv').read_bytes()).hexdigest())


def cmd_plan(a):
    """One line per Doc to upload: folder_id, title, file reference. Skips ids already in --docs."""
    folders = json.loads(Path(a.folders).read_text(encoding="utf-8"))
    done = json.loads(Path(a.docs).read_text(encoding="utf-8")) if a.docs and Path(a.docs).exists() else {}
    missing = set()
    for m in json.loads((Path(a.out) / "manifest.json").read_text(encoding="utf-8")):
        if m["id"] in done:
            continue
        fid = folders.get(m["drive_folder"])
        if not fid:
            missing.add(m["drive_folder"])
            continue
        print(f"{m['id']}\t{fid}\t{m['doc_title']}\tsha256:{m['sha256']}:{m['path']}")
    for f in sorted(missing):
        print(f"NEED FOLDER: {f}")


def cmd_record(a):
    """Map uploaded Doc ids (given in `plan` order) to Granola ids in --docs."""
    docs = json.loads(Path(a.docs).read_text(encoding="utf-8")) if Path(a.docs).exists() else {}
    todo = [m["id"] for m in json.loads((Path(a.out) / "manifest.json").read_text(encoding="utf-8")) if m["id"] not in docs]
    if len(todo) != len(a.doc_ids):
        sys.exit(f"expected {len(todo)} doc ids, got {len(a.doc_ids)}")
    docs.update(zip(todo, a.doc_ids))
    Path(a.docs).write_text(json.dumps(docs, indent=1), encoding="utf-8")
    print(f"recorded {len(a.doc_ids)}; total {len(docs)}")


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--from", dest="date_from", required=True)
    e.add_argument("--to", dest="date_to", required=True, help="inclusive, local time")
    e.add_argument("--out", required=True)
    e.add_argument("--verbose", action="store_true")
    i = sub.add_parser("index")
    i.add_argument("--out", required=True)
    i.add_argument("--docs", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--out", required=True)
    pl.add_argument("--folders", required=True)
    pl.add_argument("--docs")
    rc = sub.add_parser("record")
    rc.add_argument("--out", required=True)
    rc.add_argument("--docs", required=True)
    rc.add_argument("doc_ids", nargs="+")
    a = p.parse_args()
    # Windows consoles may default to a legacy code page; titles contain non-ASCII
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    global TZ
    tz = setting("ARCHIVE_TZ", "America/New_York")
    try:
        TZ = ZoneInfo(tz)
    except ZoneInfoNotFoundError:
        sys.exit(f"Time zone '{tz}' not found. On Windows, install time zone data: py -m pip install tzdata")
    {"export": cmd_export, "index": cmd_index, "plan": cmd_plan, "record": cmd_record}[a.cmd](a)


if __name__ == "__main__":
    main()
