<h1 align="center">
  <img src="assets/banner.svg" width="480" alt="ADB Studio">
</h1>

<p align="center">
  <strong>Browse your computer and Android device side by side. Drag files in either direction.</strong>
</p>

<p align="center">
  <a href="https://github.com/hasrku/ADB-Studio/releases/latest">
    <img alt="Latest Release" src="https://img.shields.io/github/v/release/hasrku/ADB-Studio?label=Release&color=26A66C">
  </a>
  <a href="https://github.com/hasrku/ADB-Studio/releases">
    <img alt="Downloads" src="https://img.shields.io/github/downloads/hasrku/ADB-Studio/total?label=Downloads&color=2476DF">
  </a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-2476DF">
  <img alt="PySide6" src="https://img.shields.io/badge/PySide6-6.12.1-26A66C">
  <img alt="Android Debug Bridge" src="https://img.shields.io/badge/Android-ADB-008AA8">
  <img alt="SHA-256 verification" src="https://img.shields.io/badge/Verification-SHA--256-52647D">
</p>

<p align="center">
  <a href="https://github.com/hasrku/ADB-Studio/stargazers">
    <img alt="GitHub Stars" src="https://img.shields.io/github/stars/hasrku/ADB-Studio?style=social">
  </a>
  <a href="https://github.com/hasrku/ADB-Studio/forks">
    <img alt="GitHub Forks" src="https://img.shields.io/github/forks/hasrku/ADB-Studio?style=social">
  </a>
</p>

<p align="center">
  <a href="#installation">Installation</a> ·
  <a href="#android-setup">Android setup</a> ·
  <a href="#copy-files">Transfers</a> ·
  <a href="#run-from-source">Run from source</a> ·
  <a href="https://github.com/hasrku/ADB-Studio/releases">Releases</a> ·
  <a href="docs/development.md">Development</a> ·
  <a href="https://github.com/hasrku/ADB-Studio/issues">Report an issue</a>
</p>

![ADB Studio showing local files on the left and Android storage on the right](docs/images/browser.png)

ADB Studio is a desktop file manager for Android. Open a folder on each side, search for what you need, then copy a single video or an entire directory over USB.

- **Merge folders** without removing files that exist only at the destination.
- **Resolve duplicates** individually or apply one choice to every remaining conflict.
- **Follow the queue** with transfer speed, elapsed time and estimated time remaining.
- **Verify file contents** with size and SHA-256 checks during staging.

## Installation

Download the latest available build for your operating system.

| Platform | Architecture | Download |
| --- | --- | --- |
| macOS | Apple Silicon (ARM64) | [Download DMG](https://github.com/hasrku/ADB-Studio/releases/latest/download/ADB-Studio-arm64.dmg) |

[View all releases](https://github.com/hasrku/ADB-Studio/releases) · [Release notes](https://github.com/hasrku/ADB-Studio/releases/latest)


## Get started

You’ll need Python 3.11 or later, Android SDK Platform-Tools for your computer, and an Android device with USB debugging enabled. Python 3.12 is the tested interpreter for this source package.

1. Download or clone this repository and open a terminal in the folder containing `app.py`.
2. [Install ADB in the tools folder](tools/README.md). The app looks for `tools/adb` on macOS and Linux or `tools/adb.exe` on Windows.
3. Enable **Developer options** and **USB debugging** on your Android device.

   - Open **Settings → About phone → Build number**.
   - Tap **Build number** seven times to enable Developer options.
   - Return to Settings and search for **Developer options**.
   - Enable **USB debugging** and confirm when prompted.

   ![Enable USB debugging on Android](docs/images/usb-debugging.png)

   > **Note:** On Samsung devices, navigate to Settings → About phone → Software information → Build number.

   Connect your Android device using a USB data cable and authorize USB debugging only for a computer you trust.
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
