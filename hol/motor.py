"""Motor de probabilidade: dado o status pedido, o valor atual e as dicas,
calcula a chance de a próxima carta ser ACIMA ou ABAIXO."""
from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

STATS = ("ovr", "pac", "sho", "pas", "dri", "def", "phy")
CAMPOS_DICA = ("tipo", "clube", "liga", "nacao", "posicao")

PESOS_PADRAO = {
    # Quanto cada carta "conta" no sorteio, em relação a uma ouro.
    # Ajustados em 955 rodadas reais com mais de uma carta possível (dez/2026).
    "bronze": 0.19,
    "prata": 0.08,
    "ouro": 1.0,
    "especial": 0.9,
    # Cada ponto de overall a mais multiplica o peso por este fator.
    "por_ponto_ovr": 1.145,
    # Puxa a chance um pouco para a taxa-base quando sobram poucas cartas
    # (protege contra base desatualizada ou dica mal lida). 0 desliga.
    "suavizacao": 0.25,
}


def sem_acento(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower().strip()


def classe_raridade(tipo: str) -> str:
    if tipo == "rare_bronze":
        return "bronze"
    if tipo == "rare_silver":
        return "prata"
    if tipo == "rare_gold":
        return "ouro"
    return "especial"


@dataclass
class Previsao:
    stat: str
    atual: int
    p_acima: float            # chance (0..1) de a próxima ser maior
    n: int                    # cartas possíveis (sem empates)
    n_acima: int
    n_abaixo: int
    empates: int
    usadas: dict              # dicas realmente aplicadas
    ignoradas: list = field(default_factory=list)   # dicas descartadas (sem carta que bata)
    exemplos: list = field(default_factory=list)    # cartas mais prováveis, para conferência
    unica: tuple | None = None                      # (nome, valor do status) quando só uma carta bate

    @property
    def unanime(self) -> bool:
        """Todas as cartas que batem com as dicas ficam do mesmo lado, sem descartar dica nenhuma."""
        return self.n > 0 and bool(self.usadas) and not self.ignoradas and 0 in (self.n_acima, self.n_abaixo)

    @property
    def lado(self) -> str:
        return "ACIMA" if self.p_acima >= 0.5 else "ABAIXO"

    @property
    def confianca(self) -> float:
        return max(self.p_acima, 1.0 - self.p_acima)


class Motor:
    def __init__(self, caminho_cartas: str | Path, pesos: dict | None = None):
        bruto = json.loads(Path(caminho_cartas).read_text(encoding="utf-8"))
        col = {nome: i for i, nome in enumerate(bruto["colunas"])}
        cartas = bruto["cartas"]
        self.meta = bruto.get("meta", {})
        self.pesos = {**PESOS_PADRAO, **(pesos or {})}

        pega = lambda nome: [c[col[nome]] for c in cartas]
        self.id = np.array(pega("id"))
        self.nome = pega("nome")
        self.nome_norm = [sem_acento(n) for n in self.nome]
        self.pos = np.array(pega("pos"))
        self.tipo = np.array(pega("tipo"))
        self.clube = np.array(pega("clube"), dtype=np.int64)
        self.liga = np.array(pega("liga"), dtype=np.int64)
        self.nacao = np.array(pega("nacao"), dtype=np.int64)
        self.homem = np.array(pega("homem"), dtype=bool)
        self.val = {s: np.array(pega(s), dtype=np.int32) for s in STATS}

        # Regras do modo: a próxima carta nunca é goleiro nem de liga feminina.
        self.elegivel = self.homem & (self.pos != "GK")

        classe = np.array([classe_raridade(t) for t in self.tipo])
        base = np.select(
            [classe == "bronze", classe == "prata", classe == "ouro"],
            [self.pesos["bronze"], self.pesos["prata"], self.pesos["ouro"]],
            default=self.pesos["especial"],
        ).astype(np.float64)
        self.peso = base * np.power(float(self.pesos["por_ponto_ovr"]), self.val["ovr"] - 80.0)

    def __len__(self) -> int:
        return len(self.nome)

    # ------------------------------------------------------------------ dicas
    def _mascara(self, dicas: dict) -> np.ndarray:
        # Cada dica pode ser um valor ou uma lista de valores (quando a leitura ficou em dúvida).
        lista = lambda v: list(v) if isinstance(v, (list, tuple, set)) else [v]
        m = self.elegivel.copy()
        if dicas.get("tipo"):
            m &= np.isin(self.tipo, [str(v) for v in lista(dicas["tipo"])])
        for campo, coluna in (("clube", self.clube), ("liga", self.liga), ("nacao", self.nacao)):
            if dicas.get(campo) is not None:
                m &= np.isin(coluna, [int(v) for v in lista(dicas[campo])])
        if dicas.get("posicao"):
            m &= np.isin(self.pos, [str(v).upper() for v in lista(dicas["posicao"])])
        return m

    def prever(self, stat: str, atual: int, dicas: dict | None = None,
               ordem_descarte: list | None = None, excluir_id: str | None = None) -> Previsao:
        """dicas: {"tipo": "rare_gold", "clube": 1884, "liga": 63, "nacao": 4, "posicao": "CM"}
        ordem_descarte: campos na ordem em que podem ser ignorados se nenhuma carta bater
        (o primeiro é o menos confiável)."""
        if stat not in STATS:
            raise ValueError(f"status desconhecido: {stat}")
        dicas = {k: v for k, v in (dicas or {}).items() if k in CAMPOS_DICA and v not in (None, "")}
        valores = self.val[stat]
        fora = np.ones(len(self), dtype=bool)
        if excluir_id:
            fora = self.id != excluir_id

        usadas = dict(dicas)
        ignoradas: list = []
        fila = [c for c in (ordem_descarte or []) if c in usadas] + [c for c in usadas if c not in (ordem_descarte or [])]
        while True:
            m = self._mascara(usadas) & fora & (valores != atual)
            if m.any() or not usadas:
                break
            descartar = fila.pop(0)
            ignoradas.append(descartar)
            usadas.pop(descartar)

        empates = int((self._mascara(usadas) & fora & (valores == atual)).sum())
        w = self.peso[m]
        acima = valores[m] > atual
        soma = float(w.sum())
        soma_acima = float(w[acima].sum())

        # Taxa-base: mesma pergunta sem nenhuma dica.
        mb = self.elegivel & (valores != atual)
        wb = self.peso[mb]
        base = float(wb[valores[mb] > atual].sum() / wb.sum()) if wb.sum() > 0 else 0.5

        if soma <= 0:
            p = base
        else:
            k = float(self.pesos.get("suavizacao", 0.0)) * (soma / max(int(m.sum()), 1))
            p = (soma_acima + k * base) / (soma + k)

        idx = np.flatnonzero(m)
        topo = idx[np.argsort(-self.peso[idx])][:6]
        exemplos = [f"{self.nome[i]} {int(self.val['ovr'][i])} ({stat} {int(valores[i])})" for i in topo]
        return Previsao(stat=stat, atual=int(atual), p_acima=float(p), n=int(m.sum()),
                        n_acima=int(acima.sum()), n_abaixo=int((~acima).sum()), empates=empates,
                        usadas=usadas, ignoradas=ignoradas, exemplos=exemplos,
                        unica=(self.nome[idx[0]], int(valores[idx[0]])) if len(idx) == 1 else None)

    def chance_da_carta(self, prev: Previsao, i: int) -> float | None:
        """Quanto a carta `i` pesava entre as possíveis daquela previsão. None se não era uma delas."""
        valores = self.val[prev.stat]
        m = self._mascara(prev.usadas) & (valores != prev.atual)
        return float(self.peso[i] / self.peso[m].sum()) if m[i] else None

    # ------------------------------------------------------- carta da tela
    def identificar(self, nome: str | None, ovr: int | None, pos: str | None = None,
                    stats: dict | None = None) -> int | None:
        """Acha na base a carta que está na tela (índice) para conferir/completar os números lidos."""
        if not nome and not stats:
            return None
        alvo = sem_acento(nome or "")
        cand = np.ones(len(self), dtype=bool)
        if ovr is not None:
            cand &= self.val["ovr"] == int(ovr)
        if pos:
            cand &= self.pos == pos.upper()
        idx = np.flatnonzero(cand)
        melhor, melhor_pts = None, 0.0
        for i in idx:
            pts = 0.0
            n = self.nome_norm[i]
            if alvo:
                if n == alvo:
                    pts += 3
                elif alvo and (n.endswith(alvo) or n.startswith(alvo) or alvo in n or n in alvo) and min(len(n), len(alvo)) >= 4:
                    pts += 2
                else:
                    continue
            if stats:
                iguais = sum(1 for s, v in stats.items() if s in self.val and int(self.val[s][i]) == int(v))
                pts += iguais * 0.5
                if not alvo and iguais < 6:
                    continue
            if pts > melhor_pts:
                melhor, melhor_pts = int(i), pts
        return melhor

    def carta(self, i: int) -> dict:
        d = {s: int(self.val[s][i]) for s in STATS}
        d.update(id=str(self.id[i]), nome=self.nome[i], pos=str(self.pos[i]), tipo=str(self.tipo[i]),
                 clube=int(self.clube[i]), liga=int(self.liga[i]), nacao=int(self.nacao[i]))
        return d
