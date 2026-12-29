#!/usr/bin/env python3
"""
upload_aip.py - OAIS "Archival Storage" step for the Minecraft Auto-Archiver.
Run it BY HAND after build_aip.py. It never touches the bot.

  1. Error Checking : re-computes every SHA-256 in every AIP and stops if anything differs
  2. Safety check   : refuses to push if the GitHub repo is public (override: --allow-public)
  3. Receive Data   : git add / commit / push to your GitHub repo
  4. Confirmation   : asks GitHub which commit it now holds and compares it with yours,
                      then writes reports/storage_confirmation_<time>.json

Needs Git for Windows (https://git-scm.com) with the repo already cloned. The first push opens a
browser window to sign in to GitHub; after that it remembers you. No tokens in any file.

  python upload_aip.py --repo "C:\\path\\to\\your\\repo"
  python upload_aip.py --repo "..." --verify-only      (just check integrity, no git needed)
  python upload_aip.py --repo "..." --dry-run          (show what would be uploaded)

Contributors (no write access to the main archive) use --submit-pr instead. It adds the new AIPs to a
fork of the main archive and opens a pull request. Needs the GitHub CLI (https://cli.github.com),
signed in once with: gh auth login
  python upload_aip.py --repo "..." --submit-pr --dry-run
  python upload_aip.py --repo "..." --submit-pr
"""
import argparse
import gzip
import hashlib
import ipaddress
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from build_aip import (CAPTURED_BY, NAME_RE, PLAYER_FILES, SCHEMA, SCHEMA_WDL, UUID_RE, UUID_TAG, WDL_FILES,
                       append_catalogue, catalogue_row, inventory_zip, read_catalogue, run_qa, wdl_file_problem,
                       write_json)

LIMIT = 95 * 1024 * 1024
PUSH_TRIES = 3  # how many times a normal upload tries the push before it stops
ARCHIVE = "SF2040/minecraft-archive-AIPUPLOAD"  # where --submit-pr sends pull requests
BRANCH = "aip-submission"                       # the one branch it uses on the contributor's fork
PR_LIMIT = 1500 * 1024 * 1024                   # GitHub refuses pushes over 2 GB
MAX_UNZIPPED = 2 * 1024 * 1024 * 1024
AIP_FILES = {"aip.json", "pdi/reference.json", "pdi/provenance.json", "pdi/context.json", "pdi/fixity.json",
             "pdi/access_rights.json", "pdi/session_log_excerpt.txt"}
