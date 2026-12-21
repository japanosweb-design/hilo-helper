"""Demonstração: rodadas inventadas, desenhadas aqui, que o leitor de verdade lê como se fossem o celular.

Não abre captura, não grava rodada e não usa arte do jogo. Escudos e bandeiras vêm da base já baixada.
"""
from __future__ import annotations

import tkinter as tk

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk

from .textos import t as txt

L_TELA, A_TELA = 590, 1180                    # tamanho parecido com o do celular espelhado
PEDIDOS = (                                   # (veredito esperado, status, dicas, nome inventado, overall, posição)
    ("ACIMA", "phy", {"liga": 13, "nacao": 14, "posicao": "CB"}, "Vega", 74, "LW"),
    ("ABAIXO", "pac", {"liga": 53, "nacao": 45, "posicao": "CM"}, "Rocco", 88, "RW"),
    ("PULAR", "pas", {"liga": 31, "nacao": 27, "posicao": "CM"}, "Nilo", 82, "CM"),
)


def rodadas(motor) -> list:
    """Completa os pedidos com a base atual: um valor abaixo de todas as cartas, um acima de todas
    e um em que elas mais se dividem."""
    saida = []
    for veredito, stat, dicas, nome, ovr, pos in PEDIDOS:
        possiveis = motor.val[stat][motor._mascara(dicas)]
        if veredito == "ACIMA":
            valor = max(10, int(possiveis.min()) - 20)
        elif veredito == "ABAIXO":
            valor = min(99, int(possiveis.max()) + 9)
        else:
            contas = [motor.prever(stat, v, dicas) for v in range(45, 95)]
            contas = [p for p in contas if (p.n_acima > p.n_abaixo) == (p.lado == "ACIMA")] or contas
            valor = min(contas, key=lambda p: p.confianca).atual
        stats = {"pac": 71, "sho": 63, "pas": 68, "dri": 72, "def": 58, "phy": 66, stat: valor}
        saida.append({"veredito": veredito, "stat": stat, "dicas": dicas, "nome": nome, "ovr": ovr, "pos": pos, "stats": stats})
    return saida


