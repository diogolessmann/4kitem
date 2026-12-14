"""
pubshow_estilo.py — "Aqui só toca rock" com a busca do YouTube livre (17/10/26); GÊNERO x PAÍS (13/12/26, leva36).

Diogo: "deixando o YouTube livre, existe forma de limitar o estilo musical da busca? tipo pode pesquisar no
YouTube mas aqui só toca rock". O estilo do bar é o que ele JÁ marca no painel (generos_jukebox: Rock, Punk,
Sertanejo...): vale pra lista do bar E pro YouTube. Nenhum estilo marcado = tudo liberado (como sempre foi).

13/12/26 (leva36, Garage: Ludmilla e Alcione, Sami Rico e Kamisa 10 apareceram com o bar só de rock; um cliente pagou o
furar): "GERAL = gênero americano; o nosso problema são as músicas brasileiras. ROCK = internacional. Rock Nacional."
Cada botão do painel é um par (gênero, país): Rock, Heavy Metal e Punk = rock de fora; Rock Nacional = rock do Brasil;
Sertanejo, Pagode, MPB, Forró e Funk = do Brasil; Blues, Pop, Country, Reggae, Rap e Eletrônica = de fora (CAT_PAR).
Lista branca: só passa o que tem o par aceso. O veredito é 'ok' (pode pagar), 'so_gratis' (aparece, sem furar a fila)
ou 'fora' (some). Pagar só com artista CONFIRMADO do estilo; desconhecido de fora no máximo grátis; desconhecido que
parece brasileiro some do bar que não ligou estilo do Brasil.

Classifica pelo ARTISTA (nunca só por palavra do título), nesta ordem:
  1. linha 'manual' do banco (correção do Diogo, vence tudo)
  2. BASE: pubshow_artistas.jsonl (artistas revisados, com país), lida 1 vez no import
  3. o que a IA (Gemini) já respondeu: por nome (90 dias) e por vídeo ('v:<id>'); "não sei" só em memória por 1 h
  4. 1 pergunta curta ao Gemini (só na busca, 3 s, teto 200/h, pausa de 10 min no erro)
  5. pista do título e do canal ("pagode", "part.", "ao vivo", português no título...): no máximo só grátis
Deezer, Last.fm e MusicBrainz ficaram de fora: os termos deles proíbem uso comercial (o PubShow é pago).
Desliga tudo sem deploy: PUBSHOW_ESTILO_YT=0 (não usar: libera tudo).
"""
import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections import deque

import requests

from pubshow_db import get_pubshow_db

log = logging.getLogger(__name__)

# 29/10/26 (estilos 2): + 'country' (antes ia junto com o sertanejo: bar de rock + country abria o Gusttavo Lima) e
# + 'forro' (antes forró e piseiro caíam em 'outros').
ESTILOS = ('rock', 'sertanejo', 'pagode', 'pop', 'funk', 'eletronica', 'rap', 'mpb', 'reggae', 'blues', 'country',
           'forro', 'outros')
NOMES = {'rock': 'Rock', 'sertanejo': 'Sertanejo', 'pagode': 'Pagode', 'pop': 'Pop', 'funk': 'Funk',
         'eletronica': 'Eletrônica', 'rap': 'Rap', 'mpb': 'MPB', 'reggae': 'Reggae', 'blues': 'Blues',
         'country': 'Country', 'forro': 'Forró', 'outros': 'Outros'}
EMOJI = {'rock': '🎸', 'sertanejo': '🤠', 'pagode': '🥁', 'pop': '🎤', 'funk': '🔊', 'eletronica': '🎧', 'rap': '🎙️',
         'mpb': '🎼', 'reggae': '🌴', 'blues': '🎷', 'country': '🐎', 'forro': '💃', 'outros': '🎶'}

# 13/12/26 (leva36): categoria do acervo / botão do painel → par (gênero, país). Rock, Heavy Metal e Punk = rock DE FORA;
# Rock Nacional = rock DO BRASIL (inclui o metal e o punk brasileiros). Nenhuma coluna de bar muda: o Rock salvo passa a
# ser "de fora" sozinho.
CAT_PAR = {'rock': ('rock', 'fora'), 'metal': ('rock', 'fora'), 'punk': ('rock', 'fora'), 'show_rock': ('rock', 'fora'),
           'rock_br': ('rock', 'br'),
           'blues': ('blues', 'fora'), 'pop': ('pop', 'fora'), 'country': ('country', 'fora'),
           'reggae': ('reggae', 'fora'), 'rap': ('rap', 'fora'), 'eletronica': ('eletronica', 'fora'),
           'sertanejo': ('sertanejo', 'br'), 'show_sertanejo': ('sertanejo', 'br'), 'pagode': ('pagode', 'br'),
           'show_pagode': ('pagode', 'br'), 'mpb': ('mpb', 'br'), 'forro': ('forro', 'br'), 'funk': ('funk', 'br'),
           # 14/12/26 (fatia 3): pop e rap DO BRASIL com categoria própria, como o rock_br (antes caíam em 'sem_estilo')
           'pop_br': ('pop', 'br'), 'rap_br': ('rap', 'br')}
# par → categoria em que o pedido que TOCOU entra no acervo. Par sem categoria (reggae, eletrônica, blues e 'outros' do
# Brasil) → 'sem_estilo' (fica fora dos canais e da rotação; o 🎉 Do Brasil deixa pedir, o cliente só não vê na lista do bar)
PAR_CAT = {('rock', 'fora'): 'rock', ('rock', 'br'): 'rock_br', ('pop', 'br'): 'pop_br', ('rap', 'br'): 'rap_br',
           **{(g, 'fora'): g for g in ('blues', 'pop', 'country', 'reggae', 'rap', 'eletronica')},
           **{(g, 'br'): g for g in ('sertanejo', 'pagode', 'mpb', 'forro', 'funk')}}
SEM_ESTILO = 'sem_estilo'
GEN_SO_BR = frozenset({'sertanejo', 'pagode', 'mpb', 'forro', 'funk'})
# 14/12/26 (leva36, fatia 3): o gênero CRU da base manda na CATEGORIA do acervo quando o par é (rock, fora): o pedido de
# Iron Maiden que tocou entra em 'metal' (toca no 🤘 Heavy Metal e no 🌎 De fora; não no 🎸 Rock sozinho), o de Ramones em
# 'punk', o de B.B. King em 'blues' (o rock dele é só o _com_blues). Nada muda no VEREDITO (CAT_PAR: metal e punk seguem o par
# rock de fora) nem no que a TV toca em cada canal. Só a base tem gênero cru; manual e IA respondem nos 13 estilos.
CRU_CAT = {'metal': 'metal', 'punk': 'punk'}
_CRU_ROCK = ('rock', 'metal', 'punk')       # a família rock na base; a ORDEM do artista no arquivo decide
# 14/12/26 (leva36, fatia 2): botão-PACOTE do painel. 🌎 Variado Internacional = todo par (gênero, fora), 'outros' incluso (jazz,
# latino); 🎉 Variado Brasil = todo par (gênero, br) MENOS o funk (Diogo: "funk só vai cair se liberar o funk"). O pacote entra em
# temas_habilitados/generos_jukebox como um tema ('variado_fora' / 'variado_br'); quem lê a lista como pares usa PACOTE_PARES,
# quem lê como categorias do acervo usa PACOTE_CATS (nunca 'variado', que é país desconhecido, nem 'sem_estilo').
PACOTE_BR_SEM = frozenset({'funk'})     # o que o 🎉 Variado Brasil NÃO traz (o Diogo decide se a MPB entra aqui também)
PACOTE_PARES = {'variado_fora': frozenset((g, 'fora') for g in ESTILOS if g not in GEN_SO_BR),
                'variado_br': frozenset((g, 'br') for g in ESTILOS if g not in PACOTE_BR_SEM)}
PACOTE_CATS = {'variado_fora': [c for c, (_g, p) in CAT_PAR.items() if p == 'fora'],
               'variado_br': [c for c, (g, p) in CAT_PAR.items() if p == 'br' and g not in PACOTE_BR_SEM]}
PACOTE_GENEROS = {k: frozenset(g for g, _p in v) for k, v in PACOTE_PARES.items()}
# canal/gênero do acervo → só o GÊNERO (o país está no CAT_PAR). Esporte, stand-up e batidas não são estilo de música:
# marcar só eles não trava o YouTube. Quem precisa do país usa CAT_PAR/pares_do_bar.
CANAL_ESTILO = {k: g for k, (g, _p) in CAT_PAR.items()}

# o Gemini às vezes responde fora da lista ("samba", "piseiro"): vira o estilo da casa
_SINONIMOS = {'arrocha': 'sertanejo', 'samba': 'pagode', 'metal': 'rock', 'punk': 'rock', 'heavy metal': 'rock',
              'rock nacional': 'rock', 'hard rock': 'rock', 'blues rock': 'blues', 'trap': 'rap', 'hip hop': 'rap',
              'hip-hop': 'rap', 'eletrônica': 'eletronica', 'electronic': 'eletronica', 'edm': 'eletronica',
              'house': 'eletronica', 'country music': 'country', 'bluegrass': 'country', 'americana': 'country',
              'forró': 'forro', 'piseiro': 'forro', 'pisadinha': 'forro', 'xote': 'forro', 'baiao': 'forro',
              'baião': 'forro', 'axe': 'outros', 'axé': 'outros', 'brega': 'outros', 'jazz': 'outros',
              'gospel': 'outros', 'infantil': 'outros', 'funk carioca': 'funk', 'pop rock': 'rock'}
ESPERA_BUSCA = 3.0              # segundos que a busca espera o Gemini (depois disso vale a base e a pista)
_IA_DIAS = 90                   # 13/12/26: resposta da IA COM país vale 90 dias no banco
_NAO_SEI_SEG = 3600             # 13/12/26: "não sei" da IA só em memória, por 1 h (nunca no banco)
_GEMINI_MAX_HORA = 200          # teto de perguntas por hora (≈ R$ 1,50/h no pior caso, estimativa): busca maluca não vira conta
_GEMINI_PAUSA_SEG = 600         # Gemini respondeu erro (sem crédito, fora do ar): 10 min sem perguntar
_GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent'


