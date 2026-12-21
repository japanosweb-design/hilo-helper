"""Guia de configuração: abre sozinho na primeira vez e pode ser revisto pelo menu."""
from __future__ import annotations

import tkinter as tk
import webbrowser

import cv2
from PIL import Image, ImageTk

from . import captura, textos
from .pastas import gravar_preferencias, ler_preferencias
from .textos import t as txt

FUNDO, TINTA, FRACO, LILAS, ROXO = "#ffffff", "#231942", "#6a6385", "#e7e2f5", "#5b3fc0"
LINKS = {"iphone": "https://apps.microsoft.com/detail/9PNB5DCZS125",
         "android": "https://github.com/Genymobile/scrcpy/blob/master/doc/windows.md"}
PASSOS = ("idioma", "celular", "espelhar", "captura", "pronto")


def botao(painel, pai, acao, principal: bool = False) -> tk.Button:
    fundo, tinta = (ROXO, "#ffffff") if principal else (LILAS, TINTA)
    b = tk.Button(pai, command=acao, bg=fundo, fg=tinta, activebackground=TINTA, activeforeground="#ffffff",
                  disabledforeground="#a9a3c0", relief="flat", bd=0, padx=painel.px(14), pady=painel.px(6), cursor="hand2",
                  font=painel.fonte(13, "Segoe UI Semibold"))
    b.bind("<Return>", lambda _: b.invoke())
    return b