AIP_ID_RE = re.compile(r"^(?P<name>.+)_\d{8}T\d{6}Z?(?:-[b-z])?$")
PROGRAM_RE = re.compile(r"(?i)\.(exe|dll|msi|scr|bat|cmd|ps1|vbs|js|jar|lnk|sh)$")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_aips(repo):
    """Fixity check. Returns (number of AIPs checked, list of problems)."""
    problems, n = [], 0
    root = repo / "aips"
    for aip in sorted(root.glob("*")) if root.exists() else []:
        if not aip.is_dir() or aip.name.endswith(".tmp"):
            continue
        n += 1
        try:
            manifest = json.loads((aip / "aip.json").read_text(encoding="utf-8"))
            fixity = json.loads((aip / "pdi" / "fixity.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            problems.append(f"{aip.name}: cannot read aip.json / fixity.json ({e})")
            continue
        listed = {f["path"] for f in manifest["files"]}
        for f in manifest["files"]:
            p = aip / f["path"]
            if not p.exists():
                problems.append(f"{aip.name}: missing {f['path']}")
            elif sha256_file(p) != f["sha256"]:
                problems.append(f"{aip.name}: CHANGED {f['path']}")
        extra = {p.relative_to(aip).as_posix() for p in aip.rglob("*") if p.is_file()} - listed - {"aip.json"}
        problems += [f"{aip.name}: unlisted file {x}" for x in sorted(extra)]
        zp = aip / fixity["content_file"]
        if zp.exists() and sha256_file(zp) != fixity["sha256"]:
            problems.append(f"{aip.name}: content zip does not match fixity.json")
    return n, problems


def private_text(text):
    """Private details that must never be in a submitted text file."""
    found = []
    if re.search(r"(?i)[A-Z]:[\\/]+Users[\\/]+(?!<redacted>(?![\w-]))[^\\/\s]", text):
        found.append("a Windows account name in a path")
    if re.search(r"Setting user: (?!<redacted>)\S", text):
        found.append("a Minecraft username")
    if UUID_RE.search(text):
        found.append("a player ID")
    return found


def is_public_address(host):
    """False for home networks and this PC (192.168.x.x, 127.0.0.1, *.local ...)."""
    if re.fullmatch(r"[\d.]+", host):
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return False
    return not host.lower().endswith((".local", ".lan", ".home", ".internal", ".localdomain", ".localhost", ".arpa"))


def world_problems(path, fixity, prov, manifest):
    """Checks on the world zip itself, and that the quality status follows from it and from the logged capture.
    The size is checked before anything is unpacked."""
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if sum(i.file_size for i in infos) > MAX_UNZIPPED:
            return ["the world is too big when unzipped"]
        names = [i.filename for i in infos]
        problems = [f"unsafe path in the zip: {n}" for n in names
                    if n.startswith(("/", "\\")) or ":" in n or ".." in re.split(r"[\\/]", n)]
        problems += [f"program or script in the zip: {n}" for n in names if PROGRAM_RE.search(n)]
        if any(PLAYER_FILES.search(n) for n in names):
            problems.append("the zip has player files that identify the contributor (built with an older build_aip.py?)")
        for i in infos:
            if i.filename.endswith("level.dat"):
                with z.open(i) as f, gzip.open(f) as g:
                    if any(m[2] != bytes(16) for m in UUID_TAG.finditer(g.read(64 << 20))):
                        problems.append("level.dat has a player ID")
            elif i.filename.endswith("Capture Metadata.md") and CAPTURED_BY.search(z.read(i).decode("utf-8", "replace")):
                problems.append("the WorldTools metadata has a username or world name")
            elif WDL_FILES.search(i.filename):
                problem = wdl_file_problem(i.filename, z.read(i).decode("utf-8", "replace"))
                if problem:
                    problems.append(f"{i.filename} {problem}")
    bad, inv, digest = inventory_zip(path)
    status, checks, _ = run_qa(inv, bad, path.stat().st_size, prov["capture"], manifest["schema"],
                               prov.get("download_record"))
    if status == "rejected":
        problems.append("the world is damaged, too big, or has no level.dat / region data")
    elif manifest["qa_status"] != status or [(c["check"], c["ok"]) for c in manifest["qa_checks"]] != \
            [(c["check"], c["ok"]) for c in checks]:
        problems.append(f"the quality status should be '{status}', from the world and its log")
    if digest != fixity["content_digest"] or inv != fixity["inventory"]:
        problems.append("the world does not match the file list in fixity.json")
    return problems


def submission_problems(aip, row):
    """Is this AIP fit for the public archive? Used before a pull request is sent, and again by check_pr.py."""
    m = AIP_ID_RE.match(aip.name)
    world = NAME_RE.match(m["name"]) if m else None
    if not world:
        return ["the folder is not named <ip>_<port>_<timestamp>"]
    if not is_public_address(world["ip"]):
        return ["the server is on a home network, not public"]
    content = f"content/{m['name']}.zip"
    files = {p.relative_to(aip).as_posix() for p in aip.rglob("*") if p.is_file()}
    if files != AIP_FILES | {content}:
        return [f"unexpected or missing files: {', '.join(sorted(files ^ (AIP_FILES | {content})))}"]
    if not row:
        return ["no row in catalogue.csv"]
    problems = []
    try:
        texts = {f: (aip / f).read_text(encoding="utf-8") for f in AIP_FILES}
        manifest = json.loads(texts["aip.json"])
        pdi = {k: json.loads(texts[f"pdi/{k}.json"]) for k in ("reference", "provenance", "context", "fixity",
                                                               "access_rights")}
        ref, prov, fixity, rights = pdi["reference"], pdi["provenance"], pdi["fixity"], pdi["access_rights"]
        problems += [f"{f} has {x}" for f, t in sorted(texts.items()) for x in private_text(t)]
        if manifest["schema"] not in (SCHEMA, SCHEMA_WDL):
            return [f"unknown AIP format: {manifest['schema']}"]
        if {f["path"] for f in manifest["files"]} != files - {"aip.json"}:
            problems.append("aip.json does not list exactly the files in the folder")
        problems += [f"catalogue.csv has the wrong {k}" for k, v in catalogue_row(pdi, manifest).items()
                     if row.get(k) != v]
        problems += [f"catalogue.csv has a spreadsheet formula in {k}" for k, v in row.items()
                     if re.match(r"[=+@\t\r]|-(?!\d)", str(v))]
        if (manifest["aip_id"], ref["aip_id"], fixity["content_file"], ref["server_ip"], str(ref["server_port"])) != \
                (aip.name, aip.name, content, world["ip"], world["port"]):
            problems.append("the AIP id or server address is not the same in every file")
        if not prov["discovery_and_visit"]:
            problems.append("no visit in archival_log.txt matches this world: delete this AIP folder and its catalogue.csv "
                            "row, then build it again with the archival_log.txt from the folder the bot was started from")
        if not (rights.get("archiver_player_data_removed") is True and rights.get("archiver_username_hidden") is True):
            problems.append("your Minecraft username may still be in it: delete this AIP folder and its catalogue.csv "
                            "row, then build it again with --redact <your Minecraft username>")
        problems += world_problems(aip / content, fixity, prov, manifest)
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile, zlib.error,
            RuntimeError, NotImplementedError) as e:
        problems.append(f"cannot be read ({type(e).__name__}: {e})")
    return problems


def report_problems(path, aip_ids):
    """An ingest report must be about the submitted AIPs and must not name the contributor's other worlds."""
    try:
        text = path.read_text(encoding="utf-8")
        report = json.loads(text)
        problems = private_text(text)
        if not isinstance(report["skipped_not_server_worlds"], int):
            problems.append("the names of other worlds")
        if re.search(r"[\\/]", report["saves"]):
            problems.append("a folder path")
        if not report["worlds"] or not all(w.get("aip_id") in aip_ids for w in report["worlds"]):
            problems.append("worlds that are not in this submission")
        return problems
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return [f"unreadable content ({type(e).__name__})"]


def git(repo, *args, check=True, text=None):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, input=text)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def repo_is_public(url):
    """True = public, False = private/not found, None = could not tell."""
    m = re.search(r"github\.com[:/](?P<o>[^/]+)/(?P<r>[^/]+?)(?:\.git)?/?$", url)
    if not m:
        return None
    req = urllib.request.Request(f"https://api.github.com/repos/{m['o']}/{m['r']}",
                                 headers={"User-Agent": "auto-archiver"})
    try:
        urllib.request.urlopen(req, timeout=10)
        return True
    except urllib.error.HTTPError as e:
        return False if e.code == 404 else None
    except Exception:
        return None


