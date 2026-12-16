#!/usr/bin/env bash
set -euo pipefail
umask 077
D="$HOME/zotero-mcp"; B="$HOME/.local/bin/zotero-mcp"
BACKUP=${1:?Indiquer le dossier de sauvegarde}
[[ -f "$BACKUP/launcher" && -f "$BACKUP/files" && -f "$BACKUP/server.py" && -f "$BACKUP/.env" ]]
if [[ $(uname -s) == Darwin ]]; then launchctl bootout "gui/$(id -u)/org.local.zotero-mcp" 2>/dev/null || true; else systemctl --user stop zotero-mcp.service; fi
while IFS= read -r f; do
 case "$f" in server.py|pdf_manager.py|pdf_security.py|requirements-v4.txt|smoke.py|test_v4_security.py|test_v4_advanced.py) ;; *) exit 1;; esac
 if [[ -f "$BACKUP/$f" ]]; then cp -p "$BACKUP/$f" "$D/$f"; else rm -f "$D/$f"; fi
done < "$BACKUP/files"
cp -p "$BACKUP/.env" "$D/.env"; cp -p "$BACKUP/launcher" "$B"
if [[ $(uname -s) == Darwin ]]; then launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/org.local.zotero-mcp.plist"; else systemctl --user start zotero-mcp.service; fi
for i in {1..30}; do if curl --max-time 3 -fsS http://127.0.0.1:8080/readyz >/dev/null; then echo 'Version précédente restaurée'; exit 0; fi; sleep 2; done
exit 1
