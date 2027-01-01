# Development and packaging

| Path | Purpose |
| --- | --- |
| `app.py` | Qt entry point, ADB bridge, transfer engine and desktop interface |
| `tools/` | Local platform-specific ADB installation |
| `docs/images/` | Interface screenshots embedded in the README |
| `tests/` | Local transfer tests using the standard library |
| `requirements.txt` | Runtime dependency |
| `requirements-build.txt` | Runtime dependency plus PyInstaller |

The interface imports QtCore, QtGui and QtWidgets from PySide6 Essentials. Pip resolves shiboken6 automatically. The app does not import tqdm, WebEngine, PDF or the Addons package.

## Local builds

Run the commands below from the repository root after installing ADB. Build on each target operating system. These commands create a local build in `dist/` and include the specified ADB files from `tools/`. Keep that directory free of personal files. Review third-party redistribution terms before publishing binaries.

### macOS or Linux

```sh
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python -m PyInstaller --windowed --onedir --name "ADB Studio" --add-binary "tools/adb:tools" app.py
```

### Windows PowerShell

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m PyInstaller --windowed --onedir --name "ADB Studio" --add-binary "tools/adb.exe:tools" --add-binary "tools/AdbWinApi.dll:tools" --add-binary "tools/AdbWinUsbApi.dll:tools" app.py
```

## Before publishing a build

Use disposable test files on each target platform.

- [ ] Start the packaged app with no device, then connect and authorize a phone.
- [ ] Copy files in both directions and independently compare their SHA-256 hashes.
- [ ] Merge nested folders with conflicts and check each conflict choice.
- [ ] Disconnect mid-copy and check the source, destination and recovery messages.
- [ ] Try closing during a transfer, including Cmd+Q on macOS and Alt+F4 on Windows.
- [ ] Check that Settings opens during a transfer and the panes refresh afterward.
