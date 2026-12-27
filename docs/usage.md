# Usage

This guide covers the Android ↔ desktop workflow verified on a Samsung
Galaxy S7 (Android 8.0) talking to a Kali Linux desktop.

## 1. Prepare the desktop

1. Start the desktop app (GUI or headless server — see
   [installation.md](installation.md)).
2. Make sure at least one **folder pair** exists. Android transfers use the
   pair's *other* folder: uploads land there, downloads are listed from there.
3. Start the service (TCP 47821) and generate a **one-time pairing code**.
   Share the code privately (read it aloud / type it on the phone). Never post
   it publicly or reuse it.

## 2. Connect and pair (first time)

1. Put the phone and desktop on the same network:
   - Same Wi-Fi router, **or**
   - Phone hotspot with the desktop joined to it, **or**
   - Desktop hotspot (e.g. Linux `nmcli` hotspot) with the phone joined.
2. Find the desktop's IP on that network (e.g. `hostname -I`).
3. On Android, enter that IP and port `47821`, type the one-time code into
   **Pairing code (optional)**, and tap **Connect**.
4. On success the status shows **Connected** with the desktop name and the
   first 8 characters of its device ID. The code field is now disabled.

Subsequent connections need **no code**: leave the field empty and tap
**Connect** — the phone authenticates as an already-trusted device.

> Hotspots often block UDP broadcast discovery. Android always connects by
> manual IP, so this is not a problem; just make sure TCP 47821 is reachable
> (some guest Wi-Fi networks enable client isolation — use a hotspot or a
> private LAN if so).

## 3. Select Android folders

In the **Folders** card, tap **Add Folder** and pick a folder in the system
picker (e.g. `Download` or a dedicated `SyncLink` folder). SyncLink persists
the grant, so the folder stays registered across app restarts:

- **Open** browses the folder (nested folders, sizes, empty/error states).
- **Remove** unregisters it and releases the permission; files are untouched.
- Status shows *Read access granted*, *Permission revoked…*, or
  *Folder unavailable* — re-check happens automatically on load/open.

Folders registered by older (read-only) builds must be removed and re-added
to also grant write access needed for downloads.

## 4. Upload files (Android → desktop)

1. Ensure the phone shows **Connected**.
2. Tap **Upload Files** in the Actions card and pick one or more files in the
   system picker.
3. Choose the desktop folder pair in the dialog.
4. If a file name already exists in that desktop folder, you are asked before
   anything is overwritten — choose **Overwrite** or
   **Skip conflicting files**.
5. Progress appears in the **Transfers** card. **Cancel** stops the upload
   (the desktop discards its partial file); the original phone file is never
   modified.

## 5. Download files (desktop → Android)

1. In the **Transfers** card, choose the destination folder under
   **Download destination**.
2. Tap **Download Files**, choose the desktop folder pair, then the file.
3. If a file with that name already exists in the destination, confirm or
   cancel the overwrite explicitly.
4. The file is written to a temporary SAF document, SHA-256-verified, and only
   then published under its final name. Subfolder structure from the desktop
   is flattened to the file name.

## 6. Interruptions, cancellation, and retry

- **Cancel** a running transfer from its row. Uploads tell the desktop to
  discard the partial; downloads keep the partial temp file for resume.
- **Connection lost** (server stops, Wi-Fi drops, app killed): the transfer
  becomes **Interrupted**. Reconnect (no pairing code needed), then tap
  **Retry** — uploads resume from the desktop-acknowledged offset and
  downloads resume by appending to the existing temp file.
- **Clear completed** removes finished entries from history (and deletes any
  leftover download temp files for cancelled rows).

## 7. Synchronize a folder pair

Stage 6 keeps one registered Android folder and one desktop folder pair in
two-way sync.

1. Connect to the desktop (sections 1–2). Both devices must be on the same
   network.
2. Tap **Sync Now**, choose the desktop folder pair, then the phone folder.
   The phone scans the SAF tree (unchanged files reuse their stored hash) and
   sends the manifest to the desktop.
3. The **Sync preview** shows what would happen: files to send, files to
   receive, deletions, conflicts and skipped entries. Nothing has changed yet.
4. Tap **Apply** to approve transfers/baseline updates, or **Resolve…** first:
   - transfer: *Apply* or *Skip*;
   - conflict: *Keep phone copy*, *Keep desktop copy*, *Keep both*, or *Skip*;
   - deletion: *Confirm delete*, *Restore*, or *Skip*.
5. Transfers run one at a time through the existing verified upload/download
   paths and appear in the Transfers card. Each finished item is acknowledged
   to the desktop, which only then records the new common version.

Safety notes:
- Deletions are never silent. Desktop-originated deletions require explicit confirmation.
- Android-side absence is fail-closed: a missing SAF listing/manifest entry is **not** treated as proof of deletion and does not delete desktop files.
- Android-originated deletion propagation is deferred (not enabled in v0.6.1).
- 20 or more proposed deletions block the plan, and a file that changed after the preview is marked stale instead of overwritten.
- Desktop subfolders are recreated on the phone during sync.

If the desktop folder changes while you are connected, it may send a hint to
the phone; run **Sync Now** to see the new preview. There is no background
auto-apply yet.

## 8. Disconnecting

Tap **Disconnect**. Disconnecting mid-transfer interrupts it safely (see
above); reconnect and retry to resume.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| “Could not reach the desktop server” | Same network? Desktop IP correct? Service running on 47821? Firewall/router client isolation? |
| Pairing rejected | Code expired/ mistyped? Generate a fresh code on the desktop and retry. Codes are single-use. |
| “Destination folder is not writable” | Remove and re-add the Android folder so write access is granted. |
| Transfer stuck at Verifying | Large files are hashed on both devices; wait. Cancel is still available. |
| Download fails integrity check | The temp file is discarded and nothing is published; retry the download. |
