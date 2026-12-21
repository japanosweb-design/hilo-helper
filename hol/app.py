"""Ajudante do Higher or Lower (MADFUT 27): mostra ACIMA / ABAIXO e a confiança.

Uso:
  python -m hol.app                      abre a janelinha e acompanha o celular espelhado
  python -m hol.app --imagem print.png   analisa um print salvo (teste/calibração)
  python -m hol.app --listar-janelas     mostra os títulos das janelas abertas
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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from . import captura
from .motor import Motor, PESOS_PADRAO, Previsao
from .visao import Leitor, Leitura, desenhar

RAIZ = Path(__file__).resolve().parent.parent
NOME_STAT = {"ovr": "RATING", "pac": "PAC", "sho": "SHO", "pas": "PAS", "dri": "DRI", "def": "DEF", "phy": "PHY"}
NOME_CAMPO = {"tipo": "tipo de carta", "clube": "clube", "liga": "liga", "nacao": "seleção", "posicao": "posição"}

MAX_PRINTS_AUTO = 40                  # prints automáticos guardados em debug/ (os mais antigos saem)
log = logging.getLogger("hol")

CONFIG_PADRAO = {
    "captura": {"modo": "janela", "titulo_janela": ["AirMirror", "MADFUT"], "adb": "adb", "serial": "",
                "regiao": [0, 0, 450, 950], "intervalo_ms": 80},
    "leitura": {"largura_ocr": 640, "nota_minima": 0.50, "threads_ocr": 6},
    "pesos": dict(PESOS_PADRAO),
    "limiar_pular": 0.60,
    "salvar_debug": True,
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
            print(f"aviso: config.json inválido ({e}); usando o padrão")
    return cfg


@dataclass
class Conselho:
    pronto: bool = False
    lado: str = ""                     # ACIMA | ABAIXO: para onde a conta pende, mesmo quando o melhor é pular
    veredito: str = ""                 # ACIMA | ABAIXO | PULAR: o que fazer
    certeza: bool = False              # não sobrou carta possível do outro lado
    confianca: float = 0.0
    detalhe: str = ""
    aviso: str = ""
    status: str = ""
    recado: str = ""                   # aviso passageiro (ex.: print salvo); não mexe no resto da tela
    assinatura: tuple = ()
    leitura: Leitura | None = None
    previsao: Previsao | None = None


class Ajudante:
    """Junta leitura da tela + base de cartas. Não depende de janela nem de captura."""

    def __init__(self, cfg: dict, pasta_dados: Path | None = None):
        pasta = Path(pasta_dados or RAIZ / "dados")
        cartas = pasta / "cartas.json"
        if not cartas.exists():
            raise SystemExit("Base de cartas não encontrada. Rode primeiro:  python -m hol.dados  (ou instalar.bat)")
        self.cfg = cfg
        self.motor = Motor(cartas, cfg.get("pesos"))
        self.leitor = Leitor(pasta / "assets", cfg["leitura"].get("largura_ocr", 640),
                             cfg["leitura"].get("nota_minima", 0.50), cfg["leitura"].get("threads_ocr", 6))
        nomes = pasta / "nomes.json"
        self.nomes = json.loads(nomes.read_text(encoding="utf-8")) if nomes.exists() else {}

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
            return Conselho(status=f"não li o {NOME_STAT[L.stat]} da carta atual", leitura=L)

        reconhecidas = [d for d in L.dicas if d.campo != "desconhecida"]
        dicas = {d.campo: ([d.valor] + d.alternativas if d.alternativas else d.valor) for d in reconhecidas}
        ordem = [d.campo for d in sorted(reconhecidas, key=lambda d: d.conf)]
        prev = self.motor.prever(L.stat, int(atual), dicas, ordem_descarte=ordem,
                                 excluir_id=carta["id"] if carta else None)

        partes = [f"{NOME_STAT[L.stat]} atual {atual}"]
        partes += [self.rotulo(c, v) for c, v in prev.usadas.items()]
        partes.append(f"{prev.n} carta{'s' if prev.n != 1 else ''} possíve{'is' if prev.n != 1 else 'l'}")
        avisos = []
        if not L.dicas:
            avisos.append("não li as dicas: usei só a taxa geral")
        n_desc = len(L.dicas) - len(reconhecidas)
        if n_desc:
            avisos.append(f"{n_desc} dica{'s' if n_desc > 1 else ''} não reconhecida{'s' if n_desc > 1 else ''}")
        if prev.ignoradas:
            avisos.append("ignorei " + ", ".join(NOME_CAMPO.get(c, c) for c in prev.ignoradas) + " (nenhuma carta bate)")
        if prev.n == 0:
            avisos.append("sem cartas na base: usando a taxa geral")
        if 0 < L.largura < 450:
            avisos.append("janela do celular pequena: aumente para a leitura ficar confiável")
        # Certeza exige também que o número na tela seja o da carta na base (protege contra dígito mal lido).
        certeza = prev.unanime and carta is not None and carta[L.stat] == int(atual)
        pular = not certeza and prev.confianca < float(self.cfg.get("limiar_pular", 0.60))
        return Conselho(pronto=True, lado=prev.lado, veredito="PULAR" if pular else prev.lado, certeza=certeza,
                        confianca=min(prev.confianca, 0.99),
                        detalhe=" · ".join(partes), aviso=" | ".join(avisos), status="",
                        assinatura=L.assinatura(), leitura=L, previsao=prev)


def resumo(c: Conselho) -> str:
    if c.veredito == "PULAR":
        return f"PULAR (pende para {c.lado}, {c.confianca * 100:.0f}%)"
    return f"{c.lado}  {'certeza' if c.certeza else f'{c.confianca * 100:.0f}%'}"


def falha_nas_dicas(c: Conselho) -> str:
    """O que deu errado na leitura das dicas desta rodada ('' = nada)."""
    if not c.leitura.dicas:
        return "não li as dicas"
    if any(d.campo == "desconhecida" for d in c.leitura.dicas):
        return "dica não reconhecida"
    return "dica não bate com nenhuma carta" if c.previsao.ignoradas else ""


def ligar_log(pasta: Path):
    """debug/ajudante.log: até 1 MB por arquivo, com 3 anteriores."""
    if log.handlers:
        return
    pasta.mkdir(exist_ok=True)
    h = logging.handlers.RotatingFileHandler(pasta / "ajudante.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False
    # erro que ninguém tratou, na thread de leitura, também fica registrado
    threading.excepthook = lambda a: log.critical("erro fatal", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


# ------------------------------------------------------------------ modo arquivo
def analisar_arquivo(aj: Ajudante, caminho: Path) -> int:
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
        if c.aviso:
            print(f"      {c.aviso}")
        print(f"      exemplos: {', '.join(c.previsao.exemplos)}")
    else:
        print(f"  (sem conselho: {c.status})")
    pasta = RAIZ / "debug"
    pasta.mkdir(exist_ok=True)
    saida = pasta / f"analise_{caminho.stem}.jpg"
    titulo = resumo(c) if c.pronto else c.status
    cv2.imwrite(str(saida), desenhar(frame, L, titulo))
    print(f"  imagem de conferência: {saida}")
    return 0


# -------------------------------------------------------------------- ao vivo
class Laco(threading.Thread):
    def __init__(self, criar_ajudante, cfg: dict, fila: queue.Queue, registro: Path | None = None):
        super().__init__(daemon=True)
        self.criar_ajudante, self.cfg, self.fila = criar_ajudante, cfg, fila
        self.aj = None                                 # carregado na thread: a janela abre na hora
        self.registro = registro
        self.tempo_leitura = 0.0
        self.metodo = ""
        self.rodando = True
        self.pedir_print = False
        self.ultimo_frame = None
        self.print_da_rodada = None                    # rodada que já teve print automático

    def _dizer(self, c: Conselho):
        """Manda para a janelinha e anota mudança de estado no log."""
        if c.status:
            log.info("estado: %s", c.status)
        self.fila.put(c)

    def _print_automatico(self, frame: np.ndarray, c: Conselho, pasta: Path, falha: str):
        """Um print por rodada e tipo de falha, sem marcações, para reanalisar com  iniciar.bat --imagem."""
        L = c.leitura
        rodada = (L.stat, c.previsao.atual, L.nome, falha)
        if rodada == self.print_da_rodada:
            return
        self.print_da_rodada = rodada
        nome = pasta / f"semdicas_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
        try:                                           # imwrite falha calado; assim o erro de disco aparece no log
            nome.write_bytes(cv2.imencode(".png", frame)[1].tobytes())
            for velho in sorted(pasta.glob("semdicas_*.png"))[:-MAX_PRINTS_AUTO]:
                velho.unlink()
        except OSError:
            log.exception("não consegui salvar o print automático")
            return
        log.warning("%s: print em debug/%s", falha, nome.name)
        self._dizer(Conselho(recado=f"{falha[0].upper()}{falha[1:]}: print salvo"))

    def run(self):
        ligar_log(RAIZ / "debug")
        try:
            t0 = time.time()
            self.aj = self.criar_ajudante()
            self.aj.leitor.aquecer()
        except (Exception, SystemExit) as e:
            print(f"erro ao carregar: {e}", flush=True)
            log.exception("erro ao carregar")
            self.fila.put(Conselho(status=f"erro ao carregar: {e}"))
            return
        log.info("pronto em %.1f s: %d cartas, %d imagens, base de %s", time.time() - t0, len(self.aj.motor),
                 len(self.aj.leitor.banco), self.aj.motor.meta.get("gerado_em", "?"))
        self._dizer(Conselho(status="procurando o jogo"))
        cap = captura.criar(self.cfg["captura"])
        intervalo = max(0.05, self.cfg["captura"].get("intervalo_ms", 80) / 1000)
        pasta = RAIZ / "debug"
        pasta.mkdir(exist_ok=True)
        ref = None                 # miniatura do último frame analisado
        ultima_ass = None
        sem_dicas = (None, 0.0)    # (rodada, até quando insistir): as dicas entram deslizando, relê antes de chutar
        ultimo_status = None
        reler_em = 0.0
        while self.rodando:
            try:
                frame = cap.capturar()
            except Exception as e:
                frame, cap.erro = None, f"erro na captura: {e}"
            if frame is None:
                if cap.erro != ultimo_status:
                    ultimo_status = cap.erro
                    self._dizer(Conselho(status=cap.erro))
                time.sleep(0.8)
                continue
            self.ultimo_frame = frame
            metodo = getattr(cap, "metodo", "")
            if metodo and metodo != self.metodo:
                self.metodo = metodo
                log.info("captura: modo %s, janela %dx%d", metodo, frame.shape[1], frame.shape[0])
                print(f"captura: modo {metodo}" + (" (lê a janela mesmo coberta)" if metodo == "direta"
                                                    else " (a janela do celular precisa ficar visível)"), flush=True)
            if self.pedir_print:
                self.pedir_print = False
                nome = pasta / f"captura_{datetime.now():%Y%m%d_%H%M%S}.png"
                cv2.imwrite(str(nome), frame)
                log.info("print pedido: debug/%s", nome.name)
                self.fila.put(Conselho(recado=f"Print salvo em debug/{nome.name}"))
            mini = cv2.cvtColor(cv2.resize(frame, (96, 192), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.int16)
            parado = ref is not None and ref.shape == mini.shape and np.abs(mini - ref).mean() < 1.2
            if parado and time.time() < reler_em:
                time.sleep(intervalo)
                continue
            ref = mini
            t0 = time.time()
            try:
                c = self.aj.analisar(frame)
            except Exception as e:
                if ultimo_status != f"erro na leitura: {e}":
                    log.exception("erro na leitura")
                c = Conselho(status=f"erro na leitura: {e}")
            self.tempo_leitura = time.time() - t0
            if not c.pronto or c.leitura.dicas:
                sem_dicas = (None, 0.0)
            elif c.assinatura not in (ultima_ass, sem_dicas[0]):
                sem_dicas = (c.assinatura, time.time() + 1.2)
            if c.pronto and c.assinatura == sem_dicas[0] and time.time() < sem_dicas[1]:
                reler_em = time.time() + 0.15
                if ultimo_status != "lendo as dicas":
                    ultimo_status = "lendo as dicas"
                    self._dizer(Conselho(status=ultimo_status))
                continue
            if c.pronto:
                ultimo_status = None
                self.fila.put(c)
                nova, falha = c.assinatura != ultima_ass, falha_nas_dicas(c)
                if nova:
                    ultima_ass = c.assinatura
                    log.info("rodada: %s | %s | carta %s %s | dicas %s | %.2f s%s", resumo(c), c.detalhe,
                             c.leitura.nome, c.leitura.ovr,
                             [(d.campo, d.valor, round(float(d.conf), 2), d.segundo) for d in c.leitura.dicas],
                             self.tempo_leitura, f" | aviso: {c.aviso}" if c.aviso else "")
                    self._registrar(self.registro or pasta / "rodadas.csv", c, self.tempo_leitura, self.metodo)
                    reler_em = time.time() + 0.4      # confere uma vez depois que a animação assenta
                else:
                    reler_em = float("inf")           # leitura confirmada: só relê se a tela mudar
                # Sem dica nenhuma já houve insistência; nos outros casos espera a segunda leitura confirmar.
                if falha and (not nova or not c.leitura.dicas) and self.cfg.get("salvar_debug", True):
                    self._print_automatico(frame, c, pasta, falha)
            else:
                reler_em = time.time() + 0.5          # ainda sem rodada legível: tenta de novo logo
                if c.status != ultimo_status:
                    ultimo_status = c.status
                    self._dizer(c)
            if self.cfg.get("salvar_debug", True) and c.leitura is not None:
                titulo = resumo(c) if c.pronto else c.status
                titulo += f"   [captura {self.metodo or '?'}, celular {c.leitura.largura}px]"
                cv2.imwrite(str(pasta / "ultimo.jpg"), desenhar(frame, c.leitura, titulo))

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


def rodar_ao_vivo(criar_ajudante, cfg: dict, pasta_dados: Path, segundos: float = 0.0,
                  registro: Path | None = None) -> int:
    from .painel import Painel

    fila: queue.Queue = queue.Queue()
    laco = Laco(criar_ajudante, cfg, fila, registro)
    painel = Painel(laco, pasta_dados / "assets", segundos)
    painel.raiz.report_callback_exception = lambda *e: log.error("erro na janelinha", exc_info=e)
    laco.start()
    painel.raiz.mainloop()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ajudante do Higher or Lower (MADFUT 27).")
    ap.add_argument("--imagem", nargs="+", help="analisa um ou mais prints em vez de capturar ao vivo")
    ap.add_argument("--listar-janelas", action="store_true", help="lista os títulos das janelas abertas")
    ap.add_argument("--config", default=str(RAIZ / "config.json"))
    ap.add_argument("--dados", default=str(RAIZ / "dados"), help="pasta com cartas.json e assets/")
    ap.add_argument("--titulo", default="", help="trecho do título da janela do celular (substitui o do config.json)")
    ap.add_argument("--segundos", type=float, default=0.0, help="fecha sozinho depois desse tempo (para testes)")
    ap.add_argument("--registro", default="", help="arquivo CSV das rodadas (padrão: debug/rodadas.csv)")
    a = ap.parse_args(argv)

    if a.listar_janelas:
        janelas = captura.listar_janelas()
        for _, titulo in janelas:
            print(" -", titulo)
        if not janelas:
            print("(nenhuma janela encontrada — este comando só funciona no Windows)")
        return 0

    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    captura._preparar_dpi()        # antes de abrir qualquer janela, para as coordenadas saírem em pixels reais
    cfg = carregar_config(Path(a.config))
    if a.titulo:
        cfg["captura"]["modo"] = "janela"
        cfg["captura"]["titulo_janela"] = a.titulo

    def criar_ajudante() -> Ajudante:
        print("Carregando base de cartas e leitor de tela…", flush=True)
        aj = Ajudante(cfg, Path(a.dados))
        print(f"  {len(aj.motor)} cartas, {len(aj.leitor.banco)} imagens de dica "
              f"(base de {aj.motor.meta.get('gerado_em', '?')})", flush=True)
        if len(aj.leitor.banco) == 0:
            print("  aviso: nenhuma imagem de dica em dados/assets — rode  python -m hol.dados", flush=True)
        return aj

    if a.imagem:
        aj = criar_ajudante()
        rc = 0
        for caminho in a.imagem:
            rc |= analisar_arquivo(aj, Path(caminho))
        return rc
    return rodar_ao_vivo(criar_ajudante, cfg, Path(a.dados), segundos=a.segundos,
                         registro=Path(a.registro) if a.registro else None)


if __name__ == "__main__":
    sys.exit(main())
