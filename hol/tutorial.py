"""Guia de configuração em três passos: abre sozinho na primeira vez e pode ser revisto pelo menu.

No passo do espelhamento ele procura a janela sozinho e mostra, ao vivo, o que está vendo do celular.
"""
from __future__ import annotations

import logging
import tkinter as tk
import webbrowser

import cv2
from PIL import Image, ImageDraw, ImageTk

from . import captura, textos
from .pastas import gravar_preferencias, ler_preferencias
from .textos import t as txt
from .visao import Leitor

log = logging.getLogger("hol")
FUNDO, TINTA, FRACO, LILAS, ROXO = "#ffffff", "#231942", "#5d5678", "#e7e2f5", "#5b3fc0"
LINKS = {"iphone": "https://apps.microsoft.com/detail/9PNB5DCZS125",
         "android": "https://github.com/Genymobile/scrcpy/blob/master/doc/windows.md"}
PASSOS = ("celular", "espelhar", "jogar")
LARG, ALT, MARGEM = 660, 634, 32
TELA_CEL = (152, 308)                          # a tela dentro do celular desenhado no passo 2


class Botao(tk.Label):
    """Botão de cantos redondos com foco de teclado visível, que o tk.Button não faz."""

    def __init__(self, painel, pai, acao, principal: bool = False):
        super().__init__(pai, bg=pai["bg"], bd=0, compound="center", cursor="hand2", takefocus=1,
                         font=painel.fonte(14, "Segoe UI Semibold"))
        self.painel, self.acao, self.principal, self.ligado, self.sobre = painel, acao, principal, True, False
        self.bind("<Button-1>", lambda _: self.acionar())
        self.bind("<Return>", lambda _: self.acionar())
        self.bind("<space>", lambda _: self.acionar())
        self.bind("<Enter>", lambda _: self._pintar(sobre=True))
        self.bind("<Leave>", lambda _: self._pintar(sobre=False))
        self.bind("<FocusIn>", lambda _: self._pintar())
        self.bind("<FocusOut>", lambda _: self._pintar())

    def rotular(self, texto: str, ligado: bool = True):
        self.ligado = ligado
        self.config(text=texto, cursor="hand2" if ligado else "", takefocus=int(ligado))
        self._pintar()

    def acionar(self):
        if self.ligado:
            self.acao()

    def _pintar(self, sobre: bool | None = None):
        if sobre is not None:
            self.sobre = sobre
        fundo, tinta = (ROXO, "#ffffff") if self.principal else (LILAS, TINTA)
        if self.sobre and self.ligado:
            fundo, tinta = TINTA, "#ffffff"
        anel = self.focus_get() is self
        larg = self.painel.fonte_mede(self["font"], self["text"]) + 36
        def pintar(d, e):
            d.rounded_rectangle((0, 0, larg * e - 1, 38 * e - 1), 9 * e, fill=TINTA if anel else fundo)
            if anel:
                d.rounded_rectangle((2 * e, 2 * e, (larg - 2) * e - 1, 36 * e - 1), 7 * e, fill="#ffffff")
                d.rounded_rectangle((3.5 * e, 3.5 * e, (larg - 3.5) * e - 1, 34.5 * e - 1), 6 * e, fill=fundo)
        self.config(image=self.painel._imagem(str(self), larg, 38, pintar), fg=tinta if self.ligado else "#a9a3c0")


