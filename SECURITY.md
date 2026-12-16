# Security notes

This application uses a locally running MCP server accessed via OpenAI Secure MCP Tunnel. Zotero Web API credentials grant permissions to the selected library. The API key and tunnel credentials **must never** be committed or pasted into an issue, PR, log, or chat.

- Create **your own** Zotero API key and OpenAI tunnel/runtime API key, with the narrowest permissions that allow the features you intend to use.
- The installer expects a Bitwarden **secure note** titled `Zotero-MCP` containing exactly the four `KEY=VALUE` lines documented in the README. It does not contain real credentials.
- The installer writes private `.env` files under `$HOME/zotero-mcp/` and `$HOME/.config/tunnel-client/`; `umask 077` restricts permissions. The update backups also contain a copy of the secret file and must never be published.
- Permanent deletion is off by default (`ZOTERO_ALLOW_PERMANENT_DELETE=0`). Only turn it on after understanding the consequences.
- Downloads are restricted to HTTPS with redirect, DNS and file validation protections; these protections are not a complete security audit.
- The MCP interface exposes write operations; only authorize trusted OpenAI accounts/workspaces for the tunnel.
- Do not use the same tunnel ID on concurrently active machines until routing/failover behavior is verified.
- If a credential is exposed, revoke/rotate the affected key in the issuing service immediately.

Report suspected vulnerabilities privately to the repository maintainer; do not post exploit details or secrets in a public issue.
