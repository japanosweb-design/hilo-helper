"""Autoteste rápido, sem celular nem janela:  python -m hol.testes"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from .app import RAIZ, Ajudante, carregar_config
from .visao import LADO_MINI, Dica, Leitura


def main() -> int:
    aj = Ajudante(carregar_config(RAIZ / "config.json"))
    banco, M = aj.leitor.banco, aj.motor

    # A triagem em bloco tem que dar a mesma nota que a conta original, modelo a modelo.
    rng = np.random.default_rng(0)
    alvo = rng.uniform(0, 255, (LADO_MINI, LADO_MINI, 3)).astype(np.float32)
    frente = rng.random((LADO_MINI, LADO_MINI)) > 0.4
    fundo = np.array([38, 24, 30], np.float32)
    esperado = np.full(len(banco), -1.0)
    for _, _, idx, cor, a in banco.mini:
        for i, c, al in zip(idx, cor, a):
            esperado[i] = max(esperado[i], banco._nota(alvo, [(c, al)], fundo, frente))
    assert np.abs(banco._triagem(banco.mini, alvo, fundo, frente) - esperado).max() < 1e-3

    # Vereditos, com cartas de verdade da base.
    i = next(k for k in range(len(M)) if M.nome[k] == "Richards" and M.val["ovr"][k] == 80 and M.val["phy"][k] == 78)
    real = M.carta(i)

    def aconselhar(stat, atual, dicas):
        L = Leitura(ok=True, stat=stat, atual=atual, nome="Richards", ovr=80, pos=real["pos"], largura=592,
                    dicas=[Dica(c, v, 0.9, (0, 0, 1)) for c, v in dicas])
        aj.leitor = SimpleNamespace(ler=lambda _: L)
        return aj.analisar(None)

    olise = [("tipo", "bundesliga_potm"), ("clube", 21), ("posicao", "RW")]
    c = aconselhar("phy", 78, olise)
    assert (c.veredito, c.certeza) == ("ABAIXO", True)
    assert not aconselhar("phy", 73, olise).certeza, "número da tela diferente da base não pode virar certeza"
    assert not aconselhar("phy", 78, []).certeza, "sem dicas não pode virar certeza"
    vazia = aconselhar("phy", 78, [("tipo", "bundesliga_potm"), ("clube", 1), ("posicao", "RW")])
    assert vazia.previsao.ignoradas and not vazia.certeza, "dica descartada não pode virar certeza"
    parelho = min((aconselhar("phy", v, [("posicao", "CM")]) for v in range(50, 95)), key=lambda c: c.confianca)
    assert parelho.confianca < 0.60 and parelho.veredito == "PULAR"
    print("tudo certo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
