# Deploy Gaze on a personal Linux server

The server needs Docker, the Docker Compose plugin, and an interactive terminal. The installer handles the management Python runtime. Your domain, TLS certificate, and reverse proxy remain under your control.

Run this single command over SSH:

```sh
curl -fsSL https://raw.githubusercontent.com/shamukhametovrk/Gaze/main/deploy/install.sh | sudo bash
```

The installer asks for a local port and a 15–128 character initial password. It binds the web interface and API only to `127.0.0.1:<port>`, verifies both responses, and prints the address to use as your reverse proxy upstream. The password prompt is hidden; the one-time bootstrap password is removed from configuration and container metadata after the account is created. The installer leaves existing account data untouched when run again.

After installation, use `gaze help` for command syntax. Common commands are `gaze status`, `gaze stop`, `gaze start`, `gaze port`, `gaze reset-password`, `gaze backup [PATH]`, `gaze restore PATH`, and `gaze update`. `gaze uninstall` retains data and backups for reinstallation; `gaze destroy` asks for a confirmation phrase and removes local Gaze data. Both commands describe their effects before acting.

Backups use a separate password and contain a verified encrypted archive of the SQLite account database, a native ClickHouse backup, configuration, and version metadata. Gaze briefly pauses API writes for the two snapshots, then resumes before encrypting the archive. Keep a backup copy off the server. `gaze restore` validates the chosen archive, asks for confirmation, and creates a safety backup before replacement.

`gaze update` reads stable GitHub Releases and requires a release manifest with immutable image digests and a SHA256-verified management bundle. It stages the bundle and both images before creating a backup, then updates the CLI, Compose file, and services together. The GHCR package `gaze-api` must be public so a server can pull its pinned image without GitHub credentials; package visibility is a one-time repository-owner setting because the release workflow's `GITHUB_TOKEN` cannot grant anonymous package access. Initial installation downloads the `main` branch installer and source until a first tagged release is published.
