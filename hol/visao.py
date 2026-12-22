"""Leitura da tela do Higher or Lower: pergunta, carta atual e dicas da próxima carta.

A leitura não usa posições fixas de pixel: ela se ancora nos textos que o OCR acha
("WILL THE NEXT ... BE HIGHER OR LOWER?", linha PAC SHO PAS DRI DEF PHY) e nos
círculos da aba NEXT CARD na borda direita. Assim funciona em qualquer celular/escala.
"""
from __future__ import annotations

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

POSICOES = {"ST", "CF", "LW", "RW", "LM", "RM", "CAM", "CM", "CDM", "LB", "RB", "LWB", "RWB", "CB", "GK"}
ROTULOS = ("PAC", "SHO", "PAS", "DRI", "DEF", "PHY")
PERGUNTA = {"RATING": "ovr", "OVERALL": "ovr", "OVR": "ovr", "GERAL": "ovr", "NOTA": "ovr",
            "PAC": "pac", "SHO": "sho", "PAS": "pas", "DRI": "dri", "DEF": "def", "PHY": "phy",
            "PACE": "pac", "SHOOTING": "sho", "PASSING": "pas", "DRIBBLING": "dri",
            "DEFENDING": "def", "DEFENSE": "def", "PHYSICAL": "phy", "PHYSICALITY": "phy"}
# Escudos que a base traz diferentes do jogo, recortados de prints. Vêm com o app: trocar o pacote de cartas não os apaga.
REFERENCIAS = Path(__file__).parent / "referencias"
PASTAS = {"tipos": "tipo", "clubes": "clube", "ligas": "liga", "nacoes": "nacao"}

LADO = 96                                   # tamanho canônico do recorte de uma dica
LADO_MINI = 32                              # tamanho da miniatura usada na triagem
ESCALAS_MINI = (0.50, 0.64, 0.78, 0.92)
ESCALAS = (0.46, 0.54, 0.62, 0.66, 0.70, 0.78, 0.86, 0.94)     # 0,66: o tamanho em que o jogo desenha os escudos
MARGEM_DUVIDA = 0.05                        # diferença de nota abaixo da qual dois modelos contam como empate
PESO_SOBRA = 0.35                           # desconto pela fração do desenho que o modelo não cobre
PESO_COR = 0.004                            # desconto por unidade de diferença média de cor (0-255)
MATIZ = {"rare_gold": 47.0, "rare_bronze": 29.0}    # graus, no miolo da carta. Mesmo desenho: a nota quase empata sempre
FOLGA_MATIZ = 4.0                           # tão perto do meio entre os dois matizes, a dúvida continua


@dataclass
class Caixa:
    x0: float
    y0: float
    x1: float
    y1: float
    texto: str
    conf: float

    @property
    def cx(self): return (self.x0 + self.x1) / 2
    @property
    def cy(self): return (self.y0 + self.y1) / 2
    @property
    def h(self): return self.y1 - self.y0
    @property
    def w(self): return self.x1 - self.x0


@dataclass
class Dica:
    campo: str                 # tipo | clube | liga | nacao | posicao | desconhecida
    valor: object              # id (int), nome do tipo (str) ou posição (str)
    conf: float                # 0..1
    circulo: tuple             # (cx, cy, r) na imagem original
    segundo: tuple | None = None   # (campo, valor, conf) do 2º colocado, para depuração
    alternativas: list = field(default_factory=list)   # outros valores quase empatados (leitura em dúvida)


@dataclass
class Leitura:
    ok: bool = False                       # True quando dá para aconselhar
    motivo: str = ""                       # por que não deu: código de "estado.<motivo>" nos textos
    stat: str | None = None                # ovr, pac, ...
    atual: int | None = None               # valor do status na carta atual
    nome: str | None = None
    ovr: int | None = None
    pos: str | None = None
    stats: dict = field(default_factory=dict)
    dicas: list = field(default_factory=list)
    sequencia: int | None = None           # STREAK, se lido
    pontos: int | None = None              # CURRENT POINTS, se lido
    pulos: int | None = None               # bolinhas acesas do painel SKIPS, se ele apareceu
    recorde: int | None = None             # BEST STREAK do menu ou PERSONAL BEST do fim, se lido
    resultado: bool = False                # tela RESULTS: a run acabou e os pontos foram creditados
    caixas: list = field(default_factory=list)
    recorte: tuple = (0, 0, 0, 0)          # x0,y0,x1,y1 da área útil dentro do frame
    largura: int = 0                       # largura (px) da área útil: abaixo de ~450 a leitura fica frágil

    def assinatura(self) -> tuple:
        return (self.stat, self.atual, self.nome, self.ovr,
                tuple((d.campo, d.valor, tuple(d.alternativas)) for d in self.dicas))


