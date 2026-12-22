"""A janelinha do ajudante: um painel colorido com o que fazer e, embaixo, as dicas que ele leu.

A resposta aparece inteira no instante em que chega; as animações só a acompanham, nunca a atrasam.
Direção é cor + seta + palavra (verde ACIMA, azul ABAIXO, amarelo PULAR), para não depender só da cor.
"""
from __future__ import annotations

import ctypes
import logging
import math
import queue
import random
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser

from PIL import Image, ImageChops, ImageDraw, ImageStat, ImageTk

from . import VERSAO, rede, textos
from .pastas import PROJETO, gravar_preferencias, ler_preferencias
from .textos import t as txt, tn as txtn
from .visao import REFERENCIAS

log = logging.getLogger("hol")
LARG, ALT = 400, 376                                # em px a 100%; tudo é multiplicado pela escala da tela
Y_AVISO, Y_RODAPE = 312, 346                        # faixa de avisos; barra do café e do menu
Y_FOLHA = 142                                       # onde começa a folha branca

FOLHA, TINTA, FRACO = "#ffffff", "#231942", "#6a6385"
DISCO, DISCO_CLARO, DISCO_VAZIO = "#231942", "#cdc2ee", "#efecf8"
AVISO_FUNDO, AVISO_TINTA = "#fff1cc", "#6b4700"
RODAPE, LINK = "#f4f1fb", "#5b3fc0"
CAFE, CAFE_TINTA = "#ffdd00", "#0d0c22"              # cores do Buy Me a Coffee
NEUTRO = ("#e7e2f5", TINTA)
CORES = {"ACIMA": ("#0b8a4b", "#ffffff"), "ABAIXO": ("#2459d6", "#ffffff"), "PULAR": ("#ffc23c", "#3a2600")}
STATS = {"ovr": "Rating", "pac": "PAC", "sho": "SHO", "pas": "PAS", "dri": "DRI", "def": "DEF", "phy": "PHY"}   # como o jogo escreve
FIM, FIM_BOM = ("#3b2a78", "#ffffff"), ("#6b2be0", "#ffffff")     # fim de run; boa: com estrela e confete
CONFETE = ("#ffc23c", "#ffffff", "#19c37d", "#5b9bff", "#ff6fb1")
MARCO = 50                                          # a cada 50 acertos seguidos, um aplauso
SEGURA_RESUMO = {"procurando", "sem_pergunta", "lendo_dicas", "revelando", "sem_numero"}     # estados que não apagam o resumo
SETA = {"ACIMA": "\u2191", "ABAIXO": "\u2193"}
BANDEIRA_IGUAL = {215: 18}                          # a Nova Caledônia (1 carta) usa a mesma imagem da França (900 e tantas)
PASTA_CAMPO = {"tipo": "tipos", "clube": "clubes", "liga": "ligas", "nacao": "nacoes"}


def nome_dica(aj, d) -> str:
    """O que foi lido e, em dúvida, a segunda opção. Bandeira igual aparece uma vez só; a conta segue com os dois países."""
    valores = [BANDEIRA_IGUAL.get(v, v) if d.campo == "nacao" else v for v in (d.valor, *d.alternativas)]
    return txt("ou").join(aj.rotulo(d.campo, v) for v in list(dict.fromkeys(valores))[:2])


def explicar(c) -> str:
    """A frase que sustenta o veredito."""
    p = c.previsao
    if c.veredito != "PULAR":
        if p.unica:
            return txt("frase.unica", nome=p.unica[0], valor=p.unica[1], stat=STATS[p.stat])
        return txt(f"frase.certeza.{c.lado}", n=p.n) if c.certeza else txtn(f"frase.todas.{c.lado}", p.n)
    a_favor = p.n_acima if c.lado == "ACIMA" else p.n_abaixo
    if not p.usadas:
        motivo = txt("frase.sem_dicas")
    elif a_favor == p.n:                       # todas de um lado, mas só depois de descartar uma dica
        motivo = txtn(f"frase.todas.{c.lado}", p.n)
    elif a_favor * 2 > p.n:
        motivo = txt(f"frase.parte.{c.lado}", a=a_favor, n=p.n)
    else:                                      # a conta pesa as cartas: a maioria pode estar do outro lado
        motivo = txtn("frase.possiveis", p.n)
    pulos, lado = c.leitura.pulos, txt(f"palavra.{c.lado}")
    if pulos:
        return motivo + "\n" + txtn("frase.usar_pulo", pulos)
    return motivo + "\n" + txt("frase.pular" if pulos is None else "frase.arriscar", lado=lado)


def milhar(n: int) -> str:
    return f"{n:,}".replace(",", txt("milhar"))