def gh(method, path, data=None):
    """Call the GitHub API through the GitHub CLI, which holds the sign-in. Returns the parsed answer.
    The data goes in through stdin, because Windows limits the length of a command."""
    r = subprocess.run(["gh", "api", "-X", method, path, *(["--input", "-"] if data else [])], capture_output=True,
                       text=True, encoding="utf-8", input=json.dumps(data) if data else None)
    if r.returncode != 0:
        raise RuntimeError(f"GitHub said no ({method} {path}):\n{(r.stderr or r.stdout).strip()}")
    return json.loads(r.stdout or "null")


def find_new_aips(repo, work):
    """Compare the local archive folder with the main archive. Returns (AIP folders to send, their catalogue rows)."""
    have = set(git(work, "ls-tree", "--name-only", "HEAD", "aips/").splitlines())
    known = {r["content_digest"] for r in read_catalogue(work / "catalogue.csv")}
    rows = {r["aip_id"]: r for r in read_catalogue(repo / "catalogue.csv")}
    send, total = [], 0
    for aip in sorted((repo / "aips").glob("*")):
        row = rows.get(aip.name)
        if not aip.is_dir() or aip.name.endswith(".tmp") or f"aips/{aip.name}" in have:
            continue
        if row and row["content_digest"] in known:
            continue
        problems = submission_problems(aip, row)
        size = sum(p.stat().st_size for p in aip.rglob("*") if p.is_file())
        if problems:
            print(f"  NOT SENT {aip.name}:", *problems, sep="\n      - ")
        elif total + size > PR_LIMIT:
            print(f"  LATER    {aip.name}: this pull request is full, send it after this one is merged")
        else:
            send.append(aip)
            total += size
            print(f"  new      {aip.name} ({row['qa_status']})")
    return send, [rows[a.name] for a in send]


