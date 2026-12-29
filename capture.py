"""Visit each Minecraft server in a list through ViaProxy, look for player builds, and download those worlds.

Needs pyautogui (pip install pyautogui), only to type the commands of the mods Baritone (#explore,
#goto) and Archive World Downloader (/wdl). Meteor's BaseFinder finds the builds.
Start Minecraft, close the ViaProxy window, then run:

    python capture.py
    python capture.py --viaproxy "C:\\path\\to\\ViaProxy folder" --servers servers.json
    python capture.py --url "https://api.cornbread2100.com/v1/servers?limit=..."

Join 127.0.0.1:25568 in Minecraft once. After that, Meteor's auto-reconnect joins
every next server. Keep Minecraft as the active window: the commands are typed into it.
Every visit is recorded in archival_log.txt, which build_aip.py reads.
Don't run minecraft_archiver4.py at the same time.
"""
import argparse
import ctypes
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
LOG_FILE = Path("archival_log.txt")  # build_aip.py reads the exact wording of these lines
# The next run visits these again: the cause may be this PC or temporary. "joined" means that the
# search was not finished, or that a build was found but no download started.
TRY_AGAIN = ("no_join", "offline", "refused", "joined", "incomplete")
COLOUR = re.compile(r"\x1b\[[0-9;]*m")

# wdl.properties: setting -> (value we need, value the mod uses when the line is missing)
WDL_SETTINGS = {
    "appendDateSuffix": ("false", "true"),  # would add a second date to the world's name
    "autoDownload": ("false", "false"),     # would start a download with the wrong name
    "zipOnFinish": ("false", "true"),       # would save a second, zipped copy
    "showChatMessages": ("true", "true"),   # without it the log doesn't say that a download started
}
# A message of Meteor's BaseFinder. In a player's chat message, the name comes before the text.
BUILD = re.compile(r"\]: (?:\[System\] )?\[CHAT\] \[Meteor\] .*located near "
                   r"X(-?\d+)[\d.]*,(?: Y(-?\d+)[\d.]*,)? Z(-?\d+)")
WORLD_WAIT = 15      # most seconds between joining and typing the first command
GOTO_TIME = 60       # seconds to walk to the build
BUILD_EXPLORE_TIME = 60  # seconds to explore around the build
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
        return data.decode("utf-8", errors="replace").splitlines()


