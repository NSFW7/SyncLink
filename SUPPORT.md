# Support

Need help with SyncLink? Start here.

## Before asking

- Check the [README](README.md) and [docs/](docs/) — especially
  [installation.md](docs/installation.md), [usage.md](docs/usage.md), and
  [testing.md](docs/testing.md).
- Search existing issues at https://github.com/NSFW7/SyncLink/issues to see
  whether your question or problem is already covered.
- Make sure both devices are on the same reachable local network (same Wi-Fi,
  or a phone/desktop hotspot) and that TCP port 47821 is reachable. The
  Android app connects by manual IP; UDP discovery is desktop-to-desktop only
  and is often blocked by hotspots.

## Where to ask what

- **Bug reports:** use the *Bug report* issue template. Include device/OS
  versions, exact steps, expected vs. actual result, and redacted logs
  (remove pairing codes and any personal file names/paths you do not want to
  share).
- **Feature requests:** use the *Feature request* template. Describe the user
  problem first. Folder synchronization is preview-and-apply only:
  unattended/background synchronization and auto-apply are not implemented yet
  (see the roadmap in the README); cloud features are out of scope.
- **Questions / how-to:** use the *Question* issue template.
- **Security vulnerabilities:** do **not** open a public issue — follow
  [SECURITY.md](SECURITY.md).

## What to include in every report

- SyncLink version or commit, Android version/device model, desktop OS and
  Python version.
- Whether you used Wi-Fi or a hotspot, and the exact IP/port you connected to
  (redact to the subnet if you prefer, e.g. `192.168.43.x`).
- Whether the desktop ran as GUI or headless (`--serve`), and which folder
  pair name you selected on Android.
- For transfer problems: file size, state shown in the app (e.g. Interrupted
  at 16%), and whether Retry succeeded.

## Response expectations

SyncLink is maintained on a best-effort basis. There is no support SLA. Clear,
reproducible reports with versions and redacted logs get faster answers.
