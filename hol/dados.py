"""Baixa a base de cartas do MADFUT 27 e os escudos/bandeiras/tipos de carta.

Uso:  python -m hol.dados            (atualiza promoções e imagens; reaproveita a base grande)
      python -m hol.dados --tudo     (baixa de novo também a base grande, ~50 MB)
      python -m hol.dados --empacotar PASTA   (depois de montar, gera cards.zip + cards.json)

Só quem mantém o projeto roda isto (workflow "Cards"): o app dos usuários baixa o pacote pronto.
Fonte: madfutdata.com (site de fãs) e os mesmos endereços públicos que ele consulta.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .pastas import DADOS as PASTA
from .rede import AGENTE as UA, contexto_ssl

SITE = "https://madfutdata.com"
FS = "https://firestore.googleapis.com/v1/projects/trivela-madfut/databases/(default)/documents"
CDN = "https://mf-data.b-cdn.net/27"
ANO = "27_"
CACHE = PASTA / "cache"
ASSETS = PASTA / "assets"

COLUNAS = ["id", "nome", "ovr", "pos", "alt", "pac", "sho", "pas", "dri", "def", "phy",
           "nacao", "liga", "clube", "tipo", "homem", "origem"]


# --------------------------------------------------------------------- rede
_CONTEXTO = None


def _contexto_ssl():
    global _CONTEXTO
    if _CONTEXTO is None:
        _CONTEXTO = contexto_ssl()
    return _CONTEXTO


def baixar(url: str, tentativas: int = 3, timeout: int = 90, espera: float = 1.5) -> bytes:
    ultimo = None
    for n in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*",
                                                       "Referer": SITE + "/"})
            with urllib.request.urlopen(req, timeout=timeout, context=_contexto_ssl()) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404, 410):
                raise
            ultimo = e
        except Exception as e:  # rede instável: tenta de novo
            ultimo = e
        if n + 1 < tentativas:
            time.sleep(espera * (n + 1))
    raise RuntimeError(f"falha ao baixar {url}: {type(ultimo).__name__}: {ultimo}")


def baixar_json(url: str):
    return json.loads(baixar(url).decode("utf-8"))


def listar_colecao(nome: str, busca=baixar_json) -> list:
    """Lista uma coleção pública e devolve só os documentos do MADFUT 27 (prefixo 27_)."""
    docs, token = [], ""
    while True:
        url = f"{FS}/{nome}?pageSize=300"
        if token:
            url += "&pageToken=" + urllib.parse.quote(token, safe="")
        pagina = busca(url)
        docs.extend(pagina.get("documents", []))
        token = pagina.get("nextPageToken", "")
        if not token:
            break
    return [d for d in docs if d.get("name", "").rsplit("/", 1)[-1].startswith(ANO)]


# ------------------------------------------------------------- conversão
def _valor(v):
    if not isinstance(v, dict):
        return v
    if "integerValue" in v:
        return int(v["integerValue"])
    if "stringValue" in v:
        return v["stringValue"]
    if "booleanValue" in v:
        return bool(v["booleanValue"])
    if "doubleValue" in v:
        return float(v["doubleValue"])
    return None


def jogadores_do_doc(doc: dict) -> list:
    """Extrai a lista de cartas de um documento (formato Firestore ou arquivo local)."""
    campos = doc.get("fields", doc) or {}
    jog = campos.get("players")
    if isinstance(jog, dict):
        jog = jog.get("arrayValue", {}).get("values", [])
    saida = []
    for p in jog or []:
        f = p.get("mapValue", {}).get("fields") if isinstance(p, dict) else None
        if f:
            saida.append(f)
    return saida


def compactar(f: dict, origem: str):
    g = lambda k, padrao=None: _valor(f.get(k)) if k in f else padrao
    nome, ovr, cid = g("name"), g("rating"), g("id")
    if not nome or not ovr or not cid:
        return None
    try:
        return [str(cid), str(nome), int(ovr), str(g("position", "") or "").upper(),
                str(g("altPositions", "") or "").upper(),
                int(g("PAC", 0) or 0), int(g("SHO", 0) or 0), int(g("PAS", 0) or 0),
                int(g("DRI", 0) or 0), int(g("DEF", 0) or 0), int(g("PHY", 0) or 0),
                int(g("nationId", 0) or 0), int(g("leagueId", 0) or 0), int(g("clubId", 0) or 0),
                str(g("color", "") or "").strip().lower(), 1 if g("man") is True else 0, origem]
    except (TypeError, ValueError):
        return None


def ler_mapeamentos(js: str) -> dict:
    """Mappings.js -> {"clubIdToName": {...}, "leagueIdToName": {...}, "nationIdToName": {...}}"""
    saida = {}
    for nome, corpo in re.findall(r"export\s+const\s+(\w+)\s*=\s*(\{.*?\})\s*;", js, flags=re.S):
        corpo = re.sub(r",\s*}", "}", corpo)
        try:
            saida[nome] = json.loads(corpo)
        except json.JSONDecodeError:
            pares = re.findall(r'"?(\d+)"?\s*:\s*"((?:[^"\\]|\\.)*)"', corpo)
            saida[nome] = {k: v for k, v in pares}
    return saida


def ler_designs(docs: list) -> dict:
    """color.json / coleção images -> {id: {"nome":..., "micro": url}}"""
    saida = {}
    for doc in docs or []:
        itens = doc.get("fields", {}).get("images", {}).get("arrayValue", {}).get("values")
        if itens is None and doc.get("mapValue", {}).get("fields"):
            itens = [doc]
        for it in itens or []:
            f = it.get("mapValue", {}).get("fields", {})
            did = (_valor(f.get("id")) or _valor(f.get("name")) or "").strip().lower()
            if not did:
                continue
            saida[did] = {"nome": _valor(f.get("name")) or did,
                          "micro": _valor(f.get("url_micro")) or _valor(f.get("url_small"))}
    return saida


def juntar(fontes: list) -> list:
    """fontes: [(origem, [fields, ...]), ...] em ordem crescente de prioridade.
    A última ocorrência de um id vence (a coleção 'updates' corrige a base grande)."""
    por_id = {}
    for origem, lista in fontes:
        for f in lista:
            linha = compactar(f, origem)
            if linha:
                por_id[linha[0]] = linha
    return list(por_id.values())


# ------------------------------------------------------------------ passos
def carregar_realm(forcar: bool) -> dict:
    arq = CACHE / "realm27.json"
    if arq.exists() and not forcar:
        print(f"  base grande: usando a cópia local ({arq.stat().st_size / 1e6:.0f} MB). Use --tudo para baixar de novo.")
    else:
        print("  base grande: baixando realm27.json (~50 MB, pode levar um minuto)...")
        try:
            dados = baixar(f"{SITE}/27/json/realm27.json", timeout=300)
        except Exception as e:
            raise SystemExit(
                f"\nNão consegui baixar a base grande ({e}).\n"
                f"Plano B: abra {SITE}/27/json/realm27.json no navegador, salve o arquivo em\n"
                f"  {arq}\ne rode este comando de novo.")
        arq.write_bytes(dados)
    return json.loads(arq.read_text(encoding="utf-8"))


def _como_docs(j) -> list:
    lista = j if isinstance(j, list) else j.get("documents", [j])
    return [d for d in lista if isinstance(d, dict)]


def arquivos_locais(grupo: str) -> list:
    """Arquivos /27/json/<grupo>/27_<n>.json que o site mantém além do Firestore."""
    docs, faltas, n = [], 0, 1
    while faltas < 2 and n <= 40:
        try:
            docs.extend(_como_docs(baixar_json(f"{SITE}/27/json/{grupo}/27_{n}.json")))
            faltas = 0
        except Exception:
            faltas += 1
        n += 1
    return docs


def baixar_imagens(tarefas: list) -> tuple:
    """tarefas: [(url, caminho)]. Pula o que já existe. Devolve (novas, [(url, erro)])."""
    pend = [(u, p) for u, p in tarefas if u and not (p.exists() and p.stat().st_size > 0)]
    if not pend:
        return 0, []

    def um(t):
        url, caminho = t
        try:
            dados = baixar(url, tentativas=2, timeout=30, espera=0.4)
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_bytes(dados)
            return None
        except Exception as e:
            return (url, f"{type(e).__name__}: {e}")

    # Prova com poucas imagens antes de disparar as ~950: se o servidor recusar todas,
    # para logo e mostra o motivo em vez de insistir por dez minutos.
    prova = [um(t) for t in pend[:4]]
    falhas = [r for r in prova if r]
    if len(falhas) == len(prova):
        return 0, falhas + [(u, "não tentado (as primeiras falharam)") for u, _ in pend[len(prova):]]
    feitos = len(prova)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for r in pool.map(um, pend[len(prova):]):
            feitos += 1
            if r:
                falhas.append(r)
            if feitos % 100 == 0:
                print(f"    {feitos}/{len(pend)} imagens...", flush=True)
    return len(pend) - len(falhas), falhas


def montar(forcar_realm: bool = False, com_imagens: bool = True) -> dict:
    PASTA.mkdir(exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    _contexto_ssl()

    print("1/4 Cartas")
    realm = carregar_realm(forcar_realm)
    fontes = []
    avisos = []

    def tenta(rotulo, fn):
        try:
            return fn()
        except Exception as e:
            avisos.append(f"{rotulo}: {e}")
            return []

    for grupo in ("objectives", "sbcGroups"):
        docs = tenta(grupo, lambda g=grupo: listar_colecao(g)) + tenta(grupo + " (local)", lambda g=grupo: arquivos_locais(g))
        fontes.append((grupo, [f for d in docs for f in jogadores_do_doc(d)]))
    liga_draft = tenta("draftLeagues", lambda: listar_colecao("draftLeagues")) + \
        tenta("draftLeague (local)", lambda: _como_docs(baixar_json(f"{SITE}/27/json/draftLeague.json")))
    fontes.append(("draftLeague", [f for d in liga_draft for f in jogadores_do_doc(d)]))
    fontes.append(("realm", jogadores_do_doc(realm)))
    updates = tenta("updates", lambda: listar_colecao("updates"))
    fontes.append(("updates", [f for d in updates for f in jogadores_do_doc(d)]))

    cartas = juntar(fontes)
    for origem, lista in fontes:
        print(f"  {origem:<12} {len(lista):>6} cartas")
    print(f"  total sem repetição: {len(cartas)}")
    if len(cartas) < 15000:
        avisos.append("a base ficou menor que o esperado (~21 mil cartas)")

    print("2/4 Nomes de clubes, ligas e seleções")
    nomes = {"clubes": {}, "ligas": {}, "nacoes": {}, "tipos": {}}
    try:
        m = ler_mapeamentos(baixar(f"{SITE}/27/js/Mappings.js").decode("utf-8"))
        nomes["clubes"] = m.get("clubIdToName", {})
        nomes["ligas"] = m.get("leagueIdToName", {})
        nomes["nacoes"] = m.get("nationIdToName", {})
    except Exception as e:
        avisos.append(f"nomes: {e}")

    print("3/4 Tipos de carta")
    designs = {}
    try:
        designs.update(ler_designs(baixar_json(f"{SITE}/27/json/color.json").get("documents", [])))
    except Exception as e:
        avisos.append(f"color.json: {e}")
    designs.update(ler_designs(tenta("images", lambda: listar_colecao("images"))))
    i_tipo, i_pos, i_homem = COLUNAS.index("tipo"), COLUNAS.index("pos"), COLUNAS.index("homem")
    tipos_usados = sorted({c[i_tipo] for c in cartas})
    nomes["tipos"] = {t: designs.get(t, {}).get("nome", t.replace("_", " ").title()) for t in tipos_usados}

    if com_imagens:
        print("4/4 Imagens das dicas (escudos, bandeiras, ligas, tipos de carta)")
        eleg = [c for c in cartas if c[i_homem] and c[i_pos] != "GK"]
        ids = lambda col: sorted({c[COLUNAS.index(col)] for c in eleg})
        tarefas = [(f"{CDN}/Badges/Clubs/club_small_{i}.png", ASSETS / "clubes" / f"{i}.png") for i in ids("clube")]
        tarefas += [(f"{CDN}/Badges/Leagues/league_small_{i}.png", ASSETS / "ligas" / f"{i}.png") for i in ids("liga")]
        tarefas += [(f"{CDN}/Badges/Nations/nation_small_{i}.png", ASSETS / "nacoes" / f"{i}.png") for i in ids("nacao")]
        tarefas += [(designs.get(t, {}).get("micro"), ASSETS / "tipos" / f"{t}.png") for t in tipos_usados]
        sem_url = [t for t in tipos_usados if not designs.get(t, {}).get("micro")]
        if sem_url:
            avisos.append("tipos sem imagem: " + ", ".join(sem_url))
        novos, falhas = baixar_imagens(tarefas)
        print(f"  {novos} imagens novas, {len(tarefas)} no total")
        relatorio = PASTA / "falhas_download.txt"
        if falhas:
            relatorio.write_text("\n".join(f"{u}\t{e}" for u, e in falhas), encoding="utf-8")
            avisos.append(f"{len(falhas)} imagens não baixaram — motivo da primeira: {falhas[0][1]} ({falhas[0][0]}). "
                          f"Lista em {relatorio}")
        elif relatorio.exists():
            relatorio.write_text("", encoding="utf-8")
    else:
        print("4/4 Imagens: puladas (--sem-imagens)")

    meta = {"gerado_em": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "total": len(cartas),
            "fontes": {o: len(l) for o, l in fontes}}
    (PASTA / "cartas.json").write_text(
        json.dumps({"meta": meta, "colunas": COLUNAS, "cartas": cartas}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")
    (PASTA / "nomes.json").write_text(json.dumps(nomes, ensure_ascii=False, indent=0), encoding="utf-8")

    print(f"\nPronto: {len(cartas)} cartas em {PASTA / 'cartas.json'}")
    for a in avisos:
        print("  aviso:", a)
    return meta


def empacotar(destino: Path, base: Path = PASTA):
    """cards.zip + cards.json para a Release "cards". Recusa uma base incompleta: ela iria para todo mundo."""
    bruto = json.loads((base / "cartas.json").read_text(encoding="utf-8"))
    nomes = json.loads((base / "nomes.json").read_text(encoding="utf-8"))
    imagens = sorted((base / "assets").rglob("*.png"))
    if len(bruto["cartas"]) < 15000 or len(imagens) < 850 or not all(nomes.values()):
        raise SystemExit(f"base incompleta: {len(bruto['cartas'])} cartas, {len(imagens)} imagens")
    destino.mkdir(parents=True, exist_ok=True)
    pacote = destino / "cards.zip"
    with zipfile.ZipFile(pacote, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arq in [base / "cartas.json", base / "nomes.json", *imagens]:
            z.write(arq, arq.relative_to(base).as_posix())
    info = {"versao": bruto["meta"]["gerado_em"], "cartas": len(bruto["cartas"]),
            "sha256": hashlib.sha256(pacote.read_bytes()).hexdigest()}
    (destino / "cards.json").write_text(json.dumps(info), encoding="utf-8")
    print(f"pacote: {info['cartas']} cartas, {len(imagens)} imagens, {pacote.stat().st_size / 1e6:.1f} MB")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Baixa/atualiza a base de cartas do MADFUT 27.")
    ap.add_argument("--tudo", action="store_true", help="baixa de novo a base grande (realm27.json)")
    ap.add_argument("--sem-imagens", action="store_true", help="não baixa escudos/bandeiras")
    ap.add_argument("--empacotar", metavar="PASTA", help="gera cards.zip e cards.json nessa pasta")
    a = ap.parse_args(argv)
    montar(forcar_realm=a.tudo, com_imagens=not a.sem_imagens)
    if a.empacotar:
        empacotar(Path(a.empacotar))


if __name__ == "__main__":
    sys.exit(main())