def log_visit(message):
    """Show a message and add it to archival_log.txt. Never use it for ViaProxy's lines: they contain the player name."""
    message = " ".join(message.split())  # a server's version name must not start a new line
    print(message, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")


class Download:
    """The search for builds on one server, and the download of its world.

    Types #explore until a build is found, then /wdl start, #goto, and #explore around the build.
    Follows all of them in Minecraft's log.

    state: waiting (no download yet), started, saved, incomplete (some chunks failed),
    empty (no chunks), failed, or joined (it would not start).
    """

    def __init__(self, address, log, seconds):
        self.address = address
        self.log = log
        self.seconds = seconds   # time to find a build
        self.state = "waiting"
        self.name = None         # the world's name, made when a build is found
        self.build = None        # where the first build is: "x y z", or "x z"
        self.in_world = False
        self.searched = False    # #explore has worked at least once
        self.exploring_since = None  # None while the player is not exploring
        self.end = None          # when to leave this server
        self.command = None      # typed until Minecraft's log shows that it worked
        self.stopping = False
        self.tries = 0
        self.next_try = None
        self.asked = None

    def plan(self, command, wait):
        self.command = command
        self.tries = 0
        self.next_try = time.monotonic() + wait

    def joined(self):
        """The player has joined, but the world is not on screen yet: plan the first command."""
        if self.state == "waiting":
            self.in_world = True
            if not self.end:  # a rejoin does not restart the time limit
                self.end = time.monotonic() + self.seconds
            self.plan(f"/wdl start {self.name}" if self.build else "#explore", WORLD_WAIT)

    def kicked(self):
        """Type nothing until the player has rejoined."""
        self.in_world = False
        self.exploring_since = None
        self.command = None

    def read_log(self):
        for line in self.log.new_lines():
            if "[CHAT]" in line:
                self.read_chat(line)
            elif self.state == "waiting":
                if self.name and line.endswith(f"Downloading {self.name}."):
                    self.state = "started"
                    log_visit(f"Triggering world download: /wdl start {self.name}")
                    self.end = time.monotonic() + GOTO_TIME + BUILD_EXPLORE_TIME
                    self.plan(f"#goto {self.build}", 1)
                elif self.command and not self.tries and re.search(r"Loaded \d+ advancements", line):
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

    def read_chat(self, line):
        """Use a chat line only for Baritone's replies and Meteor's builds: it could also be a player's text.

        The /wdl messages are also logged without [CHAT], so those are read there.
        """
        if self.command and self.tries and line.lower().endswith(f"[baritone] > {self.command[1:]}"):
            self.command_done(True)
        elif found := BUILD.search(line):
            if self.build:  # build_aip.py must keep the first build's coordinates
                log_visit(f"Extra build seen: {line}")
            else:
                self.build_found(line, *found.groups())

    def build_found(self, line, x, y, z):
        log_visit(f"BUILD DETECTED: {line}")
        if y is not None:  # a group of entities has no Y
            log_visit(f"Extracted coordinates: X={int(x)}, Y={int(y)}, Z={int(z)}")
        self.build = " ".join(str(int(n)) for n in (x, y, z) if n is not None)
        self.name = f"{self.address.replace(':', '_')}_{time.strftime('%Y%m%dT%H%M%S')}"
        self.end = time.monotonic() + GOTO_TIME + BUILD_EXPLORE_TIME
        start = f"/wdl start {self.name}"
        if self.command and not self.tries:  # the world is not on screen yet, so keep waiting for it
            self.command = start
        elif self.in_world:
            self.plan(start, 0)

    def command_done(self, worked):
        """Baritone has reacted to a command, or never did: go on with what comes after it."""
        if self.command.startswith("#goto"):
            self.plan("#explore", GOTO_TIME if worked else 1)
            return
        self.command = None
        if self.state == "started":
            self.end = time.monotonic() + BUILD_EXPLORE_TIME
        elif worked:
            if not self.searched:  # the search starts now. After a rejoin it goes on with the time that is left
                self.searched = True
                self.end = time.monotonic() + self.seconds
            self.exploring_since = self.exploring_since or time.monotonic()

    def found_nothing(self):
        """Out of time: True if the search was long enough to say that this server has no builds."""
        return bool(not self.build and self.exploring_since
                    and time.monotonic() - self.exploring_since >= self.seconds / 2)

    def step(self):
        """Read the log, and type the next command when it is time. Called about twice a second."""
        self.read_log()
        if not self.command or time.monotonic() < self.next_try:
            return
        if self.tries == TRIES:
            if self.command.startswith("#"):
                print(f"Baritone did not react to {self.command}. Is it installed?", flush=True)
                self.command_done(False)
            else:
                print("The download did not start. Is Archive World Downloader installed?", flush=True)
                self.state = "joined"
        elif self.type_command(self.command):
            self.next_try = time.monotonic() + TRY_INTERVAL
            if self.tries == 1 and self.command.startswith("#goto"):
                log_visit(f"Sending goto command: {self.command}")

    def finish(self, proxy=None):
        """Stop the download, wait until the world is on disk, and return the result.

        Without proxy, the player is already disconnected, so the mod saves by itself.
        """
        self.read_log()
        start_limit = time.monotonic() + 3
        while self.state == "waiting" and self.name and self.tries and time.monotonic() < start_limit:
            time.sleep(0.5)  # /wdl start may have been typed just now
            self.read_log()
        self.command = None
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
        """Type a command in Minecraft's chat. False means: it can't be typed now, and the user was told why."""
        problem = None
        if not minecraft_is_active():
            problem = "Click the Minecraft window"
        elif caps_lock_is_on():  # it would type /WDL START, which the mod doesn't know
            problem = "Turn Caps Lock off"
        if problem:
            if self.asked != problem:
                print(f"{problem}, so this can be typed: {command}", flush=True)
                self.asked = problem
            return False
        self.asked = None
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


def caps_lock_is_on():
    return bool(ctypes.windll.user32.GetKeyState(0x14) & 1)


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


def visit(proxy, events, download, join_timeout):
    """Follow one server until it is time to move on, and return the result.

    join_timeout None means: wait as long as it takes for the player to join.
    """
    joined = kicked = False
    end = time.monotonic() + join_timeout if join_timeout else None
    while True:
        download.step()
        end = download.end or end
        if end and time.monotonic() >= end:  # checked after step(), which may have just read a build
            if download.found_nothing():
                log_visit("Disconnecting from server...")
                return "no_build"
            break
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
            if not joined:
                joined = True
                log_visit("Server connected successfully")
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
            download.kicked()
    if not joined:
        return "no_join"
    result = download.finish(None if kicked else proxy)
    log_visit("Disconnecting from server...")
    return result


def parse_list(text):
    """Return {"ip:port": server, ...} from an API response, without repeats."""
    # The repo's servers.json starts with # note lines, which are not JSON.
    text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    data = json.loads(text)
    if isinstance(data, dict):
        data = data["data"]
    found = {}
    for server in data:
        ip = server["ip"]
        if isinstance(ip, int):  # the API stores addresses as one number
            ip = ".".join(str(ip >> shift & 255) for shift in (24, 16, 8, 0))
        found.setdefault(f"{ip}:{server.get('port', 25565)}", server)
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


def check_baritone_settings(config):
    """Stop unless Baritone forgets which areas it has seen when the player leaves a server.

    It remembers them per address, and every server has the same address here. So #explore would
    skip the areas that it saw on an earlier server.
    """
    text = config.read_text(encoding="utf-8", errors="replace") if config.exists() else ""
    if not re.search(r"(?mi)^cachedChunksExpirySeconds +0\s*$", text):
        sys.exit("Type this once in Minecraft's chat, in any world, then run again:\n    #set cachedChunksExpirySeconds 0")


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
    ap.add_argument("--seconds", type=int, default=180, help="time to find a build, counted from when it starts exploring (default: 180)")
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
    check_baritone_settings(args.minecraft / "baritone" / "settings.txt")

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
            print(f"\n[{number}/{len(todo)}]", flush=True)
            while not events.empty():  # forget an Enter pressed between servers
                events.get()
            check_port_free()
            set_address(config, address)
            server = servers[address]
            log_visit(f"Processing: {address}")
            log_visit(f"Version: {(server.get('version') or {}).get('name', 'Unknown')}")
            log_visit(f"Country: {(server.get('geo') or {}).get('country', 'Unknown')}")
            download = Download(address, MinecraftLog(minecraft_log), args.seconds)
            proxy = subprocess.Popen([args.java, "-jar", str(jars[-1]), "config", "viaproxy.yml"],
                                     cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            threading.Thread(target=watch_proxy, args=(proxy, events), daemon=True).start()
            try:
                result = visit(proxy, events, download, args.join_timeout if player_ready else None)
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
            log_visit(f"Result: {result}")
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
