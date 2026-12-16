#!/usr/bin/env bash
set -euo pipefail
umask 077
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
D="$HOME/zotero-mcp"
B="$HOME/.local/bin/zotero-mcp"
[[ -f "$D/server.py" && -x "$D/.venv/bin/python" && -f "$D/.env" && -f "$B" ]] || { echo 'Installation existante requise'; exit 1; }
LOCK="$D/.update-lock"
mkdir "$LOCK" || { echo 'Mise à jour déjà en cours'; exit 1; }
BACKUP=$(mktemp -d "$D/backup-v4.XXXXXXXX")
ENV=$(mktemp -d "$D/venv-v4.XXXXXXXX")
FILES=(server.py pdf_manager.py pdf_security.py requirements-v4.txt smoke.py test_v4_security.py test_v4_advanced.py)
changed=0
stop(){ if [[ $(uname -s) == Darwin ]]; then launchctl bootout "gui/$(id -u)/org.local.zotero-mcp"; else systemctl --user stop zotero-mcp.service; fi; }
start(){ if [[ $(uname -s) == Darwin ]]; then launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/org.local.zotero-mcp.plist"; else systemctl --user start zotero-mcp.service; fi; }
finish(){ rc=$?; trap - EXIT; if [[ $rc != 0 && $changed == 1 ]]; then echo 'Échec : restauration de la version précédente' >&2; bash "$HERE/rollback.sh" "$BACKUP" || echo "Rollback incomplet : $BACKUP" >&2; fi; rmdir "$LOCK"; exit "$rc"; }
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for f in "${FILES[@]}" .env; do if [[ -f "$D/$f" ]]; then cp -p "$D/$f" "$BACKUP/$f"; fi; done
cp -p "$B" "$BACKUP/launcher"
printf '%s\n' "${FILES[@]}" > "$BACKUP/files"
"$D/.venv/bin/python" -m venv "$ENV"
"$ENV/bin/python" -m pip install -r "$HERE/requirements-v4.txt"
"$ENV/bin/python" -m pip check
STAGE="$BACKUP/stage"; mkdir "$STAGE"
for f in "${FILES[@]}"; do cp "$HERE/$f" "$STAGE/"; done
cp "$D/.env" "$STAGE/.env"
(cd "$STAGE"; "$ENV/bin/python" -m unittest -v test_v4_security test_v4_advanced; "$ENV/bin/python" smoke.py)
changed=1
stop
for f in "${FILES[@]}"; do cp "$STAGE/$f" "$D/$f"; done
# Keep the old venv intact. Only change the launcher interpreter path.
"$ENV/bin/python" - "$B" "$ENV" <<'PY'
import sys,re,pathlib
p=pathlib.Path(sys.argv[1]); s=p.read_text(); s,n=re.subn(r'\$HOME/zotero-mcp/(?:\.venv|venv-v4\.[A-Za-z0-9]+)/bin/python',lambda m:'$HOME/zotero-mcp/'+pathlib.Path(sys.argv[2]).name+'/bin/python',s)
if n!=1: raise SystemExit('Launcher non reconnu')
p.write_text(s)
PY
start
if [[ $(uname -s) != Darwin ]]; then systemctl --user is-active --quiet zotero-mcp.service; fi
for i in {1..30}; do if curl --max-time 3 -fsS http://127.0.0.1:8080/readyz >/dev/null; then "$ENV/bin/python" "$D/smoke.py"; changed=0; echo "V4 prête. Sauvegarde : $BACKUP"; exit 0; fi; sleep 2; done
exit 1
