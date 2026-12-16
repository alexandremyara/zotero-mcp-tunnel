"""Install the official release asset, or reuse a configured executable."""
import json, platform, sys, os, tempfile, zipfile, shutil
from pathlib import Path
from urllib.request import urlopen, Request
import hashlib
config=Path(sys.argv[1]); dest=Path.home()/'.local/opt/zotero-tunnel/tunnel-client-runtime-cloudflared'
if config.exists():
    existing=Path(config.read_text().strip())
    if existing.is_file() and os.access(existing,os.X_OK):
        print('Client existant réutilisé'); sys.exit(0)
osname={'Linux':'linux','Darwin':'darwin'}[platform.system()]
arch={'x86_64':'amd64','AMD64':'amd64','aarch64':'arm64','arm64':'arm64'}[platform.machine()]
try:
    with urlopen(Request('https://api.github.com/repos/openai/tunnel-client/releases/latest',headers={'User-Agent':'zotero-mcp-installer'}),timeout=30) as r: release=json.load(r)
    assets=[a for a in release['assets'] if a['name'].endswith('.zip') and 'runtime-cloudflared' in a['name'] and f'{osname}-{arch}' in a['name']]
    if len(assets)!=1: raise RuntimeError('Archive officielle non identifiée')
    a=assets[0]; dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive=Path(tmp)/'client.zip'
        with urlopen(a['browser_download_url'],timeout=120) as r, archive.open('wb') as f: shutil.copyfileobj(r,f)
        digest=a.get('digest')
        if digest and digest.startswith('sha256:') and hashlib.sha256(archive.read_bytes()).hexdigest()!=digest[7:]: raise RuntimeError('Checksum invalide')
        with zipfile.ZipFile(archive) as z:
            members=[n for n in z.namelist() if Path(n).name==dest.name]
            if len(members)!=1: raise RuntimeError('Binaire non identifié')
            with z.open(members[0]) as r, dest.open('wb') as f: shutil.copyfileobj(r,f)
    dest.chmod(0o700)
except Exception as e:
    print(f'Téléchargement automatique impossible: {e}')
    print('https://developers.openai.com/api/docs/guides/secure-mcp-tunnels')
    existing=Path(input('Chemin du binaire officiel déjà extrait : ').strip()).expanduser().resolve()
    if not existing.is_file() or not os.access(existing,os.X_OK): sys.exit('Binaire invalide')
    dest=existing
config.write_text(str(dest)+'\n'); config.chmod(0o600)
