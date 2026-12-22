"""Tudo que o app busca na internet: versão nova do programa, cartas novas e os links de ajuda.

Só leitura de endereços públicos do GitHub: não há token nem credencial aqui.
"""
from __future__ import annotations

import ctypes
import hashlib
import io
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote, urlencode

from . import VERSAO, textos
from .pastas import DADOS, INSTALADO, PROJETO, RECURSOS

REPO = PROJETO["REPO"]
PAGINA_DOWNLOAD = f"https://github.com/{REPO}/releases/latest"
INSTALADOR = "HiLo-Helper-Setup.exe"
CARTAS_URL = f"https://github.com/{REPO}/releases/download/cards/"       # Release fixa, só de dados
AGENTE = f"HiLo-Helper/{VERSAO} (+https://github.com/{REPO})"


def contexto_ssl() -> ssl.SSLContext:
    """Certificados do sistema + os do certifi: o Python no Windows só enxerga as raízes que o sistema já usou."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def _abrir(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(req, timeout=timeout, context=contexto_ssl()) as r:
        return r.read()


def _conferir(dados: bytes, sha256: str):
    if hashlib.sha256(dados).hexdigest() != sha256.lower():
        raise ValueError("o arquivo baixado não confere (sha256)")


# ------------------------------------------------------------------ programa
def numeros(versao: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", versao)[:3])


def programa_novo() -> dict | None:
    """{"versao", "url", "sha256"} da última Release, ou None se esta já é a mais nova."""
    r = json.loads(_abrir(f"https://api.github.com/repos/{REPO}/releases/latest", 10))
    if numeros(r["tag_name"]) <= numeros(VERSAO):
        return None
    arq = next((a for a in r.get("assets", []) if a["name"] == INSTALADOR), {})
    return {"versao": r["tag_name"].lstrip("v"), "url": arq.get("browser_download_url", ""),
            "sha256": (arq.get("digest") or "").removeprefix("sha256:")}


def atualiza_sozinho(novo: dict) -> bool:
    """Só o app instalado no Windows troca a si mesmo; nos outros casos abrimos a página de download."""
    return INSTALADO and sys.platform.startswith("win") and bool(novo["url"] and novo["sha256"])


def instalar_programa(novo: dict):
    """Baixa, confere e dispara o instalador. Quem chama fecha o app logo depois; o instalador o reabre."""
    dados = _abrir(novo["url"], 300)
    _conferir(dados, novo["sha256"])
    exe = Path(tempfile.mkdtemp(prefix="hilo-")) / INSTALADOR
    exe.write_bytes(dados)
    # sem estas duas linhas o instalador e o app que ele reabre herdariam o ambiente e as DLLs desta versão
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen([str(exe), "/SILENT", "/NORESTART"], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


# -------------------------------------------------------------------- cartas
def _ler_info(pasta: Path) -> dict:
    try:
        return json.loads((pasta / "cards.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cartas_locais() -> bool:
    """Base montada nesta máquina com  python -m hol.dados  (desenvolvimento): nunca é trocada."""
    return (DADOS / "cartas.json").exists() and not (DADOS / "cards.json").exists()


def _renomear(de: Path, para: Path):
    """O antivírus segura por instantes os arquivos recém-gravados e o Windows nega a troca: insiste por uns 5 s."""
    for resta in range(25, -1, -1):
        try:
            return de.rename(para)
        except PermissionError:
            if not resta:
                raise
            time.sleep(0.2)


def instalar_cartas(pacote: bytes, info: dict):
    """Confere e troca a pasta inteira de uma vez; se algo falhar, a base antiga continua no lugar."""
    _conferir(pacote, info["sha256"])
    novo, velho = DADOS.with_name("dados.novo"), DADOS.with_name("dados.velho")
    for p in (novo, velho):
        shutil.rmtree(p, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(pacote)) as z:
        z.extractall(novo)
    json.loads((novo / "cartas.json").read_text(encoding="utf-8"))["cartas"][0]
    (novo / "cards.json").write_text(json.dumps(info), encoding="utf-8")
    if DADOS.exists():
        _renomear(DADOS, velho)
    try:
        _renomear(novo, DADOS)
    except OSError:
        if velho.exists():
            _renomear(velho, DADOS)
        raise
    shutil.rmtree(velho, ignore_errors=True)


def cartas_do_instalador() -> bool:
    """Usa o pacote que veio junto com o programa se ele for mais novo que o que está na pasta."""
    info = _ler_info(RECURSOS / "cartas")
    if not info or cartas_locais() or info["versao"] <= _ler_info(DADOS).get("versao", ""):
        return False
    instalar_cartas((RECURSOS / "cartas" / "cards.zip").read_bytes(), info)
    return True


def cartas_novas(timeout: float = 5) -> dict | None:
    if cartas_locais():
        return None
    info = json.loads(_abrir(CARTAS_URL + "cards.json", timeout))
    return info if info["versao"] > _ler_info(DADOS).get("versao", "") else None


def baixar_cartas(info: dict):
    instalar_cartas(_abrir(CARTAS_URL + "cards.zip", 120), info)


# --------------------------------------------------------------------- ajuda
def sistema() -> str:
    return f"{platform.system()} {platform.release()} ({platform.version()})"


desconhecidas = ()          # últimas dicas não reconhecidas, só em memória: ((campo, valor), nome, nota, corte)


def anotar_desconhecida(campo: str, valor, nome: str, nota: float, corte: float):
    """Guarda o melhor candidato de uma dica que ficou abaixo do corte: as 3 últimas, sem repetir."""
    global desconhecidas                # troca a tupla inteira: a janela lê isto de outra thread
    outras = [d for d in desconhecidas if d[0] != (campo, valor)]
    desconhecidas = (*outras[-2:], ((campo, valor), nome, nota, corte))


def _detalhes() -> str:
    texto = textos.t("bug.modelo")
    if desconhecidas:
        texto = texto.rstrip("\n") + "\n\n" + textos.t("bug.dicas") + "".join(
            f"\n- {textos.t(f'campo.{campo}')}: {nome} ({valor}), {nota:.3f} / {corte:.3f}"
            for (campo, valor), nome, nota, corte in desconhecidas)
    return texto


def url_issue() -> str:
    """Issue nova já preenchida. Os nomes dos campos são os ids de .github/ISSUE_TEMPLATE/bug_*.yml."""
    return f"https://github.com/{REPO}/issues/new?" + urlencode({
        "template": f"bug_{textos.idioma}.yml", "title": "[Bug] ", "version": VERSAO, "os": sistema(),
        "language": textos.IDIOMAS[textos.idioma], "details": _detalhes()}, quote_via=quote)


def url_formulario() -> str:
    """Formulário anônimo (ex.: link pré-preenchido do Google Forms) com {version}, {os} e {language} no lugar das respostas."""
    url = PROJETO["BUG_FORM_URL"]
    for campo, valor in (("version", VERSAO), ("os", sistema()), ("language", textos.IDIOMAS[textos.idioma])):
        url = url.replace("{" + campo + "}", quote(valor, safe=""))
    return url
