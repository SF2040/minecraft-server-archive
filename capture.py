"""Visit each Minecraft server in a list through ViaProxy, and download each world.

Needs pyautogui (pip install pyautogui), only to type the /wdl commands of the mod
Archive World Downloader. Start Minecraft, close the ViaProxy window, then run:

    python capture.py
    python capture.py --viaproxy "C:\\path\\to\\ViaProxy folder" --servers servers.json
    python capture.py --url "https://api.cornbread2100.com/v1/servers?limit=..."

Join 127.0.0.1:25568 in Minecraft once. After that, Meteor's auto-reconnect joins
every next server. Keep Minecraft as the active window: the commands are typed into it.
Don't run minecraft_archiver4.py at the same time.
"""
import argparse
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

try:
    import pyautogui
except ImportError:  # main() says how to install it
    pyautogui = None


JOIN_ADDRESS = "127.0.0.1:25568"
VISITED_FILE = Path("visited.txt")  # delete this file to start the list again
# The next run visits these again: the cause may be this PC or temporary. "joined" means no download started.
TRY_AGAIN = ("no_join", "offline", "refused", "joined", "incomplete")
COLOUR = re.compile(r"\x1b\[[0-9;]*m")

# wdl.properties: setting -> (value we need, value the mod uses when the line is missing)
WDL_SETTINGS = {
    "appendDateSuffix": ("false", "true"),  # would add a second date to the world's name
    "autoDownload": ("false", "false"),     # would start a download with the wrong name
    "zipOnFinish": ("false", "true"),       # would save a second, zipped copy
    "showChatMessages": ("true", "true"),   # without it the log doesn't say that a download started
}
WORLD_WAIT = 15      # most seconds between joining and typing /wdl start
TRIES = 3            # times to type a command that Minecraft doesn't react to
TRY_INTERVAL = 10    # seconds between those tries
STOP_TIMEOUT = 60    # most seconds for /wdl stop to work, before disconnecting instead
SAVE_TIMEOUT = 120   # most seconds to wait for the mod's save line


class MinecraftLog:
    """Reads only the lines added to latest.log since this object was made."""

    def __init__(self, path):
        self.path = path
        self.position = path.stat().st_size

    def new_lines(self):
        try:
            if self.path.stat().st_size < self.position:  # Minecraft was restarted
                self.position = 0
            with self.path.open("rb") as f:
                f.seek(self.position)
                data = f.read()
        except OSError:
            return []
        data = data[:data.rfind(b"\n") + 1]  # leave a half-written line for next time
        self.position += len(data)
        # The mod's messages are logged twice. The [CHAT] copy could also be a player's text.
        return [l for l in data.decode("utf-8", errors="replace").splitlines() if "[CHAT]" not in l]


class Download:
    """The world download of one server: types the /wdl commands and follows them in Minecraft's log.

    state: waiting, started, saved, incomplete (some chunks failed), empty (no chunks),
    failed, or joined (it would not start).
    """

    def __init__(self, address, log):
        self.address = address
        self.log = log
        self.state = "waiting"
        self.name = None
        self.stopping = False
        self.tries = 0
        self.next_try = None
        self.asked = False

    def joined(self):
        """The player has joined, but the world is not on screen yet: plan the /wdl start."""
        if self.state == "waiting":
            if not self.tries:  # keep a name that is already typed: its start line may still come
                self.name = f"{self.address.replace(':', '_')}_{time.strftime('%Y%m%dT%H%M%S')}"
            self.tries = 0
            self.next_try = time.monotonic() + WORLD_WAIT

    def read_log(self):
        for line in self.log.new_lines():
            if self.state == "waiting" and self.name:
                if line.endswith(f"Downloading {self.name}."):
                    self.state = "started"
                    print(f"Download started: {self.name}", flush=True)
                elif self.next_try and not self.tries and re.search(r"Loaded \d+ advancements", line):
                    self.next_try = min(self.next_try, time.monotonic() + 1)  # the world is on screen
            elif self.state == "started":
                if line.endswith("Saving..."):
                    self.stopping = True
                elif found := re.search(rf"\bsaved \d+ chunks \(.*?(\d+) failed\).* to {re.escape(self.name)}$", line):
                    self.state = "saved" if found[1] == "0" else "incomplete"
                elif line.endswith("Nothing downloaded. No chunks were saved."):
                    self.state = "empty"
                elif line.endswith("save failed"):
                    self.state = "failed"

    def step(self):
        """Read the log, and type /wdl start when it is time. Called about twice a second."""
        self.read_log()
        if self.state != "waiting" or not self.next_try or time.monotonic() < self.next_try:
            return
        if self.tries == TRIES:
            print("The download did not start. Is Archive World Downloader installed?", flush=True)
            self.state = "joined"
        elif self.type_command(f"/wdl start {self.name}"):
            self.next_try = time.monotonic() + TRY_INTERVAL

    def finish(self, proxy=None):
        """Stop the download, wait until the world is on disk, and return the result.

        Without proxy, the player is already disconnected, so the mod saves by itself.
        """
        self.read_log()
        start_limit = time.monotonic() + 3
        while self.state == "waiting" and self.tries and time.monotonic() < start_limit:
            time.sleep(0.5)  # /wdl start may have been typed just now
            self.read_log()
        self.tries = 0
        self.next_try = time.monotonic()
        deadline = time.monotonic() + (STOP_TIMEOUT if proxy else SAVE_TIMEOUT)
        while self.state == "started":
            now = time.monotonic()
            if proxy and (self.stopping or now > deadline):
                if not self.stopping:
                    print("/wdl stop did not work. Stopping ViaProxy, so the mod saves by itself.", flush=True)
                    stop(proxy)
                proxy = None
                deadline = time.monotonic() + SAVE_TIMEOUT
            elif now > deadline:
                sys.exit(f"No save line for {self.name} in Minecraft's log after {SAVE_TIMEOUT} seconds.\n"
                         "Check in Minecraft whether it is still saving. The next run visits this server again.")
            elif proxy and self.tries < TRIES and now >= self.next_try and self.type_command("/wdl stop"):
                self.next_try = now + TRY_INTERVAL
            time.sleep(0.5)
            self.read_log()
        if self.state == "failed":
            sys.exit(f"The mod could not save {self.name}. Minecraft's log says why. The next run visits this server again.")
        if self.state == "waiting":
            return "joined"
        if self.state in ("saved", "incomplete"):
            note = "" if self.state == "saved" else " (some chunks failed, so the next run visits this server again)"
            print(f"World saved: {self.name}{note}", flush=True)
            time.sleep(2)
        return self.state

    def type_command(self, command):
        """Type a command in Minecraft's chat. False means: Minecraft is not the active window."""
        if not minecraft_is_active():
            if not self.asked:
                print(f"Click the Minecraft window, so this can be typed: {command}", flush=True)
                self.asked = True
            return False
        self.asked = False
        if self.tries:  # the last try did nothing: a menu or the chat may be open
            pyautogui.press("esc")
            time.sleep(0.5)
        self.tries += 1
        pyautogui.press("t")
        time.sleep(0.5)
        pyautogui.write(command, interval=0.05)
        time.sleep(0.3)
        if minecraft_is_active():  # in the terminal, this Enter would skip the server
            pyautogui.press("enter")
        return True