def norm(s):
    """Igual ao _yt_norm do pubshow.py: minúsculo, sem acento, & = e, só letra e número."""
    s = unicodedata.normalize('NFKD', (s or '').replace('&', ' e ')).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split())


_PREFIXOS = ('grupo ', 'banda ', 'the ', 'os ', 'as ', 'mc ', 'dj ')


def _sem_prefixo(k):
    """'mc kevinho' → 'kevinho' (usado pelo "Não tocar aqui" do pubshow.py; a classificação não tira prefixo: a base
    tem os apelidos à mão)."""
    for p in _PREFIXOS:
        if k.startswith(p) and len(k) > len(p) + 2:
            return k[len(p):]
    return k


def chave(s):
    """13/12/26 (leva36): a chave da BASE, igual nos dois lados: minúsculo, sem acento, '&' = 'and' = 'e', '$' = 's',
    apóstrofo e ponto somem ("B.B. King" = "bb king", "Mart'nália" = "martnalia"), o resto da pontuação vira espaço
    ("AC/DC" = "ac dc"; a variante sem espaço "acdc" também está na base), espaço duplo some. Sem casamento aproximado."""
    s = re.sub(r"['’`´.]", '', (s or '').replace('&', ' e ').replace('$', 's'))
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\band\b', 'e', ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split()))


# ── BASE (13/12/26, leva36): pubshow_artistas.jsonl, 1 JSON por linha (artista, chave, aliases, generos, pais,
# confianca, obs). Revisada à mão (Opus) e conferida contra os 497 clipes reais da TV do Garage. O arquivo guarda o gênero
# cru; a conversão pros 13 estilos é aqui. 'alta' e 'media' contam como confirmado. obs com "nome ambíguo" (Queen,
# Sepultura, Daniel, Simone...) só casa o crédito INTEIRO (nunca lado de ' e '/' & '; no recorte do título, ver _recorte).
_BASE_ARQ = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pubshow_artistas.jsonl')
_GEN_BASE = {'rock': 'rock', 'metal': 'rock', 'punk': 'rock', 'samba': 'pagode', 'pagode': 'pagode',
             'arrocha': 'sertanejo', 'sertanejo': 'sertanejo', 'piseiro': 'forro', 'forro': 'forro', 'trap': 'rap',
             'rap': 'rap', 'latino': 'pop', 'kpop': 'pop', 'pop': 'pop', 'axe': 'outros', 'gospel': 'outros',
             'brega': 'outros', 'jazz': 'outros', 'infantil': 'outros', 'mpb': 'mpb', 'funk': 'funk',
             'eletronica': 'eletronica', 'reggae': 'reggae', 'blues': 'blues', 'country': 'country'}


def _coerente(gens, pais):
    """As coerências do par: gênero só do Brasil sem país = br; country sem país = fora; (country, br) = sertanejo;
    (gênero só do Brasil, fora) perde o gênero. Devolve (tupla de gêneros sem repetir, país)."""
    gens = [g for g in gens if g in ESTILOS]
    pais = pais if pais in ('br', 'fora') else ''
    if not pais and gens:
        if any(g in GEN_SO_BR for g in gens):
            pais = 'br'
        elif 'country' in gens:
            pais = 'fora'
    if pais == 'br':
        gens = ['sertanejo' if g == 'country' else g for g in gens]
    elif pais == 'fora':
        gens = [g for g in gens if g not in GEN_SO_BR]
    return tuple(dict.fromkeys(gens)), pais


def _com_blues(gens, pais=''):
    """22/10/26: blues também vale no bar de rock (bar Rock aceita o blues de fora; bar só Blues não aceita rock).
    13/12/26 (leva36): só o blues de fora (ou de país não sabido); o blues do Brasil fica só blues."""
    gens = tuple(gens or ())
    return gens + ('rock',) if 'blues' in gens and 'rock' not in gens and pais != 'br' else gens


def _carregar_base(arq=None):
    """{chave: (artista, gêneros convertidos, país, ambíguo, gêneros crus)}: o nome, os apelidos e a variante sem espaço de
    cada um. 14/12/26 (fatia 3): os gêneros CRUS do arquivo (na ordem do artista, só os que a casa conhece: 'metal', 'punk',
    'samba'…) vão junto, pra categoria do acervo (categoria_de_entrada); o veredito segue usando os convertidos.
    Arquivo faltando ou quebrado: base vazia e o log grita (a IA e a pista seguram; pago só com artista confirmado)."""
    try:
        with open(arq or _BASE_ARQ, encoding='utf-8') as f:
            linhas = [json.loads(x) for x in f if x.strip()]
    except Exception as e:
        log.error('[PUBSHOW estilo] a base de artistas não carregou (%s): só manual, IA e pista', e)
        return {}
    entradas = []
    for d in linhas:
        try:
            gens, pais = _coerente([_GEN_BASE.get(str(g)) for g in d.get('generos') or []], d.get('pais'))
            if not gens or not pais:
                continue
            amb = 'ambiguo' in chave(d.get('obs') or '')
            crus = tuple(dict.fromkeys(str(g) for g in d.get('generos') or [] if str(g) in _GEN_BASE))
            nomes = [x for x in (d.get('artista'), d.get('chave')) if x]
            entradas.append(((str(d.get('artista') or ''), gens, pais, amb, crus), nomes, [x for x in d.get('aliases') or [] if x]))
        except Exception:
            continue
    base = {}
    # 1º os nomes, depois os apelidos, por último as variantes sem espaço: um apelido nunca toma o nome de outro artista
    for rodada in (0, 1, 2):
        for e, nomes, aliases in entradas:
            fonte = nomes if rodada == 0 else aliases if rodada == 1 else nomes + aliases
            for x in fonte:
                for k in {chave(x), norm(x)}:
                    k = k.replace(' ', '') if rodada == 2 else k
                    if len(k) >= 2 and k not in base:
                        base[k] = e
    return base


BASE = _carregar_base()


def _montar_semente():
    """A SEMENTE de antes (17/10/26), agora derivada da BASE: {chave: estilos}. Fica pros testes e migrações antigas
    (estilo_blues_v1, estilo_country_forro_v1); a classificação usa a BASE (com o país)."""
    return {k: set(_com_blues(e[1], e[2])) for k, e in BASE.items()}


SEMENTE = _montar_semente()


# ── O estilo do BAR ──────────────────────────────────────────────────────────
# Os 5 botões grandes do painel antigo ("Aqui toca"): código morto desde o painel novo (a fatia 3 apaga). Não usar.
BOTOES = {
    'tudo':      {'nome': 'Tudo',      'emoji': '🎶', 'cor': '#a855f7', 'temas': None},
    'rock':      {'nome': 'Rock',      'emoji': '🎸', 'cor': '#ef4444', 'temas': ['rock', 'punk', 'show_rock']},
    'sertanejo': {'nome': 'Sertanejo', 'emoji': '🤠', 'cor': '#eab308', 'temas': ['sertanejo', 'show_sertanejo', 'country']},
    'pagode':    {'nome': 'Pagode',    'emoji': '🥁', 'cor': '#22c55e', 'temas': ['pagode', 'show_pagode']},
    'pop':       {'nome': 'Pop',       'emoji': '🎤', 'cor': '#ec4899', 'temas': ['pop']},
}


def ligado():
    return (os.environ.get('PUBSHOW_ESTILO_YT', '1') or '1').strip() != '0'


def _campo(b, k):
    try:
        return b.get(k) if hasattr(b, 'get') else (b[k] if k in b.keys() else None)
    except Exception:
        return None


def garantir_coluna(conn):
    """estilo_yt = 1 quando o dono TOCOU num estilo (botão do painel). Os gêneros marcados antes nos Ajustes seguem
    valendo só pra lista do bar: nada muda no YouTube sem o dono escolher (verificador, 17/10/26)."""
    try:
        conn.execute('ALTER TABLE pubshow_businesses ADD COLUMN estilo_yt INTEGER DEFAULT 0')
        conn.commit()
    except Exception:
        pass    # já existe
    # 29/10/26 (estilos 2, consertador): estilo_v2 = 1 quando o dono tocou num botão DEPOIS do estilos 2 (Rock = só rock,
    # Punk e Country botões próprios). Sem a marca, o salvo é de antes e a TV lê como antes (pubshow._legado)
    try:
        conn.execute('ALTER TABLE pubshow_businesses ADD COLUMN estilo_v2 INTEGER DEFAULT 0')
        conn.commit()
    except Exception:
        pass    # já existe


def _generos_salvos(b):
    try:
        g = json.loads(_campo(b, 'generos_jukebox') or 'null')
    except Exception:
        return None
    return [x for x in g if isinstance(x, str)] if isinstance(g, list) else None


def _marcados(b):
    """Os estilos (gêneros) dos temas marcados (generos_jukebox), ligados ou não no YouTube."""
    g = _generos_salvos(b)
    if g is None:
        return None
    s = {CANAL_ESTILO[x] for x in g if x in CANAL_ESTILO}
    s |= {gg for x in g if x in PACOTE_GENEROS for gg in PACOTE_GENEROS[x]}   # 14/12/26 (fatia 2): o pacote traz os dele
    return s or None


def estilos_do_bar(b):
    """{'rock'} / {'rock','pop'} — os gêneros que este bar aceita; None = tudo liberado (não escolheu, Variado, ou
    PUBSHOW_ESTILO_YT=0). O país está em pares_do_bar (o filtro usa os pares)."""
    if not b or not ligado() or not _campo(b, 'estilo_yt'):
        return None
    return _marcados(b)