def titulo_fim(f) -> str:
    return txt("fim.recorde" if f.novo_recorde else "fim.otima" if f.sequencia >= 100 else "fim.boa" if f.sequencia >= MARCO else "fim.titulo")


def duracao(s: float) -> str:
    m = round(s / 60)
    return f"{round(s)} s" if s < 60 else f"{m} min" if m < 60 else f"{m // 60} h {m % 60:02d}"


def frase_fim(f) -> str:
    """Quanto faltou para o recorde e o acerto mais improvável da run."""
    falta = (f.recorde or 0) - f.sequencia
    linhas = [txt("fim.melhor") if f.novo_recorde else txt("fim.falta", n=falta) if falta > 0 else ""]
    if f.sufoco is not None:
        linhas.append(txt("fim.sufoco", chance=max(1, round(f.sufoco * 100))))
    return "\n".join(x for x in linhas if x)


def explicar_carta(f) -> str:
    """A carta que encerrou a run e a chance que ela tinha."""
    if not f.nome:
        return ""
    if f.valor is None:
        return txt("fim.carta", nome=f.nome)
    dados = dict(nome=f.nome, valor=f.valor, stat=STATS[f.stat])
    if f.app_certo:
        return txt("fim.carta.app_certo", **dados)
    if f.chance is None:
        return txt("fim.carta.fora", **dados)
    return txt("fim.carta.chance", chance=max(1, round(f.chance * 100)), **dados)


def frase_avisos(avisos: list) -> str:
    partes = []
    for chave, v in avisos:
        if "n" in v:
            partes.append(txtn(chave, v["n"]))
        elif "campos" in v:
            partes.append(txt(chave, campos=", ".join(txt(f"campo.{c}") for c in v["campos"])))
        else:
            partes.append(txt(chave))
    return " | ".join(partes)


def misturar(a: str, b: str, t: float) -> str:
    pa, pb = (int(a[i:i + 2], 16) for i in (1, 3, 5)), (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb))


def suave(t: float) -> float:
    return 1 - (1 - t) ** 3


def mola(t: float) -> float:
    """Chega passando um pouco do ponto e volta."""
    return 1 + 2.7 * (t - 1) ** 3 + 1.7 * (t - 1) ** 2


def _animacoes_ligadas() -> bool:
    """Respeita Configurações > Acessibilidade > Efeitos visuais > Efeitos de animação."""
    if not sys.platform.startswith("win"):
        return True
    ligado = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(ligado), 0)
    return bool(ligado.value)


