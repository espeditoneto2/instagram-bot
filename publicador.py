"""
Hospeda imagens e vídeos no GitHub Pages do próprio repositório (sem Cloudflare R2).

Como funciona:
- Cada arquivo é enviado para a branch "gh-pages".
- O GitHub Pages publica em https://<usuario>.github.io/<repositorio>/<caminho>.
- A branch guarda só os arquivos dos últimos DIAS_GUARDAR dias (não cresce sem limite).

Requisitos (uma vez só):
- Repositório PÚBLICO.
- Settings → Pages → Source: "Deploy from a branch" → branch "gh-pages" / "(root)".
- No workflow: permissions: contents: write  e  GITHUB_TOKEN no env.
"""
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta

import requests

DIAS_GUARDAR = 7


def _git(args, cwd, ocultar=None):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip()
        if ocultar:
            msg = msg.replace(ocultar, "***")
        raise RuntimeError(f"git {args[0]} falhou: {msg[:300]}")
    return r.stdout


def url_base():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if os.environ.get("SITE_BASE"):  # usado só em testes
        return os.environ["SITE_BASE"].rstrip("/")
    dono, nome = repo.split("/", 1)
    return f"https://{dono.lower()}.github.io/{nome}"


def _limpar_antigos(pasta):
    limite = time.time() - DIAS_GUARDAR * 86400
    for raiz, _, arquivos in os.walk(pasta):
        if "/.git" in raiz or raiz.endswith(".git"):
            continue
        for a in arquivos:
            caminho = os.path.join(raiz, a)
            if a in (".nojekyll", "index.html"):
                continue
            # a data vem no nome (AAAA-MM-DD...), mais confiável que a data do arquivo
            base = os.path.basename(a)[:10]
            try:
                if datetime.strptime(base, "%Y-%m-%d").timestamp() < limite:
                    os.remove(caminho)
            except ValueError:
                pass


def publicar_no_site(caminho_local, destino, esperar=True):
    """Envia o arquivo para a gh-pages e devolve o link público."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    remoto = os.environ.get("PUBLICADOR_REMOTE")  # usado só em testes
    if not remoto:
        if not token or not repo:
            raise RuntimeError("GITHUB_TOKEN/GITHUB_REPOSITORY ausentes. Confira o arquivo do workflow.")
        remoto = f"https://x-access-token:{token}@github.com/{repo}.git"

    pasta = tempfile.mkdtemp()
    _git(["init", "-q"], pasta)
    _git(["config", "user.name", "instagram-bot"], pasta)
    _git(["config", "user.email", "bot@users.noreply.github.com"], pasta)
    _git(["remote", "add", "origin", remoto], pasta, ocultar=token)
    try:
        _git(["fetch", "-q", "--depth", "1", "origin", "gh-pages"], pasta, ocultar=token)
        _git(["checkout", "-q", "FETCH_HEAD"], pasta)
    except RuntimeError:
        pass  # primeira vez: a branch ainda não existe

    _limpar_antigos(pasta)
    alvo = os.path.join(pasta, destino)
    os.makedirs(os.path.dirname(alvo), exist_ok=True)
    shutil.copyfile(caminho_local, alvo)
    open(os.path.join(pasta, ".nojekyll"), "w").close()

    # commit único (sem histórico) para a branch não crescer
    _git(["checkout", "-q", "--orphan", "publicar"], pasta)
    _git(["add", "-A"], pasta)
    _git(["commit", "-q", "-m", f"publica {destino}"], pasta)
    _git(["push", "-q", "-f", "origin", "publicar:gh-pages"], pasta, ocultar=token)

    url = f"{url_base()}/{destino}"
    print(f"Arquivo enviado. Link: {url}")
    if esperar:
        esperar_link(url)
    return url


def esperar_link(url, minutos=6):
    """O GitHub Pages leva alguns minutos para publicar. Espera o link responder 200."""
    fim = datetime.now() + timedelta(minutes=minutos)
    ultimo = None
    while datetime.now() < fim:
        try:
            r = requests.head(url, timeout=20, allow_redirects=True)
            ultimo = r.status_code
            if r.status_code == 200:
                print(f"Link no ar (tipo {r.headers.get('Content-Type')}).")
                return
        except requests.RequestException as e:
            ultimo = str(e)[:80]
        time.sleep(15)
    raise RuntimeError(
        f"O link não ficou disponível (último status: {ultimo}). "
        "Confira: repositório público e Settings → Pages → branch 'gh-pages' ativada."
    )