def pares_do_bar(b):
    """13/12/26 (leva36): {(gênero, país)} dos temas acesos (o mesmo gatilho de estilos_do_bar: generos_jukebox +
    estilo_yt). None = sem filtro (bar sem estilo de música, Variado, só Esporte/Comédia)."""
    if not b or not ligado() or not _campo(b, 'estilo_yt'):
        return None
    g = _generos_salvos(b)
    if g is None:
        return None
    s = frozenset(CAT_PAR[x] for x in g if x in CAT_PAR)
    s |= frozenset(p for x in g if x in PACOTE_PARES for p in PACOTE_PARES[x])   # 14/12/26 (fatia 2): 🌎 / 🎉
    return s or None


def pares_de_estilos(ests):
    """Quando só se tem o conjunto de gêneros (chamada antiga): cada gênero no país dele (rock = de fora)."""
    if not ests:
        return None
    return frozenset((g, 'br' if g in GEN_SO_BR else 'fora') for g in ests if g in ESTILOS) or None


def botao_aceso(b):
    """Painel antigo (código morto, a fatia 3 apaga)."""
    m = _marcados(b)
    if not m:
        return 'tudo'
    if not _campo(b, 'estilo_yt'):
        return ''
    return next((k for k in BOTOES if k != 'tudo' and {k} == m), '')


def texto_aqui_toca(b):
    """Painel antigo (código morto, a fatia 3 apaga). Não mostrar ao cliente: cita a palavra proibida."""
    m = _marcados(b)
    if not m:
        return 'O cliente pede qualquer música.'
    if not _campo(b, 'estilo_yt'):
        return 'Toque no estilo do bar pra valer também no YouTube.'
    if not ligado():
        return f'O cliente só acha {nomes_txt(m)} na lista do bar (o filtro do YouTube está desligado agora).'
    return f'O cliente só acha {nomes_txt(m)}, até no YouTube.'


def _junta(n):
    n = [x for x in n if x]
    if len(n) <= 1:
        return ''.join(n)
    return ', '.join(n[:-1]) + ' e ' + n[-1]


def nomes_txt(estilos):
    """{'rock','pop'} → 'Rock e Pop' (na ordem de ESTILOS)."""
    return _junta([NOMES[e] for e in ESTILOS if e in (estilos or ())])


def _emoji(estilos):
    ests = [e for e in ESTILOS if e in (estilos or ())]
    return EMOJI[ests[0]] if len(ests) == 1 else '🎶'


def msg_fora(b, estilos, botoes=None):
    """Texto curto pro cliente (17/10/26, Diogo: "tudo fácil, como pra criança de 3 anos"). botoes = (nomes, emoji) dos
    BOTÕES acesos (13/12/26: "Rock, Heavy Metal e Punk", não "Rock e Blues"); sem eles, os nomes dos gêneros."""
    nomes, em = botoes if botoes and botoes[0] else (nomes_txt(estilos), _emoji(estilos))
    return f'{em} Aqui só toca {nomes}! Escolhe outra música.'


def aviso_fora(estilos, botoes=None):
    """O que o celular precisa pra montar o aviso grande quando a busca inteira é de outro estilo."""
    nomes, em = botoes if botoes and botoes[0] else (nomes_txt(estilos), _emoji(estilos))
    return {'msg': f'{em} Aqui só toca {nomes}!', 'estilo_emoji': em, 'estilo_nome': nomes}


def passa(estilos_artista, estilos_bar):
    """LEGADO (17/10/26, só testes antigos): bar sem estilo passa; artista desconhecido passa. O servidor usa veredito()."""
    if not estilos_bar or not estilos_artista:
        return True
    return bool(set(estilos_artista) & set(estilos_bar))


def estilo_da_categoria(categoria):
    """Categoria do acervo CURADO → gênero ('show_rock' → 'rock'); fora de música → None."""
    return CANAL_ESTILO.get(categoria or '')


# ── A tabela (cache da IA e correção manual) ─────────────────────────────────
_TABELA_OK = {'ok': False}


def _tabela(conn):
    if _TABELA_OK['ok']:
        return
    conn.execute('''CREATE TABLE IF NOT EXISTS pubshow_artista_estilo (
                        chave         TEXT PRIMARY KEY,      -- artista (chave), ou 'v:<youtube_id>'
                        nome          TEXT,                  -- o artista como veio (da IA ou do título)
                        estilos       TEXT NOT NULL DEFAULT '',   -- 'rock,pop'
                        fonte         TEXT,                  -- 'gemini' | 'manual' ('semente' = de antes de 13/12/26)
                        atualizado_em TEXT DEFAULT (datetime('now')))''')
    # 13/12/26 (leva36): o país do artista ('br' | 'fora' | '') e a certeza da IA ('alta' | 'baixa'). Código antigo ignora
    for col in ('pais', 'certeza'):
        try:
            conn.execute(f"ALTER TABLE pubshow_artista_estilo ADD COLUMN {col} TEXT DEFAULT ''")
        except Exception:
            pass    # já existe
    # 22/10/26: nasceu o estilo 'blues' (antes o Gemini punha blues em 'rock'). 1 vez só: o que já estava guardado de
    # um artista da semente de blues (pelo nome do artista ou do vídeo) ganha o blues; 'manual' fica como está.
    try:
        conn.execute('CREATE TABLE IF NOT EXISTS pubshow_meta (chave TEXT PRIMARY KEY, valor TEXT)')
        if not conn.execute("SELECT 1 FROM pubshow_meta WHERE chave='estilo_blues_v1'").fetchone():
            n = 0
            for r in conn.execute("SELECT chave, nome, estilos FROM pubshow_artista_estilo "
                                  "WHERE COALESCE(fonte, '') <> 'manual'").fetchall():
                sem = SEMENTE.get(norm(r[1])) or (SEMENTE.get(r[0]) if not str(r[0]).startswith('v:') else None)
                if sem and 'blues' in sem:
                    novo = (_ler(r[2]) or set()) | sem
                    conn.execute('UPDATE pubshow_artista_estilo SET estilos=? WHERE chave=?',
                                 (','.join(e for e in ESTILOS if e in novo), r[0]))
                    n += 1
            conn.execute("INSERT OR REPLACE INTO pubshow_meta (chave, valor) VALUES ('estilo_blues_v1', datetime('now'))")
            if n:
                log.info('[PUBSHOW estilo] blues: %d artista(s)/vídeo(s) guardados ganharam o estilo blues', n)
    except Exception as e:
        log.warning('[PUBSHOW estilo] ajuste do blues falhou: %s', e)
    # 29/10/26 (estilos 2): nasceram 'country' e 'forro'. 1 vez só, fora o 'manual' (ver o histórico no git).
    try:
        if not conn.execute("SELECT 1 FROM pubshow_meta WHERE chave='estilo_country_forro_v1'").fetchone():
            fix = rep = 0
            for r in conn.execute("SELECT chave, nome, estilos FROM pubshow_artista_estilo "
                                  "WHERE COALESCE(fonte, '') <> 'manual'").fetchall():
                velho = bool({'sertanejo', 'outros'} & set((r[2] or '').split(',')))
                sem = SEMENTE.get(norm(r[1])) or (SEMENTE.get(r[0]) if not str(r[0]).startswith('v:') else None)
                if not velho and not (sem and sem & {'country', 'forro'}):
                    continue                     # nada a ver com country/forró: fica como está
                if sem:
                    conn.execute("UPDATE pubshow_artista_estilo SET estilos=?, fonte='semente' WHERE chave=?",
                                 (','.join(e for e in ESTILOS if e in sem), r[0]))
                    fix += 1
                elif str(r[0]).startswith('v:'):
                    conn.execute("UPDATE pubshow_artista_estilo SET estilos='', atualizado_em='2000-01-01 00:00:00' "
                                 "WHERE chave=?", (r[0],))
                    rep += 1
                else:
                    conn.execute('DELETE FROM pubshow_artista_estilo WHERE chave=?', (r[0],))
                    rep += 1
            conn.execute("INSERT OR REPLACE INTO pubshow_meta (chave, valor) VALUES ('estilo_country_forro_v1', datetime('now'))")
            if fix or rep:
                log.info('[PUBSHOW estilo] country/forró: %d guardado(s) pela semente, %d pra perguntar de novo', fix, rep)
    except Exception as e:
        log.warning('[PUBSHOW estilo] ajuste do country/forró falhou: %s', e)
    # 13/12/26 (leva36, 'estilo_pais_v1'): 1 vez só, APAGA o que a IA guardou antes (sem país, e o "não sei" de 7 dias
    # que passava na frente da semente: era o Kamisa 10 no bar de rock) e as linhas 'semente' (a base substitui).
    # 'manual' fica. A IA responde de novo com o país quando alguém buscar.
    try:
        if not conn.execute("SELECT 1 FROM pubshow_meta WHERE chave='estilo_pais_v1'").fetchone():
            n = conn.execute("DELETE FROM pubshow_artista_estilo WHERE COALESCE(fonte, '') <> 'manual'").rowcount
            conn.execute("INSERT OR REPLACE INTO pubshow_meta (chave, valor) VALUES ('estilo_pais_v1', datetime('now') || ' apagadas=' || ?)",
                         (str(n),))
            log.info('[PUBSHOW estilo] país: %d resposta(s) antiga(s) da IA apagada(s) (manual fica)', n)
    except Exception as e:
        log.warning('[PUBSHOW estilo] limpeza do cache antigo (país) falhou: %s', e)
    conn.commit()
    _TABELA_OK['ok'] = True


def _ler(estilos_txt):
    s = {e for e in (estilos_txt or '').split(',') if e in ESTILOS}
    return s or None


