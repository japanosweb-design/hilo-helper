"""Ajudante do Higher or Lower (MADFUT 27): mostra ACIMA / ABAIXO e a confiança.

Uso:
  python -m hol                          abre a janelinha e acompanha o celular espelhado
  python -m hol --imagem print.png       analisa uma imagem salva (teste/calibração)
  python -m hol --listar-janelas         mostra os títulos das janelas abertas
  python -m hol --gravar                 desenvolvimento: também salva telas e leituras em debug/
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import logging.handlers
import queue
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from . import VERSAO, captura, rede
from .motor import Motor, PESOS_PADRAO, Previsao, sem_acento
from .pastas import DADOS, REGISTROS, USUARIO, ler_preferencias
from .visao import BancoDicas, Leitor, Leitura, desenhar

NOME_STAT = {"ovr": "RATING", "pac": "PAC", "sho": "SHO", "pas": "PAS", "dri": "DRI", "def": "DEF", "phy": "PHY"}
log = logging.getLogger("hol")

CONFIG_PADRAO = {
    "captura": {"modo": "janela", "titulo_janela": ["AirMirror"], "adb": "adb", "serial": "",
                "regiao": [0, 0, 450, 950], "intervalo_ms": 80},
    "leitura": {"largura_ocr": 640, "nota_minima": 0.50, "threads_ocr": 6},
    "pesos": dict(PESOS_PADRAO),
}


def carregar_config(caminho: Path) -> dict:
    cfg = json.loads(json.dumps(CONFIG_PADRAO))
    if caminho.exists():
        try:
            usuario = json.loads(caminho.read_text(encoding="utf-8"))
            for k, v in usuario.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception as e:
            log.warning("config.json inválido (%s); usando o padrão", e)
    return cfg


@dataclass
class Fim:
    """Uma run que terminou."""
    sequencia: int
    pontos: int
    recorde: int | None = None         # o que o jogo mostra, já contando esta run
    novo_recorde: bool = False
    carta: Leitura | None = None       # a carta que encerrou a run
    resposta: Conselho | None = None   # o que o app disse nessa rodada
    nome: str = ""
    stat: str = ""
    valor: int | None = None
    chance: float | None = None        # quanto ela pesava entre as possíveis; None se estava fora delas
    app_certo: bool = False            # o lado indicado era o certo
    certezas: int = 0                  # respostas de um lado só (verde ou azul)
    riscos: int = 0                    # rodadas divididas em que a run seguiu
    pulos: int = 0
    sufoco: float | None = None        # a menor chance que o lado que saiu tinha, entre os riscos vencidos
    segundos: float = 0.0


@dataclass
class Conselho:
    """O que a leitura concluiu. Nada aqui é texto de tela: status e avisos são chaves de hol/idiomas/."""
    pronto: bool = False
    lado: str = ""                     # ACIMA | ABAIXO: para onde a conta pende, mesmo quando o melhor é pular
    veredito: str = ""                 # ACIMA | ABAIXO | PULAR: o que fazer
    certeza: bool = False              # indica um lado e a carta da tela confere com a base
    confianca: float = 0.0
    detalhe: str = ""                  # para o registro
    avisos: list = field(default_factory=list)     # [(chave, {valores})]
    status: str = ""                   # código de "estado.<status>"
    recado: tuple | None = None        # (chave, {valores}) passageiro; não mexe no resto da tela
    fim: Fim | None = None             # uma run terminou; não mexe no resto
    assinatura: tuple = ()
    leitura: Leitura | None = None
    previsao: Previsao | None = None


class Ajudante:
    """Junta leitura da tela + base de cartas. Não depende de janela nem de captura."""

    def __init__(self, cfg: dict, pasta_dados: Path = DADOS):
        self.cfg, self.pasta = cfg, Path(pasta_dados)
        self.leitor = Leitor(self.pasta / "assets", cfg["leitura"].get("largura_ocr", 640),
                             cfg["leitura"].get("nota_minima", 0.50), cfg["leitura"].get("threads_ocr", 6))
        self._ler_base()

    def _ler_base(self):
        self.motor = Motor(self.pasta / "cartas.json", self.cfg.get("pesos"))
        nomes = self.pasta / "nomes.json"
        self.nomes = json.loads(nomes.read_text(encoding="utf-8")) if nomes.exists() else {}

    def recarregar(self):
        """Depois de trocar a base de cartas, sem carregar de novo o leitor de texto."""
        self._ler_base()
        self.leitor.banco = BancoDicas(self.pasta / "assets")
        self.leitor._memo.clear()

    def rotulo(self, campo: str, valor) -> str:
        if isinstance(valor, (list, tuple)):
            return " ou ".join(self.rotulo(campo, v) for v in valor) + " (?)"
        if campo == "posicao":
            return str(valor)
        grupo = {"tipo": "tipos", "clube": "clubes", "liga": "ligas", "nacao": "nacoes"}.get(campo, "")
        return str(self.nomes.get(grupo, {}).get(str(valor), valor))

    def analisar(self, frame: np.ndarray) -> Conselho:
        L = self.leitor.ler(frame)
        if not L.ok:
            return Conselho(status=L.motivo, leitura=L)

        idx = self.motor.identificar(L.nome, L.ovr, L.pos, L.stats or None)
        carta = self.motor.carta(idx) if idx is not None else None
        atual = L.atual
        if atual is None and carta:
            atual = carta[L.stat]                   # a tela não deu o número: usa o da base
        if atual is None:
            return Conselho(status="sem_numero", leitura=L)

        reconhecidas = [d for d in L.dicas if d.campo != "desconhecida"]
        dicas = {d.campo: ([d.valor] + d.alternativas if d.alternativas else d.valor) for d in reconhecidas}
        ordem = [d.campo for d in sorted(reconhecidas, key=lambda d: d.conf)]
        prev = self.motor.prever(L.stat, int(atual), dicas, ordem_descarte=ordem,
                                 excluir_id=carta["id"] if carta else None)

        partes = [f"{NOME_STAT[L.stat]} atual {atual}"]
        partes += [self.rotulo(c, v) for c, v in prev.usadas.items()]
        partes.append(f"cartas possíveis: {prev.n}")
        avisos = []
        if not L.dicas:
            avisos.append(("aviso.sem_dicas", {}))
        n_desc = len(L.dicas) - len(reconhecidas)
        if n_desc:
            avisos.append(("aviso.desconhecidas", {"n": n_desc}))
        if prev.ignoradas:
            avisos.append(("aviso.ignoradas", {"campos": list(prev.ignoradas)}))
        if prev.n == 0:
            avisos.append(("aviso.sem_cartas", {}))
        if 0 < L.largura < 450:
            avisos.append(("aviso.janela_pequena", {}))
        # Certeza exige também que o número na tela seja o da carta na base (protege contra dígito mal lido).
        certeza = prev.unanime and carta is not None and carta[L.stat] == int(atual)
        # Só indica um lado quando todas as cartas possíveis estão nele; dividiu, o melhor é pular.
        return Conselho(pronto=True, lado=prev.lado, veredito=prev.lado if prev.unanime else "PULAR", certeza=certeza,
                        confianca=min(prev.confianca, 0.99), detalhe=" · ".join(partes), avisos=avisos,
                        assinatura=L.assinatura(), leitura=L, previsao=prev)


    def explicar_fim(self, f: Fim) -> Fim:
        """Completa o fim da run com a carta que a encerrou e a chance que ela tinha."""
        L, c = f.carta, f.resposta
        if L is None:
            return f
        i = self.motor.identificar(L.nome, L.ovr, L.pos, L.stats or None)
        f.nome = self.motor.nome[i] if i is not None else L.nome or ""
        if c is None or i is None:
            return f
        f.stat, f.valor = c.previsao.stat, int(self.motor.val[c.previsao.stat][i])
        f.chance = self.motor.chance_da_carta(c.previsao, i)
        f.app_certo = (f.valor > c.previsao.atual) == (c.lado == "ACIMA")
        return f


def resumo(c: Conselho) -> str:
    if c.veredito == "PULAR":
        return f"PULAR (pende para {c.lado}, {c.confianca * 100:.0f}%)"
    return f"{c.lado}  {'certeza' if c.certeza else f'{c.confianca * 100:.0f}%'}"


class Runs:
    """registros/runs.csv: os números de cada run terminada. Só a tela RESULTS conta: sair no meio perde os pontos."""

    COLUNAS = {"quando": datetime.fromisoformat, "sequencia": int, "pontos": int, "certezas": int, "riscos": int, "pulos": int,
               "sufoco": float, "segundos": float, "estimado": int}        # estimado: pontos calculados pela sequência

    def __init__(self, arq: Path):
        self.arq, self.ultima = arq, None
        self.fim = None                    # run já gravada, esperando a tela mostrar o recorde
        self.recorde = self.resposta = self.carta = self.pergunta = None
        self.respostas = []                # uma por rodada da run em andamento
        self.inicio = 0.0

    def ver(self, L: Leitura, resposta: Conselho | None = None) -> Fim | None:
        """Recebe cada leitura e a resposta na tela; devolve a run que acabou de terminar."""
        self.recorde = L.recorde if L.recorde is not None else self.recorde
        if L.resultado and self.ultima:
            self.fim = Fim(*self.ultima, carta=self.carta, resposta=self._da_rodada(), **self._stats(self.ultima[0]))
            self.respostas = []
            antes = self.melhor()
            self.ultima = self.carta = self.resposta = self.pergunta = None
            try:
                self._gravar(self.fim)
            except OSError as e:           # arquivo aberto no Excel, por exemplo: o resumo aparece mesmo assim
                log.error("não gravei a run em runs.csv: %s | %s", e, self._linha(self.fim))
            self.fim.novo_recorde = self.fim.sequencia > antes     # falta conferir com o recorde do jogo
        if self.fim:
            if L.resultado and L.recorde is None:
                return None                # a tela ainda está entrando
            fim, self.fim = self.fim, None
            # sem saber o recorde do jogo não dá para comemorar: o histórico do app pode ser mais curto
            fim.novo_recorde &= self.recorde is not None and fim.sequencia >= self.recorde
            fim.recorde = None if self.recorde is None else max(self.recorde, fim.sequencia)
            return fim
        if L.resultado:
            return None
        if L.sequencia is not None and L.pontos is not None:
            self.ultima = (L.sequencia, L.pontos)
        if resposta is not None and resposta is not self.resposta:
            self.resposta, self.carta = resposta, None
            self._anotar(resposta)
        if L.ok:
            self.pergunta = L
        elif L.motivo == "sem_pergunta" and L.nome:     # entre as rodadas só a carta que acabou de sair fica na tela
            self.carta = L
        return None

    @staticmethod
    def _rodada(L: Leitura) -> tuple:
        return L.sequencia, L.stat, sem_acento(L.nome or "").replace(" ", "")

    def _anotar(self, c: Conselho):
        L = c.leitura
        if L.sequencia is None:
            return
        if self.respostas and L.sequencia < self.respostas[-1].leitura.sequencia:       # saiu no meio e começou outra
            self.respostas = []
        if not self.respostas:
            self.inicio = time.monotonic()
        elif self._rodada(self.respostas[-1].leitura) == self._rodada(L):               # mesma rodada, relida
            self.respostas.pop()
        self.respostas.append(c)

    def _stats(self, sequencia: int) -> dict:
        """Números da run. O que aconteceu em cada rodada sai da seguinte: sequência maior é acerto; igual, pulo."""
        certezas = riscos = pulos = 0
        sufoco = None
        for c, d in zip(self.respostas, [*self.respostas[1:], None]):
            seq, depois = c.leitura.sequencia, d.leitura.sequencia if d else sequencia
            certezas += c.veredito != "PULAR"
            pulos += d is not None and depois == seq
            if c.veredito != "PULAR" or depois <= seq:
                continue
            riscos += 1
            stat = c.previsao.stat
            valor = (d.leitura.ovr if stat == "ovr" else d.leitura.stats.get(stat)) if d and depois == seq + 1 else None
            if valor is not None and valor != c.previsao.atual:
                chance = c.confianca if (valor > c.previsao.atual) == (c.lado == "ACIMA") else 1 - c.confianca
                sufoco = chance if sufoco is None else min(sufoco, chance)
        return dict(certezas=certezas, riscos=riscos, pulos=pulos, sufoco=sufoco,
                    segundos=time.monotonic() - self.inicio if self.respostas else 0.0)

    def _da_rodada(self) -> Conselho | None:
        """A resposta mostrada, se foi mesmo para a última pergunta: o app pode não ter respondido a tempo."""
        c = self.resposta
        return c if c and self.pergunta and self._rodada(c.leitura) == self._rodada(self.pergunta) else None

    @staticmethod
    def _linha(fim: Fim) -> list:
        return [datetime.now().isoformat(timespec="seconds"), fim.sequencia, fim.pontos, fim.certezas, fim.riscos, fim.pulos,
                "" if fim.sufoco is None else round(fim.sufoco, 3), round(fim.segundos), ""]

    def _gravar(self, fim: Fim):
        self.arq.parent.mkdir(parents=True, exist_ok=True)
        cabecalho, antigas = list(self.COLUNAS), None
        if self.arq.exists():
            with self.arq.open(encoding="utf-8", newline="") as f:
                antigas = list(csv.reader(f, delimiter=";"))
        if antigas and antigas[0] == cabecalho:
            with self.arq.open("a", newline="", encoding="utf-8") as f:
                csv.writer(f, delimiter=";").writerow(self._linha(fim))
            return
        # arquivo novo, ou de antes de existirem as colunas do fim: reescreve inteiro, sem perder nada
        temp = self.arq.with_suffix(".tmp")
        with temp.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f, delimiter=";").writerows([cabecalho, *(antigas or [])[1:], self._linha(fim)])
        temp.replace(self.arq)

    def historico(self) -> list:
        """Uma por run, da mais antiga para a mais nova. Coluna que não existia na época vem None; linha estragada fica de fora."""
        try:
            with self.arq.open(encoding="utf-8", newline="") as f:
                linhas = list(csv.DictReader(f, delimiter=";"))
        except (OSError, ValueError, csv.Error):
            return []
        runs = []
        for linha in linhas:
            try:
                r = {k: tipo(linha[k]) if linha.get(k) else None for k, tipo in self.COLUNAS.items()}
            except ValueError:
                continue
            if None not in (r["quando"], r["sequencia"], r["pontos"]):
                runs.append(r)
        return runs

    def melhor(self) -> int:
        return max((r["sequencia"] for r in self.historico()), default=0)


class Firme:
    """Segura a resposta até a leitura assentar e não a troca por uma pior.

    As dicas entram e saem da tela com animação: uma leitura no meio disso vem com dica a menos e daria outra resposta.
    Vale a leitura com as três dicas paradas na tela ou que se repetir; faltando alguma, só depois de insistir um pouco.
    Depois disso, só dica diferente (carta nova na mesma pergunta, como após um pulo) reabre a leitura."""
    DICAS, INSISTIR = 3, 1.2

    def __init__(self):
        self.pergunta = None
        self.recomecar(0.0)

    def recomecar(self, agora: float):
        self.resposta, self.lida, self.desde = None, None, agora

    @staticmethod
    def dicas(c: Conselho) -> frozenset:
        """Sem ordem e sem as não reconhecidas: França/Nova Caledônia em dúvida é igual a Nova Caledônia/França."""
        return frozenset((d.campo, frozenset([d.valor, *d.alternativas])) for d in c.leitura.dicas if d.campo != "desconhecida")

    @staticmethod
    def paradas(L: Leitura, antes: np.ndarray, depois: np.ndarray | None) -> bool:
        """Os círculos das dicas não mudaram do quadro lido para o de agora: ler de novo daria o mesmo."""
        if depois is None or depois.shape != antes.shape:
            return False
        for d in L.dicas:
            x, y, r = (int(v) for v in d.circulo)
            corte = np.s_[max(0, L.recorte[1] + y - r):L.recorte[1] + y + r, max(0, L.recorte[0] + x - r):L.recorte[0] + x + r]
            if cv2.absdiff(antes[corte], depois[corte]).mean() > 8:      # o ruído do vídeo espelhado fica bem abaixo disso
                return False
        return True

    def ler(self, c: Conselho, agora: float, parada: bool = False) -> Conselho | None:
        """Recebe cada leitura, com a hora do quadro lido, e devolve a resposta que vale para a tela (None: ainda lendo)."""
        pergunta, dicas = (c.previsao.stat, c.previsao.atual), self.dicas(c)
        nova = self.resposta is not None and not all(
            any(campo == outro and valores & antes for outro, antes in self.dicas(self.resposta)) for campo, valores in dicas)
        if pergunta != self.pergunta or nova:
            self.pergunta = pergunta
            self.recomecar(agora)
        if self.resposta is None and (
                len(dicas) >= self.DICAS and (parada or dicas == self.lida)
                or dicas == self.lida and agora - self.desde >= self.INSISTIR):
            self.resposta = c
        self.lida = dicas
        return self.resposta

    def reler(self, agora: float) -> float:
        """Quando ler de novo com a tela parada: já, enquanto não há resposta; de vez em quando, se falta dica."""
        if self.resposta is None:
            return 0.0
        return float("inf") if len(self.lida) >= self.DICAS else agora + 1.0


def ligar_log(pasta: Path):
    """registros/ajudante.log: até 1 MB por arquivo, com 3 anteriores."""
    if log.handlers:
        return
    pasta.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(pasta / "ajudante.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False
    # erro que ninguém tratou, na thread de leitura, também fica registrado
    threading.excepthook = lambda a: log.critical("erro fatal", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


# ------------------------------------------------------------------ modo arquivo
def analisar_arquivo(aj: Ajudante, caminho: Path, salvar: Path | None = None) -> int:
    frame = cv2.imread(str(caminho))
    if frame is None:
        print(f"não consegui abrir {caminho}")
        return 2
    t = time.time()
    c = aj.analisar(frame)
    dt = time.time() - t
    L = c.leitura
    print(f"\n{caminho.name}  ({dt:.1f}s)")
    print(f"  pergunta: {NOME_STAT.get(L.stat, '-')}   carta atual: {L.nome} {L.ovr} {L.pos}  stats: {L.stats}")
    for i, d in enumerate(L.dicas, 1):
        extra = f"  (2º: {d.segundo[1]} {d.segundo[2]:.2f})" if d.segundo else ""
        valor = [d.valor] + d.alternativas if d.alternativas else d.valor
        print(f"  dica {i}: {d.campo} = {aj.rotulo(d.campo, valor)}  nota {d.conf:.2f}{extra}")
    if c.pronto:
        print(f"  >>> {resumo(c)}   [{c.detalhe}]")
        if c.avisos:
            print(f"      avisos: {c.avisos}")
        print(f"      exemplos: {', '.join(c.previsao.exemplos)}")
    else:
        print(f"  (sem conselho: {c.status})")
    if salvar:
        salvar.mkdir(parents=True, exist_ok=True)
        saida = salvar / f"analise_{caminho.stem}.jpg"
        cv2.imwrite(str(saida), desenhar(frame, L, resumo(c) if c.pronto else c.status))
        print(f"  imagem de conferência: {saida}")
    return 0


# -------------------------------------------------------------------- ao vivo
class Laco(threading.Thread):
    """Prepara as cartas, lê a tela sem parar e manda cada conclusão para a janelinha pela fila."""

    def __init__(self, cfg: dict, pasta_dados: Path = DADOS):
        super().__init__(daemon=True)
        self.cfg, self.pasta_dados, self.fila = cfg, Path(pasta_dados), queue.Queue()
        self.aj = None                                 # carregado na thread: a janela abre na hora
        self.cap = captura.criar(cfg["captura"])
        self.demo = None                               # captura de mentira enquanto a demo está aberta
        self.tempo_leitura = 0.0
        self.metodo = ""
        self.rodando = True
        self.pedir_cartas = False
        self.runs = Runs(REGISTROS / "runs.csv")
        self.gravador = None                           # só com --gravar

    def usar_janela(self, titulo: str):
        """Passa a acompanhar a janela escolhida no tutorial."""
        titulos = self.cfg["captura"]["titulo_janela"]
        titulos = [titulos] if isinstance(titulos, str) else titulos
        self.cfg["captura"].update(modo="janela", titulo_janela=[titulo, *(x for x in titulos if x != titulo)])
        self.cap = captura.criar(self.cfg["captura"])

    def _dizer(self, c: Conselho):
        """Manda para a janelinha e anota mudança de estado no log."""
        if c.status:
            log.info("estado: %s", c.status)
        self.fila.put(c)

    def _preparar_cartas(self):
        """Pacote do instalador, depois o do GitHub se for mais novo. Sem internet, vale o que já existe."""
        while self.rodando:
            try:
                rede.cartas_do_instalador()
            except Exception:
                log.exception("não consegui usar as cartas do instalador")
            try:
                if novas := rede.cartas_novas():
                    self._dizer(Conselho(status="baixando_cartas"))
                    rede.baixar_cartas(novas)
                    log.info("cartas atualizadas: %s", novas["versao"])
            except Exception as e:
                log.warning("cartas novas: %s", e)
            if (self.pasta_dados / "cartas.json").exists():
                return
            self._dizer(Conselho(status="sem_cartas"))
            time.sleep(5)

    def _atualizar_cartas(self):
        """Pedido pelo menu, com o app aberto."""
        try:
            novas = rede.cartas_novas(10)
            if novas:
                self.fila.put(Conselho(recado=("recado.baixando_cartas", {})))
                rede.baixar_cartas(novas)
                self.aj.recarregar()
                log.info("cartas atualizadas: %s", novas["versao"])
            self.fila.put(Conselho(recado=("recado.cartas_ok", {"n": len(self.aj.motor)})))
        except Exception as e:
            log.warning("cartas novas: %s", e)
            self.fila.put(Conselho(recado=("recado.cartas_erro", {})))

    def run(self):
        ligar_log(REGISTROS)
        log.info("HiLo Helper %s em %s", VERSAO, rede.sistema())
        try:
            t0 = time.time()
            if self.pasta_dados == DADOS:
                self._preparar_cartas()
            aj = Ajudante(self.cfg, self.pasta_dados)
            aj.leitor.aquecer()
            self.aj = aj
        except Exception:
            log.exception("erro ao carregar")
            self.fila.put(Conselho(status="erro_carregar"))
            return
        log.info("pronto em %.1f s: %d cartas, %d imagens, base de %s", time.time() - t0, len(self.aj.motor),
                 len(self.aj.leitor.banco), self.aj.motor.meta.get("gerado_em", "?"))
        if self.gravador:
            self.gravador.cabecalho(self.cfg, self.aj.motor.meta)
        self._dizer(Conselho(status="procurando"))
        intervalo = max(0.05, self.cfg["captura"].get("intervalo_ms", 80) / 1000)
        cap = None
        while self.rodando:
            if self.pedir_cartas:
                self.pedir_cartas = False
                self._atualizar_cartas()
                cap = None                 # relê a rodada com a base nova
            demo = self.demo
            fonte = demo or self.cap
            if fonte is not cap:           # começou, trocou de janela ou abriu/fechou a demo: do zero
                cap = fonte
                ref = None                 # miniatura do último frame analisado
                firme, mostrada = Firme(), None
                ultimo_status = None
                reler_em = 0.0
            try:
                frame = cap.capturar()
            except Exception as e:
                frame, cap.erro, cap.detalhe = None, "erro_captura", str(e)
            if frame is None:
                ref, firme, mostrada = None, Firme(), None     # quando a imagem voltar, lê de novo mesmo que seja igual
                if cap.erro != ultimo_status:
                    ultimo_status = cap.erro
                    if cap.detalhe:
                        log.warning("captura: %s", cap.detalhe)
                    self._dizer(Conselho(status=cap.erro))
                time.sleep(0.8)
                continue
            metodo = getattr(cap, "metodo", "")
            if metodo and metodo != self.metodo:
                self.metodo = metodo
                log.info("captura: modo %s, janela %dx%d", metodo, frame.shape[1], frame.shape[0])
            mini = cv2.cvtColor(cv2.resize(frame, (96, 192), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.int16)
            parado = ref is not None and ref.shape == mini.shape and np.abs(mini - ref).mean() < 1.2
            if parado and time.time() < reler_em:
                time.sleep(intervalo)
                continue
            ref = mini
            t0 = time.time()
            parada = False
            try:
                c = self.aj.analisar(frame)
                parada = c.pronto and Firme.paradas(c.leitura, frame, cap.capturar())
            except Exception:
                if ultimo_status != "erro_leitura":
                    log.exception("erro na leitura")
                c = Conselho(status="erro_leitura")
            self.tempo_leitura = time.time() - t0
            lido, antes = c, mostrada
            if c.pronto:
                c = firme.ler(c, t0, parada)
                reler_em = firme.reler(time.time())
                if c is None:
                    mostrada = None
                    if ultimo_status != "lendo_dicas":
                        ultimo_status = "lendo_dicas"
                        self._dizer(Conselho(status=ultimo_status))
                elif c is not mostrada:
                    mostrada, ultimo_status = c, None
                    self.fila.put(c)
                    log.info("rodada: %s | %s | carta %s %s | dicas %s | %.2f s%s", resumo(c), c.detalhe,
                             c.leitura.nome, c.leitura.ovr,
                             [(d.campo, d.valor, round(float(d.conf), 2), d.segundo) for d in c.leitura.dicas],
                             self.tempo_leitura, f" | avisos: {c.avisos}" if c.avisos else "")
                    if not demo:                      # a demo não entra no histórico do usuário
                        for d in c.leitura.dicas:
                            if d.campo == "desconhecida" and d.segundo:
                                campo, valor, nota = d.segundo
                                rede.anotar_desconhecida(campo, valor, self.aj.rotulo(campo, valor), nota, self.aj.leitor.nota_minima)
                        self._registrar(REGISTROS / "rodadas.csv", c, self.tempo_leitura, self.metodo)
            else:
                firme, mostrada = Firme(), None
                reler_em = time.time() + 0.5          # ainda sem rodada legível: tenta de novo logo
                if c.status != ultimo_status:
                    ultimo_status = c.status
                    self._dizer(c)
            if lido and lido.leitura and not demo:
                try:
                    if fim := self.runs.ver(lido.leitura, mostrada):
                        fim = self.aj.explicar_fim(fim)
                        log.info("run terminada: sequência %d, %d pontos, recorde %s%s | %s, %s %s, chance %s", fim.sequencia, fim.pontos,
                                 fim.recorde, " (novo)" if fim.novo_recorde else "", fim.nome, fim.stat, fim.valor, fim.chance)
                        self.fila.put(Conselho(fim=fim))
                except Exception:              # o resumo nunca derruba a leitura
                    log.exception("erro no resumo da run")
            if self.gravador and not demo:
                nova = mostrada is not None and mostrada is not antes
                try:
                    self.gravador.quadro(frame, mostrada if nova else lido,
                                         "" if mostrada else lido.status or "lendo_dicas", nova, self.tempo_leitura)
                except Exception:              # a gravação nunca derruba a partida
                    log.exception("erro na gravação")

    @staticmethod
    def _registrar(arq: Path, c: Conselho, tempo: float = 0.0, metodo: str = ""):
        arq.parent.mkdir(parents=True, exist_ok=True)
        novo = not arq.exists()
        try:
            with arq.open("a", newline="", encoding="utf-8") as f:
                w = csv.writer(f, delimiter=";")
                if novo:
                    w.writerow(["quando", "sequencia", "pergunta", "atual", "carta", "dicas", "lado", "confianca", "cartas", "leitura_s", "captura"])
                L, p = c.leitura, c.previsao
                w.writerow([datetime.now().isoformat(timespec="seconds"), L.sequencia, L.stat, p.atual,
                            f"{L.nome} {L.ovr}", json.dumps(p.usadas, ensure_ascii=False), c.lado,
                            f"{c.confianca:.3f}", p.n, f"{tempo:.1f}", metodo])
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="HiLo Helper: ajudante do Higher or Lower (MADFUT 27).")
    ap.add_argument("--version", action="version", version=VERSAO)
    ap.add_argument("--imagem", nargs="+", help="analisa uma ou mais imagens em vez de capturar ao vivo")
    ap.add_argument("--salvar", type=Path, help="com --imagem: pasta para a imagem de conferência")
    ap.add_argument("--listar-janelas", action="store_true", help="lista os títulos das janelas abertas")
    ap.add_argument("--config", type=Path, default=USUARIO / "config.json")
    ap.add_argument("--dados", type=Path, default=DADOS, help="pasta com cartas.json e assets/")
    ap.add_argument("--titulo", default="", help="trecho do título da janela do celular")
    ap.add_argument("--segundos", type=float, default=0.0, help="fecha sozinho depois desse tempo (para testes)")
    ap.add_argument("--gravar", action="store_true", help="desenvolvimento: salva telas e leituras em debug/ para análise")
    a = ap.parse_args(argv)

    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if a.listar_janelas:
        for _, titulo in captura.listar_janelas():
            print(" -", titulo)
        return 0

    captura._preparar_dpi()        # antes de abrir qualquer janela, para as coordenadas saírem em pixels reais
    cfg = carregar_config(a.config)
    if a.imagem:
        aj = Ajudante(cfg, a.dados)
        return max(analisar_arquivo(aj, Path(caminho), a.salvar) for caminho in a.imagem)

    from .painel import Painel
    laco = Laco(cfg, a.dados)
    if titulo := a.titulo or ler_preferencias().get("titulo_janela"):
        laco.usar_janela(titulo)
    painel = Painel(laco, a.segundos)
    painel.raiz.report_callback_exception = lambda *e: log.error("erro na janelinha", exc_info=e)
    if a.gravar:
        from .gravador import Gravador
        laco.gravador = Gravador()
        painel.raiz.title("HiLo Helper (gravando)")
        print("gravando em", laco.gravador.pasta)
    laco.start()
    painel.raiz.mainloop()
    if laco.gravador:
        laco.join(5)                   # termina a leitura em andamento antes de fechar o arquivo
        laco.gravador.fechar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
