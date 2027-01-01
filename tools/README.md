# Android Platform-Tools

Download [SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools#downloads) for your computer and extract the archive. Copy the **contents** of the extracted `platform-tools` folder here. Keep this README.

| Platform | Expected files relative to the repository root |
| --- | --- |
| macOS or Linux | `tools/adb` |
| Windows | `tools/adb.exe`, `tools/AdbWinApi.dll`, `tools/AdbWinUsbApi.dll` |

The application looks in this directory even if another copy of ADB is on your PATH. Avoid nesting the files under `tools/platform-tools/`. Git ignores the downloaded files.

From the repository root, check the installation and connected devices.

**macOS or Linux**

```sh
chmod +x tools/adb
./tools/adb devices
```

**Windows PowerShell**

```powershell
.\tools\adb.exe devices
```

If the device shows `unauthorized`, unlock it and review the USB debugging prompt. If the list is empty, check the data cable, USB debugging setting and device drivers. See the [Android connection guide](https://developer.android.com/tools/adb#Enabling).