# ------------------------------------------------------------ banco de dicas
class BancoDicas:
    """Imagens de referência (escudos, bandeiras, ligas, tipos de carta)."""

    def __init__(self, pasta: str | Path):
        self.itens = []          # (campo, valor)
        self.rgba = []           # por item: lista de (cor_premultiplicada float32, alpha float32) por escala
        grupos = {}              # miniaturas empilhadas por tamanho, para a triagem em bloco
        pasta = Path(pasta)
        for sub, campo in PASTAS.items():
            for arq in [*sorted((pasta / sub).glob("*.png")), *sorted((REFERENCIAS / sub).glob("*.png"))]:
                img = cv2.imread(str(arq), cv2.IMREAD_UNCHANGED)
                if img is None:
                    continue
                img = self._normalizar(img)
                if img is None:
                    continue
                valor = arq.stem if campo == "tipo" else (int(arq.stem) if arq.stem.isdigit() else arq.stem)
                for e in ESCALAS_MINI:
                    cor, a = self._escalar(img, e, LADO_MINI)
                    grupos.setdefault(a.shape[:2], []).append((len(self.itens), cor, a))
                self.itens.append((campo, valor))
                self.rgba.append([self._escalar(img, e) for e in ESCALAS])
        self.mini = [(th, tw, np.array([i for i, _, _ in g]), np.stack([c for _, c, _ in g]), np.stack([a for _, _, a in g]))
                     for (th, tw), g in grupos.items()]
        self._pool = ThreadPoolExecutor(4, thread_name_prefix="banco")

    def __len__(self):
        return len(self.itens)

    @staticmethod
    def _normalizar(img):
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
        elif img.shape[2] == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
        a = img[..., 3]
        ys, xs = np.where(a > 24)
        if len(xs) < 20:
            return None
        return img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]

    @staticmethod
    def _escalar(img, escala, lado=None):
        h, w = img.shape[:2]
        f = ((lado or LADO) * escala) / max(h, w)
        nw, nh = max(4, round(w * f)), max(4, round(h * f))
        r = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA).astype(np.float32)
        a = r[..., 3:4] / 255.0
        return r[..., :3] * a, a

    @staticmethod
    def _nota(alvo: np.ndarray, modelos: list, fundo: np.ndarray, frente: np.ndarray) -> float:
        melhor = -1.0
        H, W = alvo.shape[:2]
        total_frente = float(frente.sum()) or 1.0
        for cor, a in modelos:
            t = (cor + (1.0 - a) * fundo).astype(np.float32)
            th, tw = t.shape[:2]
            if th > H or tw > W:
                continue
            r = cv2.matchTemplate(alvo, t, cv2.TM_CCOEFF_NORMED)
            _, forma, _, (px, py) = cv2.minMaxLoc(r)
            # a correlação quase não enxerga cor (ouro x prata x bronze têm a mesma forma):
            # desconta a diferença média de cor nos pixels opacos do modelo.
            opaco = a[..., 0] > 0.6
            dif = np.abs(alvo[py:py + th, px:px + tw] - t)[opaco].mean() if opaco.any() else 255.0
            # e desconta o que sobra do desenho fora do modelo (ex.: bandeira da Alemanha
            # encaixada em 2/3 da da Espanha, com a faixa preta caindo no fundo escuro).
            coberto = float((frente[py:py + th, px:px + tw] & (a[..., 0] > 0.3)).sum())
            sobra = 1.0 - coberto / total_frente
            melhor = max(melhor, float(forma) - PESO_COR * float(dif) - PESO_SOBRA * sobra)
        return melhor

    @staticmethod
    def _ouro_ou_bronze(notas: list, limpo: np.ndarray, fundo: np.ndarray) -> list:
        """Entre ouro e bronze quem decide é o matiz do miolo da carta: o outro sai do empate.
        Sem o fundo na conta, a carta que ainda está aparecendo (meio transparente) dá o mesmo matiz."""
        par = [n for n in notas if n[0] == "tipo" and n[1] in MATIZ]
        if len(par) < 2 or par[0] != notas[0]:
            return notas
        m = slice(round(LADO * 0.38), round(LADO * 0.62))
        b, g, r = limpo[m, m].mean(axis=(0, 1)) - fundo
        if not r > g > b:                               # nem ouro nem bronze: fica a dúvida
            return notas
        desvio = 60.0 * (g - b) / (r - b) - sum(MATIZ.values()) / 2
        if abs(desvio) < FOLGA_MATIZ:
            return notas
        certo = "rare_gold" if desvio > 0 else "rare_bronze"
        nota = next(n[2] for n in par if n[1] == certo)
        notas = [(c, v, min(n, nota - 2 * MARGEM_DUVIDA) if c == "tipo" and v in MATIZ and v != certo else n) for c, v, n in notas]
        return sorted(notas, key=lambda t: -t[2])

    def _triagem(self, grupos: list, alvo: np.ndarray, fundo: np.ndarray, frente: np.ndarray) -> np.ndarray:
        """A mesma conta de _nota para todas as miniaturas de uma vez (multiplicação de matrizes
        no lugar de ~3.800 chamadas a matchTemplate). Devolve a melhor nota de cada item
        entre os grupos recebidos (-1 para quem não está neles)."""
        notas = np.full(len(self.itens), -1.0, dtype=np.float32)
        total_frente = float(frente.sum()) or 1.0
        for th, tw, idx, cor, a in grupos:
            t = cor + (1.0 - a) * fundo                                               # (n, th, tw, 3)
            jan = np.lib.stride_tricks.sliding_window_view(alvo, (th, tw), axis=(0, 1))
            jan = jan.reshape(-1, 3, th, tw).transpose(0, 2, 3, 1)                    # (posições, th, tw, 3)
            frentes = np.lib.stride_tricks.sliding_window_view(frente, (th, tw)).reshape(-1, th * tw)
            tc = (t - t.mean(axis=(1, 2), keepdims=True)).reshape(len(t), -1)
            jc = (jan - jan.mean(axis=(1, 2), keepdims=True)).reshape(len(jan), -1)
            norma = np.sqrt((tc ** 2).sum(axis=1))[:, None] * np.sqrt((jc ** 2).sum(axis=1))[None, :]
            r = (tc @ jc.T) / np.maximum(norma, 1e-6)
            pos = r.argmax(axis=1)
            forma = r[np.arange(len(t)), pos]
            opaco = a[..., 0] > 0.6
            n_opaco = opaco.sum(axis=(1, 2))
            dif = (np.abs(jan[pos] - t).mean(axis=3) * opaco).sum(axis=(1, 2)) / np.maximum(n_opaco, 1)
            dif[n_opaco == 0] = 255.0
            coberto = (frentes[pos] & (a[..., 0] > 0.3).reshape(len(t), -1)).sum(axis=1)
            nota = forma - PESO_COR * dif - PESO_SOBRA * (1.0 - coberto / total_frente)
            np.maximum.at(notas, idx, nota.astype(np.float32))
        return notas

    def identificar(self, recorte: np.ndarray, pre: int = 40):
        """recorte: quadrado BGR em volta do círculo da dica (qualquer tamanho).
        Devolve [(campo, valor, nota)] em ordem decrescente."""
        if not self.itens:
            return []
        rec = cv2.resize(recorte, (LADO, LADO), interpolation=cv2.INTER_AREA)
        yy, xx = np.mgrid[0:LADO, 0:LADO]
        d2 = (xx - LADO / 2) ** 2 + (yy - LADO / 2) ** 2
        dentro = d2 <= (LADO * 0.40) ** 2
        px = rec[dentro].astype(np.float32)
        brilho = px.sum(axis=1)
        fundo = np.median(px[brilho <= np.percentile(brilho, 12)], axis=0)
        if (np.abs(px - fundo).max(axis=1) > 34).sum() < 60:
            return []                                   # círculo vazio
        # Lado de fora do círculo pintado da cor do fundo: o anel não atrapalha.
        limpo = rec.astype(np.float32)
        limpo[d2 > (LADO * 0.43) ** 2] = fundo
        # Triagem em miniatura com todos os modelos; depois nota fina só nos melhores.
        frente = (np.abs(limpo - fundo).max(axis=2) > 34) & (d2 <= (LADO * 0.43) ** 2)
        mini = cv2.resize(limpo, (LADO_MINI, LADO_MINI), interpolation=cv2.INTER_AREA)
        frente_mini = cv2.resize(frente.astype(np.uint8), (LADO_MINI, LADO_MINI), interpolation=cv2.INTER_AREA) > 0
        partes = self._pool.map(lambda k: self._triagem(self.mini[k::8], mini, fundo, frente_mini), range(8))
        tri = np.max(list(partes), axis=0)
        ordem = np.argsort(-tri)[:pre]
        finas = self._pool.map(lambda i: self._nota(limpo, self.rgba[i], fundo, frente), ordem)
        notas = [(*self.itens[i], n) for i, n in zip(ordem, finas)]
        notas.sort(key=lambda t: -t[2])
        vistos = set()                                  # duas referências do mesmo clube contam uma vez, com a melhor nota
        notas = [n for n in notas if not (n[:2] in vistos or vistos.add(n[:2]))]
        return self._ouro_ou_bronze(notas, limpo, fundo)


