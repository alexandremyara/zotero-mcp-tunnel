#!/usr/bin/env bash
set -euo pipefail
umask 077
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[[ -f "$HERE/server.py" ]] || { echo "server.py manquant"; exit 1; }
D="$HOME/zotero-mcp"; C="$HOME/.config/tunnel-client"; B="$HOME/.local/bin"
[[ "$(uname -s)" == Darwin ]] || { echo 'Ce script nécessite macOS.'; exit 1; }
if [[ -e "$D/server.py" || -e "$D/.env" ]]; then echo "Installation existante : utiliser update.sh"; exit 1; fi
mkdir -p "$D" "$C" "$B" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs/ZoteroMCP"
chmod 700 "$C"
ARCH=$(uname -m)
case "$ARCH" in arm64) echo 'Mac Apple Silicon : choisir le client Darwin arm64.';; x86_64) echo 'Mac Intel : choisir le client Darwin amd64/x86_64.';; *) echo 'Architecture non reconnue'; exit 1;; esac
if ! command -v brew >/dev/null; then
  for brew_path in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [[ -x "$brew_path" ]]; then eval "$("$brew_path" shellenv)"; break; fi
  done
fi
if ! command -v brew >/dev/null; then
  echo 'Installer Homebrew : https://brew.sh/ (installation officielle requise), puis relancer ce script.'
  exit 1
fi
brew install python@3.12 curl openssl@3
export PYCURL_SSL_LIBRARY=openssl
export PYCURL_CURL_CONFIG="$(brew --prefix curl)/bin/curl-config"
if [[ ! -d /Applications/Zotero.app && ! -d "$HOME/Applications/Zotero.app" ]]; then
  brew install --cask zotero
fi
echo 'Ouvre Zotero, connecte ton compte, active la synchronisation et autorise les applications locales dans les paramètres avancés.'
open -a Zotero
"$(brew --prefix python@3.12)/bin/python3.12" -m venv "$D/.venv"
"$D/.venv/bin/python" -m pip install -r "$HERE/requirements-v4.txt"
# Récupération des secrets sans exécuter le contenu de la note.
if ! command -v bw >/dev/null; then
  echo 'Installe Bitwarden CLI : https://bitwarden.com/help/cli/'
  exit 1
fi
unset BW_SESSION
read -rp 'Serveur Bitwarden (eu/com) [com] : ' region
case "${region:-com}" in eu) bw config server https://vault.bitwarden.eu >/dev/null;; com) bw config server https://vault.bitwarden.com >/dev/null;; *) exit 1;; esac
if [[ "$(bw status | "$D/.venv/bin/python" -c 'import json,sys; print(json.load(sys.stdin)["status"])')" == unauthenticated ]]; then
  bw login >/dev/null
  bw lock >/dev/null
fi
BW_SESSION=$(bw unlock --raw)
export BW_SESSION
trap 'bw lock >/dev/null 2>&1 || true; unset BW_SESSION' EXIT
bw sync >/dev/null
bw get notes Zotero-MCP | "$D/.venv/bin/python" -c '
import sys, pathlib, re, os, shlex, tempfile
keys = ("ZOTERO_USER_ID", "ZOTERO_API_KEY", "CONTROL_PLANE_TUNNEL_ID", "CONTROL_PLANE_API_KEY")
d = {}
for line in sys.stdin.read().splitlines():
    k, sep, v = line.partition("=")
    if k in keys and sep:
        if k in d: sys.exit("Variable dupliquée dans la note")
        d[k] = v.strip()
if set(d) != set(keys) or not re.fullmatch(r"[0-9]+", d[keys[0]]) or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", d[k]) for k in keys[1:]):
    sys.exit("Note Zotero-MCP incomplète ou valeurs invalides")
for path, content in [(pathlib.Path(sys.argv[1])/".env", "".join(k+"="+d[k]+"\n" for k in keys[:2])), (pathlib.Path(sys.argv[2])/".env", "".join("export "+k+"="+shlex.quote(d[k])+"\n" for k in keys[2:]))]:
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd,"w") as f: f.write(content)
    os.replace(tmp,path)
' "$D" "$C"
bw lock >/dev/null
unset BW_SESSION
trap - EXIT
echo 'Identifiants récupérés depuis Bitwarden.'
read -rp 'Email Unpaywall (facultatif) : ' email
if [[ -n "$email" ]]; then
  [[ "$email" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || { echo 'Email invalide'; exit 1; }
  printf 'UNPAYWALL_EMAIL=%s\n' "$email" >> "$D/.env"
fi
printf 'ZOTERO_ALLOW_PERMANENT_DELETE=0\n' >> "$D/.env"


if [[ -f "$D/server.py" ]]; then cp "$D/server.py" "$D/server.py.backup.$(date +%s)"; fi
for f in server.py pdf_manager.py pdf_security.py requirements-v4.txt smoke.py test_v4_security.py test_v4_advanced.py; do cp "$HERE/$f" "$D/$f"; done
(cd "$D"; .venv/bin/python -m unittest -v test_v4_security test_v4_advanced; .venv/bin/python smoke.py)
"$D/.venv/bin/python" -m py_compile "$D/server.py"
"$D/.venv/bin/python" "$HERE/download_tunnel.py" "$C/binary-path"
cat > "$B/zotero-mcp" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
source "$HOME/.config/tunnel-client/.env"
read -r binary < "$HOME/.config/tunnel-client/binary-path"
cd "$(dirname "$binary")"
exec "$binary" run --mcp.command "command=$HOME/zotero-mcp/.venv/bin/python $HOME/zotero-mcp/server.py,channel=main"
EOF
chmod 700 "$B/zotero-mcp"
# LaunchAgent utilisateur : démarrage à la connexion, sans terminal.
PLIST="$HOME/Library/LaunchAgents/org.local.zotero-mcp.plist"
LABEL=org.local.zotero-mcp
"$D/.venv/bin/python" - "$PLIST" "$B/zotero-mcp" "$HOME/Library/Logs/ZoteroMCP" <<'PYPLIST'
import plistlib, sys
from pathlib import Path
p, executable, logs = sys.argv[1:]
with open(p, 'wb') as f:
    plistlib.dump(dict(Label='org.local.zotero-mcp', ProgramArguments=['/bin/bash', executable], RunAtLoad=True, KeepAlive=True, ThrottleInterval=10, StandardOutPath=str(Path(logs)/'stdout.log'), StandardErrorPath=str(Path(logs)/'stderr.log')), f)
PYPLIST
plutil -lint "$PLIST"
DOMAIN="gui/$(id -u)"
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"
launchctl enable "$DOMAIN/$LABEL"
echo 'Vérification : curl http://127.0.0.1:8080/readyz'
echo 'Statut : launchctl print gui/$(id -u)/org.local.zotero-mcp'
echo 'Logs : tail -f ~/Library/Logs/ZoteroMCP/stderr.log'
echo 'Associe le tunnel à ton plugin ChatGPT : https://chatgpt.com/#settings (Applications, mode développeur).'
echo 'Pour ouvrir Zotero automatiquement : Réglages Système > Général > Ouverture et extensions > Ouvrir à la connexion > ajouter Zotero.'
echo 'Si un tunnel manuel tourne déjà, arrête-le pour éviter un conflit sur le port 8080.'

for i in {1..30}; do if curl --max-time 3 -fsS http://127.0.0.1:8080/readyz >/dev/null; then echo "Tunnel prêt"; exit 0; fi; sleep 2; done
echo "Tunnel non prêt : vérifier les logs" >&2; exit 1