def _banco_ler(chaves):
    """{chave: {'nome', 'gens', 'pais', 'certeza', 'fonte', 'fresco'}} das chaves que existem na tabela. 'gemini' vale
    90 dias (fresco); 'manual' sempre."""
    chaves = [c for c in dict.fromkeys(chaves) if c]
    if not chaves:
        return {}
    out = {}
    conn = get_pubshow_db()
    try:
        _tabela(conn)
        for i in range(0, len(chaves), 400):
            parte = chaves[i:i + 400]
            for r in conn.execute(
                    f"""SELECT chave, nome, estilos, COALESCE(pais, '') AS pais, COALESCE(certeza, '') AS certeza,
                               COALESCE(fonte, '') AS fonte,
                               atualizado_em >= datetime('now', '-{_IA_DIAS} days') AS fresco
                        FROM pubshow_artista_estilo WHERE chave IN ({','.join('?' * len(parte))})""",
                    tuple(parte)).fetchall():
                out[r['chave']] = {'nome': r['nome'] or '', 'gens': tuple(e for e in ESTILOS if e in (_ler(r['estilos']) or ())),
                                   'pais': r['pais'], 'certeza': r['certeza'], 'fonte': r['fonte'],
                                   'fresco': bool(r['fresco']) or r['fonte'] == 'manual'}
    except Exception as e:
        _TABELA_OK['ok'] = False         # banco trocado/restaurado com o processo no ar: recria na próxima
        log.warning('[PUBSHOW estilo] leitura falhou: %s', e)
    finally:
        conn.close()
    return out


def _banco_gravar(linhas):
    """linhas = [(chave, nome, {estilos}, fonte, país, certeza)] (as de 4 campos, de antes, sem país). Só grava com o
    gênero sabido. 'manual' nunca é sobrescrito."""
    if not linhas:
        return
    conn = get_pubshow_db()
    try:
        _tabela(conn)
        for ln in linhas:
            chave_, nome, ests, fonte = ln[:4]
            pais, certeza = (ln[4], ln[5]) if len(ln) >= 6 else ('', '')
            txt = ','.join(e for e in ESTILOS if e in (ests or ()))
            if not chave_ or not txt:
                continue
            conn.execute('''INSERT INTO pubshow_artista_estilo (chave, nome, estilos, fonte, pais, certeza, atualizado_em)
                            VALUES (?,?,?,?,?,?, datetime('now'))
                            ON CONFLICT(chave) DO UPDATE SET nome=excluded.nome, estilos=excluded.estilos,
                                fonte=excluded.fonte, pais=excluded.pais, certeza=excluded.certeza,
                                atualizado_em=excluded.atualizado_em
                            WHERE pubshow_artista_estilo.fonte <> 'manual' ''',
                         (chave_[:120], (nome or '')[:80], txt, fonte, pais or '', certeza or ''))
        conn.commit()
    except Exception as e:
        _TABELA_OK['ok'] = False
        log.warning('[PUBSHOW estilo] gravação falhou: %s', e)
    finally:
        conn.close()


# ── A ficha de um artista / vídeo (13/12/26, leva36) ────────────────────────
# ficha = {'artista', 'gens' (tupla, blues de fora já com rock), 'pais' ('br'|'fora'|''), 'certeza' ('alta'|'baixa'|''),
#          'paises' (países de todos os créditos conhecidos), 'teto' ('ok'|'so_gratis'), 'pista' ((gênero, país) ou None),
#          'fonte' ('manual'|'base'|'banco'|'ia'|'canal'|'pista'|''), 'fatos' (fichas do vídeo que a busca/IA já viu),
#          'crus' (14/12/26, fatia 3: os gêneros CRUS da base, na ordem do artista: ('metal',), ('rock', 'blues'); só a base
#          tem; manual e IA respondem nos 13 estilos e ficam com ())}
_ORDEM = {'fora': 0, 'so_gratis': 1, 'ok': 2}


def _f(artista, gens, pais, certeza, fonte, crus=()):
    return {'artista': artista or '', 'gens': _com_blues(gens, pais), 'pais': pais or '', 'certeza': certeza or '',
            'paises': frozenset([pais]) if pais else frozenset(), 'teto': 'ok', 'pista': None, 'fonte': fonte,
            'fatos': (), 'crus': tuple(crus or ())}


def _f_base(e):
    """14/12/26 (fatia 3): a ficha de uma entrada da BASE (artista, gêneros, país, ambíguo, gêneros crus): certeza alta."""
    return _f(e[0], e[1], e[2], 'alta', 'base', e[4] if len(e) > 4 else ())


def _vazia():
    return {'artista': '', 'gens': (), 'pais': '', 'certeza': '', 'paises': frozenset(), 'teto': 'ok', 'pista': None,
            'fonte': '', 'fatos': (), 'crus': ()}


def _na_base(x, inteiro=True):
    """(artista, gêneros, país, ambíguo) ou None. inteiro=False (pedaço do título, lado de ' e '): nome ambíguo não vale."""
    k = chave(x)
    if not k:
        return None
    e = BASE.get(k) or BASE.get(k.replace(' ', ''))
    if e and e[3] and not inteiro:
        return None
    return e


def _ficha_nome(x, banco, inteiro=True, recorte=False, canal=''):
    """A ficha de UM crédito (o nome inteiro): manual > BASE > linha de nome do banco (IA, 90 dias). None = não sei.
    recorte=True e _RECORTE_1_PALAVRA_SO_CANAL: nome de 1 palavra só vale se for o canal (desligado: ver mede.py)."""
    k, kn = chave(x), norm(x)
    if not k:
        return None
    if recorte and ' ' not in k and _RECORTE_1_PALAVRA_SO_CANAL and not _eh_canal(x, canal):
        return None
    for kk in (k, kn, k.replace(' ', '')):
        r = banco.get(kk)
        if r and r.get('fonte') == 'manual' and r.get('gens'):
            e = BASE.get(k) or BASE.get(k.replace(' ', ''))
            gens, pais = _coerente(r['gens'], r.get('pais') or (e[2] if e else ''))
            if gens:
                return _f(r.get('nome') or x, gens, pais, 'alta' if pais else 'baixa', 'manual')
    e = _na_base(x, inteiro)
    if e:
        return _f_base(e)
    for kk in (k, kn):
        r = banco.get(kk)
        if r and r.get('fonte') != 'manual' and r.get('gens') and r.get('fresco'):
            gens, pais = _coerente(r['gens'], r.get('pais'))
            if gens:
                return _f(r.get('nome') or x, gens, pais, (r.get('certeza') or 'baixa') if pais else 'baixa', 'banco')
    return None


# separa créditos ('A feat. B', 'A part. B', 'A x B', 'A, B'); ' e ', ' & ' e ' com ' só quebram se TODOS os pedaços forem
# conhecidos ("Ludmilla e Alcione" = 2; "Claudinho e Buchecha" fica inteiro; "Ike & Tina Turner" não quebra)
_SEP_CREDITO = re.compile(r'\s+(?:feat|ft|featuring|part|participacao|participacao especial|x|vs|versus)\s+')
_SEP_E = re.compile(r'\s+(?:e|com)\s+')
_SEP_VIRGULA = re.compile(r'\s*[,;]\s*|\s+/\s+')   # 'Anitta, MC Zaac' e 'Linkin Park / JAY-Z' (AC/DC sem espaço fica)
# 13/12/26 (mede.py): a regra "nome de 1 palavra no recorte só com o canal" do plano tirava Raimundos, Metallica, Nirvana
# dos títulos sem canal; o "nome ambíguo" da base já segura os nomes de 1 palavra perigosos (Daniel, Gloria, Sabotage)
_RECORTE_1_PALAVRA_SO_CANAL = False


def _eh_canal(x, canal):
    c = chave(_canal_limpo(canal))
    k = chave(x)
    return bool(c and k and (k == c or k.replace(' ', '') == c.replace(' ', '')))


def _canal_limpo(c):
    """'Legião Urbana - Topic' → 'Legião Urbana' · 'acdcVEVO' → 'acdc' · 'Sami Rico Oficial' → 'Sami Rico' ·
    'Queen Brasil' → 'Queen' (14/12/26, revisão 4: canal de fã-clube é o canal da banda)."""
    return re.sub(r'(?i)(\s*-\s*topic|\s*-?\s*oficial|\s*-?\s*official|vevo|\s+brasil|\s+br)$', '', (c or '').strip()).strip()


def _linha(linha, banco, inteiro=True, canal='', recorte=False):
    """A ficha de uma LINHA de créditos ('Ludmilla e Alcione', 'Aerosmith ft. Run-DMC', 'Anitta, Mc Zaac & Maejor'):
    nome inteiro primeiro; depois feat/ft/part/x/vs/vírgula; ' e '/' & '/' com ' só se todos os pedaços forem
    conhecidos (nome ambíguo nunca é lado de ' e ', salvo se for o canal). Principal = 1º crédito (desconhecido = no
    máximo só grátis); 'paises' = os países de todos os créditos conhecidos (a cerca de país)."""
    txt = ' '.join(_RUIDO_TITULO.sub(' ', str(linha or '')).split()).strip(' -–—|·~:')
    if not chave(txt):
        return None
    f = _ficha_nome(txt, banco, inteiro or _eh_canal(txt, canal), recorte, canal)
    if f:
        return f
    pedacos = []
    for pedaco in _SEP_VIRGULA.split(txt):
        pedacos += [p.strip() for p in _SEP_CREDITO.split(f' {chave(pedaco)} ') if p.strip()]
    separou = len(pedacos) > 1
    creditos = []
    for p in pedacos:
        fp = _ficha_nome(p, banco, True) if separou else None   # crédito separado por feat/vírgula = nome inteiro
        if not fp and _SEP_E.search(p):
            lados = [x.strip() for x in _SEP_E.split(p) if x.strip()]
            fl = [_ficha_nome(x, banco, _eh_canal(x, canal)) for x in lados]
            if len(lados) >= 2 and all(fl):
                creditos += list(zip(lados, fl))
                continue
            if len(lados) >= 2 and fl[0] and ' ' in chave(lados[0]):
                # 13/12/26 (mede.py): "Tribo da Periferia e Hungria", "Rey Vaqueiro e Joelma": o 1º lado é artista
                # conhecido (2+ palavras, não ambíguo) e o resto não: vale o 1º, só como palpite (nunca paga)
                creditos.append((lados[0], dict(fl[0], certeza='baixa')))
                continue
        creditos.append((p, fp))
    conhecidos = [fc for _n, fc in creditos if fc]
    if not conhecidos:
        return None
    f = dict(creditos[0][1] or conhecidos[0])
    if not creditos[0][1]:
        f['certeza'] = 'baixa'          # o 1º crédito não é conhecido: no máximo só grátis
    f['paises'] = frozenset(x['pais'] for x in conhecidos if x['pais'])
    # 14/12/26 (fatia 2, revisão): os gêneros dos convidados do Brasil ("Gusttavo Lima ft. MC Kevinho") valem pro veto do funk
    f['gens_creditos'] = frozenset(g for x in conhecidos if x.get('pais') == 'br' for g in (x.get('gens') or ()))
    return f


