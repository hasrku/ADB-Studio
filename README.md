# ADB Studio

Browse your computer and Android device side by side. Drag files between panes, choose how to handle duplicate names, and follow each transfer from the desktop.

![ADB Studio showing local files on the left and Android storage on the right](docs/images/browser.png)

## Get started

You’ll need Python 3.11 or later, Android SDK Platform-Tools for your computer, and an Android device with USB debugging enabled. Python 3.12 is the tested interpreter for this source package.

1. Download or clone this repository and open a terminal in the folder containing `app.py`.
2. [Install ADB in the tools folder](tools/README.md). The app looks for `tools/adb` on macOS and Linux or `tools/adb.exe` on Windows.
3. Connect your Android device with a USB data cable. Enable [USB debugging](https://developer.android.com/tools/adb#Enabling) in Developer options. Unlock the phone and approve the prompt only for a computer you trust.
4. Run the commands for your platform.

### macOS or Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

If more than one device is connected, select the intended phone under **Devices**. Android shell support for `stat`, `realpath`, `sha256sum` and `mv -nT` is required. Access depends on the storage locations Android exposes to ADB.

## Copy files

Open the destination folder in one pane. Select files in the other pane and drag them across, or use **Copy** and **Paste**. Folder transfers include hidden files even when the browser hides them.

![Transfer window with file paths, progress, speed, elapsed time and time remaining](docs/images/transfer.png)

Both screenshots use sample files and a simulated Android connection. The displayed speed is illustrative.

### When names match

Matching folders merge. Files found only in the destination stay in place. For each conflicting file, choose an action or check **Apply to all remaining conflicts**.

| Action | Result |
| --- | --- |
| Overwrite | Saves the old version alongside the new one, for example `Coast (previous 2).mp4`. |
| Keep Both | Gives the incoming file a numbered name such as `Coast (2).mp4`. |
| Skip | Leaves the existing file untouched. |

### Transfer safety

ADB Studio checks file size and SHA-256 during staging. Cancelling stops pending work and keeps completed copies. Interrupted overwrites can leave the original under a numbered previous-version name. Check that folder before retrying.

**Android deletions are permanent.** Keep an independent backup of important files and verify the destination before removing originals. File timestamps and permissions may differ across devices.

## Development

Run the local tests from the repository root using the virtual environment’s Python.

```sh
python -m unittest discover -s tests -v
```

The tests use temporary directories and require no phone. See [development and packaging](docs/development.md) for the project layout, optional PyInstaller setup and device checks.