# ------------------------------------------------------------------ leitor
class Leitor:
    def __init__(self, pasta_assets: str | Path, largura_ocr: int = 640, nota_minima: float = 0.50,
                 threads_ocr: int = 6):
        from rapidocr import RapidOCR
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        # Sem limite, o onnxruntime usa todos os núcleos e eles se atrapalham: num PC de 20 núcleos
        # o OCR leva ~2,5 s; com 6 threads, ~0,4 s, com o mesmo texto lido.
        threads = max(1, min(int(threads_ocr), os.cpu_count() or 1))
        self.ocr = RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False,
                                    "EngineConfig.onnxruntime.intra_op_num_threads": threads,
                                    "EngineConfig.onnxruntime.enable_cpu_mem_arena": True})
        self.banco = BancoDicas(pasta_assets)
        self.largura_ocr = largura_ocr
        self.nota_minima = nota_minima
        self._memo = {}
        self._fundo = ThreadPoolExecutor(1, thread_name_prefix="dicas")

    def aquecer(self):
        """A primeira inferência é ~2x mais lenta: gasta ela aqui, antes da primeira rodada."""
        self._texto(np.zeros((1280, 592, 3), np.uint8))
        self._so_reconhecer(np.zeros((48, 320, 3), np.uint8))

    # -- utilidades ---------------------------------------------------------
    @staticmethod
    def area_util(frame: np.ndarray) -> tuple:
        """Acha a tela do celular dentro do frame: tira margens lisas e, se o programa de espelhamento
        mostrar o celular pequeno no meio da janela (barras pretas, barra de ferramentas), recorta só ele."""
        H, W = frame.shape[:2]
        amostra = np.ascontiguousarray(frame[::2, ::2])

        def com_desenho(eixo):                       # colunas/linhas com desvio padrão > 8 em algum canal
            n = amostra.shape[eixo]
            soma = cv2.reduce(amostra, eixo, cv2.REDUCE_SUM, dtype=cv2.CV_64F)
            soma2 = cv2.reduce(amostra, eixo, cv2.REDUCE_SUM2, dtype=cv2.CV_64F)
            return np.flatnonzero((soma2 / n - (soma / n) ** 2).reshape(-1, 3).max(axis=1) > 64.0) * 2

        cols, lins = com_desenho(0), com_desenho(1)
        if len(cols) < 25 or len(lins) < 25:
            return 0, 0, W, H
        x0, y0, x1, y1 = int(cols[0]), int(lins[0]), min(W, int(cols[-1]) + 2), min(H, int(lins[-1]) + 2)

        # Maior mancha "acesa" em formato de retrato = a tela do jogo.
        sub = frame[y0:y1, x0:x1]
        f = 320.0 / sub.shape[1]
        peq = cv2.resize(sub, (320, max(8, round(sub.shape[0] * f))), interpolation=cv2.INTER_AREA)
        m = (peq.max(axis=2) > 34).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        n, _, est, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        melhor = None
        for k in range(1, n):
            cx, cy, cw, ch, area = (int(v) for v in est[k])
            if ch >= 1.25 * cw and area >= 0.04 * m.size and area >= 0.6 * cw * ch:
                if melhor is None or area > melhor[4]:
                    melhor = (cx, cy, cw, ch, area)
        if melhor is not None and melhor[2] < 0.92 * 320:
            cx, cy, cw, ch, _ = melhor
            folga = int(ch * 0.15)
            nx0, nx1 = x0 + int(cx / f), x0 + int(round((cx + cw) / f))
            ny0 = y0 + int(max(0, cy - folga) / f)
            ny1 = y0 + int(round(min(peq.shape[0], cy + ch + folga) / f))
            return nx0, ny0, min(W, nx1), min(H, ny1)
        return x0, y0, x1, y1

    def _texto(self, img: np.ndarray) -> list:
        H, W = img.shape[:2]
        f = min(2.0, self.largura_ocr / W)          # janela pequena: amplia para o OCR enxergar as letras
        if f < 1:
            peq = cv2.resize(img, (round(W * f), round(H * f)), interpolation=cv2.INTER_AREA)
        elif f > 1.15:
            peq = cv2.resize(img, (round(W * f), round(H * f)), interpolation=cv2.INTER_CUBIC)
        else:
            f, peq = 1.0, img
        r = self.ocr(peq, use_det=True, use_cls=False, use_rec=True)   # sempre explícito: as opções ficam "grudadas" entre chamadas
        caixas = []
        if r is None or getattr(r, "boxes", None) is None or r.txts is None:
            return caixas
        for b, t, s in zip(r.boxes, r.txts, r.scores):
            xs = [p[0] / f for p in b]
            ys = [p[1] / f for p in b]
            caixas.append(Caixa(min(xs), min(ys), max(xs), max(ys), str(t).strip(), float(s)))
        return caixas

    @staticmethod
    def _parece_texto(rec: np.ndarray) -> bool:
        """Dica de posição = poucas letras brancas sobre fundo escuro (sem cor)."""
        h, w = rec.shape[:2]
        m = int(min(h, w) * 0.18)
        miolo = rec[m:h - m, m:w - m]
        hsv = cv2.cvtColor(miolo, cv2.COLOR_BGR2HSV)
        claro = hsv[..., 2] > 150
        if claro.mean() < 0.04 or claro.mean() > 0.55:
            return False
        return float(np.median(hsv[..., 1][claro])) < 40 and float((hsv[..., 2] < 70).mean()) > 0.35

    def _so_reconhecer(self, img: np.ndarray) -> str:
        try:
            r = self.ocr(img, use_det=False, use_cls=False, use_rec=True)
            return str(r.txts[0]).strip() if r is not None and r.txts else ""
        except Exception:
            return ""

    # -- etapas -------------------------------------------------------------
    @staticmethod
    def _linha_rotulos(caixas: list):
        """Caixas da linha PAC SHO PAS DRI DEF PHY (pode vir em mais de uma caixa)."""
        linha = []
        for c in caixas:
            letras = re.sub(r"[^A-Z]", "", c.texto.upper())      # o OCR às vezes cola: "PACSHO PAS"
            achados = re.findall(r"PAC|SHO|PAS|DRI|DEF|PHY", letras)
            if letras and re.fullmatch(r"(?:PAC|SHO|PAS|DRI|DEF|PHY)+", letras) and not re.search(r"\d", c.texto):
                linha.append((c, achados))
            elif len(set(achados)) >= 3 and len(letras) <= 20:
                # imagem ruim: o OCR errou um ou dois rótulos ("DR D4F"), mas é a linha inteira
                linha.append((c, list(ROTULOS)))
        if not linha:
            # último recurso (imagem muito ruim): pedaços soltos com pelo menos um rótulo cada,
            # na mesma altura, que juntos somem 3 ou mais rótulos diferentes
            soltos = []
            for c in caixas:
                letras = re.sub(r"[^A-Z]", "", c.texto.upper())
                achados = re.findall(r"PAC|SHO|PAS|DRI|DEF|PHY", letras)
                if achados and len(letras) <= 20:
                    soltos.append((c, achados))
            for ref, _ in soltos:
                grupo = [(c, a) for c, a in soltos if abs(c.cy - ref.cy) < ref.h * 0.8]
                if len({r for _, a in grupo for r in a}) >= 3:
                    x0 = min(c.x0 for c, _ in grupo); x1 = max(c.x1 for c, _ in grupo)
                    y0 = min(c.y0 for c, _ in grupo); y1 = max(c.y1 for c, _ in grupo)
                    largura_tela = max(c.x1 for c in caixas)
                    return {"x0": x0, "x1": x1, "y0": y0, "y1": y1, "h": ref.h,
                            "n": 12 if (x1 - x0) > 0.62 * largura_tela else 6,   # largo demais = duas cartas
                            "caixas": [c for c, _ in grupo]}
            return None
        # fica com o grupo de mesma altura que tiver mais rótulos
        linha.sort(key=lambda t: -len(t[1]))
        ref = linha[0][0]
        grupo = [(c, p) for c, p in linha if abs(c.cy - ref.cy) < ref.h * 0.8]
        # Duas cartas na tela repetem rótulo. Sem repetição é uma só, mesmo que a soma passe de 6: a linha lida pela metade
        # ("DRI9DEF PHY") conta como inteira e se somaria aos outros pedaços, e a rodada toda pareceria revelação.
        lidos = [r for c, _ in grupo for r in re.findall(r"PAC|SHO|PAS|DRI|DEF|PHY", re.sub(r"[^A-Z]", "", c.texto.upper()))]
        total = sum(len(p) for _, p in grupo) if len(lidos) > len(set(lidos)) else 6
        x0 = min(c.x0 for c, _ in grupo); x1 = max(c.x1 for c, _ in grupo)
        y0 = min(c.y0 for c, _ in grupo); y1 = max(c.y1 for c, _ in grupo)
        return {"x0": x0, "x1": x1, "y0": y0, "y1": y1, "h": ref.h, "n": total,
                "caixas": [c for c, _ in grupo]}

    @staticmethod
    def _placar(caixas: list) -> tuple:
        """(sequência, pontos, é a tela RESULTS), cada número None se não lido. Ignora BEST/AVERAGE/WIN STREAK, do menu e do fim."""
        def embaixo(rotulo, numero):
            for c in caixas:
                if re.sub(r"[^A-Z]", "", c.texto.upper()) == rotulo:
                    emb = [(o.cy, m[1]) for o in caixas if o is not c and (m := re.fullmatch(numero, o.texto))
                           and 0 < o.cy - c.cy < c.h * 3.5 and abs(o.cx - c.cx) < c.w * 0.7]
                    if emb:
                        return int(re.sub(r"\D", "", min(emb)[1]))
        rotulos = {re.sub(r"[^A-Z]", "", c.texto.upper()) for c in caixas}
        return (embaixo("STREAK", r"(\d{1,4})"), embaixo("CURRENTPOINTS", r"\D{0,2}(\d{1,3}(?:[.,]?\d{3})*)"),
                "RESULTS" in rotulos and bool(rotulos & {"WINSTREAK", "PERSONALBEST", "LTMPOINTS"}))      # entram um a um

    @staticmethod
    def _recorde(caixas: list) -> int | None:
        """BEST STREAK tem o número embaixo; PERSONAL BEST, ao lado."""
        for c in caixas:
            rotulo = re.sub(r"[^A-Z]", "", c.texto.upper())
            for o in caixas:
                if re.fullmatch(r"\d{1,4}", o.texto) and (
                        rotulo == "BESTSTREAK" and 0 < o.cy - c.cy < c.h * 3.5 and abs(o.cx - c.cx) < c.w * 0.7
                        or rotulo == "PERSONALBEST" and abs(o.cy - c.cy) < c.h and 0 < o.x0 - c.x1 < c.w):
                    return int(o.texto)
        return None

    @staticmethod
    def _pulos(img: np.ndarray, caixas: list) -> int | None:
        """Conta as bolinhas acesas (laranja) logo abaixo da palavra SKIPS."""
        c = next((c for c in caixas if re.sub(r"[^A-Z]", "", c.texto.upper()) == "SKIPS"), None)
        if c is None:
            return None
        rec = img[int(c.y1):int(c.y1 + c.h * 1.7), int(max(0, c.cx - c.w * 0.7)):int(c.cx + c.w * 0.8)]
        if rec.size == 0:
            return None
        hsv = cv2.cvtColor(rec, cv2.COLOR_BGR2HSV)
        aceso = cv2.inRange(hsv, (8, 130, 170), (30, 255, 255))
        _, _, est, _ = cv2.connectedComponentsWithStats(aceso)
        minimo = (c.w * 0.13) ** 2
        return min(3, sum(1 for _, _, w, h, area in est[1:] if area >= minimo and 0.6 < w / h < 1.6))

    @staticmethod
    def _pergunta(caixas: list, rot) -> str | None:
        ignorar = set(id(c) for c in (rot["caixas"] if rot else []))
        melhor = None
        for c in caixas:
            if id(c) in ignorar:
                continue
            txt = c.texto.upper()
            pal = re.findall(r"[A-Z]+", txt)
            achados = [PERGUNTA[p] for p in pal if p in PERGUNTA]
            if len(set(achados)) != 1 or len(pal) < 4:
                continue
            pts = ("?" in txt) + ("NEXT" in pal) + ("HIGHER" in pal) + ("LOWER" in pal)
            if rot and c.cy > rot["y1"]:
                pts += 1
            if melhor is None or pts > melhor[0]:
                melhor = (pts, achados[0])
        return melhor[1] if melhor and melhor[0] >= 1 else None

    @staticmethod
    def _valores(caixas: list, rot) -> dict:
        """Números logo abaixo da linha de rótulos -> {pac: 87, ...}"""
        cand = [c for c in caixas
                if rot["y1"] - rot["h"] * 0.4 < c.cy < rot["y1"] + rot["h"] * 2.2
                and c.x1 > rot["x0"] - rot["h"] and c.x0 < rot["x1"] + rot["h"]
                and re.search(r"\d", c.texto) and c not in rot["caixas"]]
        cand.sort(key=lambda c: c.x0)
        fichas = []
        for c in cand:
            fichas += re.findall(r"\d+", c.texto.replace("O", "0").replace("o", "0"))
        if len(fichas) == 6 and all(1 <= len(f) <= 2 for f in fichas):
            nums = [int(f) for f in fichas]
        else:
            dig = "".join(fichas)
            if len(dig) != 12:
                return {}
            nums = [int(dig[i:i + 2]) for i in range(0, 12, 2)]
        return dict(zip(("pac", "sho", "pas", "dri", "def", "phy"), nums))

    @staticmethod
    def _cabecalho(caixas: list, rot) -> tuple:
        """Overall, posição e nome da carta atual."""
        cx_card = (rot["x0"] + rot["x1"]) / 2
        larg = rot["x1"] - rot["x0"]
        acima = [c for c in caixas if c.y1 <= rot["y0"] + rot["h"] * 0.3 and c.cy > rot["y0"] - larg * 1.3
                 and rot["x0"] - larg * 0.25 < c.cx < rot["x1"] + larg * 0.25]
        ovr = pos = nome = None
        nums = [c for c in acima if re.fullmatch(r"\d{2}", c.texto) and c.cx < cx_card and c.h > rot["h"] * 1.4]
        if nums:
            cov = max(nums, key=lambda c: c.h)
            ovr = int(cov.texto)
            abaixo = [c for c in acima if c.texto.upper() in POSICOES and c.cy > cov.cy and abs(c.cx - cov.cx) < cov.w * 1.2]
            if abaixo:
                pos = min(abaixo, key=lambda c: c.cy).texto.upper()
        nomes = [c for c in acima if rot["y0"] - c.y1 < rot["h"] * 1.6 and re.search(r"[A-Za-zÀ-ÿ]{2}", c.texto)
                 and c.texto.upper() not in POSICOES]
        if nomes:
            nome = max(nomes, key=lambda c: c.y1).texto          # o texto mais colado nos rótulos (não o da camisa)
        return ovr, pos, nome

    @staticmethod
    def _circulos(img: np.ndarray) -> list:
        """Círculos da aba NEXT CARD (borda direita), de cima para baixo: [(cx, cy, r)]."""
        H, W = img.shape[:2]
        f = 480.0 / W
        peq = cv2.resize(img, (480, round(H * f)), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
        x0 = int(480 * 0.68)
        g = cv2.GaussianBlur(cv2.cvtColor(peq[:, x0:], cv2.COLOR_BGR2GRAY), (5, 5), 1.2)
        c = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1.2, minDist=480 * 0.085, param1=120, param2=22,
                             minRadius=int(480 * 0.036), maxRadius=int(480 * 0.078))
        if c is None:
            return []
        bordas = cv2.Canny(g, 60, 120)
        ang = np.linspace(0, 2 * np.pi, 48, endpoint=False)

        def inteiro(x, y, r):
            """Fração do contorno que tem borda de verdade (anel completo ~1; arco solto ~0,4)."""
            ok = 0
            for a in ang:
                achou = False
                for dr in (-2, -1, 0, 1, 2):
                    px, py = int(round(x + (r + dr) * np.cos(a))), int(round(y + (r + dr) * np.sin(a)))
                    if 0 <= py < bordas.shape[0] and 0 <= px < bordas.shape[1] and bordas[py, px]:
                        achou = True
                        break
                ok += achou
            return ok / len(ang)

        cand = [(float(x), float(y), float(r), inteiro(x, y, r)) for x, y, r in c[0] if (x + x0) >= 480 * 0.74]
        melhor, melhor_pts = None, 0.0
        for base in cand:
            alin = sorted((o for o in cand if abs(o[0] - base[0]) <= 0.30 * max(o[2], base[2])), key=lambda o: o[1])
            for a in alin:
                for b in alin:
                    passo = b[1] - a[1]
                    r_par = max(a[2], b[2])
                    if not (2.0 * r_par <= passo <= 3.3 * r_par):
                        continue
                    # todos os círculos alinhados que caem na "régua" a + k*passo
                    membros = {}
                    for o in alin:
                        k = (o[1] - a[1]) / passo
                        if abs(k - round(k)) <= 0.13 and -3 <= round(k) <= 4 and 0.55 * r_par <= o[2] <= 1.3 * r_par:
                            membros[int(round(k))] = o
                    if 0 not in membros:                # o raio do próprio `a` destoa do par
                        continue
                    ks = sorted(membros)
                    # só o trecho sem falhas que contém k=0. São no máximo 3 dicas: um par vizinho e mais um depois
                    # de uma falha já seriam 4 lugares, e o que sobra é outra coisa (o canto do painel SKIPS)
                    trecho = [0]
                    for k in [k for k in ks if k > 0]:
                        if k - trecho[-1] == 1:
                            trecho.append(k)
                    for k in reversed([k for k in ks if k < 0]):
                        if trecho[0] - k == 1:
                            trecho.insert(0, k)
                    pts = sum(membros[k][3] for k in trecho)
                    if len(trecho) >= 2 and pts > melhor_pts:
                        melhor_pts = pts
                        melhor = [membros[k] for k in trecho]
        if melhor is None or melhor_pts / len(melhor) < 0.55:
            return []
        pontos = melhor
        raios = sorted(o[2] for o in pontos)
        r_ref = raios[len(raios) // 2]
        xm = float(np.median([o[0] for o in pontos]))
        return [((xm + x0) / f, o[1] / f, r_ref / f) for o in pontos]

    @staticmethod
    def _recorte_dica(img: np.ndarray, circ: tuple) -> np.ndarray:
        cx, cy, r = circ
        H, W = img.shape[:2]
        return img[int(max(0, cy - r)):int(min(H, cy + r)), int(max(0, cx - r)):int(min(W, cx + r))]

    def _notas(self, rec: np.ndarray) -> list:
        chave = (cv2.resize(rec, (12, 12), interpolation=cv2.INTER_AREA) >> 4).tobytes()
        if chave not in self._memo:                 # mesma rodada relida: não recalcula
            if len(self._memo) > 64:
                self._memo.clear()
            self._memo[chave] = self.banco.identificar(rec)
        return self._memo[chave]

    def _adiantar(self, img: np.ndarray) -> list:
        """Acha os círculos e já reconhece as imagens das dicas enquanto o OCR trabalha."""
        circulos = self._circulos(img)
        for circ in circulos:
            rec = self._recorte_dica(img, circ)
            if rec.size and not self._parece_texto(rec):
                self._notas(rec)
        return circulos

    def _ler_dica(self, img: np.ndarray, circ: tuple, caixas: list) -> Dica:
        cx, cy, r = circ
        dentro = [c for c in caixas if abs(c.cx - cx) < r * 0.9 and abs(c.cy - cy) < r * 0.8]
        for c in dentro:
            t = re.sub(r"[^A-Z]", "", c.texto.upper())
            if t in POSICOES:
                return Dica("posicao", t, max(0.5, c.conf), circ)
        rec = self._recorte_dica(img, circ)
        if rec.size == 0:
            return Dica("desconhecida", None, 0.0, circ)
        if self._parece_texto(rec):
            # letras brancas no fundo escuro: é a posição (o OCR geral pode ter colado a borda da aba, "LMB")
            m = int(r * 0.22)
            t = re.sub(r"[^A-Z]", "", self._so_reconhecer(rec[m * 2:rec.shape[0] - m * 2, m:rec.shape[1] - m]).upper())
            if t in POSICOES:
                return Dica("posicao", t, 0.9, circ)
            for c in dentro:                      # último recurso: prefixo do que o OCR geral leu
                bruto = re.sub(r"[^A-Z]", "", c.texto.upper())
                for n in (3, 2):
                    if bruto[:n] in POSICOES:
                        return Dica("posicao", bruto[:n], 0.6, circ)
        notas = self._notas(rec)
        if notas and notas[0][2] >= self.nota_minima:
            seg = notas[1] if len(notas) > 1 else None
            alt = [v for c, v, n in notas[1:4] if c == notas[0][0] and notas[0][2] - n < MARGEM_DUVIDA]
            return Dica(notas[0][0], notas[0][1], notas[0][2], circ, seg, alt)
        # sem imagem que bata: pode ser a posição que o OCR geral deixou passar
        m = int(r * 0.18)
        t = re.sub(r"[^A-Z]", "", self._so_reconhecer(rec[m:rec.shape[0] - m, m:rec.shape[1] - m]).upper())
        if t in POSICOES:
            return Dica("posicao", t, 0.5, circ)
        seg = notas[0] if notas else None
        return Dica("desconhecida", None, notas[0][2] if notas else 0.0, circ, seg)

    # -- principal ----------------------------------------------------------
    def ler(self, frame: np.ndarray) -> Leitura:
        L = Leitura()
        x0, y0, x1, y1 = self.area_util(frame)
        L.recorte = (x0, y0, x1, y1)
        img = frame[y0:y1, x0:x1]
        L.largura = int(img.shape[1])
        if img.shape[0] < 200 or img.shape[1] < 150:
            L.motivo = "janela_pequena"
            return L
        adiantado = self._fundo.submit(self._adiantar, img)
        caixas = self._texto(img)
        L.caixas = caixas
        if not caixas:
            L.motivo = "procurando"
            return L

        L.sequencia, L.pontos, L.resultado = self._placar(caixas)
        L.recorde, L.pulos = self._recorde(caixas), self._pulos(img, caixas)

        rot = self._linha_rotulos(caixas)
        L.stat = self._pergunta(caixas, rot)
        if rot is None:
            L.motivo = "procurando"
            return L
        if rot["n"] > 6:
            L.motivo = "revelando"
            return L
        L.stats = self._valores(caixas, rot)
        L.ovr, L.pos, L.nome = self._cabecalho(caixas, rot)
        if L.stat is None:
            L.motivo = "sem_pergunta"
            return L

        for circ in adiantado.result():
            L.dicas.append(self._ler_dica(img, circ, caixas))
        if not L.dicas:
            L.motivo = "sem_dicas"             # o app ainda dá a taxa geral, com aviso

        L.atual = L.ovr if L.stat == "ovr" else L.stats.get(L.stat)
        L.ok = True                            # o app ainda pode completar 'atual' pela base
        return L


def desenhar(frame: np.ndarray, L: Leitura, titulo: str = "") -> np.ndarray:
    """Imagem de depuração: o que foi lido e onde."""
    vis = frame.copy()
    ox, oy = L.recorte[0], L.recorte[1]
    for c in L.caixas:
        cv2.rectangle(vis, (int(c.x0 + ox), int(c.y0 + oy)), (int(c.x1 + ox), int(c.y1 + oy)), (0, 200, 255), 1)
    if L.recorte[2] > L.recorte[0]:                      # onde ele acha que está o celular
        cv2.rectangle(vis, (L.recorte[0], L.recorte[1]), (L.recorte[2] - 1, L.recorte[3] - 1), (255, 120, 0), 1)
    for d in L.dicas:
        cx, cy, r = d.circulo
        cor = (0, 255, 0) if d.campo != "desconhecida" else (0, 0, 255)
        cv2.circle(vis, (int(cx + ox), int(cy + oy)), int(r), cor, 2)
        txt = f"{d.campo}:{d.valor}{'?' if d.alternativas else ''} {d.conf:.2f}"
        esc = max(0.4, r / 70)
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, esc, 1)
        px, py = int(cx + ox - r - tw - 8), int(cy + oy + th / 2)
        cv2.rectangle(vis, (px - 3, py - th - 4), (px + tw + 3, py + 5), (0, 0, 0), -1)
        cv2.putText(vis, txt, (px, py), cv2.FONT_HERSHEY_SIMPLEX, esc, cor, 1, cv2.LINE_AA)
    if titulo:
        cv2.rectangle(vis, (0, 0), (vis.shape[1], 26), (0, 0, 0), -1)
        cv2.putText(vis, titulo, (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return vis
