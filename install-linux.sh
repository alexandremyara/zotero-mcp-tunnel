#!/usr/bin/env bash
set -euo pipefail
umask 077
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[[ -f "$HERE/server.py" ]] || { echo "server.py manquant"; exit 1; }
if ! command -v python3.12 >/dev/null || ! python3.12 -c 'import sys; assert sys.version_info[:2] == (3, 12)' ; then
  echo 'Python 3.12 is required. Install it with venv and development headers; see README.md.' >&2
  exit 1
fi
D="$HOME/zotero-mcp"; C="$HOME/.config/tunnel-client"; B="$HOME/.local/bin"
if [[ -e "$D/server.py" || -e "$D/.env" ]]; then echo "Installation existante : utiliser update.sh"; exit 1; fi
mkdir -p "$D" "$C" "$B" "$HOME/.config/systemd/user"
chmod 700 "$C"
sudo apt-get update
sudo apt-get install -y python3.12-venv python3.12-dev build-essential libcurl4-openssl-dev libssl-dev curl ca-certificates
if ! command -v zotero-snap >/dev/null && ! command -v zotero >/dev/null; then
  echo 'Installe Zotero depuis https://www.zotero.org/download/ ou via ton gestionnaire de paquets, puis connecte ton compte et active son API locale.'
fi
python3.12 -m venv "$D/.venv"
"$D/.venv/bin/python" -m pip install --upgrade pip
"$D/.venv/bin/pip" install -r "$HERE/requirements-v4.txt"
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
cat > "$HOME/.config/systemd/user/zotero-mcp.service" <<'EOF'
[Unit]
Description=Zotero MCP tunnel
[Service]
ExecStart=%h/.local/bin/zotero-mcp
Restart=on-failure
RestartSec=10
[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable zotero-mcp.service
systemctl --user restart zotero-mcp.service
mkdir -p "$HOME/.config/autostart"
if command -v zotero-snap >/dev/null; then zcmd=$(command -v zotero-snap); elif command -v zotero >/dev/null; then zcmd=$(command -v zotero); else zcmd=""; fi
if [[ -n "$zcmd" ]]; then printf "[Desktop Entry]\nType=Application\nName=Zotero\nExec=%s\nTerminal=false\nX-GNOME-Autostart-enabled=true\n" "$zcmd" > "$HOME/.config/autostart/zotero.desktop"; fi
echo 'Vérification : curl http://127.0.0.1:8080/readyz'
echo 'Logs : journalctl --user -u zotero-mcp -f'
echo 'Associe le tunnel à ton plugin ChatGPT : https://chatgpt.com/#settings (Applications, mode développeur).'
echo 'Ouvre Zotero et active la synchronisation. Le démarrage automatique est configuré si Zotero est détecté.'

for i in {1..30}; do if curl --max-time 3 -fsS http://127.0.0.1:8080/readyz >/dev/null; then echo "Tunnel prêt"; exit 0; fi; sleep 2; done
echo "Tunnel non prêt : vérifier les logs" >&2; exit 1
