"""A página com os números de todas as runs terminadas com o app (registros/runs.csv)."""
from __future__ import annotations

import tkinter as tk
from datetime import datetime

from .painel import DISCO_VAZIO, FRACO, LINK, MARCO, TINTA, duracao, milhar
from .textos import t as txt
from .tutorial import FUNDO, Botao

LARG, RECENTES = 460, 8


def resumir(runs: list) -> dict:
    """Totais e médias. Runs antigas não têm certezas, riscos, pulos e tempo: ficam fora dessas somas."""
    soma = lambda campo: sum(r[campo] for r in runs if r[campo] is not None)
    seqs = [r["sequencia"] for r in runs]
    return {"runs": len(runs), "pontos": soma("pontos"), "tempo": soma("segundos"),
            "media": sum(seqs) / len(runs) if runs else 0.0, "melhor": max(seqs, default=0),
            "por_run": round(soma("pontos") / len(runs)) if runs else 0,
            "certezas": soma("certezas"), "riscos": soma("riscos"), "pulos": soma("pulos"),
            "estimadas": sum(bool(r["estimado"]) for r in runs), "boas": sum(s >= MARCO for s in seqs), "sufoco": min((r["sufoco"] for r in runs if r["sufoco"] is not None), default=None)}


def decimal(v: float) -> str:
    return f"{v:.1f}".replace(".", "," if txt("milhar") == "." else ".")


class Estatisticas:
    def __init__(self, painel):
        self.painel = painel
        px, r = painel.px, painel.raiz
        self.janela = j = tk.Toplevel(r, bg=FUNDO)
        j.resizable(False, False)
        j.attributes("-topmost", True)
        self.corpo = tk.Frame(j, bg=FUNDO)
        self.corpo.pack(fill="both", padx=px(24), pady=(px(16), px(8)))
        self.b_fechar = Botao(painel, j, self.fechar, principal=True)
        self.b_fechar.pack(side="right", padx=px(24), pady=(px(4), px(18)))
        j.protocol("WM_DELETE_WINDOW", self.fechar)
        j.bind("<Escape>", lambda _: self.fechar())
        x = max(0, min(r.winfo_x() + px(424), j.winfo_screenwidth() - px(LARG + 16)))
        j.geometry(f"+{x}+{r.winfo_y()}")
        self.mostrar()
        self.b_fechar.focus_set()

    def _texto(self, pai, texto, tam, familia="Segoe UI", cor=TINTA, **k):
        return tk.Label(pai, text=texto, bg=FUNDO, fg=cor, font=self.painel.fonte(tam, familia), **k)

    def mostrar(self):
        """Monta do zero: ao abrir, ao terminar uma run e ao trocar o idioma."""
        px, corpo = self.painel.px, self.corpo
        for w in corpo.winfo_children():
            w.destroy()
        self.janela.title(txt("estat.titulo"))
        self.b_fechar.rotular(txt("estat.fechar"))
        self._texto(corpo, txt("estat.titulo"), 24, "Segoe UI Black", anchor="w").pack(fill="x")
        runs = self.painel.laco.runs.historico()
        if not runs:
            self._texto(corpo, txt("estat.vazia"), 14, cor=FRACO, anchor="w", justify="left",
                        wraplength=px(LARG - 48)).pack(fill="x", pady=px(16))
            tk.Frame(corpo, bg=FUNDO, width=px(LARG - 48)).pack()
            return
        s = resumir(runs)
        cerca = "~" if s["estimadas"] else ""
        grade = tk.Frame(corpo, bg=FUNDO)
        grade.pack(fill="x", pady=(px(10), 0))
        numeros = (("runs", s["runs"], TINTA), ("pontos", cerca + milhar(s["pontos"]), TINTA), ("tempo", duracao(s["tempo"]), TINTA),
                   ("media", decimal(s["media"]), TINTA), ("melhor", s["melhor"], TINTA), ("por_run", cerca + milhar(s["por_run"]), TINTA),
                   ("certezas", milhar(s["certezas"]), LINK), ("riscos", s["riscos"], LINK), ("pulos", s["pulos"], LINK))
        for i, (chave, valor, cor) in enumerate(numeros):
            grade.columnconfigure(i % 3, weight=1, minsize=px((LARG - 48) / 3))
            linha = i // 3 * 2
            self._texto(grade, valor, 22, "Segoe UI Black", cor).grid(row=linha, column=i % 3, pady=(px(8), 0))
            self._texto(grade, txt(f"estat.{chave}"), 12, cor=FRACO).grid(row=linha + 1, column=i % 3)
        frases = [txt("estat.boas", n=s["boas"], total=s["runs"], marco=MARCO)]
        if s["sufoco"] is not None:
            frases.append(txt("fim.sufoco", chance=max(1, round(s["sufoco"] * 100))))
        self._texto(corpo, "\n".join(frases), 13, "Segoe UI Semibold", justify="center").pack(fill="x", pady=(px(14), px(12)))

        tk.Frame(corpo, bg=DISCO_VAZIO, height=px(2)).pack(fill="x")
        self._texto(corpo, txt("estat.recentes"), 14, "Segoe UI Semibold", anchor="w").pack(fill="x", pady=(px(10), px(2)))
        tabela = tk.Frame(corpo, bg=FUNDO)
        tabela.pack(fill="x")
        cabecalho = [txt(k) for k in ("estat.quando", "fim.sequencia", "fim.pontos", "fim.tempo")]
        linhas = [[r["quando"].strftime(txt("estat.data")), r["sequencia"], ("~" if r["estimado"] else "") + milhar(r["pontos"]),
                   "-" if r["segundos"] is None else duracao(r["segundos"])] for r in runs[:-RECENTES - 1:-1]]
        for y, linha in enumerate([cabecalho, *linhas]):
            for x, valor in enumerate(linha):
                tabela.columnconfigure(x, weight=1, uniform="t")
                self._texto(tabela, valor, 12 if y == 0 else 13, cor=FRACO if y == 0 else TINTA).grid(
                    row=y, column=x, sticky="e" if x else "w", pady=px(1))
        if s["estimadas"]:
            self._texto(corpo, txt("estat.estimado", n=s["estimadas"]), 12, cor=FRACO, anchor="w", justify="left",
                        wraplength=px(LARG - 48)).pack(fill="x", pady=(px(8), 0))

    def fechar(self):
        self.painel.estatisticas = None
        self.janela.destroy()
