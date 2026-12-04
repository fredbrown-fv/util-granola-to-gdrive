# util-granola-to-gdrive

To archive someone's Granola meetings, follow skills/granola-to-gdrive/SKILL.md (SKILL_DIR = skills/granola-to-gdrive in this repo).

Hard rules:
- Never read, print or write ~/.config/granola-to-gdrive/.env, and never echo the Granola API key. The user fills it in themselves.
- Never read or print exported meeting files (*.md under staging), manifest.json or skipped.json. Use the script's plan, record and index commands, which print only metadata.
- Upload with Drive create_file using the sha256:<hash>:<path> file reference from plan, never by pasting content.
- Never share anything in the archive.
- Keep staging outside this repo (~/granola-archive/staging). Never commit exported meetings.