def _linhas_do_item(it):
    """As linhas de crédito que o servidor já sabe (nome inteiro): palpites de quem chama, o artista do título limpo
    ('Música · Artista'), o artista do acervo curado e o canal oficial/Topic."""
    out = list(_palpites(it))
    a = artista_do_titulo(it.get('titulo'))
    if a:
        out.append(a)
    if it.get('artista'):
        out.append(str(it['artista']))
    canal = it.get('canal') or ''
    if canal and (it.get('oficial') or it.get('topic') or norm(canal).endswith(' topic')):
        out.append(_canal_limpo(canal))
    return [x for x in dict.fromkeys(x.strip() for x in out if x and x.strip()) if norm(x) not in _GENERICOS]


def _credito_1(x):
    """14/12/26 (fatia 3, verificação 2): o 1º crédito LIMPO de um texto ('Sim (Ao Vivo)' → 'sim', 'Flow feat. Fulano' → 'flow'),
    pra medir se o nome é ambíguo mesmo com ruído em volta (o _linha tira o ruído, então o nome ambíguo valia inteiro)."""
    txt = ' '.join(_RUIDO_TITULO.sub(' ', str(x or '')).split()).strip(' -–—|·~:')
    p = _SEP_VIRGULA.split(txt)[0] if txt else ''
    ps = [q.strip() for q in _SEP_CREDITO.split(f' {chave(p)} ') if q.strip()]
    return ps[0] if ps else ''


def _prefixo(titulo):
    """O título sem separador que COMEÇA com o nome de um artista da base ('Bruno e Marrone Bom Perdedor', 'Pearl
    Jam-Last Kiss', 'Janis Joplin "Summertime"'): o nome mais comprido (até 6 palavras, 4+ letras, nunca ambíguo)."""
    ws = chave(_NUM_FAIXA.sub('', titulo or '')).split()
    for n in range(min(6, len(ws) - 1), 0, -1):
        k = ' '.join(ws[:n])
        e = BASE.get(k) or BASE.get(k.replace(' ', ''))
        if e and not e[3] and len(k.replace(' ', '')) >= 4:
            return _f_base(e)
    return None


_TRIBUTO = re.compile(r'^(?:banda\s+)?(?:tributo|tribute|homenagem|cover)\s+(?:(?:a|ao|aos|as|de|do|da|dos|das|to)\s+)?')


def _sem_tributo(p):
    """14/12/26 (revisão 1a): 'Tributo a Legião Urbana' → 'legiao urbana' (o artista homenageado; o _COVER do título já
    põe o teto 'so_gratis'). Sem o prefixo: o pedaço como veio."""
    k = chave(p)
    m = _TRIBUTO.match(k)
    return k[m.end():] if m and k[m.end():].strip() else p


def _recorte(titulo, banco, canal=''):
    """O recorte do título do YouTube quando o servidor não sabe o artista (roda SEMPRE): 'A - B', 'A | B', 'A: B' e o
    título que começa com o artista. Escolhe UM lado (13/12/26, medido no gabarito, mede.py):
      1. o que bate com o canal;
      2. o conhecido pelo nome (não ambíguo); dois artistas diferentes = o da esquerda, no máximo só grátis (a IA pode
         escolher o lado); o mesmo artista dos 2 lados = ele;
      3. nome ambíguo da base (Queen, Rush, Angra, Raimundos) só como o pedaço da ESQUERDA, o lugar do artista no
         YouTube ("Queen - We Are The Champions"); à direita ("Fulano - Sabotage") só como palpite (nunca paga). Um nome
         não ambíguo do outro lado sempre ganha ("Elton John - Daniel", "U2 - Gloria", "Beastie Boys - Sabotage")."""
    pedacos = _talvez({'titulo': titulo})
    dois_pontos = False
    if not pedacos:
        m = re.match(r'\s*([^:]{2,60}?):\s+\S', titulo or '')   # 'Metallica: One', 'Creed: "With Arms Wide Open"'
        if m:
            pedacos, dois_pontos = [_NUM_FAIXA.sub('', m.group(1)).strip()], True
    pedacos = [_sem_tributo(p) for p in pedacos]   # 14/12/26 (revisão 1a): 'Tributo a Legião Urbana' = Legião (cover)
    estritos, ambiguos = [], []
    for i, p in enumerate(pedacos):
        fp = _linha(p, banco, False, canal, recorte=True)
        if fp:
            estritos.append((i, p, fp))
            continue
        fa = _linha(p, banco, True, canal, recorte=True)
        if fa:
            ambiguos.append((i, p, fa))
    do_canal = [fp for _i, p, fp in estritos + ambiguos if _eh_canal(p, canal) or _eh_canal(fp['artista'], canal)]
    if do_canal:
        return do_canal[0]
    if estritos:
        if len({chave(fp['artista']) for _i, _p, fp in estritos}) == 1:
            return estritos[0][2]
        f = dict(estritos[0][2], teto='so_gratis')
        f['lados'] = tuple(fp for _i, _p, fp in estritos)
        return f
    if ambiguos:
        i, p0, fp = ambiguos[0]
        if i != 0:
            return dict(fp, certeza='baixa')
        # 14/12/26 (revisão 1a): o ambíguo à ESQUERDA no formato brasileiro 'Música - Artista' ("Oasis - Zezinho e
        # Juquinha (Ao Vivo)", "Survivor - Grupo Pagode Novo", "Rush - Ayra Starr") é o nome da MÚSICA. Pista de gênero
        # do Brasil contrária = não é ele (a pista decide); o outro pedaço é o canal, outro ambíguo do outro lado
        # ("Kiss - Prince") ou pista de país/gênero contrária = só palpite (nunca paga)
        pg, pp = pista(titulo, canal)
        if pg and pg not in fp['gens'] and (pg in GEN_SO_BR or pg == 'outros'):
            return None
        outros = [q for j, q in enumerate(pedacos) if j != i]
        if ((pp and pp != fp['pais']) or (pg and pg not in fp['gens']) or any(_eh_canal(q, canal) for q in outros)
                or len({chave(f['artista']) for _j, _q, f in ambiguos}) > 1):
            return dict(fp, certeza='baixa')
        return fp
    for p in (pedacos if pedacos and not dois_pontos else [_sem_tributo(titulo)]):   # '7 Minutoz (Parte 2)+Download'
        f = _prefixo(p)
        if f:
            return f
    return None


def _ficha_artista(it, banco):
    """A ficha pelo que o vídeo diz (sem IA): linhas do servidor > recorte do título > canal sem selo (baixa)."""
    canal = it.get('canal') or ''
    a = artista_do_titulo(it.get('titulo'))
    # 14/12/26 (revisão 1a): o ' · ' do card pode vir da busca ('Elton John · Daniel': o canal 'Daniel - Topic' da mesma
    # busca) ou do próprio YouTube na ordem 'Artista · Música' ('U2 · Gloria'): nome AMBÍGUO ali que não é o canal só
    # vale por último; antes, o outro lado com nome não ambíguo e o recorte do título original
    e = (_na_base(a) or _na_base(_credito_1(a))) if a else None   # (verificação 2) 'Sim (Ao Vivo)' também é o ambíguo 'sim'
    a_amb = bool(e and e[3]) and not _eh_canal(a, canal)
    for ln in _linhas_do_item(it):
        if a_amb and ln == a:
            continue
        f = _linha(ln, banco, True, canal)
        if f:
            return f
    cru = (it.get('titulo_original') or '').strip()
    cru = bool(cru) and cru != (it.get('titulo') or '').strip()   # o card tem o título do YouTube à parte
    if a_amb:
        f = _linha(it['titulo'].rsplit(' · ', 1)[0], banco, False, canal)
        if f:
            return f
        f = None if cru else _linha(a, banco, True, canal)   # título que o servidor montou: 'Música · Artista' vale
        if f:
            # 14/12/26 (fatia 3, verificação): o lado esquerdo também é artista conhecido e OUTRO ("Xamã · Flow", "Jão · Sim":
            # título do YouTube na ordem Artista · Música, canal de terceiro), ou a pista do título contraria o nome da direita
            # ("MC Fulano · Flow") = o nome ambíguo da direita é só palpite com teto (nunca paga; 'duvida' segura a IA que repetir o nome)
            esq = it['titulo'].rsplit(' · ', 1)[0]
            fl = _linha(esq, banco, True, canal)
            # (verificação 3) a pista só do lado ESQUERDO e sem ruído: o "(Ao Vivo)" que o card do servidor põe e o acento do nome
            # do artista ("Maná", "Rosé") não são pista contra o artista da direita ("Love Of My Life (Ao Vivo) · Queen" paga)
            pg, pp = pista(_RUIDO_TITULO.sub(' ', esq), canal)
            if ((fl and chave(fl['artista']) and chave(fl['artista']) != chave(f['artista']))
                    or (pp and pp != f['pais'])
                    or (pg and f['pais'] != 'br' and pg not in f['gens'] and (pg in GEN_SO_BR or pg == 'outros'))):
                f = dict(f, certeza='baixa', teto='so_gratis', duvida=True)
            return f
    f = _recorte(it.get('titulo_original') or it.get('titulo') or '', banco, canal)
    if f:
        return f
    if a_amb and cru:
        f = _linha(a, banco, True, canal)
        if f:
            return f
    if canal and norm(_canal_limpo(canal)) not in _GENERICOS:
        f = _linha(_canal_limpo(canal), banco, True, canal)   # "Highway to Hell" no canal AC/DC: candidato, sem selo
        if f:
            return dict(f, certeza='baixa', teto='so_gratis', fonte='canal')
    return None


