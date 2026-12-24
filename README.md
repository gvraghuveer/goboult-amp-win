<div align="center">
  <img src="goboult-amp-tauri/app-icon.svg" alt="Goboult Amp Logo" width="84" height="84" />
  <h1>Goboult Amp</h1>
  <p><strong>A minimal Windows companion app for Goboult Bluetooth earbuds.</strong></p>

  <p>
    <img src="https://img.shields.io/badge/version-0.1.0-3fb950?style=flat-square" alt="Version 0.1.0" />
    <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?style=flat-square&logo=windows&logoColor=white" alt="Windows" />
    <img src="https://img.shields.io/badge/tauri-v2-24C8D8?style=flat-square&logo=tauri&logoColor=white" alt="Tauri v2" />
    <img src="https://img.shields.io/badge/python-3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.13" />
    <img src="https://img.shields.io/badge/bluetooth-RFCOMM%20%2F%20RCSP-0082FC?style=flat-square&logo=bluetooth&logoColor=white" alt="Bluetooth" />
    <img src="https://img.shields.io/badge/license-MIT-8b8b93?style=flat-square" alt="MIT License" />
  </p>
</div>

---

## Features

- **Auto-Detection** — Automatically discovers paired Goboult/Boult earbuds via Windows Bluetooth (`Get-PnpDevice`) with zero hardcoded MAC addresses.
- **Battery Monitoring** — Live ring indicators for Left earbud, Right earbud, and Charging case.
- **Noise Control** — Switch between **Normal**, **ANC On**, and **Transparency** modes directly from your desktop.
- **10-Band Equalizer** — Real-time curve preview with built-in presets (*Default, Rock, Pop, Classical, Jazz*) and full **Custom EQ** support (-12 dB to +12 dB).
- **System Tray Integration** — Minimizes to the tray on close with quick actions for **Show Goboult Amp**, **Release for Phone**, and **Quit**.
- **Release for Phone** — One-click disconnect so you can seamlessly switch your earbuds back to your phone without closing the app.

---

## Installation

1. Make sure your **Goboult earbuds are already paired** in Windows Bluetooth settings.
2. Download the latest installer from the **Releases** page:
   - `goboult-amp-tauri_0.1.0_x64-setup.exe` *(NSIS installer — recommended)*
   - `goboult-amp-tauri_0.1.0_x64_en-US.msi` *(MSI installer)*
3. Run the installer and launch **Goboult Amp** from the Start Menu.

> **Note:** Because the app is currently unsigned, Windows SmartScreen may show a warning on first launch. Click **More info → Run anyway** to proceed.

---

## Architecture

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **Frontend** | HTML / CSS / Vanilla JS | Minimal matte-dark UI, SVG EQ curve, battery rings |
| **Desktop Shell** | Tauri v2 (Rust) | Window management, system tray icon, sidecar lifecycle |
| **Bluetooth Backend** | Python (`sidecar.py`) | PowerShell discovery, RFCOMM socket, RCSP protocol framing |

---

## Project Structure

```text
goboult-amp-win/
├── main.py                        # Core RCSP protocol, auth handshake, EQ & ANC helpers
├── sidecar.py                     # Headless JSON stdio bridge & Bluetooth auto-discovery
└── goboult-amp-tauri/
    ├── app-icon.svg               # Source vector logo
    ├── src/
    │   ├── index.html             # App layout
    │   ├── styles.css             # Minimal dark theme
    │   └── main.js                # UI state & Tauri event bindings
    └── src-tauri/
        ├── Cargo.toml             # Rust dependencies (tauri with tray-icon)
        ├── tauri.conf.json        # Tauri app & bundler config
        ├── binaries/              # Bundled PyInstaller sidecar executable
        ├── icons/                 # Generated app & tray icons
        └── src/
            └── lib.rs             # Sidecar spawning, IPC commands, system tray
```
## Building from source
### Prerequisites
- Node.js (LTS) & npm
- Rust `(rustup)` with MSVC build tools
- Python 3.13 + PyInstaller

### 1. Build the Python Sidecar
From the repository root:
```bash
python -m PyInstaller --onefile --noconsole --name goboult-sidecar sidecar.py
```
```cmd
copy /Y dist\goboult-sidecar.exe goboult-amp-tauri\src-tauri\binaries\goboult-sidecar-x86_64-pc-windows-msvc.exe
```

### 2. Run in Development Mode
```bash
cd goboult-amp-tauri
npm install
npm run tauri dev
```

### 3. Build Release Installers
```bash
npm run tauri build
```

Generated installers will be placed under:
- `src-tauri/target/release/bundle/nsis/`
- `src-tauri/target/release/bundle/msi/`

## License
Released under the [MIT License](LICENSE).