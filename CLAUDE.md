# util-granola-to-gdrive

To archive someone's Granola meetings, follow "Runbook for Claude" in README.md.

Hard rules:
- Never read, print or write `.env`, and never echo the Granola API key. The user fills in `.env` themselves.
- Never read or print exported meeting files (`*.md` under staging), `manifest.json` or `skipped.json`. Use the script's `plan`, `record` and `index` commands, which print only metadata.
- Upload with Drive `create_file` using the `sha256:<hash>:<path>` file reference from `plan`, never by pasting content.
- Never share anything in the archive. Check privacy with the README's search query.
- Keep staging outside this repo. Never commit exported meetings.
