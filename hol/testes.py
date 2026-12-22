"""Autoteste, sem celular nem janela:  python -m hol.testes

Sem a base de cartas (dados/), só roda a parte que não depende dela; --completo exige a base.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import cv2
import numpy as np

from . import VERSAO, rede, textos
from .app import Ajudante, Conselho, Firme, carregar_config
from .pastas import DADOS, PROJETO, RECURSOS
from .visao import LADO, LADO_MINI, MATIZ, Dica, Leitor, Leitura


def testar_textos():
    en = textos._TODOS["en"]
    campos = lambda s: set(re.findall(r"\{(\w+)\}", s))
    for idioma, tabela in textos._TODOS.items():
        assert tabela.keys() == en.keys(), (idioma, tabela.keys() ^ en.keys())
        for chave, texto in tabela.items():
            assert campos(texto) == campos(en[chave]), (idioma, chave)
    # todo código de estado que o app emite tem título e ajuda; toda chave citada existe
    fonte = "\n".join((Path(__file__).parent / f"{m}.py").read_text(encoding="utf-8")
                      for m in ("app", "captura", "visao", "painel", "tutorial", "demo", "rede"))
    codigos = set(re.findall(r'(?:status=|\.motivo = |(?<!metodo, self)\.erro(?:, self\.detalhe)? = |cap\.detalhe = None, )"(\w+)"', fonte))
    assert len(codigos) >= 12, codigos
    for c in codigos - {"sem_dicas"}:                    # sem_dicas não vira tela: é o aviso.sem_dicas
        assert f"estado.{c}.titulo" in en and f"estado.{c}.ajuda" in en, c
    prefixos = {k.rsplit(".", 1)[0] for k in en}
    for chave in re.findall(r'"((?:aviso|recado|menu|tutorial|demo|dica|frase|bug)\.[\w.]+)"', fonte):
        assert chave in en or chave in prefixos, chave


def testar_site():
    pasta = RECURSOS / "site"
    tabelas = {i: json.loads((pasta / "idiomas" / f"{i}.json").read_text(encoding="utf-8")) for i in textos.IDIOMAS}
    for idioma, tabela in tabelas.items():
        assert tabela.keys() == tabelas["en"].keys(), (idioma, tabela.keys() ^ tabelas["en"].keys())
    citadas = set(re.findall(r'data-t="([\w.]+)"', (pasta / "index.html").read_text(encoding="utf-8")))
    assert citadas <= tabelas["en"].keys(), citadas - tabelas["en"].keys()
    assert f'({PROJETO["BMC_URL"]})' in (RECURSOS / "README.md").read_text(encoding="utf-8"), "README com outro link de café"
    usuario = PROJETO["BMC_URL"].rstrip("/").rsplit("/", 1)[-1]
    assert f"buy_me_a_coffee: {usuario}\n" in (RECURSOS / ".github" / "FUNDING.yml").read_text(encoding="utf-8"), "FUNDING.yml com outro usuário"


def testar_novidades():
    assert f"## {VERSAO} (" in (RECURSOS / "CHANGELOG.md").read_text(encoding="utf-8"), "CHANGELOG.md sem a versão atual"
    assert f"<h3>{VERSAO} " in (RECURSOS / "site" / "index.html").read_text(encoding="utf-8"), "site sem as novidades da versão atual"


def testar_rede():
    assert rede.numeros("v1.10.0") > rede.numeros("1.9.3")
    antes = textos.idioma
    for idioma in textos.IDIOMAS:                        # os ids do link têm que existir no modelo da issue
        textos.usar(idioma)
        q = parse_qs(urlsplit(rede.url_issue()).query)
        modelo = (RECURSOS / ".github" / "ISSUE_TEMPLATE" / q["template"][0]).read_text(encoding="utf-8")
        for campo in q.keys() - {"template", "title"}:
            assert f"id: {campo}\n" in modelo, (idioma, campo)

    # dicas não reconhecidas no link: as 3 últimas, sem repetir; sem nenhuma, só o modelo
    detalhes = lambda: parse_qs(urlsplit(rede.url_issue()).query, keep_blank_values=True)["details"][0]
    guardadas, rede.desconhecidas = rede.desconhecidas, ()
    for idioma in textos.IDIOMAS:
        textos.usar(idioma)
        rede.desconhecidas = ()
        assert detalhes() == textos.t("bug.modelo")
        for campo, valor, nome, nota in (("nacao", 7, "Belgium", 0.4), ("clube", 7, "Everton", 0.41), ("clube", 327, "Beşiktaş", 0.3),
                                         ("clube", 7, "Everton", 0.4987), ("tipo", "rare_gold", "Gold", 0.2)):
            rede.anotar_desconhecida(campo, valor, nome, nota, 0.5)
        linhas = [li for li in detalhes().splitlines() if li.startswith("- ")]
        clube, tipo = textos.t("campo.clube"), textos.t("campo.tipo")
        assert linhas == [f"- {clube}: Beşiktaş (327), 0.300 / 0.500", f"- {clube}: Everton (7), 0.499 / 0.500",
                          f"- {tipo}: Gold (rare_gold), 0.200 / 0.500"], linhas
        assert detalhes().startswith(textos.t("bug.modelo").rstrip("\n")) and len(rede.url_issue()) < 1500, len(rede.url_issue())
    rede.desconhecidas = guardadas
    textos.usar(antes)

    def pacote(versao, cartas="[[1]]"):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("cartas.json", '{"cartas": %s}' % cartas)
        return b.getvalue(), {"versao": versao, "sha256": hashlib.sha256(b.getvalue()).hexdigest()}

    guardada = rede.DADOS
    with tempfile.TemporaryDirectory() as tmp:
        rede.DADOS = Path(tmp) / "dados"
        try:
            rede.instalar_cartas(*pacote("1"))
            rede.instalar_cartas(*pacote("2"))
            assert rede._ler_info(rede.DADOS)["versao"] == "2" and not rede.cartas_locais()
            corrompido, vazio = (pacote("3")[0] + b"x", pacote("3")[1]), pacote("3", "[]")
            for ruim in (corrompido, vazio):             # download ruim nunca toma o lugar da base boa
                try:
                    rede.instalar_cartas(*ruim)
                except (ValueError, IndexError):
                    pass
                else:
                    raise AssertionError("aceitou um pacote ruim")
                assert rede._ler_info(rede.DADOS)["versao"] == "2"
        finally:
            rede.DADOS = guardada


def testar_firme():
    """Sequências reais de leitura em que a resposta mudava no meio da rodada."""
    def ler(firme, agora, *dicas, stat="def", atual=45):
        c = Conselho(pronto=True, previsao=SimpleNamespace(stat=stat, atual=atual), leitura=Leitura(dicas=[
            Dica(campo, valores[0] if valores else None, 0.9, (0, 0, 1), None, list(valores[1:])) for campo, *valores in dicas]))
        return c, firme.ler(c, agora)

    ouro, psg, cb, nada = ("tipo", "rare_gold", "rare_bronze"), ("clube", 73), ("posicao", "CB"), ("desconhecida",)
    f = Firme()                                              # três dicas: vale na segunda leitura igual e não piora depois
    assert ler(f, 0.0, ouro, nada, cb)[1] is None
    assert ler(f, 0.5, ouro, psg, cb)[1] is None and f.reler(0.5) == 0.0
    c, r = ler(f, 1.0, cb, psg, ouro)
    assert r is c and f.reler(1.0) == float("inf")
    assert ler(f, 3.0, ouro, nada, cb)[1] is c and f.reler(3.0) < 5, "dica saindo da tela não troca a resposta"
    assert ler(f, 3.5, nada, nada, nada)[1] is c and ler(f, 4.0)[1] is c
    assert ler(f, 4.5, ("tipo", "rare_gold"), psg, cb)[1] is c, "dúvida que se resolve não reabre a leitura"
    assert ler(f, 5.0, ouro, ("clube", 21), cb)[1] is None, "dicas novas na mesma pergunta: a resposta antiga some"
    assert ler(f, 5.5, ouro, nada, cb)[1] is None and ler(f, 6.0, ouro, nada, cb)[1] is None, "e o prazo recomeça"
    ler(f, 6.1, ouro, ("clube", 21), cb)
    c, r = ler(f, 6.2, ouro, ("clube", 21), cb)
    assert r is c
    assert ler(f, 7.0, ouro, ("clube", 21), cb, atual=84)[1] is None, "pergunta nova"

    f = Firme()                                              # três dicas paradas na tela: não precisa ler de novo
    ler(f, 0.0)
    c = ler(Firme(), 0.0, ouro, nada, cb)[0]
    assert f.ler(c, 2.0, parada=True) is None, "faltando dica, parada não basta: a que falta pode estar chegando"
    c = ler(Firme(), 0.0, ouro, psg, cb)[0]
    assert f.ler(c, 2.5, parada=True) is c
    quadro = np.zeros((300, 300, 3), np.uint8)
    L = Leitura(dicas=[Dica("clube", 73, 0.9, (100, 150, 30))], recorte=(20, 10, 300, 300))
    mexeu = quadro.copy()
    mexeu[130:190, 90:130] = 200
    assert Firme.paradas(L, quadro, quadro + 4) and not Firme.paradas(L, quadro, mexeu) and not Firme.paradas(L, quadro, None)
    f = Firme()                                              # dica que nunca aparece: responde assim mesmo, depois de insistir
    assert ler(f, 0.0, ouro, cb)[1] is None and ler(f, 0.5, ouro, cb)[1] is None
    c, r = ler(f, 1.3, ouro, cb)
    assert r is c and f.reler(1.3) < 5
    f = Firme()                                              # França/Nova Caledônia trocando de lugar é a mesma leitura
    ler(f, 0.0, ouro, ("nacao", 18, 215), cb)
    c, r = ler(f, 0.5, ouro, ("nacao", 215, 18), cb)
    assert r is c


def testar_circulos():
    """Aba NEXT CARD desenhada com o painel SKIPS dois passos acima, como no iPhone 13 Pro Max."""
    def tela(n):
        img = np.full((1000, 480, 3), (60, 20, 40), np.uint8)
        roxo = (255, 60, 150)
        cv2.rectangle(img, (404, 176), (520, 262), (15, 5, 10), -1)            # painel de canto redondo
        cv2.line(img, (430, 176), (480, 176), roxo, 3)
        cv2.line(img, (400, 206), (400, 226), roxo, 3)
        cv2.line(img, (430, 256), (480, 256), roxo, 3)
        cv2.ellipse(img, (430, 206), (30, 30), 0, 180, 270, roxo, 3, cv2.LINE_AA)
        cv2.ellipse(img, (430, 226), (30, 30), 0, 90, 180, roxo, 3, cv2.LINE_AA)
        for k in range(n):
            cv2.circle(img, (430, 360 + 68 * k), 28, (0, 0, 0), -1)
            cv2.circle(img, (430, 360 + 68 * k), 28, roxo, 3, cv2.LINE_AA)
        return img

    hough = cv2.HoughCircles

    def com(mudar):                                      # candidatos do Hough: [(x, y, r)], x a partir de 68% da largura
        def falso(*a, **k):
            return np.float32([mudar([c for c in hough(*a, **k)[0] if abs(c[0] + 326 - 430) < 6 and c[1] > 320])])
        return falso

    painel = lambda cs: [*cs, (104, 226, 29)]            # o canto do painel, que o Hough às vezes toma por círculo
    destoa = lambda cs: [*cs, (104, 292, 12)]            # raio pequeno demais para o par: já derrubou a leitura
    try:
        for n, mudar in ((3, list), (2, list), (3, painel), (2, painel), (3, destoa)):
            cv2.HoughCircles = com(mudar)
            ys = [round(y) for _, y, _ in Leitor._circulos(tela(n))]
            assert len(ys) == n and all(abs(y - 360 - 68 * k) <= 4 for k, y in enumerate(ys)), (n, mudar, ys)
    finally:
        cv2.HoughCircles = hough


def testar_dicas(leitor):
    """Círculos recortados de prints do jogo (testes/dicas/<campo>-<valor>-<n>.png), lidos como no uso real."""
    banco, falhas = leitor.banco, []

    def ler(rec):
        leitor._memo.clear()
        h, w = rec.shape[:2]
        return leitor._ler_dica(rec, (w / 2, h / 2, max(h, w) / 2), [])

    arquivos = sorted((RECURSOS / "testes" / "dicas").glob("*.png"))
    assert arquivos, "faltam os recortes de testes/dicas"
    for arq in arquivos:
        campo, valor, _ = arq.stem.split("-")
        rec, certo = cv2.imread(str(arq)), (campo, int(valor) if valor.isdigit() else valor)
        d = ler(rec)
        if (d.campo, d.valor) != certo or d.conf < leitor.nota_minima or (campo == "clube" or valor in MATIZ) and d.alternativas:
            falhas.append(f"{arq.name}: leu {d.campo} {d.valor} {d.alternativas}, nota {d.conf:.3f}, 2º {d.segundo}")
        if campo != "clube":                             # bandeiras e cartas parecidas passam do corte por natureza
            continue
        fora = {i: banco.rgba[i] for i, item in enumerate(banco.itens) if item == certo}
        assert fora, (arq.name, "clube que não está na base")
        for i in fora:
            banco.rgba[i] = []                           # sem modelo, a nota é -1
        d = ler(rec)
        if d.campo != "desconhecida":
            falhas.append(f"{arq.name}: sem o clube na base, aceitou {d.campo} {d.valor}, nota {d.conf:.3f}")
        for i, modelos in fora.items():
            banco.rgba[i] = modelos

    # Ouro e bronze, com a arte da base: a cor separa os dois, mesmo com a carta ainda aparecendo; no meio do caminho, dúvida.
    ouro, bronze = (cv2.imread(str(DADOS / "assets" / "tipos" / f"{t}.png"), cv2.IMREAD_UNCHANGED) for t in MATIZ)
    meio = cv2.addWeighted(ouro, 0.5, bronze, 0.5, 0)
    for arte, certo, opacidades in ((ouro, "rare_gold", (1.0, 0.8)), (bronze, "rare_bronze", (1.0, 0.8)), (meio, None, (1.0,))):
        cor, alfa = banco._escalar(banco._normalizar(arte), 0.66)
        h, w = cor.shape[:2]
        for opacidade in opacidades:
            rec = np.full((LADO, LADO, 3), (30, 8, 18), np.float32) * (1 - opacidade)
            y, x = (LADO - h) // 2, (LADO - w) // 2
            rec[y:y + h, x:x + w] += cor * opacidade
            d = ler(rec.astype(np.uint8))
            assert {d.valor, *d.alternativas} == ({certo} if certo else set(MATIZ)), (certo, opacidade, d)
    leitor._memo.clear()
    todas = [n[:2] for n in banco.identificar(cv2.imread(str(arquivos[0])), pre=len(banco))]
    assert len(todas) == len(set(todas)), "duas referências do mesmo clube viraram dois candidatos"
    assert not falhas, "dicas lidas errado:\n" + "\n".join(falhas)


def testar_leitura():
    aj = Ajudante(carregar_config(RECURSOS / "config.json"))
    aj.recarregar()                                      # as referências que vêm com o app sobrevivem à troca de cartas
    banco, M = aj.leitor.banco, aj.motor
    assert banco.itens.count(("clube", 115841)) == 2, "Lazio: falta o escudo real ou o genérico"
    testar_dicas(aj.leitor)

    # As rodadas da demo, lidas pelo leitor de verdade.
    from .demo import desenhar, rodadas
    for r in rodadas(M):
        c = aj.analisar(cv2.cvtColor(np.asarray(desenhar(r, DADOS / "assets")), cv2.COLOR_RGB2BGR))
        lidas = {d.campo: d.valor for d in c.leitura.dicas}
        assert (c.veredito, c.leitura.stat, c.leitura.atual) == (r["veredito"], r["stat"], r["stats"][r["stat"]]), (r, c)
        assert lidas == r["dicas"] and not c.avisos, (r, lidas, c.avisos)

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

    from .painel import explicar, frase_avisos, nome_dica
    franca = aj.rotulo("nacao", 18)
    for v, alt in ((18, [215]), (215, [18])):            # bandeiras idênticas: um nome só, e a conta com os dois países
        d = Dica("nacao", v, 0.9, (0, 0, 1), None, alt)
        assert nome_dica(aj, d) == franca and M.prever("pac", 50, {"nacao": [v, *alt]}).n > M.prever("pac", 50, {"nacao": 18}).n
    assert nome_dica(aj, Dica("nacao", 27, 0.9, (0, 0, 1), None, [83])).count(textos.t("ou")) == 1
    olise = [("tipo", "bundesliga_potm"), ("clube", 21), ("posicao", "RW")]
    c = aconselhar("phy", 78, olise)
    assert (c.veredito, c.certeza) == ("ABAIXO", True)
    assert not aconselhar("phy", 73, olise).certeza, "número da tela diferente da base não pode virar certeza"
    sem = aconselhar("phy", 78, [])
    assert not sem.certeza, "sem dicas não pode virar certeza"
    vazia = aconselhar("phy", 78, [("tipo", "bundesliga_potm"), ("clube", 1), ("posicao", "RW")])
    assert vazia.previsao.ignoradas and not vazia.certeza, "dica descartada não pode virar certeza"
    parelho = min((aconselhar("phy", v, [("posicao", "CM")]) for v in range(50, 95)), key=lambda c: c.confianca)
    assert parelho.confianca < 0.60
    favorito = max((aconselhar("phy", v, [("posicao", "CM")]) for v in range(30, 99)),
                   key=lambda c: c.confianca if c.previsao.n_acima and c.previsao.n_abaixo else 0)
    assert favorito.confianca > 0.95
    for x in (sem, vazia, parelho, favorito):                 # por mais provável que seja, dividiu é pular
        assert x.veredito == "PULAR" and x.lado in ("ACIMA", "ABAIXO"), x
    sem_base = aconselhar("phy", 73, olise)                   # todas de um lado, mas a carta da tela não confere com a base
    assert (sem_base.veredito, sem_base.previsao.n_acima * sem_base.previsao.n_abaixo) == (sem_base.lado, 0)
    # maioria de um lado e peso do outro: a frase não pode dizer uma coisa e o palpite outra
    contra = next(x for v in range(50, 95) if (x := aconselhar("phy", v, [("posicao", "CM")]))
                  and (x.previsao.n_acima > x.previsao.n_abaixo) != (x.lado == "ACIMA"))
    antes = textos.idioma
    for idioma in textos.IDIOMAS:
        textos.usar(idioma)
        for x in (c, sem, vazia, parelho, favorito, sem_base, contra):
            assert "{" not in explicar(x) + frase_avisos(x.avisos)
    textos.usar(antes)


def main() -> int:
    testar_textos()
    testar_site()
    testar_novidades()
    testar_rede()
    testar_firme()
    testar_circulos()
    if (DADOS / "cartas.json").exists() or "--completo" in sys.argv:
        testar_leitura()
        print("tudo certo")
    else:
        print("certo, mas SEM os testes de leitura: falta a base de cartas em", DADOS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
