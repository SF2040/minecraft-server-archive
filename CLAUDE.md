# CLAUDE.md: Auto-Archiver (tools repo)

## About the project and the developer
- Auto-Archiver is a personal prototype for a university report. It finds public Minecraft Java servers,
  joins them with a PyAutoGUI bot, downloads worlds that have player builds, and packages each world as an
  OAIS AIP (ISO 14721:2025 / CCSDS 650.0-M-3) in a GitHub archive repo.
- The developer is new to Git and Claude Code and works in small, careful steps. Before every Git command,
  say in one plain sentence what it does. Keep each change small.
- It is a demo: prefer the smallest change that works. Scripts use the Python standard library only
  (Python 3.12 or newer; the code itself needs 3.9+).
- `ROADMAP.md` (the master plan) is no longer in this repo: the developer keeps it privately. If you need it,
  ask the developer for it. Never re-add it to the repo.

## Releases
- **v1.1 is released** (tag `v1.1`, on `main`). The AIP upload was tested end to end on a fresh PC against
  `minecraft-archive-test`. How it works for users: `AIP_UPLOAD_GUIDE.md`.
- In v1.1, `--repo` decides where AIPs go: the user's own private archive repo. External users cannot add
  AIPs to the real archive (`minecraft-archive-AIPUPLOAD`) unless the developer makes them a collaborator.
- **Next: v1.2.** External users fork the real archive, upload into their fork, and open a PR. An automatic
  check verifies the AIPs, and the developer merges. Not built yet: don't describe it as working.
- After v1.2 come a few more issue fixes, then **v2.0**. The bot will be deprecated in a later release, and
  the roadmap and this file will be rewritten for v2.0.
- **Before tagging any release** (v1.3, v2.0, ...), set `VERSION` near the top of `build_aip.py` to the new tag.
  Every new AIP records it in `pdi/provenance.json` (issue #32).
- Work only on the GitHub Issue the developer names. Don't add features, refactors or "while I'm here"
  changes. Anything else goes in a note for the backlog.

## Where things are (Windows)
```
C:\Dev\AutoArchiver\
  minecraft-server-archive\        THIS REPO (public). All code lives here.
    minecraft_archiver4.py         the bot: editable until v1.2, then deprecated (see hard rule 1)
    build_aip.py                   Ingest: world + logs -> AIP
    upload_aip.py                  Archival Storage: verify, commit, push, confirm
    AIP_UPLOAD_GUIDE.md            user guide: build + upload AIPs (v1.1)
    CLAUDE.md  .claude\settings.json
  minecraft-archive-test\          private TEST archive: the only target for test runs
  minecraft-archive-AIPUPLOAD\     the REAL archive: read-only for Claude
```
- Minecraft data: `%APPDATA%\.minecraft\saves` and `%APPDATA%\.minecraft\logs`.
- To read the sibling folders, ask the developer to run `/add-dir ..\minecraft-archive-test`.

## Hard rules
1. **`minecraft_archiver4.py` may be edited, up to and including v1.2.** The "don't touch the bot" rule
   is lifted until then, because the bot will be deprecated in a later release. Bot changes follow the
   same loop as any other issue: plan first and wait for the developer's approval. Keep them to fixes for
   the named issue. Don't do rewrites or add new features to the bot.
2. **Never push, merge, rebase, force anything, or delete branches.** The developer pushes, opens PRs and
   merges. (These Git commands are also blocked in `.claude/settings.json`, for both the Bash and PowerShell
   tools.)
3. **Never commit on `main` or `dev`.** The developer makes each feature branch on GitHub from the issue
   (source `dev`) and checks it out before the session. GitHub's default name is `<issue#>-<whole issue title>`;
   the developer may shorten it (e.g. `4-line-endings`). Only the leading issue number matters.
   Before editing, confirm with `git branch --show-current` that you are on that branch. Don't create branches.
4. **Never run a real upload** (`upload_aip.py` without `--dry-run` or `--verify-only`) and never write to the
   real archive. The developer runs real uploads, and only against `minecraft-archive-test`. A real upload
   runs `git push` inside the script, so the deny rules in `.claude/settings.json` cannot stop it: only this
   rule and Manual mode do.
5. **Never edit or re-hash existing AIPs** under any `aips\` folder. They are archival records.
6. No tokens, passwords, usernames or personal paths in any file. Use `%APPDATA%` / `os.path.expandvars`.
7. Indent with 4 spaces, never tabs.
8. If a task seems to need breaking a rule, stop and ask.

## The loop for each issue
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
   The PR base is **dev**, never main. When squash-merging, GitHub adds ` (#<PR>)` to the title: remind the
   developer to delete it so the commit shows only the issue number.

## How to test (run from this repo; nothing here pushes)
- `%APPDATA%` only works in cmd.exe. In PowerShell write `$env:APPDATA`; in Claude's Bash tool write `$APPDATA`.
- Ingest dry run (PowerShell form):
  `python build_aip.py --saves "$env:APPDATA\.minecraft\saves" --logs "$env:APPDATA\.minecraft\logs" --archival-log "<bot folder>\archival_log.txt" --repo "..\minecraft-archive-test" --dry-run`
  The `archival_log.txt` in this repo is empty, so against it the build stops with "0 server visits".
  Ask the developer for the path of the real log in the bot's run folder.
- Integrity check (read-only): `python upload_aip.py --repo "..\minecraft-archive-test" --verify-only`
- Upload preview: `python upload_aip.py --repo "..\minecraft-archive-test" --dry-run`
- Syntax check after any edit (writes nothing; `py_compile` would leave a `__pycache__\` folder, and this repo
  has no `.gitignore`):
  `python -c "import sys;[compile(open(f,encoding='utf-8').read(),f,'exec') for f in sys.argv[1:]]" build_aip.py upload_aip.py`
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
  Minecraft username (`Setting user:` lines), which should be redacted (issue #6). `build_aip.py` already has a
  `--redact <text>` option and a `redact()` helper that hides Windows account names in paths.
- `upload_aip.py` refuses to push to a public repo unless `--allow-public` is given. Don't suggest that flag.
- The bot's log path on line 13 is hard-coded as `%APPDATA%\Roaming\.minecraft\...`. Python does not
  expand `%APPDATA%` in a plain string, and `%APPDATA%` already ends in `Roaming`, so this path is never
  found. This is a known bug to fix in v1.2 (fix: `os.path.expandvars(r"%APPDATA%\.minecraft\logs\latest.log")`).

## OAIS vocabulary
- SIP = world folder and logs. AIP = `aips/<ip>_<port>_<timestamp>/`.
- Descriptive Information = `catalogue.csv`.
- Ingest = `build_aip.py` (M-3 4.2.3.3). Archival Storage = `upload_aip.py` (M-3 4.2.3.4).
- Coordinate Updates = writing the storage id (commit id) back into `catalogue.csv` (issue #8). Not in
  v1.1: the commit id is only in `reports/storage_confirmation_<time>.json`.
- Cite M-3 section numbers, never the 2012 M-2 ones.
