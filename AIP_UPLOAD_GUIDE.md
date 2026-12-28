# AIP upload guide (v1.1)

How to turn the bot's downloaded worlds into OAIS AIPs and store them in a GitHub archive repo.

In v1.1 the AIPs go to **your own archive repo**: whichever repo you point `--repo` at. Nothing is sent
to the project's main archive. Adding AIPs to the main archive is planned for v1.2 (see the end of
this guide).

## What you need

- Windows, with **Python 3.12** and **Git for Windows** (https://git-scm.com) installed.
- **Command Prompt** (cmd.exe). The commands below use `%APPDATA%`, which only works there.
- A GitHub account.
- No extra Python packages. `build_aip.py` and `upload_aip.py` use only the standard library.

## One-time setup

1. **Create an empty private repo on GitHub**, for example `my-minecraft-archive`.
   It must be **private**: `upload_aip.py` refuses to upload to a public repo, because the worlds
   contain player data and their rights are unclear. Leave "Add a README" unticked.
   `build_aip.py` writes its own README.
2. **Clone the tools repo and your archive repo into the same folder:**
   ```
   cd C:\Dev
   git clone https://github.com/SF2040/minecraft-server-archive.git
   git clone https://github.com/<your-account>/my-minecraft-archive.git
   ```
3. **Tell Git who you are** (only once per PC):
   ```
   git config --global user.name "Your Name"
   git config --global user.email "you@example.com"
   ```
4. The first upload opens a browser window to sign in to GitHub. After that Git remembers you.
   No tokens or passwords are stored in any file.

## After each bot session

Run these from the tools repo folder (`minecraft-server-archive`).

**1. Build the AIPs (Ingest).** Try it with `--dry-run` first: it shows what would happen and
writes nothing.
```
python build_aip.py --saves "%APPDATA%\.minecraft\saves" --logs "%APPDATA%\.minecraft\logs" --archival-log "archival_log.txt" --repo "..\my-minecraft-archive" --dry-run
```
Then run the same command again without `--dry-run`.

`--archival-log` must be the `archival_log.txt` the bot wrote in the folder you started it from. The one that
comes with the tools repo is blank. If you started the bot from another folder, give the full path to that
log. To check it, look at the `archival_log: ... server visits` line of the dry run: the build stops if there
are 0 visits, and warns about worlds with no visit in the log.

Useful options:
- `--only 1.2.3.4_25565` builds only that world (you can repeat it).
- `--redact <text>` hides extra text in the copied log lines. Your Minecraft username is hidden
  automatically.
- `--reject-incomplete` skips worlds whose save could not be confirmed.

Worlds that are already in `catalogue.csv` (same content) are skipped, so a second run is safe.

**2. Upload the AIPs (Archival Storage).** Preview first, then upload:
```
python upload_aip.py --repo "..\my-minecraft-archive" --dry-run
python upload_aip.py --repo "..\my-minecraft-archive"
```
The upload:
1. re-checks the SHA-256 hash of every file in every AIP, and stops if anything has changed;
2. checks that the GitHub repo is private;
3. commits and pushes the new AIPs;
4. asks GitHub which commit it now holds, and writes
   `reports/storage_confirmation_<time>.json`. That file is uploaded with your next batch.

To check integrity at any time, without uploading anything:
```
python upload_aip.py --repo "..\my-minecraft-archive" --verify-only
```

## What ends up in your archive repo

```
aips/<ip>_<port>_<timestamp>/   one AIP per captured world (world zip, PDI files, aip.json)
catalogue.csv                   one row per AIP: server, version, QA status, hashes
reports/                        ingest reports and storage confirmations
docs/representation_information.md   how to open the worlds
README.md, .gitattributes, .gitignore  written on the first build
```

Each new AIP records the Auto-Archiver version that built it (e.g. `v1.2`): see `auto_archiver` under `tools` in
`pdi/provenance.json`. AIPs built with v1.1 or earlier don't have this line.

Never edit or re-save files under `aips/`. Any change breaks their hashes, and the next upload stops.

## Common problems

| Message | What to do |
|---|---|
| `... is PUBLIC` | On GitHub: repo > Settings > Danger Zone > Change visibility > Private. |
| `user.name` / `user.email` | Run the two `git config` commands from setup step 3. |
| Authentication / sign-in | Sign in when the browser window opens. |
| `not a git repository` / `No 'origin' remote` | Clone the archive repo from GitHub. Don't create the folder by hand. |
| `STOPPED: 0 server visits` | The `archival_log.txt` is blank or the wrong one. Use the one in the folder you started the bot from. |
| `INTEGRITY PROBLEMS` | A file in an AIP was changed or deleted. Nothing was uploaded. Restore the file from GitHub. |
| `Files over GitHub's 100 MB limit` | That world is too big for GitHub. Remove that AIP folder before it is uploaded. |

## Coming in v1.2: contributing to the main archive

v1.1 cannot add your AIPs to the project's main archive. The only way to do that today is for the
owner to add you as a collaborator, which gives you write access.

v1.2 is planned to work through forks and pull requests:
1. Fork the main archive on GitHub.
2. Build and upload your AIPs into your fork, as above.
3. Open a pull request to the main archive.
4. An automatic check verifies the AIPs (hashes, layout, catalogue rows).
5. The owner reviews the pull request and merges it.