def desenhar(r: dict, assets) -> Image.Image:
    fonte = ImageFont.load_default                        # vem com o Pillow: não depende das fontes do sistema
    img = Image.new("RGB", (L_TELA, A_TELA), "#10231f")
    d = ImageDraw.Draw(img)
    d.text((L_TELA / 2, 62), "Higher or Lower", font=fonte(34), fill="white", anchor="mm")

    papel, tinta, vulto = "#e9e4d4", "#1c2b27", "#b9b19a"
    d.rounded_rectangle((120, 200, 430, 620), 26, fill=papel)
    d.text((172, 262), str(r["ovr"]), font=fonte(54), fill=tinta, anchor="mm")
    d.text((172, 312), r["pos"], font=fonte(28), fill=tinta, anchor="mm")
    d.ellipse((258, 246, 338, 336), fill=vulto)
    d.pieslice((218, 346, 378, 540), 180, 360, fill=vulto)
    d.text((275, 482), r["nome"], font=fonte(34), fill=tinta, anchor="mm")
    for i, (stat, valor) in enumerate(r["stats"].items()):
        x = 149 + i * 50.4
        d.text((x, 532), stat.upper(), font=fonte(19), fill=tinta, anchor="mm")
        d.text((x, 566), str(valor), font=fonte(29), fill=tinta, anchor="mm")

    raio, k = 34, 4
    for i, (campo, valor) in enumerate(r["dicas"].items()):
        lado = raio * 2 * k
        disco = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
        dd = ImageDraw.Draw(disco)
        dd.ellipse((0, 0, lado - 1, lado - 1), fill="#0a0d0c", outline="#8fe3c4", width=10)
        if campo == "posicao":
            dd.text((lado / 2, lado / 2), valor, font=fonte(112), fill="white", anchor="mm", stroke_width=3, stroke_fill="white")
        else:
            logo = Image.open(assets / {"liga": "ligas", "nacao": "nacoes"}[campo] / f"{valor}.png").convert("RGBA")
            f = lado * 0.66 / max(logo.size)
            logo = logo.resize((round(logo.width * f), round(logo.height * f)), Image.LANCZOS)
            disco.alpha_composite(logo, ((lado - logo.width) // 2, (lado - logo.height) // 2))
        disco = disco.resize((raio * 2, raio * 2), Image.LANCZOS)
        img.paste(disco, (530 - raio, 300 + i * 88 - raio), disco)

    f, partes = fonte(27), (("WILL THE NEXT ", "white"), (r["stat"].upper(), "#ffd84d"), (" BE HIGHER OR LOWER?", "white"))
    x = (L_TELA - sum(d.textlength(p, font=f) for p, _ in partes)) / 2
    for trecho, cor in partes:
        d.text((x, 720), trecho, font=f, fill=cor, anchor="lm")
        x += d.textlength(trecho, font=f)
    for x0, rotulo, cor in ((60, "LOWER", "#2459d6"), (315, "HIGHER", "#0b8a4b")):
        d.rounded_rectangle((x0, 820, x0 + 215, 930), 24, fill=cor)
        d.text((x0 + 107, 875), rotulo, font=fonte(30), fill="white", anchor="mm")
    return img


class CapturaDemo:
    """Entrega sempre a mesma imagem ao laço de leitura. Uma nova por rodada: o laço recomeça do zero."""
    erro = detalhe = ""

    def __init__(self, img: Image.Image):
        self.frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)

    def capturar(self):
        return self.frame


class Demo:
    def __init__(self, painel):
        from .tutorial import FRACO, FUNDO, TINTA, Botao
        self.painel, self.i = painel, 0
        self.rodadas = rodadas(painel.laco.aj.motor)
        px, r = painel.px, painel.raiz
        self.janela = j = tk.Toplevel(r, bg=FUNDO)
        j.resizable(False, False)
        j.attributes("-topmost", True)
        self.alt = min(px(560), j.winfo_screenheight() - px(330))
        self.tela = tk.Label(j, bd=0, bg="#10231f")
        self.tela.pack(fill="x")
        self.titulo = tk.Label(j, bg=FUNDO, fg=TINTA, font=painel.fonte(20, "Segoe UI Black"), anchor="w")
        self.texto = tk.Label(j, bg=FUNDO, fg=TINTA, font=painel.fonte(14), anchor="nw", justify="left",
                              wraplength=px(420), height=5)
        self.aviso = tk.Label(j, bg=FUNDO, fg=FRACO, font=painel.fonte(12), anchor="w")
        for w, y in ((self.titulo, (px(12), px(4))), (self.texto, 0), (self.aviso, 0)):
            w.pack(fill="x", padx=px(20), pady=y)
        barra = tk.Frame(j, bg=FUNDO, width=px(420))
        barra.pack(fill="x", padx=px(20), pady=px(14))
        self.b_fechar = Botao(painel, barra, self.fechar)
        self.b_fechar.pack(side="left")
        self.b_avancar = Botao(painel, barra, lambda: self.ir(1), principal=True)
        self.b_avancar.pack(side="right")
        self.b_voltar = Botao(painel, barra, lambda: self.ir(-1))
        self.b_voltar.pack(side="right", padx=px(8))
        j.protocol("WM_DELETE_WINDOW", self.fechar)
        j.bind("<Escape>", lambda _: self.fechar())
        j.geometry(f"+{r.winfo_x() + px(424)}+{r.winfo_y()}")
        self.ir(0)
        self.b_avancar.focus_set()

    def ir(self, passo: int):
        if self.i + passo >= len(self.rodadas):
            return self.fechar()
        self.i = max(0, self.i + passo)
        img = desenhar(self.rodadas[self.i], self.painel.assets)
        self.painel.laco.demo = CapturaDemo(img)
        img = img.crop((0, 0, L_TELA, 960))
        img.thumbnail((self.alt, self.alt), Image.LANCZOS)
        self.foto = ImageTk.PhotoImage(img)
        self.tela.config(image=self.foto)
        self.mostrar()

    def mostrar(self):
        chave = f"demo.{self.rodadas[self.i]['veredito']}"
        self.janela.title(txt("demo.janela"))
        self.titulo.config(text=txt(chave + ".titulo"))
        self.texto.config(text=txt(chave + ".texto"))
        self.aviso.config(text=txt("demo.aviso"))
        self.b_fechar.rotular(txt("demo.fechar"))
        self.b_voltar.rotular(txt("tutorial.voltar"), ligado=self.i > 0)
        self.b_avancar.rotular(txt("tutorial.avancar" if self.i + 1 < len(self.rodadas) else "demo.concluir"))

    def fechar(self):
        self.painel.laco.demo = self.painel.demo = None
        self.janela.destroy()
