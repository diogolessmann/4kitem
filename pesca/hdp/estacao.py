"""Isca e técnica por ESTAÇÃO + kit de linha e vara (leva 2, 30/11/2026).

Fonte: fichas/estacoes.json. Cada linha tem citação conferida por verifica_fichas.py (agências de pesca do Texas,
Oklahoma, Missouri, Alabama, Louisiana e extensão da Univ. da Flórida).
- A estação vem do MÊS. O mapa mês -> estação (months_tx) é NOSSO, tirado do texto de cada fonte; a página diz
  "by month". Temperatura da água não escolhe a estação: os 12 postos do USGS nos lagos não medem, e nenhuma fonte
  do litoral dá faixa de mordida em °F (só limite de frio que estressa o peixe). No litoral ela aparece como fato.
- Página de UM lago (TPWD) ou relatório de pesca de um lago vale só para aquele lago (regra B10 da revisão de 23/11).
"""
import json
import re

from .config import FICHAS

ORDER = ["winter", "prespawn", "spawn", "postspawn", "spring", "summer", "fall"]
LABEL = {"winter": "winter", "prespawn": "pre-spawn", "spawn": "spawn", "postspawn": "post-spawn",
         "spring": "spring", "summer": "summer", "fall": "fall", "year_round": "all year"}
_DB = None


def _db():
    global _DB
    if _DB is None:
        f = FICHAS / "estacoes.json"
        _DB = {s["id"]: s for s in json.loads(f.read_text(encoding="utf-8"))["species"]} if f.exists() else {}
    return _DB


def lake_of(url):
    """Slug do lago quando a fonte é a página de um lago no TPWD ou o relatório de pesca dele."""
    m = re.search(r"/recreational/lakes/([a-z_]+)/", url or "")
    if m:
        return m.group(1)
    m = re.search(r"reptform2\.php\?lake=([A-Za-z+ _]+)", url or "")
    return m.group(1).replace("+", "_").replace(" ", "_").lower() if m else None


def for_species(sid, d, slug=None):
    """Estação do mês para a espécie e as iscas dela, na ordem das fontes (a do próprio lago primeiro).
    None quando não há linha com isca para o mês nem para o ano todo."""
    sp = _db().get(sid)
    if not sp:
        return None
    # fora da escolha (revisão de 30/11): artigo de lagoa, relatório de guia com data, padrão de praia do red drum grande
    here = [e for e in sp.get("seasons", []) if lake_of(e.get("source_url")) in (None, slug) and not e.get("scope")]
    m = d.month
    month = [e for e in here if e.get("season") in ORDER and m in (e.get("months_tx") or [])]
    season = None
    if month:   # mais linhas de fonte para o mês ganha; empate: a estação que vem depois no ciclo
        cont = {}
        for e in month:
            cont[e["season"]] = cont.get(e["season"], 0) + 1
        season = max(cont, key=lambda s: (cont[s], ORDER.index(s)))
    seas = [e for e in month if e["season"] == season] if season else []
    seas.sort(key=lambda e: lake_of(e.get("source_url")) is None)   # a do lago primeiro (sort estável)
    # isca do ano todo vem antes (no litoral o TPWD diz "Live shrimp is the bait of choice for targeting all
    # marine sportfish in Texas"); a estação acrescenta iscas e diz ONDE o peixe está
    year = [e for e in here if e.get("season") == "year_round"]
    rows = [e for e in year + seas if e.get("baits")]
    if not rows:
        return None
    if not any(e.get("baits") for e in seas):
        season = "year_round"
    baits = []
    for e in rows:
        for b in e["baits"]:
            if b not in baits:
                baits.append(b)
    onde = next((e for e in seas + year if e.get("where")), None) or {}
    return {"season": season, "label": LABEL[season], "baits": baits, "source_url": rows[0]["source_url"],
            "where": onde.get("where"), "technique": onde.get("technique"), "where_source": onde.get("source_url")}


def kit(sid):
    """Linha, vara, montagem e tamanho típico da espécie, cada um com a fonte (ou None)."""
    k = (_db().get(sid) or {}).get("kit") or {}
    return {x: k.get(x) for x in ("line_lb", "rod", "rig", "typical_size") if k.get(x)}
