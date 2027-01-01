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

### macOS

Install the build dependencies.

```bash
.venv/bin/python -m pip install -r requirements-build.txt
```

Grant executable permissions to ADB.

```bash
chmod +x tools/adb
```

Build the macOS application bundle with the custom application icon.

```bash
.venv/bin/python -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --onedir \
  --name "ADB Studio" \
  --icon "assets/ADB-Studio.icns" \
  --add-binary "tools/adb:tools" \
  app.py
```

Create a DMG containing the application and an Applications shortcut.

```bash
STAGING=$(mktemp -d)
ditto "dist/ADB Studio.app" "$STAGING/ADB Studio.app"
ln -s /Applications "$STAGING/Applications"

hdiutil create \
  -volname "ADB Studio" \
  -srcfolder "$STAGING" \
  -ov \
  -format UDZO \
  "dist/ADB-Studio.dmg"

rm -rf "$STAGING"
```

Verify the generated disk image.

```bash
hdiutil verify "dist/ADB-Studio.dmg"
```

The generated files are available in `dist/`.

- `ADB Studio.app` — macOS application bundle.
- `ADB-Studio.dmg` — Drag-and-drop installer.
### Linux

```sh
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python -m PyInstaller --windowed --onedir --name "ADB Studio" --add-binary "tools/adb:tools" app.py
```

### Windows PowerShell

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m PyInstaller --windowed --onedir --name "ADB Studio" --add-binary "tools/adb.exe:tools" --add-binary "tools/AdbWinApi.dll:tools" --add-binary "tools/AdbWinUsbApi.dll:tools" app.py
```