# ── Pista (só quando ninguém sabe o gênero nem o país; sempre certeza baixa) ─
_PISTA_NEUTRO = re.compile(r'\b(?:traducao|traduzid[oa]|legendad[oa]|legenda|lyrics?|cover|karaoke|reacao|react|'
                           r'tributo|tribute|versao)\b')
_PISTA_GEN = ((re.compile(r'\b(?:sertanejo|modao|arrocha|pot pourri|potpourri)\b'), 'sertanejo'),
              (re.compile(r'\b(?:pagode|samba)\b'), 'pagode'),
              (re.compile(r'\b(?:funk|mc [a-z0-9]{2,})\b'), 'funk'),
              (re.compile(r'\b(?:forro|piseiro|pisadinha)\b'), 'forro'),
              (re.compile(r'\b(?:brega|axe|gospel|louvor)\b'), 'outros'))
_PISTA_ROCK = re.compile(r'\b(?:rock|punk|metal|hardcore)\b')
_COVER = re.compile(r'\b(?:cover|covers|tributo|tribute|karaoke|playback)\b')
# 14/12/26 (revisão 1a): 'part' sem 'Part 2'/'Part II'/'Part One' (inglês)
_PISTA_BR = re.compile(r'\b(?:part(?!\s+(?:\d+|[ivx]+|one|two|three|four)\b)|participacao|ao vivo|dvd|clipe oficial|videoclipe|webclipe|audio oficial)\b')
# 13/12/26 (mede.py; regra do Diogo: "se parecer brasileiro (português no título...)"): palavras que só o português
# usa (o espanhol, o inglês e o italiano não) e o título que começa com o artigo 'O'/'Os'. Só pra quem a base não conhece.
_PISTA_PT = re.compile(r'^os? |\b(?:nao|voce|voces|vc|pra|meu|minha|meus|minhas|teu|tua|seu|sua|nosso|nossa|dele|dela|'
                       r'eu|tudo|muito|muita|coracao|saudade|saudades|sozinho|sozinha|menina|mulher|cabeca|bunda|beijo|'
                       r'agora|jeito|vou|vai|tava|uma|ao|aos|pela|sem|com|quero|ninguem|voltar|chorar|paixao|cachaca|'
                       r'cerveja|pinga|boteco|nois|cade|tambem|entao|sertao|vaqueiro|vaquejada|forrozao|pagodao|'
                       r'sofrencia|seresta|serestao)\b')


# 14/12/26 (revisão 1a): acento agudo (á é í ó ú) também é do espanhol ('Barón Rojo - Los Rockeros', 'El Final Es En
# Donde Partí'): só conta sem marca do espanhol (ñ ¿ ¡ el los las del y yo soy); canal que se diz do Brasil ('Rock
# Nacional Anos 80') conta. O título que começa com 'O ' fica (medido: 'O Vagabundo' sumia; 'O Children' é raro)
_ES = re.compile(r'[ñ¿¡]|\b(?:el|los|las|del|y|yo|soy|eres|muy|pero)\b')
_CANAL_BR = re.compile(r'\b(?:nacional|nacionais|brasil|brasileir[oa]s?)\b')


def pista(titulo, canal=''):
    """(gênero ou None, país 'br' ou '') pelo título e pelo canal. Gênero do Brasil ("pagode", "pot pourri", "MC ...")
    = br e vence o neutro (tradução, cover, tributo...); "part.", "ao vivo", "DVD", "oficial" no canal, acento (ã, ç, é...) e
    palavra que só o português tem ("não", "você", "pra", "meu"...) = br (o neutro zera); sem pista de país = de fora
    (quem decide é o veredito)."""
    t = chave(f'{titulo or ""} {canal or ""}')
    for rx, g in _PISTA_GEN:
        if rx.search(t):
            return g, 'br'
    gen = 'rock' if _PISTA_ROCK.search(t) else None
    br = (bool(_PISTA_BR.search(t)) or bool(re.search(r'\boficial\b', chave(canal or '')))
          or bool(re.search('[ãõçâêô]', (titulo or '').lower()))
          or bool(re.search('[áéíóú]', (titulo or '').lower()) and not _ES.search((titulo or '').lower()))
          or bool(_PISTA_PT.search(chave(titulo or '')))
          or bool(_CANAL_BR.search(chave(canal or ''))))
    return gen, ('br' if br and not _PISTA_NEUTRO.search(t) else '')


# ── O veredito (13/12/26, leva36): 'ok' (pode pagar) | 'so_gratis' (aparece sem furar) | 'fora' (some) ─────────
_NACIONAL_SO = frozenset({'rock', 'pop', 'rap'})   # os gêneros dos botões "Nacional" (📻, 💿, 🗣️): ver _veredito1


def _veto_funk(gens, pais, pares, gens_creditos=()):
    """14/12/26 (leva36, fatia 2; Diogo: "FUNK só vai cair se liberar o funk"): artista do Brasil marcado funk (mesmo que
    também seja pop: Anitta, Ludmilla, Pedro Sampaio) só entra com o par (funk, br) aceso. Sem o 🔊 Funk, o 🎉 Variado
    Brasil (que tem o pop do Brasil) não deixa ele passar nem grátis. gens_creditos = os gêneros dos convidados do Brasil
    ("Gusttavo Lima ft. MC Kevinho" também é funk)."""
    if ('funk', 'br') in pares or pais != 'br':
        return False                    # artista principal de fora com convidada de funk ("Metallica ft. Anitta") não é funk
    return 'funk' in gens or 'funk' in (gens_creditos or ())


def _veredito1(f, pares):
    f = f or {}
    paises_bar = {p for _g, p in pares}
    gens, pais = tuple(f.get('gens') or ()), f.get('pais') or ''
    gc = f.get('gens_creditos') or ()
    if gens and pais:
        # cerca de país dura: algum crédito com país sem par aceso = fora ("Metallica ft. Anitta" no bar Rock)
        if any(p not in paises_bar for p in (set(f.get('paises') or ()) | {pais})):
            return 'fora'
        if _veto_funk(gens, pais, pares, gc):
            return 'fora'
        if not any((g, pais) in pares for g in gens):
            return 'fora'
        v = 'ok' if f.get('certeza') == 'alta' else 'so_gratis'
    else:
        pg, pp = f.get('pista') or (None, '')
        if gens:                       # gênero sem país (IA sem país): o gênero fora de tudo some
            if not any(g == g2 for g in gens for g2, _p in pares):
                return 'fora'
            # 14/12/26 (revisão da fatia 2): gênero só do Brasil sem país é do Brasil (antes caía em 'fora' e sumia até no grátis)
            p = pp or ('br' if set(gens) <= GEN_SO_BR else 'fora')
            if _veto_funk(gens, p, pares, gc):
                return 'fora'
            v = 'so_gratis' if any((g, p) in pares for g in gens) else 'fora'
        elif pg:
            p = 'br' if (pg in GEN_SO_BR or pg == 'outros') else (pp or 'fora')
            v = 'so_gratis' if (pg, p) in pares else 'fora'
        else:
            p = pp or 'fora'
            if p == 'br' and {g for g, x in pares if x == 'br'} <= _NACIONAL_SO:
                # brasileiro desconhecido: some do bar cujos estilos do Brasil são só os "Nacional" (📻 Rock, e desde a
                # fatia 3 💿 Pop e 🗣️ Rap): o desconhecido do Brasil tem mais cara de sertanejo/pagode/funk que de pop
                return 'fora'
            v = 'so_gratis' if p in paises_bar else 'fora'
    teto = f.get('teto') or 'ok'
    return v if _ORDEM[v] <= _ORDEM.get(teto, 2) else teto


def veredito(f, pares):
    """'ok' | 'so_gratis' | 'fora' de uma ficha num bar (pares = pares_do_bar; None = sem filtro = 'ok'). Os fatos do
    vídeo (o que a busca e a IA já viram dele) valem quando são piores: "· AC/DC" num vídeo visto como sertanejo não paga."""
    if pares is None:
        return 'ok'
    v = _veredito1(f, pares)
    for x in (f or {}).get('fatos') or ():
        w = _veredito1(x, pares)
        if _ORDEM[w] < _ORDEM[v]:
            v = w
    return v


def categoria_de_entrada(f, pares=None):
    """13/12/26 (leva36): a categoria em que um pedido que TOCOU entra no acervo, regra única pra todo bar: o par do
    artista principal confirmado (base, manual ou IA alta); com vários gêneros, o 1º cujo par está aceso no bar, senão
    o 1º do artista que tem categoria. Fora disso 'sem_estilo' (nada mais entra em 'variado' nem cai em 'rock')."""
    if not f or f.get('certeza') != 'alta' or (f.get('teto') or 'ok') != 'ok' or not f.get('pais'):
        return SEM_ESTILO
    if _funk_no_acervo(f):
        return 'funk'
    pcs = [(g, f['pais']) for g in f.get('gens') or () if (g, f['pais']) in PAR_CAT]
    for x in pcs:
        if pares and x in pares:
            return _cat_crua(f, x)
    return _cat_crua(f, pcs[0]) if pcs else SEM_ESTILO


def _funk_no_acervo(f):
    """14/12/26 (fatia 3): o veto do funk vale pro ACERVO: artista do Brasil com funk entre os gêneros (Anitta: pop, funk) ou
    com convidado de funk ("Gusttavo Lima ft. MC Kevinho") entra em 'funk' (só o 🔊 toca), nunca em 'pop_br' ou 'sertanejo',
    senão o rodízio do 🎉 Do Brasil tocava funk sem o botão."""
    return f.get('pais') == 'br' and ('funk' in (f.get('gens') or ()) or 'funk' in (f.get('gens_creditos') or ()))


