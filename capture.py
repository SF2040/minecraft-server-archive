"""Visit each Minecraft server in a list through ViaProxy, one after another.

Python standard library only. Close the ViaProxy window first, then run:

    python capture.py
    python capture.py --viaproxy "C:\\path\\to\\ViaProxy folder" --servers servers.json
    python capture.py --url "https://api.cornbread2100.com/v1/servers?limit=..."

Join 127.0.0.1:25568 in Minecraft once. After that, Meteor's auto-reconnect joins
every next server. Don't run minecraft_archiver4.py at the same time.
"""
import argparse
import json
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path


JOIN_ADDRESS = "127.0.0.1:25568"
VISITED_FILE = Path("visited.txt")  # delete this file to start the list again
TRY_AGAIN = ("no_join", "offline", "refused")  # the cause may be this PC or temporary, so the next run retries these
COLOUR = re.compile(r"\x1b\[[0-9;]*m")


def after_join(address):
    """Runs once, when the player has joined. The /wdl start step goes here (issue #41)."""


def before_stop(address):
    """Runs before ViaProxy stops, if the player had joined. The /wdl stop step goes here (issue #41)."""


def classify(line):
    """Say what one ViaProxy message means for this visit, or None."""
    if "[SERVER DISCONNECT]" in line:
        return "whitelisted" if re.search("white-?list", line, re.IGNORECASE) else "refused"
    if "[PROXY KICK]" in line:  # ViaProxy itself ended the join
        return "offline" if re.search("Connect failed|Protocol detection failed", line) else "refused"
    if "[SESSION]" in line and "Switching to PLAY state" in line:
        return "joined"
    return None


def watch_proxy(proxy, events):
    """Show ViaProxy's messages without colour codes, and report the ones that matter."""
    for line in proxy.stdout:
        line = COLOUR.sub("", line).rstrip()
        if line:
            print(line, flush=True)
        kind = classify(line)
        if kind:
            events.put((kind, proxy))


def watch_keyboard(events):
    for _ in sys.stdin:
        events.put(("enter", None))


def visit(proxy, events, address, seconds, join_timeout):
    """Follow one server until it is time to move on, and return the result.

    join_timeout None means: wait as long as it takes for the player to join.
    """
    result = "no_join"
    end = time.monotonic() + join_timeout if join_timeout else None
    while end is None or time.monotonic() < end:
        try:
            kind, source = events.get(timeout=0.5)  # short, so Ctrl+C still works
        except queue.Empty:
            if proxy.poll() is not None:
                sys.exit("ViaProxy closed by itself. Its last messages above may say why.")
            continue
        if kind == "enter":
            break
        if source is not proxy:  # a late message from the previous server
            continue
        if kind == "joined":
            if result != "joined":  # a rejoin does not restart the time limit
                result = "joined"
                end = time.monotonic() + seconds
                after_join(address)
        elif result != "joined":
            return kind
        elif kind == "whitelisted":  # let in, then thrown out: rejoining won't help
            break
    if result == "joined":
        before_stop(address)
    return result


def parse_list(text):
    """Return ["ip:port", ...] from an API response, without repeats."""
    # The repo's servers.json starts with # note lines, which are not JSON.
    text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    data = json.loads(text)
    if isinstance(data, dict):
        data = data["data"]
    found = []
    for server in data:
        ip = server["ip"]
        if isinstance(ip, int):  # the API stores addresses as one number
            ip = ".".join(str(ip >> shift & 255) for shift in (24, 16, 8, 0))
        address = f"{ip}:{server.get('port', 25565)}"
        if address not in found:
            found.append(address)
    return found


def read_visited():
    """Addresses that are finished, so the next run skips them."""
    if not VISITED_FILE.exists():
        return set()
    lines = [l.split() for l in VISITED_FILE.read_text(encoding="utf-8").splitlines()]
    return {l[0] for l in lines if l and l[-1] not in TRY_AGAIN}


def check_bind_address(config):
    """Stop unless only this PC can join through ViaProxy (its default lets the whole network in)."""
    found = re.search(r"(?m)^[ \t]*bind-address:[ \t]*['\"]?([^\s'\"]+)", config.read_text(encoding="utf-8"))
    if not found or found[1] != JOIN_ADDRESS:
        sys.exit(f"Set this in {config}, then run again:\n    bind-address: {JOIN_ADDRESS}")


