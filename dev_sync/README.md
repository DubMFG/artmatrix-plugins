# Dev Sync

Pull plugins from any public GitHub repository and branch straight to your Art Matrix over WiFi—no USB cable needed after the one-time install.

## Install

1. Upload the `dev_sync` folder to `/lib/plugins/` using Thonny.
2. Press **RESET** on your Art Matrix.
3. Open `http://<name>.local` and enable **Dev Sync**.

## Usage

1. Open **Dev Sync** settings in `http://<name>.local`.
2. Enter:
   - **Repository:** `owner/repo` (public GitHub repo)
   - **Branch:** e.g. `main` or a feature branch
   - **Plugin folder:** folder name inside the repo (e.g. `my_plugin`)
3. Click **Sync now**. The Art Matrix screen displays progress and shows `Synced N files / Press RESET` when complete.
4. Press **RESET** to reload the updated plugin.

## Notes

- Uses atomic `.part` → rename writes so interrupted downloads won't corrupt existing files.
- Never overwrites `config.json`, `spotify_tokens.json`, or `history.json`.
- Works with public GitHub repositories only (no tokens or secrets stored on the device).