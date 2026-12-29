# Minecraft World Archiver

An automated bot that joins public Minecraft servers, detects player-built structures, and downloads the worlds for preservation.

**Live demo:** https://youtu.be/6s74uC5A6zg

**Companion repository (preservation pipeline):** [minecraft-archive](https://github.com/SF2040/minecraft-archive)

---

## What it does

`capture.py` does all of this. You join once, and after that it needs no input:

1. Reads a list of public Minecraft servers from `servers.json`
2. Connects to each server through ViaProxy, a small program between Minecraft and the server that also handles servers on other Minecraft versions
3. Explores with Baritone, and watches Minecraft's log for player builds found by Meteor's BaseFinder
4. When a build is found, downloads the world with Archive World Downloader while walking to the build and exploring around it
5. Moves on to the next server, also when no build is found in 3 minutes
6. Records every visit in `archival_log.txt`

> **Worlds from `capture.py` can't be packaged or uploaded yet** ([#50](https://github.com/SF2040/minecraft-server-archive/issues/50)).
> Until then, only worlds from the older bot, `minecraft_archiver4.py`, can be [contributed](#how-to-contribute).
> Its setup steps are in the [v1.2 README](https://github.com/SF2040/minecraft-server-archive/blob/v1.2/README.md).

Downloaded worlds can then be packaged and uploaded using the companion [minecraft-archive](https://github.com/SF2040/minecraft-archive) repository, which follows the ISO 14721 (OAIS) framework.

---

## Requirements

### Software
- **Windows** (scripts use Windows paths and PyAutoGUI)
- **Python 3.12**
- **Java 21**
- [ViaProxy](https://github.com/ViaVersion/ViaProxy/releases/latest)
- **Minecraft Java Edition 1.21.4** with the **Fabric** mod loader
- A Premium Minecraft account

### Python packages
```bash
pip install pyautogui requests
```

### Required Minecraft mods
| Mod | Purpose |
|---|---|
| [Fabric API](https://modrinth.com/mod/fabric-api) | Dependency |
| [Meteor Client](https://meteorclient.com/) | Structure detection via logs |
| [Trouser Streak](https://anticope.pages.dev/addons/?addon=etianl%2FTrouser-Streak) | Meteor addon — provides BaseFinder module |
| [Archive World Downloader](https://modrinth.com/mod/wdl) | Downloads the world (`/wdl` commands) |
| [Baritone](https://meteorclient.com/api/downloadBaritone) | Automated pathing |

### Optional (performance)
- [ImmediatelyFast](https://modrinth.com/mod/immediatelyfast) — faster chunk loading
- [Lithium](https://modrinth.com/mod/lithium) — general performance
- [Sodium](https://modrinth.com/mod/sodium) + Sodium Extra — rendering performance
- [Meteor Addons](https://www.meteoraddons.com/) - Extra Meteor modules

---

## Setup

### 1. Clone this repository
```bash
git clone https://github.com/SF2040/scripts.git
cd scripts
```

### 2. Install Python dependencies
```bash
pip install pyautogui requests
```

### 3. Prepare `servers.json`

Visit the server list API with your filters, for example:
```
https://api.cornbread2100.com/v1/servers?limit=100&skip=0&sort=lastSeen&descending=true&playerLimit=20&version=1.21.4&descriptionVector=A+Minecraft+Server&vanilla=true
```

Copy the full JSON response and save it as `servers.json` in the repo folder.

To add more servers later, repeat with `skip=100`, `skip=200`, etc., and append the results to `servers.json`.

### 4. Set up ViaProxy

1. Put the ViaProxy jar in a folder named `ViaProxy`, next to this repo's folder.
2. Open the jar, add your Minecraft account in the **Accounts** tab, then close the window. That folder now holds your
   sign-in: never share it.
3. If there is no `viaproxy.yml` in the folder yet, run `java -jar <name of the jar> config viaproxy.yml` there once.
4. Set these in `viaproxy.yml`:
   ```
   bind-address: 127.0.0.1:25568
   auth-method: account
   minecraft-account-index: 0
   ```

### 5. Configure Minecraft mods

- **Meteor Client:** [copy this config](./meteor-config.txt), open Meteor's modules (Right Shift) and press Ctrl+V. It turns
  on BaseFinder and auto-reconnect.
- **Archive World Downloader:** start Minecraft once and close it. Then set these in `%APPDATA%\.minecraft\config\wdl.properties`:
  ```
  appendDateSuffix=false
  autoDownload=false
  zipOnFinish=false
  showChatMessages=true
  ```
- **Baritone:** type this once in Minecraft's chat, in any world:
  ```
  #set cachedChunksExpirySeconds 0
  ```
  Baritone remembers explored areas per server address, and through ViaProxy every server has the same address. With this
  setting it forgets a server when you leave it. To undo it later, use `-1`.

`capture.py` checks the address in `viaproxy.yml` and the settings of the last two mods when it starts, and says what to change.

---

## Usage

1. Start Minecraft with all required mods, and close the ViaProxy window.
2. In a terminal in this folder, run:
   ```bash
   python capture.py
   ```
3. In Minecraft, join `127.0.0.1:25568` once. Auto-reconnect joins every next server.
4. **Keep Minecraft as the active window** and don't use the mouse or keyboard: the script types its commands there.

To skip a server, press Enter in the terminal, then click Minecraft again. Ctrl+C stops the script, and waits until the current world is saved.
`python capture.py --help` lists the options.

Downloaded worlds are in `%APPDATA%\.minecraft\saves\`, named `<ip>_<port>_<date and time>`. Each visit is in
`archival_log.txt`. Finished servers are in `visited.txt`, so the next run skips them: delete that file to start again.

---

## How to contribute

**For now, this only works for worlds from `minecraft_archiver4.py`**, not from `capture.py`
([#50](https://github.com/SF2040/minecraft-server-archive/issues/50)).

Share the worlds you collected with the main archive,
[minecraft-archive-AIPUPLOAD](https://github.com/SF2040/minecraft-archive-AIPUPLOAD). You don't need write
access, and you don't create a repo or a fork yourself: the script does that.

**Once per PC:** install Python 3.12, [Git](https://git-scm.com) and the
[GitHub CLI](https://cli.github.com), then sign in to GitHub from a new terminal:
```
gh auth login
```

**When you have collected enough worlds**, run these in Command Prompt from this folder:
```
python build_aip.py --saves "%APPDATA%\.minecraft\saves" --logs "%APPDATA%\.minecraft\logs" --archival-log "archival_log.txt" --repo "..\my-aips" --dry-run
python build_aip.py --saves "%APPDATA%\.minecraft\saves" --logs "%APPDATA%\.minecraft\logs" --archival-log "archival_log.txt" --repo "..\my-aips"
python upload_aip.py --repo "..\my-aips" --submit-pr --dry-run
python upload_aip.py --repo "..\my-aips" --submit-pr
```
1. The first command shows what would be packaged, and writes nothing. Check its `archival_log: ... server visits`
   line and any warnings.
2. The second packages your downloaded worlds into the folder `my-aips`.
3. The third shows what would be sent, and sends nothing.
4. The fourth forks the archive, adds your worlds to it and opens the pull request.

**Use the right `archival_log.txt`:** the bot writes it in the folder you started the bot from. The one that comes
with this repo is blank. If you started the bot from another folder, put the full path to that log after
`--archival-log`. The build stops if the log has 0 server visits, and warns about worlds with no visit in it. Worlds
without a visit cannot be sent.

An automatic check then runs on the pull request, and the owner reviews and merges it. Run the same commands
again whenever you have more worlds, or if the pull request has a conflict: an open pull request is updated.

**What becomes public:** the server worlds, their Minecraft log lines and your GitHub username. Your Minecraft
username, player ID and player files, your Windows account name and the names of your other worlds are left out.
Worlds from servers on a home network are not sent.
If the build warns that it cannot find your Minecraft username, delete `my-aips` and run it again with
`--redact <your Minecraft username>`.

---

## Repository contents

| File | Purpose |
|---|---|
| `capture.py` | Main script: visits servers through ViaProxy, finds builds, downloads worlds |
| `minecraft_archiver4.py` | The older bot, which clicks fixed screen positions and uses WorldTools. Don't run both at once |
| `servers.json` | List of servers to visit |
| `archival_log.txt` | Log of every server attempted and the outcome |
| `fetch_servers.py.txt` | Helper for pulling server lists from the API |
| `prepare_servers.py.txt` | Helper for formatting server lists |
| `path.py.txt` | Path configuration helper |
| `build_aip.py`, `upload_aip.py` | Part 2 preservation scripts — see [minecraft-archive](https://github.com/SF2040/minecraft-archive) |
| `check_pr.py`, `archive_workflow/check-aips.yml` | Automatic check of contributors' pull requests (the workflow is copied into the archive repo) |

---

## Current limitations

- Many downloaded worlds are duplicates or incomplete (small builds, partially rendered chunks). **WIP**
- The BaseFinder module block whitelist may need extra configuration.
- Only tested on Windows.
- Only tested on Minecraft 1.21.4

---

## Disclaimer

**NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.**

This is an independent, non-commercial tool for personal research, education, and data preservation.

- It requires a legitimate, paid Minecraft account and does not support piracy or unauthorised access.
- It does not distribute any Microsoft/Mojang source code, game assets, or modified client binaries. All third-party mods must be obtained by the user in accordance with their own licences and the Minecraft EULA.
- It only connects to publicly accessible servers that have whitelisting disabled (`"cracked": false`) and are configured by their operators to accept global connections.

**References:**
1. [Minecraft EULA](https://www.minecraft.net/en-us/eula)
2. [Minecraft Usage Guidelines](https://www.minecraft.net/en-us/usage-guidelines)
3. [Microsoft Services Agreement](https://www.microsoft.com/en-au/servicesagreement)