def check_port_free():
    """Stop if something, such as the ViaProxy window, already answers on the join address."""
    host, port = JOIN_ADDRESS.split(":")
    try:
        socket.create_connection((host, int(port)), timeout=1).close()
    except OSError:  # nothing answers: free
        return
    sys.exit(f"{JOIN_ADDRESS} is already in use. Close the ViaProxy window, or any ViaProxy still running, then run again.")


def set_address(config, address):
    """Change only backend -> address in viaproxy.yml."""
    text = config.read_text(encoding="utf-8")
    new, count = re.subn(r"(?m)(^backend:[^\n]*\n(?:(?:[ \t][^\n]*)?\n)*?[ \t]+address:)[^\n]*",
                         lambda m: f"{m[1]} {address}", text, count=1)
    if count != 1:
        sys.exit(f"Could not find backend -> address in {config}")
    config.write_text(new, encoding="utf-8")


def stop(proxy):
    """Ask ViaProxy to stop, and force it if it does not."""
    try:
        if proxy.poll() is None:
            proxy.stdin.write("stop\n")
            proxy.stdin.flush()
            proxy.wait(10)
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:  # also when Ctrl+C arrives during the wait
        if proxy.poll() is None:
            proxy.kill()
            proxy.wait()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--viaproxy", type=Path, default=Path("../ViaProxy"),
                    help="folder holding the ViaProxy jar and viaproxy.yml (default: ../ViaProxy)")
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--servers", type=Path, default=Path("servers.json"), help="saved API response (default: servers.json)")
    source.add_argument("--url", help="API address to download the list from")
    ap.add_argument("--seconds", type=int, default=180, help="time on each server, counted from joining (default: 180)")
    ap.add_argument("--join-timeout", type=int, default=60, help="seconds to wait for a join (default: 60)")
    ap.add_argument("--pause", type=int, default=15, help="seconds after a joined server, so the world can finish saving")
    ap.add_argument("--java", default="java")
    args = ap.parse_args()

    folder = args.viaproxy.resolve()
    config = folder / "viaproxy.yml"
    jars = sorted(folder.glob("ViaProxy*.jar"))
    if not jars or not config.exists():
        sys.exit(f"Need a ViaProxy jar and viaproxy.yml in {folder}\nUse --viaproxy to give another folder.")
    check_bind_address(config)

    if args.url:
        request = urllib.request.Request(args.url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=30) as reply:
            text = reply.read().decode("utf-8")
        Path("servers_latest.json").write_text(text, encoding="utf-8")
    elif args.servers.exists():
        text = args.servers.read_text(encoding="utf-8-sig")
    else:
        sys.exit(f"{args.servers} not found")
    try:
        servers = parse_list(text)
    except json.JSONDecodeError:
        sys.exit(f"No server list in {args.url or args.servers}. Paste the API's response into the file, or use --url.")

    visited = read_visited()
    todo = [a for a in servers if a not in visited]
    print(f"{len(todo)} servers to visit ({len(servers) - len(todo)} already done)")
    if not todo:
        return
    print(f"Join {JOIN_ADDRESS} in Minecraft once, with Meteor's auto-reconnect on.")
    print("After that, leave it running. Enter skips a server, Ctrl+C stops.")

    events = queue.Queue()
    threading.Thread(target=watch_keyboard, args=(events,), daemon=True).start()

    results = []
    player_ready = False  # the first server waits for the player's first join
    try:
        for number, address in enumerate(todo, 1):
            print(f"\n[{number}/{len(todo)}] {address}", flush=True)
            while not events.empty():  # forget an Enter pressed between servers
                events.get()
            check_port_free()
            set_address(config, address)
            proxy = subprocess.Popen([args.java, "-jar", str(jars[-1]), "config", "viaproxy.yml"],
                                     cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            threading.Thread(target=watch_proxy, args=(proxy, events), daemon=True).start()
            try:
                result = visit(proxy, events, address, args.seconds, args.join_timeout if player_ready else None)
            finally:
                stop(proxy)
            player_ready = player_ready or result != "no_join"
            results.append((address, result))
            # Only our own words: ViaProxy's messages contain the player name.
            with VISITED_FILE.open("a", encoding="utf-8") as f:
                f.write(f"{address} {result}\n")
            print(f"{address}: {result}", flush=True)
            if number < len(todo):
                time.sleep(args.pause if result == "joined" else 1)
    finally:
        print(f"\nResults ({len(results)} of {len(todo)} servers):")
        for address, result in results:
            print(f"    {address:<22} {result}")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # server messages can hold any character
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
