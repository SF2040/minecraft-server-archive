#!/usr/bin/env python3
"""
build_aip.py - OAIS "Ingest" step for the Minecraft Auto-Archiver.
Run it BY HAND after an archival session. It never touches the bot.

It reads three things the pipeline already produces:
  * the saves folder       (the SIP: one world per folder. capture.py names them <ip>_<port>_<date>T<time>,
                            the older bot <ip>_<port>)
  * Minecraft's logs       (latest.log + dated .log.gz)
  * archival_log.txt       (written by your Python script)
and turns every world into an Archival Information Package (AIP):

  <repo>/aips/<ip>_<port>_<timestamp>/
      content/<ip>_<port>.zip        Content Information  (the world)
      pdi/reference.json             PDI - Reference
      pdi/provenance.json            PDI - Provenance
      pdi/context.json               PDI - Context
      pdi/fixity.json                PDI - Fixity (SHA-256 of the zip and of every file inside)
      pdi/access_rights.json         PDI - Access Rights
      pdi/session_log_excerpt.txt    the Minecraft log lines for that server visit
      aip.json                       Packaging Information (every file above + its hash)
  <repo>/catalogue.csv               Descriptive Information (one row per AIP)
  <repo>/reports/ingest_<time>.json  receipt + QA results for this run

Only the Python standard library is used (Python 3.9+).
Every capture.py folder becomes its own AIP, also when a server was visited twice. For the older bot's
worlds, the most recent capture in the logs is used.
"""
import argparse
import csv
import gzip
import hashlib
import json
import re
import sys
import tempfile
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

VERSION = "v1.2"  # Auto-Archiver release, saved in every new AIP. Change it BEFORE tagging each release
SCHEMA = "autoarchiver-aip/1"      # worlds captured with WorldTools (minecraft_archiver4.py)
SCHEMA_WDL = "autoarchiver-aip/2"  # worlds captured with Archive World Downloader (capture.py)
GITHUB_LIMIT = 95 * 1024 * 1024  # GitHub rejects files over 100 MB

IP = r"(?:\d{1,3}\.){3}\d{1,3}|[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
NAME_RE = re.compile(rf"^(?P<ip>{IP})_(?P<port>\d{{1,5}})(?:-(?P<epoch>\d{{10,13}}))?$")
WDL_NAME_RE = re.compile(rf"^(?P<ip>{IP})_(?P<port>\d{{1,5}})_(?P<stamp>\d{{8}}T\d{{6}})$")
ARCH_TS = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] ?(.*)$")
MC_LINE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\] \[(.+?)/(INFO|WARN|ERROR|FATAL|DEBUG|TRACE)\]: (.*)$")
SAVED_RE = re.compile(r"\[WorldTools\] Saved (?P<what>.+?) in dimension (?P<dim>\S+) to saves directory (?P<name>\S+)")
ZIPPED_RE = re.compile(r"Finished zipping .+? with size (?P<src>[\d.]+ \w+) to (?P<zip>.+?\.zip) with size (?P<dst>[\d.]+ \w+)")
# Archive World Downloader's line for a finished save. Its "entity-chunks" are not a number of entities
WDL_SAVED_RE = re.compile(r"\bsaved (?P<chunks>\d+) chunks \(.*?(?P<failed>\d+) failed\)"
                          r"(?:, \d+ entity-chunks \((?P<entity_failed>\d+) failed)?.* to (?P<name>\S+)$")
GZ_LOG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d+\.log\.gz$")