class Tutorial:
    def __init__(self, painel):
        self.painel, self.px, self.i = painel, painel.px, 0
        px, r = self.px, painel.raiz
        self.celular = tk.StringVar(value=ler_preferencias().get("celular", "iphone"))
        self.idioma = tk.StringVar(value=textos.idioma)
        self.titulo_janela = ""
        self.janela = j = tk.Toplevel(r, bg=FUNDO)
        j.resizable(False, False)
        j.attributes("-topmost", True)
        j.geometry(f"{px(560)}x{px(560)}+{r.winfo_x() + px(424)}+{r.winfo_y()}")
        topo = tk.Frame(j, bg=LILAS)
        topo.pack(fill="x")
        self.passo = tk.Label(topo, bg=LILAS, fg=FRACO, font=painel.fonte(13), anchor="w")
        self.passo.pack(fill="x", padx=px(28), pady=(px(18), 0))
        self.titulo = tk.Label(topo, bg=LILAS, fg=TINTA, font=painel.fonte(24, "Segoe UI Black"), anchor="w")
        self.titulo.pack(fill="x", padx=px(28), pady=(0, px(16)))
        barra = tk.Frame(j, bg=FUNDO)
        barra.pack(side="bottom", fill="x", padx=px(28), pady=px(18))
        self.b_pular = botao(painel, barra, self.fechar)
        self.b_pular.pack(side="left")
        self.b_avancar = botao(painel, barra, lambda: self.ir(1), principal=True)
        self.b_avancar.pack(side="right")
        self.b_voltar = botao(painel, barra, lambda: self.ir(-1))
        self.b_voltar.pack(side="right", padx=px(8))
        self.corpo = tk.Frame(j, bg=FUNDO)
        self.corpo.pack(fill="both", expand=True, padx=px(28), pady=(px(18), 0))
        j.protocol("WM_DELETE_WINDOW", self.fechar)
        j.bind("<Escape>", lambda _: self.fechar())
        self.mostrar()
        self.b_avancar.focus_set()

    # ------------------------------------------------------------- navegação
    def ir(self, passo: int):
        if PASSOS[self.i] == "captura" and passo > 0 and self.titulo_janela:
            gravar_preferencias(titulo_janela=self.titulo_janela)
            self.painel.laco.usar_janela(self.titulo_janela)
        if self.i + passo >= len(PASSOS):
            return self.fechar()
        self.i = max(0, self.i + passo)
        self.mostrar()

    def fechar(self):
        gravar_preferencias(tutorial_visto=True)
        self.painel.tutorial = None
        self.janela.destroy()

    def mostrar(self):
        """Monta o passo atual do zero (também depois de trocar o idioma)."""
        for w in self.corpo.winfo_children():
            w.destroy()
        nome = PASSOS[self.i]
        chave = self.celular.get() if nome == "espelhar" else nome
        self.janela.title(txt("tutorial.janela"))
        self.passo.config(text=txt("tutorial.passo", n=self.i + 1, total=len(PASSOS)))
        self.titulo.config(text=txt(f"tutorial.{chave}.titulo"))
        self.b_pular.config(text=txt("tutorial.pular"))
        self.b_pular.pack(side="left") if self.i + 1 < len(PASSOS) else self.b_pular.pack_forget()
        self.b_voltar.config(text=txt("tutorial.voltar"), state="normal" if self.i else "disabled")
        self.b_avancar.config(text=txt("tutorial.avancar" if self.i + 1 < len(PASSOS) else "tutorial.concluir"))
        self._texto(txt(f"tutorial.{chave}.texto"))
        getattr(self, f"_{nome}")()

    # ---------------------------------------------------------------- passos
    def _texto(self, texto: str, cor: str = TINTA) -> tk.Label:
        w = tk.Label(self.corpo, text=texto, bg=FUNDO, fg=cor, font=self.painel.fonte(14), justify="left", anchor="w",
                     wraplength=self.px(500))
        w.pack(fill="x", pady=(0, self.px(12)))
        return w

    def _opcao(self, texto: str, valor: str, variavel, acao):
        tk.Radiobutton(self.corpo, text=texto, value=valor, variable=variavel, command=acao, bg=FUNDO, fg=TINTA,
                       activebackground=FUNDO, activeforeground=ROXO, selectcolor=FUNDO, anchor="w", cursor="hand2",
                       font=self.painel.fonte(16, "Segoe UI Semibold")).pack(fill="x", pady=self.px(3))

    def _idioma(self):
        self.idioma.set(textos.idioma)
        for codigo, nome in textos.IDIOMAS.items():
            self._opcao(nome, codigo, self.idioma, lambda: self.painel.mudar_idioma(self.idioma.get()))
        self._cartas(self._texto("", FRACO))

    def _cartas(self, rotulo):
        if not rotulo.winfo_exists():
            return
        aj = self.painel.laco.aj
        rotulo.config(text=txt("tutorial.cartas.pronto", n=len(aj.motor)) if aj else txt("tutorial.cartas.espera"))
        if not aj:
            rotulo.after(400, self._cartas, rotulo)

    def _celular(self):
        for valor in ("iphone", "android"):
            self._opcao(txt(f"tutorial.celular.{valor}"), valor, self.celular,
                        lambda: gravar_preferencias(celular=self.celular.get()))

    def _espelhar(self):
        qual = self.celular.get()
        b = botao(self.painel, self.corpo, lambda: webbrowser.open(LINKS[qual]))
        b.config(text=txt(f"tutorial.{qual}.link"))
        b.pack(anchor="w")

    def _captura(self):
        px = self.px
        quadro = tk.Frame(self.corpo, bg=FUNDO)
        quadro.pack(fill="both", expand=True)
        self.previa = tk.Label(quadro, bg=LILAS, fg=TINTA, font=self.painel.fonte(13), wraplength=px(170))
        self.previa.place(relx=1.0, y=0, anchor="ne", width=px(200), relheight=1.0)
        esq = tk.Frame(quadro, bg=FUNDO)
        esq.pack(side="left", fill="both", expand=True, padx=(0, px(216)))
        b = botao(self.painel, esq, self._listar)
        b.config(text=txt("tutorial.captura.atualizar"))
        b.pack(side="bottom", anchor="w", pady=(px(10), 0))
        self.lista = tk.Listbox(esq, font=self.painel.fonte(13), fg=TINTA, bg="#f7f5fc", selectbackground=ROXO, bd=0,
                                selectforeground="#ffffff", highlightthickness=1, highlightbackground="#cdc2ee",
                                highlightcolor=ROXO, activestyle="none", exportselection=False, height=4)
        self.lista.pack(fill="both", expand=True)
        self.lista.bind("<<ListboxSelect>>", self._ver)
        self._listar()

    def _listar(self):
        # as janelas mais prováveis primeiro, para a escolha certa já vir marcada
        provaveis = [self.titulo_janela or ler_preferencias().get("titulo_janela", ""), "airmirror"]
        nota = lambda titulo: next((i for i, p in enumerate(provaveis) if p and p.lower() in titulo.lower()), 9)
        self.titulos = sorted({t for _, t in captura.listar_janelas() if t != "Program Manager"},
                              key=lambda x: (nota(x), x.lower()))
        self.lista.delete(0, "end")
        for x in self.titulos:
            self.lista.insert("end", " " + x)
        self.previa.config(image="", text="" if self.titulos else txt("tutorial.captura.vazia"))
        if self.titulos and nota(self.titulos[0]) < 9:
            self.lista.selection_set(0)
            self._ver()

    def _ver(self, _=None):
        if not self.lista.curselection():
            return
        self.titulo_janela = self.titulos[self.lista.curselection()[0]]
        frame = captura.CapturaJanela(self.titulo_janela).capturar()
        if frame is None:
            self.previa.config(image="", text=txt("tutorial.captura.sem_imagem"))
            return
        img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        img.thumbnail((self.px(190), self.px(260)), Image.LANCZOS)
        self.foto = ImageTk.PhotoImage(img)
        self.previa.config(image=self.foto, text="")

    def _pronto(self):
        def demo():
            self.fechar()
            self.painel.abrir_demo()
        b = botao(self.painel, self.corpo, demo)
        b.config(text=txt("tutorial.ver_demo"))
        b.pack(anchor="w")
