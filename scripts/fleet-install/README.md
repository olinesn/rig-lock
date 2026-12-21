# Installing one commit on every machine

How a new commit of the lock goes onto every machine that runs it, from files copied there, and how each machine is then checked. These scripts did it for `main` at 2830157 (rig.py 83bb47e236, the containers change of #3) on 7–9 December 2026; they take the commit as an argument.

| Script | Where | What it does |
|---|---|---|
| `install.sh <commit> <owner>` | Linux, macOS | refuses while the rig is held or another `rig.py run`, `hold` or `install` runs or waits (exit 75, checked without starting Python), then `rig.py install --commit <commit> --owner <owner>` from its own folder; once that has installed the lock, or found it installed, puts `rig-desktop-wait.sh` (the waiter for `rig_desktop.ps1`'s runs) beside it in the lock's folder, `~/sleap-bench/rig-desktop-wait.sh`. The waiter isn't one of the lock's eight files, so the lock's version doesn't change with it. Where the lock's folder has no `rig.sh` (a machine new to the lock), it then writes one, which runs that `rig.py` with the same Python after `rig_env.sh` beside it, if there is one; a `rig.sh` that is there is the machine's own and is left as it is |
| `install.ps1 <commit> <owner>` | Windows | the same; the rig is held while `gpu.lock` exists |
| `check.sh <commit> [--hours ...]` | Linux, macOS | inside the machine's test hours and with the rig free: `rig.py install --check` (the installed lock is this folder's), the same for `rig-desktop-wait.sh` (byte for byte, and executable; exit 3 if not), then a 4 s job with `rig.py run --no-wait`, and its log's verdict |
| `check.ps1 <commit> [-Hours ...]` | Windows | the same |
| `push.sh <commit> <host>...` | the Mac | all of the procedure below for each machine named, over ssh (and on the Mac itself), then one table of the results ([below](#all-of-it-from-the-mac-pushsh)) |

Each refuses wrong arguments with exit 2, and a folder not named `rig-lock-<commit>`; `install.sh` and `check.sh` also refuse a folder without `rig-desktop-wait.sh`. The checks exit 75 and print `PENDING: <why>` when they run nothing: outside the test hours, or the rig busy. `RIG_ROOT` and `RIG_PYTHON` are as for `rig.py` (on Linux and macOS `RIG_PYTHON` defaults to `/usr/bin/python3`; on Windows it must be set, in the process or as a user environment variable). `tests/test_fleet_install.py` tests them.

## The machines

By kind. Fill in each machine's test hours: `any` where tests may start whenever the rig is free; on an experiment machine, the hours in its `experiment.json` (`"hours"`, set by `rig_experiment_setup.ps1 -Hours`), since `rig.py run` starts no test outside them.

| Machine (make and model) | OS | Lock folder | Test hours (`--hours`, `-Hours`) |
|---|---|---|---|
| Mac | macOS | `~/sleap-bench` | `<fill in>` |
| GMKtec EVO-X2 | Ubuntu 24.04 | `~/sleap-bench` | `<fill in>` |
| NVIDIA Jetson | Linux, ARM64 | `~/sleap-bench` | `<fill in>` |
| `<Windows PC>` | Windows | `C:\campy_data\live` | `<fill in>` |
| `<Windows 11 VM>` | Windows 11 | `C:\campy_data\live` | `<fill in>` |
| `<experiment PC 1>` | Windows | `C:\campy_data\live` | `<HH:MM-HH:MM>` (experiment machine) |
| `<experiment PC 2>` | Windows | `C:\campy_data\live` | `<HH:MM-HH:MM>` (experiment machine) |

## The procedure, on each machine

1. **Copy** the lock's eight files from the commit (`rig.py`, `rig_windows.py`, `rig_macos.py`, `rig_guard.sh`, `rig_guard.ps1`, `rig_hold.ps1`, `rig_banner.ps1`, `rig_desktop.ps1`) and this folder's two scripts for the machine's OS into a folder `rig-lock-<commit>`, and on Linux and macOS `scripts/rig-desktop-wait.sh` too; then copy that folder to the machine's home folder (`scp -r`). From a checkout of this repository, the scripts from `main`:
   ```
   mkdir rig-lock-<commit>
   for f in rig.py rig_windows.py rig_macos.py rig_guard.sh rig_guard.ps1 rig_hold.ps1 rig_banner.ps1 rig_desktop.ps1; do git show <commit>:$f > rig-lock-<commit>/$f; done
   for f in install.sh check.sh; do git show main:scripts/fleet-install/$f > rig-lock-<commit>/$f; done    # Windows: install.ps1 check.ps1
   git show main:scripts/rig-desktop-wait.sh > rig-lock-<commit>/rig-desktop-wait.sh                       # Linux and macOS only
   ```
2. **Install**, when the rig is free: `bash ~/rig-lock-<commit>/install.sh <commit> "<you>"`, or on Windows `powershell -NoProfile -ExecutionPolicy Bypass -File $HOME\rig-lock-<commit>\install.ps1 <commit> "<you>"`. Exit 75 means the rig was busy and nothing changed: try again later. It prints the installed version (`rig.py status`'s second line) and where the old files were backed up.
3. **Check**: `bash ~/rig-lock-<commit>/check.sh <commit> --hours <the machine's test hours>`, or `check.ps1 <commit> -Hours <...>` the same way. It prints `check exit 0` and the run log's last two lines (`RIG_CLEAN`, or why not).
4. **Delete the folder** (`rm -rf ~/rig-lock-<commit>`, `Remove-Item -Recurse -Force $HOME\rig-lock-<commit>`), once the check has run. A `RIG_CONTAMINATED` check is still a check: the lock ran its job; the log says what else was busy.

**A check that says `PENDING` is not done.** Write it down as pending, with the machine, the commit and when its test hours open, keep its `rig-lock-<commit>` folder, and run step 3 again inside those hours (for example as a one-off Task Scheduler task over `ssh`, at the start of the hours); then step 4. An install isn't finished until every machine's check has run or is listed as pending. On 7 December the two experiment PCs' checks were pending this way, and ran on 9 December.

**An open campy panel keeps a Windows check pending, even inside the test hours.** On Windows every `python.exe` counts as a GPU user, and the session panel (`python.exe -m campy.session panel`) stays open between recordings, so `check.ps1` says `PENDING: the rig was busy` until it closes. Before planning a check for later, look at the machine's `python.exe` processes (`Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Select ProcessId, CommandLine`): a panel open now will likely still be open then. With the owner's OK for that check, and once you've confirmed the panel isn't recording, `$env:RIG_ALLOW = 'gpu'` before running `check.ps1` lets its 4-second job run beside the panel. A scheduled check never does this on its own. On 16 December one experiment PC's check ran this way, `RIG_CLEAN`.

Run none of this while someone else's test holds the rig: the scripts refuse, and on Windows any extra `python.exe` would count against that test.

## A machine new to the lock

The same procedure, or `push.sh` once the machine has a line in its machines file (below). Three things differ:

- **Read the machine first** (no lock needed for these): its OS, its `/usr/bin/python3` (the lock runs under it on Linux and macOS), and whether `flock` and `pgrep` are there.
- **`install.sh` writes its `rig.sh`**, since there is none yet. Settings of the machine's own go in `rig_env.sh` beside it, which `rig.sh` reads first: device paths `rig.py` doesn't know (`RIG_EXTRA`, as on the Jetson), or busy limits of its own (`RIG_CPU`, `RIG_IO`; on 21 December 2026 a Raspberry Pi 3B got 1 core and 10 MB/s, since its SD card can't reach the default 50 MB/s and 2 cores is half of it). A script that locks itself with `rig_guard.sh` doesn't go through `rig.sh`, so it sources `rig_env.sh` first.
- **Run `rig.sh status` right after the install, before the check.** Something that holds a device for good shows there in seconds, where the check (or `push.sh`, which waits up to `--wait` minutes) only says the rig is busy. On 21 December 2026 the Raspberry Pi 3B's desktop (labwc) held the GPU's render node, and `push.sh` waited 10 minutes for it to let go; it never would have, until `rig.py` learned that labwc is a desktop (#26). A program that is always there and isn't a test belongs in `rig.py`'s lists (`DESKTOP`), or in the machine's `background.json` for load, not in `RIG_ALLOW` for every run.

## All of it from the Mac: `push.sh`

`push.sh <commit> <host>...` does steps 1 to 4 for each machine named, over ssh, one after another, from a checkout on the Mac, and on the Mac itself. It was written after the 16 December rollout of eec2e9b by hand, which took about 90 steps.

```
scripts/fleet-install/push.sh --owner "<you>" <commit> <host> <host> ...
```

- **The machines** come from a file kept out of this repository, so host names stay out of it: `~/.config/rig-lock/machines` (or `RIG_FLEET`, or `--machines FILE`), one line per machine: `<ssh host> <linux|windows|local> <test hours> <make and model>`, for example `lab-evo linux any GMKtec EVO-X2`. `local` is the Mac itself, the machine `push.sh` runs on: the Linux steps, without ssh (its first word is only the name to give on the command line, for example `mac local any Mac`). Don't run `push.sh` inside a rig run of the Mac: its install would find the rig held. The test hours are the ones in the table above (`any`, or `HH:MM-HH:MM[,...]`). The make and model is what the table at the end shows.
- **Step 1**: it runs `git fetch origin`, then builds `rig-lock-<commit>` from git, with the lock's files from `<commit>` (as that commit's `rig.py` lists them) and the install and check scripts from `origin/main` (`--scripts REF` for another), plus `rig-desktop-wait.sh` for Linux and macOS. It copies the folder to the machine's home folder as `tar` over ssh, not `scp`, which dropped copies on the lab network. Every file's sha256 is then compared with what was sent, and a copy that didn't arrive whole is sent again (`--tries`, default 3).
- **Steps 2 and 3**: `install.sh` and `check.sh` in bash; on Windows, `install.ps1` and `check.ps1` through `powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand`, each step inside `try { … } catch { "ERROR: " + $_ }`, so an error is printed and not lost in CLIXML. A Windows machine's OpenSSH default shell must be `cmd` (Windows' default), which hands the copy to `tar.exe`.
- **A rig held or busy** (exit 75 from the install or the check) is tried again every `RIG_PUSH_POLL` seconds (default 120) for up to `--wait` minutes (default 60). After that the machine is **PENDING**. So is a machine outside its test hours, at once, and a Windows machine whose rig is busy because a campy session panel is open (the paragraph above): `push.sh` looks at its `python.exe` processes once, and doesn't wait for a panel that will likely stay open. A pending machine keeps its folder; `push.sh` prints the check to run on it inside its hours (by hand or as a scheduled task) and the command that deletes the folder afterwards, or run `push.sh` for it again then. `push.sh` never uses `rig.py allow` or `RIG_ALLOW`: a test outside a machine's hours, or beside an open panel, needs the owner's OK each time.
- **Step 4**: the folder is deleted once the check has run (`--keep` keeps it). It is kept after a pending or failed check, or a failed install.
- **At the end** it prints one table: machine (make and model), old → new version (from `RIG_INSTALLED`), the check's verdict (`RIG_CLEAN`, `RIG_CONTAMINATED`, `PENDING: …`, `FAILED: …`, `not installed: …`), and whether the folder was kept or removed. It exits 0 when every machine is checked, 75 when some are pending and none failed, and 1 when any failed.
- `--dry-run` builds the folders and says what it would do on each machine, without ssh.

`tests/test_fleet_push.py` tests `push.sh` against a stand-in ssh, which plays Linux hosts in bash and Windows hosts in `pwsh`.
