# Minecraft World Archiver

An automated bot that joins public Minecraft servers, detects player-built structures, and downloads the worlds for preservation.

**Live demo:** https://youtu.be/6s74uC5A6zg

**Companion repository (preservation pipeline):** [minecraft-archive](https://github.com/SF2040/minecraft-archive)

---

## What it does

1. Reads a list of public Minecraft servers from `servers.json`
2. Joins each server automatically via Direct Connect
3. Monitors Meteor Client logs for player-built structure detections
4. When a build is detected, presses F12 to trigger WorldTools to download the world
5. Disconnects and moves to the next server
6. Logs every attempt to `archival_log.txt`

Downloaded worlds can then be packaged and uploaded using the companion [minecraft-archive](https://github.com/SF2040/minecraft-archive) repository, which follows the ISO 14721 (OAIS) framework.

---

## Requirements

### Software
- **Windows** (scripts use Windows paths and PyAutoGUI)
- **Python 3.12**
- **Java 8**
- **Minecraft Java Edition 1.21.4** with the **Fabric** mod loader
- **Screen resolution:** 1920x1080, taskbar hidden, windowed.
- A Premium Minecraft account

### Python packages
```bash
pip install pyautogui requests
```

### Required Minecraft mods
| Mod | Purpose |
|---|---|
| [Fabric API](https://modrinth.com/mod/fabric-api) | Dependency |
| [Fabric Language Kotlin](https://modrinth.com/mod/fabric-language-kotlin) | Dependency |
| [Cloth Config](https://modrinth.com/mod/cloth-config) | Dependency |
| [Meteor Client](https://meteorclient.com/) | Structure detection via logs |
| [Trouser Streak](https://anticope.pages.dev/addons/?addon=etianl%2FTrouser-Streak) | Meteor addon — provides BaseFinder module |
| [WorldTools](https://www.curseforge.com/minecraft/mc-mods/worldtools) | Downloads the world (F12) |
| [Baritone](https://meteorclient.com/api/downloadBaritone) | Automated pathing |

### Optional (performance)
- [ImmediatelyFast](https://modrinth.com/mod/immediatelyfast) — faster chunk loading
- [Lithium](https://modrinth.com/mod/lithium) — general performance
- [Sodium](https://modrinth.com/mod/sodium) + Sodium Extra — rendering performance
- [Meteor Addons](https://www.meteoraddons.com/) - Extra Meteor modules
- [ViaFabricPlus](https://modrinth.com/mod/viafabricplus) - Lets you join servers on other versions, (1.21.4 is generally not populated anymore.)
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

### 4. Configure Minecraft mods

- **Meteor Client → BaseFinder:** enable the module and make sure it outputs to chat.
- **WorldTools:** join any server, press F12, and confirm `[WorldTools] Saved...` appears in chat/logs. If not, check the keybind.
- **Window:** use 1920x1080, borderless windowed, Windows taskbar hidden.
- Insert the Meteor modules config [Click here to view config](./meteor-config.txt) Simply open up the meteor modules (R-Shift) and Ctrl+V

### 5. Adjust screen coordinates (if not on 1920x1080)

`minecraft_archiver4.py` clicks fixed screen positions. If your resolution differs, update these lines:

```python
pyautogui.click(960, 400)  # Multiplayer button
pyautogui.click(960, 500)  # Direct Connect button
pyautogui.click(960, 500)  # Disconnect button
```

To find the right coordinates, run:
```python
import pyautogui, time
time.sleep(3)
print(pyautogui.position())
```
Hover your mouse over the target button during the 3-second delay.

---

## Usage

1. Launch Minecraft 1.21.4 Fabric with all required mods loaded.
2. Reach the main menu.
3. In a terminal, run:
   ```bash
   python minecraft_archiver4.py
   ```
4. **Do not touch the mouse or keyboard** while it runs.
5. **Keep the Minecraft window visible** — it will not work minimised.

Each attempt is logged to `archival_log.txt` with the IP, port, outcome, and timestamp. Downloaded worlds are saved to `.minecraft\saves\`.

---

## How to contribute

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
| `minecraft_archiver4.py` | Main bot: joins servers, detects builds, triggers downloads |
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
- Timing is fixed — slow servers may not finish downloading before disconnect. **WIP**
- Only tested on Windows at 1920x1080.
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
