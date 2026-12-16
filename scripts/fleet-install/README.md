# Installing one commit on every machine

How a new commit of the lock goes onto every machine that runs it, from files copied there, and how each machine is then checked. These scripts did it for `main` at 2830157 (rig.py 83bb47e236, the containers change of #3) on 7–9 December 2026; they take the commit as an argument.

| Script | Where | What it does |
|---|---|---|
| `install.sh <commit> <owner>` | Linux, macOS | refuses while the rig is held or another `rig.py run`, `hold` or `install` runs or waits (exit 75, checked without starting Python), then `rig.py install --commit <commit> --owner <owner>` from its own folder; once that has installed the lock, or found it installed, puts `rig-desktop-wait.sh` (the waiter for `rig_desktop.ps1`'s runs) beside it in the lock's folder, `~/sleap-bench/rig-desktop-wait.sh`. The waiter isn't one of the lock's eight files, so the lock's version doesn't change with it |
| `install.ps1 <commit> <owner>` | Windows | the same; the rig is held while `gpu.lock` exists |
| `check.sh <commit> [--hours ...]` | Linux, macOS | inside the machine's test hours and with the rig free: `rig.py install --check` (the installed lock is this folder's), the same for `rig-desktop-wait.sh` (byte for byte, and executable; exit 3 if not), then a 4 s job with `rig.py run --no-wait`, and its log's verdict |
| `check.ps1 <commit> [-Hours ...]` | Windows | the same |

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
