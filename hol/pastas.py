"""Onde ficam os arquivos do programa, os do usuário e as preferências dele."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

INSTALADO = bool(getattr(sys, "frozen", False))             # empacotado pelo PyInstaller
RECURSOS = Path(sys._MEIPASS) if INSTALADO else Path(__file__).resolve().parent.parent
# Instalado, a pasta do programa é trocada a cada versão: o que é do usuário mora fora dela.
USUARIO = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "HiLo Helper" if INSTALADO else RECURSOS
DADOS = USUARIO / "dados"
REGISTROS = USUARIO / "registros"
PREFERENCIAS = USUARIO / "preferencias.json"

PROJETO = json.loads((RECURSOS / "projeto.json").read_text(encoding="utf-8"))


def ler_preferencias() -> dict:
    try:
        lido = json.loads(PREFERENCIAS.read_text(encoding="utf-8"))
        return lido if isinstance(lido, dict) else {}
    except (OSError, ValueError):
        return {}


def gravar_preferencias(**novas):
    USUARIO.mkdir(parents=True, exist_ok=True)
    temp = PREFERENCIAS.with_suffix(".tmp")
    temp.write_text(json.dumps({**ler_preferencias(), **novas}, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(PREFERENCIAS)
