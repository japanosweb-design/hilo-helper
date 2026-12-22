"""Gravação para análise (só com --gravar): o que o app leu, o que respondeu e as telas em volta de cada rodada.

debug/gravacao_<quando>/eventos.jsonl   uma linha por quadro analisado; as respostas mostradas levam o texto da janelinha
debug/gravacao_<quando>/*.png           quadro de cada resposta, sem perda: dá para analisar de novo com --imagem
debug/gravacao_<quando>/*.jpg           revelação, acerto, erro, pulo e fim de run
"""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from . import VERSAO, textos
from .pastas import RECURSOS

PAUSA = 0.4                 # segundos entre duas telas de transição
FORA_DO_JOGO = 30.0         # sem rodada há mais tempo que isso, a tela pode ser outro app do celular: não grava


class Gravador:
    def __init__(self, raiz: Path = RECURSOS / "debug"):
        self.pasta = raiz / f"gravacao_{datetime.now():%Y%m%d_%H%M%S}"
        self.pasta.mkdir(parents=True)
        self.fila = queue.Queue(60)             # a rodada tem relógio: quem lê a tela nunca espera o disco
        self.n = self.perdidos = 0
        self.no_jogo = self.salvo_em = float("-inf")
        self.status, self.mini = None, None
        self.thread = threading.Thread(target=self._escrever, daemon=True)
        self.thread.start()

    def cabecalho(self, cfg: dict, base: dict):
        try:
            git = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=RECURSOS, capture_output=True,
                                 text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            git = ""
        self._por({"tipo": "inicio", "versao": VERSAO, "git": git, "config": cfg, "base": base}, None, "")

    def quadro(self, frame: np.ndarray, c, status: str, mostrada: bool, tempo: float):
        """Cada quadro analisado. `mostrada`: a resposta acabou de ir para a janelinha."""
        agora, L, p = time.monotonic(), c.leitura, c.previsao
        if status not in ("procurando", "erro_leitura"):
            self.no_jogo = agora
        if agora - self.no_jogo > FORA_DO_JOGO and status != "erro_leitura":
            return
        ev = {"tipo": "resposta" if mostrada else "leitura", "status": status, "leitura_s": round(tempo, 3)}
        if L:
            ev.update(sequencia=L.sequencia, pontos=L.pontos, resultado=L.resultado, pulos=L.pulos, recorde=L.recorde, stat=L.stat, atual=L.atual, nome=L.nome, ovr=L.ovr, pos=L.pos, stats=L.stats,
                      janela=[frame.shape[1], frame.shape[0]], celular=L.recorte,
                      textos=[k.texto for k in L.caixas],
                      dicas=[{"campo": d.campo, "valor": d.valor, "nota": d.conf, "alternativas": d.alternativas,
                              "segundo": d.segundo, "circulo": d.circulo} for d in L.dicas])
        if mostrada:
            from .painel import explicar, frase_avisos
            ev.update(veredito=c.veredito, lado=c.lado, certeza=c.certeza, confianca=c.confianca, cartas=p.n, n_acima=p.n_acima,
                      n_abaixo=p.n_abaixo, usadas=p.usadas, ignoradas=p.ignoradas, exemplos=p.exemplos,
                      idioma=textos.idioma, frase=explicar(c), avisos=frase_avisos(c.avisos))
        self._por(ev, frame if mostrada or status and self._interessa(frame, status, agora) else None,
                  "png" if mostrada else "jpg")

    def _interessa(self, frame, status: str, agora: float) -> bool:
        """Mudou de estado, ou a tela mudou desde a última gravada (sem repetir tela parada)."""
        mini = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA).astype(np.int16)
        mudou = status != self.status
        if not mudou and (agora - self.salvo_em < PAUSA or np.abs(mini - self.mini).max() < 40):
            return False
        self.status, self.mini, self.salvo_em = status, mini, agora
        return True

    def _por(self, ev: dict, frame, ext: str):
        self.n += 1
        ev = {"n": self.n, "quando": datetime.now().isoformat(timespec="milliseconds"), **ev}
        if frame is not None:
            ev["imagem"] = f"{self.n:06d}_{ev['status'] or ev['tipo']}.{ext}"
        try:
            self.fila.put_nowait((ev, frame))
        except queue.Full:
            self.perdidos += 1

    def _escrever(self):
        with (self.pasta / "eventos.jsonl").open("a", encoding="utf-8") as f:
            while (item := self.fila.get()) is not None:
                ev, frame = item
                try:
                    if frame is not None:
                        opcoes = [cv2.IMWRITE_PNG_COMPRESSION, 1] if ev["imagem"].endswith("png") else [cv2.IMWRITE_JPEG_QUALITY, 88]
                        ok, buf = cv2.imencode(Path(ev["imagem"]).suffix, frame, opcoes)
                        if ok:
                            (self.pasta / ev["imagem"]).write_bytes(buf)       # imwrite não aceita acento no caminho
                    f.write(json.dumps(ev, ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v)) + "\n")
                    f.flush()
                except OSError as e:
                    self.perdidos += 1
                    print("gravação:", e)

    def fechar(self):
        self._por({"tipo": "fim", "perdidos": self.perdidos}, None, "")
        self.fila.put(None)
        self.thread.join(20)
