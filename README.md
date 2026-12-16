# Zotero MCP Server v4

A personal, self-hosted **Zotero MCP server with 26 tools** accessible to ChatGPT through **OpenAI Secure MCP Tunnel**. Supports bibliographic search and management, collections, notes, tags, downloading and reading PDFs. Linux and macOS installers use the **Bitwarden CLI** to keep API credentials out of the repository.

> **Status:** Linux reinstallation validated on Ubuntu 22.04 with Python 3.12 and Zotero Snap 10.0.10, including reboot and end-to-end MCP operations. A pristine Ubuntu installation, macOS and simultaneous tunnel clients remain unverified. Review the scripts before running them. This is a community project and is not an official Zotero, Bitwarden, Cloudflare, or OpenAI release.

## Architecture

```text
ChatGPT / MCP client
        |   OpenAI Secure MCP Tunnel (outbound HTTPS)
        v
openai/tunnel-client-runtime-cloudflared (user service)
        |   stdio
        v
server.py (Python MCP, 26 tools)
        |                       |
        v                       v
Zotero Desktop local API   Zotero Web API
(local metadata / PDFs)    (cloud fallback / writes)
```

The runtime named **`tunnel-client-runtime-cloudflared`** is an official component of [OpenAI's `tunnel-client` project](https://github.com/openai/tunnel-client/releases), **not** a standalone Cloudflare server you need to run yourself. **The installer attempts to download the matching official release automatically.** If the download cannot be verified or completed, it asks you to provide the path to the official binary manually. See [OpenAI Secure MCP Tunnel documentation](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

## Prerequisites

1. A local Zotero Desktop installation and a Zotero account, signed in and syncing. In Zotero's **Settings → Advanced**, enable **Allow other applications on this computer to communicate with Zotero** (wording may vary by version). Its local API is typically at `http://127.0.0.1:23119`.
2. A [Zotero Web API key](https://www.zotero.org/settings/keys/new) with suitable read/write permissions for your Zotero library, and your numeric Zotero user ID. Never reuse someone else's ID/key.
3. An OpenAI account/workspace with Secure MCP Tunnel access: create your **own** tunnel and obtain its **tunnel ID** and **runtime API key** with **Tunnels Read + Use** permissions. Refer to the [official setup instructions](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) for current UI steps and eligibility.
4. [Bitwarden CLI (`bw`)](https://bitwarden.com/help/cli/) installed and a Bitwarden account. The installer supports Bitwarden `.com` and `.eu`. You may install the CLI via the [official instructions](https://bitwarden.com/help/cli/); one supported method is `npm install -g @bitwarden/cli` when Node/npm is installed.
5. Ubuntu/Debian with `sudo` and Python 3.12 with venv and development headers, or macOS with [Homebrew](https://brew.sh/). The install scripts install Python packages and system prerequisites. An internet connection is required.

## Step 1 — Store your own credentials in Bitwarden

In your personal Bitwarden vault, create a **Secure Note** with the exact title **`Zotero-MCP`**. Its *Notes* field must contain **exactly one `KEY=VALUE` line for each of the following** (replace all placeholders with **your own credentials**):

```dotenv
ZOTERO_USER_ID=YOUR_NUMERIC_ZOTERO_USER_ID
ZOTERO_API_KEY=YOUR_ZOTERO_API_KEY
CONTROL_PLANE_TUNNEL_ID=YOUR_OPENAI_TUNNEL_ID
CONTROL_PLANE_API_KEY=YOUR_OPENAI_TUNNEL_RUNTIME_KEY
```

Use the fields exactly as written, without surrounding quotes, spaces or extra punctuation. **Do not commit this filled note or local `.env` files to GitHub.** The tracked `.env.example` contains placeholders only. The optional `UNPAYWALL_EMAIL` is collected separately by the installer.

## Step 2 — Install

On Linux, Python 3.12 is required by the tested dependency set. On Ubuntu 22.04, Python 3.10 is insufficient for the pinned PyMuPDF 2.2 package. If Python 3.12 is not available from your distribution, Ubuntu users may choose the third-party Deadsnakes PPA:

```bash
sudo apt install -y software-properties-common
sudo add-apt-repository ppa:deadsnakes/ppa
sudo apt update
sudo apt install -y python3.12 python3.12-venv python3.12-dev
```

The installer does not add third-party repositories or replace the system Python. On other distributions, obtain Python 3.12 and its development packages using the appropriate package source.

```bash
# Clone the public repository.
git clone https://github.com/alexandremyara/zotero-mcp-tunnel.git
cd zotero-mcp-tunnel

# Ubuntu / Debian
bash install-linux.sh

# macOS: run this instead (requires Homebrew)
# bash install-macos.sh
```

The script installs Python dependencies, unlocks your Bitwarden vault interactively, reads the secure note, creates local private `.env` files, downloads the official OpenAI tunnel client if possible, and registers a user service. It **refuses to overwrite an existing installation**. It does **not** publish your credentials or your Zotero library.

**Important:** If a fresh installation fails partway, files may already exist under `~/zotero-mcp` or `~/.config/tunnel-client`. Inspect the logs and partial state before retrying; do not delete private files indiscriminately.

### Linux service

```bash
systemctl --user status zotero-mcp.service
curl -fsS http://127.0.0.1:8080/readyz
journalctl --user -u zotero-mcp.service -n 50 --no-pager
# Stop / restart as needed:
systemctl --user stop zotero-mcp.service
systemctl --user start zotero-mcp.service
```

The service starts automatically with the user's systemd session when enabled. Closing the terminal does not stop it. A stopped/offline computer cannot serve its local Zotero instance, though the Zotero Web API is accessible from other machines.

### macOS service

The installer registers a `launchd` LaunchAgent, and Zotero can be added to **System Settings → General → Login Items**. Inspect service status using:

```bash
launchctl print "gui/$(id -u)/org.local.zotero-mcp"
tail -n 50 ~/Library/Logs/ZoteroMCP/stderr.log
```

## Step 3 — Connect ChatGPT

Open the current ChatGPT app/connector configuration, enable the necessary developer/connector controls if available, and select your **own existing Secure MCP Tunnel** for the local MCP server. The exact UI and access requirements can change; consult the [OpenAI guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). You should see 26 MCP tools after a successful connection. A healthy `/readyz` endpoint checks the tunnel client, not every Zotero operation; use the MCP health-check tool to verify local and remote Zotero APIs.

## PDFs and limitations

- PDF downloads require HTTPS, use DNS/IP and redirect checks, and validate article identity against available title/DOI metadata. Rejections must be reviewed manually, not bypassed by falsifying article metadata.
- Default maximum PDF size: 100 MiB. PDF reading is bounded to 20 pages and 30,000 characters per call. No OCR.
- Read locally first when possible, with Zotero cloud fallback; remote writes require an API key with sufficient library and storage permissions.
- Permanent deletion is **disabled by default** (`ZOTERO_ALLOW_PERMANENT_DELETE=0`).
- Upload idempotency is designed for normal sequential use, not distributed concurrency across several computers. Simultaneous clients using the same tunnel ID and multi-machine PDF uploads have **not** been validated.
- Storage space and file attachment quota depend on your Zotero account.

## Update and rollback

To update an **existing** installed server from a fresh repository checkout:

```bash
bash update.sh
```

The updater preserves credentials and stores a local backup. If it reports a backup path, keep it: it may contain private `.env` files. For manual rollback:

```bash
bash rollback.sh ~/zotero-mcp/backup-v4.REPLACE_WITH_REAL_DIRECTORY
```

The update and manual rollback were tested on the original Ubuntu installation; automated rollback following every possible failure was not. Do not remove old environments/backups while they may be needed.

## Validation record — 2026-12-16

- Ubuntu 22.04: reinstallation from GitHub after removal of the previous service and configuration; existing system dependencies were retained.
- Python 3.10 failed to resolve PyMuPDF 2.2; Python 3.12 installed the pinned dependencies successfully.
- Bitwarden EU login, secure-note retrieval, 16 automated tests, MCP smoke test and tunnel startup passed.
- After correcting desktop autostart to use the absolute Zotero executable path, a reboot confirmed automatic startup of Zotero and MCP, with both APIs reachable from ChatGPT.
- Temporary-item creation, metadata and tag updates, note creation, arXiv PDF attachment (15 pages), remote and local PDF extraction, and trash operation passed. Local PDF access initially failed before synchronization; remote fallback succeeded. The original active library count was restored. The attachment reused existing remote storage, so a fresh binary upload was not demonstrated in this run.
- The server logged validation warnings for `server/discover`; ordinary tool calls succeeded. Protocol compatibility remains to be investigated.
- Pending: pristine Linux installation, macOS installation, simultaneous clients and full rerun of the final installer revision.

## Development and tests

`server.py`, `pdf_manager.py`, and `pdf_security.py` implement the MCP service. The scripts `test_v4_security.py`, `test_v4_advanced.py` and `smoke.py` test security guards and basic metadata/tool availability. The tests do **not** constitute a penetration test. Run only after installing dependencies:

```bash
python -m unittest -v test_v4_security test_v4_advanced
python smoke.py
for script in install-linux.sh install-macos.sh update.sh rollback.sh; do
  bash -n "$script" || exit 1
done
```

## Distribution scope

This repository makes source code and a self-hosted installer available. **Secure MCP Tunnel is intended for private MCP connections**, not the publication of a single shared public plugin for all ChatGPT users. Every user must configure their own Zotero account, OpenAI tunnel, and Bitwarden credentials. See the [official limitation](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

## Privacy and security

This is self-hosted code; nevertheless, an MCP client with write permission can modify your Zotero library. Limit trusted clients and scope API keys appropriately. Do not share your Bitwarden session token or credentials. Read [SECURITY.md](SECURITY.md) and never commit generated `.env` files, backups, runtime files, or logs.

## Official documentation

- [Zotero API](https://www.zotero.org/support/dev/web_api/v3/start)
- [Bitwarden CLI](https://bitwarden.com/help/cli/)
- [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
- [OpenAI tunnel-client releases](https://github.com/openai/tunnel-client/releases)
