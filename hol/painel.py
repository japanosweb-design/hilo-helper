"""A janelinha do ajudante: um painel colorido com o que fazer e, embaixo, as dicas que ele leu.

A resposta aparece inteira no instante em que chega; as animações só a acompanham, nunca a atrasam.
Direção é cor + seta + palavra (verde ACIMA, azul ABAIXO, amarelo PULAR), para não depender só da cor.
"""
from __future__ import annotations

import ctypes
import math
import queue
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat, ImageTk

TITULO_JANELA = "Higher or Lower - ajudante"        # captura.py ignora janelas com este título
LARG, ALT = 400, 346                                # em px a 100%; tudo é multiplicado pela escala da tela
Y_FOLHA = 142                                       # onde começa a folha branca

FOLHA, TINTA, FRACO = "#ffffff", "#231942", "#6a6385"
DISCO, DISCO_CLARO, DISCO_VAZIO = "#231942", "#cdc2ee", "#efecf8"
AVISO_FUNDO, AVISO_TINTA = "#fff1cc", "#6b4700"
NEUTRO = ("#e7e2f5", TINTA)
CORES = {"ACIMA": ("#0b8a4b", "#ffffff"), "ABAIXO": ("#2459d6", "#ffffff"), "PULAR": ("#ffc23c", "#3a2600")}
PALAVRA = {"ACIMA": "Acima", "ABAIXO": "Abaixo", "PULAR": "Pular"}
NOME_STAT = {"ovr": "Rating", "pac": "PAC", "sho": "SHO", "pas": "PAS", "dri": "DRI", "def": "DEF", "phy": "PHY"}
PASTA_CAMPO = {"tipo": "tipos", "clube": "clubes", "liga": "ligas", "nacao": "nacoes"}

# trecho do status -> (título, o que fazer)
ESPERAS = (
    ("não achei janela", "Cadê o celular?", "Abra o AirMirror e espelhe a tela do iPhone."),
    ("minimizada", "Janela minimizada", "Restaure a janela do celular para eu enxergar o jogo."),
    ("pequena demais", "Janela pequena", "Aumente a janela do celular para eu conseguir ler."),
    ("revelando", "Revelando…", "Já leio a próxima carta."),
    ("aguardando a pergunta", "Quase lá", "Esperando a pergunta aparecer."),
    ("lendo as dicas", "Lendo as dicas", "Um instante."),
    ("procurando o jogo", "Procurando o jogo", "Abra o Higher or Lower no celular."),
    ("não achei a carta", "Procurando o jogo", "Abra o Higher or Lower no celular."),
    ("nenhum texto", "Procurando o jogo", "Abra o Higher or Lower no celular."),
    ("erro ao carregar", "Não consegui abrir", None),
)