def _cat_crua(f, par):
    """14/12/26 (fatia 3): a categoria do par pelo gênero CRU da base (f['crus']) quando o par é (rock, fora): o 1º da
    família rock na ordem do artista ('metal' → 'metal', 'punk' → 'punk', 'rock' → 'rock'); sem nenhum da família, o rock
    veio do blues (_com_blues) → 'blues'. Sem gênero cru (manual, IA) → a categoria do par, como antes."""
    crus = f.get('crus') or ()
    if par == ('rock', 'fora') and crus:
        fam = [g for g in crus if g in _CRU_ROCK]
        if fam:
            return CRU_CAT.get(fam[0], PAR_CAT[par])
        if 'blues' in crus:
            return 'blues'
    return PAR_CAT[par]


# ── Gemini: 1 pergunta curta, num fio separado, com teto ─────────────────────
_LOCK = threading.Lock()
_EM_VOO = {}                    # youtube_id → Event (a mesma pergunta não sai 2x ao mesmo tempo)
_RESP = {}                      # youtube_id → ({estilos} ou None, artista, ficha ou None, instante): o que a IA respondeu
_RESP_MAX = 3000
_VISTO = {}                     # youtube_id → a ficha que a BUSCA concluiu (título do YouTube): o pedido usa como fato
_VISTO_MAX = 5000               #   (verificador B1, 17/10/26). Some no deploy: aí vale o título do servidor.
_GEMINI = {'pausa_ate': 0.0, 'chamadas': deque()}


def _gemini_disponivel():
    if not os.environ.get('GEMINI_API_KEY'):
        return False
    agora = time.time()
    if agora < _GEMINI['pausa_ate']:
        return False
    ch = _GEMINI['chamadas']
    while ch and agora - ch[0] > 3600:
        ch.popleft()
    if len(ch) >= _GEMINI_MAX_HORA:
        return False
    return True


def _prompt(itens):
    linhas = {}
    for it in itens:
        txt = it.get('titulo_original') or it.get('titulo') or ''
        if it.get('canal'):
            txt += f" | canal: {it['canal']}"
        prov = it.get('_provavel') or (_palpites(it)[:1] or [''])[0]
        if prov:
            txt += f" | artista provável: {prov}"
        linhas[it['id']] = txt[:200]
    return ('Vídeos pedidos num bar no Brasil. Para cada vídeo diga quem canta, o estilo e o país DO ARTISTA.\n'
            'Estilos: rock, sertanejo, pagode, pop, funk, eletronica, rap, mpb, reggae, blues, country, forro, outros.\n'
            '- rock inclui metal, heavy metal, punk, hard rock, rock alternativo, pop rock e o pop rock nacional (Skank, Jota Quest, Lulu Santos)\n'
            '- blues inclui blues rock; sertanejo = o brasileiro (universitário, raiz, arrocha, modão); country = o americano (Nashville, bluegrass)\n'
            '- forro inclui forró, piseiro, xote e baião; pagode inclui samba\n'
            '- funk = funk carioca, baile funk, MC; funk soul e samba-rock (Tim Maia, Jorge Ben) = mpb; rap inclui trap e hip hop; eletronica = DJ, EDM\n'
            '- axé, gospel, brega, jazz e infantil = outros; até 3 estilos, os principais do artista\n'
            '- pais = "br" se o artista é brasileiro, mesmo cantando em inglês (Sepultura, Angra = br); "fora" se não é.\n'
            '  Decida pelo ARTISTA, nunca pela língua do título nem pelo canal que subiu o vídeo. Cover: vale quem canta no vídeo.\n'
            '- certeza = "alta" se você conhece o artista; "baixa" se é palpite. Na dúvida dê o palpite mais provável com certeza "baixa".\n'
            '- estilos = [] e pais = "" só se o vídeo não é música (jogo, notícia, comédia, aula).\n'
            'Responda só JSON: {"<id>": {"artista": "nome", "estilos": ["..."], "pais": "br|fora", "certeza": "alta|baixa"}}\n'
            'Vídeos: ' + json.dumps(linhas, ensure_ascii=False))


def _gemini_chamar(itens):
    """Texto JSON da resposta do Gemini (ou exceção). Separado pra os testes trocarem por respostas gravadas."""
    modelo = os.environ.get('PUBSHOW_ESTILO_MODELO', 'gemini-2.5-flash')
    corpo = {'contents': [{'role': 'user', 'parts': [{'text': _prompt(itens)}]}],
             'generationConfig': {'temperature': 0, 'maxOutputTokens': 1600, 'responseMimeType': 'application/json',
                                  'thinkingConfig': {'thinkingBudget': 0}}}
    r = requests.post(_GEMINI_URL.format(m=modelo), params={'key': os.environ.get('GEMINI_API_KEY', '')},
                      json=corpo, timeout=8)
    if r.status_code != 200:
        raise RuntimeError(f'gemini http {r.status_code}')
    return r.json()['candidates'][0]['content']['parts'][0]['text']


def _ficha_ia(d):
    """A ficha da resposta da IA de 1 vídeo. Artista da BASE = a base (a IA nunca passa por cima dela). Sem 'pais' =
    as coerências e certeza baixa. None = "não sei"."""
    d = d if isinstance(d, dict) else {}
    artista = str(d.get('artista') or '').strip()[:80]
    if artista and norm(artista) not in _GENERICOS:
        e = _na_base(artista, True)
        if e:
            return _f_base(e)
    crus = [str(y).strip().lower() for y in (d.get('estilos') if isinstance(d.get('estilos'), list) else [])[:3]]
    ests = [e for e in (_SINONIMOS.get(x, x) for x in crus) if e in ESTILOS]
    pais = str(d.get('pais') or '').strip().lower()
    pais = pais if pais in ('br', 'fora') else ('br' if 'rock nacional' in crus else '')
    gens, pais = _coerente(ests, pais)
    if not gens:
        return None
    alta = str(d.get('certeza') or '').strip().lower() == 'alta' and bool(pais)
    return _f(artista, gens, pais, 'alta' if alta else 'baixa', 'ia')