def minecraft_is_active():
    """The game's title is like "Minecraft* 1.21.4 - Multiplayer". The launcher's has no version."""
    return bool(re.match(r"Minecraft\*? \d", pyautogui.getActiveWindowTitle() or ""))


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


def visit(proxy, events, download, seconds, join_timeout):
    """Follow one server until it is time to move on, and return the result.

    join_timeout None means: wait as long as it takes for the player to join.
    """
    joined = kicked = False
    end = time.monotonic() + join_timeout if join_timeout else None
    while end is None or time.monotonic() < end:
        download.step()
        if download.state not in ("waiting", "started"):  # saved by itself, or it would not start
            break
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
            if not joined:  # a rejoin does not restart the time limit
                joined = True
                end = time.monotonic() + seconds
            download.joined()
        elif not joined:
            return kind
        else:  # let in, then thrown out
            download.read_log()
            if download.state != "waiting":
                kicked = True
                break
            if kind == "whitelisted":  # rejoining won't help
                return kind
            download.next_try = None  # type nothing until the player has rejoined
    return download.finish(None if kicked else proxy) if joined else "no_join"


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


def check_wdl_settings(config):
    """Stop unless Archive World Downloader names and saves worlds the way this script expects."""
    found = dict(re.findall(r"(?m)^[ \t]*(\w+)[ \t]*[=:][ \t]*(\S*)", config.read_text(encoding="utf-8", errors="replace")))
    wrong = [f"    {name}={needed}" for name, (needed, default) in WDL_SETTINGS.items()
             if found.get(name, default).lower() != needed]
    if wrong:
        sys.exit(f"Close Minecraft, set this in {config}, then run again:\n" + "\n".join(wrong))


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
    ap.add_argument("--minecraft", type=Path, default=Path(os.path.expandvars(r"%APPDATA%\.minecraft")),
                    help=r"Minecraft's folder (default: %%APPDATA%%\.minecraft)")
    ap.add_argument("--java", default="java")
    args = ap.parse_args()

    if pyautogui is None:
        sys.exit("This script needs pyautogui. Install it with:\n    pip install pyautogui")
    wdl_config = args.minecraft / "config" / "wdl.properties"
    minecraft_log = args.minecraft / "logs" / "latest.log"
    for path in (wdl_config, minecraft_log):
        if not path.exists():
            sys.exit(f"{path} not found.\nStart Minecraft once with Archive World Downloader installed, "
                     "or use --minecraft to give another folder.")
    check_wdl_settings(wdl_config)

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
    print("After that, keep Minecraft as the active window. Enter skips a server, Ctrl+C stops.")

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
            download = Download(address, MinecraftLog(minecraft_log))
            proxy = subprocess.Popen([args.java, "-jar", str(jars[-1]), "config", "viaproxy.yml"],
                                     cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            threading.Thread(target=watch_proxy, args=(proxy, events), daemon=True).start()
            try:
                result = visit(proxy, events, download, args.seconds, args.join_timeout if player_ready else None)
            except KeyboardInterrupt:
                stop(proxy)  # this disconnects the player, so the mod saves by itself
                download.read_log()
                if download.state == "started":
                    print("Waiting until the world is saved. Press Ctrl+C again to close now.", flush=True)
                    download.finish()
                raise
            finally:
                stop(proxy)
            player_ready = player_ready or result != "no_join"
            results.append((address, result))
            # Only our own words: ViaProxy's messages contain the player name.
            with VISITED_FILE.open("a", encoding="utf-8") as f:
                f.write(f"{address} {result}\n")
            print(f"{address}: {result}", flush=True)
            if number < len(todo):
                time.sleep(1)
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
