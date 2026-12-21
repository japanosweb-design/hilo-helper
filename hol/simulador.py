"""Janela que imita o celular espelhado, para testar o ajudante sem o celular.

Mostra os prints da pasta exemplos/ em sequência, numa janela chamada "MADFUT (simulador)".
Com o ajudante aberto ao lado (iniciar.bat), ele deve ler cada rodada como se fosse o espelhamento.

Uso:  python -m hol.simulador [--intervalo 6] [--altura 900] [--segundos 0]
"""
from __future__ import annotations

import argparse
import base64
import sys
from pathlib import Path

import cv2

from . import captura

RAIZ = Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Simula a janela do celular com prints salvos.")
    ap.add_argument("--pasta", default=str(RAIZ / "exemplos"))
    ap.add_argument("--intervalo", type=float, default=6.0, help="segundos em cada print")
    ap.add_argument("--altura", type=int, default=900, help="altura da janela em pixels")
    ap.add_argument("--segundos", type=float, default=0.0, help="fecha sozinho depois desse tempo (0 = não fecha)")
    ap.add_argument("--titulo", default="MADFUT (simulador)")
    a = ap.parse_args(argv)

    arquivos = sorted(p for p in Path(a.pasta).glob("*") if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    if not arquivos:
        print(f"nenhum print em {a.pasta}")
        return 2

    captura._preparar_dpi()
    import tkinter as tk
    raiz = tk.Tk()
    raiz.title(a.titulo)
    raiz.configure(bg="black")
    raiz.resizable(False, False)
    altura = max(400, min(a.altura, raiz.winfo_screenheight() - 120))

    fotos = []
    for arq in arquivos:
        img = cv2.imread(str(arq))
        if img is None:
            continue
        f = altura / img.shape[0]
        img = cv2.resize(img, (round(img.shape[1] * f), altura), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", img)
        if ok:
            fotos.append((arq.name, tk.PhotoImage(data=base64.b64encode(buf.tobytes()))))
    if not fotos:
        print("não consegui abrir os prints")
        return 2

    largura = fotos[0][1].width()
    x = max(0, min(raiz.winfo_screenwidth() - largura - 20, int(raiz.winfo_screenwidth() * 0.42)))
    raiz.geometry(f"+{x}+10")
    quadro = tk.Label(raiz, bd=0, bg="black")
    quadro.pack()
    estado = {"i": -1}

    def proximo():
        estado["i"] = (estado["i"] + 1) % len(fotos)
        nome, foto = fotos[estado["i"]]
        quadro.config(image=foto)
        print("mostrando", nome, flush=True)
        raiz.after(int(a.intervalo * 1000), proximo)

    raiz.bind("<Escape>", lambda _=None: raiz.destroy())
    if a.segundos > 0:
        raiz.after(int(a.segundos * 1000), raiz.destroy)
    proximo()
    raiz.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
