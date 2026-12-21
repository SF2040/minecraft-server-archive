# Auto-Archiver: roadmap

Last updated 2026-12-17. Current release: **v1.0** (works on the developer's PC).
Next release: **v1.1**: fixes and polish only, so a fresh install on another Windows PC can archive and upload.
After that: **v2**: new features and optimisations (backlog in Part D).

- **Part A:** how development works (who does what, Git words, the loop, safety rules)
- **Part B:** one-time setup, step by step
- **Part C:** the v1.1 work list (one GitHub Issue each)
- **Part D:** v2 backlog and side notes
- **Part E:** decisions and learning links

---

# Part A: How development works

## A1. Who does what
| Who | Does | Never does |
|---|---|---|
| **You** | Create issues, push branches, open and merge Pull Requests, run real uploads, make releases | — |
| **Claude Code** (on your PC, Manual mode) | Reads code, plans, edits files on a feature branch, runs dry-run tests, stages and commits **after you approve each command** | Push, merge, touch `main`, edit the bot, run a real upload |
| **Advisor chat** (claude.ai) | Planning, OAIS and report questions, a second-opinion review of a finished PR | Edit your repos |
| **GitHub** | Stores the code, tracks issues, shows PRs, blocks direct pushes to `main` | — |

Claude Code runs **locally**: open a terminal in your cloned repo folder and type `claude`. Not in a
Codespace. A Codespace is a cloud Linux machine with no Minecraft, no Windows paths and none of your
logs, so nothing in this project could be tested there.

## A2. What is private and what is public
- Everything on your PC is private: edits, staged files, commits that haven't been pushed.
- Once you **push** to a **public** repo, that branch and its commits are public. So are its Issues and PRs.
  GitHub has no private branches inside a public repo.
- So for the public tools repo, only push a branch when the change is finished and tested. Unfinished
  experiments stay on your PC.
- A tidy trail of Issue → PR → release is what an employer wants to see. It shows a planned process.
  Messy early commits ("Add files via upload") are normal and stay. Never rewrite history to hide them.
- The archive repos hold data, not a portfolio. The **test archive** is private from day one. The **real
  archive** can be switched to private at any time. Visibility is separate from branches, tags and history:
  switching it changes nothing else.

## A3. Git words, in the order they happen
| Step | Word | Plain meaning | Who |
|---|---|---|---|
| 1 | **Issue** | A to-do card on GitHub ("Add .gitattributes"). Gets a number, e.g. #4 | You |
| 2 | **Branch** | A parallel copy of the code to work in, e.g. `4-line-endings` | **You** (Create a branch button on the issue) |
| 3 | **Edit** ("draft") | Change files on the branch | Claude Code (asks first) |
| 4 | **Stage** (`git add`) | Choose which changed files go into the next commit | Claude Code (asks first) |
| 5 | **Commit** | Save a named snapshot of the staged files, on your PC only | Claude Code (asks first) |
| 6 | **Push** | Upload the branch to GitHub | **You** |
| 7 | **Pull Request (PR)** | A GitHub page that asks "merge this branch into that one?" It shows the diff | **You** |
| 8 | **Merge** | Accept the PR, so the changes join the target branch | **You** |
| 9 | **Pull** (`git pull`) | Download the latest version of a branch to your PC | **You** |
| 10 | **Tag / Release** | Mark a commit on `main` as a version (v1.1) and publish release notes | **You** |

"Pull" means two different things: `git pull` downloads updates, and a Pull Request asks to merge.

## A4. Branches
```
main      ●───────────────────────────────●  v1.0 ... v1.1   (releases only, protected)
           \                             /
dev         ●──●──────●──────●──────●───●                    (v1.1 comes together here)
               \     / \    / \    /
4-line-endings  ●──●    ●──●    ●──●                         (one short branch per issue)
```
- `main`: only finished versions. Changes only through the final "Release v1.1" PR that **you** merge.
- `dev`: where v1.1 is assembled. Each issue's PR merges into `dev`.
- `<issue#>-<short-name>` (made by GitHub's **Create a branch** button on the issue, e.g. `4-line-endings`): one per issue. Deleted after merging.

## A5. The loop for one change (repeat for every issue)
```mermaid
flowchart LR
  I[You: pick Issue #n] --> B[You: Create a branch from the issue, source dev]
  B --> P[Claude Code: plan mode, read and propose]
  P -->|you approve| E[Claude: edit + dry-run tests]
  E --> R["/code-review"]
  R --> C[Claude: commit after your OK]
  C --> U[You: git push]
  U --> PR[You: open PR into dev, 'Closes #n']
  PR --> M[You: squash-merge]
  M --> L[You: git pull, delete branch]
```
1. **Pick** the next issue on GitHub (Issues tab → milestone "v1.1"). Do them in Part C's order.
2. **Make the branch on GitHub.** On the issue page: **Development → Create a branch** → **Change branch
   source: dev** → keep the name (e.g. `4-line-endings`) → **Checkout locally**. In the terminal, inside
   `minecraft-server-archive`, run `git fetch origin` then `git checkout <branch-name>`. Then run `claude`.
   Check the bottom of the screen says Manual (Shift+Tab cycles modes).
3. **Plan.** Switch to plan mode (Shift+Tab, or start the prompt with `/plan`) and say:
   *"Read CLAUDE.md and ROADMAP.md. Plan issue #n. Don't edit anything yet."* Read the plan, ask questions,
   and agree on it.
4. **Build.** Switch back to Manual and say: *"Implement the plan on this branch."* Approve or decline each
   edit and command as it asks.
5. **Test.** Claude runs the dry-run / verify-only commands from CLAUDE.md. **You** run anything that drives
   Minecraft or pushes real data.
6. **Review.** Type `/code-review`. Fix anything marked Important.
7. **Commit.** Say: *"Commit with message `fix: <what> (#n)`."* Approve the `git add` and `git commit` prompts.
8. **Push.** Exit Claude (or use a second terminal) and run `git push` (the branch already tracks GitHub).
9. **Open the PR** on GitHub. You'll see a "Compare & pull request" banner. Set **base: dev**. Use the
   template below. Read the diff yourself.
10. **Merge.** Choose **Squash and merge** (one clean commit in `dev`), then **Delete branch**. Then **close the
    issue by hand**: `Closes #n` only closes issues automatically when a PR merges into `main`.
11. **Tidy up locally:** `git switch dev`, `git pull`, `git branch -D <branch-name>` (capital `-D` is needed
    after a squash merge, because Git can't tell the work was merged).
12. Optional: paste the PR link into the advisor chat for a second opinion before merging.

PR description template:
```
## What
One or two sentences.

Closes #n

## How I tested
- python build_aip.py ... --dry-run  -> OK
- python upload_aip.py --repo ... --verify-only -> OK
```

Commit message style: `<type>: <what it does> (#issue)`. Types: `fix`, `docs`, `feat`, `chore`.
Example: `fix: write .gitattributes into new archive repos (#4)`.

## A6. Safety rules (layers, strongest first)
1. **GitHub ruleset on `main`** (free on public repos): a PR is required, and force-push and deletion are
   blocked. Even you go through a PR. Setup in B6.
2. **Claude Code deny rules** in `.claude/settings.json`: Claude can't run `git push` or `git merge`, even if
   asked. (These rules match the command text, so they back up Manual mode; they don't replace it.)
3. **Manual mode**: Claude asks before every edit and every command. Make it the starting mode in
   `.claude/settings.json`. In the Desktop app or VS Code, pick Manual in the mode selector.
4. **CLAUDE.md rules**: instructions Claude follows, but they aren't enforced. That's why layers 1–3 exist.

`.claude/settings.json` (committed in the tools repo):
```json
{
  "permissions": {
    "defaultMode": "default",
    "deny": [
      "Bash(git push *)",
      "Bash(git merge *)",
      "Bash(git rebase *)",
      "Bash(git reset --hard *)",
      "Bash(git branch -D *)",
      "Bash(git -C * push *)",
      "PowerShell(git push *)",
      "PowerShell(git merge *)",
      "PowerShell(git rebase *)",
      "PowerShell(git reset --hard *)",
      "PowerShell(git branch -D *)",
      "PowerShell(git -C * push *)"
    ]
  }
}
```
(`"default"` is the settings name for Manual mode. On Windows Claude Code has both a Bash and a PowerShell
tool, so each rule is listed for both. A real upload pushes from inside `upload_aip.py`, which these rules
cannot see.)

## A7. Should you use GitHub Issues?
Yes, lightly. One issue per change, one milestone per release. It costs about a minute per change and gives you:
a public to-do list, branches linked to issues, PRs linked back to issues, and auto-made release notes. Skip project boards, templates and bots for now. This file stays the master plan, and Issues
are the day-to-day tracker.

---

# Part B: One-time setup (do in order)

| Step | What | How |
|---|---|---|
| **B1** | **Back up v1.0** | Zip the bot folder, `%APPDATA%\.minecraft\saves`, `...\logs`, `archival_log.txt` and the archive folder into `AutoArchiver_v1_backup.zip`, and copy it off the PC |
| **B2** | **Release v1.0** on both repos (tools repo done ✓) | Repo → **Releases** → **Draft a new release** → **Choose a tag** → type `v1.0` → **Create new tag** → target `main` → title "v1.0 – working pipeline" → **Publish** |
| **B3** | **Create the test archive** | GitHub → **New repository** → name `minecraft-archive-test` → **Private** → no README → Create |
| **B4** | **Check your tools** | In a terminal: `git --version`, `python --version` (3.12 or newer), `claude --version`. Install whatever is missing: Git for Windows, Python 3.12+, Claude Code (Claude Code docs → Quickstart). Optional: GitHub Desktop if you'd rather click than type. Not installed yet: the GitHub CLI `gh` (only needed later for `/ship`) |
| **B5** | **Make the workspace** | `mkdir C:\Dev\AutoArchiver`, then `cd` there and run `git clone` for each repo: `minecraft-server-archive` (tools; Claude Code works here), `minecraft-archive-AIPUPLOAD` (real archive) and `minecraft-archive-test` (test archive) |
| **B6** | **Protect `main`** (tools repo; also the real archive while it is public) | Repo → **Settings** → **Rules** → **Rulesets** → **New branch ruleset** → name "protect-main" → Enforcement: **Active** → Target: **Include default branch** → tick **Restrict deletions**, **Block force pushes**, **Require a pull request before merging** (required approvals: 0) → **Create** |
| **B7** | **Merge settings** | Repo → **Settings** → **General** → Pull Requests: keep **Allow squash merging** and **Allow merge commits**, tick **Automatically delete head branches** |
| **B8** | **Create `dev`** | Done ✓ |
| **B9** | **Milestone and issues** (done ✓, except the C10 issue; it gets the next free number, because #11 is the PR for #10) | `github.com/SF2040/minecraft-server-archive/milestones/new` → "v1.1". Then create one issue per row of Part C, each with the milestone and a label (`bug` / `documentation` / `enhancement`). Put the "Done when" text in each issue |
| **B10** | **Your first loop, by hand** (issue #10) | On issue #10: **Development → Create a branch** (source **dev**) → in the terminal run `git fetch origin` then `git checkout 10-cc-setup` → copy in `CLAUDE.md` and `ROADMAP.md`, then `mkdir .claude` and put `settings.json` in it → `git status` (check the files listed) → `git add CLAUDE.md ROADMAP.md .claude/settings.json` → `git commit -m "chore: add Claude Code setup and roadmap (#10)"` → `git push` → on GitHub open a PR with **base: dev**, body `Closes #10` → **Squash and merge** → close issue #10 by hand. Practice for A5 |
| **B11** | **First Claude Code session, read-only** | `git switch dev`, `git pull`, `claude`. Check it shows Manual. In plan mode, say: *"Explain this codebase and tell me anything in CLAUDE.md that is wrong. Don't edit anything."* Fix CLAUDE.md through a normal loop if needed |
| **B12** | Start Part C at C2 | — |

---

# Part C: v1.1 work list (fixes only; the bot file `minecraft_archiver4.py` is not edited)

Order runs from the smallest and safest change to the largest. One issue = one branch = one PR into `dev`.
| C# | GitHub issue | Repo | Done when |
|---|---|---|---|
| C1 | **#10** Claude Code setup: CLAUDE.md, ROADMAP.md, `.claude/settings.json` | tools | Merged by hand (B10) |
| C1b | **#12** Correct CLAUDE.md, ROADMAP and `.claude/settings.json` after the first review (B11) | tools | Merged into `dev` |
| C2 | **#1** Remove the unused `fetch_servers.py.txt` draft and the empty `prepare_servers.py.txt` | tools | Files gone; README explains getting `servers.json` by hand from the API; `requests` removed from the README's pip line; "Repository contents" table updated; decision made on `path.py.txt` (keep for #3 or remove) |
| C3 | **#2** Fix the bot README: clone URL, companion repo link, click coordinates that match the code, `"cracked": false` = online-mode (not whitelisting) | tools | Every README statement matches the code |
| C4 | **#3** Fresh-install guide in the README: Python, Git for Windows, Minecraft 1.21.4 + Fabric + exact mod versions, 1920x1080 fullscreen, WorldTools key F12, `servers.json` step, **set the log path on line 13 of the bot to your own** (the one manual edit), creating your own private archive repo | tools | Someone could follow it with no other help |
| C5+C6 | **#4** Line endings: (a) `build_aip.py` writes a `.gitattributes` (`aips/** text=auto eol=crlf`) into any archive repo that has none; (b) add the same file **by hand** to the real archive | tools + real archive | A fresh clone of both the test archive and the real archive passes `--verify-only` |
| C7 | **#5** Docs say M-3, not M-2: the README text built into `build_aip.py`, using ISO 14721:2025 / CCSDS 650.0-M-3 section numbers | tools | No "M-2" left |
| C8 | **#6** Privacy: `build_aip.py` hides the Minecraft username (`Setting user:` lines) in future log excerpts; README and `access_rights.json` text describe the real visibility. Existing AIPs are not edited | tools | Dry run shows no username in excerpts |
| C9 | **#7** AIP id collision: handle more than one same-second capture (`-b`, `-c`, ...) instead of crashing | tools | Tested with three fake captures |
| C10 | **#13 or next free number (create it)** One home for the scripts: delete the copies of `build_aip.py` / `upload_aip.py` from the real archive; its README points to the tools repo | real archive (by hand) + tools README | Only one copy of each script |
| C11 | **#8** OAIS Coordinate Updates: after a confirmed push, `upload_aip.py` writes the commit id into a new `storage_commit` column in `catalogue.csv` and commits it with the storage confirmation JSON (OAIS M-3 4.2.3.3, p.4-7) | tools | Test archive on GitHub shows the commit id and the confirmation file |
| C12 | **#9** Session wrapper `run_session.bat`: build dry run → "continue? (y/n)" → build → upload; stops on error | tools | One double-click after a bot session |
| C13 | No issue: the checklist below goes in the "Release v1.1" PR description | all | Checklist below |

Suggested order: #10 → #12 → #1 → #2 → #3 → #5 → #4 → #7 → #6 → C10 issue → #8 → #9 → release.

**C13 checklist (do it yourself, ideally on another Windows user account or a second PC):**
1. Clone the tools repo into a new empty folder and follow only the README.
2. Run the bot for a short session (3–5 servers).
3. Double-click `run_session.bat` and upload to `minecraft-archive-test`.
4. On GitHub: the AIPs, `catalogue.csv` with commit ids, and the storage confirmation are all there.
5. Clone the test archive somewhere else, then run `--verify-only` → all pass.
6. Then: PR **dev → main** titled "Release v1.1" → **Create a merge commit** (keeps the issue history) →
   Releases → tag `v1.1` on `main` → **Generate release notes** → Publish → close the milestone.

---

# Part D: v2 backlog (not in v1.1)

## Features and optimisations
| ID | Item |
|---|---|
| P2.1 | `fetch_servers.py`: auto-download `servers.json`; try the API's whitelist filter; skip servers already archived; skip servers that kicked you with "not white-listed" |
| P2.3 | GitHub Action: `--verify-only` on every push plus a weekly run (OAIS Error Checking on a schedule) |
| P1.6 | `upload_aip.py`: the public check stops if GitHub can't be asked |
| — | Record tool versions per capture (only if more Minecraft versions are supported) |

## Bot fixes (only after you lift the "don't touch the bot" rule)
| ID | Finding | Fix |
|---|---|---|
| B1 | The connection check starts reading the log about 22 s after Join is clicked, so it misses most failures | Pass `initial_log_pos` |
| B2 | Any `[Meteor]` line counts as a build (3 of 40 AIPs came from "Toggled Freecam/Flight") | Match `Possible build located near` only |
| B3 | The coordinate pattern fails on decimals and on messages with no Y | Allow decimals and an optional Y |
| B4 | Hard-coded log path with your Windows username (line 13) | `%APPDATA%` via `os.path.expandvars`. Removes the manual step from C4 |
| B5 | Tab-only blank lines (l.91–97), a comment that says 4 s where the code sleeps 8, unused imports | Clean up |
| B6 | No resume or skip after a crash | Skip servers already logged or archived |
| B7 | Fixed waits (10 s + 8 s + 60 s) | Waits that stop early when something is found |

## Report tasks (can run alongside, no code)
Clean test-run evidence (C13 output), updated OAIS conformance table (Coordinate Updates → Yes), draw.io
flowchart, a "related standards" paragraph (ISO 16363, ISO 20652 PAIMAS, NDSA Levels, BagIt), and citing
OAIS as ISO 14721:2025 / CCSDS 650.0-M-3.

## Side notes for later
- Deployability: contributors submit AIPs by PR, and an Action runs the QA and fixity checks.
- Other Minecraft versions. Repo size (about 1 GB at about 300 captures, then consider Releases or LFS).
- Claude Code tools to learn after v1.1: `/ship` (opens and watches PRs; needs the GitHub CLI), the
  Superpowers plugin (brainstorm / write-plan skills), custom skills, hooks, subagents, prompt refinement.

---

# Part E: Decisions and learning

| Date | Decision |
|---|---|
| 2026-12-16 | No pre-run ping (the API already pings; whitelisted servers answer pings normally) |
| 2026-12-16 | Bot findings kept as a v2 backlog |
| 2026-12-17 | v1.1 = fixes only: review findings 1, 2, 9, 11, 12 (non-bot parts) + wrapper + Coordinate Updates |
| 2026-12-17 | Bot file stays as is in v1.1; the fresh-install guide tells users to set line 13 (assumed, see B4 above) |
| 2026-12-17 | Unused fetch draft removed, manual `servers.json` step documented (assumed) |
| 2026-12-17 | Tests upload to a private `minecraft-archive-test`; the real archive stays untouched until v1.1 (assumed) |
| 2026-12-17 | Scripts live only in the tools repo (assumed) |
| 2026-12-17 | Tools repo stays public; the real archive may go private after v1.1 |
| 2026-12-17 | Workflow: Issues + feature branches → `dev` → release PR to `main`; Claude never pushes or merges |

Learning links:
- Claude Code docs: https://code.claude.com/docs (Common workflows, Permission modes, Memory, `/code-review`)
- Anthropic Academy: https://anthropic.skilljar.com/
- GitHub Skills, "Introduction to GitHub" and "Review pull requests": https://skills.github.com
- GitHub Docs, rulesets: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets
- Pro Git book: https://git-scm.com/book