class Tutorial:
    def __init__(self, painel):
        self.painel, self.px, self.i = painel, painel.px, 0
        px, r = self.px, painel.raiz
        self.celular = ler_preferencias().get("celular", "")
        self.titulo_janela = ler_preferencias().get("titulo_janela", "")
        self.achou = False
        self.janela = j = tk.Toplevel(r, bg=FUNDO)
        j.resizable(False, False)
        j.attributes("-topmost", True)
        x = max(0, min(r.winfo_x() + px(424), j.winfo_screenwidth() - px(LARG + 16)))
        j.geometry(f"{px(LARG)}x{px(ALT)}+{x}+{r.winfo_y()}")

        self.topo = tk.Canvas(j, height=px(84), bg=LILAS, highlightthickness=0)
        self.topo.pack(fill="x")
        barra = tk.Frame(j, bg=FUNDO)
        barra.pack(side="bottom", fill="x", padx=px(MARGEM), pady=(0, px(22)))
        self.b_pular = Botao(painel, barra, self.fechar)
        self.b_avancar = Botao(painel, barra, lambda: self.ir(1), principal=True)
        self.b_voltar = Botao(painel, barra, lambda: self.ir(-1))
        self.corpo = tk.Frame(j, bg=FUNDO)
        self.corpo.pack(fill="both", expand=True, padx=px(MARGEM))
        j.protocol("WM_DELETE_WINDOW", self.fechar)
        j.bind("<Escape>", lambda _: self.fechar())
        self.mostrar()

    # ------------------------------------------------------------- navegação
    def ir(self, passo: int):
        if PASSOS[self.i] == "espelhar" and passo > 0 and self.titulo_janela:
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
        nome, px = PASSOS[self.i], self.px
        self.janela.title(txt("tutorial.janela"))
        self._cabecalho()
        chave = self.celular if nome == "espelhar" else nome
        self._texto(txt(f"tutorial.{chave}.titulo"), 26, "Segoe UI Black").pack(fill="x", pady=(px(4), px(4)))
        self._texto(txt(f"tutorial.{chave}.texto"), 15, cor=FRACO).pack(fill="x", pady=(0, px(18)))
        for b in (self.b_pular, self.b_avancar, self.b_voltar):
            b.pack_forget()
        if nome != "jogar":
            self.b_pular.rotular(txt("tutorial.pular"))
            self.b_pular.pack(side="left")
        if nome != "celular":                          # no primeiro passo, escolher o celular já avança
            self.b_avancar.rotular(txt("tutorial.avancar" if nome == "espelhar" else "tutorial.concluir"))
            self.b_avancar.pack(side="right")
            self.b_voltar.rotular(txt("tutorial.voltar"))
            self.b_voltar.pack(side="right", padx=px(8))
            self.b_avancar.focus_set()
        getattr(self, f"_{nome}")()

    # --------------------------------------------------------------- desenho
    def _texto(self, texto: str, tam: int, familia: str = "Segoe UI", cor: str = TINTA, pai=None, larg: int = LARG - 2 * MARGEM):
        return tk.Label(pai or self.corpo, text=texto, bg=FUNDO, fg=cor, font=self.painel.fonte(tam, familia), justify="left",
                        anchor="w", bd=0, padx=0, pady=0, wraplength=self.px(larg))

    def _cabecalho(self):
        """Onde a pessoa está (três passos com nome) e o idioma, sobre a mesma folha arredondada da janelinha."""
        t, px, p = self.topo, self.px, self.painel
        t.delete("all")
        t.create_image(0, px(62), anchor="nw", image=p._imagem(
            "guia_folha", LARG, 60, lambda d, e: d.rounded_rectangle((0, 0, LARG * e, 90 * e), 22 * e, fill=FUNDO)))
        x = MARGEM
        for i, nome in enumerate(PASSOS):
            aqui = i == self.i
            feito = i < self.i and (nome != "espelhar" or self.achou)       # só ganha o visto se o celular apareceu
            def bola(d, e, feito=feito, aqui=aqui):
                d.ellipse((0, 0, 26 * e - 1, 26 * e - 1), fill=ROXO if feito or aqui else FUNDO)
                if feito:
                    d.line([(v * e, w * e) for v, w in ((7.5, 13.5), (11.5, 17.5), (18.5, 9))], fill="#ffffff",
                           width=round(2.6 * e), joint="curve")
            t.create_image(px(x), px(31), anchor="w", image=p._imagem(f"guia_passo{i}", 26, 26, bola))
            if not feito:
                t.create_text(px(x + 13), px(31), text=str(i + 1), fill="#ffffff" if aqui else FRACO,
                              font=p.fonte(13, "Segoe UI Black"))
            f = p.fonte(14, "Segoe UI Black" if aqui else "Segoe UI Semibold")
            t.create_text(px(x + 34), px(31), anchor="w", text=txt(f"tutorial.passo.{nome}"), font=f, fill=TINTA if aqui else FRACO)
            x += 34 + p.fonte_mede(f, txt(f"tutorial.passo.{nome}")) + 12
            if i + 1 < len(PASSOS):
                t.create_line(px(x), px(31), px(x + 22), px(31), fill="#b9aee0", width=px(2))
                x += 34
        t.create_text(px(LARG - MARGEM), px(31), anchor="e", text=textos.IDIOMAS[textos.idioma] + "  \u25be", tags="idioma",
                      fill=ROXO, font=p.fonte(14, "Segoe UI Semibold"))
        t.tag_bind("idioma", "<Button-1>", self._idiomas)
        t.tag_bind("idioma", "<Enter>", lambda _: t.config(cursor="hand2"))
        t.tag_bind("idioma", "<Leave>", lambda _: t.config(cursor=""))

    def _idiomas(self, _=None):
        m = tk.Menu(self.janela, tearoff=0, font=self.painel.fonte(14))
        for codigo, nome in textos.IDIOMAS.items():
            m.add_command(label=nome, command=lambda c=codigo: self.painel.mudar_idioma(c))
        m.tk_popup(self.topo.winfo_rootx() + self.px(LARG - 130), self.topo.winfo_rooty() + self.px(48))

    # ------------------------------------------------------------- 1. celular
    def _celular(self):
        linha = tk.Frame(self.corpo, bg=FUNDO)
        linha.pack(fill="x")
        for lado, qual in (("left", "iphone"), ("right", "android")):
            self._cartao(linha, qual).pack(side=lado)
        self._texto(txt("tutorial.celular.nota"), 14, cor=FRACO).pack(fill="x", pady=(self.px(18), 0))

    def _cartao(self, pai, qual: str) -> tk.Canvas:
        px, p, w, h = self.px, self.painel, 290, 232
        c = tk.Canvas(pai, width=px(w), height=px(h), bg=FUNDO, highlightthickness=0, cursor="hand2", takefocus=1)
        fundo = c.create_image(0, 0, anchor="nw")
        def aparelho(d, e):
            d.rounded_rectangle((0, 0, 58 * e - 1, 104 * e - 1), 12 * e, fill=TINTA)
            d.rounded_rectangle((4 * e, 4 * e, 54 * e, 100 * e), 8.5 * e, fill="#ffffff")
            if qual == "iphone":
                d.rounded_rectangle((20 * e, 8 * e, 38 * e, 13 * e), 2.5 * e, fill=TINTA)
            else:
                d.ellipse((26.5 * e, 8 * e, 31.5 * e, 13 * e), fill=TINTA)
            d.polygon([(x * e, y * e) for x, y in ((29, 32), (43, 48), (15, 48))], fill="#0b8a4b")
            d.polygon([(x * e, y * e) for x, y in ((29, 74), (43, 58), (15, 58))], fill="#2459d6")
        c.create_image(px(w / 2), px(26), anchor="n", image=p._imagem(f"guia_{qual}", 58, 104, aparelho))
        c.create_text(px(w / 2), px(160), text=txt(f"tutorial.celular.{qual}"), fill=TINTA, font=p.fonte(21, "Segoe UI Black"))
        c.create_text(px(w / 2), px(190), text=txt(f"tutorial.celular.{qual}.como"), fill=FRACO, font=p.fonte(14),
                      width=px(w - 30), justify="center")

        def pintar(_=None, sobre=False):
            forte = sobre or c.focus_get() is c
            def cartao(d, e):
                d.rounded_rectangle((0, 0, w * e - 1, h * e - 1), 16 * e, fill=ROXO if forte else LILAS)
                d.rounded_rectangle((3 * e, 3 * e, (w - 3) * e - 1, (h - 3) * e - 1), 13.5 * e, fill=LILAS)
            c.itemconfig(fundo, image=p._imagem(f"guia_cartao_{qual}", w, h, cartao))

        def escolher(_=None):
            self.celular = qual
            gravar_preferencias(celular=qual)
            self.ir(1)
        for evento, acao in (("<Button-1>", escolher), ("<Return>", escolher), ("<space>", escolher), ("<FocusIn>", pintar),
                             ("<FocusOut>", pintar), ("<Enter>", lambda _: pintar(sobre=True)), ("<Leave>", pintar)):
            c.bind(evento, acao)
        pintar()
        if qual == (self.celular or "iphone"):
            c.focus_set()
        return c

    # ------------------------------------------------------------ 2. espelhar
    def _espelhar(self):
        px, p, qual = self.px, self.painel, self.celular
        self.b_avancar.principal = False                       # fica roxo quando o celular aparecer
        self.faixa = tk.Canvas(self.corpo, height=px(44), bg=FUNDO, highlightthickness=0)
        self.faixa.pack(side="bottom", fill="x", pady=px(16))
        quadro = tk.Frame(self.corpo, bg=FUNDO)
        quadro.pack(fill="both", expand=True)
        self.tela = tk.Canvas(quadro, width=px(TELA_CEL[0] + 16), height=px(TELA_CEL[1] + 16), bg=FUNDO, highlightthickness=0)
        self.tela.pack(side="right", anchor="n")
        lista = tk.Frame(quadro, bg=FUNDO)
        lista.pack(side="left", fill="both", expand=True)
        for n in (1, 2, 3):
            item = tk.Frame(lista, bg=FUNDO)
            item.pack(fill="x", pady=(0, px(13)))
            tk.Label(item, text=str(n), bg=FUNDO, fg=ROXO, bd=0, padx=0, pady=0, width=2, anchor="nw",
                     font=p.fonte(26, "Segoe UI Black")).pack(side="left", anchor="n")
            dentro = tk.Frame(item, bg=FUNDO)
            dentro.pack(side="left", fill="x", expand=True, pady=(px(6), 0))
            self._texto(txt(f"tutorial.{qual}.{n}"), 15, "Segoe UI Semibold", pai=dentro, larg=335).pack(fill="x")
            self._texto(txt(f"tutorial.{qual}.{n}.dica"), 13, cor=FRACO, pai=dentro, larg=335).pack(fill="x")
            if n == 1:
                b = Botao(p, dentro, lambda: webbrowser.open(LINKS[qual]))
                b.rotular(txt(f"tutorial.{qual}.link"))
                b.pack(anchor="w", pady=(px(7), 0))
        self.vista, self.cap = None, None
        self._olhar()

    def _alvo(self) -> str:
        """Título da janela do celular: a que a pessoa escolheu ou, se ela não está aberta, a do programa indicado."""
        janelas = captura.listar_janelas()
        if self.titulo_janela and any(self.titulo_janela == t for _, t in janelas):
            return self.titulo_janela
        if self.celular == "iphone":
            return next((t for _, t in janelas if "airmirror" in t.lower()), "")
        return next((t for h, t in janelas if captura.programa(h) == "scrcpy.exe"), "")      # o título é o modelo do aparelho

    def _olhar(self):
        """Uma vez por segundo: qual é a janela, o que há nela e o que falta fazer."""
        if not self.tela.winfo_exists():
            return
        img, estado, titulo = None, "sem_janela", self._alvo()
        if titulo:
            if self.cap is None or self.cap.titulos != [titulo.lower()]:
                self.cap = captura.CapturaJanela(titulo)
            self.titulo_janela = titulo
            try:
                frame = self.cap.capturar()
            except Exception as e:
                log.warning("guia: %s", e)
                frame = None
            if frame is None:
                estado = self.cap.erro if self.cap.erro in ("minimizada", "janela_pequena") else "sem_celular"
            else:
                x0, y0, x1, y1 = Leitor.area_util(frame)
                em_pe = y1 - y0 >= 1.5 * (x1 - x0) and x1 - x0 >= 150         # a tela do celular é a parte em pé
                estado = "sem_celular" if not em_pe else "apertado" if x1 - x0 < 450 else "achou"
                img = Image.fromarray(cv2.cvtColor(frame[y0:y1, x0:x1] if em_pe else frame, cv2.COLOR_BGR2RGB))
        self.achou = estado in ("achou", "apertado")
        self._mostrar_celular(img)
        self._mostrar_estado(estado)
        self.tela.after(1000, self._olhar)

    def _mostrar_celular(self, img):
        px, (w, h), t = self.px, TELA_CEL, self.tela
        W, H = px(w), px(h)
        corpo = Image.new("RGBA", (px(w + 16) * 2, px(h + 16) * 2), (0, 0, 0, 0))
        e = 2 * self.painel.esc
        ImageDraw.Draw(corpo).rounded_rectangle((0, 0, corpo.width - 1, corpo.height - 1), 26 * e, fill=TINTA)
        corpo = corpo.resize((px(w + 16), px(h + 16)), Image.LANCZOS)
        dentro = Image.new("RGB", (W, H), "#372a5e" if img is None else "#10231f")
        if img is not None:
            img.thumbnail((W, H), Image.LANCZOS)
            dentro.paste(img, ((W - img.width) // 2, (H - img.height) // 2))
        mascara = Image.new("L", (W * 2, H * 2), 0)
        ImageDraw.Draw(mascara).rounded_rectangle((0, 0, W * 2 - 1, H * 2 - 1), 19 * e, fill=255)
        corpo.paste(dentro, (px(8), px(8)), mascara.resize((W, H), Image.LANCZOS))
        self.foto = ImageTk.PhotoImage(corpo)
        t.delete("all")
        t.create_image(0, 0, anchor="nw", image=self.foto)
        if img is None:
            t.create_text(px(w / 2 + 8), px(h / 2 + 8), text=txt("tutorial.previa"), fill="#d9d0f5", justify="center",
                          width=px(w - 36), font=self.painel.fonte(14))

    def _mostrar_estado(self, estado: str):
        px, p, t, larg = self.px, self.painel, self.faixa, LARG - 2 * MARGEM
        fundo, tinta = {"achou": ("#0b8a4b", "#ffffff"), "sem_janela": (LILAS, TINTA)}.get(estado, ("#ffc23c", "#3a2600"))
        chave = f"tutorial.estado.{estado}" + (f".{self.celular}" if estado == "sem_janela" else "")
        if (chave, txt(chave)) == self.vista:
            return
        self.vista = (chave, txt(chave))
        t.delete("all")
        t.create_image(0, 0, anchor="nw", image=p._imagem(
            "guia_faixa", larg, 44, lambda d, e: d.rounded_rectangle((0, 0, larg * e - 1, 44 * e - 1), 10 * e, fill=fundo)))
        t.create_text(px(16), px(22), anchor="w", text=txt(chave), fill=tinta, font=p.fonte(14, "Segoe UI Semibold"))
        outra = t.create_text(px(larg - 16), px(22), anchor="e", text=txt("tutorial.outra_janela"), fill=tinta,
                              font=p.fonte(13, "Segoe UI Semibold"), tags="outra")
        x0, _, x1, y1 = t.bbox(outra)
        t.create_line(x0, y1, x1, y1, fill=tinta)
        t.tag_bind("outra", "<Button-1>", self._janelas)
        t.tag_bind("outra", "<Enter>", lambda _: t.config(cursor="hand2"))
        t.tag_bind("outra", "<Leave>", lambda _: t.config(cursor=""))
        self.b_avancar.principal = self.achou
        self.b_avancar.rotular(txt("tutorial.avancar"))

    def _janelas(self, _=None):
        """Escolha manual, para quando a janela tem outro nome."""
        m = tk.Menu(self.janela, tearoff=0, font=self.painel.fonte(13))
        m.add_command(label=txt("tutorial.qual_janela"), state="disabled")
        def usar(titulo):
            self.titulo_janela = titulo
        for titulo in sorted({t for _, t in captura.listar_janelas() if t != "Program Manager"}, key=str.lower):
            m.add_command(label=titulo if len(titulo) < 60 else titulo[:59] + "…", command=lambda x=titulo: usar(x))
        m.tk_popup(self.janela.winfo_pointerx(), self.janela.winfo_pointery())

    # --------------------------------------------------------------- 3. jogar
    def _jogar(self):
        from .painel import CORES
        px, p, w, h = self.px, self.painel, 190, 176
        self.b_avancar.principal = True
        self.b_avancar.rotular(txt("tutorial.concluir"))
        linha = tk.Frame(self.corpo, bg=FUNDO)
        linha.pack(fill="x")
        for i, (veredito, (fundo, tinta)) in enumerate(CORES.items()):
            c = tk.Canvas(linha, width=px(w), height=px(h), bg=FUNDO, highlightthickness=0)
            c.pack(side="left", padx=(0 if i == 0 else px(13), 0))
            c.create_image(0, 0, anchor="nw", image=p._imagem(f"guia_{veredito}", w, h, lambda d, e, cor=fundo: (
                d.rounded_rectangle((0, 0, w * e - 1, h * e - 1), 16 * e, fill=cor))))
            c.create_image(px(18), px(46), anchor="w", image=p.imagens[veredito])
            c.create_text(px(18), px(104), anchor="w", text=txt(f"palavra.{veredito}"), fill=tinta, font=p.fonte(23, "Segoe UI Black"))
            c.create_text(px(18), px(124), anchor="nw", text=txt(f"tutorial.jogar.{veredito}"), fill=tinta, font=p.fonte(14),
                          width=px(w - 30))
        self._texto(txt("tutorial.jogar.chance"), 14, cor=FRACO).pack(fill="x", pady=px(16))
        def demo():
            self.fechar()
            self.painel.abrir_demo()
        b = Botao(p, self.corpo, demo)
        b.rotular(txt("tutorial.ver_demo"))
        b.pack(anchor="w")
        if not self.achou:
            self._texto(txt("tutorial.jogar.sem_celular"), 14, "Segoe UI Semibold").pack(fill="x", pady=(px(16), 0))