def explicar(c) -> str:
    """A frase que sustenta o veredito."""
    p = c.previsao
    if c.veredito == "PULAR":
        return f"Quase cara ou coroa. Sem pulo? {PALAVRA[c.lado]}."
    comp = "maior" if c.lado == "ACIMA" else "menor"
    if p.unica:
        return f"Só pode ser {p.unica[0]}, com {p.unica[1]} de {NOME_STAT[p.stat]}."
    if c.certeza:
        return f"As {p.n} cartas possíveis são {comp}es."
    a_favor = p.n_acima if c.lado == "ACIMA" else p.n_abaixo
    if not p.usadas:
        return "Chute pela média de todas as cartas."
    if a_favor == p.n:
        return f"As {p.n} cartas que achei são {comp}es."
    return f"{a_favor} de {p.n} cartas possíveis são {comp}es." if a_favor * 2 > p.n else f"{p.n} cartas possíveis."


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
    def __init__(self, laco, pasta_assets: Path, segundos: float = 0.0):
        self.laco, self.fila, self.assets = laco, laco.fila, Path(pasta_assets)
        self.raiz = r = tk.Tk()
        r.title(TITULO_JANELA)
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
        self.esperando = True

        self._montar()
        self._espera("Preparando", "Carregando as cartas e o leitor de tela.")
        for tecla in ("s", "S"):
            r.bind(tecla, self.salvar)
        r.bind("<Escape>", self.sair)
        r.protocol("WM_DELETE_WINDOW", self.sair)
        if segundos > 0:
            r.after(int(segundos * 1000), self.sair)
        r.after(15, self._quadro)

    # ---------------------------------------------------------------- desenho
    def px(self, v: float) -> int:
        return round(v * self.esc)

    def fonte(self, tam: int, familia: str = "Segoe UI") -> tkfont.Font:
        return tkfont.Font(family=familia, size=-self.px(tam))       # negativo = pixels, acompanha self.esc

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
        cima = [(32, 8), (56, 34), (42, 34), (42, 56), (22, 56), (22, 34), (8, 34)]
        def seta(pontos, cor):
            def pintar(d, e):
                p = [(x * e, y * e) for x, y in pontos]
                d.polygon(p, fill=cor)
                d.line(p + p[:2], fill=cor, width=round(7 * e), joint="curve")      # cantos arredondados
            return pintar
        self._imagem("ACIMA", 64, 64, seta(cima, CORES["ACIMA"][1]))
        self._imagem("ABAIXO", 64, 64, seta([(x, 64 - y) for x, y in cima], CORES["ABAIXO"][1]))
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

        self.faixa = t.create_rectangle(0, px(ALT - 34), px(LARG), px(ALT), width=0)
        self.rodape = t.create_text(px(24), px(ALT - 17), anchor="w", font=self.fonte(12), width=px(LARG - 130))
        self.botao = t.create_text(px(LARG - 24), px(ALT - 17), anchor="e", text="Salvar print (S)",
                                   font=self.fonte(12, "Segoe UI Semibold"), fill="#5b3fc0", tags="botao")
        t.tag_bind("botao", "<Button-1>", self.salvar)
        t.tag_bind("botao", "<Enter>", lambda _: t.config(cursor="hand2"))
        t.tag_bind("botao", "<Leave>", lambda _: t.config(cursor=""))
        self._aviso("")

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
            arq = self.assets / PASTA_CAMPO.get(campo, "") / f"{valor}.png"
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
                rotulo = "Não reconheci"
            elif campo in c.previsao.ignoradas:
                rotulo = "Ignorada"
            elif campo == "posicao":
                rotulo = "Posição"
            else:
                rotulo = " ou ".join(aj.rotulo(campo, v) for v in [d.valor, *d.alternativas[:1]])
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
            self._aviso(self.atual.aviso if self.atual else "")

        ultimo = None
        while True:
            try:
                c = self.fila.get_nowait()
            except queue.Empty:
                break
            if c.recado:
                self._aviso(c.recado, ("#e7e2f5", TINTA))
                self.recado_ate = time.time() + 2.5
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
        t.itemconfig(self.carta, text="As dicas aparecem aqui", fill=FRACO)
        t.itemconfig(self.seq, text="")
        self._dicas()
        if not self.recado_ate:
            self._aviso("")

    def _status(self, status: str):
        for trecho, titulo, ajuda in ESPERAS:
            if trecho in status:
                return self._espera(titulo, ajuda or status)
        self._espera("Algo deu errado", status)

    def _conselho(self, c):
        antes, self.atual = self.atual, c
        if antes is not None and (antes.assinatura, antes.veredito, antes.aviso) == (c.assinatura, c.veredito, c.aviso):
            return                                  # mesma rodada relida: não pisca
        t, px, L = self.tela, self.px, c.leitura
        fundo, tinta = CORES[c.veredito]
        self.esperando = False
        for p in self.pontos:
            t.itemconfig(p, state="hidden")

        # 1) a resposta, já inteira (cor sem transição: é ela que se lê de canto de olho)
        self._mudar_cor(fundo)
        t.itemconfig(self.titulo, text=PALAVRA[c.veredito], fill=tinta, font=self.f_grande)
        t.itemconfig(self.frase, text=explicar(c), fill=tinta)
        t.itemconfig(self.icone, image=self.imagens[c.veredito], state="normal")
        com_pct = c.veredito != "PULAR" and not c.certeza
        for item in (self.pct, self.barra):
            t.itemconfig(item, state="normal" if com_pct else "hidden")
        self._alinhar(0 if com_pct else 10)
        t.itemconfig(self.pct, text=f"{c.confianca * 100:.0f}%", fill=tinta)
        nome = L.nome or "Carta atual"
        t.itemconfig(self.carta, text=f"{nome} tem {c.previsao.atual} de {NOME_STAT[L.stat]}", fill=TINTA)
        t.itemconfig(self.seq, text=f"Sequência {L.sequencia}" if L.sequencia else "")
        self._dicas(c)
        if not self.recado_ate:
            self._aviso(c.aviso)

        # 2) o movimento: a seta vem do lado oposto e a barra enche
        dx, dy = {"ACIMA": (0, 26), "ABAIXO": (0, -26), "PULAR": (-22, 0)}[c.veredito]
        self._tween("seta", 0.34, lambda p: t.coords(self.icone, px(56 + dx * (1 - mola(p))), px(self.y_icone + dy * (1 - mola(p)))))
        self.tweens.pop("barra", None)
        if com_pct:
            self._tween("barra", 0.40, lambda p: self._barra(c.confianca * suave(p), tinta, fundo))

    # ------------------------------------------------------------------- ações
    def salvar(self, _=None):
        self.laco.pedir_print = True

    def sair(self, _=None):
        self.laco.rodando = False
        self.raiz.destroy()