def _rodar(itens, ev):
    try:
        _GEMINI['chamadas'].append(time.time())
        try:
            txt = _gemini_chamar(itens)
            m = re.search(r'\{.*\}', txt or '', re.S)
            dados = json.loads(m.group(0) if m else txt)
            if not isinstance(dados, dict):
                raise ValueError('resposta não é objeto')
        except Exception as e:
            _GEMINI['pausa_ate'] = time.time() + _GEMINI_PAUSA_SEG
            log.warning('[PUBSHOW estilo] Gemini falhou (%s): pausa de %d min (vale a base e a pista)',
                        e, _GEMINI_PAUSA_SEG // 60)
            return
        linhas = []
        agora = time.time()
        for it in itens:
            d = dados.get(it['id'])
            f = _ficha_ia(d)
            artista = str((d or {}).get('artista') or '').strip()[:80] if isinstance(d, dict) else ''
            with _LOCK:
                _RESP[it['id']] = (set(f['gens']) if f else None, artista, f, agora)
                if len(_RESP) > _RESP_MAX:
                    for k in list(_RESP)[:_RESP_MAX // 4]:
                        _RESP.pop(k, None)
            if not f or not f['pais']:
                continue                 # "não sei" (ou sem país): só na memória, nunca no banco
            linhas.append(('v:' + it['id'], f['artista'] or artista, set(f['gens']), 'gemini', f['pais'], f['certeza']))
            # o nome só com certeza alta e fora da base, e com o NOME que a IA deu (nunca o palpite: canal 'Various
            # Artists - Topic', título editado), senão um erro vale pra todos os bares (verificador, 17/10/26)
            k = chave(artista)
            if (f['fonte'] == 'ia' and f['certeza'] == 'alta' and k and len(k) >= 3 and k not in BASE
                    and norm(artista) not in _GENERICOS):
                linhas.append((k, artista, set(f['gens']), 'gemini', f['pais'], f['certeza']))
        _banco_gravar(linhas)
    finally:
        with _LOCK:
            for it in itens:
                if _EM_VOO.get(it['id']) is ev:
                    _EM_VOO.pop(it['id'], None)
        ev.set()


# ── A função que o pubshow.py usa ────────────────────────────────────────────
def _palpites(it):
    """Os nomes de artista que quem chama já sabe do vídeo, sem repetir."""
    ps = it.get('palpites')
    if ps is None:
        ps = [it.get('palpite')]
    return [p for p in dict.fromkeys(str(x).strip()[:80] for x in ps if x) if p]


# 13/12/26 (mede.py): + 'A| B' e 'A- B' (sem espaço antes: "SHAMAN| FAIRY TALE", "Billy Idol- Eyes Without A Face")
_SEP_TITULO = re.compile(r'\s+(?:-{1,2}|–|—|\||·|~+)\s+|\s*\|\s*|(?<=\S)[-–—]\s+')
_NUM_FAIXA = re.compile(r'^\s*\d{1,3}\s*[.)]\s*')    # '07. Baco Exu do Blues', '4. Boi Bumbá Caprichoso'


_RUIDO_TITULO = re.compile(r'[\(\[\{][^\)\]\}]*[\)\]\}]|(?i:\b(?:letra|lyrics?|legendad[oa]|tradu[cç][aã]o|oficial|official|'
                           r'clipe|video|vídeo|ao vivo|audio|áudio|hd|4k)\b)')
_GENERICOS = {'various artists', 'varios artistas', 'artistas variados', 'diversos', 'diversos artistas', 'vevo', 'topic',
              'desconhecido', 'unknown', 'musica', 'lyrics', 'letras'}


def _talvez(it):
    """Pedaços do título 'A - B (Letra)' (um deles costuma ser o artista), sem parêntese, sem ruído e sem o número da
    faixa ('07. '), até 3."""
    pedacos = [_NUM_FAIXA.sub('', ' '.join(_RUIDO_TITULO.sub(' ', x).split())).strip(' -')
               for x in _SEP_TITULO.split(it.get('titulo') or '')]
    return [x for x in pedacos[:3] if x] if len(pedacos) > 1 else []


def _chaves_do_item(it):
    """As chaves do banco que podem servir a este vídeo ('v:<id>', os créditos inteiros, os pedaços de feat/' e ')."""
    out = ['v:' + it['id']]
    textos = _linhas_do_item(it) + _talvez({'titulo': it.get('titulo_original') or it.get('titulo') or ''})
    if it.get('canal'):
        textos.append(_canal_limpo(it['canal']))
    for t in textos:
        t = ' '.join(_RUIDO_TITULO.sub(' ', t).split())
        for x in [t] + _SEP_VIRGULA.split(t):
            k = chave(x)
            out += [k, norm(x), k.replace(' ', '')]
            for p in _SEP_CREDITO.split(f' {k} '):
                out += [p.strip()] + [y.strip() for y in _SEP_E.split(p) if y.strip()]
    return [x for x in dict.fromkeys(out) if x]


def _resp_fresca(yid):
    """O que a IA respondeu deste vídeo, se ainda vale ("não sei" só por 1 h). (ficha ou None,) ou None = não perguntado."""
    with _LOCK:
        r = _RESP.get(yid)
        if r is None:
            return None
        if len(r) < 4:                  # gravado por teste antigo: (estilos, artista)
            if not r[0]:
                return (None,)
            gens, pais = _coerente(tuple(e for e in ESTILOS if e in r[0]), '')
            return (_f(r[1] if len(r) > 1 else '', gens, pais, 'baixa', 'ia'),)
        if r[2] is None and time.time() - r[3] > _NAO_SEI_SEG:
            _RESP.pop(yid, None)
            return None
        return (r[2],)


def _ficha_do_v(banco, yid):
    """A resposta da IA guardada no banco pra este vídeo ('v:<id>', 90 dias), ou a correção manual dele, como ficha."""
    r = banco.get('v:' + yid)
    if not (r and r.get('gens') and r.get('fresco')):
        return None
    manual = r.get('fonte') == 'manual'
    e = _na_base(r.get('nome'), True) if r.get('nome') and not manual else None
    if e:
        return _f_base(e)
    gens, pais = _coerente(r['gens'], r.get('pais'))
    if not gens:
        return None
    alta = (manual and bool(pais)) or (r.get('certeza') == 'alta' and bool(pais))
    return _f(r.get('nome'), gens, pais, 'alta' if alta else 'baixa', 'manual' if manual else 'ia')


def _fatos(yid, banco):
    """As fichas do vídeo que valem como fato (só confirmadas): o que a busca concluiu e a resposta da IA guardada."""
    out = []
    with _LOCK:
        vi = _VISTO.get(yid)
    if isinstance(vi, dict) and vi.get('gens') and vi.get('certeza') == 'alta':
        out.append(vi)
    fv = _ficha_do_v(banco, yid)
    if fv and fv.get('certeza') == 'alta':
        out.append(fv)
    return out


def _juntar(fa, fia, pista_):
    """A ficha final: correção manual do vídeo > artista confirmado > IA (escolhe o lado do recorte; alta vence o
    palpite do canal) > o palpite > pista. A IA alta com pista contrária vira baixa. A pista vai junto (o veredito de
    quem não tem país usa)."""
    def _com_pista(f):
        f = dict(f)
        f['pista'] = f.get('pista') or pista_
        return f
    if fia and fia.get('fonte') == 'manual':
        return _com_pista(fia)
    if fa and fa.get('certeza') == 'alta' and (fa.get('teto') or 'ok') == 'ok':
        return _com_pista(fa)
    if fia and fa and fa.get('lados'):
        for lado in fa['lados']:
            if chave(lado['artista']) and chave(lado['artista']) == chave(fia.get('artista')):
                return _com_pista(lado)
    if fia:
        f = dict(fia)
        pg, pp = pista_
        if f.get('certeza') == 'alta' and f.get('fonte') == 'ia' and ((pp and pp != f['pais']) or (pg and pg not in f['gens'])):
            f['certeza'] = 'baixa'
        if fa and fa.get('duvida') and chave(fa.get('artista')) and chave(fa.get('artista')) in (chave(f.get('artista')), chave(_credito_1(f.get('artista')))):
            f['teto'] = 'so_gratis'        # (verificação 2) a IA repetiu o nome que o título pôs em dúvida ("Xamã · Flow" → FLOW)
        if f.get('certeza') == 'alta' or not fa:
            return _com_pista(f)
    if fa:
        return _com_pista(fa)
    f = _vazia()
    f['fonte'] = 'pista'
    return _com_pista(f)


def classificar_ficha(itens, espera=ESPERA_BUSCA, banco=True):
    """13/12/26 (leva36). itens = [{'id', 'titulo' (o do card), 'titulo_original', 'canal', 'oficial', 'topic',
    'artista' (acervo curado), 'palpites'}]. Devolve {youtube_id: ficha} (ver _f). espera = segundos que espera a IA;
    espera=None: nem pergunta (pedido, PIX, listas: o título pode vir do celular e não ensina nada). banco=False: só a
    BASE e a pista (o mede.py e a migração em seco)."""
    itens = [it for it in itens if it.get('id')]
    if not itens:
        return {}
    chaves = []
    for it in itens:
        chaves += _chaves_do_item(it)
    bd = _banco_ler(chaves) if banco else {}
    out, base_f, faltam = {}, {}, []
    for it in itens:
        yid = it['id']
        fa = _ficha_artista(it, bd)
        base_f[yid] = fa
        if fa and fa.get('certeza') == 'alta' and (fa.get('teto') or 'ok') == 'ok':
            continue                             # artista confirmado: nem pergunta à IA
        if _ficha_do_v(bd, yid) or _resp_fresca(yid) is not None:
            continue                             # a IA já respondeu (ou disse "não sei" há menos de 1 h)
        # a IA vê o título do YouTube como veio (o 'titulo' do card pode estar limpo, "Música · Artista")
        faltam.append(dict(it, titulo=it.get('titulo_original') or it.get('titulo') or '',
                           **({'_provavel': fa['artista']} if fa else {})))
    if faltam and espera is not None:
        esperar, novos = [], []
        with _LOCK:
            for it in faltam:
                ev = _EM_VOO.get(it['id'])
                if ev:
                    esperar.append(ev)
                else:
                    novos.append(it)
            novos = novos[:12]                   # mais de 12 de uma vez: o resto fica pra próxima
            if novos and _gemini_disponivel():
                ev = threading.Event()
                try:
                    threading.Thread(target=_rodar, args=(novos, ev), daemon=True).start()
                    for it in novos:
                        _EM_VOO[it['id']] = ev
                    esperar.append(ev)
                except Exception as e:           # sem fio (memória): ninguém fica esperando à toa
                    log.warning('[PUBSHOW estilo] não abriu o fio do Gemini: %s', e)
        fim = time.time() + max(0.0, espera)
        for ev in esperar:
            resto = fim - time.time()
            if resto <= 0:
                break
            ev.wait(resto)
    for it in itens:
        yid = it['id']
        r = _resp_fresca(yid)
        fv = _ficha_do_v(bd, yid)
        fia = fv if (fv and fv['fonte'] == 'manual') else ((r[0] if r else None) or fv)
        f = _juntar(base_f[yid], fia, pista(it.get('titulo_original') or it.get('titulo') or '', it.get('canal') or ''))
        if _COVER.search(chave(it.get('titulo_original') or it.get('titulo') or '')):
            f['teto'] = 'so_gratis'              # cover/tributo: quem toca não é o artista do título (nunca paga)
        pgc = pista('', it.get('canal') or '')[0]   # 14/12/26 (revisão 1a): "Evidências · AC/DC" no canal Sertanejo Raiz
        if pgc in GEN_SO_BR and f.get('gens') and pgc not in f['gens'] and f.get('fonte') != 'manual' and not it.get('artista'):
            f['teto'] = 'so_gratis'              # canal de gênero do Brasil que não é o do artista: nunca paga
        f['fatos'] = tuple(_fatos(yid, bd))
        out[yid] = f
    if espera is not None:                       # só a busca (título do próprio YouTube) ensina o _VISTO
        with _LOCK:
            for yid, f in out.items():
                if f.get('gens') and f.get('certeza') == 'alta':
                    _VISTO.pop(yid, None)
                    _VISTO[yid] = {k: v for k, v in f.items() if k != 'fatos'}
            if len(_VISTO) > _VISTO_MAX:
                for k in list(_VISTO)[:_VISTO_MAX // 4]:
                    _VISTO.pop(k, None)
    return out


def classificar(itens, espera=ESPERA_BUSCA):
    """Casca de antes (17/10/26): {youtube_id: {estilos} ou None (não sei)}. O servidor usa classificar_ficha."""
    return {i: (set(f['gens']) if f.get('gens') else None) for i, f in classificar_ficha(itens, espera).items()}


def _ficha_do_nome(nome, banco=None, manual=None):
    """A ficha de um crédito pelo nome (manual > base > banco). banco/manual no formato de antes ({chave: estilos})
    ou no novo ({chave: linha})."""
    bd = {}
    for d, fonte in ((banco or {}, 'gemini'), (manual or {}, 'manual')):
        for k, v in d.items():
            if isinstance(v, dict):
                bd[k] = v
            elif v:
                bd[k] = {'nome': '', 'gens': tuple(e for e in ESTILOS if e in v), 'pais': '', 'certeza': '',
                         'fonte': fonte, 'fresco': True}
    return _linha(nome, bd, True)


def _do_nome(nome, banco, manual=None):
    """Casca de antes: os estilos conhecidos de um crédito (do artista principal). None = não sei."""
    f = _ficha_do_nome(nome, banco, manual)
    return set(f['gens']) if f and f.get('gens') else None


def artista_do_titulo(titulo):
    """'Back In Black · AC/DC' (título limpo da busca) → 'AC/DC'; sem o ' · ' → ''."""
    t = (titulo or '').strip()
    return t.rsplit(' · ', 1)[1].strip() if ' · ' in t else ''
