#!/usr/bin/env python3
"""
check_pr.py - automatic check of a pull request that adds AIPs to the archive.
The GitHub Action in archive_workflow/check-aips.yml runs it. It only reads files and never runs any.

A pull request passes only if:
  * it adds new AIPs, new ingest reports and new catalogue.csv rows, and changes or deletes nothing else
  * every hash in the archive matches (the same check as upload_aip.py --verify-only)
  * every new AIP passes submission_problems() in upload_aip.py (layout, catalogue row, world, privacy)

It cannot prove that a world really came from the server it names. The owner still decides.

  python check_pr.py --repo "C:\\path\\to\\archive" --base main     (compare the current commit with main)
"""
import argparse
import csv
import io
import os
import re
import subprocess
import sys
from pathlib import Path

from upload_aip import report_problems, submission_problems, verify_aips

REPORT_RE = re.compile(r"^reports/ingest_\d{8}T\d{6}Z\.json$")


def git_bytes(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True).stdout


def catalogue_at(repo, commit):
    """catalogue.csv in one commit, as a list of rows (the first is the header)."""
    if not git_bytes(repo, "ls-tree", commit, "catalogue.csv"):
        return []
    text = git_bytes(repo, "show", f"{commit}:catalogue.csv").decode("utf-8")
    return list(csv.reader(io.StringIO(text, newline="")))


def check(repo, base):
    """Returns (list of problems, catalogue rows of the new AIPs)."""
    problems, new_ids, reports = [], set(), []
    old_ids = {p.split("/")[1] for p in git_bytes(repo, "ls-tree", "--name-only", "-z", base, "aips/").decode().split("\0") if p}

    # 1. Only additions
    parts = git_bytes(repo, "diff", "--raw", "--no-renames", "-z", base, "HEAD").decode("utf-8", "replace").split("\0")
    for info, path in zip(parts[::2], parts[1::2]):
        mode, status = info.split()[1], info.split()[4]
        if path == "catalogue.csv" and status in "AM":
            continue
        aip = re.match(r"^aips/([^/]+)/.", path)
        if status != "A" or mode != "100644":
            problems.append(f"{path}: existing files must not be changed or deleted, and links are not allowed")
        elif aip and aip[1] not in old_ids:
            new_ids.add(aip[1])
        elif REPORT_RE.match(path):
            reports.append(path)
        else:
            problems.append(f"{path}: only new AIPs, new ingest reports and catalogue.csv rows can be submitted")

    # 2. catalogue.csv keeps every old row and gains one per new AIP
    old, new = catalogue_at(repo, base), catalogue_at(repo, "HEAD")
    added = new[len(old):] if old else new[1:]
    if new[:len(old)] != old:
        problems.append("catalogue.csv: existing rows were changed, moved or deleted")
    header = new[0] if new else []
    rows = [dict(zip(header, r)) for r in added if len(r) == len(header)]
    if len(rows) != len(added):
        problems.append("catalogue.csv: a new row has the wrong number of columns")
    if sorted(r.get("aip_id", "") for r in rows) != sorted(new_ids):
        problems.append("catalogue.csv: the new rows are not exactly one per new AIP")
    seen = {dict(zip(old[0], r)).get("content_digest") for r in old[1:]} if old else set()
    for r in rows:
        if r.get("content_digest") in seen:
            problems.append(f"{r.get('aip_id')}: this world is already in the archive")
        seen.add(r.get("content_digest"))
    if not new_ids:
        problems.append("no new AIPs in this pull request")
    if problems:
        return problems, rows  # do not open files from a pull request with the wrong shape

    # 3. Every new AIP and report, then every hash in the archive
    by_id = {r["aip_id"]: r for r in rows}
    for i in sorted(new_ids):
        problems += [f"{i}: {p}" for p in submission_problems(repo / "aips" / i, by_id[i])]
    for path in reports:
        problems += [f"{path}: has {p}" for p in report_problems(repo / path, new_ids)]
    if not problems:
        problems += verify_aips(repo)[1]
    return problems, rows


def main():
    ap = argparse.ArgumentParser(description="Check a pull request that adds AIPs to the archive.")
    ap.add_argument("--repo", required=True, help="a clone of the archive with the pull request checked out")
    ap.add_argument("--base", required=True, help="the commit or branch the pull request is compared with")
    a = ap.parse_args()
    try:
        problems, rows = check(Path(a.repo), a.base)
    except Exception as e:  # anything unexpected in the submitted files is a failed check, never a pass
        problems, rows = [f"could not be checked ({type(e).__name__}: {e})"], []

    def clean(text):  # submitted text must not break out of its line or table cell
        return re.sub(r"[^\w .:,;()<>/=+-]", "?", str(text))[:300]

    lines = [f"## AIP check: {'FAILED' if problems else 'passed'}", ""]
    lines += [f"- `{clean(p)}`" for p in problems]
    if rows:
        cols = ["aip_id", "country", "minecraft_version", "qa_status", "chunks", "zip_bytes"]
        lines += ["", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(clean(r.get(c, "")) for c in cols) + " |" for r in rows]
    if not problems:
        lines += ["", "The packages are intact and well formed. This does not prove where the worlds came from: "
                      "look at the table before merging."]
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