class Painel:
    def __init__(self, laco, segundos: float = 0.0):
        self.laco, self.fila, self.assets = laco, laco.fila, laco.pasta_dados / "assets"
        self.raiz = r = tk.Tk()
        r.title("HiLo Helper")
        r.resizable(False, False)
        r.attributes("-topmost", True)
        self.esc = max(1.0, r.winfo_fpixels("1i") / 96.0)
        r.geometry(f"{self.px(LARG)}x{self.px(ALT)}+20+20")
        self.tela = tk.Canvas(r, width=self.px(LARG), height=self.px(ALT), bg=FOLHA, highlightthickness=0)
        self.tela.pack()
        self.animar = _animacoes_ligadas()
        self.tweens = {}                    # nome -> (início, duração, função(t 0..1))
        self.imagens = {}                   # o Tk não segura referência: sem isto as imagens somem
        self.discos = {}                    # logos já desenhados
        self.cor = NEUTRO[0]
        self.atual = None                   # o que está na tela, para não repetir a animação à toa
        self.recado_ate = 0.0
        self.resumo = None                  # fim de run na tela
        self.marco = 0                      # última sequência aplaudida
        self.esperando = True
        self.status = "carregando"
        self.tarefas = queue.Queue()        # o que as threads de rede pedem para a janela fazer
        self.programa = None                # versão nova encontrada
        self.baixando = False
        self.tutorial = self.demo = self.estatisticas = None    # janelas auxiliares abertas

        self._montar()
        self._status(self.status)
        r.bind("<F10>", self.abrir_menu)
        r.bind("<Escape>", self.sair)
        r.protocol("WM_DELETE_WINDOW", self.sair)
        if segundos > 0:
            r.after(int(segundos * 1000), self.sair)
        r.after(15, self._quadro)
        self.procurar_programa(avisar=False)
        if not ler_preferencias().get("tutorial_visto") and segundos <= 0:
            r.after(400, self.abrir_tutorial)

    # ---------------------------------------------------------------- desenho
    def px(self, v: float) -> int:
        return round(v * self.esc)

    def fonte(self, tam: int, familia: str = "Segoe UI") -> tkfont.Font:
        return tkfont.Font(family=familia, size=-self.px(tam))       # negativo = pixels, acompanha self.esc

    def fonte_mede(self, fonte, texto: str) -> float:
        """Largura do texto em px a 100%."""
        return tkfont.Font(font=fonte).measure(texto) / self.esc

    def _imagem(self, nome: str, larg: float, alt: float, pintar) -> ImageTk.PhotoImage:
        """Desenha 4x maior e reduz: bordas lisas, que o Canvas do Tk não faz."""
        w, h = self.px(larg), self.px(alt)
        img = Image.new("RGBA", (w * 4, h * 4), (0, 0, 0, 0))
        pintar(ImageDraw.Draw(img), 4 * self.esc)
        self.imagens[nome] = foto = ImageTk.PhotoImage(img.resize((w, h), Image.LANCZOS))
        return foto

    def _montar(self):
        t, px = self.tela, self.px
        t.create_image(0, px(Y_FOLHA), anchor="nw", image=self._imagem(
            "folha", LARG, ALT - Y_FOLHA + 30,
            lambda d, e: d.rounded_rectangle((0, 0, LARG * e, (ALT - Y_FOLHA + 60) * e), 22 * e, fill=FOLHA)))

        self.raiz.iconphoto(True, self._imagem("janela", 32, 32, lambda d, e: (
            d.polygon([(x * e, y * e) for x, y in ((16, 1), (28, 14), (4, 14))], fill=CORES["ACIMA"][0]),
            d.polygon([(x * e, y * e) for x, y in ((16, 31), (28, 18), (4, 18))], fill=CORES["ABAIXO"][0]))))

        # setas: brancas sobre verde/azul, escuras sobre amarelo
        self._imagem("estrela", 64, 64, lambda d, e: d.polygon(
            [((32 + r * math.sin(k * math.pi / 5)) * e, (34 - r * math.cos(k * math.pi / 5)) * e)
             for k in range(10) for r in (29 if k % 2 == 0 else 13,)], fill=CORES["PULAR"][0]))
        cima = [(32, 8), (56, 34), (42, 34), (42, 56), (22, 56), (22, 34), (8, 34)]
        def seta(pontos, cor):
            def pintar(d, e):
                p = [(x * e, y * e) for x, y in pontos]
                d.polygon(p, fill=cor)
                d.line(p + p[:2], fill=cor, width=round(7 * e), joint="curve")      # cantos arredondados
            return pintar
        self._imagem("ACIMA", 64, 64, seta(cima, CORES["ACIMA"][1]))
        baixo = [(x, 64 - y) for x, y in cima]
        self._imagem("ABAIXO", 64, 64, seta(baixo, CORES["ABAIXO"][1]))
        self._imagem("arriscar.ACIMA", 64, 64, seta(cima, CORES["PULAR"][1]))
        self._imagem("arriscar.ABAIXO", 64, 64, seta(baixo, CORES["PULAR"][1]))
        def pular(d, e):
            for dx in (0, 24):
                p = [((x + dx) * e, y * e) for x, y in ((8, 14), (30, 32), (8, 50))]
                d.line(p, fill=CORES["PULAR"][1], width=round(9 * e), joint="curve")
                for x, y in (p[0], p[2]):
                    d.ellipse((x - 4.5 * e, y - 4.5 * e, x + 4.5 * e, y + 4.5 * e), fill=CORES["PULAR"][1])
        self._imagem("PULAR", 64, 64, pular)
        self._imagem("ponto", 12, 12, lambda d, e: d.ellipse((0, 0, 12 * e - 1, 12 * e - 1), fill="#7a5cd6"))

        self.pontos = [t.create_image(px(34 + i * 18), px(62), image=self.imagens["ponto"]) for i in range(3)]
        self.icone = t.create_image(px(56), px(60))
        self.titulo = t.create_text(px(102), 0, anchor="nw")
        self.pct = t.create_text(px(LARG - 24), 0, anchor="e", font=self.fonte(30, "Segoe UI Black"))
        self.frase = t.create_text(px(102), 0, anchor="nw", font=self.fonte(14, "Segoe UI Semibold"),
                                   width=px(LARG - 102 - 20))
        self.barra = t.create_image(px(24), px(120), anchor="nw")
        self._alinhar(0)
        self.f_grande, self.f_medio = self.fonte(38, "Segoe UI Black"), self.fonte(24, "Segoe UI Black")

        self.carta = t.create_text(px(24), px(168), anchor="w", fill=TINTA, font=self.fonte(15, "Segoe UI Semibold"))
        self.seq = t.create_text(px(LARG - 24), px(168), anchor="e", fill=FRACO, font=self.fonte(13))
        self.f_dica, self.f_pos = self.fonte(13, "Segoe UI Semibold"), self.fonte(20, "Segoe UI Black")

        self.faixa = t.create_rectangle(0, px(Y_AVISO), px(LARG), px(Y_RODAPE), width=0)
        self.rodape = t.create_text(px(24), px((Y_AVISO + Y_RODAPE) / 2), anchor="w", font=self.fonte(12), width=px(LARG - 48))
        meio, f = px((Y_RODAPE + ALT) / 2), self.fonte(12, "Segoe UI Semibold")
        t.create_rectangle(0, px(Y_RODAPE), px(LARG), px(ALT), width=0, fill=RODAPE)
        self.f_cafe = f
        self.chip = t.create_image(px(16), meio, anchor="w", tags="cafe")
        self.cafe = t.create_text(px(42), meio, anchor="w", font=f, fill=CAFE_TINTA, tags="cafe")
        self.novidade = t.create_text(px(LARG / 2 + 20), meio, font=f, fill=CORES["ACIMA"][0], tags="novidade")
        self.menu = t.create_text(px(LARG - 24), meio, anchor="e", font=f, fill=LINK, tags="menu")
        for tag, acao in (("cafe", self.abrir_cafe), ("novidade", self.atualizar_programa), ("menu", self.abrir_menu)):
            t.tag_bind(tag, "<Button-1>", acao)
            t.tag_bind(tag, "<Enter>", lambda _: t.config(cursor="hand2"))
            t.tag_bind(tag, "<Leave>", lambda _: t.config(cursor=""))
        self._textos_fixos()
        self._aviso("")

    def _chip(self, larg: float) -> ImageTk.PhotoImage:
        """O selo amarelo do Buy Me a Coffee, na largura do texto do idioma: copo de tampa à esquerda."""
        def pintar(d, e):
            def p(*pontos):
                d.polygon([(x * e, y * e) for x, y in pontos], fill=CAFE_TINTA)
            d.rounded_rectangle((0, 0, larg * e - 1, 22 * e - 1), 5 * e, fill=CAFE)
            p((11, 4), (18, 4), (18.7, 5.6), (10.3, 5.6))
            d.rounded_rectangle(tuple(v * e for v in (9, 5.4, 20, 7.6)), 0.8 * e, fill=CAFE_TINTA)
            p((10.2, 8.6), (18.8, 8.6), (17.4, 18), (11.6, 18))
        return self._imagem("cafe", larg, 22, pintar)

    def _textos_fixos(self):
        self.tela.itemconfig(self.cafe, text=txt("cafe"))
        self.tela.itemconfig(self.chip, image=self._chip(self.f_cafe.measure(txt("cafe")) / self.esc + 36))
        self.tela.itemconfig(self.menu, text="\u2261 " + txt("menu"))
        self.tela.itemconfig(self.novidade, text=txt("novidade") if self.programa else "")

    def _alinhar(self, desce: float):
        """Sem a barra embaixo, o conjunto desce para ficar centrado no painel."""
        t, px = self.tela, self.px
        self.y_icone = 60 + desce
        t.coords(self.titulo, px(102), px(24 + desce))
        t.coords(self.pct, px(LARG - 24), px(51 + desce))
        t.coords(self.frase, px(102), px(76 + desce))

    def _barra(self, frac: float, tinta: str, fundo: str):
        w, h = LARG - 48, 8
        def pintar(d, e):
            d.rounded_rectangle((0, 0, w * e - 1, h * e - 1), 4 * e, fill=misturar(fundo, tinta, 0.28))
            d.rounded_rectangle((0, 0, max(h, w * frac) * e - 1, h * e - 1), 4 * e, fill=tinta)
        self.tela.itemconfig(self.barra, image=self._imagem("barra", w, h, pintar))

    def _disco(self, campo: str, valor) -> ImageTk.PhotoImage:
        """Logo dentro de um círculo escuro, como na aba do jogo: dá para comparar num relance."""
        chave = (campo, str(valor))
        if chave not in self.discos:
            lado, k = 62, 4
            w = self.px(lado)
            img = Image.new("RGBA", (w * k, w * k), (0, 0, 0, 0))
            nome = f"{PASTA_CAMPO.get(campo, '')}/{valor}.png"
            arq = REFERENCIAS / nome            # o mesmo escudo que o jogo mostra, quando o da base é outro
            if not arq.exists():
                arq = self.assets / nome
            logo = Image.open(arq).convert("RGBA") if campo in PASTA_CAMPO and arq.exists() else None
            disco = DISCO if campo else DISCO_VAZIO
            if logo:                                # logo escuro (ex.: Premier League) some no disco escuro
                cr, cg, cb, alfa = logo.split()
                forte = ImageChops.lighter(ImageChops.lighter(cr, cg), cb)
                if ImageStat.Stat(forte, alfa.point(lambda v: 255 if v > 128 else 0)).median[0] < 90:
                    disco = DISCO_CLARO
            ImageDraw.Draw(img).ellipse((0, 0, w * k - 1, w * k - 1), fill=disco)
            if logo:
                f = w * k * (0.70 if campo == "tipo" else 0.62) / max(logo.size)
                logo = logo.resize((round(logo.width * f), round(logo.height * f)), Image.LANCZOS)
                img.alpha_composite(logo, ((w * k - logo.width) // 2, (w * k - logo.height) // 2))
            self.discos[chave] = ImageTk.PhotoImage(img.resize((w, w), Image.LANCZOS))
        return self.discos[chave]

    def _encurtar(self, texto: str, larg: int, linhas: int = 2) -> str:
        """Corta com reticências o que não couber em `linhas`."""
        saida, linha = [], ""
        for pal in texto.split():
            if linha and self.f_dica.measure(f"{linha} {pal}") > larg:
                saida.append(linha)
                linha = pal
            else:
                linha = f"{linha} {pal}".strip()
        saida.append(linha)
        cortou, saida = len(saida) > linhas, saida[:linhas]
        for i, ln in enumerate(saida):
            sobra = cortou and i == linhas - 1
            while len(ln) > 1 and self.f_dica.measure(ln + ("…" if sobra else "")) > larg:
                ln, sobra = ln[:-1].rstrip(), True
            saida[i] = ln + ("…" if sobra else "")
        return "\n".join(saida)

    def _dicas(self, c=None):
        t, px = self.tela, self.px
        t.delete("dica")
        dicas = c.leitura.dicas if c else []
        colunas = max(3, len(dicas))
        passo = (LARG - 32) / colunas
        for i in range(colunas):
            x, y = px(16 + passo * (i + 0.5)), px(224)
            d = dicas[i] if i < len(dicas) else None
            conhecida = d is not None and d.campo != "desconhecida"
            campo = d.campo if conhecida else ""
            t.create_image(x, y, image=self._disco(campo, d.valor if campo in PASTA_CAMPO else ""), tags="dica")
            if d is None:
                continue
            if campo == "posicao" or not conhecida:
                t.create_text(x, y, text=d.valor if conhecida else "?", font=self.f_pos,
                              fill="#ffffff" if conhecida else FRACO, tags="dica")
            aj = self.laco.aj
            if not conhecida:
                rotulo = txt("dica.desconhecida")
            elif campo in c.previsao.ignoradas:
                rotulo = txt("dica.ignorada")
            elif campo == "posicao":
                rotulo = txt("dica.posicao")
            else:
                rotulo = nome_dica(aj, d)
            t.create_text(x, px(262), anchor="n", justify="center", tags="dica", font=self.f_dica,
                          fill=TINTA if conhecida and campo not in c.previsao.ignoradas else FRACO,
                          text=self._encurtar(rotulo, px(passo - 8)))

    def _aviso(self, texto: str, cor: tuple = (AVISO_FUNDO, AVISO_TINTA)):
        fundo, tinta = cor if texto else (FOLHA, FRACO)
        self.tela.itemconfig(self.faixa, fill=fundo)
        self.tela.itemconfig(self.rodape, text=texto[:1].upper() + texto[1:] if texto else "", fill=tinta)

    # --------------------------------------------------------------- animação
    def _tween(self, nome: str, dur: float, passo):
        """Toca `passo(t)` com t de 0 a 1. Um tween novo com o mesmo nome substitui o anterior."""
        if self.animar:
            self.tweens[nome] = (time.perf_counter(), dur, passo)
            passo(0.0)
        else:
            passo(1.0)

    def _pintar_fundo(self, cor: str):
        self.cor = cor
        self.tela.config(bg=cor)

    def _mudar_cor(self, cor: str, dur: float = 0.0):
        de = self.cor
        self.tweens.pop("cor", None)
        if dur:
            self._tween("cor", dur, lambda t: self._pintar_fundo(misturar(de, cor, suave(t))))
        else:
            self._pintar_fundo(cor)
        if sys.platform.startswith("win"):          # barra de título da mesma cor (Windows 11; os outros ignoram)
            rgb = int(cor[5:7] + cor[3:5] + cor[1:3], 16)
            hwnd = ctypes.windll.user32.GetParent(self.raiz.winfo_id())
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 35, ctypes.byref(ctypes.c_int(rgb)), 4)

    def _quadro(self):
        agora = time.perf_counter()
        for nome, (ini, dur, passo) in list(self.tweens.items()):
            t = min(1.0, (agora - ini) / dur)
            passo(t)
            if t >= 1.0:
                self.tweens.pop(nome, None)
        if self.esperando and self.animar:
            for i, p in enumerate(self.pontos):
                salto = max(0.0, math.sin(agora * 5 - i * 0.7)) * 9
                self.tela.coords(p, self.px(34 + i * 18), self.px(self.y_icone + 4 - salto))
        if self.recado_ate and time.time() > self.recado_ate:
            self.recado_ate = 0.0
            self._aviso(frase_avisos(self.atual.avisos) if self.atual else "")

        while not self.tarefas.empty():
            self.tarefas.get_nowait()()
        ultimo = None
        while True:
            try:
                c = self.fila.get_nowait()
            except queue.Empty:
                break
            if c.fim:
                ultimo = None
                self._fim(c.fim)
                if self.estatisticas:
                    self.estatisticas.mostrar()
            elif c.recado:
                self.recado(c.recado[0], **c.recado[1])
            else:
                ultimo = c
        if ultimo is not None:
            self._conselho(ultimo) if ultimo.pronto else self._status(ultimo.status)
        self.raiz.after(15 if self.tweens or self.esperando else 30, self._quadro)

    # ----------------------------------------------------------------- estados
    def _espera(self, titulo: str, ajuda: str):
        t = self.tela
        self.esperando, self.atual = True, None
        self.tweens.clear()
        self._mudar_cor(NEUTRO[0], 0.18)
        for item in (self.icone, self.pct, self.barra):
            t.itemconfig(item, state="hidden")
        for p in self.pontos:
            t.itemconfig(p, state="normal")
        self._alinhar(8)
        t.itemconfig(self.titulo, text=titulo, fill=NEUTRO[1], font=self.f_medio)
        t.itemconfig(self.frase, text=ajuda, fill=NEUTRO[1])
        t.itemconfig(self.carta, text=txt("dicas_aqui"), fill=FRACO)
        t.itemconfig(self.seq, text="")
        self._dicas()
        if not self.recado_ate:
            self._aviso("")

    def _status(self, status: str):
        self.status = status
        if self.resumo and status in SEGURA_RESUMO:
            return
        self._limpar_resumo()
        self._espera(txt(f"estado.{status}.titulo"), txt(f"estado.{status}.ajuda"))

    def recado(self, chave: str, **valores):
        self._recado(txt(chave, **valores))

    def _recado(self, texto: str, segundos: float = 3.5):
        self._aviso(texto, ("#e7e2f5", TINTA))
        self.recado_ate = time.time() + segundos

    def _limpar_resumo(self):
        self.resumo = None
        self.tweens.pop("confete", None)
        self.tela.delete("confete")

    def _fim(self, f):
        """Resumo da run. Fica até a primeira resposta da próxima, que nunca espera por ele."""
        t, px = self.tela, self.px
        self._limpar_resumo()
        self.resumo, self.atual, self.esperando, self.marco = f, None, False, 0
        bom = f.novo_recorde or f.sequencia >= MARCO
        fundo, tinta = FIM_BOM if bom else FIM
        self.tweens.clear()
        self._mudar_cor(fundo)
        for item in (*self.pontos, self.pct, self.barra):
            t.itemconfig(item, state="hidden")
        t.itemconfig(self.icone, image=self.imagens["estrela"], state="normal" if bom else "hidden")
        self._alinhar(10)
        x = 102 if bom else 24
        titulo = titulo_fim(f)
        cabe = self.f_grande.measure(titulo) <= px(LARG - x - 16)
        t.coords(self.titulo, px(x), px(26 if cabe else 36))
        t.coords(self.frase, px(x), px(78))
        t.itemconfig(self.titulo, text=titulo, fill=tinta, font=self.f_grande if cabe else self.f_medio)
        t.itemconfig(self.frase, fill=tinta, text=frase_fim(f))
        t.itemconfig(self.carta, text="")
        t.itemconfig(self.seq, text="")
        t.delete("dica")
        colunas = [("fim.sequencia", f.sequencia), ("fim.pontos", f.pontos), ("fim.recorde_atual", f.recorde)]
        for i, (chave, n) in enumerate(colunas):
            cx = px(16 + (LARG - 32) / 3 * (i + 0.5))
            t.create_text(cx, px(170), text="-" if n is None else milhar(n), font=self.f_medio, fill=TINTA, tags="dica")
            t.create_text(cx, px(192), text=txt(chave), font=self.f_dica, fill=FRACO, tags="dica")
        if f.certezas or f.riscos or f.pulos:       # sem nenhuma resposta não há o que contar
            t.create_line(px(24), px(210), px(LARG - 24), px(210), fill=DISCO_VAZIO, tags="dica")
            numeros = [("fim.certezas", f.certezas), ("fim.riscos", f.riscos), ("fim.pulos", f.pulos), ("fim.tempo", duracao(f.segundos))]
            for i, (chave, n) in enumerate(numeros):
                cx = px(12 + (LARG - 24) / 4 * (i + 0.5))
                t.create_text(cx, px(228), text=n, font=self.fonte(17, "Segoe UI Black"), fill=LINK, tags="dica")
                t.create_text(cx, px(247), text=txt(chave), font=self.fonte(12), fill=FRACO, tags="dica")
        t.create_text(px(LARG / 2), px(286), text=explicar_carta(f), font=self.fonte(14, "Segoe UI Semibold"), fill=TINTA,
                      width=px(LARG - 48), justify="center", tags="dica")
        if not self.recado_ate:
            self._aviso("")
        if bom:
            self._tween("seta", 0.5, lambda p: t.coords(self.icone, px(56), px(70 - 50 * (1 - mola(p)))))
            if self.animar:
                self._confete()

    def _confete(self):
        t, px, pecas = self.tela, self.px, []
        for _ in range(70):
            w = random.uniform(4, 8)
            item = t.create_rectangle(0, 0, px(w), px(w * 0.6), width=0, fill=random.choice(CONFETE), tags="confete")
            pecas.append((item, random.uniform(0, LARG), random.uniform(-160, -10), random.uniform(0.7, 1.3), random.uniform(0, 6)))
        def passo(p):
            if p >= 1.0:
                t.delete("confete")
                return
            for item, x, y, v, fase in pecas:
                t.moveto(item, px(x + 14 * math.sin(p * 9 + fase)), px(y + 620 * p * v))
        self._tween("confete", 3.0, passo)

    def _conselho(self, c):
        fim = self.resumo
        self._limpar_resumo()
        antes, self.atual = self.atual, c
        if antes is not None and (antes.assinatura, antes.veredito, antes.avisos) == (c.assinatura, c.veredito, c.avisos):
            return                                  # mesma rodada relida: não pisca
        t, px, L = self.tela, self.px, c.leitura
        fundo, tinta = CORES[c.veredito]
        self.esperando = False
        for p in self.pontos:
            t.itemconfig(p, state="hidden")

        # 1) a resposta, já inteira (cor sem transição: é ela que se lê de canto de olho)
        self._mudar_cor(fundo)
        arriscar = c.veredito == "PULAR" and L.pulos == 0         # sem pulo, "Pular" não ajuda: mostra o palpite, em dúvida
        titulo = txt("palavra.duvida", lado=txt(f"palavra.{c.lado}")) if arriscar else txt(f"palavra.{c.veredito}")
        t.itemconfig(self.titulo, text=titulo, fill=tinta, font=self.f_grande)
        t.itemconfig(self.frase, text=explicar(c), fill=tinta)
        t.itemconfig(self.icone, image=self.imagens[f"arriscar.{c.lado}" if arriscar else c.veredito], state="normal")
        com_pct = c.veredito == "PULAR"             # só o palpite tem chance; os outros dois são unânimes
        for item in (self.pct, self.barra):
            t.itemconfig(item, state="normal" if com_pct else "hidden")
        self._alinhar(0 if com_pct else 10)
        t.itemconfig(self.pct, text=f"{SETA[c.lado]} {c.confianca * 100:.0f}%", fill=tinta)
        t.itemconfig(self.carta, fill=TINTA, text=txt("carta_atual", nome=L.nome or txt("carta_sem_nome"),
                                                      valor=c.previsao.atual, stat=STATS[L.stat]))
        t.itemconfig(self.seq, text=txt("sequencia", n=L.sequencia) if L.sequencia else "")
        self._dicas(c)
        if not self.recado_ate:
            self._aviso(frase_avisos(c.avisos))
        if not c.avisos:                            # aviso de leitura vale mais que festa
            if fim:
                self._recado(txt("fim.linha", n=fim.sequencia, pontos=milhar(fim.pontos)), 8)
            elif L.sequencia and L.sequencia % MARCO == 0 and L.sequencia != self.marco:
                self.marco = L.sequencia
                self._recado(txt("fim.marco", n=L.sequencia))

        # 2) o movimento: a seta vem do lado oposto e a barra enche
        dx, dy = {"ACIMA": (0, 26), "ABAIXO": (0, -26), "PULAR": (-22, 0)}[c.lado if arriscar else c.veredito]
        self._tween("seta", 0.34, lambda p: t.coords(self.icone, px(56 + dx * (1 - mola(p))), px(self.y_icone + dy * (1 - mola(p)))))
        self.tweens.pop("barra", None)
        if com_pct:
            self._tween("barra", 0.40, lambda p: self._barra(c.confianca * suave(p), tinta, fundo))

    # ------------------------------------------------------------------- ações
    def _em_fundo(self, tarefa, depois):
        """Roda `tarefa` fora da janela e entrega (resultado, erro) para `depois`, já de volta nela."""
        def rodar():
            try:
                r, erro = tarefa(), None
            except Exception as e:
                r, erro = None, e
                log.warning("%s: %s", getattr(tarefa, "__name__", "tarefa"), e)
            self.tarefas.put(lambda: depois(r, erro))
        threading.Thread(target=rodar, daemon=True).start()

    def abrir_cafe(self, _=None):
        webbrowser.open(PROJETO["BMC_URL"])

    def abrir_menu(self, _=None):
        m = tk.Menu(self.raiz, tearoff=0, font=self.fonte(13))
        idiomas, escolhido = tk.Menu(m, tearoff=0, font=self.fonte(13)), tk.StringVar(value=textos.idioma)
        for codigo, nome in textos.IDIOMAS.items():
            idiomas.add_radiobutton(label=nome, value=codigo, variable=escolhido, command=lambda c=codigo: self.mudar_idioma(c))
        if self.programa:
            m.add_command(label=txt("menu.atualizar", versao=self.programa["versao"]), command=self.atualizar_programa)
        else:
            m.add_command(label=txt("menu.procurar"), command=self.procurar_programa)
        m.add_command(label=txt("menu.cartas"), command=self.atualizar_cartas)
        m.add_separator()
        m.add_command(label=txt("menu.bug"), command=lambda: webbrowser.open(rede.url_issue()))
        if PROJETO["BUG_FORM_URL"]:
            m.add_command(label=txt("menu.formulario"), command=lambda: webbrowser.open(rede.url_formulario()))
        m.add_separator()
        m.add_command(label=txt("menu.estatisticas"), command=self.abrir_estatisticas)
        m.add_command(label=txt("menu.tutorial"), command=self.abrir_tutorial)
        m.add_command(label=txt("menu.demo"), command=self.abrir_demo)
        m.add_cascade(label=txt("menu.idioma"), menu=idiomas)
        m.add_command(label=txt("cafe"), command=self.abrir_cafe)
        m.add_separator()
        m.add_command(label=txt("menu.versao", versao=VERSAO), state="disabled")
        r = self.raiz
        m.tk_popup(r.winfo_rootx() + self.px(LARG - 24), r.winfo_rooty() + self.px(ALT))

    def mudar_idioma(self, codigo: str):
        textos.usar(codigo)
        gravar_preferencias(idioma=codigo)
        self._textos_fixos()
        atual, self.atual = self.atual, None
        if self.resumo:
            self._fim(self.resumo)
        else:
            self._conselho(atual) if atual else self._status(self.status)
        for janela in (self.tutorial, self.demo, self.estatisticas):
            if janela:
                janela.mostrar()

    def procurar_programa(self, avisar: bool = True):
        def pronto(novo, erro):
            self.programa = novo or self.programa
            self._textos_fixos()
            if avisar or novo:
                self.recado("recado.sem_internet" if erro else "recado.versao_nova" if novo else "recado.em_dia",
                            versao=novo["versao"] if novo else VERSAO)
        self._em_fundo(rede.programa_novo, pronto)

    def atualizar_programa(self, _=None):
        if not self.programa or self.baixando:
            return
        if not rede.atualiza_sozinho(self.programa):
            webbrowser.open(rede.PAGINA_DOWNLOAD)
            return
        def pronto(_, erro):
            self.baixando = False
            if erro:                                # o download manual continua sendo uma saída
                self.recado("recado.atualizacao_falhou")
                webbrowser.open(rede.PAGINA_DOWNLOAD)
            else:
                self.sair()
        self.baixando = True
        self.recado("recado.baixando_versao", versao=self.programa["versao"])
        self.recado_ate = float("inf")
        self._em_fundo(lambda: rede.instalar_programa(self.programa), pronto)

    def atualizar_cartas(self):
        if self.laco.aj is None:
            return
        self.recado("recado.procurando_cartas")
        self.laco.pedir_cartas = True

    def abrir_tutorial(self):
        from .tutorial import Tutorial
        if self.tutorial:
            self.tutorial.janela.lift()
        else:
            self.tutorial = Tutorial(self)

    def abrir_estatisticas(self):
        from .estatisticas import Estatisticas
        if self.estatisticas:
            self.estatisticas.janela.lift()
        else:
            self.estatisticas = Estatisticas(self)

    def abrir_demo(self):
        from .demo import Demo
        if self.laco.aj is None:
            self.recado("recado.carregando")
        elif self.demo:
            self.demo.janela.lift()
        else:
            self.demo = Demo(self)

    def sair(self, _=None):
        self.laco.rodando = False
        self.raiz.destroy()