# Files in a world that identify the person running the bot (a player UUID can be looked up to get the username)
PLAYER_FILES = re.compile(r"(^|/)((playerdata|players/data|stats|advancements)/.*|level\.dat_old|WorldTools/Player Entry List\.csv)$")
UUID_RE = re.compile(r"(?i)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# The player's UUID in level.dat (NBT). Minecraft 26.x calls it singleplayer_uuid
UUID_TAG = re.compile(rb"(\x0b\x00(?:\x04UUID|\x11singleplayer_uuid)\x00\x00\x00\x04)(.{16})", re.S)
CAPTURED_BY = re.compile(r"(\*\*(?:Captured By|Source World Name)\*\*: `)(?!null`|<redacted>`)[^`\n]*")
WDL_FILES = re.compile(r"(^|/)wdl/download\.(jsonl|md|pending)$")  # these name the archiver
DOWNLOADED_BY = re.compile(r"(?m)^(- \*\*Downloaded by\*\*:)(.*)$")  # in wdl/download.md
# Hashes, ids and file paths in the JSON files: redacting inside these would break the AIP
KEEP_FIELDS = {"sha256", "content_digest", "path", "aip_id", "content_file", "folder_name", "server_ip"}


# --------------------------------------------------------------------------- helpers
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def folder_patterns(folder):
    """Patterns for a custom Minecraft folder and the folders above it, which can contain a real name.
    They match both kinds of slash and URL-style names such as Jane%20Doe."""
    folder = PureWindowsPath(folder)
    for p in (folder, *folder.parents):
        if len(p.parts) < 2 or (len(p.parts) == 2 and p.parts[1].lower() == "users"):
            break
        parts = [f"(?:{re.escape(x)}|{re.escape(quote(x))})" for x in (p.parts[0].rstrip("\\/"), *p.parts[1:])]
        yield re.compile(r"[\\/]+".join(parts) + r"(?![\w-])", re.I)


def redact(text, extra):
    """Hide player UUIDs, the Windows account name in paths, and everything in extra.
    Folder patterns go first and names last: a replaced name inside a path would stop the path from matching."""
    for s in extra:
        if isinstance(s, re.Pattern):
            text = s.sub("<redacted>", text)
    text = re.sub(r"(?i)([A-Z]:[\\/]+Users[\\/]+)[^\\/:*?\"<>|'\r\n]+", r"\1<redacted>", text)
    text = UUID_RE.sub("<redacted>", text)
    for s in extra:
        if isinstance(s, str) and s:
            text = re.sub(re.escape(s), "<redacted>", text, flags=re.I)
    return text


def scrub(obj, extra):
    if isinstance(obj, str):
        return redact(obj, extra)
    if isinstance(obj, list):
        return [scrub(x, extra) for x in obj]
    if isinstance(obj, dict):
        return {k: v if k in KEEP_FIELDS else scrub(v, extra) for k, v in obj.items()}
    return obj


def write_json(path, obj, extra):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(scrub(obj, extra), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def epoch_to_utc(epoch):
    n = int(epoch)
    return datetime.fromtimestamp(n / 1000 if len(str(epoch)) >= 13 else n, timezone.utc)


# --------------------------------------------------------------------------- parse archival_log.txt
def parse_archival_log(path):
    blocks, cur = [], None
    for raw in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        m = ARCH_TS.match(raw)
        if not m:
            continue
        ts, msg = datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S"), m[2].strip()
        if msg.startswith("Processing:"):
            ip, _, port = msg.split(":", 1)[1].strip().rpartition(":")
            cur = {"ip": ip, "port": port, "started": ts, "lines": []}
            blocks.append(cur)
        elif cur is not None:
            cur["lines"].append((ts, msg))
    return blocks


def summarise_block(b):
    s = {"processing_started": b["started"].isoformat(sep=" "), "version": None, "country": None,
         "connected": False, "build_detected_line": None, "coordinates": None, "goto_command": None,
         "download_triggered": False, "python_log_download_timeout": False, "disconnected_at": None}
    for ts, msg in b["lines"]:
        if msg.startswith("Version:"):
            s["version"] = msg.split(":", 1)[1].strip()
        elif msg.startswith("Country:"):
            s["country"] = msg.split(":", 1)[1].strip()
        elif "Server connected successfully" in msg:
            s["connected"] = True
        elif msg.startswith("BUILD DETECTED:"):
            s["build_detected_line"] = msg.split(":", 1)[1].strip()
        elif msg.startswith("Extracted coordinates:"):
            m = re.search(r"X=(-?\d+), Y=(-?\d+), Z=(-?\d+)", msg)
            if m:
                s["coordinates"] = {"x": int(m[1]), "y": int(m[2]), "z": int(m[3])}
        elif msg.startswith("Sending goto command:"):
            s["goto_command"] = msg.split(":", 1)[1].strip()
        elif "Triggering world download" in msg:
            s["download_triggered"] = True
        elif "Download timeout" in msg:
            s["python_log_download_timeout"] = True
        elif msg.startswith("Disconnecting"):
            s["disconnected_at"] = ts.isoformat(sep=" ")
    return s


def from_capture_py(block):
    return any(msg.startswith("Result: ") or "/wdl start " in msg for _, msg in block["lines"])


def pick_wdl_block(blocks, name, ip, port, captured):
    """The visit in which capture.py downloaded this world."""
    for b in blocks:
        if any(msg == f"Triggering world download: /wdl start {name}" for _, msg in b["lines"]):
            return b, "matched_by_world_name"
    # The script may have been closed before it wrote that line. Then it was the last visit before the download
    last = max((b for b in blocks if b["started"] <= captured), key=lambda b: b["started"], default=None)
    if last and (last["ip"], last["port"]) == (ip, port):
        return last, "matched_by_date"
    return None, "no_entry_in_archival_log"


def pick_block(blocks, ip, port, cap_tod):
    # Only the time of day is compared, so a capture.py visit on another day could match by accident
    cands = [b for b in blocks if b["ip"] == ip and b["port"] == port and not from_capture_py(b)]
    if not cands:
        return None, "no_entry_in_archival_log"
    if cap_tod is None:
        return cands[-1], "matched_by_ip_port_only"
    best, best_d = None, None
    for b in cands:
        tod = b["started"].hour * 3600 + b["started"].minute * 60 + b["started"].second
        d = (cap_tod - tod) % 86400
        if best_d is None or d < best_d:
            best, best_d = b, d
    return (best, "matched_by_time") if best_d <= 1800 else (None, "time_mismatch")


# --------------------------------------------------------------------------- parse Minecraft logs
def load_minecraft_logs(logs_dir):
    d = Path(logs_dir)
    files = sorted(p for p in d.glob("*.log.gz") if GZ_LOG_RE.match(p.name))
    if (d / "latest.log").exists():
        files.append(d / "latest.log")
    entries = []
    for f in files:
        opener = gzip.open if f.suffix == ".gz" else open
        with opener(f, "rt", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                raw = raw.rstrip("\r\n")
                m = MC_LINE.match(raw)
                if m:
                    h, mi, s, thread, level, msg = m.groups()
                    entries.append({"file": f.name, "tod": int(h) * 3600 + int(mi) * 60 + int(s),
                                    "clock": f"{h}:{mi}:{s}", "level": level, "msg": msg,
                                    "raw": raw, "extra": []})
                elif entries:
                    entries[-1]["extra"].append(raw)
    return [f.name for f in files], entries


def read_environment(entries):
    env = {"minecraft": None, "fabric_loader": None, "mods": {}}
    for e in entries:
        m = re.match(r"Loading Minecraft (\S+) with Fabric Loader (\S+)", e["msg"])
        if m:
            env["minecraft"], env["fabric_loader"] = m.groups()
        if re.match(r"Loading \d+ mods:", e["msg"]):
            for x in e["extra"]:
                m = re.match(r"^\t- (\S+) (\S+)\s*$", x)
                if m:
                    env["mods"][m[1]] = m[2]
    return env


def parse_counts(text):
    pats = {"chunks": r"(\d+) chunks?", "entities": r"(\d+) entit(?:y|ies)",
            "players": r"(\d+) players?", "containers": r"(\d+) containers?"}
    return {k: (int(m[1]) if (m := re.search(p, text)) else 0) for k, p in pats.items()}


def analyse_capture(entries, name, ip, port):
    """Everything Minecraft's log says about the capture of one world."""
    starts = [i for i, e in enumerate(entries) if f"[WorldTools] Started capturing {name}" in e["msg"]]
    saved = [(i, SAVED_RE.search(e["msg"])) for i, e in enumerate(entries) if "[WorldTools] Saved" in e["msg"]]
    saved = [(i, m) for i, m in saved if m and m["name"] == name]
    if not starts and not saved:
        return None
    start = starts[-1] if starts else saved[-1][0]
    saved = [(i, m) for i, m in saved if i >= start] if starts else saved

    seg_start = start
    for j in range(start, max(-1, start - 3000), -1):
        if entries[j]["msg"].startswith(f"Connecting to {ip}, {port}"):
            seg_start = j
            break
    seg_end = len(entries)
    for j in range(start + 1, len(entries)):
        if entries[j]["msg"].startswith(("Connecting to ", "Starting integrated minecraft server")) or (entries[j]["tod"] - entries[start]["tod"]) % 86400 > 900:
            seg_end = j
            break
    seg = entries[seg_start:seg_end]
    after = entries[start:seg_end]

    zipped = next((m for m in (ZIPPED_RE.search(e["msg"]) for e in after) if m), None)

    return {
        "started_tod": entries[start]["tod"], "started_clock": entries[start]["clock"],
        "saved": [{"dimension": m["dim"], "summary": m["what"], **parse_counts(m["what"])} for _, m in saved],
        "capture_metadata_saved": any("Saved capture metadata" in e["msg"] for e in after),
        "worldtools_zip": ({"size_before": zipped["src"], "size_after": zipped["dst"],
                            "file": re.split(r"[\\/]", zipped["zip"])[-1]} if zipped else None),
        "errors": log_errors(after),
        "storage_error": any("Unhandled storage flow error" in e["msg"] for e in after),
        "meteor_lines": meteor_lines(seg), "excerpt": log_excerpt(seg),
    }


def analyse_wdl_capture(entries, name):
    """The same for a world from capture.py. Its name is unique, so its lines can only be about this capture.
    Chat lines are skipped: they could be a player's text."""
    def find(test, begin=0):
        return next((i for i in range(begin, len(entries)) if "[CHAT]" not in entries[i]["msg"]
                     and test(entries[i]["msg"])), None)

    start = find(lambda msg: msg.endswith(f"Downloading {name}."))
    done = find(lambda msg: (m := WDL_SAVED_RE.search(msg)) and m["name"] == name)
    if start is None and done is None:
        return None
    m = WDL_SAVED_RE.search(entries[done]["msg"]) if done is not None else None
    if start is None:
        start = done
    save_failed = False
    if not m:
        failed = find(lambda msg: msg.endswith("save failed"), start)
        other = find(lambda msg: re.search(r"\bDownloading \S+\.$", msg), start + 1)
        if failed is not None and (other is None or failed < other):
            done, save_failed = failed, True

    seg_start = start
    for j in range(start, -1, -1):
        if entries[j]["msg"].startswith("Connecting to "):  # 127.0.0.1, 25568: ViaProxy's address
            seg_start = j
            break
        if entries[j]["msg"].startswith("Loading Minecraft "):
            break
    # After a kick, Minecraft may rejoin before the mod has saved, so only look for the end after the save
    last, wait = (start, 900) if done is None else (done, 60)
    seg_end = last + 1
    while (seg_end < len(entries) and (entries[seg_end]["tod"] - entries[last]["tod"]) % 86400 <= wait
           and not entries[seg_end]["msg"].startswith(("Connecting to ", "Loading Minecraft ",
                                                         "Starting integrated minecraft server"))):
        seg_end += 1
    seg = entries[seg_start:seg_end]

    return {
        "started_tod": entries[start]["tod"], "started_clock": entries[start]["clock"],
        "saved": [{"summary": m[0], "chunks_written": int(m["chunks"]), "chunks_failed": int(m["failed"]),
                   "entity_chunks_failed": int(m["entity_failed"] or 0)}] if m else [],
        "save_failed": save_failed, "errors": log_errors(entries[start:seg_end]),
        "meteor_lines": meteor_lines(seg), "excerpt": log_excerpt(seg),
    }


def log_errors(entries):
    return [e["msg"] + (" | " + e["extra"][0].strip() if e["extra"] else "")
            for e in entries if e["level"] in ("ERROR", "FATAL")]


def meteor_lines(entries):
    return [f"[{e['clock']}] {m[1]}" for e in entries if (m := re.search(r"\[Meteor\] (.*)", e["msg"]))]


def log_excerpt(entries):
    lines = []
    for e in entries:
        lines.append(e["raw"])
        lines.extend(e["extra"][:8])
        if len(e["extra"]) > 8:
            lines.append(f"\t... ({len(e['extra']) - 8} more lines)")
    return lines


# --------------------------------------------------------------------------- worlds
def discover_worlds(saves):
    worlds, skipped = {}, []
    for p in sorted(Path(saves).iterdir()):
        stem = p.name[:-4] if (p.is_file() and p.suffix.lower() == ".zip") else p.name
        if p.is_dir() and (m := WDL_NAME_RE.match(p.name)):
            try:
                captured = datetime.strptime(m["stamp"], "%Y%m%dT%H%M%S")
            except ValueError:
                skipped.append(p.name)
                continue
            worlds[p.name] = {"name": p.name, "ip": m["ip"], "port": m["port"], "folder": p, "zips": [],
                              "captured": captured}
            continue
        m = NAME_RE.match(stem)
        if not m:
            skipped.append(p.name)
            continue
        key = f"{m['ip']}_{m['port']}"
        w = worlds.setdefault(key, {"name": key, "ip": m["ip"], "port": m["port"], "folder": None, "zips": [],
                                    "captured": None})
        if p.is_dir():
            w["folder"] = p
        elif p.is_file() and p.suffix.lower() == ".zip":
            w["zips"].append((m["epoch"] or "0", p))
    return worlds, skipped


def make_zip(folder, dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(folder).as_posix())


def region_chunks(data):
    """The unpacked chunks of a .mca region file."""
    for k in range(0, min(4096, len(data)), 4):
        off = int.from_bytes(data[k:k + 3], "big") * 4096
        if off and off + 5 <= len(data):
            chunk = data[off + 5:off + 4 + int.from_bytes(data[off:off + 4], "big")]
            try:
                yield zlib.decompress(chunk, 47)  # 47 = accept zlib or gzip
            except zlib.error:
                yield chunk


def unpack_dat(data):
    """The data inside a gzip or zlib compressed file (unchanged if it is neither)."""
    try:
        return zlib.decompress(data, 47)
    except zlib.error:
        return data


def name_pattern(name):
    """Finds a Minecraft username in world data in any upper/lower case, but not inside a longer word.
    A colour code or the length byte that NBT stores before each text may touch the name."""
    return re.compile(rb"(?i)(?:(?<![a-z0-9_])|(?<=\xc2\xa7[0-9a-fk-or])|(?<=\x00[0-9a-z_]))(?<!minecraft:)"
                      + re.escape(name.encode()) + rb"(?![a-z0-9_])")


def json_lines(text):
    """The records in one of Archive World Downloader's files. A half-written line is left out."""
    records = []
    for line in text.split("\n"):  # not splitlines(): a server's text may hold other line breaks
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def wdl_records(folder):
    """What the mod wrote about the downloads in this world, and about one that was cut off (download.pending)."""
    records = []
    for file in ("download.pending", "download.jsonl"):
        path = folder / "wdl" / file
        if path.exists():
            records += json_lines(path.read_text(encoding="utf-8", errors="replace"))
    return records


def download_record(records, name):
    """The mod's own numbers for this capture, for provenance.json. None if the download never finished."""
    r = next((r for r in reversed(records) if r.get("downloadName") == name and "finishedAt" in r), None)
    if r is None:
        return None
    return {"mod_version": r.get("modVersion"), "minecraft": r.get("minecraftVersion"),
            "started_utc": r.get("startedAt"), "finished_utc": r.get("finishedAt"), "status": r.get("status"),
            **{k: r[k] if isinstance(r.get(k), int) else 0 for k in ("chunks", "entities", "containers")},
            "lost": {k[2:]: v for k, v in r.items() if k.startswith("l.")}}


def wdl_file_problem(path, text):
    """Says why wdl/download.jsonl or wdl/download.md may still name the archiver, or None. upload_aip.py uses it too."""
    if path.endswith("download.pending"):
        return "is a leftover that names the archiver"
    if path.endswith("download.md"):
        found = [m[2].strip() for m in DOWNLOADED_BY.finditer(text)]
    else:
        records = json_lines(text)
        if len(records) != len([line for line in text.split("\n") if line.strip()]):
            return "has a line that cannot be read"
        found = [r.get(k) for r in records for k in ("downloaderName", "downloaderUuid")]
    return None if found and set(found) == {"<redacted>"} else "has a username or player ID that is not hidden"


def clean_wdl_file(path, text, patterns, extra):
    """Hide who made the download in wdl/download.jsonl or wdl/download.md."""
    folders = [x for x in extra if isinstance(x, re.Pattern)]

    def hide(value):
        value = redact(value, folders).encode("utf-8", "replace")  # half an emoji cannot be encoded
        for p in patterns:
            value = p.sub(b"<redacted>", value)
        return value.decode("utf-8", "replace")

    if path.endswith("download.md"):
        return hide(DOWNLOADED_BY.sub(r"\1 <redacted>", text))
    lines = []
    for r in json_lines(text):
        # "id" looks like a player ID, but it is the number of the download
        r = {k: hide(v) if isinstance(v, str) and k not in ("id", "downloadName") else v for k, v in r.items()}
        for k in ("downloaderName", "downloaderUuid"):
            if k in r:
                r[k] = "<redacted>"
        lines.append(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    return "".join(lines)


def clean_world(src, dest, names, extra=(), wdl_ids=None):
    """Copy a world zip without player files, the archiver's own player UUID and their Minecraft username.
    Returns (essential files that still contain them, the archiver's UUIDs). The world must not be stored if
    there are any such files.
    wdl_ids is for worlds from Archive World Downloader: the player IDs in its files (None for other worlds)."""
    blocked = []
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        # The archiver's own UUID is the player in level.dat. Other captured players have player files too
        in_files = {m[0].lower().replace("-", "") for n in zin.namelist()
                    if PLAYER_FILES.search(n) and (m := UUID_RE.search(n))}
        in_level = {m[2].hex() for n in zin.namelist() if n.endswith("level.dat")
                    for m in UUID_TAG.finditer(unpack_dat(zin.read(n)))} - {"0" * 32}
        own = (in_level & in_files) or in_level or in_files
        if wdl_ids is not None:
            # This mod only writes the archiver's own player files, but the ID that the server gave the player
            # may differ from their singleplayer ID. Both must go
            known = in_files | wdl_ids
            own = known if in_level & known else known | in_level
        ids = [f(u) for u in own for f in (bytes.fromhex, str.encode, lambda u: dashed(u).encode())]
        patterns = [name_pattern(n) for n in names]

        def private(data, whole_words):
            return any(x in data for x in ids) or (any(p.search(data) for p in patterns) if whole_words
                                                   else any(n.lower().encode() in data.lower() for n in names))

        for info in zin.infolist():
            if info.is_dir() or PLAYER_FILES.search(info.filename):
                continue
            data = zin.read(info)
            wdl_file = WDL_FILES.search(info.filename)
            essential = info.filename.endswith((".mca", ".mcc", "level.dat", "Capture Metadata.md"))
            if info.filename.endswith("level.dat"):
                plain = UUID_TAG.sub(lambda m: m[1] + bytes(16), unpack_dat(data))
                data, parts = gzip.compress(plain, mtime=0), [plain]
            elif info.filename.endswith("Capture Metadata.md"):
                data = CAPTURED_BY.sub(r"\1<redacted>", data.decode("utf-8", "replace")).encode()
                parts = [data]
            elif info.filename.endswith(".mca"):
                parts = region_chunks(data)
            elif wdl_file:
                text = clean_wdl_file(info.filename, data.decode("utf-8", "replace"), patterns, extra)
                if wdl_file_problem(info.filename, text):
                    continue
                data = text.encode("utf-8", "replace")
                parts = [data.replace(b"\\", b"")]  # the mod writes a name like A_B as A\_B
            else:
                parts = [unpack_dat(data)]
            if any(private(p, essential or wdl_file or info.filename.endswith(".dat")) for p in parts):
                if essential:
                    blocked.append(info.filename)
                continue  # anything else (e.g. a scoreboard naming the player) is left out
            if not essential and private(info.filename.encode(), True):
                continue
            zout.writestr(zipfile.ZipInfo(info.filename, info.date_time), data, zipfile.ZIP_DEFLATED, 9)
    return blocked, own


def dashed(uuid):
    return "-".join((uuid[:8], uuid[8:12], uuid[12:16], uuid[16:20], uuid[20:]))


def inventory_zip(path):
    inv = []
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        for info in z.infolist():
            if info.is_dir():
                continue
            h = hashlib.sha256()
            with z.open(info) as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            inv.append({"path": info.filename, "size": info.file_size, "sha256": h.hexdigest()})
    inv.sort(key=lambda x: x["path"])
    digest = hashlib.sha256("\n".join(f"{i['path']}\t{i['sha256']}" for i in inv).encode()).hexdigest()
    return bad, inv, digest


def run_qa(inv, zip_bad, zip_size, cap, schema=SCHEMA, record=None):
    """record is what Archive World Downloader wrote about the download itself (format 2 only)."""
    names = {i["path"]: i["size"] for i in inv}

    def has(suffix):
        return any(n == suffix or n.endswith("/" + suffix) for n in names)

    region = any(re.search(r"(^|/)region/r\..+\.mca$", n) and s > 0 for n, s in names.items())
    confirmed = None if cap is None else bool(cap["saved"])
    checks = [
        {"check": "zip_integrity", "ok": zip_bad is None, "detail": zip_bad or "all members readable"},
        {"check": "level_dat_present", "ok": has("level.dat"), "detail": ""},
        {"check": "region_data_present", "ok": region, "detail": ""},
        {"check": "under_github_file_limit", "ok": zip_size <= GITHUB_LIMIT, "detail": f"{zip_size} bytes"},
    ]
    if schema == SCHEMA_WDL:
        lost = sum(s["chunks_failed"] + s["entity_chunks_failed"] for s in cap["saved"]) if cap else 0
        checks += [
            {"check": "capture_metadata_present", "ok": has("wdl/download.jsonl"), "detail": ""},
            {"check": "download_reported_saved", "ok": confirmed,
             "detail": "no Minecraft log evidence found" if confirmed is None else ""},
            {"check": "no_failed_chunks_in_log", "ok": lost == 0 if confirmed else None,
             "detail": f"{lost} failed" if lost else ""},
            {"check": "mod_reported_no_losses",
             "ok": None if record is None else record["status"] == "complete" and not any(record["lost"].values()),
             "detail": losses(record) if record else ""},
        ]
        good = None if cap is None else bool(confirmed and lost == 0)
        if not checks[4]["ok"] or checks[-1]["ok"] is False:  # no metadata file, or the mod itself lost something
            good = False
        return qa_status(checks, good), checks, confirmed
    checks += [
        {"check": "capture_metadata_present", "ok": has("WorldTools/Capture Metadata.md"), "detail": ""},
        {"check": "worldtools_reported_saved", "ok": confirmed,
         "detail": "no Minecraft log evidence found" if confirmed is None else ""},
        {"check": "no_storage_errors_in_log", "ok": (None if cap is None else not cap["storage_error"]),
         "detail": "; ".join(cap["errors"][:2]) if cap and cap["errors"] else ""},
    ]
    by = {c["check"]: c["ok"] for c in checks}
    good = by["worldtools_reported_saved"]
    if good is False or by["no_storage_errors_in_log"] is False or not by["capture_metadata_present"]:
        good = False
    return qa_status(checks, good), checks, confirmed


def losses(record):
    return ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in record["lost"].items())


def qa_status(checks, good):
    """good: True or False = what the capture's evidence says, None = there is no evidence."""
    if not all(c["ok"] for c in checks[:4]):  # damaged, no level.dat, no region data, or too large
        return "rejected"
    return {True: "complete", False: "incomplete", None: "unverified"}[good]


# --------------------------------------------------------------------------- repo-level documents
README = """# Minecraft Auto-Archiver - archive repository

Archive of Minecraft Java Edition worlds captured from public servers by the Auto-Archiver
and organised after the OAIS reference model (ISO 14721:2025 / CCSDS 650.0-M-3).
This is a personal prototype; it follows OAIS as a framework, not as a certification.

## Designated Community
People who study or preserve Minecraft servers and player-built structures (archivists,
researchers, historians) and can open a Java Edition world.

## Virtual Submission Agreement
Accepted: world captures made through the Auto-Archiver, together with Minecraft's log and the
archiver's `archival_log.txt`. They come from Archive World Downloader (folder named
`<ip>_<port>_<date>T<time>`, AIP format 2) or, with older versions, from WorldTools (folder or zip named
`<ip>_<port>`, AIP format 1). The format is in `aip.json` under `schema`.
Each submission (SIP) is checked at ingest and gets a status in `catalogue.csv`:

| qa_status  | meaning |
|------------|---------|
| complete   | the capture mod reported the save, its metadata file is present, and nothing was reported as lost |
| incomplete | stored, but the save failed, was not confirmed or lost something (see `qa_checks` in `aip.json`) - use with care |
| unverified | files look fine but no Minecraft log evidence was available |
| rejected   | not stored (empty, corrupt, no level.dat / region data, or too large) |

## Layout
    aips/<ip>_<port>_<timestamp>/   one Archival Information Package per capture
        content/                    the world (zip)
        pdi/                        preservation description information (reference, provenance,
                                    context, fixity, access rights, log excerpt)
        aip.json                    packaging information: every file and its SHA-256
    catalogue.csv                   descriptive information: one row per AIP
    reports/                        ingest receipts and storage confirmations
    docs/representation_information.md   how to open the worlds

In `catalogue.csv`, `worldtools_saved` says whether the capture mod reported the save, for both mods.
Archive World Downloader does not count players, so `players` is 0 for its worlds.

Times without a time zone come from the archiving PC's local clock.

## Checking integrity
    python upload_aip.py --repo . --verify-only

## Access rights - read before sharing
Worlds were captured from public servers by joining as an ordinary client. The server owners and
players were not asked for permission and rights are unknown, so nothing here is cleared for reuse.
The archiver's own player files, player ID and Minecraft username are removed from new AIPs, but
worlds and log excerpts may still name other players.
"""

REPRESENTATION = """# Representation Information - Minecraft Java Edition world captures

Format: Minecraft Java Edition world folder, stored zipped. Captured on the client with a
Fabric mod: Archive World Downloader (AIP format 2) or WorldTools (AIP format 1). It contains **only what the client was sent** (chunks near where the bot travelled),
not the server's full world.

| Path in the zip | Format |
|---|---|
| `level.dat` | gzip-compressed NBT: world settings and version |
| `region/r.X.Z.mca`, `entities/r.X.Z.mca` | Anvil region files (blocks / entities), one file per 32x32 chunks |
| `playerdata/<uuid>.dat` | gzip-compressed NBT, one per player captured (only in AIPs from before v1.2) |
| `stats/<uuid>.json` | JSON player statistics (only in AIPs from before v1.2) |
| `data/` | NBT data files (maps, etc.) |
| `session.lock` | lock file written by Minecraft, no archival value |
| `WorldTools/Capture Metadata.md` | WorldTools' own description of the capture (format 1) |
| `wdl/download.jsonl`, `wdl/download.md` | Archive World Downloader's own record of the capture, for programs and for people (format 2) |

From Minecraft 26.1, worlds keep the region files under `dimensions/minecraft/<dimension>/`.

How to open: unzip into `.minecraft/saves/` and load with Minecraft Java Edition (the version in
`pdi/provenance.json`, or newer - Minecraft upgrades old worlds). To inspect without playing use an
NBT/Anvil tool such as NBTExplorer or Amulet Map Editor.

Software that produced the capture (exact versions are recorded per AIP in `pdi/provenance.json`):
Minecraft Java, Fabric Loader, Meteor Client (build detection), Baritone (pathing), and
Archive World Downloader with ViaProxy (format 2) or WorldTools with ViaFabricPlus (format 1) for the capture
and version compatibility. In format 2, the mod's files and the log name the server as `127.0.0.1:25568`,
because Minecraft joins through ViaProxy on the same PC. The real address is in `pdi/reference.json`.
"""

ACCESS_RIGHTS = {
    "repository_visibility": "set by the repository owner; the main project archive is public",
    "source": "public Minecraft server joined as an ordinary client; no permission requested from owner or players",
    "licence": "none granted; rights stay with the server owners and players",
    "redistribution": "not cleared - rights have not been reviewed",
    "personal_data": "the archiver's own player files, player UUID and Minecraft username are removed; "
                     "the world and log excerpt may still name other players",
}


def ensure_repo_docs(repo):
    for rel, text in (("README.md", README), ("docs/representation_information.md", REPRESENTATION),
                      (".gitignore", "__pycache__/\n*.tmp\n.DS_Store\nThumbs.db\n"),
                      (".gitattributes", "aips/** text=auto eol=crlf\n")):
        p = repo / rel
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")


CATALOGUE_FIELDS = ["aip_id", "server_ip", "server_port", "country", "minecraft_version", "captured_local",
                    "qa_status", "worldtools_saved", "chunks", "entities", "players", "containers",
                    "trigger", "coordinates", "zip_bytes", "files", "sha256", "content_digest", "ingested_utc"]


def read_catalogue(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def catalogue_row(pdi, manifest):
    """The catalogue.csv row of an AIP, taken only from its own files (so check_pr.py can compare the two)."""
    ref, prov, context, fixity = pdi["reference"], pdi["provenance"], pdi["context"], pdi["fixity"]
    saved = prov["capture"]["saved"] if prov["capture"] else []
    if manifest["schema"] == SCHEMA_WDL:
        counts = prov["download_record"] or {"chunks": sum(s["chunks_written"] for s in saved)}
        counts = {k: counts.get(k, 0) for k in ("chunks", "entities", "players", "containers")}
    else:
        counts = {k: sum(s[k] for s in saved) for k in ("chunks", "entities", "players", "containers")}
    c = context["coordinates"]
    row = {"aip_id": manifest["aip_id"], "server_ip": ref["server_ip"], "server_port": ref["server_port"],
           "country": context["country"] or "",
           "minecraft_version": context["minecraft_version_reported"] or prov["tools"]["minecraft"] or "",
           "captured_local": ref["captured_local"] or "", "qa_status": manifest["qa_status"],
           "worldtools_saved": str(bool(saved)).lower() if prov["capture"] else "",
           **counts,
           "trigger": "meteor_build" if context["trigger_line"] else "none_recorded",
           "coordinates": f"{c['x']} {c['y']} {c['z']}" if c else "",
           "zip_bytes": fixity["size_bytes"], "files": fixity["file_count"], "sha256": fixity["sha256"],
           "content_digest": fixity["content_digest"], "ingested_utc": manifest["created_utc"]}
    return {k: str(v) for k, v in row.items()}


def append_catalogue(path, row):
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CATALOGUE_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Build OAIS AIPs from the archiver's worlds and logs.")
    ap.add_argument("--saves", required=True, help=r"...\.minecraft\saves")
    ap.add_argument("--logs", required=True, help=r"...\.minecraft\logs")
    ap.add_argument("--archival-log", required=True, help="archival_log.txt written by the Python script")
    ap.add_argument("--repo", required=True, help="your archive folder (a clone of the GitHub repo)")
    ap.add_argument("--only", action="append", default=[], help="only ingest this folder, e.g. 1.2.3.4_25565_20261229T181021. "
                    "With 1.2.3.4_25565: every visit to that server")
    ap.add_argument("--redact", action="append", default=[], help="extra text to hide in copied log lines (e.g. your Minecraft username)")
    ap.add_argument("--reject-incomplete", action="store_true", help="do not store worlds whose QA status is 'incomplete'")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
    a = ap.parse_args()

    repo, now = Path(a.repo), datetime.now(timezone.utc)
    blocks = parse_archival_log(a.archival_log)
    if not blocks:
        print(f"STOPPED: 0 server visits in {Path(a.archival_log).resolve()}\n"
              "This is a blank or wrong archival_log.txt, so country, capture time and coordinates would be lost.\n"
              "Set --archival-log to the archival_log.txt in the folder the bot was started from. Nothing was written.")
        return 1
    log_files, entries = load_minecraft_logs(a.logs)
    env = read_environment(entries)
    worlds, skipped = discover_worlds(a.saves)
    users = {m[1] for e in entries if (m := re.match(r"Setting user: (\S+)", e["msg"]))}
    for w in worlds.values():
        w["records"] = wdl_records(w["folder"]) if w["captured"] else []
        users |= {r["downloaderName"] for r in w["records"] if isinstance(r.get("downloaderName"), str)}
    users = sorted(users - {"", "<redacted>"})  # "<redacted>": a world that was copied back from an AIP
    a.redact += users
    a.redact = names = [x for x in a.redact if x]
    if users:
        print(f"hiding {len(users)} Minecraft username(s) found in the logs and worlds")
    elif not names:
        print("WARNING: your Minecraft username is not in these logs or worlds, so it cannot be hidden. "
              "Run again with --redact <your Minecraft username>.")
    a.redact = [*names, *folder_patterns(Path(a.saves).resolve().parent)]
    if a.only:
        worlds = {k: w for k, w in worlds.items() if k in a.only or f"{w['ip']}_{w['port']}" in a.only}
    print(f"archival_log: {len(blocks)} server visits | minecraft logs: {len(log_files)} file(s), {len(entries)} lines | worlds found: {len(worlds)}")

    catalogue_path = repo / "catalogue.csv"
    catalogue = read_catalogue(catalogue_path)
    known, known_ids = {r["content_digest"] for r in catalogue}, {r["aip_id"] for r in catalogue}
    report = {"run_utc": now.isoformat(), "saves": Path(a.saves).name, "log_files": log_files,
              "archival_log_visits": len(blocks), "skipped_not_server_worlds": len(skipped), "worlds": []}
    if not a.dry_run:
        ensure_repo_docs(repo)

    no_visit = []
    for name, w in sorted(worlds.items()):
        ip, port, captured = w["ip"], w["port"], w["captured"]  # captured is only known for capture.py's worlds
        schema = SCHEMA_WDL if captured else SCHEMA
        content_file = f"content/{ip}_{port}.zip"
        record = download_record(w["records"], name)
        wt_epoch = max(w["zips"])[0] if w["zips"] else None
        if wt_epoch == "0":
            wt_epoch = None
        item = {"world": name}
        report["worlds"].append(item)
        with tempfile.TemporaryDirectory() as tmp:
            # ---- Receive submission: get one zip to work with
            zip_tmp = Path(tmp) / f"{name}.zip"
            if w["folder"] is not None:
                make_zip(w["folder"], zip_tmp)
                source = f"folder {w['folder'].name}"
            elif w["zips"]:
                zip_tmp.write_bytes(max(w["zips"])[1].read_bytes())
                source = f"zip {max(w['zips'])[1].name}"
            else:
                item.update(outcome="skipped", reason="no folder or zip")
                continue
            try:
                zip_bad, inv, digest = inventory_zip(zip_tmp)
            except zipfile.BadZipFile as e:
                zip_bad, inv, digest = f"unreadable zip: {e}", [], ""

            # ---- Remove the archiver's own player data. Older AIPs were stored with it, so remember that digest too
            original_digest, blocked = digest, []
            if zip_bad is None:
                cleaned = Path(tmp) / f"{name}.clean.zip"
                wdl_ids = {r["downloaderUuid"].lower().replace("-", "") for r in w["records"]
                           if UUID_RE.fullmatch(str(r.get("downloaderUuid")))} if captured else None
                blocked, own_ids = clean_world(zip_tmp, cleaned, names, a.redact, wdl_ids)
                a.redact += sorted(own_ids)
                zip_tmp = cleaned
                zip_bad, inv, digest = inventory_zip(zip_tmp)
            zip_size = zip_tmp.stat().st_size

            # ---- Quality assurance
            if captured:
                cap = analyse_wdl_capture(entries, name)
                block, matched = pick_wdl_block(blocks, name, ip, port, captured)
            else:
                cap = analyse_capture(entries, name, ip, port) if entries else None
                block, matched = pick_block(blocks, ip, port, cap["started_tod"] if cap else None)
            status, checks, confirmed = run_qa(inv, zip_bad, zip_size, cap, schema, record)
            item.update(source=source, qa_status=status, checks=checks, archival_log_match=matched)

            if status == "rejected" or (status == "incomplete" and a.reject_incomplete):
                item["outcome"] = "not stored (" + status + ")"
                print(f"  {name:28} {status.upper():10} not stored")
                continue
            if not re.fullmatch(r"[\d.]+", ip) and any(n.lower() in ip.lower() for n in names):
                blocked.append("the server address")
            if blocked:
                item["outcome"] = "not stored (the archiver's Minecraft name or ID is inside the world data)"
                print(f"  {name:28} PRIVATE    not stored: your Minecraft name or ID is inside {blocked[0]}")
                continue
            if digest in known or original_digest in known:
                item["outcome"] = "duplicate of an existing AIP, skipped"
                print(f"  {name:28} duplicate - already archived")
                continue

            if captured and (repo / "aips" / name).exists():
                if name in known_ids:  # e.g. the world was opened in Minecraft since then
                    item["outcome"] = "an AIP with this name exists, skipped"
                    print(f"  {name:28} already archived (the world has changed since then)")
                else:  # an earlier build stopped halfway, e.g. because catalogue.csv was open in Excel
                    item["outcome"] = "an unfinished AIP with this name exists, skipped"
                    print(f"  {name:28} UNFINISHED not in catalogue.csv: delete the folder aips/{name}, then build again")
                continue

            # ---- Generate AIP
            py = summarise_block(block) if block else None
            cap_local = None
            if captured:
                cap_local = captured
            elif cap and block:
                cap_local = datetime.combine(block["started"].date(), datetime.min.time()) + timedelta(seconds=cap["started_tod"])
                if cap_local < block["started"] - timedelta(minutes=1):
                    cap_local += timedelta(days=1)
            elif block:
                cap_local = block["started"]
            cap_utc = epoch_to_utc(wt_epoch).isoformat() if wt_epoch else record["started_utc"] if record else None
            if captured:
                stamp, time_source = w["folder"].name.rpartition("_")[2], "folder_name"
            elif cap_local:
                stamp = cap_local.strftime("%Y%m%dT%H%M%S")
                time_source = "archival_log" + ("+minecraft_log" if cap else "")
            elif cap_utc:
                stamp, time_source = epoch_to_utc(wt_epoch).strftime("%Y%m%dT%H%M%SZ"), "worldtools_zip_name"
            else:
                mt = datetime.fromtimestamp((w["folder"] or max(w["zips"])[1]).stat().st_mtime)
                stamp, time_source = mt.strftime("%Y%m%dT%H%M%S"), "file_modified_time"
            aip_id = f"{ip}_{port}_{stamp}"
            base, suffix = aip_id, ord("b")
            while (repo / "aips" / aip_id).exists():
                aip_id = f"{base}-{chr(suffix)}"
                suffix += 1

            notes = []
            if block is None:
                notes.append(f"no usable archival_log.txt entry ({matched}); discovery details unavailable")
                no_visit.append((name, "its visit is more than 30 minutes from the capture" if matched == "time_mismatch"
                                 else "no visit to this server in the log"))
            if matched == "matched_by_ip_port_only":
                notes.append("archival_log entry matched on ip:port only (no Minecraft log timing)")
            if py and py["python_log_download_timeout"]:
                notes.append("archival_log.txt printed 'Download timeout'; that message is only the script's wait "
                             "limit - worldtools_saved below is the authoritative result")
            if cap is None:
                notes.append(f"no {'Archive World Downloader' if captured else 'WorldTools'} lines for this world in "
                             "the supplied Minecraft logs")
            if captured:
                notes.append("Minecraft joined through ViaProxy on the same PC, so the log and the mod's files name the "
                             "server as 127.0.0.1:25568; the real address is from the folder name and archival_log.txt")
            if record and record["lost"]:
                notes.append("Archive World Downloader could not save: " + losses(record))
            if cap and cap.get("storage_error"):
                notes.append("WorldTools logged 'Unhandled storage flow error' during this capture")

            tools = {"auto_archiver": VERSION, "minecraft": env["minecraft"], "fabric_loader": env["fabric_loader"],
                     "mods": env["mods"]}
            if captured:
                producer = "Auto-Archiver (capture.py driving Minecraft through ViaProxy)"
                tools["archive_world_downloader"] = record["mod_version"] if record else env["mods"].get("wdl")
                tools["minecraft"] = record and record["minecraft"] or env["minecraft"]
                capture = cap and {"download_saved": confirmed, "saved": cap["saved"],
                                   "save_failed": cap["save_failed"], "errors": cap["errors"]}
            else:
                producer = "Auto-Archiver (Python/PyAutoGUI bot driving Minecraft)"
                capture = cap and {"worldtools_saved": confirmed, "saved": cap["saved"],
                                   "capture_metadata_saved": cap["capture_metadata_saved"],
                                   "worldtools_zip": cap["worldtools_zip"], "errors": cap["errors"],
                                   "storage_error": cap["storage_error"]}

            pdi = {
                "reference": {"aip_id": aip_id, "server_ip": ip, "server_port": int(port), "folder_name": name,
                              "captured_local": cap_local.isoformat() if cap_local else None,
                              "captured_utc": cap_utc,
                              "time_source": time_source},
                "provenance": {
                    "producer": producer, "tools": tools, "discovery_and_visit": py, "capture": capture,
                    **({"download_record": record} if captured else {}),
                    "custody": [
                        {"event": "captured", "by": "Auto-Archiver", "when_local": cap_local.isoformat() if cap_local else None},
                        {"event": "ingested_into_aip", "by": "build_aip.py", "when_utc": now.isoformat(), "source": source}],
                    "notes": notes},
                "context": {
                    "why_captured": ("Meteor reported a possible player build" if py and py["build_detected_line"]
                                     else "no build trigger recorded"),
                    "trigger_line": py["build_detected_line"] if py else None,
                    "coordinates": py["coordinates"] if py else None,
                    "meteor_messages_during_visit": cap["meteor_lines"][:100] if cap else [],
                    "country": py["country"] if py else None,
                    "minecraft_version_reported": py["version"] if py else None},
                "fixity": {"algorithm": "sha256", "content_file": content_file,
                           "sha256": sha256_file(zip_tmp), "size_bytes": zip_size, "file_count": len(inv),
                           "content_digest": digest, "inventory": inv},
                "access_rights": {**ACCESS_RIGHTS, "archiver_player_data_removed": True,
                                  "archiver_username_hidden": bool(names)},
            }
            item.update(outcome=f"ingested as {aip_id}", aip_id=aip_id, notes=notes)
            print(f"  {name:28} {status.upper():10} -> {aip_id}")
            if a.dry_run:
                continue

            final = repo / "aips" / aip_id
            build = repo / "aips" / (aip_id + ".tmp")
            build.mkdir(parents=True, exist_ok=True)
            (build / "content").mkdir(exist_ok=True)
            (build / content_file).write_bytes(zip_tmp.read_bytes())
            pdi = scrub(pdi, a.redact)
            for k, v in pdi.items():
                write_json(build / "pdi" / f"{k}.json", v, a.redact)
            excerpt = "\n".join(cap["excerpt"]) if cap else "(no Minecraft log lines found for this world)"
            (build / "pdi" / "session_log_excerpt.txt").write_text(redact(excerpt, a.redact) + "\n", encoding="utf-8")
            files = [{"path": p.relative_to(build).as_posix(), "size": p.stat().st_size, "sha256": sha256_file(p)}
                     for p in sorted(build.rglob("*")) if p.is_file()]
            manifest = {
                "schema": schema, "aip_id": aip_id, "created_utc": now.isoformat(), "qa_status": status,
                "qa_checks": checks, "representation_information": "../../docs/representation_information.md",
                "files": files}
            write_json(build / "aip.json", manifest, a.redact)
            build.rename(final)

            append_catalogue(catalogue_path, catalogue_row(pdi, manifest))
            known.add(digest)

    counts = {}
    for it in report["worlds"]:
        counts[it.get("qa_status", "n/a")] = counts.get(it.get("qa_status", "n/a"), 0) + 1
    report["summary"] = counts
    if not a.dry_run and report["worlds"]:
        write_json(repo / "reports" / f"ingest_{now.strftime('%Y%m%dT%H%M%SZ')}.json", report, a.redact)
    print("done." + ("  (dry run - nothing written)" if a.dry_run else f"  Archive folder: {repo}"))
    if no_visit:
        print(f"WARNING: {len(no_visit)} world(s) have no matching visit in {Path(a.archival_log).resolve()}:")
        for name, reason in no_visit:
            print(f"  - {name}: {reason}")
        print("Their country, coordinates and trigger are blank, and they cannot be sent with --submit-pr.\n"
              "If this is the wrong archival_log.txt, " + ("use the right one for the real build." if a.dry_run else
              "delete their AIP folders and catalogue.csv rows, then build again with the right one."))
    if skipped:
        print(f"  ignored (not named like the archiver's worlds): {', '.join(skipped)}")


if __name__ == "__main__":
    sys.exit(main())
