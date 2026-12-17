# CLAUDE.md: Auto-Archiver (tools repo)

## About the project and the developer
- Auto-Archiver is a personal prototype for a university report. It finds public Minecraft Java servers,
  joins them with a PyAutoGUI bot, downloads worlds that have player builds, and packages each world as an
  OAIS AIP (ISO 14721:2025 / CCSDS 650.0-M-3) in a GitHub archive repo.
- The developer is new to Git and Claude Code and works in small, careful steps. Before every Git command,
  say in one plain sentence what it does. Keep each change small.
- It is a demo: prefer the smallest change that works. Scripts are Python 3.12 standard library only.
- `ROADMAP.md` is the master plan. Part A = workflow, Part C = the v1.1 work list. Read it before planning.

## Current release: v1.1 (fixes only)
- Work only on the GitHub Issue the developer names (#1–#11; ROADMAP Part C maps them to C1–C13). Don't add features, refactors
  or "while I'm here" changes. Anything else goes in a note for the v2 backlog (ROADMAP Part D).

## Where things are (Windows)
```
C:\Dev\AutoArchiver\
  minecraft-server-archive\        THIS REPO (public). All code lives here.
    minecraft_archiver4.py         the bot: DO NOT EDIT (see hard rules)
    build_aip.py                   Ingest: world + logs -> AIP
    upload_aip.py                  Archival Storage: verify, commit, push, confirm
    CLAUDE.md  ROADMAP.md  .claude\settings.json
  minecraft-archive-test\          private TEST archive: the only target for test runs
  minecraft-archive-AIPUPLOAD\     the REAL archive: read-only for Claude
```
- Minecraft data: `%APPDATA%\.minecraft\saves` and `%APPDATA%\.minecraft\logs`.
- To read the sibling folders, ask the developer to run `/add-dir ..\minecraft-archive-test`.

## Hard rules
1. **Never edit `minecraft_archiver4.py`**, and never add hooks into it, unless the developer says in this
   session that the "don't touch the bot" rule is lifted.
2. **Never push, merge, rebase, force anything, or delete branches.** The developer pushes, opens PRs and
   merges. (These Git commands are also blocked in `.claude/settings.json`.)
3. **Never commit on `main` or `dev`.** The developer makes each feature branch on GitHub from the issue
   (named `<issue#>-<short-name>`, e.g. `4-line-endings`, source `dev`) and checks it out before the session.
   Before editing, confirm with `git branch --show-current` that you are on that branch. Don't create branches.
4. **Never run a real upload** (`upload_aip.py` without `--dry-run` or `--verify-only`) and never write to the
   real archive. The developer runs real uploads, and only against `minecraft-archive-test`.
5. **Never edit or re-hash existing AIPs** under any `aips\` folder. They are archival records.
6. No tokens, passwords, usernames or personal paths in any file. Use `%APPDATA%` / `os.path.expandvars`.
7. Indent with 4 spaces, never tabs.
8. If a task seems to need breaking a rule, stop and ask.

## The loop for each issue (ROADMAP A5)
1. **Plan mode first:** read the relevant files, propose a plan in plain English, and wait for approval.
2. Confirm the current branch matches the issue number.
3. Make the change and run the tests below.
4. Show the diff and explain it in plain English. Suggest that the developer runs `/code-review`.
5. Commit only when asked, with the style `<type>: <what it does> (#issue)`.
   Types: `fix`, `docs`, `feat`, `chore`. Example: `fix: write .gitattributes into new archive repos (#4)`.
6. Stop and hand over the push command, plus a PR description using this template:
   ```
   ## What
   <one or two sentences>

   Closes #<issue>

   ## How I tested
   - <command> -> <result>
   ```
   The PR base is **dev**, never main.

## How to test (run from this repo; nothing here pushes)
- Ingest dry run:
  `python build_aip.py --saves "%APPDATA%\.minecraft\saves" --logs "%APPDATA%\.minecraft\logs" --archival-log "archival_log.txt" --repo "..\minecraft-archive-test" --dry-run`
- Integrity check (read-only): `python upload_aip.py --repo "..\minecraft-archive-test" --verify-only`
- Upload preview: `python upload_aip.py --repo "..\minecraft-archive-test" --dry-run`
- Syntax check after any edit: `python -m py_compile build_aip.py upload_aip.py`
- Anything that drives Minecraft, or a real upload, is tested by the developer. Give them exact steps and the
  result to expect.

## Things that are easy to get wrong
- **Line endings:** AIP hashes were made from CRLF files on Windows, but GitHub stores LF. Archive repos need a
  `.gitattributes` with `aips/** text=auto eol=crlf` (issue #4). Never "fix" this by re-hashing.
- Minecraft's `latest.log` has times but no dates. Dates come from `archival_log.txt`, matched by
  `ip:port` and time of day.
- The bot's "Download timeout" message is only its wait limit. Minecraft's `[WorldTools] Saved` line is the
  real result.
- World zips contain the bot account's `playerdata/` and `stats/` (its UUID). Log excerpts may contain the
  Minecraft username (`Setting user:` lines), which should be redacted (issue #6).
- `upload_aip.py` refuses to push to a public repo unless `--allow-public` is given. Don't suggest that flag.
- The bot's log path on line 13 is hard-coded. In v1.1 it is documented (issue #3), not changed.

## OAIS vocabulary
- SIP = world folder and logs. AIP = `aips/<ip>_<port>_<timestamp>/`.
- Descriptive Information = `catalogue.csv`.
- Ingest = `build_aip.py` (M-3 4.2.3.3). Archival Storage = `upload_aip.py` (M-3 4.2.3.4).
- Coordinate Updates = writing the storage id (commit id) back into `catalogue.csv` (issue #8).
- Cite M-3 section numbers, never the 2012 M-2 ones.