def submit_pr(repo, archive, dry_run):
    """Add the new AIPs to the contributor's fork of the archive and open (or update) a pull request."""
    if not shutil.which("git") or not (dry_run or shutil.which("gh")):
        print("This needs Git (https://git-scm.com) and the GitHub CLI (https://cli.github.com).\n"
              "Install them, open a new terminal, run 'gh auth login' once, and try again.")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        try:
            # A small temporary copy of the archive: its history and top-level files, without the stored worlds
            work = Path(tmp) / "archive"
            print(f"Comparing with {archive} ...")
            git(tmp, "-c", "core.longpaths=true", "clone", "--filter=blob:none", "--sparse", "-c", "core.autocrlf=true",
                "-c", "core.longpaths=true", "-c", "gc.auto=0", f"https://github.com/{archive}.git", str(work))
            send, rows = find_new_aips(repo, work)
            if not send:
                print("Nothing new to submit.")
                return 0
            ids = [a.name for a in send]
            if dry_run:
                print(f"Would submit {len(ids)} AIP(s) to {archive}. Nothing was sent.")
                return 0

            user = gh("GET", "user")
            login = user["login"]
            if login.lower() == archive.split("/")[0].lower():
                print("You own this archive, so you cannot fork it. Upload directly, without --submit-pr.")
                return 1

            # An open pull request is replaced below, so it must not hold anything that is missing here
            github = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
            is_open = gh("GET", f"repos/{archive}/pulls?state=open&head={login}:{BRANCH}")
            if is_open:
                git(work, *github, "fetch", "--filter=blob:none", f"https://github.com/{archive}.git",
                    f"refs/pull/{is_open[0]['number']}/head")
                there, stored = (set(git(work, "ls-tree", "--name-only", c, "aips/").splitlines())
                                 for c in ("FETCH_HEAD", "HEAD"))
                lost = sorted(there - stored - {f"aips/{i}" for i in ids})
                if lost:
                    print(f"\nYour open pull request {is_open[0]['html_url']} also has these AIPs, which cannot be sent "
                          "from this folder:", *lost, sep="\n  ")
                    print("Nothing was changed. Wait until it is merged, or close it on GitHub to leave them out.")
                    return 1

            print(f"\nThese {len(ids)} AIP(s) will be PUBLIC, in a fork on your GitHub account ({login}) and in a "
                  f"pull request to {archive}.\nYour GitHub username will be shown with them.")
            if input("Type yes to continue: ").strip().lower() != "yes":
                print("Stopped. Nothing was sent.")
                return 0

            # Add to the existing aips/, catalogue.csv and reports/
            for aip in send:
                shutil.copytree(aip, work / "aips" / aip.name)
            for row in rows:
                append_catalogue(work / "catalogue.csv", row)
            (work / "reports").mkdir(exist_ok=True)
            have = git(work, "ls-tree", "--name-only", "HEAD", "reports/").splitlines()
            for rep in sorted((repo / "reports").glob("ingest_*.json")):
                if f"reports/{rep.name}" in have:
                    continue
                report = json.loads(rep.read_text(encoding="utf-8"))
                # Only the submitted worlds: the others may be the contributor's own
                report["worlds"] = [w for w in report["worlds"] if w.get("aip_id") in ids]
                report["summary"] = dict(Counter(w["qa_status"] for w in report["worlds"]))
                out = work / "reports" / rep.name
                write_json(out, report, [])
                if report_problems(out, ids):
                    out.unlink()
            base = git(work, "rev-parse", "--abbrev-ref", "HEAD")
            git(work, "checkout", "-B", BRANCH)
            git(work, "add", "--sparse", "--", "aips", "catalogue.csv", "reports")
            email = f"{user['id']}+{login}@users.noreply.github.com"  # GitHub's no-reply address, not the real one
            git(work, "-c", f"user.name={login}", "-c", f"user.email={email}", "-c", "commit.gpgsign=false",
                "commit", "-F", "-", text=login + "\n\n" + "\n".join(ids))

            # Fork (GitHub returns the existing fork if there is one), then replace our own branch on it
            fork = gh("POST", f"repos/{archive}/forks")["full_name"]
            if fork.lower() == archive.lower():
                raise RuntimeError("GitHub did not give a separate fork, so nothing was pushed.")
            try:  # bring an older fork up to date on GitHub, so only the new AIPs have to be uploaded
                gh("POST", f"repos/{fork}/merge-upstream", {"branch": base})
            except RuntimeError as e:
                if "workflow" in str(e):
                    raise
            print(f"Uploading to your fork {fork} ...")
            for attempt in range(5):
                try:
                    git(work, *github, "push", "--force", f"https://github.com/{fork}.git", f"HEAD:refs/heads/{BRANCH}")
                    break
                except RuntimeError as e:
                    if attempt == 4 or "not found" not in str(e).lower():
                        raise
                    time.sleep(5)  # a new fork takes a moment to be ready

            title, body = f"{login}: {len(ids)} AIP(s)", "New AIPs:\n" + "\n".join(f"- `{i}`" for i in ids)
            pr = {"title": title, "body": body[:60000]}  # GitHub allows 65,536 characters
            if is_open:
                pr = gh("PATCH", f"repos/{archive}/pulls/{is_open[0]['number']}", pr)
            else:
                pr = gh("POST", f"repos/{archive}/pulls", {**pr, "head": f"{login}:{BRANCH}", "base": base})
        except RuntimeError as e:
            print(e)
            if "workflow" in str(e):
                print("\nRun 'gh auth refresh -s workflow' and try again.")
            else:
                print("\nIf this is about signing in, run 'gh auth login'. It is safe to run this command again.")
            return 1
    print(f"{'Updated' if is_open else 'Opened'} your pull request: {pr['html_url']}\n"
          "An automatic check runs on it, then the owner reviews it. Keep your local AIPs until it is merged.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Verify and upload the archive repo to GitHub.")
    ap.add_argument("--repo", required=True, help="your archive folder (a clone of the GitHub repo)")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-public", action="store_true", help="push even if the GitHub repo is public")
    ap.add_argument("--submit-pr", action="store_true",
                    help="contributors: send new AIPs to the main archive as a pull request from your fork")
    ap.add_argument("--archive", default=ARCHIVE, metavar="OWNER/NAME", help="the archive --submit-pr sends to")
    a = ap.parse_args()
    repo = Path(a.repo)

    # 1. Error checking
    n, problems = verify_aips(repo)
    if problems:
        print(f"INTEGRITY PROBLEMS in {len(problems)} place(s) - nothing was uploaded:")
        for p in problems:
            print("  -", p)
        return 1
    print(f"Integrity check passed: {n} AIP(s), every hash matches.")
    if a.verify_only:
        return 0
    if a.submit_pr:
        return submit_pr(repo, a.archive, a.dry_run)

    # prerequisites
    if not shutil.which("git"):
        print("Git is not installed (or not on PATH). Install Git for Windows from https://git-scm.com and try again.")
        return 1
    if not (repo / ".git").exists():
        print("This folder is not a git repository. Clone your GitHub repo first (see the setup steps).")
        return 1
    remote = git(repo, "remote", "get-url", "origin", check=False)
    if not remote:
        print("No 'origin' remote. Clone the repo from GitHub instead of creating the folder by hand.")
        return 1

    # 2. Safety
    pub = repo_is_public(remote)
    if pub is True and not a.allow_public:
        print(f"{remote} is PUBLIC. These worlds contain player data and unclear rights - make the repo private "
              "(GitHub > repo > Settings > Danger Zone > Change visibility) or re-run with --allow-public.")
        return 1
    if pub is None:
        print("Warning: could not check whether the repo is private (offline, or GitHub limit). Continuing.")

    big = [p for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts and p.stat().st_size > LIMIT]
    if big:
        print("Files over GitHub's 100 MB limit:", *[str(b) for b in big], sep="\n  ")
        return 1

    # what would change
    # (a leftover storage_confirmation file alone is not a reason to push)
    changed = [ln for ln in git(repo, "status", "--porcelain", "-uall").splitlines()
               if "reports/storage_confirmation_" not in ln]
    if not changed:
        print("Nothing new to upload.")
        return 0
    if a.dry_run:
        pending = sorted({m[1] for ln in changed if (m := re.search(r"aips/([^/]+)/", ln))})
        print(f"Would upload {len(pending)} AIP(s) and {len(changed)} changed file(s):")
        print(*[f"  {x}" for x in pending], sep="\n")
        return 0

    # 3. Receive data: commit + push
    git(repo, "add", "-A")
    ids = sorted({m[1] for m in re.finditer(r"^aips/([^/]+)/", git(repo, "diff", "--cached", "--name-only"), re.M)})
    msg = (f"Ingest {len(ids)} AIP(s)\n\n" + "\n".join(ids)) if ids else "Update catalogue and reports"
    try:
        git(repo, "commit", "-m", msg)
        branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    except RuntimeError as e:
        print(e)
        print("\nIf this mentions 'user.name' or 'user.email', run:\n  git config --global user.name \"Your Name\"\n"
              "  git config --global user.email \"you@example.com\"")
        return 1
    for attempt in range(1, PUSH_TRIES + 1):
        try:
            git(repo, "push", "-u", "origin", "HEAD")
            break
        except RuntimeError as e:
            print(f"Upload failed (try {attempt} of {PUSH_TRIES}).")
            if attempt == PUSH_TRIES:
                print(f"\n{e}\n\nUpload failed after {PUSH_TRIES} tries. Your AIPs are saved in a commit on this PC, "
                      "but they are NOT confirmed on GitHub.\nCheck your internet connection and GitHub sign-in, then run:\n"
                      f'  git -C "{repo.resolve()}" push -u origin HEAD')
                return 1
            time.sleep(5)

    # 4. Storage confirmation: ask the remote what it holds
    local = git(repo, "rev-parse", "HEAD")
    remote_line = git(repo, "ls-remote", "origin", f"refs/heads/{branch}")
    remote_sha = remote_line.split()[0] if remote_line else ""
    ok = remote_sha == local
    conf = {"verified": ok, "when_utc": datetime.now(timezone.utc).isoformat(), "remote": remote,
            "branch": branch, "commit": local, "remote_commit": remote_sha, "aips": ids}
    out = repo / "reports" / f"storage_confirmation_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(conf, indent=2) + "\n", encoding="utf-8")
    if ok:
        print(f"Stored and confirmed: commit {local[:10]} is on GitHub ({len(ids)} AIP(s)).")
        print(f"Confirmation saved to {out.relative_to(repo)} (it is uploaded with your next batch).")
        return 0
    print("WARNING: GitHub does not report the commit you just pushed. Do not delete anything; try again.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
