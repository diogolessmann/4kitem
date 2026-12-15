"""
pubshow.py — Blueprint PUBSHOW
Jukebox digital 2.0 para bares, pubs e estabelecimentos
"""
import base64
import hmac
import io
import logging
import math
import os
import random
import re
import secrets
import string
import unicodedata
import time as _time
import uuid
import threading as _threading
import requests as _requests
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP   # 27/10/26: os 20% do app, meio centavo pra cima (divisao_app)
from functools import wraps
from html import escape as _html_escape
from flask import (Blueprint, render_template, redirect, request,
                   session, jsonify, send_from_directory)
from werkzeug.security import generate_password_hash, check_password_hash
from pubshow_db import get_pubshow_db, init_pubshow_db, STATUS_PAGOS
from pubshow_db import marcar_fundador, fundador_vagas as _fundador_vagas_db   # Lote D A1 (16/10/26)
from pubshow_db import FUNDADOR_VAGAS, FUNDADOR_MESES   # Lote D B (16/10/26): a oferta do site
from pubshow_db import SHOWS_FORA   # 17/10/26: o grupo Shows saiu (o admin não recria vídeo nessas categorias)
from pubshow_db import ESTILO_RECUSAS_SQL   # 🚫 15/12/26 (leva38): a tabela das recusas do filtro de estilo
import pubshow_estilo   # "aqui só toca rock" com o YouTube livre: estilo pelo ARTISTA (17/10/26)
import pubshow_karaoke as _K   # 🎤 29/10/26: modo karaokê (funções puras: busca, nome, ranking, bloco da TV)
import pubshow_parabens_temas as _PT   # 🎂 29/11/26: os temas do parabéns (as fichas num lugar só: clipe, trecho, frases)
import sqlite3                 # 🎤 29/10/26: OperationalError (banco sem as colunas do karaokê = a consulta de sempre)
try:   # Lote C (16/10/26): pagamento Efí (split e, desde 17/10/26, a ponte). Só é CHAMADO pros bares de PUBSHOW_EFI_BARES
    import pubshow_pay
except ImportError:   # VCa-04: deploy sem o pubshow_pay.py/efi_client.py → PubShow sobe no Asaas, Efí desligada
    pubshow_pay = None
# 17/10/26 (caminho único): a ponte saiu do efi_pix (RifaJá) e usa o mesmo efi_client do split (_efi_cli)

log = logging.getLogger('pubshow')

pubshow_bp = Blueprint('pubshow', __name__, url_prefix='/pubshow')

# ── Configurações ──────────────────────────────────────────────────────────────
_ASAAS_BASE = 'https://api.asaas.com/v3'

TIPOS_ESTABELECIMENTO = {
    'bar':        '🍺 Bar / Boteco',
    'pub':        '🎸 Pub Rock',
    'esportivo':  '⚽ Bar Esportivo',
    'churrasco':  '🥩 Churrascaria',
    'restaurante':'🍽️ Restaurante',
    'academia':   '💪 Academia',
    'barbearia':  '✂️ Barbearia',
    'outro':      '🏢 Outro',
}

CANAIS = {
    # ── MÚSICA ───────────────────────────────────────────────────────────────
    'rock':           {'nome': 'Rock Clips',        'emoji': '🎸',  'cor': '#ef4444', 'cat': 'rock',      'grupo': 'musica'},
    'punk':           {'nome': 'Punk Clips',        'emoji': '⚡',  'cor': '#f97316', 'cat': 'punk',      'grupo': 'musica'},   # 29/10/26: 🤘 = Heavy Metal
    'sertanejo':      {'nome': 'Sertanejo Clips',   'emoji': '🤠',  'cor': '#eab308', 'cat': 'sertanejo', 'grupo': 'musica'},
    'pagode':         {'nome': 'Pagode Clips',      'emoji': '🥁',  'cor': '#22c55e', 'cat': 'pagode',    'grupo': 'musica'},
    'pop':            {'nome': 'Pop Clips',         'emoji': '🎤',  'cor': '#a855f7', 'cat': 'pop',       'grupo': 'musica'},
    # Lote D C (16/10/26): o botão "Variado" do Estilo do bar — canal-lista (como o Sport Mix) que mistura a música.
    # VDC-05 (16/10/26): + a categoria própria 'variado' (o que os bares no Variado pedem e tocou entra nela, e não no Rock)
    'variado':        {'nome': 'Variado',           'emoji': '🎶',  'cor': '#f97316',
                       # 29/10/26 (estilos 2): + Forró e Eletrônica. Funk, Rap e Heavy Metal NÃO entram (só tocam no bar
                       # que acender o botão deles), nem o Rock Nacional (fora do combinado de 20/10).
                       # 29/10/26 (consertador): nem o Country (era vazio; o Variado de quem nunca escolheu não ganha
                       # country americano sem o dono pedir). Variado + 🐎 Country aceso continua misturando o Country.
                       # 04/11/26 (Sertanejo e Pagode de volta ao painel, pubshow_clipes_brasil): a mesma regra. No ar eram
                       # poucos clipes; com os novos, o Variado de quem nunca escolheu passaria a tocar sertanejo e pagode
                       # sem o dono pedir, inclusive no Garage. Variado + 🤠 Sertanejo aceso continua misturando.
                       'cat': ['rock', 'pop', 'punk', 'reggae', 'mpb', 'blues', 'forro', 'eletronica', 'variado'],
                       'grupo': 'musica'},
    # 17/10/26: SHOWS AO VIVO saiu (show passa de 10 min). Canal e vídeos: pubshow_db.SHOWS_FORA
    # ── SPORT ────────────────────────────────────────────────────────────────
    'sport_mix':      {'nome': 'Sport Mix',         'emoji': '🏆',  'cor': '#f59e0b',
                       'cat': ['f1', 'futebol', 'surf', 'aerio', 'radical',
                               'rally', 'wingsuit', 'aviacao', 'lutas', 'skate', 'kitesurf'],
                       'grupo': 'sport'},
    'f1':             {'nome': 'Speed Clips',       'emoji': '🏎️',  'cor': '#e11d48', 'cat': 'f1',        'grupo': 'sport'},
    'futebol':        {'nome': 'Futebol Clips',     'emoji': '⚽',  'cor': '#16a34a', 'cat': 'futebol',   'grupo': 'sport'},
    'surf':           {'nome': 'Surf Clips',        'emoji': '🏄',  'cor': '#0ea5e9', 'cat': 'surf',      'grupo': 'sport'},
    'aerio':          {'nome': 'Aéreo Clips',       'emoji': '🪂',  'cor': '#6366f1', 'cat': 'aerio',     'grupo': 'sport'},
    'radical':        {'nome': 'Radical Clips',     'emoji': '🛹',  'cor': '#f43f5e', 'cat': 'radical',   'grupo': 'sport'},
    'rally':          {'nome': 'Rally / Drift',     'emoji': '🏎️',  'cor': '#f97316', 'cat': 'rally',     'grupo': 'sport'},
    'wingsuit':       {'nome': 'Wingsuit / BASE',   'emoji': '🪂',  'cor': '#3b82f6', 'cat': 'wingsuit',  'grupo': 'sport'},
    'aviacao':        {'nome': 'Jatos / Aviação',   'emoji': '✈️',  'cor': '#06b6d4', 'cat': 'aviacao',   'grupo': 'sport'},
    'lutas':          {'nome': 'UFC / Lutas',       'emoji': '🥊',  'cor': '#dc2626', 'cat': 'lutas',     'grupo': 'sport'},
    'skate':          {'nome': 'Skate Clips',       'emoji': '🛹',  'cor': '#8b5cf6', 'cat': 'skate',     'grupo': 'sport'},
    'kitesurf':       {'nome': 'Kitesurf / Wake',   'emoji': '🌊',  'cor': '#0891b2', 'cat': 'kitesurf',  'grupo': 'sport'},
    # ── MÚSICA EXTRA ─────────────────────────────────────────────────────────
    # 29/10/26: country com emoji próprio (🤠 = Sertanejo) e reggae com o 🌴 do botão (o menu da TV repetia o 🎸 do Rock)
    'country':        {'nome': 'Country / Rodeio',  'emoji': '🐎',  'cor': '#a16207', 'cat': 'country',   'grupo': 'musica'},
    'reggae':         {'nome': 'Reggae Clips',      'emoji': '🌴',  'cor': '#15803d', 'cat': 'reggae',    'grupo': 'musica'},
    # 22/10/26 (enquete do Garage: "Rock + reggae + MPB + blues" ganhou): clipes em pubshow_clipes_estilos
    'mpb':            {'nome': 'MPB Clips',         'emoji': '🎼',  'cor': '#0d9488', 'cat': 'mpb',       'grupo': 'musica'},
    'blues':          {'nome': 'Blues Clips',       'emoji': '🎷',  'cor': '#2563eb', 'cat': 'blues',     'grupo': 'musica'},
    # 29/10/26 (estilos 2, Diogo: "heavy metal, Punk rock, country, pensa mais estilos"): os canais dos botões novos.
    # Clipes em pubshow_clipes_fase2 (pubshow_db._semear_estilos2); o botão só aparece com acervo (_estilos_com_acervo)
    'metal':          {'nome': 'Heavy Metal',       'emoji': '🤘',  'cor': '#be123c', 'cat': 'metal',     'grupo': 'musica'},
    'rock_br':        {'nome': 'Rock Nacional',     'emoji': '📻',  'cor': '#65a30d', 'cat': 'rock_br',   'grupo': 'musica'},
    'forro':          {'nome': 'Forró',             'emoji': '💃',  'cor': '#c2410c', 'cat': 'forro',     'grupo': 'musica'},
    'funk':           {'nome': 'Funk',              'emoji': '🔊',  'cor': '#db2777', 'cat': 'funk',      'grupo': 'musica'},
    'rap':            {'nome': 'Rap',               'emoji': '🎙️',  'cor': '#4f46e5', 'cat': 'rap',       'grupo': 'musica'},
    'eletronica':     {'nome': 'Eletrônica',        'emoji': '🎧',  'cor': '#06b6d4', 'cat': 'eletronica', 'grupo': 'musica'},
    # 14/12/26 (leva36, fatia 3): pop e rap DO BRASIL com categoria própria (pares (pop, br) e (rap, br), como o rock_br)
    'pop_br':         {'nome': 'Pop Nacional',      'emoji': '💿',  'cor': '#9333ea', 'cat': 'pop_br',    'grupo': 'musica'},
    'rap_br':         {'nome': 'Rap Nacional',      'emoji': '🗣️',  'cor': '#3730a3', 'cat': 'rap_br',    'grupo': 'musica'},
    # ── ENTRETENIMENTO ───────────────────────────────────────────────────────
    'batidas':        {'nome': 'Batidas / Crashes', 'emoji': '💥',  'cor': '#b45309', 'cat': 'batidas',   'grupo': 'viral'},
    'standup':        {'nome': 'Stand-up Comedy',   'emoji': '🎭',  'cor': '#7c3aed', 'cat': 'standup',   'grupo': 'entretenimento'},
    # 20/10/26: o botão grande 😂 Comédia do Estilo do bar (Diogo: o dono não abre o "Mais estilos")
    'comedia':        {'nome': 'Comédia',           'emoji': '😂',  'cor': '#a855f7', 'cat': ['batidas', 'standup'],
                       'grupo': 'entretenimento'},
}


def _txt_sobre(cor):
    """29/10/26 (consertador, crítico leigo 5): a letra do botão aceso e da ficha do celular sobre a cor do estilo.
    Escura quando o branco fica abaixo de 3:1 (Sertanejo, Pagode, Esporte, Eletrônica, Punk, Variado), senão branca."""
    try:
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
               for c in (int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5))]
        lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
        return '#111' if 1.05 / (lum + 0.05) < 3 else '#fff'
    except Exception:
        return '#fff'


for _cv in CANAIS.values():
    _cv['txt'] = _txt_sobre(_cv.get('cor', ''))

# Lote D C (16/10/26): "Estilo do bar" do painel = 5 botões grandes. Cada um põe a TV num canal E deixa na busca do
# cliente só os estilos da família (as MESMAS colunas da lista antiga: temas_habilitados = generos_jukebox).
# 'variado' = a TV mistura a música e o cliente busca em tudo (NULL). Os outros canais ("mais estilos") só trocam a
# TV e liberam a busca inteira. Nada muda no banco até o dono tocar num botão (o salvo antes continua valendo).
# 29/10/26 (estilos 2, print do Diogo: "Era pra ser apenas rock"): cada botão de música = 1 canal = 1 tema. Rock = só
# ['rock'] e Sertanejo = só ['sertanejo']: Punk e Country viraram botões próprios. O salvo antigo (['rock','punk'],
# ['sertanejo','country']) continua valendo: Rock + Punk aparece como está; o Sertanejo antigo continua Sertanejo
# (o country dele era a mesma família, sem clipe nenhum: _sem_country_legado). A TV toca como tocava (_legado).
# 'grupo' = o título pequeno do painel (GRUPOS_ESTILO), pro leigo achar. Emoji sem repetir e que aparece no Windows 10
# (nada de bandeira, que vira "BR", nem 🪗/🪕, que viram quadrado).
ESTILOS_BAR = {
    # ── Rock e pesado ──
    'rock':       {'nome': 'Rock',          'emoji': '🎸', 'canal': 'rock',       'temas': ['rock'],       'grupo': 'rock'},
    'metal':      {'nome': 'Heavy Metal',   'emoji': '🤘', 'canal': 'metal',      'temas': ['metal'],      'grupo': 'rock'},
    'punk':       {'nome': 'Punk',          'emoji': '⚡', 'canal': 'punk',       'temas': ['punk'],       'grupo': 'rock'},
    'rock_br':    {'nome': 'Rock Nacional', 'emoji': '📻', 'canal': 'rock_br',    'temas': ['rock_br'],    'grupo': 'rock'},
    'blues':      {'nome': 'Blues',         'emoji': '🎷', 'canal': 'blues',      'temas': ['blues'],      'grupo': 'rock'},   # enquete do Garage, 22/10/26
    # ── Brasil ──
    'sertanejo':  {'nome': 'Sertanejo',     'emoji': '🤠', 'canal': 'sertanejo',  'temas': ['sertanejo'],  'grupo': 'brasil'},
    'pagode':     {'nome': 'Pagode',        'emoji': '🥁', 'canal': 'pagode',     'temas': ['pagode'],     'grupo': 'brasil'},
    'mpb':        {'nome': 'MPB',           'emoji': '🎼', 'canal': 'mpb',        'temas': ['mpb'],        'grupo': 'brasil'},   # enquete do Garage, 22/10/26
    'forro':      {'nome': 'Forró',         'emoji': '💃', 'canal': 'forro',      'temas': ['forro'],      'grupo': 'brasil'},
    'funk':       {'nome': 'Funk',          'emoji': '🔊', 'canal': 'funk',       'temas': ['funk'],       'grupo': 'brasil'},
    # 14/12/26 (leva36, fatia 3): 💿 Pop Nacional e 🗣️ Rap Nacional = os pares (pop, br) e (rap, br), no padrão do 📻 Rock
    # Nacional (nome, 1 canal = 1 tema; emoji único e que o Windows 10 desenha). Aparecem com 15+ clipes na categoria, como
    # todos; o 🎉 Do Brasil já abrange os dois (PACOTE_CATS vem do CAT_PAR)
    # (revisão de telas, 14/12) o veto do funk vale neles como no 🎉: sem o 🔊, Anitta e Pabllo Vittar (pop + funk) e os MCs do
    # trap não entram; a faixa do celular diz "(sem funk)" (rotulo_sem_funk) e a recusa "Aqui só toca Pop Nacional, menos funk!"
    # (sem_funk → _botoes_do_estilo põe ", menos funk" 1 vez no fim da frase)
    'pop_br':     {'nome': 'Pop Nacional',  'emoji': '💿', 'canal': 'pop_br',     'temas': ['pop_br'],     'grupo': 'brasil',
                   'sem_funk': True, 'rotulo_sem_funk': 'Pop Nacional (sem funk)'},
    'rap_br':     {'nome': 'Rap Nacional',  'emoji': '🗣️', 'canal': 'rap_br',     'temas': ['rap_br'],     'grupo': 'brasil',
                   'sem_funk': True, 'rotulo_sem_funk': 'Rap Nacional (sem funk)'},
    # ── Mundo ──
    'pop':        {'nome': 'Pop',           'emoji': '🎤', 'canal': 'pop',        'temas': ['pop'],        'grupo': 'mundo'},
    'country':    {'nome': 'Country',       'emoji': '🐎', 'canal': 'country',    'temas': ['country'],    'grupo': 'mundo'},
    'reggae':     {'nome': 'Reggae',        'emoji': '🌴', 'canal': 'reggae',     'temas': ['reggae'],     'grupo': 'mundo'},   # pedido do Garage, 20/10/26
    'rap':        {'nome': 'Rap',           'emoji': '🎙️', 'canal': 'rap',        'temas': ['rap'],        'grupo': 'mundo'},
    'eletronica': {'nome': 'Eletrônica',    'emoji': '🎧', 'canal': 'eletronica', 'temas': ['eletronica'], 'grupo': 'mundo'},
    # ── Variado ──
    # 14/12/26 (leva36, fatia 2): o 🎶 Variado (= sem filtro nenhum) é LEGADO: só aparece no painel do bar que já está salvo nele
    # (legado=True: nunca entra nos visíveis). No lugar dele, 2 botões-PACOTE (pubshow_estilo.PACOTE_PARES/PACOTE_CATS): o tema
    # 'variado_fora'/'variado_br' entra em temas_habilitados e generos_jukebox como qualquer tema. pacote=True: acende só pelos
    # temas, nunca pelo canal (o canal 'variado' sem temas é o legado). fala = como o cliente lê no aviso "Aqui só toca…".
    # Grupo "Variado" próprio (crítica de telas, 14/12: "Na TV" é Esporte e Comédia, que só mexem no telão; o pacote mexe na
    # busca e no PIX). Nome curto no botão ("Internacional" não cabe nas 3 colunas de 390 px): o título do grupo já diz Variado.
    # A ordem do dicionário é a ordem do painel (grupo a grupo): o Variado vem antes de "Na TV".
    # (revisão de telas, 14/12): "Mundo"/"Brasil" colidiam com os títulos dos grupos Mundo e Brasil da mesma tela → "De fora" /
    # "Do Brasil". rotulo = a faixa e o selo do CELULAR do cliente ("Aqui toca: 🌎 Música de fora"); rotulo_sem_funk = o 🎉 com o
    # 🔊 Funk apagado (a faixa já avisa o que a recusa vai dizer).
    'variado':    {'nome': 'Variado',       'emoji': '🎶', 'canal': 'variado',    'temas': None,           'grupo': 'variado', 'legado': True},
    'variado_fora': {'nome': 'De fora',   'emoji': '🌎', 'canal': 'variado', 'temas': ['variado_fora'], 'grupo': 'variado',
                     'pacote': True, 'fala': 'música de fora', 'rotulo': 'Música de fora', 'cor': '#0369a1'},
    # 14/12/26 (fatia 3, verificação): o ", menos funk" sai da fala e vira o sufixo único da frase (sem_funk, _botoes_do_estilo):
    # "música do Brasil e Rock, menos funk" em vez de "música do Brasil, menos funk e Rock" (lia como "menos Rock")
    'variado_br':   {'nome': 'Do Brasil', 'emoji': '🎉', 'canal': 'variado', 'temas': ['variado_br'],   'grupo': 'variado',
                     'pacote': True, 'fala': 'música do Brasil', 'sem_funk': True,
                     'rotulo': 'Música do Brasil', 'rotulo_sem_funk': 'Música do Brasil (sem funk)', 'cor': '#c026d3'},
    # ── Na TV ──
    # 20/10/26 (Diogo: "clicar no mais estilo os burro nao le"): o que importa vira botão grande. Esporte = Sport Mix;
    # Comédia = batidas + stand-up. Os temas deles entram só na mistura da TV: o cliente continua pedindo música
    # (o filtro do celular e do YouTube usa só os temas de música, _so_musica).
    'esporte':    {'nome': 'Esporte',       'emoji': '⚽', 'canal': 'sport_mix',  'temas': list(CANAIS['sport_mix']['cat']), 'grupo': 'tv'},
    'comedia':    {'nome': 'Comédia',       'emoji': '😂', 'canal': 'comedia',    'temas': ['batidas', 'standup'], 'grupo': 'tv'},
}
for _e in ESTILOS_BAR.values():
    if _e.get('cor'):
        _e['txt'] = _txt_sobre(_e['cor'])   # 14/12/26: botão com cor própria (os outros usam a do canal)
GRUPOS_ESTILO = (('rock', 'Rock e pesado'), ('brasil', 'Brasil'), ('mundo', 'Mundo'), ('variado', 'Variado'), ('tv', 'Na TV'))
# categoria → botão (Rock, Esporte…): o rodízio da mistura vai de botão em botão, não de categoria em categoria
# (senão Rock + Esporte = 1 rock a cada 11 esportes)
_BOTAO_DA_CAT = {t: k for k, e in ESTILOS_BAR.items() for t in (e['temas'] or [])}
# 29/10/26 (consertador, crítico de lógica 1: "nada muda sem o dono tocar"): o salvo de ANTES do estilos 2 (sem a marca
# estilo_v2, que o painel grava no toque) é lido como era. Na mistura, o Punk roda junto com o Rock (o botão Rock era
# rock + punk) e o country do botão Sertanejo sai (era a família do Sertanejo e não tinha clipe nenhum). Sem isso, no
# deploy a TV de quem não tocou em nada passava a tocar country americano e o Punk dobrava. O 1º toque grava a marca.
_GRUPO_LEGADO = {'punk': 'rock', 'country': 'sertanejo'}
# 14/12/26 (leva36, fatia 3): o 🎶 Variado legado (canal 'variado' sem botão aceso) continua tocando o que o público pediu e
# tocou nele e que a fatia 3 mandou pra 'metal' (até 14/12 entrava como 'rock', que está na lista do canal): nada some da TV
# de quem não tocou em nada (no Garage eram 256 pedidos). O metal CURADO (pubshow_clipes_fase2) segue só no 🤘 e no 🌎, como
# desde 29/10 ("Funk, Rap e Heavy Metal NÃO entram" no Variado). Só pedido_publico, só no legado (com botão aceso, o pedido
# toca onde a categoria dele toca). (verificação 14/12) "legado" aqui = o 🎶 Variado sem botão aceso E o salvo de antes do
# estilos 2 (sem estilo_v2, _legado) que toca 'rock': canal 'rock' ou a mistura antiga ['rock', 'reggae'…]. Quem tocou no 🎸
# depois de 29/10 escolheu "Rock = só rock" e não ganha o metal pedido. (verificação 2) punk e blues também: a acervo_cru_v1 tira
# de 'rock' os pedidos de punk e de blues puro, que o canal 'rock' legado e a mistura antiga sem 🎷 tocavam. No rodízio da mistura
# antiga esses PEDIDOS rodam com o Rock (só eles; o metal/punk/blues curado fica no grupo dele).
_LEGADO_PEDIDOS = ('metal', 'punk', 'blues')


def _toca_pedidos_legado(canal_key, cat, temas, legado):
    return bool(_LEGADO_PEDIDOS) and ((canal_key == 'variado' and not temas)
                                       or (legado and 'rock' in (cat if isinstance(cat, list) else [cat])))


def _legado(b):
    """True = o salvo é de antes do estilos 2 (o dono não tocou num botão depois do deploy)."""
    return not pubshow_estilo._campo(b, 'estilo_v2')


def _sem_country_legado(lista, b):
    """Salvo antigo do botão Sertanejo (['sertanejo','country']) = Sertanejo, como era: o country sai da lista."""
    if lista and 'sertanejo' in lista and 'country' in lista and _legado(b):
        return [t for t in lista if t != 'country']
    return lista


def _so_musica(temas):
    """Só os temas que são estilo de MÚSICA (o filtro do celular e do YouTube); Esporte e Comédia ficam só na TV.
    14/12/26 (fatia 2): o pacote (🌎 / 🎉) é música."""
    return [t for t in (temas or []) if t in pubshow_estilo.CANAL_ESTILO or t in pubshow_estilo.PACOTE_PARES] or None


def _cats_dos_temas(temas):
    """14/12/26 (leva36, fatia 2): a lista de temas salva (temas_habilitados / generos_jukebox) vira a lista de CATEGORIAS do
    acervo: o pacote ('variado_fora' / 'variado_br') abre nas categorias dele (pubshow_estilo.PACOTE_CATS); o resto fica como
    está. Ordem preservada, sem repetir. TODO SQL `categoria IN (...)` que lê a lista do bar passa por aqui (senão a lista do bar
    e a busca local de quem acendeu um pacote ficam vazias). None/[] → None."""
    if not temas:
        return None
    out = []
    for t in temas:
        for c in (pubshow_estilo.PACOTE_CATS.get(t) or [t]):
            if c not in out:
                out.append(c)
    return out or None


# 29/10/26 (estilos 2): botão de música só aparece no painel com acervo (Country vazio nunca mais vira botão). Esporte e
# Comédia sempre (não são estilo de música; o banco de teste nem tem comédia). Aceso aparece sempre.
# 14/12/26 (fatia 2): o 🎶 Variado saiu do "sempre": só aceso (legado). Os pacotes contam o acervo das categorias deles.
_ESTILO_MIN_CLIPES = 15
_ESTILO_SEMPRE = ('esporte', 'comedia')


def _estilos_com_acervo():
    """Os botões que aparecem no painel: os de música com >= 15 clipes ativos no canal (o pacote conta as categorias dele) +
    Esporte e Comédia; o 🎶 Variado legado nunca (só aceso). 1 consulta só (contagem por categoria). Falhou = todos menos o
    legado (botão nunca some por erro de banco)."""
    try:
        conn = get_pubshow_db()
        try:
            n = {r[0]: r[1] for r in conn.execute(
                'SELECT categoria, COUNT(*) FROM pubshow_videos WHERE ativo=1 GROUP BY categoria').fetchall()}
        finally:
            conn.close()
    except Exception as e:
        log.warning('[PUBSHOW] contagem do acervo por estilo falhou: %s', e)
        return {k for k, e in ESTILOS_BAR.items() if not e.get('legado')}   # 14/12/26: nem no erro o 🎶 Variado volta
    out = set(_ESTILO_SEMPRE)
    for k, e in ESTILOS_BAR.items():
        if e.get('legado'):
            continue                     # 14/12/26: o 🎶 Variado só aparece aceso
        cat = _cats_dos_temas(e['temas']) if e.get('pacote') else CANAIS.get(e['canal'], {}).get('cat', e['canal'])
        if sum(n.get(c, 0) for c in (cat if isinstance(cat, (list, tuple)) else [cat])) >= _ESTILO_MIN_CLIPES:
            out.add(k)
    return out


def _estilo_estado(b):
    """29/10/26 (estilos 2, conserto P do diagnóstico, generalizado): o que o painel ACENDE, o menu da TV lista e o
    selo do celular mostra (a mesma regra nos 3). Aceso = o SALVO (temas_habilitados) coberto inteiro por botões (no
    Variado e fora dele: canal Rock + salvo Rock e Punk = os 2 acesos); salvo pela metade ou vazio = o botão do canal
    no ar (ou da família dele: Skate → Esporte). O "📺 No ar" segue o canal (_no_ar_txt).
    nota = o salvo não bate com os acesos ("Hoje o cliente busca só…", com os nomes dos botões de música do salvo);
    extra = o 1º toque deixa SÓ o botão tocado (canal fora dos botões, ou a nota).
    29/10/26 (consertador, crítico de lógica 2): a TV fora dos acesos (Pop do fallback, admin, /painel/canal) NÃO liga
    o extra: o painel mostra o salvo, então o toque liga e desliga a partir do que está aceso (tirar o Punk tira o Punk)."""
    ck = pubshow_estilo._campo(b, 'canal_atual') or 'rock'
    ck = ck if ck in CANAIS else 'rock'          # VDC-06: vazio ou inexistente = Rock, o fallback da TV
    tm = set(_temas_do_bar(b) or [])
    # 14/12/26 (fatia 2): o pacote (🌎/🎉) nunca acende pelo canal: canal 'variado' sem temas = o 🎶 Variado legado
    familia = [k for k, e in ESTILOS_BAR.items() if not e.get('pacote') and (ck == e['canal'] or (e['temas'] and ck in e['temas']))]
    do_canal = familia[0] if familia else ''
    por_temas = [k for k, e in ESTILOS_BAR.items() if tm and e['temas'] and set(e['temas']) <= tm]
    cobre = {t for k in por_temas for t in ESTILOS_BAR[k]['temas']}
    acesos = por_temas if (ck == 'variado' or (por_temas and tm <= cobre)) else []
    if not acesos and do_canal:
        acesos = [do_canal]
    cobre_ac = {t for k in acesos for t in (ESTILOS_BAR[k]['temas'] or [])}
    nota = bool(tm) and tm != cobre_ac
    nomes = [e['nome'] for k, e in ESTILOS_BAR.items()
             if k not in _ESTILO_SEMPRE and e['temas'] and tm & set(e['temas'])] if nota else []
    extra = ck not in {e['canal'] for e in ESTILOS_BAR.values()} or nota
    return {'canal': ck, 'acesos': acesos, 'nota': nota, 'nomes': nomes, 'extra': bool(extra)}


def _aqui_toca(b):
    """29/10/26 (Diogo: "no controle do cliente um lembrete do que o bar gosta que toque"): os botões de música do que o
    cliente acha (generos_jukebox = o SALVO), na ordem do painel, com emoji, nome e cor. [] = Variado ou sem estilo
    (a faixa some). Vem pronto na página (nenhuma pergunta a mais ao servidor).
    29/10/26 (consertador, crítico de lógica 5): a MESMA fonte do painel e do selo (_estilo_estado), e só com o salvo
    coerente: o dono tocou num botão (estilo_yt), sem a nota, e a lista do cliente = a música da TV. Lista de antes de
    17/10 ou as 2 listas diferentes = [] (o selo do topo fica como antes e não diz outra coisa que a faixa)."""
    import json as _json
    try:
        if not pubshow_estilo._campo(b, 'estilo_yt'):
            return []
        g = _json.loads(pubshow_estilo._campo(b, 'generos_jukebox') or 'null')
        gs = set(_sem_country_legado([x for x in g if isinstance(x, str)], b) or []) if isinstance(g, list) else set()
        est = _estilo_estado(b)
        if not gs or est['nota'] or gs != set(_so_musica(_temas_do_bar(b)) or []):
            return []
    except Exception:
        return []
    return [{'k': k, 'emoji': ESTILOS_BAR[k]['emoji'], 'nome': _rotulo_cliente(k, est['acesos']),
             'cor': ESTILOS_BAR[k].get('cor') or CANAIS.get(ESTILOS_BAR[k]['canal'], {}).get('cor', '#f97316'),
             'txt': ESTILOS_BAR[k].get('txt') or CANAIS.get(ESTILOS_BAR[k]['canal'], {}).get('txt', '#fff')}
            for k in est['acesos'] if k not in _ESTILO_SEMPRE and ESTILOS_BAR[k]['temas']]


def _rotulo_cliente(k, acesos):
    """14/12/26 (fatia 2, revisão de telas): o nome do botão como o CLIENTE lê na faixa "Aqui toca" e no selo do topo: o pacote
    diz "Música de fora" / "Música do Brasil (sem funk)" (o painel e a TV seguem com o nome curto "De fora" / "Do Brasil")."""
    e = ESTILOS_BAR[k]
    if e.get('rotulo_sem_funk') and 'funk' not in (acesos or ()):   # 🎉 e, desde a fatia 3, 💿 e 🗣️
        # (verificação 14/12) "(sem funk)" 1 vez só: no 🎉 quando ele está aceso ("💿 Pop Nacional · 🎉 Música do Brasil (sem funk)"),
        # senão no 1º botão aceso que tem o aviso ("💿 Pop Nacional (sem funk) · 🗣️ Rap Nacional")
        alvo = 'variado_br' if 'variado_br' in acesos else next((x for x in acesos if ESTILOS_BAR.get(x, {}).get('rotulo_sem_funk')), k)
        if k == alvo:
            return e['rotulo_sem_funk']
    return e.get('rotulo') or e['nome']


# 20/10/26 (Diogo: "vídeos legais de esporte... mas pôr música sobre eles"): ⚽ Esporte + um estilo de MÚSICA acesos →
# a TV mostra em tela cheia um vídeo de esporte que NÃO é do YouTube (Pexels, mudo, no bucket R2 dele) e o clipe do
# YouTube numa janela, com o som dele. Regras do YouTube: 1 player só tocando, nada na frente dele, ≥ 480x270, som só
# dele (não se troca o som de vídeo do YouTube). Nesse modo o YouTube da TV só toca música.
# Liga com a env PUBSHOW_FUNDO_URL (endereço público da pasta dos vídeos no bucket); sem ela, Esporte + Rock = a
# mistura de antes (vídeos de esporte do YouTube no meio das músicas).
def _fundo_url():
    return (os.environ.get('PUBSHOW_FUNDO_URL') or '').strip().rstrip('/')


def _fundo_ativo(b):
    """Esporte + algum estilo de música acesos (canal Variado com os temas dos dois), com o bucket configurado."""
    if not b or not _fundo_url():
        return False
    try:
        ck = (b.get('canal_atual') if hasattr(b, 'get') else b['canal_atual']) or ''
    except Exception:
        return False
    temas = set(_temas_do_bar(b) or [])
    return ck == 'variado' and set(ESTILOS_BAR['esporte']['temas']) <= temas and bool(_so_musica(list(temas)))


def _fundo_clipes(b):
    """Os endereços dos vídeos de fundo (pubshow_fundos.FUNDOS no bucket) quando o modo está ligado; senão None."""
    if not _fundo_ativo(b):
        return None
    try:
        from pubshow_fundos import FUNDOS
    except Exception as e:
        log.error('[PUBSHOW] lista dos vídeos de fundo falhou: %s', e)
        return None
    base = _fundo_url()
    return [f'{base}/{f[0]}' for f in FUNDOS] or None

# Plano ÚNICO (15/10/26, decisão padrão 1 — reversível): acabou Starter/Bar/Pro/Rede. A chave fica
# 'bar' (é o que está gravado no banco, nos links e no externalReference do Asaas) e TUDO é liberado.
# Preço em 1 lugar só: env PUBSHOW_PLANO_CENT (centavos; padrão 7990 = R$ 79,90 — decisão do Diogo, 17/10/26).
# Painel, planos, e-mails, home do 4kitem, llms.txt e saas-admin leem daqui — nunca número escrito à mão.
def _plano_cent() -> int:
    try:
        v = int(str(os.environ.get('PUBSHOW_PLANO_CENT', '7990')).strip())
        return v if v > 0 else 7990
    except Exception:
        return 7990


def _brl_cent(cent: int) -> str:
    """7990 → 'R$ 79,90' (milhar com ponto); -550 → 'R$ -5,50' (VCa-06, 16/10/26: o divmod do negativo dava -6,50)."""
    cent = int(cent)
    reais, cents = divmod(abs(cent), 100)
    return 'R$ {}{},{:02d}'.format('-' if cent < 0 else '', f'{reais:,}'.replace(',', '.'), cents)


PLANO_CENT = _plano_cent()
SUPORTE_WA     = '5547997766831'      # WhatsApp de suporte do PubShow (decisão padrão 6, 15/10/26)
SUPORTE_WA_FMT = '(47) 99776-6831'

PLANO = {
    'nome': 'PubShow',
    'emoji': '🍺',
    'preco': PLANO_CENT / 100,
    'preco_cent': PLANO_CENT,
    'preco_fmt': _brl_cent(PLANO_CENT),
    'descricao': 'Um plano só. Tudo incluso.',
    'features': ['TV com clipes a noite toda, todos os estilos',
                 'Pedir música é grátis pelo QR, sem app',
                 'Todos os momentos pagos no PIX (parabéns, recado, chamar o garçom…)',
                 # 💰 29/11/26: o "Donate para o bar" saiu daqui (saiu do celular, do painel e do site)
                 'OK do gerente pra cantada',
                 'Promoção relâmpago na TV',
                 '1 propaganda do bar na TV (texto ou imagem)',
                 'Relatório do que os momentos renderam',
                 'Aviso no celular quando chega pedido',
                 f'Suporte no WhatsApp {SUPORTE_WA_FMT}'],
    'max_tipos': None,        # todos os tipos de pedido
    'max_anuncios': 1,        # 17/10/26 (Diogo): 1 propaganda só, texto ou imagem; quem já tinha mais guarda as dele
    'analytics': True,
    'whatsapp': True,
    'happy_hour': False,      # 17/10/26 (decisão 2): sem happy hour, preço fixo
    'grupos_tv': None,        # todos os canais
}
PLANOS = {'bar': PLANO}
# Chaves antigas que ainda podem chegar (banco antigo, externalReference de assinatura Asaas, link
# velho /assinar/pro): todas valem o plano único. O init do banco normaliza pra 'bar'.
PLANOS_LEGADOS = ('starter', 'pro', 'rede', 'premium')


def _rede_ligada() -> bool:
    """Plano Rede DESLIGADO (decisão padrão 2, 15/10/26): rotas dão 404 sem PUBSHOW_REDE=1.
    Dados e tabelas ficam (owner_business_id não é apagado)."""
    return os.environ.get('PUBSHOW_REDE', '') == '1'


def _plano_permite(b, feature: str) -> bool:
    """Plano único: tudo liberado. 'multi' (Rede) só com PUBSHOW_REDE=1."""
    if feature == 'multi':
        return _rede_ligada()
    return bool(PLANO.get(feature, False))


def _plano_canais_permitidos(b) -> dict:
    """Plano único: todos os canais."""
    return CANAIS


def _plano_max_anuncios(b) -> int:
    return int(PLANO['max_anuncios'])


def _plano_tipos_permitidos(b) -> list | None:
    """Plano único: None (= todos os tipos)."""
    return None


def _cartao_tv_ligado():
    """09/11/26 (dono do Garage: "quanto mais fácil"; Diogo: "quanto menos coisa pra clicar melhor"): a faixa
    "Tu apareceu na TV" saiu do celular do cliente em todo bar. Só PUBSHOW_CARTAO_TV=1 religa (env lida na hora)."""
    return os.environ.get('PUBSHOW_CARTAO_TV', '0').strip().lower() in ('1', 'true', 'on', 'sim', 'yes')


@pubshow_bp.context_processor
def _ctx_pubshow():
    """Suporte e plano único em TODO template do blueprint (15/10/26) — nada de número à mão."""
    return {'SUPORTE_WA': SUPORTE_WA, 'SUPORTE_WA_FMT': SUPORTE_WA_FMT, 'PLANO': PLANO,
            'rede_ligada': _rede_ligada(),
            'cartao_tv_ligado': _cartao_tv_ligado(),   # 09/11/26: faixa "Tu apareceu na TV" desligada por padrão
            # 27/10/26 (D4): a regra dos 20% em palavras e a linha "R$ 4,80 pro bar · 20% do app" (env lida na hora)
            'divisao_txt': divisao_txt, 'APP_REGRA_TXT': app_regra_txt(), 'DONATE_BAR_FAIXA': _donate_faixa_txt(),
            'GARCOM_APP_TXT': garcom_app_txt(),   # 🙋 16/11/26: a exceção da regra ("no 🙋, R$ 0,70")
            # taxa de serviço que o CLIENTE paga a mais no PIX automático (Ajustes mostra o preço final, 16/10/26)
            'TAXA_SERVICO': (PIX_TAXA_CONVENIENCIA if os.environ.get('ASAAS_API_KEY') else 0.0)}


# ── Diretório de uploads de slides ───────────────────────────────────────────
_SLIDES_DIR = os.path.join(
    os.environ.get('DATA_DIR', os.path.abspath(os.path.dirname(__file__) or '.')),
    'pubshow_slides'
)


GORJETA_VALORES = (5.0, 10.0, 20.0, 50.0)   # opções de gorjeta no celular do cliente
TIPOS_SEMPRE_GRATIS = ('musica', 'musica_especifica', 'musica_externa')   # nunca cobrados, mesmo com precos_custom (YouTube incluído — 12/09/26, Garage tinha 0,50)
# 💰 29/11/26 (Diogo: "menos é mais"): o 🙏 Donate para o bar saiu do celular, do painel, da TV e do site, igual à gorjeta.
# O pedido de donate já criado/pago segue conciliando, no repasse, no admin e no histórico (o tipo continua no TIPOS_PEDIDO)
TIPOS_OCULTOS = ('gorjeta', 'pular_espera', 'casamento', 'chegada', 'donate_bar')   # existem no banco/TV, mas o cliente não vê (11/09/26). 🚀 23/11/26: o 'vip' saiu daqui (virou o Super fura fila)
MSG_DONATE_FORA = 'O donate não está mais disponível. Pede uma música ou um momento na TV. 🎵'   # 💰 29/11/26: o POST velho de donate/gorjeta
# 15/11/26 (Diogo): o Pedido de namoro ('casamento') saiu do celular e do painel; o 🙋 Ei, garçom! entrou no lugar. O
# pedido antigo já pago continua passando na TV (a TV e o /api/status ainda conhecem o tipo)
# 09/11/26 (Diogo: "remove o pular espera"): o ⏩ sai do celular, do painel e do site. O pedido ⏩ que já existe continua
# na fila (TIPOS_MUSICA_FILA e os IN do SQL não mudam), é tocado e cobrado como antes. O lugar dele no celular vai para o
# karaokê ("🎤 Cante sua música"), na próxima leva.
# 27/10/26: a gorjeta saiu do cardápio (virou o Donate para o bar); fica no banco/TV/caixinha pro histórico
TIPOS_EQUIPE  = ('gorjeta',)   # dinheiro da EQUIPE, não do caixa da casa — somado à parte no painel
# 🎉 16/11/26 (L2, Diogo: "Chegamos tira fora"): o 🎉 saiu do celular, do painel, do canto da TV e do site (TIPOS_OCULTOS
# e SITE_MOMENTOS); quem comprava 🎉 compra o 📣 Salve pro pessoal. O 🎉 antigo já pago continua passando na TV
# 16/11/26 (L2): todo recado escrito pelo cliente tem até RECADO_MAX letras (era 80): 2 linhas grandes na TV. Vale pra
# todo tipo (é a mesma linha do POST), inclusive o recado do Donate para o sistema (que não vai pra TV)
RECADO_MAX = 60
# 🎵 07/12/26 (leva32 C; pedido do Garage de 01/12: "o nome e a mensagem embaixo do telão pelo menos metade da música"):
# a música grátis, o ⚡ e o 🚀 (a mesma folha no celular) não têm texto livre. O celular manda o NÚMERO de um recado desta
# lista (1..N) e o servidor grava o texto dele na `mensagem` (sem coluna nova). Até 40 letras, sem preço, sem "beba", serve
# pra qualquer bar; os emojis já aparecem em outras frases da TV (TV box velha não desenha emoji novo)
RECADOS_PRONTOS = (
    'Essa é pra animar a mesa! 🎉', 'Aumenta o som!', 'Essa é pra cantar junto 🎤', 'Um brinde pra quem chegou agora 🍻',
    'Essa vai pra galera do fundo', 'Clássico que não pode faltar', 'Boa noite, pessoal!', 'Essa é pra matar a saudade',
    'Hoje a noite é nossa', 'Dedico pra minha mesa ❤️', 'Bora dançar!', 'Valeu, galera! 👏',
)
TIPOS_RECADO_PRONTO = TIPOS_SEMPRE_GRATIS + ('flash', 'vip', 'pular_espera')


def _recado_pronto(v):
    """O texto do recado nº v (1..N); qualquer outra coisa (vazio, 0, 99, texto) = sem recado, nunca erro."""
    v = str(v or '').strip()
    return RECADOS_PRONTOS[int(v) - 1] if re.fullmatch(r'[0-9]{1,2}', v) and 1 <= int(v) <= len(RECADOS_PRONTOS) else ''

# TV_PEDIDOS_JS: as notas do static/pubshow/tv_pedidos.js moram aqui, porque lá comentário pesa na TV (teto de 220 KB do
# t_sons_banco_11nov s4; 07/12/26, leva32: a placa levou a TV a ~225,1 KB, quase no teto). Ele carrega DEPOIS do <script>
# do tv.html e só EMBRULHA funções globais da página (sem ele a TV segue igual). Caixinha (Chrome 66): sem ?. nem ??, sem
# .at( / replaceAll; CSS sem clamp/min/max/inset; texto de cliente só por textContent. O fluxo do 🎂 está no cabeçalho do
# pubshow_parabens_temas.py.
# - recado de momento (_recado): 90 s na tarja (era 15; Garage 04/12: "no mínimo um minuto e meio") e sai 20 s antes do
#   fim da música (o AÍ VEM do próximo pedido cabe); em música curta, nunca menos que os 15 s. No fim, a placa herda a
#   tarja sem piscar.
# - a PLACA do pedido (leva32; Garage 01/12: "o nome e a mensagem embaixo do telão pelo menos metade da música") é o fundo
#   da tarja: não usa o _esqT, qualquer faixa escreve por cima e ela volta no tick seguinte, só apaga a dela. Música nova:
#   a placa e o recado da anterior (RT) saem na hora (plcSai). Entra aos 8 s de clipe e só faltando > 40 s (nunca 1–2 s
#   na tela); a que está no ar sai aos 33 s do fim: a PRÓXIMA (-34 s) escreve por cima, sem apagar e acender. Buffering
#   (3) conta como tocando; TV em pé (a tarja fica por cima do QR), promoção, aviso do cantor, 🎂 e 🎁 = sem placa. A tela
#   mudou de tamanho com a placa no ar: encaixa a letra de novo. placaTxt devolve [texto, classe, cor da borda]; p = o
#   pedido que toca (null = música da casa: o convite, só com o jukebox aberto de verdade).
# - nomeCurto (placa de 🎵 ⚡ 🚀): só a 1ª palavra ("Ana Piranha" → "Ana"), com o número que vem junto ("Mesa 7"); 1ª
#   palavra de 1 letra com mais palavras ("A galera"), 1ª palavra só de número ("10 Amigos", "007") e "Convidado" =
#   sem nome; 12 letras sem partir emoji. A PRÓXIMA
#   (_chNome) e a coluna seguem com o nome delas. O emoji do fim do recado pronto fica fora das aspas:
#   “Essa é pra cantar junto” 🎤.
# - nome1 conta letras com Array.from (o emoji não sai partido).

TIPOS_PEDIDO = {
    'musica':           {'nome': 'Música aleatória',       'emoji': '🎵', 'preco': 0.00,  'cor': '#3b82f6'},   # GRÁTIS (decisão 11/09/26)
    'musica_especifica':{'nome': 'Escolher a música',      'emoji': '🎯', 'preco': 0.00,  'cor': '#06b6d4'},   # GRÁTIS (decisão 11/09/26)
    'musica_externa':   {'nome': 'Pedir qualquer música',  'emoji': '🌐', 'preco': 0.00,  'cor': '#dc2626'},   # GRÁTIS por padrão (11/09/26); o bar pode cobrar em precos_custom
    'flash':            {'nome': 'Furar a fila',           'emoji': '⚡', 'preco': 4.00,  'cor': '#f59e0b'},   # R$4 + R$1 = R$5 no PIX: abaixo de R$5 o Asaas recusou e o PIX caiu na chave do bar (16/10/26)
    # ⏩ Pular a espera (20/10/26, Diogo: "pedir sem delay 2 reais"): pede a música AGORA, sem esperar os
    # GRATIS_INTERVALO_MIN da grátis; entra na fila NORMAL (na frente é o furar). R$ 2 no TOTAL e só em bar que cobra
    # pela Efí (_pular_espera_para): no Asaas o mínimo é R$ 5 e empataria com o furar. Preço fixo, como o furar:
    # ponte = PRECO_PULAR_EFI + R$ 1 do app; split = R$ 2 + a taxa do split (PUBSHOW_CONV_CENT=0 → R$ 2).
    # Não conta como a grátis: a próxima grátis segue contando da última GRÁTIS (quem pagou não perde a vez dela).
    'pular_espera':     {'nome': 'Pular a espera',         'emoji': '⏩', 'preco': 2.00,  'cor': '#14b8a6'},
    'vip':              {'nome': 'Furar fila REI',         'emoji': '🚀', 'preco': 10.00, 'cor': '#8b5cf6'},   # 🚀 23/11/26: era o "Tocar AGORA" oculto; toca logo depois da música atual, na frente de todo ⚡ (nunca 👑: é o do Rei da noite). Cobra o total fixo (PRECO_TOTAL_FIXO, R$ 8,90): este preço é só o catálogo
    'parabens':         {'nome': 'Parabéns! 🎂',           'emoji': '🎂', 'preco': 15.00, 'cor': '#ec4899'},
    'dedicatoria':      {'nome': 'Dedicatória ❤️',        'emoji': '💌', 'preco': 10.00, 'cor': '#ef4444'},
    'brinde':           {'nome': 'Brinde Geral! 🍻',       'emoji': '🍻', 'preco': 5.00,  'cor': '#22c55e'},
    'chegada':          {'nome': 'Chegamos! 🎉',           'emoji': '🎉', 'preco': 5.00,  'cor': '#f97316'},
    # Cantada (11/09/26): o cliente escreve a cantada e ela aparece na tela — o "esquenta" do pedido de namoro
    'cantada':          {'nome': 'Mandar uma cantada 😏',  'emoji': '😏', 'preco': 5.00,  'cor': '#f472b6', 'ok': True},   # 'ok': passa pelo gerente antes da TV
    # 📣 Salve pro pessoal (16/11/26, L2, Diogo; nasceu em 12/09/26 como recado de mesa pra mesa): recado pro bar TODO,
    # sem mesa e sem "pra quem"; sem gate
    'salve':            {'nome': 'Salve pro pessoal 📣',    'emoji': '📣', 'preco': 5.00,  'cor': '#0ea5e9'},
    # chave 'casamento' mantida por compatibilidade com o banco; rótulo agora é "Namoro"
    'casamento':        {'nome': 'Pedido de Namoro 💕',   'emoji': '💕', 'preco': 25.00, 'cor': '#a855f7', 'ok': True},
    # 🙋 15/11/26 (Diogo): "EI! Garçom!" no lugar do namoro. 3 assobios + "Eiiii, garçom!" na TV NA HORA, numa faixa por
    # cima do clipe (sem cobrir a fila; a música abaixa e volta), com a MESA (nome_cliente) grande. R$ 1,40 no TOTAL e
    # só em bar que cobra pela Efí (_garcom_para): o item é o total menos a taxa do PIX do bar (_preco_garcom).
    # A mesma mesa chama de novo só depois de GARCOM_INTERVALO_MIN (trote)
    # 16/11/26 (Diogo): R$ 1,40 no total (era R$ 2: o Garage achou caro), R$ 0,70 pro bar e R$ 0,70 pro app (GARCOM_BAR_CENT)
    'garcom':           {'nome': 'Ei, garçom! 🙋',         'emoji': '🙋', 'preco': 1.40,  'cor': '#f59e0b'},
    # Gorjeta pra EQUIPE (11/09/26): valor escolhido pelo cliente entre GORJETA_VALORES; 5 é só o mínimo exibido.
    # É dinheiro dos funcionários, não do caixa — contado à parte no painel (TIPOS_EQUIPE).
    'gorjeta':          {'nome': 'Gorjeta pra equipe 🙏', 'emoji': '🙏', 'preco': 5.00,  'cor': '#22c55e'},
    # 27/10/26 (D5): Donate para o bar = dinheiro DA CASA (fora de TIPOS_EQUIPE), valor de DONATE_VALORES, com os 20%
    'donate_bar':       {'nome': 'Donate para o bar',      'emoji': '🙏', 'preco': 5.00,  'cor': '#22c55e'},
    # 27/10/26 (D6): Donate para o sistema = 100% do app; nunca na TV, no painel, no caixa nem no repasse do bar
    'donate_sistema':   {'nome': 'Donate para o sistema',  'emoji': '💙', 'preco': 5.00,  'cor': '#3b82f6'},
}

# Taxa que o Asaas DESCONTA por cobrança PIX recebida (custo do gateway).
# Ajuste para o valor real do seu contrato Asaas via env PUBSHOW_TAXA_ASAAS.
PIX_TAXA_ASAAS = float(os.environ.get('PUBSHOW_TAXA_ASAAS', '1.00'))

# Taxa de conveniência cobrada do CLIENTE quando o pagamento é automático via
# Asaas. Por padrão = a taxa do Asaas, então o bar recebe o valor cheio do item
# (a taxa do gateway sai do bolso de quem pede). No PIX manual (chave do próprio
# bar) não há taxa. Ajustável via env PUBSHOW_TAXA_CONVENIENCIA.
PIX_TAXA_CONVENIENCIA = float(os.environ.get('PUBSHOW_TAXA_CONVENIENCIA', str(PIX_TAXA_ASAAS)))

# Comissão do PubShow sobre o jukebox (take-rate). Só entra em ação na Fase 2,
# quando há split entre o pub (recebe a maior parte) e o PubShow (sua comissão).
# Modelo: mensalidade reduzida + 15% do jukebox. Ajustável via env.
PIX_TAKE_RATE = float(os.environ.get('PUBSHOW_TAKE_RATE', '0.15'))

# Piso de preço por pedido quando há taxa de transação (Asaas): abaixo disso a
# taxa fixa come o valor. Protege a economia do bar. Ajustável via env.
PIX_PISO_PRECO = float(os.environ.get('PUBSHOW_PISO_PRECO', '4.00'))   # 16/10/26: R$4 + R$1 = R$5 (com R$3+1=R$4 o Asaas recusou e o PIX caiu na chave do bar)

# ── Efí: caminho único (17/10/26, proposta aprovada pelo Diogo) ──────────────────────────────────────────
# Regra POR BAR, automática, 1 env só (PUBSHOW_EFI_BARES: code do bar, separado por vírgula; '*' = todos;
# vazia/ausente = NENHUM):
#   1. bar fora da lista → Asaas (como sempre);
#   2. bar na lista com a conta Efí dele ACEITA pela Efí (pubshow_pay.conta_aceita) → SPLIT (pubshow_pay): a parte do
#      bar cai na hora na conta Efí dele;
#   3. bar na lista sem conta (ou com a conta ainda não aceita) → PONTE: cobra na conta Efí do PubShow e o dinheiro do
#      bar vai no repasse semanal (/pubshow/admin/repasses, coluna Efí). Conectou a conta → vira split sozinho.
# 1 conta Efí só pros 2 (pubshow_pay.cliente(): PUBSHOW_EFI_*, ou as EFI_* da RifaJá); o efi_pix.py fica intocado.
# Preço igual nos 2: furar a fila R$ 4 + R$ 1 = R$ 5 (27/10/26; era R$ 3 + 1), piso R$ 1, teto R$ 50 (a Efí não tem o
# mínimo de R$ 5 do Asaas).
# PUBSHOW_GATEWAY virou só o botão de emergência: =asaas desliga a Efí inteira (os bares da lista voltam pro Asaas).
# O "modo Efí" do bar (sem teste grátis, mensalidade saindo de 30% dos momentos, pausa de 60 dias, Meu dinheiro) é
# o do SPLIT (_efi_para). O bar da ponte segue o modelo de hoje da ponte: assinatura no Asaas + repasse semanal.
PRECO_FLASH_EFI    = 4.00   # 27/10/26 (D1): R$ 4 + R$ 1 = R$ 5 no total, como no Asaas
PIX_PISO_PRECO_EFI = 1.00   # a Efí não tem mínimo; o piso do preço customizado cai pra R$1 nos bares da Efí
PRECO_PULAR_EFI    = 1.00   # ⏩ Pular a espera na ponte: R$1 + R$1 de taxa = R$2 no PIX (20/10/26)
# 🙋 16/11/26 (Diogo: "Dividir 0,70 cada"): do R$ 1,40 do Ei, garçom!, R$ 0,70 é do bar e o resto do app (divisao_do_tipo).
# O preço do item sai na hora, por bar (_preco_garcom): o total menos a taxa que o cliente paga a mais no PIX
GARCOM_BAR_CENT    = 70
_GARCOM_AVISADO    = set()   # os valores que já deram o aviso "fora do bar" neste processo (1 vez cada)


def _efi_bares():
    return {c.strip().upper() for c in (os.environ.get('PUBSHOW_EFI_BARES') or '').split(',') if c.strip()}


def _gateway_ativo(b):
    """True quando o PIX do bar sai por gateway (Asaas, ponte Efí ou split): o cliente paga item + taxa e confirma sozinho."""
    return bool(os.environ.get('ASAAS_API_KEY')) or bool(_rota_efi(b))


def _piso_do_bar(b):
    """Piso do preço de um momento: R$ 1 na Efí, ponte ou split (sem o mínimo do Asaas); senão PIX_PISO_PRECO (R$ 4 +
    R$ 1 do app = R$ 5, o mínimo do Asaas). O painel mostra o MESMO piso que a cobrança usa (junção 17/10/26)."""
    return PIX_PISO_PRECO_EFI if _rota_efi(b) else PIX_PISO_PRECO


def _taxa_pix_bar(b, tipo='flash'):
    """O R$ 1 do app que o CLIENTE paga a mais no PIX deste bar (junção 17/10/26): split = a do pubshow_pay
    (PUBSHOW_CONV_CENT; a produção usa 0 = o cliente paga só o item); Asaas ou ponte Efí = PIX_TAXA_CONVENIENCIA;
    PIX manual / sem gateway = 0. Caminho único (21/10/26): o mesmo desenho do master; só a ROTA mudou.
    💰 29/11/26: no bar COM plano não existe o R$ 1 por cima: o cliente paga o preço da tabela (o total) e o plano divide
    (sem isso a música de R$ 1 do FREE daria item R$ 0 na ponte). O bar sem plano segue igual."""
    if _nivel_do_bar(b):
        return 0.0
    if _efi_para(b):
        return pubshow_pay.conv_cent_para(tipo) / 100
    return PIX_TAXA_CONVENIENCIA if _gateway_ativo(b) else 0.0


# ── 27/10/26 (Diogo: "mude o +1 para 20% do app"): o app fica com APP_PCT% do TOTAL que o cliente paga, no mínimo
# APP_MIN; o bar fica com o resto exato. Env lida a cada chamada (chave de emergência sem deploy, D7).
TIPOS_DONATE = ('donate_bar', 'donate_sistema')
DONATE_VALORES = {'donate_bar': (5.0, 10.0, 20.0, 50.0), 'donate_sistema': (5.0, 10.0, 20.0)}   # TOTAL no PIX (D5/D6)
for _k_don in TIPOS_DONATE:   # conserto 27/10/26: o "R$ 5+" do card e do canto da TV = o menor valor da tupla
    TIPOS_PEDIDO[_k_don]['preco'] = DONATE_VALORES[_k_don][0]


def _donate_faixa_txt(k='donate_bar'):
    """'R$ 5 a 50' (painel, llms.txt), da MESMA tupla que o servidor cobra."""
    v = DONATE_VALORES[k]
    return f'R$ {v[0]:g} a {v[-1]:g}'


def _regra_app_env():
    """(pct, min) como Decimal. PUBSHOW_APP_PCT 0–100 (padrão 20) e PUBSHOW_APP_MIN 0–1 (padrão 1.00; conserto
    27/10/26: a chave só BAIXA o mínimo, com 2 ou 5 o pular de R$ 2 virava "R$ 0 pro bar"); env quebrada ou fora da
    faixa = o padrão (nunca derruba cobrança)."""
    def _env(nome, padrao, teto):
        try:
            v = Decimal(str(os.environ.get(nome, '') or padrao).replace(',', '.').strip())
            return v if (v.is_finite() and 0 <= v <= teto) else Decimal(padrao)
        except Exception:
            return Decimal(padrao)
    return _env('PUBSHOW_APP_PCT', '20', 100), _env('PUBSHOW_APP_MIN', '1.00', 1)


# 💎 23/11/26 (planos, Diogo: "precisamos das 3 versões do pubshow funcionando essa semana"): o NÍVEL do bar
# (pubshow_businesses.nivel; a coluna 'plano' o boot zera pra 'bar') decide quanto de cada total fica com o app e a
# mensalidade. NULL = a regra de antes, igualzinha (_regra_app_env). A chave de emergência (PUBSHOW_APP_PCT=0 e
# PUBSHOW_APP_MIN=0) fica ACIMA do plano, em todo bar. Marcar o nível nunca mexe no plano_cent nem na assinatura.
# mensal_cent None = o plano_cent do bar (R$ 79,90 hoje); o VIP de bar NOVO é R$ 149 (o Garage é VIP pagando R$ 79,90).
# 💰 29/11/26 (Diogo, itens 5 e 7): REGRA ÚNICA por plano, em TODO pedido pago (música, ⚡, 🚀, momentos, 🎤 karaokê,
# 🙋 garçom, o que sobrou de donate/gorjeta): o app fica com app_pct% do TOTAL e o bar com o resto, sem mínimo e sem
# exceção por tipo (acabou o "metade/metade" do ⏩, do 🎤 e do 🙋 e o "fora do plano" do donate). O nome ao público vem
# daqui (nome): FREE (chave 'zero' no banco), Inicial ('basico') e Premium ('vip'). Era Zero 80 / Básico 35 / VIP 20.
# O bar SEM plano (NULL) segue a regra de antes, igualzinha (env + mínimo R$ 1 + as exceções por tipo).
NIVEIS = {
    'zero':   {'nome': 'FREE',    'emoji': '⚪', 'app_pct': 80, 'mensal_cent': 0},
    'basico': {'nome': 'Inicial', 'emoji': '🍺', 'app_pct': 40, 'mensal_cent': None},
    'vip':    {'nome': 'Premium', 'emoji': '⭐', 'app_pct': 25, 'mensal_cent': 14900},
}
NIVEIS_ORDEM = ('zero', 'basico', 'vip')
# Só no bar SEM plano (a regra de antes): o 🙋 (GARCOM_BAR_CENT), o karaokê (as constantes do _K) e a gorjeta/donate na env
TIPOS_METADE = ('pular_espera',)
TIPOS_FORA_DO_PLANO = TIPOS_EQUIPE + ('donate_bar',)


def _nivel_do_bar(b):
    """'zero' | 'basico' | 'vip' | None (a regra de antes). Aceita dict ou sqlite3.Row; sem a coluna = None."""
    if b is None:
        return None
    try:
        v = b['nivel']
    except (KeyError, IndexError, TypeError):
        return None
    v = str(v or '').strip().lower()
    return v if v in NIVEIS else None


def _nivel_info(b):
    n = _nivel_do_bar(b)
    return dict(NIVEIS[n], chave=n) if n else None


def _nivel_por_id(conn, business_id):
    """O nível gravado no banco (os caminhos da assinatura só têm o id). Erro/sem coluna = None (a regra de antes)."""
    try:
        r = conn.execute('SELECT nivel FROM pubshow_businesses WHERE id=?', (int(business_id),)).fetchone()
        return _nivel_do_bar({'nivel': r[0]}) if r else None
    except Exception:
        return None


def _emergencia_app():
    """PUBSHOW_APP_PCT=0 e PUBSHOW_APP_MIN=0: o app não fica com nada, em todo bar e em todo plano."""
    pct, minimo = _regra_app_env()
    return pct == 0 and minimo == 0


def _regra_app(b=None):
    """(pct, min) DESTE bar: com nível, o % do plano e o mínimo da env; sem nível (ou sem bar), a env de sempre.
    Emergência = (0, 0) em todo plano."""
    pct, minimo = _regra_app_env()
    if pct == 0 and minimo == 0:
        return pct, minimo
    n = _nivel_do_bar(b)
    if n:
        return Decimal(NIVEIS[n]['app_pct']), Decimal(0)   # 💰 29/11/26: o % puro do plano, sem o mínimo de R$ 1
    return pct, minimo


def nivel_txt(b):
    """O rótulo do plano no repasse e no admin: 'Plano Zero · app 80%' ou, sem nível, 'regra antiga · app 20% (no mínimo
    R$ 1)'."""
    n = _nivel_do_bar(b)
    if _emergencia_app():
        return (f"Plano {NIVEIS[n]['nome']} · " if n else 'regra antiga · ') + 'app 0% (chave de emergência)'
    if n:   # 24/11/26 (acabamento): o % do MESMO lugar que cobra (_regra_app), nunca da tabela
        _p = f'{float(_regra_app(b)[0]):g}'.replace('.', ',')
        return f"Plano {NIVEIS[n]['nome']} · app {_p}%"
    return 'regra antiga · app ' + app_regra_txt()


def nivel_curto(b):
    """'⚪ FREE' | '🍺 Inicial' | '⭐ Premium' | 'regra antiga' (a lista do saas-admin)."""
    n = _nivel_do_bar(b)
    return f"{NIVEIS[n]['emoji']} {NIVEIS[n]['nome']}" if n else 'regra antiga'


def planos_regra_txt():
    """O site: '80% no FREE, 40% no Inicial e 25% no Premium'; '' na emergência (o app não fica com nada)."""
    if _emergencia_app():
        return ''
    _pct, minimo = _regra_app_env()
    p = (', '.join(f"{NIVEIS[k]['app_pct']}% no {NIVEIS[k]['nome']}" for k in NIVEIS_ORDEM[:-1])
         + f" e {NIVEIS[NIVEIS_ORDEM[-1]]['app_pct']}% no {NIVEIS[NIVEIS_ORDEM[-1]]['nome']}")
    return p   # 💰 29/11/26: no plano não tem mínimo (o % puro; _regra_app)


def planos_site():
    """Os 3 planos da landing, do llms.txt e da home, com os números do código (o Básico = o preço de hoje)."""
    out = []
    for k in NIVEIS_ORDEM:
        n = NIVEIS[k]
        c = PLANO['preco_cent'] if n['mensal_cent'] is None else int(n['mensal_cent'])
        out.append({'chave': k, 'nome': n['nome'], 'emoji': n['emoji'], 'app_pct': n['app_pct'],
                    'bar_pct': 100 - n['app_pct'], 'mensal_cent': c,
                    'mensal_txt': 'sem mensalidade' if c <= 0 else _reais_curto(c / 100) + '/mês'})
    return out


@pubshow_bp.app_template_global('pubshow_planos_regra')
def _pubshow_planos_regra_global():
    """O llms.txt (rota do app.py) lê a MESMA regra dos 3 planos da landing."""
    return planos_regra_txt()


@pubshow_bp.app_template_global('pubshow_planos_site')
def _pubshow_planos_site_global():
    return planos_site()


def planos_no_site():
    """O site (landing, FAQ, llms.txt e home) mostra os 3 planos só com o PIX automático ligado e o app ficando com parte.
    Sem gateway ou com a chave de emergência não existe "% do app": fica o plano único de antes (a regra de 27/10). O site
    do modelo novo (PUBSHOW_SITE_MODELO_NOVO=1) segue com o plano único dele, igual à landing."""
    return bool(not _site_modelo_novo() and site_precos()['gw'] and planos_regra_txt())


@pubshow_bp.app_template_global('pubshow_planos_no_site')
def _pubshow_planos_no_site_global():
    return planos_no_site()


def _nivel_cadastro():
    """💰 30/11/26 (pente fino, decisões do Diogo de 29/11: "o pagamento sempre será pelo Efí" e "o plano é escolha
    do dono"): o bar novo do site nasce SEM plano (NULL), na Efí ou fora dela. Fora da Efí ele nascia no Inicial, e plano
    no Asaas é o que o admin já recusa. O plano entra pelo admin (definir_nivel) até o site ter a escolha (próxima leva).
    Antes: 💎 23/11/26 (conserto da revisão): o bar que se cadastra pelo site nasce no plano que o site vendeu. Com os 3 planos
    no site (planos_no_site) = o Básico (app 35%, mensalidade = o plano_cent do dia, 7 dias grátis). Sem eles (sem PIX
    automático, chave de emergência, site do modelo novo) ou com todo bar novo nascendo na Efí (PUBSHOW_EFI_BARES='*': a
    mensalidade sai dos momentos) = NULL, a regra única que o site mostrou. Os bares de antes continuam NULL. Erro = NULL
    (nunca trava o cadastro)."""
    try:
        return None   # 💰 30/11/26 (pente fino): plano só com Efí; a escolha do plano no cadastro é da próxima leva
    except Exception as ex:
        log.warning('[PUBSHOW] 💎 plano do cadastro: %s', ex)
        return None


def calc_val_basico(momentos):
    """💎 23/11/26 (conserto da revisão): o valor padrão da calculadora "Faça a conta" quando o site mostra os 3 planos = a
    média do que FICA pro bar no Básico (o plano do botão Assinar e da mensalidade da conta) nos momentos que o site
    mostra (sem o 🙋, que tem divisão fixa), em reais inteiros, arredondado pra baixo: um número que o Básico entrega de
    verdade (hoje 4: os momentos deixam de R$ 3,25 a R$ 5,78 pro bar). None = sem momentos (fica o 7 de antes)."""
    try:
        vs = [divisao_do_tipo(m['tipo'], m['valor'], {'nivel': 'basico'})[0] for m in momentos if m['tipo'] != 'garcom']
        return max(1, int(sum(vs) / len(vs))) if vs else None
    except Exception as ex:
        log.warning('[PUBSHOW] 💎 calculadora do site: %s', ex)
        return None


def _planos_custa_txt(preco):
    """O FAQ 'Quanto custa pro bar?' (tela e JSON-LD): começa pelo Básico (o preço de sempre, o do botão Assinar). O %
    do app só fora da chave de emergência (com ela o app não fica com nada)."""
    p = {x['chave']: x for x in planos_site()}
    pct = (lambda k: '' if _emergencia_app() else f", o app fica com {p[k]['app_pct']}% de cada momento")
    # 💰 29/11/26: os nomes ao público (FREE, Inicial, Premium) vêm do NIVEIS, como os %
    nz, nb, nv = (p[k]['nome'] for k in ('zero', 'basico', 'vip'))
    return (f"{preco} por mês no {nb}{pct('basico')}. {nv}: {_reais_curto(p['vip']['mensal_cent'] / 100)} por mês"
            f"{pct('vip')}. {nz}: sem mensalidade{pct('zero')}. "   # 🎵 07/12/26 (leva32, Diogo 01/12): música grátis nos 3 planos
            f'Tudo incluso nos 3. No {nb} e no {nv}, 7 dias grátis, sem cartão.')


def divisao_app(total, b=None):
    """total (reais) → (bar, app) em reais. App = pct% do total, meio centavo pra cima, no mínimo APP_MIN e no
    máximo o total − R$ 1; o bar fica com o resto EXATO (bar + app == total, em centavos). Conserto 27/10/26: o
    bar nunca fica com menos de R$ 1 (split com PUBSHOW_CONV_CENT=0 e momento de R$ 1: item_cent 0 derrubava a
    cobrança e o cliente via "Pagamento indisponível"); só total abaixo de R$ 2 sente isso."""
    pct, minimo = _regra_app(b)   # 💎 23/11/26: o % do plano do bar (sem bar/sem nível = a env)
    t = max(0, int(round(float(total or 0) * 100)))
    app = int((Decimal(t) * pct / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    if _nivel_do_bar(b):
        # 💰 29/11/26: no plano, o % puro (a música de R$ 1 do FREE = R$ 0,80 + R$ 0,20). O bar fica com pelo menos 1
        # centavo (o split da Efí não aceita a parte do bar zerada)
        app = min(app, max(0, t - 1))
    else:
        app = min(max(app, int(minimo * 100)), max(0, t - 100))
    return (t - app) / 100, app / 100


def app_regra_txt(b=None):
    """'20% (no mínimo R$ 1)' — a regra em palavras, a MESMA do divisao_app. 💎 23/11/26: com o bar, a do plano dele."""
    pct, minimo = _regra_app(b)
    if pct == 0 and minimo > 0:
        return _reais_curto(float(minimo))   # conserto 27/10/26: PCT=0 + MIN=1 = "R$ 1", não "0% (no mínimo R$ 1)"
    p = f'{float(pct):g}'.replace('.', ',') + '%'
    return f'{p} (no mínimo {_reais_curto(float(minimo))})' if minimo > 0 else p


def divisao_do_tipo(tipo, total, b=None):
    """(bar, app) em reais do TOTAL de um tipo. 🙋 16/11/26 (Diogo: "Dividir 0,70 cada"): o Ei, garçom! tem divisão
    FIXA, GARCOM_BAR_CENT pro bar e o resto pro app (a regra geral daria R$ 1 pro bar e R$ 0,40 pro app). A chave de
    emergência (PUBSHOW_APP_PCT=0 e PUBSHOW_APP_MIN=0: o app não fica com nada) vale pra ele também. Todo o resto:
    divisao_app. bar + app == total, em centavos."""
    # 💎 23/11/26 (planos): b = o bar (o % do plano dele). A emergência vale pra todo tipo e todo plano. 💰 29/11/26: no bar
    # com plano, regra única (o % do plano em todo tipo); o que vem depois só vale pro bar SEM plano (NULL, a regra de antes)
    t = max(0, int(round(float(total or 0) * 100)))
    if _emergencia_app():
        return t / 100, 0.0
    if _nivel_do_bar(b):
        return divisao_app(total, b)   # 💰 29/11/26: regra única do plano, todo tipo (🙋, ⏩, 🎤, donate e gorjeta também)
    if tipo == 'garcom':
        bar = min(GARCOM_BAR_CENT, t)
        return bar / 100, (t - bar) / 100
    if tipo in TIPOS_METADE and _nivel_do_bar(b):
        # ⏩ R$ 2 = R$ 1 + R$ 1 (centavo ímpar fica com o bar). Só em bar COM plano: o bar sem plano (NULL, o Garage) segue
        # a regra de antes, igualzinha (divisao_app: app no mínimo R$ 1, bar no mínimo R$ 1), com qualquer env
        app = t // 2
        return (t - app) / 100, app / 100
    if tipo in TIPOS_FORA_DO_PLANO:
        return divisao_app(total)
    return divisao_app(total, b)


def garcom_app_txt(b=None):
    """'R$ 0,70': a parte do app no 🙋, pra frase da regra no painel ("no 🙋, R$ 0,70"); '' quando o app não leva nada."""
    app = divisao_do_tipo('garcom', TIPOS_PEDIDO['garcom']['preco'], b)[1]
    return _reais_curto(app) if app > 0 else ''


def divisao_txt(total, tipo=None, b=None):
    """A linha pequena embaixo do preço (D4): 'R$ 4,80 pro bar · 20% do app'; quando vale o mínimo,
    'R$ 4 pro bar · R$ 1 do app'; sem parte do app, '100% pro bar'. 🙋: 'R$ 0,70 pro bar · R$ 0,70 do app'."""
    bar, app = divisao_do_tipo(tipo, total, b)   # 💎 23/11/26: o plano do bar
    if app <= 0:
        return '100% pro bar'
    _nv = _nivel_do_bar(b)
    if tipo == 'garcom' and not _nv:
        return f'{_reais_curto(bar)} pro bar · {_reais_curto(app)} do app'
    pct, minimo = _regra_app(b if (_nv or tipo not in TIPOS_FORA_DO_PLANO) else None)   # 💰 29/11/26: plano = todo tipo
    # 💎 23/11/26 (conserto da revisão): o % só quando ele é o que se cobra. Quando vale o mínimo do app OU o teto (o bar
    # fica com no mínimo R$ 1) cortou a parte do app (Zero, R$ 4: o app fica com R$ 3 = 75%, não 80%), diz em reais
    _a, _t = int(round(app * 100)), max(0, int(round(float(total or 0) * 100)))
    _a_pct = int((Decimal(_t) * pct / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    app_txt = (_reais_curto(app) if (_a <= int(minimo * 100) or _a != _a_pct)
               else f'{float(pct):g}'.replace('.', ',') + '%')
    return f'{_reais_curto(bar)} pro bar · {app_txt} do app'


def _total_cliente(b, tipo, preco):
    """O TOTAL do PIX: o donate é o valor escolhido (D5/D6); o resto é preço + o somador de hoje (D2: o cliente paga
    o mesmo de antes)."""
    return round(float(preco), 2) if tipo in TIPOS_DONATE else round(float(preco) + _taxa_pix_bar(b, tipo), 2)


def _div_ao_cliente(b):
    """💎 24/11/26 (revisão final; Diogo, 24/11: "Esconde também"): o celular NÃO mostra ao cliente quanto fica pro bar
    e quanto pro app (a linha D4 de 27/10/26, "R$ X pro bar · R$ Y do app") em plano nenhum: Zero, Básico, VIP e o bar sem
    plano (o Garage). O cliente vê só o TOTAL (nota do formulário, nota dos donates e da gorjeta, tela do PIX). O dono
    segue vendo a divisão no painel (divisao_txt) e no repasse, e o admin também: nada disso passa por aqui. Chave única:
    voltar a mostrar em algum plano = mudar este retorno."""
    return False


def _div_do_tipo(b, tipo, preco):
    """Texto da divisão de um card/valor; '' sem gateway (PIX manual: 100% do bar, não fala de app) e quando o cliente
    não vê a divisão (_div_ao_cliente; 24/11/26: em todo plano)."""
    if not _gateway_ativo(b) or float(preco or 0) <= 0 or not _div_ao_cliente(b):
        return ''
    if tipo == 'donate_sistema':
        return '100% pro sistema'
    return divisao_txt(_total_cliente(b, tipo, preco), tipo, b)   # 💎 23/11/26: a regra do plano DESTE bar


def _donate_sistema_para(b):
    """D6: só com gateway do PubShow (Asaas ou ponte Efí). Fora do split (o PIX cai na conta do bar) e do PIX manual
    (chave do bar). Desliga em todo bar com PUBSHOW_DONATE_SISTEMA=0.
    09/11/26 (Diogo: "pode remover, não precisa mais"): saiu da oferta em todo bar. O padrão agora é DESLIGADO; só
    PUBSHOW_DONATE_SISTEMA=1 religa. O Donate já pago ou com PIX aberto continua valendo (a confirmação não passa aqui)."""
    _v = os.environ.get('PUBSHOW_DONATE_SISTEMA', '0').strip().lower()
    _desl = _v in ('false', 'off', 'no', 'nao', 'não') or (_v.isdigit() and int(_v) == 0)   # conserto 27/10/26
    return not _desl and _gateway_ativo(b) and not _efi_para(b)


def _preco_garcom(b):
    """🙋 16/11/26: o preço do ITEM do Ei, garçom! neste bar = o total fixo (TIPOS_PEDIDO['garcom']['preco'], R$ 1,40)
    menos a taxa que o cliente paga a mais no PIX do bar (_taxa_pix_bar: ponte = PIX_TAXA_CONVENIENCIA; split = a do
    pubshow_pay). Preço + taxa = R$ 1,40 nos 2 caminhos, com qualquer env. Taxa igual ou maior que o total = None: o
    🙋 some do bar (_garcom_para). Nunca vira pedido grátis (sem PIX ele escaparia das travas de 5 min, 2 min e 12 por
    hora, que contam o pago)."""
    try:
        taxa = float(_taxa_pix_bar(b, 'garcom'))
        p = round(float(TIPOS_PEDIDO['garcom']['preco']) - taxa, 2)
    except Exception:
        return None
    if p < 0.01:
        if taxa not in _GARCOM_AVISADO:   # 1 aviso por processo e por valor (a TV pergunta a cada 2,5 s)
            _GARCOM_AVISADO.add(taxa)
            log.warning('[PUBSHOW] 🙋 fora do bar: o que o cliente paga a mais no PIX (R$ %.2f) não cabe no total de R$ %.2f',
                        taxa, TIPOS_PEDIDO['garcom']['preco'])
        return None
    return p


# 💲 23/11/26 (Diogo: "Sim, testa 2 semanas"): o TOTAL que o cliente paga no PIX destes momentos é fixo, como o 🙋
# (_preco_garcom) e o preço de lançamento (PROMO_FDS_TOTAL): o item = o total menos a taxa do PIX do bar
# (_preco_total_fixo). Vale na ponte Efí (o Garage), no split, no Asaas e no PIX manual, com qualquer env de taxa, e passa
# por cima do preço salvo do bar (precos_custom). O TIPOS_PEDIDO fica como catálogo (os preços de antes). ⚡ furar comum
# (R$ 5), namoro, 🙋, gorjeta e donates não mudam. O 👑 vip (oculto; vira o 🚀 Super fura fila) já nasce a R$ 8,90
# 💰 29/11/26 (Diogo, item 7): a tabela nova, o TOTAL que o cliente paga. O ⚡ furar comum entrou na tabela (5,90): o
# painel grava todo campo de preço, então o salvo de antes (R$ 4 + R$ 1 = R$ 5) prenderia o bar no preço velho. O 🎤
# karaokê (4,90) mora no pubshow_karaoke (PIX_TOTAL_CENT)
# 💰 29/11/26 ~21h (Diogo): "O fura fila precisa ser 4,90, não 5,90". O ⚡ comum = R$ 4,90 no total (o 🚀 segue 9,90)
PRECO_TOTAL_FIXO = {'parabens': 9.90, 'vip': 9.90, 'dedicatoria': 8.90, 'brinde': 7.90, 'cantada': 6.90, 'salve': 6.90,
                    'flash': 4.90}
# 🎵 07/12/26 (leva32, Diogo 01/12): a MUSICA_FREE_TOTAL (R$ 1 da música no FREE) saiu: pedir música é grátis nos 3 planos


def _preco_total_fixo(b, k):
    """💲 23/11/26: o preço do ITEM k neste bar = o total fixo (PRECO_TOTAL_FIXO) menos o que o cliente paga a mais no PIX
    do bar (_taxa_pix_bar: ponte e Asaas = PIX_TAXA_CONVENIENCIA; split = a do pubshow_pay; PIX manual = 0). Item + taxa
    = o total em toda rota. None = k sem total fixo, ou a taxa não cabe no total (env absurda): vale a tabela, como antes.
    A taxa de k é a mesma do ⚡ que o celular, a TV e o painel somam (só a gorjeta tem taxa própria no split)."""
    if k not in PRECO_TOTAL_FIXO:
        return None
    try:
        p = round(float(PRECO_TOTAL_FIXO[k]) - float(_taxa_pix_bar(b, k)), 2)
    except Exception:
        return None
    return p if p >= 0.01 else None


def _preco_fixo_do_painel(b):
    """💲 23/11/26: {tipo: item} dos momentos de total fixo deste bar, pra tela do painel (selo rosa = item + a taxa = o
    total do PIX). O painel monta o preço por um caminho próprio (precos_parsed): sem isto o salvo venceria na tela."""
    try:
        return {k: v['preco'] for k, v in _precos_do_bar(b)[0].items() if v.get('total_fixo')}
    except Exception as ex:
        log.warning('[PUBSHOW] total fixo no painel: %s', ex)
        return {}


def _karaoke_cent(row):
    """🎤 23/11/26 (preço novo): o que ESTA linha paga do karaokê cobrou, em centavos (valor_cobrado). Quem pagou R$ 3 antes
    do preço novo recebe de volta R$ 3 (e o bar fica com a metade dele). Sem o valor na linha: o preço de agora."""
    try:
        c = int(round(float(row['valor_cobrado'] or 0) * 100))
    except Exception:
        c = 0
    return c if c > 0 else _K.PIX_TOTAL_CENT


def _karaoke_txt_cent(cent):
    """390 → 'R$ 3,90'; 300 → 'R$ 3' (o jeito do _K.PRECO_TXT)."""
    cent = int(cent)
    return f'R$ {cent // 100}' if cent % 100 == 0 else f'R$ {cent // 100},{cent % 100:02d}'


def _karaoke_com_valor(txt, cent):
    """🎤 23/11/26: a promessa da devolução com o valor da LINHA (os textos do _K trazem o preço de agora)."""
    return (txt or '').replace(_K.PRECO_TXT, _karaoke_txt_cent(cent))


def _karaoke_partes_cent(b, cent):
    """💰 29/11/26: (bar, app) em centavos de uma vez paga de `cent` centavos. Bar com plano = a regra única do plano
    (divisao_do_tipo); bar sem plano = a proporção de sempre das constantes do _K (metade), meio centavo pra cima pro bar
    (o mesmo ROUND do SQL da TV)."""
    cent = int(cent)
    if _nivel_do_bar(b):
        bar, app = divisao_do_tipo('karaoke', cent / 100, b)
        bc = int(round(bar * 100))
        return bc, cent - bc
    bc = int((Decimal(cent) * _K.PIX_BAR_CENT / _K.PIX_TOTAL_CENT).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return bc, cent - bc


def _karaoke_bar_txt(cent, b=None):
    """🎤 23/11/26: a parte do bar de uma vez paga de `cent` centavos: 490 → 'R$ 2,45' sem plano; 💰 29/11/26: no plano,
    o % do plano DESTE bar (b)."""
    return _karaoke_txt_cent(_karaoke_partes_cent(b, cent)[0])


def _karaoke_cent_tela(pix_pendente):
    """🎤 23/11/26: a tela do PIX reaberto do karaokê mostra o que ESTE QR cobra (o valor da linha), não o preço de agora."""
    try:
        if pix_pendente and 'kara_vid' in pix_pendente and float(pix_pendente.get('valor') or 0) > 0:
            return int(round(float(pix_pendente['valor']) * 100))
    except Exception:
        pass
    return _K.PIX_TOTAL_CENT


def _karaoke_txt_tela(cent):
    """Os textos da tela do karaokê (_K.TXT_TELA) com o "sair da fila" no valor da linha (o resto é do pedido novo)."""
    if cent == _K.PIX_TOTAL_CENT:
        return _K.TXT_TELA
    return dict(_K.TXT_TELA, sair_talvez=_karaoke_com_valor(_K.MSG_SAIR_TALVEZ, cent),
                sair_pago=_karaoke_com_valor(_K.MSG_SAIR_PAGO, cent))


def _garcom_para(b):
    """🙋 Ei, garçom! (15/11/26) existe neste bar? Só se ele cobra pela Efí (ponte ou split): no Asaas o mínimo do PIX
    é R$ 5 e o garçom custa R$ 1,40. 16/11/26: e só se o preço fecha (_preco_garcom)."""
    try:
        return bool(_ponte_efi_para(b) or _efi_para(b)) and _preco_garcom(b) is not None
    except Exception:
        return False


def _pular_espera_para(b):
    """⏩ Pular a espera (20/10/26) existe neste bar? Só se ele cobra pela Efí (ponte ou split) e a regra da grátis
    (1 a cada GRATIS_INTERVALO_MIN) está ligada. No Asaas não: o mínimo de R$ 5 empataria com o furar a fila."""
    try:
        # 🎵 07/12/26 (leva32, Diogo 01/12): o FREE não tem mais ⏩ próprio (era a música de R$ 1)
        return GRATIS_INTERVALO_MIN > 0 and bool(_ponte_efi_para(b) or _efi_para(b))
    except Exception:
        return False


def _musica_paga(b):
    """🎵 07/12/26 (leva32, Diogo 01/12: "vamos manter grátis"): pedir música é grátis em TODO plano, FREE incluso.
    Regra fixa: o dono do bar não liga música paga. Fica a função (False sempre) porque celular, TV, painel e
    boas-vindas leem dela; os momentos pagos e a divisão do plano (_regra_app) não passam por aqui."""
    return False


def _musica_preco_txt(b):
    """'R$ 2': o total da música paga deste bar (o MESMO número do botão do celular: item + o somador do PIX)."""
    try:
        v = _precos_do_bar(b)[0]['pular_espera']['preco'] + _taxa_pix_bar(b, 'flash')
    except Exception:
        v = TIPOS_PEDIDO['pular_espera']['preco']
    return _reais_curto(v)


def _tv_musica_txt(b):
    """O que a TV escreve no lugar do 'GRÁTIS' da música: 'R$ 2' no Zero; 'GRÁTIS' nos outros (o HTML de sempre)."""
    return _musica_preco_txt(b) if _musica_paga(b) else 'GRÁTIS'


def plano_frase_txt(b):
    """💎 23/11/26 (conserto da revisão): a frase do plano no painel (#plano-zero, #plano-regra) e nas boas-vindas do Zero,
    lida da MESMA regra que cobra (_regra_app / divisao_do_tipo), nunca do % fixo da tabela. Na chave de emergência o app
    não fica com nada: '100% pro bar' (o karaokê segue as constantes dele, metade/metade). O teto do divisao_app (o bar
    fica com no mínimo R$ 1) dito com todas as letras. '' sem plano (o bar NULL não tem esta frase)."""
    n = _nivel_do_bar(b)
    if not n:
        return ''
    mus = _musica_paga(b)
    itens = 'momentos, furar a fila, karaokê, 🙋 garçom' + (' e a música' if mus else '')
    if _emergencia_app():
        return f'Hoje o app não fica com nada: tudo é 100% pro bar ({itens}).'
    # 💰 29/11/26: regra única do plano, sem mínimo e sem exceção por tipo (o % do MESMO lugar que cobra)
    pct, _minimo = _regra_app(b)
    p, q = (f'{float(x):g}'.replace('.', ',') for x in (pct, 100 - pct))
    return f'De cada pedido pago, o app fica com {p}% e o bar com {q}%. Vale pra tudo: {itens}.'

# Tetos anti-flood (15/10/26). SEM trava por IP (decisão 11/09/26: no Wi-Fi do bar todo mundo tem o
# mesmo IP) — por bar e por client_id do celular. "Aberto" = aguardando_pix recente.
# 16/10/26 (críticos C3/C5): teto do bar 15 → 50 numa janela de 15 min (1 pessoa com 15 QR abandonados
# travava o caixa da noite); o do celular segue 2 em 30 min. Env torta não derruba mais o blueprint.
def _env_int(nome, padrao):
    try:
        return int(os.environ.get(nome, str(padrao)))
    except (TypeError, ValueError):
        return padrao


MAX_PIX_ABERTOS_BAR     = _env_int('PUBSHOW_MAX_PIX_ABERTOS', 50)
MAX_PIX_ABERTOS_CLIENTE = 2
MAX_FILA                = _env_int('PUBSHOW_MAX_FILA', 25)
# Pendente de outra noite não trava a fila de hoje (16/10/26, C5): os tetos só olham as últimas 12 h
_JANELA_FILA = "datetime('now','-12 hours')"


_MESES_PT = ('janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto',
             'setembro', 'outubro', 'novembro', 'dezembro')


def _hoje_brt():
    return (datetime.utcnow() - timedelta(hours=3)).date()


def somar_pagos(conn, bid=None, de=None, ate=None, conta='casa', por=None):
    """A ÚNICA soma de dinheiro do PubShow (15/10/26) — painel, fila-json, relatório, Rede, admin
    e saas-admin usam esta. Só conta pedido com pago_em (gravado só pela confirmação do pagamento)
    e status na lista positiva STATUS_PAGOS.
    bid: um bar (None = todos). de/ate: datas de Brasília (date ou 'AAAA-MM-DD'), inclusivas, pelo
    dia do pagamento. conta: 'casa' (sem gorjeta), 'gorjeta' (só equipe) ou 'tudo'.
    Devolve {'total': float, 'n': int}; com por='dia'|'tipo'|'bar' → {chave: {'total', 'n'}}."""
    ph = ','.join('?' * len(STATUS_PAGOS))
    where = ['pago_em IS NOT NULL', f'status IN ({ph})',
             # crítico dinheiro M4 (17/10/26): conferido no gateway e NÃO pago (PENDING, sumiu, devolvido) sai das somas
             "(pix_conferido IS NULL OR pix_conferido IN ('HISTORICO','ADMIN','RECEIVED','CONFIRMED','EFI:CONCLUIDA') "
             "OR pix_conferido LIKE 'ERRO%')"]
    params = list(STATUS_PAGOS)
    if bid is not None:
        where.append('business_id=?'); params.append(bid)
    eq = ','.join('?' * len(TIPOS_EQUIPE))
    if conta == 'casa':
        where.append(f'tipo NOT IN ({eq})'); params.extend(TIPOS_EQUIPE)
    elif conta == 'gorjeta':
        where.append(f'tipo IN ({eq})'); params.extend(TIPOS_EQUIPE)
    if de is not None:
        where.append("date(pago_em,'-3 hours') >= ?"); params.append(str(de))
    if ate is not None:
        where.append("date(pago_em,'-3 hours') <= ?"); params.append(str(ate))
    chave = {'dia': "date(pago_em,'-3 hours')", 'tipo': 'tipo', 'bar': 'business_id'}.get(por)
    if _K.pix_bares():
        # 🎤 03/11/26 (V2a): o PIX do karaokê só é do bar (a parte dele, valor>0) quando a TV começa. Antes disso a linha tem
        # valor=0 e não é "pedido pago" pra contagem; e na conta por tipo sai como karaokê, nunca como música grátis
        where.append('NOT (COALESCE(karaoke_pago,0)=1 AND COALESCE(valor,0)=0)')
        if por == 'tipo':
            chave = "CASE WHEN COALESCE(karaoke_pago,0)=1 THEN 'karaoke' ELSE tipo END"
    sql_w = ' AND '.join(where)
    if chave:
        rows = conn.execute(
            f'SELECT {chave} AS k, COALESCE(SUM(valor),0) AS tot, COUNT(*) AS n FROM pubshow_pedidos '
            f'WHERE {sql_w} GROUP BY k', params).fetchall()
        return {r[0]: {'total': round(float(r[1]), 2), 'n': int(r[2])} for r in rows}
    r = conn.execute(
        f'SELECT COALESCE(SUM(valor),0) AS tot, COUNT(*) AS n FROM pubshow_pedidos WHERE {sql_w}',
        params).fetchone()
    return {'total': round(float(r[0]), 2), 'n': int(r[1])}


def _somar_pagos_fora_da_efi(conn, bid, de, ate, conta):
    """Lote D, críticos (17/10/26, CD2): o MESMO critério do somar_pagos (centavos), só dos pedidos SEM cobrança Efí
    (pagos pelo Asaas). Pro "dia do pagamento" da semana da migração. Sem a tabela da Efí = o somar_pagos inteiro."""
    ph = ','.join('?' * len(STATUS_PAGOS))
    eq = ','.join('?' * len(TIPOS_EQUIPE))
    where = ['business_id=?', 'pago_em IS NOT NULL', f'status IN ({ph})',
             f'tipo {"NOT " if conta == "casa" else ""}IN ({eq})',
             "date(pago_em,'-3 hours') >= ?", "date(pago_em,'-3 hours') <= ?"]
    params = [bid, *STATUS_PAGOS, *TIPOS_EQUIPE, str(de), str(ate)]
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pubshow_pay_cobrancas'").fetchone():
        where.append('id NOT IN (SELECT pedido_id FROM pubshow_pay_cobrancas WHERE business_id=?)')
        params.append(bid)
    r = conn.execute(f'SELECT COALESCE(SUM(valor),0) FROM pubshow_pedidos WHERE {" AND ".join(where)}', params).fetchone()
    return int(round(float(r[0]) * 100))


# ── Lote C (16/10/26): pagamento Efí com split ─────────────────────────────────────────────────────────
# Decisão do Diogo: o dinheiro do bar cai direto na conta Efí dele e a mensalidade sai pelo split. Liga bar a
# bar (PUBSHOW_EFI_BARES). Lista vazia = NENHUMA função do pubshow_pay é chamada: o caminho de hoje fica igual.
# 17/10/26 (caminho único): split só com a conta Efí do bar aceita; sem ela o bar da lista vende pela ponte.
MSG_EFI_SEM_CONTA = ('Os momentos pagos ainda não estão ligados neste bar. '
                     'A música grátis funciona normal: escolhe uma e manda! 🎵')


def _efi_ligado() -> bool:
    """A Efí está ligada: algum bar em PUBSHOW_EFI_BARES e sem o botão de emergência (PUBSHOW_GATEWAY=asaas).
    A MESMA regra do pubshow_pay.ligado(), lida aqui direto da env: com a lista vazia nenhuma função do pubshow_pay
    é chamada (o probe_dormente confere)."""
    if pubshow_pay is None:   # VCa-04: sem o módulo no deploy, nunca liga
        return False
    if (os.environ.get('PUBSHOW_GATEWAY') or '').strip().lower() == 'asaas':
        return False
    return bool(_efi_bares())


def _efi_lista(b) -> bool:
    """O bar está na Efí: o code dele em PUBSHOW_EFI_BARES (ou '*') e a Efí ligada. Ponte OU split (_rota_efi decide).
    16/10/26 (CC1 X6 / CC3 R6): lista vazia = NENHUM bar (falha fechada). É o que o passo 4 (conectar a conta) usa."""
    return _efi_ligado() and pubshow_pay.ligado_para(b)


def _efi_cli():
    """A conta Efí do PubShow, a MESMA pra ponte e split (pubshow_pay.cliente). None sem o módulo no deploy."""
    if pubshow_pay is None:
        return None
    try:
        return pubshow_pay.cliente()
    except Exception as ex:
        log.warning('[PUBSHOW] cliente Efí indisponível: %s', ex)
        return None


def _efi_cli_ok() -> bool:
    cli = _efi_cli()
    try:
        return bool(cli is not None and cli.configurado())
    except Exception:
        return False


_ROTA_SEM_CONTA_PUBSHOW = set()


def _cache_rota():
    """Cache da rota por request (o painel e o jukebox perguntam várias vezes pelo mesmo bar). Fora de request = None."""
    from flask import g, has_request_context
    if not has_request_context():
        return None
    c = getattr(g, '_pubshow_rota_efi', None)
    if c is None:
        c = g._pubshow_rota_efi = {}
    return c


def _rota_efi(b):
    """Caminho único da Efí (17/10/26): por onde sai o PIX DESTE bar — 'split', 'ponte' ou None (Asaas / PIX manual).
    Na lista + conta Efí aceita pela Efí = 'split'; na lista sem ela = 'ponte'. Sem a conta Efí do PubShow
    configurada = None (o bar cai no Asaas, nunca num QR quebrado). Erro lendo a conta = 'ponte' (o dinheiro fica
    no PubShow e vai no repasse: nunca some)."""
    if not b or not _efi_lista(b):
        return None
    try:
        bid = int(b['id'])
    except Exception:
        return None
    cache = _cache_rota()
    if cache is not None and bid in cache:
        return cache[bid]
    rota = None
    if _efi_cli_ok():
        rota = 'ponte'
        try:
            conn = _pp_conn()
            try:
                if pubshow_pay.conta_aceita(conn, bid):
                    rota = 'split'
            finally:
                conn.close()
        except Exception as ex:
            log.warning('[PUBSHOW] conta Efí do bar %s não lida (fica na ponte): %s', bid, ex)
    elif bid not in _ROTA_SEM_CONTA_PUBSHOW:
        _ROTA_SEM_CONTA_PUBSHOW.add(bid)   # 1 aviso por bar por processo (isto roda várias vezes por request)
        log.warning('[PUBSHOW] bar %s na lista da Efí, mas a conta Efí do PubShow não está configurada: vai pelo Asaas', bid)
    if cache is not None:
        cache[bid] = rota
    return rota


def _efi_para(b) -> bool:
    """SPLIT pra este bar (o "modo Efí": sem teste grátis, mensalidade dos momentos, pausa, Meu dinheiro).
    17/10/26 (caminho único): na lista E com a conta Efí aceita. Antes: PUBSHOW_GATEWAY=efi + lista."""
    return _rota_efi(b) == 'split'


def _ponte_efi_para(b) -> bool:
    """PONTE Efí: bar na lista sem a conta Efí aceita → cobra na conta Efí do PubShow (repasse semanal). Um bar nunca
    cobra pelos 2 caminhos (_rota_efi devolve um só). 17/10/26: pelo efi_client (pubshow_pay.cliente), não pelo efi_pix."""
    return _rota_efi(b) == 'ponte'


def _pp_conn():
    """Conexão do pubshow.db com as tabelas do pubshow_pay (cria se faltar). Só no modo Efí.
    Lote D (16/10/26): confere a tabela MAIS NOVA (pubshow_pay_pausa): banco que já tinha as do Lote C ganha a nova."""
    conn = get_pubshow_db()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pubshow_pay_pausa'").fetchone() \
            or 'dev_aprovacao' not in {r[1] for r in conn.execute('PRAGMA table_info(pubshow_pay_cobrancas)')}:
        pubshow_pay.init_tables(conn)   # 17/10/26 (decisão 3): colunas da aprovação da devolução
    return conn


def _efi_conta_ok(b) -> bool:
    """O bar já conectou a conta Efí (titular = CPF/CNPJ do cadastro)? Sem ela não há momento pago."""
    try:
        conn = _pp_conn()
        try:
            return bool(pubshow_pay.conta_do_bar(conn, b['id']))
        finally:
            conn.close()
    except Exception as ex:
        log.warning('[PUBSHOW] conta Efí do bar %s não lida: %s', b['id'], ex)
        return False


def _efi_pix_vivo(pedido_id) -> bool:
    """O QR Efí deste pedido ainda vale (cobrança 'ativa' e mais de 1 min até vencer)? Vencido não reabre."""
    try:
        conn = _pp_conn()
        try:
            c = conn.execute('SELECT status, expira_em FROM pubshow_pay_cobrancas WHERE pedido_id=?',
                             (pedido_id,)).fetchone()
        finally:
            conn.close()
    except Exception:
        return False
    limite = (datetime.utcnow() + timedelta(seconds=60)).strftime('%Y-%m-%d %H:%M:%S')
    return bool(c) and c['status'] == 'ativa' and (c['expira_em'] or '') > limite


def _efi_validade(expira_em):
    """Lote C, fatia b (16/10/26): validade do QR Efí pra tela do PIX (expira_em em UTC 'AAAA-MM-DD HH:MM:SS').
    {'expira_min': minutos que faltam (0 = venceu), 'expira_hora': 'HH:MM' de Brasília}; vazio se não deu pra ler."""
    try:
        exp = datetime.strptime((expira_em or '')[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return {}
    falta = (exp - datetime.utcnow()).total_seconds()
    return {'expira_min': int((falta + 59) // 60) if falta > 0 else 0,
            'expira_hora': (exp - timedelta(hours=3)).strftime('%H:%M')}


def _pubshow_on_pago(conn, cob):
    """pubshow_pay: o PIX Efí caiu. Roda DENTRO da transação da confirmação (não dá commit).
    True = o pedido aceitou (vai pra fila ou pro OK do gerente, com pago_em); False = o pedido já não espera
    PIX (recusado, apagado, estornado) e o módulo devolve o PIX sozinho. Mesma regra do webhook do Asaas."""
    if cob.get('tipo') == 'karaoke':   # 🎤 03/11/26 (V2a): cobrança do karaokê tem regra própria (e nenhuma mensalidade)
        return _karaoke_on_pago(conn, cob)
    novo = _status_apos_pix(conn, cob['pedido_id'])
    n = conn.execute("UPDATE pubshow_pedidos SET status=?, pago_em=COALESCE(pago_em, datetime('now')) "
                     "WHERE id=? AND business_id=? AND status='aguardando_pix' AND estornado_em IS NULL",
                     (novo, cob['pedido_id'], cob['business_id'])).rowcount
    if n == 1:
        # 🔢 23/11/26: o ⚡/👑 entra na fila na hora do PIX na Efí (pix_horario), mesmo confirmado tarde (robô parado)
        _vez_pelo_pix(conn, cob['pedido_id'], cobranca_id=cob.get('id'))
    if n == 1 and int(cob.get('mens_cent') or 0) > 0:
        # 17/10/26 (decisão 8): a 1ª mensalidade de verdade (30% de um momento pago) dá a vaga de fundador, se sobrar
        try:
            if marcar_fundador(conn, cob['business_id']):
                log.info('[PUBSHOW] bar %s virou fundador (1ª mensalidade pela Efí)', cob['business_id'])
        except Exception as ex:
            log.warning('[PUBSHOW] fundador do bar %s não marcado: %s', cob['business_id'], ex)
    return n == 1


def _virar_fundador(business_id):
    """17/10/26 (decisão 8): 1º pagamento de verdade da assinatura (webhook do Asaas, PAYMENT_RECEIVED/CONFIRMED) →
    vaga de fundador, se ainda houver. Bar de teste/demo nunca. Erro aqui nunca derruba o webhook."""
    try:
        conn = get_pubshow_db()
        try:
            ok = marcar_fundador(conn, int(business_id))
            conn.commit()
        finally:
            conn.close()
        if ok:
            log.info('[PUBSHOW] bar %s virou fundador (1º pagamento da assinatura)', business_id)
        return ok
    except Exception as ex:
        log.warning('[PUBSHOW] fundador do bar %s não marcado: %s', business_id, ex)
        return False


# VCb-05 (16/10/26): depois de vencer, a tela ainda confirma por GRACA_PRAZO_S (PIX no prazo + 2 min = aceito pelo
# robô) + 1 min de folga pra o PIX aparecer na Efí. Passou disso, quem resolve é o robô (aceita ou devolve).
_EFI_TELA_GRACA_S = 60


def _efi_pix_da_tela(conn, pedido_id, status):
    """Tela do cliente (pedido-status): pedido esperando PIX com cobrança ativa → confirma na Efí (no máximo
    1 consulta a cada 5 s por cobrança; o robô do app.py confirma também). VCb-05: a cobrança 'expirada' também
    confirma até GRACA_PRAZO_S + 1 min depois do expira_em (o robô ACEITA PIX pago nesse prazo; a tela não pode
    dizer "venceu" e parar). Depois disso, vencida/cancelada fica pro robô (ele devolve PIX atrasado).
    Devolve (status da cobrança Efí, na_graca), ou (None, False) se o pedido não é da Efí.
    na_graca = venceu, mas ainda dá pra confirmar um PIX feito agora há pouco."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pubshow_pay_cobrancas'").fetchone():
        return None, False
    c = conn.execute('SELECT txid, status, expira_em FROM pubshow_pay_cobrancas WHERE pedido_id=?',
                     (pedido_id,)).fetchone()
    if not c:
        return None, False
    st = c['status']
    graca = False
    if st == 'expirada':
        try:
            _exp = datetime.strptime((c['expira_em'] or '')[:19], '%Y-%m-%d %H:%M:%S')
            graca = datetime.utcnow() <= _exp + timedelta(seconds=pubshow_pay.GRACA_PRAZO_S + _EFI_TELA_GRACA_S)
        except ValueError:
            graca = False
    if status == 'aguardando_pix' and (st in ('criando', 'ativa') or graca):
        st = pubshow_pay.confirmar(conn, c['txid'], on_pago=_pubshow_on_pago, freio_s=5).get('status') or st
    return st, (graca and st == 'expirada')


def _efi_estornar(b, pid, motivo):
    """Recusa com a Efí ligada pro bar: devolve o PIX inteiro (pago) ou cancela a cobrança (não pago; se o PIX
    cair depois, o robô devolve). Idempotente; business_id impede um bar de mexer no pedido de outro.
    Chamar DEPOIS do UPDATE + commit (o módulo exige a conexão sem transação aberta).
    VCa-05 (16/10/26): decide pela COBRANÇA Efí do pedido (com PUBSHOW_GATEWAY=efi), não pela lista: o bar
    tirado do PUBSHOW_EFI_BARES (rollback por bar) ainda devolve o PIX que já recebeu pela Efí.
    CC3 R3 (16/10/26): no rollback (PUBSHOW_GATEWAY=asaas) o robô está parado e o pubshow_pay não é chamado. Se o
    pedido tem cobrança Efí PAGA, marca estornar=1 nela (só SQL, sem criar tabela nem importar o efi_client): quando
    voltar pra efi, o robô (reconciliar) devolve sozinho. Antes ninguém devolvia nunca."""
    if not _efi_ligado():
        try:
            conn = get_pubshow_db()
            try:
                if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                    "AND name='pubshow_pay_cobrancas'").fetchone():
                    return None
                n = conn.execute("""UPDATE pubshow_pay_cobrancas SET estornar=1, motivo_estorno=COALESCE(motivo_estorno, ?),
                                        atualizado_em=datetime('now')
                                    WHERE pedido_id=? AND business_id=? AND status='paga' AND estornar=0""",
                                 ((motivo or 'estorno')[:120], pid, b['id'])).rowcount
                conn.commit()
            finally:
                conn.close()
            if n:
                log.warning('[PUBSHOW] Efí desligada (rollback): pedido #%s marcado pra devolver quando voltar pra efi', pid)
                return {'ok': True, 'marcado': True, 'status': 'paga'}
        except Exception as ex:
            log.error('[PUBSHOW] Efí desligada: não marquei o estorno do pedido #%s: %s', pid, ex)
        return None
    try:
        conn = _pp_conn()
        try:
            if not conn.execute('SELECT 1 FROM pubshow_pay_cobrancas WHERE pedido_id=?', (pid,)).fetchone():
                return None
            r = pubshow_pay.estornar(conn, pid, motivo=motivo, business_id=b['id'])
        finally:
            conn.close()
        log.info('[PUBSHOW] Efí: estorno do pedido #%s (%s): %s', pid, motivo, r.get('status') or r.get('erro'))
        return r
    except Exception as ex:
        log.error('[PUBSHOW] Efí: estorno do pedido #%s falhou: %s', pid, ex, exc_info=True)
        return {'ok': False, 'erro': str(ex)[:200]}


# ── Lote D (16/10/26, aprovado pelo Diogo): preço do bar, teto, pausa ──────────────────────────────────
# A1: cada bar guarda o preço do dia do cadastro (pubshow_businesses.plano_cent); os 10 primeiros travam por 24
# meses (preco_trava_ate). Vale nos 2 modos: no Asaas é o valor da assinatura; na Efí, o teto da mensalidade.
# A4: teto de R$ 50 por momento só no modo Efí (CC1 X1: no split a devolução sai inteira da conta do PubShow).
# A3: pausa de 60 dias sem momento pago, só no modo Efí. Tudo passa por _efi_para(b): no Asaas nada disso roda.
PRECO_TETO_EFI = 50.0
MSG_PAUSADO = ('O PubShow está pausado neste bar. Responsável pelo bar: fale com o suporte no WhatsApp '
               f'{SUPORTE_WA_FMT}.')


def _preco_cent_bar(b) -> int:
    """Preço (centavos) da mensalidade DESTE bar: o guardado no cadastro; sem ele, PUBSHOW_PLANO_CENT."""
    try:
        v = b['plano_cent'] if 'plano_cent' in b.keys() else None
        if v is not None and int(v) > 0:
            return int(v)
    except Exception:
        pass
    return _plano_cent()


def _plano_do_bar(b) -> dict:
    """O plano único com o preço DESTE bar (fundador: o travado). Painel e checkout mostram o que /assinar cobra."""
    c = _preco_cent_bar(b) if b else _plano_cent()
    return dict(PLANO, preco=c / 100, preco_cent=c, preco_fmt=_brl_cent(c))


def fundador_vagas() -> int:
    """Lote D A1: vagas de fundador que ainda sobram (das 10, contado de verdade no banco). Pro site (fatia B): a
    oferta "R$ 79,90 travado por 24 meses para os 10 primeiros bares" some quando der 0. Erro de leitura = 0."""
    try:
        conn = get_pubshow_db()
        try:
            return _fundador_vagas_db(conn)
        finally:
            conn.close()
    except Exception as ex:
        log.warning('[PUBSHOW] vagas de fundador não lidas: %s', ex)
        return 0


# Lote D B (16/10/26, aprovado): cadastro, boas-vindas e e-mail falam do jeito do MODO do bar. Asaas = o texto de hoje.
DICA_2_BARES = 'Tem mais de um bar? Cadastre cada um com um e-mail diferente.'
DICA_TESTE_1_BAR = 'O teste grátis vale só no 1º bar de cada CPF/CNPJ.'   # 17/10/26 (decisão 6): só fora da Efí


def _dica_2_bares(efi: bool) -> str:
    """A dica do 2º bar; a frase do teste grátis só no modo Asaas (na Efí não existe teste grátis)."""
    return DICA_2_BARES if efi else f'{DICA_2_BARES} {DICA_TESTE_1_BAR}'


def _segundo_bar_do_doc(b) -> str:
    """Crítico leigo A1 (17/10/26): nome do 1º bar do mesmo CPF/CNPJ quando ESTE é um bar posterior ('' se não é)."""
    try:
        d = _doc_norm(b.get('cpf_cnpj'))
        if not d:
            return ''
        conn = get_pubshow_db()
        try:
            for r in conn.execute("SELECT id, nome, cpf_cnpj FROM pubshow_businesses WHERE id < ? ORDER BY id",
                                  (b['id'],)):
                if _doc_norm(r['cpf_cnpj']) == d:
                    return r['nome'] or 'teu 1º bar'
        finally:
            conn.close()
    except Exception:
        pass
    return ''


def _doc_ja_tem_bar(conn, doc) -> bool:
    """17/10/26 (decisão 6 do Diogo): já existe bar com este CPF/CNPJ? (compara normalizado: cadastro antigo pode ter
    pontuação). O 2º bar do mesmo dono nasce sem teste grátis, direto no Assinar (o cadastro não é bloqueado)."""
    d = _doc_norm(doc)
    if not d:
        return False
    for r in conn.execute("SELECT cpf_cnpj FROM pubshow_businesses WHERE COALESCE(cpf_cnpj,'')<>''"):
        if _doc_norm(r[0]) == d:
            return True
    return False


def _efi_cadastro_novo() -> bool:
    """O bar que se cadastra AGORA já nasce na Efí? Só com PUBSHOW_EFI_BARES='*' (e sem o botão de emergência): o code
    dele ainda não existe, e a lista por code nunca inclui um bar novo (ele entra pelo Asaas, como hoje).
    17/10/26 (caminho único): nasce sem conta Efí, então vende pela PONTE até conectar a conta (aí vira split)."""
    return _efi_ligado() and pubshow_pay.ligado_para({'code': ''})


def _texto_sem_bolso(b=None) -> str:
    """A frase aprovada do modo Efí. O % (PUBSHOW_MENSAL_PCT) e o preço (o do bar; sem bar, o de hoje) vêm do código."""
    pct = pubshow_pay.mensal_pct() if pubshow_pay is not None else 30
    preco_cent = _plano_do_bar(b)['preco_cent']
    # VDB-07 (16/10/26): bar já na Efí lê o preço que o SPLIT usa (pubshow_pay.plano_do_bar = o do bar + a exceção
    # do definir_plano, ex.: o demo a R$ 3). Falhou a leitura = o preço do bar (como antes)
    if b is not None and _efi_lista(b):
        try:
            _c = _pp_conn()
            try:
                preco_cent = int(pubshow_pay.plano_do_bar(_c, b))
            finally:
                _c.close()
        except Exception as ex:
            log.warning('[PUBSHOW] preço do split do bar não lido: %s', ex)
    if preco_cent <= 0:   # isento (exceção 0): não fala de mensalidade que não existe
        return 'Sem mensalidade: este bar não paga o PubShow.'   # 27/10/26: saiu "Gorjeta é 100% da equipe"
    return (f'Sem mensalidade do bolso: o PubShow se paga com {pct}% dos momentos até '
            f'{_brl_cent(preco_cent)} por mês.')


def _preco_teto(b):
    """Lote D A4: teto do momento (reais) — R$ 50 na Efí (ponte ou split, caminho único 17/10/26); None = sem teto
    (Asaas, como hoje)."""
    return PRECO_TETO_EFI if _rota_efi(b) else None


def _efi_pausa(b):
    """Lote D A3: estado da pausa do bar (pubshow_pay.pausa_do_bar) — só com a Efí ligada pro bar. None fora da Efí
    ou se a leitura falhar: erro de leitura NUNCA pausa um bar."""
    if not _efi_para(b):
        return None
    try:
        conn = _pp_conn()
        try:
            return pubshow_pay.pausa_do_bar(conn, b)
        finally:
            conn.close()
    except Exception as ex:
        log.warning('[PUBSHOW] pausa do bar %s não lida: %s', b['id'], ex)
        return None


# ── Helpers ────────────────────────────────────────────────────────────────────
def _gerar_code(n=8):
    # secrets (15/10/26): random.choices é previsível pra código de TV/token
    return ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(n))


# ── PIX Copia-e-Cola (EMV padrão Banco Central) ────────────────────────────────

def _crc16(data: str) -> int:
    """CRC16-CCITT — exigido pelo padrão PIX EMV."""
    crc = 0xFFFF
    for byte in data.encode('utf-8'):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)
            crc &= 0xFFFF
    return crc


def _formatar_chave_pix(chave: str, tipo: str) -> str:
    """Normaliza a chave PIX conforme tipo para o campo EMV."""
    chave = chave.strip()
    if tipo == 'telefone':
        digits = re.sub(r'\D', '', chave)
        if len(digits) == 11:          # DDD + 9 dígitos
            return f'+55{digits}'
        if len(digits) == 13 and digits.startswith('55'):
            return f'+{digits}'
        return f'+55{digits}'
    if tipo in ('cpf', 'cnpj'):
        return re.sub(r'\D', '', chave)
    return chave.lower()               # email / evp


def _pix_emv(chave_raw: str, tipo: str, nome_recebedor: str, valor: float, txid: str) -> str:
    """Gera payload EMV Pix Copia-e-Cola — padrão BCB."""
    import unicodedata

    def tlv(tag, value):
        return f'{tag}{len(value):02d}{value}'

    chave = _formatar_chave_pix(chave_raw, tipo)

    # Tag 26 — Merchant Account Info
    # Sub-tag 00 = GUI (br.gov.bcb.pix), sub-tag 01 = chave PIX
    mai = tlv('26', tlv('00', 'br.gov.bcb.pix') + tlv('01', chave))

    # Tag 62 — Additional Data (referência da transação, max 25 chars alfanumérico)
    ref = re.sub(r'[^A-Za-z0-9]', '', txid)[:25] or 'PUBSHOW'
    adf = tlv('62', tlv('05', ref))

    # Nome: sem acento, uppercase, max 25
    nome_ascii = unicodedata.normalize('NFD', nome_recebedor or 'PUBSHOW JUKEBOX')
    nome_ascii = ''.join(c for c in nome_ascii if unicodedata.category(c) != 'Mn')
    nome_ascii = re.sub(r'[^A-Za-z0-9 ]', '', nome_ascii).upper()[:25].strip()

    payload = (
        '000201'                          # Payload Format Indicator
        '010212'                          # Point of Initiation = 12 (QR único)
        + mai                             # Merchant Account Info
        + '52040000'                      # Merchant Category Code
        + '5303986'                       # Currency BRL
        + tlv('54', f'{valor:.2f}')       # Transaction Amount
        + '5802BR'                        # Country Code
        + tlv('59', nome_ascii)           # Merchant Name
        + tlv('60', 'SAO PAULO')          # Merchant City
        + adf                             # Additional Data
        + '6304'                          # CRC placeholder
    )
    return payload + f'{_crc16(payload):04X}'


def _pix_qr_b64(payload: str) -> str:
    """Gera QR code do payload PIX como PNG base64."""
    try:
        import qrcode
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8, border=2
        )
        qr.add_data(payload)
        qr.make(fit=True)
        img = qr.make_image(fill_color='black', back_color='white')
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        return base64.b64encode(buf.getvalue()).decode()
    except Exception as e:
        log.error('[PUBSHOW] Erro QR PIX: %s', e)
        return ''

def _gerar_jukebox_token():
    """Token rotativo para o QR do Jukebox — independente do code da TV."""
    return ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(12))


def _ts_to_brt(ts: str) -> str:
    """Converte um timestamp ISO (UTC ou sem fuso) para horário de Brasília (UTC-3).
    Se o servidor já estiver em BRT (TZ=America/Sao_Paulo), detecta e não duplica.
    Retorna string no formato 'YYYY-MM-DD HH:MM:SS' já em hora local Brasil.
    """
    if not ts:
        return ts
    try:
        # Normaliza: aceita 'T' ou ' ', descarta microsegundos e offset
        ts_clean = ts[:19].replace('T', ' ')
        dt = datetime.strptime(ts_clean, '%Y-%m-%d %H:%M:%S')

        # created_at vem de CURRENT_TIMESTAMP do SQLite = SEMPRE UTC (o SQLite
        # ignora o TZ do SO). Então converte sempre UTC→BRT (UTC-3), igual as
        # queries SQL com '-3 hours'. (A detecção de "servidor BRT" quebrava
        # justamente quando TZ=America/Sao_Paulo era setado no Railway.)
        dt_brt = dt - timedelta(hours=3)
        return dt_brt.strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        return ts[:19].replace('T', ' ')


def _pedidos_com_hora_local(pedidos: list) -> list:
    """Converte created_at de cada pedido para hora de Brasília."""
    resultado = []
    for p in pedidos:
        d = dict(p) if not isinstance(p, dict) else p
        d['created_at'] = _ts_to_brt(d.get('created_at', ''))
        resultado.append(d)
    return resultado


# ── Web Push — notificações nativas no celular do bar ────────────────────────

_vapid_cache: dict = {}

def _vapid_keys():
    """Retorna (pub_b64url, priv_pem) — gera e persiste no DB se não existir."""
    global _vapid_cache
    if _vapid_cache:
        return _vapid_cache['pub'], _vapid_cache['priv']
    # Env vars têm prioridade
    pub  = os.environ.get('VAPID_PUBLIC_KEY', '')
    priv = os.environ.get('VAPID_PRIVATE_KEY', '')
    if pub and priv:
        _vapid_cache = {'pub': pub, 'priv': priv}
        return pub, priv
    # Tenta banco
    try:
        conn = get_pubshow_db()
        row = conn.execute('SELECT pub_key, priv_key FROM pubshow_vapid_keys LIMIT 1').fetchone()
        if row:
            _vapid_cache = {'pub': row['pub_key'], 'priv': row['priv_key']}
            conn.close()
            return row['pub_key'], row['priv_key']
        # Gera novo par
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        import base64 as _b64
        priv_key = ec.generate_private_key(ec.SECP256R1())
        pub_raw  = priv_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        pub_b64  = _b64.urlsafe_b64encode(pub_raw).rstrip(b'=').decode()
        priv_pem = priv_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption()).decode()
        conn.execute('INSERT OR IGNORE INTO pubshow_vapid_keys (id, pub_key, priv_key) VALUES (1,?,?)',
                     (pub_b64, priv_pem))
        conn.commit(); conn.close()
        _vapid_cache = {'pub': pub_b64, 'priv': priv_pem}
        return pub_b64, priv_pem
    except Exception as _e:
        log.warning('[Push] Erro ao gerar VAPID: %s', _e)
        try: conn.close()
        except: pass
        return '', ''


def _enviar_push_pedido(business_id: int, tipo_emoji: str, tipo_nome: str,
                        nome_cliente: str, valor: float, pedido_id: int = 0):
    """Envia Web Push para todas as subscriptions ativas do bar."""
    pub, priv = _vapid_keys()
    if not pub or not priv:
        return
    try:
        import json as _json
        try:
            from pywebpush import webpush, WebPushException
        except ImportError:
            log.debug('[Push] pywebpush não instalado — push desabilitado')
            return
        conn = get_pubshow_db()
        subs = conn.execute(
            'SELECT subscription FROM pubshow_push_subscriptions WHERE business_id=?',
            (business_id,)
        ).fetchall()
        conn.close()
        if not subs:
            return
        payload = _json.dumps({
            'titulo':    f'{tipo_emoji} Novo pedido no Jukebox!',
            'corpo':     f'{nome_cliente} — {tipo_nome} · R$ {valor:.2f}',
            'url':       '/pubshow/painel',
            'pedido_id': pedido_id  # usado no SW para tag única por pedido
        })
        mortos = []
        for row in subs:
            try:
                sub_info = _json.loads(row['subscription'])
                webpush(
                    subscription_info=sub_info,
                    data=payload,
                    vapid_private_key=priv,
                    vapid_claims={'sub': 'mailto:contato@4kitem.com.br'}
                )
            except WebPushException as _wpe:
                if _wpe.response and _wpe.response.status_code in (404, 410):
                    mortos.append(row['subscription'])
            except Exception as _pe:
                log.debug('[Push] Erro ao enviar push: %s', _pe)
        # Remove subscriptions expiradas
        if mortos:
            conn2 = get_pubshow_db()
            for s in mortos:
                conn2.execute(
                    'DELETE FROM pubshow_push_subscriptions WHERE subscription=?', (s,))
            conn2.commit(); conn2.close()
    except Exception as _e:
        log.warning('[Push] Erro geral: %s', _e)


# ── Email onboarding ──────────────────────────────────────────────────────────

_email_last_check = 0.0   # timestamp da última verificação da fila (rate limit)
_email_lock = _threading.Lock()

def _pubshow_enviar_email(para: str, assunto: str, html: str):
    """Envia email via Resend API. Usa RESEND_API_KEY do environment.

    True = enviado · False = falhou ESTE e-mail · None = problema de CONFIGURAÇÃO ou do Resend
    (sem chave, chave/domínio recusado 401/403, limite 429): a fila não queima a tentativa (15/10/26).
    None é falso como False pra quem só testa `if not ok`."""
    api_key = os.environ.get('RESEND_API_KEY', '')
    if not api_key:
        log.warning('[PUBSHOW email] RESEND_API_KEY não configurada — email não enviado')
        return None
    # Padrão @4kitem.com.br (15/10/26): pubshow.com.br não existe — o Resend recusava em silêncio.
    from_addr = os.environ.get('PUBSHOW_EMAIL_FROM',
                  os.environ.get('EMAIL_FROM', 'PUBSHOW <noreply@4kitem.com.br>'))
    try:
        r = _requests.post(
            'https://api.resend.com/emails',
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            json={'from': from_addr, 'to': [para], 'subject': assunto, 'html': html},
            timeout=10
        )
        ok = r.status_code in (200, 201)
        if not ok:
            log.error('[PUBSHOW email] Resend erro %s: %s', r.status_code, r.text[:200])
            if r.status_code in (401, 403, 429):   # chave errada / domínio não verificado / limite
                return None
        return ok
    except Exception as e:
        log.error('[PUBSHOW email] Exceção ao enviar: %s', e)
        return False


def _email_html_base(titulo: str, corpo: str) -> str:
    """Wrapper HTML base para todos os emails — dark theme PUBSHOW."""
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{titulo}</title>
</head>
<body style="margin:0;padding:0;background:#0d0d14;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#0d0d14;padding:32px 16px;">
    <tr><td align="center">
      <table width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;">

        <!-- Header -->
        <tr><td style="background:linear-gradient(135deg,#08080f 0%,#131320 100%);border-radius:16px 16px 0 0;padding:32px 40px;text-align:center;border-bottom:2px solid #4ade80;">
          <div style="font-size:32px;margin-bottom:8px;">🎵</div>
          <div style="color:#4ade80;font-size:22px;font-weight:800;letter-spacing:2px;">PUBSHOW</div>
          <div style="color:#6b7280;font-size:12px;letter-spacing:1px;margin-top:4px;">JUKEBOX DIGITAL</div>
        </td></tr>

        <!-- Body -->
        <tr><td style="background:#131320;padding:40px;border-radius:0 0 16px 16px;">
          {corpo}
        </td></tr>

        <!-- Footer -->
        <tr><td style="padding:24px 0;text-align:center;">
          <p style="color:#374151;font-size:12px;margin:0;">
            PUBSHOW Jukebox Digital &bull; Você recebeu este email por ser cliente PUBSHOW.<br>
            Suporte: <a href="https://wa.me/{SUPORTE_WA}" style="color:#4ade80;text-decoration:none;">WhatsApp {SUPORTE_WA_FMT}</a>
          </p>
        </td></tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""


def _email_boas_vindas(nome: str, code: str, token: str, plano: str, trial_ends: str, bar=None) -> tuple:
    """Email dia 0 — boas-vindas com links da TV e Jukebox.
    Lote D B (16/10/26): `bar` (a linha do bar) decide o modo. Efí → sem teste grátis (não existe na Efí), a frase
    "Sem mensalidade do bolso…" e o passo 4 "Abra a conta Efí do bar". Asaas (ou sem bar) → o texto de hoje."""
    efi = bool(bar is not None and _efi_lista(bar))   # 17/10/26: bar da lista (nasce sem conta: ponte até conectar)
    nome = _html_escape(nome or '')   # 15/10/26: nome é texto livre do cadastro e vai no HTML do e-mail
    base_url = os.environ.get('BASE_URL', 'https://www.4kitem.com.br')
    tv_url = f'{base_url}/bar/{code}'   # link curto, dá pra digitar no controle da TV (15/10/26)
    jk_url = f'{base_url}/pubshow/jukebox/{token}'
    painel_url = f'{base_url}/pubshow/painel'

    try:
        trial_fmt = datetime.fromisoformat(trial_ends[:19]).strftime('%d/%m/%Y')
    except Exception:
        trial_fmt = '7 dias'
    _sem_teste = bool(bar is not None and not efi and not bar['plano_ativo']
                      and (trial_ends or '')[:19] <= datetime.now().isoformat()[:19])
    if efi:
        intro = _html_escape(_texto_sem_bolso(bar)) + '<br>'
    elif _sem_teste:
        # 17/10/26 (decisão 6): 2º bar do mesmo CPF/CNPJ — sem teste grátis
        intro = ('Seu Jukebox está pronto. O teste grátis vale só no 1º bar de cada CPF/CNPJ: '
                 'assine no painel pra ligar este bar.')
    else:
        intro = ('Seu Jukebox está pronto e no ar. Seu teste grátis vai até '
                 f'<strong style="color:#4ade80">{trial_fmt}</strong>.')
    passo_conta = _email_passo_conta_efi(painel_url) if efi else ''   # VDB-04 (16/10/26): título "em 4 passos" na Efí

    corpo = f"""
      <h1 style="color:#f9fafb;font-size:26px;font-weight:800;margin:0 0 8px;">
        Bem-vindo ao PUBSHOW, {nome.split()[0]}! 🎉
      </h1>
      <p style="color:#9ca3af;font-size:15px;margin:0 0 28px;line-height:1.6;">
        {intro}
        Abra a TV, cole o link e os clientes já podem pedir músicas pelo celular!
      </p>

      <!-- Links box -->
      <table width="100%" cellpadding="0" cellspacing="0" style="background:#08080f;border-radius:12px;border:1px solid #1f2937;margin-bottom:28px;">
        <tr><td style="padding:20px 24px;">
          <p style="color:#6b7280;font-size:11px;font-weight:700;letter-spacing:1px;margin:0 0 12px;text-transform:uppercase;">Seus links</p>

          <table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:12px;">
            <tr>
              <td style="color:#4ade80;font-size:13px;font-weight:700;padding-bottom:4px;">📺 TV / Telão</td>
            </tr>
            <tr>
              <td>
                <a href="{tv_url}" style="color:#e5e7eb;font-size:13px;text-decoration:none;word-break:break-all;">{tv_url}</a>
              </td>
            </tr>
          </table>

          <table width="100%" cellpadding="0" cellspacing="0">
            <tr>
              <td style="color:#a78bfa;font-size:13px;font-weight:700;padding-bottom:4px;">🎵 Jukebox (clientes)</td>
            </tr>
            <tr>
              <td>
                <a href="{jk_url}" style="color:#e5e7eb;font-size:13px;text-decoration:none;word-break:break-all;">{jk_url}</a>
              </td>
            </tr>
          </table>
        </td></tr>
      </table>

      <!-- Steps -->
      <p style="color:#9ca3af;font-size:13px;font-weight:700;letter-spacing:1px;text-transform:uppercase;margin:0 0 16px;">Como funciona em {4 if efi else 3} passos</p>
      <table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:28px;">
        <tr>
          <td style="padding:12px 16px;background:#1a1a2e;border-radius:8px;margin-bottom:8px;" valign="top">
            <div style="color:#4ade80;font-size:18px;font-weight:800;display:inline;">1.</div>
            <span style="color:#e5e7eb;font-size:14px;"> Abra o link da TV em qualquer navegador no telão do seu bar</span>
          </td>
        </tr>
        <tr><td style="height:8px;"></td></tr>
        <tr>
          <td style="padding:12px 16px;background:#1a1a2e;border-radius:8px;" valign="top">
            <div style="color:#4ade80;font-size:18px;font-weight:800;display:inline;">2.</div>
            <span style="color:#e5e7eb;font-size:14px;"> Coloque o QR code visível para os clientes escanear com o celular</span>
          </td>
        </tr>
        <tr><td style="height:8px;"></td></tr>
        <tr>
          <td style="padding:12px 16px;background:#1a1a2e;border-radius:8px;" valign="top">
            <div style="color:#4ade80;font-size:18px;font-weight:800;display:inline;">3.</div>
            <span style="color:#e5e7eb;font-size:14px;"> O cliente pede pelo celular e aparece na TV sozinho. Só a cantada espera o seu OK no painel.</span>
          </td>
        </tr>{passo_conta}
      </table>
      <p style="color:#6b7280;font-size:12px;margin:0 0 20px;text-align:center;">{_dica_2_bares(efi)}</p>

      <!-- CTA -->
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td align="center">
            <a href="{painel_url}" style="display:inline-block;background:#4ade80;color:#08080f;font-weight:800;font-size:16px;padding:14px 40px;border-radius:8px;text-decoration:none;letter-spacing:0.5px;">
              Abrir painel de gestão →
            </a>
          </td>
        </tr>
      </table>
    """
    assunto = '🎵 Seu Jukebox está no ar!'   # 15/10/26: o código da TV saiu do assunto (aparecia em notificação)
    return assunto, _email_html_base('Bem-vindo ao PUBSHOW', corpo)


def _email_passo_conta_efi(painel_url: str) -> str:
    """Lote D B (16/10/26): o passo 4 do e-mail de boas-vindas, só no modo Efí. Sem a conta, só a música grátis."""
    return f"""
        <tr><td style="height:8px;"></td></tr>
        <tr>
          <td style="padding:12px 16px;background:#1a1a2e;border-radius:8px;" valign="top">
            <div style="color:#4ade80;font-size:18px;font-weight:800;display:inline;">4.</div>
            <span style="color:#e5e7eb;font-size:14px;"> <strong>Abra a conta Efí do bar</strong> (grátis, pelo app da Efí, no mesmo CPF/CNPJ do cadastro) e diga o número dela no <a href="{painel_url}#tut-conta" style="color:#4ade80;">passo 4 do painel</a>. É nela que o dinheiro dos momentos cai, na hora. Sem ela, só a música grátis funciona.</span>
          </td>
        </tr>"""


def _email_dica_setup(nome: str, code: str) -> tuple:
    """Email dia 2 — dicas de configuração (PIX, QR, preços)."""
    nome = _html_escape(nome or '')   # 15/10/26: nome é texto livre do cadastro e vai no HTML do e-mail
    base_url = os.environ.get('BASE_URL', 'https://www.4kitem.com.br')
    painel_url = f'{base_url}/pubshow/painel'

    corpo = f"""
      <h1 style="color:#f9fafb;font-size:24px;font-weight:800;margin:0 0 8px;">
        Já configurou seu Jukebox, {nome.split()[0]}? ⚙️
      </h1>
      <p style="color:#9ca3af;font-size:15px;margin:0 0 28px;line-height:1.6;">
        Em 5 minutos você deixa o PUBSHOW tocando. Pedir música é grátis pro cliente; ele paga no PIX só os momentos (furar a fila, parabéns, recado na TV).
        Veja o que ainda falta configurar:
      </p>

      <!-- Checklist -->
      <table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:28px;">

        <tr><td style="padding:14px 16px 14px 16px;background:#0d1f0d;border-radius:8px;border-left:3px solid #4ade80;margin-bottom:8px;">
          <div style="color:#4ade80;font-size:15px;font-weight:700;margin-bottom:4px;">📺 Ligue a TV do bar</div>
          <div style="color:#9ca3af;font-size:13px;line-height:1.5;">
            No navegador da TV, digite 4kitem.com.br/bar e o código <strong style="color:#e5e7eb">{code}</strong>. O painel mostra quando a TV está ligada.
          </div>
        </td></tr>

        <tr><td style="height:10px;"></td></tr>

        <tr><td style="padding:14px 16px;background:#12121f;border-radius:8px;border-left:3px solid #a78bfa;">
          <div style="color:#a78bfa;font-size:15px;font-weight:700;margin-bottom:4px;">🎛️ Personalize os preços</div>
          <div style="color:#9ca3af;font-size:13px;line-height:1.5;">
            Defina o valor de cada momento pago (furar a fila, parabéns...) conforme o seu público. Música é sempre grátis.
          </div>
        </td></tr>

        <tr><td style="height:10px;"></td></tr>

        <tr><td style="padding:14px 16px;background:#12121f;border-radius:8px;border-left:3px solid #f59e0b;">
          <div style="color:#f59e0b;font-size:15px;font-weight:700;margin-bottom:4px;">📺 Imprima o QR Code</div>
          <div style="color:#9ca3af;font-size:13px;line-height:1.5;">
            Coloque na mesa ou balcão para os clientes escanear. Quanto mais visível, mais pedidos!
          </div>
        </td></tr>

        <tr><td style="height:10px;"></td></tr>

        <tr><td style="padding:14px 16px;background:#12121f;border-radius:8px;border-left:3px solid #06b6d4;">
          <div style="color:#06b6d4;font-size:15px;font-weight:700;margin-bottom:4px;">🎬 Adicione seus anúncios</div>
          <div style="color:#9ca3af;font-size:13px;line-height:1.5;">
            Anuncie promoções e pratos especiais diretamente na tela entre os vídeos.
          </div>
        </td></tr>

      </table>

      <!-- CTA -->
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td align="center">
            <a href="{painel_url}" style="display:inline-block;background:#4ade80;color:#08080f;font-weight:800;font-size:16px;padding:14px 40px;border-radius:8px;text-decoration:none;">
              Configurar agora →
            </a>
          </td>
        </tr>
      </table>
    """
    assunto = '📺 Já ligou a TV e colou o QR nas mesas?'
    return assunto, _email_html_base('Dicas de configuração', corpo)


def _email_trial_ending(nome: str, plano: str, trial_ends: str, bar=None) -> tuple:
    """Email dia 5 — trial acaba em 2 dias."""
    nome = _html_escape(nome or '')   # 15/10/26: nome é texto livre do cadastro e vai no HTML do e-mail
    base_url = os.environ.get('BASE_URL', 'https://www.4kitem.com.br')
    planos_url = f'{base_url}/pubshow/planos'
    # VDA-04 (16/10/26): o preço guardado DESTE bar (fundador: o travado), o mesmo que o /assinar cobra
    nome_plano, preco_plano = PLANO['nome'], _plano_do_bar(bar)['preco_fmt']

    try:
        trial_fmt = datetime.fromisoformat(trial_ends[:19]).strftime('%d/%m/%Y')
    except Exception:
        trial_fmt = 'em 2 dias'

    corpo = f"""
      <h1 style="color:#f9fafb;font-size:24px;font-weight:800;margin:0 0 8px;">
        ⏰ Seu teste grátis acaba em 2 dias, {nome.split()[0]}
      </h1>
      <p style="color:#9ca3af;font-size:15px;margin:0 0 28px;line-height:1.6;">
        Seu período gratuito encerra em <strong style="color:#f59e0b">{trial_fmt}</strong>.
        Assine agora para não perder o acesso ao seu Jukebox.
      </p>

      <!-- Perda de acesso -->
      <table width="100%" cellpadding="0" cellspacing="0" style="background:#1f0a0a;border:1px solid #7f1d1d;border-radius:12px;margin-bottom:24px;">
        <tr><td style="padding:20px 24px;">
          <p style="color:#f87171;font-size:14px;font-weight:700;margin:0 0 12px;">Se você não assinar até {trial_fmt}:</p>
          <p style="color:#9ca3af;font-size:13px;margin:4px 0;">❌ O Jukebox fica offline para seus clientes</p>
          <p style="color:#9ca3af;font-size:13px;margin:4px 0;">❌ Os pedidos de música param de funcionar</p>
          <p style="color:#9ca3af;font-size:13px;margin:4px 0;">❌ A TV para de tocar os clips</p>
        </td></tr>
      </table>

      <!-- Plano recomendado -->
      <table width="100%" cellpadding="0" cellspacing="0" style="background:#0d1f0d;border:1px solid #166534;border-radius:12px;margin-bottom:28px;">
        <tr><td style="padding:20px 24px;">
          <p style="color:#4ade80;font-size:14px;font-weight:700;margin:0 0 8px;">✅ Continue com o plano {nome_plano}</p>
          <p style="color:#6b7280;font-size:13px;margin:0 0 4px;">Apenas <strong style="color:#4ade80;font-size:18px;">{preco_plano}/mês</strong></p>
          <p style="color:#9ca3af;font-size:13px;margin:0;">Cancele a qualquer momento &bull; Sem fidelidade</p>
        </td></tr>
      </table>

      <!-- CTA -->
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td align="center">
            <a href="{planos_url}" style="display:inline-block;background:#f59e0b;color:#08080f;font-weight:800;font-size:16px;padding:14px 40px;border-radius:8px;text-decoration:none;">
              Garantir minha assinatura →
            </a>
          </td>
        </tr>
      </table>
    """
    assunto = f'⏰ Faltam 2 dias! Garanta o PUBSHOW no seu bar'
    return assunto, _email_html_base('Teste grátis acabando', corpo)


def _email_trial_expirado(nome: str, plano: str, bar=None) -> tuple:
    """Email dia 7+ — trial expirado."""
    nome = _html_escape(nome or '')   # 15/10/26: nome é texto livre do cadastro e vai no HTML do e-mail
    base_url = os.environ.get('BASE_URL', 'https://www.4kitem.com.br')
    planos_url = f'{base_url}/pubshow/planos'
    # VDA-04 (16/10/26): o preço guardado DESTE bar (fundador: o travado), o mesmo que o /assinar cobra
    nome_plano, preco_plano = PLANO['nome'], _plano_do_bar(bar)['preco_fmt']

    corpo = f"""
      <h1 style="color:#f9fafb;font-size:24px;font-weight:800;margin:0 0 8px;">
        Seu teste grátis acabou 😢
      </h1>
      <p style="color:#9ca3af;font-size:15px;margin:0 0 28px;line-height:1.6;">
        Oi {nome.split()[0]}, seu período gratuito no PUBSHOW encerrou.
        Mas a boa notícia: você pode reativar o Jukebox agora mesmo e voltar a receber pedidos de música!
      </p>

      <!-- O que você estava usando -->
      <table width="100%" cellpadding="0" cellspacing="0" style="background:#12121f;border-radius:12px;border:1px solid #1f2937;margin-bottom:24px;">
        <tr><td style="padding:20px 24px;">
          <p style="color:#6b7280;font-size:12px;font-weight:700;letter-spacing:1px;margin:0 0 12px;text-transform:uppercase;">O que você vai reativar</p>
          <p style="color:#e5e7eb;font-size:13px;margin:6px 0;">🎵 TV do bar tocando os clipes</p>
          <p style="color:#e5e7eb;font-size:13px;margin:6px 0;">📱 Jukebox para os clientes pedirem músicas</p>
          <p style="color:#e5e7eb;font-size:13px;margin:6px 0;">💰 Momentos pagos no PIX (parabéns, furar a fila…)</p>
          <p style="color:#e5e7eb;font-size:13px;margin:6px 0;">📊 Painel de gestão completo</p>
        </td></tr>
      </table>

      <!-- Preço -->
      <table width="100%" cellpadding="0" cellspacing="0" style="background:#0d1f0d;border:1px solid #166534;border-radius:12px;margin-bottom:28px;">
        <tr><td style="padding:20px 24px;text-align:center;">
          <p style="color:#4ade80;font-size:13px;font-weight:700;margin:0 0 4px;">Plano {nome_plano}</p>
          <p style="color:#4ade80;font-size:32px;font-weight:800;margin:0 0 4px;">{preco_plano}<span style="font-size:16px;font-weight:400;color:#6b7280;">/mês</span></p>
          <p style="color:#6b7280;font-size:12px;margin:0;">Cancele quando quiser &bull; Sem fidelidade</p>
        </td></tr>
      </table>

      <!-- CTA -->
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td align="center">
            <a href="{planos_url}" style="display:inline-block;background:#4ade80;color:#08080f;font-weight:800;font-size:16px;padding:14px 40px;border-radius:8px;text-decoration:none;">
              Reativar meu Jukebox →
            </a>
          </td>
        </tr>
      </table>

      <p style="color:#4b5563;font-size:12px;margin-top:24px;text-align:center;">
        Dúvidas? Fale com a gente no <a href="https://wa.me/{SUPORTE_WA}" style="color:#4ade80;">WhatsApp {SUPORTE_WA_FMT}</a>
      </p>
    """
    assunto = '🔴 Seu teste grátis acabou — Reative o PUBSHOW agora'
    return assunto, _email_html_base('Teste grátis encerrado', corpo)


def _agendar_emails_onboarding(business_id: int, trial_ends: str, sem_teste: bool = False):
    """Agenda os 4 emails de onboarding para um novo cadastro.
    17/10/26 (decisão 6): sem_teste=True (2º bar do mesmo CPF/CNPJ) → só boas-vindas e dica (sem "teste acaba")."""
    agora = datetime.now()
    emails = [
        ('boas_vindas',   agora + timedelta(minutes=1)),    # imediato (~1min)
        ('dica_setup',    agora + timedelta(days=2)),         # dia 2
        ('trial_ending',  agora + timedelta(days=5)),         # dia 5 (2 dias antes do fim)
        ('trial_expirado', agora + timedelta(days=7, hours=1)), # dia 7 (logo após expirar)
    ]
    if sem_teste:
        emails = emails[:2]
    try:
        conn = get_pubshow_db()
        for tipo, quando in emails:
            conn.execute(
                'INSERT INTO pubshow_email_queue (business_id, tipo, scheduled_at) VALUES (?,?,?)',
                (business_id, tipo, quando.isoformat())
            )
        conn.commit()
        conn.close()
        log.info('[PUBSHOW email] %d emails agendados para business_id=%d', len(emails), business_id)
    except Exception as e:
        log.error('[PUBSHOW email] Erro ao agendar: %s', e)


def _processar_fila_emails():
    """Verifica e envia emails pendentes da fila. Chame de qualquer rota frequente."""
    global _email_last_check
    now_ts = _time.time()
    # Rate limit: só verifica a cada 10 minutos (lock: 2 threads ao mesmo tempo não mandam em dobro)
    with _email_lock:
        if now_ts - _email_last_check < 600:
            return
        _email_last_check = now_ts

    try:
        conn = get_pubshow_db()
        pendentes = conn.execute(
            '''SELECT q.id, q.tipo, q.scheduled_at, q.business_id,
                      b.nome, b.email, b.code, b.jukebox_token, b.plano,
                      b.trial_ends, b.plano_ativo, b.plano_cent
               FROM pubshow_email_queue q
               JOIN pubshow_businesses b ON b.id = q.business_id
               WHERE q.sent_at IS NULL
                 AND COALESCE(q.tentativas, 0) < ?
                 AND q.scheduled_at <= ?
               ORDER BY COALESCE(q.tentativas, 0) ASC, q.scheduled_at ASC
               LIMIT 20''',
            (_EMAIL_MAX_TENTATIVAS, datetime.now().isoformat())
        ).fetchall()
        conn.close()
    except Exception as e:
        log.error('[PUBSHOW email] Erro ao buscar fila: %s', e)
        return

    for row in pendentes:
        tipo      = row['tipo']
        nome      = row['nome']
        email     = row['email']
        code      = row['code']
        token     = row['jukebox_token'] or code
        plano     = row['plano'] or 'bar'
        trial_end = row['trial_ends'] or ''
        # 17/10/26 (caminho único): o row['id'] é o da FILA. As funções do modo do bar (rota Efí, preço do split) leem
        # bar['id'] = o do BAR (antes o "sem bolso" do e-mail lia a exceção de preço de outro bar pelo id da fila)
        bar = dict(row)
        bar['id'] = row['business_id']

        try:
            if tipo == 'boas_vindas':
                assunto, html = _email_boas_vindas(nome, code, token, plano, trial_end, bar)   # Lote D B: modo do bar
            elif tipo == 'dica_setup':
                assunto, html = _email_dica_setup(nome, code)
            elif tipo == 'trial_ending':
                # Só envia se ainda não assinou. VCa-01 (16/10/26): bar na Efí não tem teste grátis (a mensalidade
                # sai dos momentos; cancelou = já desligou na hora) → "o teste acaba / fica offline" seria falso
                if row['plano_ativo'] or _efi_para(bar):
                    _marcar_email_enviado(row['id'])
                    continue
                assunto, html = _email_trial_ending(nome, plano, trial_end, bar)
            elif tipo == 'trial_expirado':
                if row['plano_ativo'] or _efi_para(bar):
                    _marcar_email_enviado(row['id'])
                    continue
                assunto, html = _email_trial_expirado(nome, plano, bar)
            else:
                _marcar_email_enviado(row['id'])
                continue

            ok = _pubshow_enviar_email(email, assunto, html)
            if ok is None:
                # configuração (sem RESEND_API_KEY, domínio não verificado…): vale pra todos os
                # e-mails — para a rodada SEM contar tentativa; a próxima rodada tenta de novo
                log.warning('[PUBSHOW email] fila parada: e-mail não configurado (nenhuma tentativa contada)')
                break
            if ok:
                _marcar_email_enviado(row['id'])
                log.info('[PUBSHOW email] Enviado "%s" para %s (id=%d)', tipo, email, row['id'])
            else:
                log.warning('[PUBSHOW email] Falhou "%s" para %s', tipo, email)
                _marcar_email_falha(row['id'])
        except Exception as e:
            log.error('[PUBSHOW email] Erro ao processar id=%d tipo=%s: %s', row['id'], tipo, e)
            _marcar_email_falha(row['id'])


_EMAIL_MAX_TENTATIVAS = 4
# Espera depois da 1ª, 2ª e 3ª falha (15/10/26): uma queda do Resend de meia hora não queima o e-mail.
_EMAIL_ESPERA_MIN = (10, 60, 360)


def _marcar_email_falha(queue_id: int):
    """Conta 1 tentativa e empurra o scheduled_at (10 min → 1 h → 6 h); com 4 falhas o e-mail sai
    da fila (fica no banco com tentativas=4, sent_at NULL)."""
    try:
        conn = get_pubshow_db()
        row = conn.execute('SELECT COALESCE(tentativas,0) FROM pubshow_email_queue WHERE id=?', (queue_id,)).fetchone()
        n = (row[0] if row else 0) + 1
        espera = _EMAIL_ESPERA_MIN[min(n, len(_EMAIL_ESPERA_MIN)) - 1]
        conn.execute('UPDATE pubshow_email_queue SET tentativas=?, scheduled_at=? WHERE id=?',
                     (n, (datetime.now() + timedelta(minutes=espera)).isoformat(), queue_id))
        conn.commit()
        conn.close()
    except Exception as e:
        log.error('[PUBSHOW email] Erro ao contar falha id=%d: %s', queue_id, e)


def _processar_fila_emails_em_fundo():
    """Para rotas de tela (GET /painel): nunca envia e-mail dentro da requisição (15/10/26 — até
    20 envios × 10 s seguravam o worker). Respeita a mesma janela de 10 min e roda numa thread."""
    if _time.time() - _email_last_check < 600:
        return
    _threading.Thread(target=_processar_fila_emails, daemon=True, name='pubshow-emails').start()


def _marcar_email_enviado(queue_id: int):
    """Marca um email da fila como enviado."""
    try:
        conn = get_pubshow_db()
        conn.execute(
            'UPDATE pubshow_email_queue SET sent_at=? WHERE id=?',
            (datetime.now().isoformat(), queue_id)
        )
        conn.commit()
        conn.close()
    except Exception as e:
        log.error('[PUBSHOW email] Erro ao marcar enviado id=%d: %s', queue_id, e)


def _fuso_do_bar(b):
    """Fuso do horário do jukebox do bar (horas em relação a UTC, de -5 a -2) ou None = relógio do servidor (Brasília).
    07/12/26 (leva31): o Garage é de Manaus (-4) e o horário 17:00–02:00 que o dono põe vale no relógio dele."""
    try:
        v = int(b['jukebox_fuso'])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return v if -5 <= v <= -2 else None


def _agora_do_bar(b):
    """Hora de agora no relógio do bar (datetime sem fuso). Sem fuso gravado: datetime.now(), como sempre foi."""
    off = _fuso_do_bar(b)
    return datetime.now() if off is None else datetime.utcnow() + timedelta(hours=off)


def _jukebox_aberto(b):
    """Verifica se o jukebox está aberto — plano/trial, horário, status."""
    if b['suspenso']:
        return False, 'Estabelecimento temporariamente indisponível.'

    # ── Verifica plano ativo ou trial vigente ─────────────────────────────────
    # Lote C (16/10/26): com a Efí ligada pro bar, abre pelo plano Efí (mensalidade saindo de 30% dos momentos
    # pelo split, Lote D A2), não pela assinatura do Asaas. Suspenso segue fechado (acima).
    # VCa-01: no modo Efí o interruptor é o plano_ativo (cadastro grava 1; cancelar/desativar/inadimplência
    # gravam 0). Não há teste grátis na Efí (o bar nunca tira do bolso): cancelou = desliga na hora, como a
    # tela promete. Mês pago no Asaas (ativo_ate) segue valendo, sem tirar mensalidade no split (jukebox()).
    _efi_bar = _efi_para(b)
    if _efi_bar:
        # Lote D A3 (16/10/26): 60 dias sem momento pago → pausa tudo (momentos E música grátis) até o suporte reativar
        _pz = _efi_pausa(b)
        if _pz and _pz['pausado']:
            return False, MSG_PAUSADO
    plano_ok = bool(b['plano_ativo'])
    if not plano_ok and not _efi_bar:
        trial_ends = (b['trial_ends'] or '')[:19]  # 'YYYY-MM-DDTHH:MM:SS'
        if trial_ends and trial_ends >= datetime.now().isoformat()[:19]:
            plano_ok = True   # ainda no trial
    if not plano_ok:
        # Cancelou com o mês pago (15/10/26): fica aberto até o fim do período pago
        ativo_ate = ((b['ativo_ate'] if 'ativo_ate' in b.keys() else None) or '')[:10]
        if ativo_ate and ativo_ate >= datetime.now().strftime('%Y-%m-%d'):
            plano_ok = True
    if not plano_ok:
        return False, 'Jukebox indisponível. Fale com o responsável do estabelecimento.'

    if not b['jukebox_ativo']:
        return False, 'Jukebox desativado pelo estabelecimento.'

    # ── Verifica horário de funcionamento ─────────────────────────────────────
    hora_ini = b['jukebox_hora_ini'] or '00:00'
    hora_fim = b['jukebox_hora_fim'] or '23:59'
    if hora_ini != '00:00' or hora_fim != '23:59':
        agora = _agora_do_bar(b).strftime('%H:%M')
        if hora_ini <= hora_fim:
            if not (hora_ini <= agora <= hora_fim):
                return False, f'Jukebox disponível das {hora_ini} às {hora_fim}.'
        else:  # passa da meia-noite
            if not (agora >= hora_ini or agora <= hora_fim):
                return False, f'Jukebox disponível das {hora_ini} às {hora_fim}.'
    return True, ''


def _bloqueados_do_bar(b):
    """tipos_bloqueados do bar. 27/10/26: quem tinha desligado a gorjeta começa com o Donate para o bar desligado."""
    import json
    try:
        bl = json.loads(b['tipos_bloqueados'] or '[]')
        bl = bl if isinstance(bl, list) else []
    except Exception:
        bl = []
    if 'gorjeta' in bl and 'donate_bar' not in bl:
        bl.append('donate_bar')
    return bl


def _tipos_disponiveis(b):
    """Retorna TIPOS_PEDIDO filtrado pelo que o bar não bloqueou.
    09/11/26 (V2b, Diogo: "o sistema fica engessado e só toca karaokê"): o modo karaokê não mexe mais aqui. Com ele ligado
    o cardápio segue inteiro (⚡, momentos, Donate, conforme o painel) e o karaokê entra pelo cartão 🎤 do celular, que
    pede com karaoke=1 (POST do jukebox e /api/buscar?karaoke=1)."""
    bloqueados = _bloqueados_do_bar(b)
    # 21/10/26 (pedido do Laranjeira): "Escolher a música" da lista do bar é sempre grátis e vale sempre, igual à do
    # YouTube. O painel não tem mais o interruptor dele (saiu na versão grande, 405ebba): bar que tinha desligado antes
    # ficava preso, e na lista do bar só aparecia "Furar a fila".
    # 27/10/26 (D6): o Donate para o sistema não tem chave no painel (o dono não vê); só a env desliga
    tipos = {k: v for k, v in TIPOS_PEDIDO.items()
             if (k not in bloqueados or k in ('musica_especifica', 'donate_sistema')) and k not in TIPOS_OCULTOS}
    # ⏩ Pular a espera (20/10/26): só na Efí e com música pra pedir (YouTube ou a lista do bar)
    if 'pular_espera' in tipos and not (('musica_externa' in tipos or 'musica_especifica' in tipos)
                                        and _pular_espera_para(b)):
        del tipos['pular_espera']
    # 🎵 07/12/26 (leva32, Diogo 01/12): o FREE não re-acende mais o ⏩ (era a música de R$ 1); música grátis nos 3
    if 'garcom' in tipos and not _garcom_para(b):
        del tipos['garcom']   # 🙋 15/11/26: só na Efí (R$ 1,40; no Asaas o mínimo é R$ 5) e com preço que fecha
    if 'vip' in tipos and not _super_para(b):
        del tipos['vip']   # 🚀 23/11/26: o Super fura fila só com PIX automático (a vez dele é a hora do PIX)
    if 'donate_sistema' in tipos and not _donate_sistema_para(b):
        del tipos['donate_sistema']
    return tipos


def _youtube_liberado(b):
    """Interruptor do BAR (11/09/26): o checkbox "Buscar no YouTube" nos Ajustes manda em TUDO
    (Escolher, Furar a fila). Desligado = cliente só escolhe do acervo curado.
    18/10/26 (trava eleitoral, C2 do verificador): no dia da votação, desligado em todo bar."""
    return 'musica_externa' in _tipos_disponiveis(b) and not _dia_da_votacao()   # plano único: sem trava de plano (15/10/26)


def _videos_bloqueados(b):
    import json
    try:
        v = json.loads((b['videos_bloqueados'] if 'videos_bloqueados' in b.keys() else None) or '[]')
        return [x for x in v if isinstance(x, str)]
    except Exception:
        return []


# 🚫 22/10/26 (Garage: "POP pode ser Michael Jackson ou Anitta. Que tal o bar poder escrever nomes ou bandas que não
# quer deixar pesquisar?"): "Não tocar aqui" do painel. Vale na busca do YouTube, na lista do bar, nas 🔥 mais pedidas,
# no pedido (até o vídeo mandado direto) e na TV. Sem maiúscula nem acento, palavra inteira: pega feat. e cover com o
# nome no título; o canal 'AnittaVEVO' / 'anittaoficial' também conta.
NAO_TOCAR_MAX, NAO_TOCAR_MAX_NOME = 60, 40
MSG_NAO_TOCA = '🚫 Esse artista não toca neste bar. Escolhe outra música. 🙏'


def _nao_tocar_lista(txt):
    """Texto do painel ('Anitta, Pabllo Vittar' ou 1 por linha) → os nomes limpos, sem repetir, na ordem."""
    out, vistos = [], set()
    for x in re.split(r'[,;\n\r]+', str(txt or '')):
        x = ' '.join(x.split())[:NAO_TOCAR_MAX_NOME]
        k = pubshow_estilo.norm(x)
        if len(k) >= 2 and k not in vistos:
            vistos.add(k)
            out.append(x)
    return out[:NAO_TOCAR_MAX]


def _artistas_bloqueados(b):
    """Os nomes do "🚫 Não tocar aqui" deste bar (como o dono escreveu); [] = nada bloqueado."""
    import json as _json
    try:
        v = _json.loads((b['artistas_bloqueados'] if b and 'artistas_bloqueados' in b.keys() else None) or '[]')
        return [x for x in v if isinstance(x, str)]
    except Exception:
        return []


def _nao_toca(nomes, titulo='', artista='', canal=''):
    """Algum nome do "Não tocar aqui" aparece (palavra inteira) no título, no artista ou no canal?"""
    if not nomes:
        return False
    ks = [k for k in (pubshow_estilo.norm(n) for n in nomes) if len(k) >= 2]
    ks += [x for x in (pubshow_estilo._sem_prefixo(k) for k in ks) if len(x) >= 4 and x not in ks]   # MC Kevinho → Kevinho
    # 'AnittaVEVO' → 'Anitta VEVO' (o canal oficial costuma vir grudado)
    alvo = ' ' + ' '.join(pubshow_estilo.norm(re.sub(r'([a-z])([A-Z])', r'\1 \2', t or ''))
                          for t in (titulo, artista, canal)) + ' '
    if any(f' {k} ' in alvo for k in ks):
        return True
    c = pubshow_estilo.norm(canal).replace(' ', '')   # 'anittaoficial' (canal tudo minúsculo): começa com o nome
    return bool(c) and any(len(k.replace(' ', '')) >= 4 and c.startswith(k.replace(' ', '')) for k in ks)


def _titulo_canal_da_busca(yid):
    """(título, canal) que a busca do YouTube já leu deste vídeo (pro pedido quando o oEmbed não responde)."""
    for _t, lidos in list(_YT_CACHE.values()):
        for v in lidos or ():
            if v.get('id') == yid:
                return v.get('titulo') or '', v.get('canal') or ''
    return '', ''


def _oembed_status(yid):
    """(status_http, json|None) do oEmbed do YouTube. 200 = existe e é embutível; 401/403 = dono
    bloqueou embed; 404 = removido; 0 = rede falhou (não bloquear o cliente por isso)."""
    try:
        r = _requests.get('https://www.youtube.com/oembed',
                          params={'url': f'https://www.youtube.com/watch?v={yid}', 'format': 'json'}, timeout=4)
        return r.status_code, (r.json() if r.status_code == 200 else None)
    except Exception:
        return 0, None


MSG_VIDEO_FALHOU = 'Esse clipe não está abrindo na TV agora. Escolhe outro. 🙏'


def _em_quarentena(conn, yid):
    """🧹 06/11/26: o YouTube recusou este vídeo ao abrir numa TV e o prazo ainda corre (_video_nao_abre)?"""
    return conn.execute("SELECT 1 FROM pubshow_video_quarentena WHERE youtube_id=? AND ate>datetime('now')",
                        (yid,)).fetchone() is not None


def _validar_video_pedido(b, youtube_id, info=None, karaoke=False):
    """Retorna '' se o vídeo pode entrar na fila deste bar, senão a mensagem de erro pro cliente.
    Acervo curado passa direto; fora do acervo só com o YouTube liberado pelo bar E embed OK.
    `info` (dict) recebe info['titulo'] = título do ACERVO ou do oEmbed — 15/10/26: o título que
    vai pra TV/ranking/acervo não vem mais do formulário (era texto livre do cliente).
    09/11/26 (V2b): karaoke=True (o pedido do cartão 🎤) passa mesmo com o "Pedir qualquer música" fechado no bar; no dia
    da votação, não (a mesma trava da busca)."""
    if info is None:
        info = {}
    if youtube_id in _videos_bloqueados(b):
        return 'Essa música foi bloqueada pelo bar. Escolhe outra. 🙏'
    _nt = _artistas_bloqueados(b)   # 🚫 22/10/26: "Não tocar aqui"
    _vot = _dia_da_votacao()   # 18/10/26 (C3): no domingo, vídeo que entrou no acervo por pedido não conta como curado
    conn = get_pubshow_db()
    curado = conn.execute('SELECT titulo, artista FROM pubshow_videos WHERE youtube_id=? AND ativo=1'
                          + (" AND COALESCE(subcategoria,'')<>'pedido_publico'" if _vot else ''), (youtube_id,)).fetchone()
    _preso = not curado and _em_quarentena(conn, youtube_id)   # 🧹 06/11/26: o oEmbed diz 200 pra vídeo que a TV recusa
    conn.close()
    if curado:
        info['titulo'] = _sem_invisiveis(curado['titulo']).strip()[:80]
        info['karaoke_video'] = _karaoke_video(curado['titulo'], curado['artista'], youtube_id)   # 🎤 18/11/26: o POST decide
        return MSG_NAO_TOCA if _nao_toca(_nt, curado['titulo'], curado['artista']) else ''
    if _preso:
        return MSG_VIDEO_FALHOU
    if not (_youtube_liberado(b) or (karaoke and not _vot)):
        return MSG_SO_ACERVO_ELEICAO if _vot else 'Esse bar só aceita músicas do acervo. Escolhe na lista. 🎵'
    st, _oj = _oembed_status(youtube_id)
    if st == 200 and isinstance(_oj, dict):
        info['titulo'] = _sem_invisiveis(str(_oj.get('title') or '')).strip()[:80]   # 24/10/26: sem invisível (L1)
    if st in (401, 403):
        return 'Esse clipe não toca na TV (o dono do vídeo bloqueou). Escolhe outro. 🙏'
    if st == 404:
        return 'Esse clipe não existe mais. Escolhe outro.'   # 26/10/26: sem a palavra YouTube no celular
    # 🎤 18/11/26: karaokê só pelo cartão 🎤. O título INTEIRO e o canal do oEmbed (o info['titulo'] corta em 80); sem o
    # oEmbed, o que a busca leu (e os ids de karaokê conhecidos). Quem decide é o POST (o cartão 🎤 passa, o resto não)
    _kt, _kc = ((str(_oj.get('title') or ''), str(_oj.get('author_name') or ''))
                if st == 200 and isinstance(_oj, dict) else _titulo_canal_da_busca(youtube_id))
    info['karaoke_video'] = _karaoke_video(_kt, _kc, youtube_id)
    if _nt:
        _tit, _can = ((str(_oj.get('title') or ''), str(_oj.get('author_name') or ''))
                      if st == 200 and isinstance(_oj, dict) else _titulo_canal_da_busca(youtube_id))
        if _nao_toca(_nt, _tit, '', _can):
            return MSG_NAO_TOCA
    return ''


def _precisa_ok(b, tipo):
    """Texto livre de risco (a cantada; o pedido de namoro saiu em 15/11/26) espera o OK do gerente antes de ir pra TV —
    se o bar deixou a moderação ligada (moderar_ok, default 1).
    Trava eleitoral (18/10/26): na véspera e no dia da eleição TODO momento com texto espera o OK,
    mesmo com a moderação desligada (sem auto-OK). Música não muda: o nome dela passa pelo filtro."""
    if tipo in TIPOS_PEDIDO and tipo != 'musica' and tipo not in TIPOS_MUSICA_FILA and _janela_eleitoral():
        return True
    if not TIPOS_PEDIDO.get(tipo, {}).get('ok'):
        return False
    try:
        v = b['moderar_ok'] if 'moderar_ok' in b.keys() else 1
    except Exception:
        v = 1
    return bool(1 if v is None else v)


# ── Filtro de palavrões (16/10/26, B9) ────────────────────────────────────────
# Local, R$ 0, lista CURTA e conservadora: só palavras que não têm sentido inocente. Vale pro nome
# e pra mensagem do celular (o que vai pra TV). Título que vem do acervo/YouTube não passa aqui
# (música de verdade pode ter palavrão no nome). Desliga com PUBSHOW_FILTRO=0.
_PALAVROES = frozenset((
    'porra', 'porras', 'caralho', 'caralhos', 'krl', 'puta', 'putas', 'puto', 'putos', 'putinha',
    'putaria', 'foda', 'fodas', 'fodase', 'foder', 'fuder', 'fodido', 'fodida', 'fudido', 'fudida',
    'cu', 'cuzao', 'cuzinho', 'buceta', 'boceta', 'xoxota', 'xereca', 'piroca', 'punheta',
    'viado', 'viados', 'viadinho', 'corno', 'cornos', 'corna', 'cornudo', 'merda', 'merdas',
    'bosta', 'arrombado', 'arrombada', 'vagabunda', 'vagabundo', 'vadia', 'otario', 'otaria',
    'babaca', 'fdp', 'pqp', 'vsf', 'vtnc', 'tnc',
    'caraio', 'carai', 'krlh', 'xota', 'bct',   # 16/10/26 (crítico C2): variações que passavam
))
_PALAVROES_RAIZ = ('caralh', 'bucet', 'bocet', 'punhet', 'xoxot', 'filhodaput', 'filhadaput',
                   'arrombad', 'tomanocu')   # dentro de UMA palavra ("bucetinha", "arrombadinho")
_LEET = str.maketrans({'0': 'o', '1': 'i', '3': 'e', '4': 'a', '5': 's', '7': 't', '@': 'a', '$': 's'})


def _sem_repeticao(s):
    return re.sub(r'(.)\1+', r'\1', s)


_PALAVROES_N = frozenset(_sem_repeticao(p) for p in _PALAVROES)
_PALAVROES_RAIZ_N = tuple(_sem_repeticao(r) for r in _PALAVROES_RAIZ)


def _filtro_ligado():
    return os.environ.get('PUBSHOW_FILTRO', '1').strip() != '0'


# 24/10/26 (pente fino F3-2): caractere invisível furava o filtro. O U+202E ("inverte o texto") fazia a TV desenhar
# "Lula 13" com o filtro lendo "31 aluL", e o espaço de largura zero partia o palavrão em dois. Sai na entrada, antes
# do filtro, e a TV mostra o que o filtro leu. Ficam o "junta emoji" (U+200D) e o seletor (U+FE0F): emoji de família e
# coração seguem inteiros. Revisor do L1: o braille vazio (U+2800) e a quebra de linha (U+2028/2029) também saem.
_INVISIVEIS = re.compile('[\u00ad\u034f\u061c\u115f\u1160\u180e\u200b\u200c\u200e\u200f\u2028\u2029\u202a-\u202e'
                         '\u2060-\u2064\u2066-\u206f\u2800\u3164\ufeff\uffa0]')


def _sem_invisiveis(texto):
    return _INVISIVEIS.sub('', texto or '')


def _tem_palavrao(texto):
    """True se o texto tem palavrão da lista (sem acento, sem maiúscula, 'p0rr4' = 'porra', 'porrraaa' = 'porra')."""
    if not texto or not _filtro_ligado():
        return False
    import unicodedata
    t = unicodedata.normalize('NFKD', str(texto).lower())
    # o invisível que fica no texto ("junta emoji", seletor de emoji) não parte o palavrão (24/10/26, F3-2),
    # igual ao filtro de política
    t = ''.join(c for c in t if not unicodedata.combining(c)
                and unicodedata.category(c) not in ('Mn', 'Me', 'Cf')).translate(_LEET)
    # letras soltas separadas por espaço/ponto viram 1 palavra: "p o r r a", "P.O.R.R.A" → "porra" (16/10/26, C2)
    t = re.sub(r'(?<![a-z])(?:[a-z][\s.\-_*]+){2,}[a-z](?![a-z])', lambda m: re.sub(r'[^a-z]', '', m.group()), t)
    t = _sem_repeticao(t)
    palavras = re.findall(r'[a-z]+', t)
    return any(p in _PALAVROES_N or any(r in p for r in _PALAVROES_RAIZ_N) for p in palavras)


# ── Trava eleitoral (18/10/26, pente fino CEL-3; Lote E aprovado pelo Diogo em 16/10) ───────────────
# 2º turno = domingo 25/10/2026, Flávio Bolsonaro (PL, 22) × Lula (PT, 13): conferido no TSE (notícia de 05/10).
# Governador só em AC, AM, DF, RN, ES e TO (TSE, 14/10); SC não tem. Lei 9.504: art. 37 §4º (bar é bem de uso
# comum: multa) e art. 39 §5º (no dia da eleição: crime).
# 1) Filtro de política, link e telefone: SEMPRE ligado (PUBSHOW_FILTRO=0 desliga junto com o de palavrão, nunca
#    na janela). Vale pro nome, o recado, o remetente, o texto junto como sai na TV, o título da música e a rotação.
#    Palavra ambígua só barra junto de um 2º sinal: "Lula Molusco", "Coração Partido", "Flávio da 22", "22 anos" e
#    "Vai dar PT" passam; "Lula 13", "Flávio presidente", "vota no 22" não.
# 2) Janela eleitoral (véspera + dia, horário de Brasília; o Railway roda em UTC): todo momento com texto espera o
#    OK do gerente (_precisa_ok) e o filtro fica estrito ("Lula" sozinho barra). Itens M1-M3 e A2 do verificador
#    adversarial de 18/10. Datas na env PUBSHOW_DIAS_ELEICAO (AAAA-MM-DD ou DD/MM/AAAA; vazia ou 0 desliga a janela).
# 3) Dia da votação (o último dia da janela, domingo 25): só toca o acervo curado (sem YouTube e sem vídeo que entrou
#    por pedido) e o nome da música não aparece na TV (C1-C3 do verificador). Diogo, 19/10: no sábado o YouTube e o
#    nome seguem como sempre.
_DIAS_ELEICAO_PADRAO = '2026-10-24,2026-10-25'
MSG_POLITICA = '🗳️ Política não aparece na TV (lei eleitoral). Troca o nome ou a mensagem. 🙏'
MSG_POLITICA_MUSICA = '🗳️ Política não toca aqui (lei eleitoral). Escolhe outra música. 🙏'
MSG_LINK_FONE = 'Sem link e sem telefone na TV, beleza? 🙏 Troca o nome ou a mensagem.'
MSG_SO_ACERVO_ELEICAO = '🗳️ Hoje é dia de eleição: só as músicas do acervo do bar. Escolhe na lista. 🎵'
_DIAS_ELEICAO_AVISADO = []


def _ler_datas(raw):
    dias = set()
    for d in re.split(r'[,;\s]+', raw.strip()):
        for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
            try:
                dias.add(datetime.strptime(d, fmt).date())
                break
            except ValueError:
                pass
    return dias


def _dias_eleicao():
    raw = os.environ.get('PUBSHOW_DIAS_ELEICAO', _DIAS_ELEICAO_PADRAO)
    if raw.strip().lower() in ('', '0', 'nao', 'não', 'desligado'):
        return set()   # janela desligada (a bateria de testes roda com a env vazia)
    dias = _ler_datas(raw)
    if not dias:   # M2: env preenchida errada não desliga a trava em silêncio
        if raw not in _DIAS_ELEICAO_AVISADO:
            _DIAS_ELEICAO_AVISADO.append(raw)
            log.error('[PUBSHOW] PUBSHOW_DIAS_ELEICAO=%r sem data válida: usando %s', raw, _DIAS_ELEICAO_PADRAO)
        dias = _ler_datas(_DIAS_ELEICAO_PADRAO)
    return dias


def _janela_eleitoral(agora_utc=None):
    """True na véspera e no dia da eleição, no horário de Brasília (UTC-3, sem horário de verão)."""
    return ((agora_utc or datetime.utcnow()) - timedelta(hours=3)).date() in _dias_eleicao()


def _dia_da_votacao(agora_utc=None):
    """True só no último dia de cada janela (o domingo da votação), no horário de Brasília."""
    d = ((agora_utc or datetime.utcnow()) - timedelta(hours=3)).date()
    dias = _dias_eleicao()
    return d in dias and d + timedelta(days=1) not in dias


def _inicio_janela_utc():
    """00:00 de Brasília do 1º dia da janela em curso, em UTC no formato do banco (created_at)."""
    dias = _dias_eleicao()
    d = (datetime.utcnow() - timedelta(hours=3)).date()
    while d - timedelta(days=1) in dias:
        d -= timedelta(days=1)
    return (datetime(d.year, d.month, d.day) + timedelta(hours=3)).strftime('%Y-%m-%d %H:%M:%S')


# letra disfarçada que o NFKC não desfaz: russo, grego e as "miúdas" dos geradores de fonte
_LETRA_DISFARCADA = str.maketrans({
    'а': 'a', 'о': 'o', 'е': 'e', 'р': 'p', 'с': 'c', 'у': 'y', 'х': 'x', 'к': 'k', 'м': 'm', 'т': 't', 'і': 'i',
    'л': 'l', 'ѕ': 's', 'ο': 'o', 'α': 'a', 'ι': 'i', 'ρ': 'p', 'ν': 'v', 'ᴀ': 'a', 'ʙ': 'b', 'ᴄ': 'c', 'ᴅ': 'd',
    'ᴇ': 'e', 'ꜰ': 'f', 'ɢ': 'g', 'ʜ': 'h', 'ɪ': 'i', 'ᴊ': 'j', 'ᴋ': 'k', 'ʟ': 'l', 'ᴍ': 'm', 'ɴ': 'n', 'ᴏ': 'o',
    'ᴘ': 'p', 'ʀ': 'r', 'ꜱ': 's', 'ᴛ': 't', 'ᴜ': 'u', 'ᴠ': 'v', 'ᴡ': 'w', 'ʏ': 'y', 'ᴢ': 'z'})
def _pol_lista(*palavras):
    """As palavras do texto passam por _sem_repeticao ("nosso" → "noso"): a lista passa pela mesma regra."""
    return frozenset(_sem_repeticao(p) for p in palavras)


_POL_FORTE = _pol_lista('bolsonaro', 'bolsonarista', 'bolsonaristas', 'bolsominion', 'bolsominions', 'bozonaro',
                        'petista', 'petistas', 'petralha', 'petralhas', 'lulista', 'lulistas', 'lulopetista', 'fazol',
                        'fazoele', 'lulala', 'lulalivre', 'foralula', 'forabolsonaro', 'lulapresidente',
                        'flaviopresidente')
_POL_RAIZ = ('bolsonar', 'bolsonaz', 'bolsomin', 'petralh', 'lulopet', 'luladr')   # dentro de 1 palavra ou de 2 juntas
# nome → número da chapa: sozinho NÃO barra, e com o número do outro também não ("Flávio 13" é só um Flávio)
_POL_NOME = {_sem_repeticao(k): v for k, v in (('lula', '13'), ('alckmin', '13'), ('inacio', '13'), ('molusco', '13'),
                                               ('flavio', '22'), ('messias', '22'), ('capitao', '22'), ('bozo', '22'))}
_POL_NOME_ESTRITO = _pol_lista('lula', 'alckmin')   # na janela barra sozinho ("Flávio" é nome comum: nunca)
_POL_NUM = frozenset(('13', '22'))
_POL_CARGO = _pol_lista('presidente', 'presidencia', 'governador', 'senador', 'deputado', 'candidato', 'candidata',
                        'eleicao', 'eleicoes', 'eleito', 'eleita', 'reeleicao', 'reeleito', 'turno', 'urna', 'urnas',
                        'campanha', 'partido', 'jingle', 'mito', 'pt', 'pl')   # + nome ou número
_POL_CARGO_CLUBE = _pol_lista('presidente', 'presidencia', 'governador')   # "presidente do motoclube" não é política
_POL_VOTO = _pol_lista('vota', 'vote', 'votem', 'votar', 'voto', 'votei', 'votando', 'neles')   # + nome ou número
_POL_URNA = _pol_lista('aperta', 'aperte', 'apertem', 'digita', 'digite', 'confirma', 'confirme', 'confirmem',
                       'vai', 'fecha', 'fechado', 'fechamos')   # só + número ("Vai de 22", "Fecha com o 13")
_POL_LIGA = _pol_lista('o', 'a', 'no', 'na', 'em', 'pro', 'pra', 'de', 'do', 'da', 'e', 'eh', 'n', 'numero', 'num', 'nr',
                       'nosso', 'nossa', 'meu', 'minha', 'seu', 'sua', 'teu', 'tua')
# "13"/"22" que é mesa ("Flávio da 22"), idade, hora, preço ou data não é número de candidato
_POL_NUM_NEUTRO_ANTES = _pol_lista('mesa', 'mesas', 'casa', 'apto', 'ap', 'quarto', 'camisa', 'sala', 'box', 'dia',
                                   'as', 'ate', 'da', 'na')
_POL_NUM_NEUTRO_DEPOIS = _pol_lista('anos', 'ano', 'aninhos', 'primaveras', 'reais', 'real', 'pila', 'conto', 'contos',
                                    'cerveja', 'cervejas', 'chopp', 'chopps', 'chope', 'litros', 'min', 'minutos', 'h',
                                    'hs', 'horas', 'pessoas', 'km', 'kg', 'mesas', 'meses', 'dias')
_MESES = _pol_lista('janeiro', 'fevereiro', 'marco', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
                    'outubro', 'novembro', 'dezembro')
_POL_FRASES = re.compile(r'\bfaz o (?:l|ele)\b|\blula la\b|\blula livre\b|\bfora (?:lula|flavio|bolsonaro|alckmin|pt|pl)\b'
                         r'|\bpartido (?:liberal|dos trabalhadores)\b|\bnove dedos\b')
_POL_HASHTAG = re.compile(r'#\s*(?:lula|alckmin|fora\s*(?:lula|flavio|bolsonaro|pt|pl)|flavio\s*(?:presidente|22)'
                          r'|eles?\s*(?:nao|sim))')
_POL_PAR = ({'num', 'nome'}, {'num', 'cargo'}, {'num', 'voto'}, {'num', 'urna'}, {'nome', 'cargo'}, {'nome', 'voto'})


def _pol_normalizar(texto):
    import unicodedata
    t = unicodedata.normalize('NFKC', str(texto)).lower().translate(_LETRA_DISFARCADA)
    if any(ord(ch) >= 0x1F130 for ch in t):   # 🅱🅾🅻 e letra de bandeira viram letra
        t = ''.join(next((chr(97 + ord(ch) - i) for i in (0x1F130, 0x1F150, 0x1F170, 0x1F1E6) if i <= ord(ch) < i + 26), ch)
                    for ch in t)
    t = unicodedata.normalize('NFKD', t)
    # some acento, letra invisível (espaço de largura zero, hífen invisível) e o "⃣" do emoji de número: "2️⃣2️⃣" = 22
    t = ''.join(ch for ch in t if unicodedata.category(ch) not in ('Mn', 'Me', 'Cf'))
    t = re.sub(r'\bvinte e dois\b', '22', re.sub(r'\btreze\b', '13', t))
    t = re.sub(r'(?<![\d,])(\d)[\s.\-]+(\d)(?![\d,])', r'\1\2', t)   # "Vota 1 3", "Aperta 1-3" = 13
    # letras soltas viram 1 palavra: "B O L S O N A R O", "L.U.L.A" (igual ao filtro de palavrão)
    return re.sub(r'(?<![a-z0-9])(?:[a-z][\s.\-_*]+){2,}[a-z](?![a-z0-9])', lambda m: re.sub(r'[^a-z]', '', m.group()), t)


def _pol_palavras(t):
    """Palavras e números separados: "lula13" → lula 13; "b0ls0nar0" e "lul4" → bolsonaro, lula; "22h" → 22 h."""
    out = []
    for tok in re.findall(r'[a-z0-9@$]+', re.sub(r'(?<![a-z0-9])@', ' ', t)):   # "@lula13" = lula 13
        if not re.fullmatch(r'[a-z]+\d{2,}|\d+[a-z]+', tok) and re.search(r'[a-z@$]', tok):
            tok = tok.translate(_LEET)
        out.extend(p if p.isdigit() else _sem_repeticao(p) for p in re.findall(r'[a-z]+|\d+', tok))
    return out


def _tem_politica(texto, estrito=False):
    """True se o texto (nome, recado, título) é propaganda política. estrito = janela eleitoral."""
    if not texto or (not estrito and not _filtro_ligado()):
        return False
    t = _pol_normalizar(texto)
    ps = _pol_palavras(t)
    if any(p in _POL_FORTE or any(r in p for r in _POL_RAIZ) for p in ps):
        return True
    if any(r in a + b for a, b in zip(ps, ps[1:]) for r in _POL_RAIZ):   # "Bolso naro", "BOLSO-NARO"
        return True
    if estrito and any(p in _POL_NOME_ESTRITO for p in ps):
        return True
    junto = ' '.join(ps)
    if _POL_FRASES.search(junto) or _POL_HASHTAG.search(t):
        return True
    if 'jingle' in ps and not any(p.startswith('bel') or p == 'jangle' for p in ps):   # "Jingle Bells" passa
        return True
    papeis = []   # (papel, número) de cada palavra que conta, pulando as de ligação ("vota NO NOSSO 22" = vota 22)
    for i, p in enumerate(ps):
        if p in _POL_LIGA:
            continue
        prox = ps[i + 1] if i + 1 < len(ps) else ''
        if p in _POL_NUM:
            neutro = ((i > 0 and ps[i - 1] in _POL_NUM_NEUTRO_ANTES) or prox in _POL_NUM_NEUTRO_DEPOIS
                      or (prox == 'de' and i + 2 < len(ps) and ps[i + 2] in _MESES))   # "13 de outubro"
            papeis.append(None if neutro else ('num', p))
        elif p in _POL_NOME:
            papeis.append(('nome', _POL_NOME[p]))
        elif p in _POL_CARGO_CLUBE and prox in ('do', 'da') and ps[i + 2:i + 3] != ['brasil']:
            papeis.append(None)   # "Flávio, presidente do motoclube"
        else:
            r = ('cargo' if p in _POL_CARGO else 'voto' if p in _POL_VOTO else 'urna' if p in _POL_URNA else None)
            papeis.append((r, None) if r else None)

    def _par(a, b):
        if not a or not b or {a[0], b[0]} not in _POL_PAR:
            return False
        return a[1] == b[1] if {a[0], b[0]} == {'num', 'nome'} else True

    if any(_par(a, b) for a, b in zip(papeis, papeis[1:])):
        return True
    if ' dia 25 ' in f' {junto} ' and any(a and a[0] == 'num' for a in papeis):   # "Dia 25 é 13"
        return True
    # verbo de voto chega no número com 1 palavra no meio: "vote consciente 22", "bora votar galera 13"
    return any(a and c and a[0] in ('voto', 'urna') and c[0] == 'num' for a, c in zip(papeis, papeis[2:]))


def _texto_politico(*campos):
    """Cada campo e o texto junto, como a TV mostra (A2: "Ana" + "Aperta o" + "de 13" separados passavam)."""
    est = _janela_eleitoral()
    return any(_tem_politica(x, est) for x in (*campos, ' '.join(c for c in campos if c)))


_FONE = re.compile(r'(?<!\d)(?:\+?\s?55[\s.\-]?)?\(?\d{2}\)?[\s.\-/_]?9?\d{4}[\s.\-/_]?\d{4}(?!\d)'   # com DDD
                   r'|(?<!\d)9\d{4}[\s.\-/_]?\d{4}(?!\d)')                                       # celular sem DDD


def _tem_link_ou_fone(texto):
    """Link (http, www, algo.com) ou telefone (celular de 9 dígitos, ou com DDD) no que vai pra TV.
    "1994 - 2024 - 30 anos" e "mesas 10 11 12 13" não são telefone (M3 do verificador)."""
    if not texto or not _filtro_ligado():
        return False
    t = _pol_normalizar(texto)
    return bool(re.search(r'https?:|www\.|\b[a-z0-9-]{2,}\.(?:com|net|org|io|me|ly|gl|app|xyz|site|online|info|tv|link'
                          r'|bet|vip)\b|\b[a-z0-9-]{2,}\.br\b', t) or _FONE.search(t))


def _categoria_do_bar(b):
    """Categoria do pedido = canal que está no ar no bar, lida no SERVIDOR (16/10/26, D3V-03).
    Antes vinha do formulário; canal-lista (ex.: Sport Mix) vira a 1ª categoria dele."""
    if (b['canal_atual'] or '') == 'variado':
        return 'variado'   # VDC-05 (16/10/26): categoria neutra (antes virava 'rock' e sujava o Rock dos outros bares)
    c = CANAIS.get(b['canal_atual'] or '') or CANAIS['rock']
    cat = c.get('cat')
    if isinstance(cat, (list, tuple)):
        cat = cat[0] if cat else 'rock'
    return cat if cat in CANAIS else 'rock'


def _status_apos_pix(conn, pedido_id):
    """Pedido pago: vai direto pra fila ('pendente') ou pra fila de OK do gerente ('aguardando_ok')."""
    row = conn.execute('SELECT tipo, business_id FROM pubshow_pedidos WHERE id=?', (pedido_id,)).fetchone()
    if not row:
        return 'pendente'
    if row['tipo'] == 'donate_sistema':
        return 'sistema'   # 27/10/26 (D6): fora de STATUS_PAGOS = fora de soma, repasse, fila e TV; só o admin vê
    if row['tipo'] in TIPOS_MUSICA_FILA:
        # 🎤 09/11/26 (V2b): a fila é misturada; o ⚡ que entra muda o "entra em Nº" do cantor (cache de 3 a 5 s, só memória)
        _karaoke_cache_limpar(row['business_id'])
    if _K.pix_bares() and row['tipo'] == 'musica_externa':
        _kst = _karaoke_status_pago(conn, pedido_id, row['business_id'])   # 🎤 03/11/26 (V2a): None = não é linha paga
        if _kst:
            return _kst
    b = conn.execute('SELECT moderar_ok FROM pubshow_businesses WHERE id=?', (row['business_id'],)).fetchone()
    return 'aguardando_ok' if (b and _precisa_ok(b, row['tipo'])) else 'pendente'


def _hora_pix_utc(h):
    """🔢 23/11/26: o 'horario' do PIX na Efí (RFC 3339 do BCB: '2026-11-23T00:04:05.123Z' ou '...-03:00') em UTC
    'AAAA-MM-DD HH:MM:SS', o formato do created_at. Sem fuso = UTC (como o pubshow_pay._parse). None se não der."""
    m = re.match(r'\s*(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?\s*$',
                 str(h or ''), re.I)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1) + ' ' + m.group(2), '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None
    o = (m.group(3) or 'Z').upper().replace(':', '')
    if o != 'Z':
        dt -= (1 if o[0] == '+' else -1) * timedelta(hours=int(o[1:3]), minutes=int(o[3:5]))
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def _vez_pelo_pix(conn, pid, hora_pix=None, cobranca_id=None):
    """🔢 23/11/26 (Diogo: "quem pagou primeiro vai 1"; pedidos22/ordem/trocas_ordem_srv.py): o ⚡ furar e o 👑 vip
    entram na fila na hora do PIX, não na hora em que o QR foi aberto. created_at = a hora do PIX no banco quando o
    caminho a tem (Efí: hora_pix da consulta na ponte; o pix_horario da cobrança cobranca_id no split), presa entre a
    hora do QR e a da confirmação; senão a confirmação (pago_em: webhook do Asaas, painel do dono); sem pago_em (o "já
    paguei" sem gateway): agora. O "PIX caiu" do admin NÃO chama: lá a confirmação é atrasada por definição e fica a
    hora do QR. Chamar logo depois do UPDATE de status da confirmação, na transação de quem chama (sem commit), só
    quando a linha acabou de sair do aguardando_pix. Só mexe em ⚡/👑 pendente/aguardando_ok: PIX tardio (recusada)
    fica como está. O cantor pago tem o _karaoke_pos_pix. Volta 1 se mexeu; erro = 0 e a hora do QR (a confirmação
    nunca cai)."""
    try:
        if not hora_pix and cobranca_id:
            try:
                r = conn.execute('SELECT pix_horario FROM pubshow_pay_cobrancas WHERE id=?', (cobranca_id,)).fetchone()
                hora_pix = r[0] if r else None
            except sqlite3.Error as ex:
                log.warning('[PUBSHOW] ordem pelo PIX: pedido #%s sem a hora do PIX da Efí (vai a confirmação): %s',
                            pid, ex)
        h = _hora_pix_utc(hora_pix)
        conf = "COALESCE(NULLIF(TRIM(pago_em),''), datetime('now'))"
        vez = f"MAX(COALESCE(created_at,''), MIN(?, {conf}))" if h else conf
        n = conn.execute(f"UPDATE pubshow_pedidos SET created_at={vez} "
                         "WHERE id=? AND tipo IN ('flash','vip') AND status IN ('pendente','aguardando_ok')",
                         (h, pid) if h else (pid,)).rowcount
        if n:
            r = conn.execute('SELECT business_id FROM pubshow_pedidos WHERE id=?', (pid,)).fetchone()
            if r:
                _karaoke_cache_limpar(r[0])   # a ordem do karaokê (3 a 5 s, só memória) muda junto
        return n
    except Exception as ex:
        log.warning('[PUBSHOW] ordem pelo PIX: pedido #%s fica na hora do QR: %s', pid, ex)
        return 0


def _tipos_config(b=None):
    """Tipos que o gerente vê nas configurações (sem os ocultos do cliente). ⏩ Pular a espera (20/10/26): só no
    painel do bar que cobra pela Efí (sem o bar, fica de fora). 27/10/26 (D6): o Donate para o sistema nunca."""
    return {k: v for k, v in TIPOS_PEDIDO.items()
            if k not in TIPOS_OCULTOS and (k != 'pular_espera' or (b is not None and _pular_espera_para(b)))
            and (k != 'garcom' or (b is not None and _garcom_para(b)))   # 🙋 15/11/26: idem, só na Efí
            and (k != 'vip' or (b is not None and _super_para(b)))   # 🚀 23/11/26: idem, só com PIX automático
            and k != 'donate_sistema'}


def _happy_hour_desconto(b):
    """Retorna o percentual de desconto ativo no momento (0 se não há happy hour).
    17/10/26 (decisão 2 do Diogo): SEM happy hour — preço fixo. Sempre 0; o happy_hour_json que já está no banco
    fica guardado (rollback não perde nada), mas não desconta mais nada e o card saiu do painel."""
    return 0
    import json as _json
    try:
        hh = _json.loads(b['happy_hour_json'] or 'null')
    except Exception:
        return 0
    if not hh or not isinstance(hh, dict) or hh.get('ativo') is False:
        return 0   # VDC-03 (16/10/26): desligado guarda a configuração com 'ativo': False (pra poder religar)
    agora = datetime.now()
    hora_str = agora.strftime('%H:%M')
    wd = agora.weekday()  # 0=segunda … 6=domingo
    # Converte domingo: Python usa 6, mas UI usa 0 pra domingo — normaliza para 0-6 (0=Dom)
    wd_ui = (wd + 1) % 7  # 0=Dom, 1=Seg … 6=Sáb
    dias = hh.get('dias', [0, 1, 2, 3, 4, 5, 6])
    if wd_ui not in dias:
        return 0
    ini = hh.get('ini', '00:00')
    fim = hh.get('fim', '23:59')
    if ini <= hora_str <= fim:
        return int(hh.get('desconto', 0))
    return 0


# 06/11/26 (Diogo: "esse final de semana a gente baixar os precos ... pra ver se sai algo novo"): preço de lançamento só
# no Garage e no demo. Total no PIX; acaba domingo 08/11/26 às 08:00 de Brasília e daí o código fica inerte.
PROMO_FDS_BARES = ('QHUK7J4V', 'CC4TN7PG')
PROMO_FDS_TOTAL = {'parabens': 10.00, 'brinde': 5.00}
PROMO_FDS_FIM_UTC = datetime(2026, 11, 8, 11, 0, 0)


def _promo_fds_valendo(b, agora_utc=None):
    try:
        return b['code'] in PROMO_FDS_BARES and (agora_utc or datetime.utcnow()) < PROMO_FDS_FIM_UTC
    except Exception:   # bar sem code, sqlite3.Row ou dict: nunca derruba cobrança, cai na tabela
        return False


def _precos_do_bar(b):
    """Retorna preços customizados + Happy Hour aplicado."""
    import json
    try:
        custom = json.loads(b['precos_custom'] or '{}')
    except Exception:
        custom = {}
    desconto_pct = _happy_hour_desconto(b)
    _ponte = _ponte_efi_para(b)   # ponte Efí: furar a fila R$4 (27/10/26) e ⏩ R$1 (+ R$1 do app); no split o item da tabela
    _piso = _piso_do_bar(b)
    teto = _preco_teto(b)   # Lote D A4 (16/10/26): R$ 50 no modo Efí, também pros preços JÁ salvos; None no Asaas
    tipos = {}
    for k, v in TIPOS_PEDIDO.items():
        t = dict(v)
        if k == 'pular_espera':
            # preço fixo (20/10/26): R$ 2 no total, sem preço do bar, teto ou happy hour ("só mantém os preços")
            if _ponte:
                t['preco'] = PRECO_PULAR_EFI
            # 🎵 07/12/26 (leva32, Diogo 01/12): no FREE o ⏩ não é mais a música de R$ 1 (segue oculto, catálogo)
            tipos[k] = t
            continue
        if k == 'garcom':
            # 🙋 16/11/26: R$ 1,40 no TOTAL, fixo (sem preço do bar, teto ou happy hour), na ponte e no split: o item é o
            # total menos a taxa do PIX deste bar (_preco_garcom). Sem preço que feche, o bar nem oferece (_garcom_para).
            # Bar sem Efí não tem 🙋: fica o preço da tabela (como todo tipo que ele não vende)
            if _ponte or _efi_para(b):
                _pg = _preco_garcom(b)
                if _pg is not None:
                    t['preco'] = _pg
            tipos[k] = t
            continue
        if k in PRECO_TOTAL_FIXO:
            # 💲 23/11/26: TOTAL fixo no PIX (PRECO_TOTAL_FIXO) em toda rota: o item é o total menos a taxa deste bar, sem
            # preço salvo, teto, piso ou happy hour (como o 🙋). Taxa que não cabe no total = a tabela, como antes
            _pf = _preco_total_fixo(b, k)
            if _pf is not None:
                t['preco'] = _pf
                t['total_fixo'] = True
                tipos[k] = t
                continue
        if _ponte and k == 'flash':
            t['preco'] = PRECO_FLASH_EFI
        if k in custom:
            # piso R$5 (decisão 12/09/26: "grátis ou a partir de 5,00" — abaixo disso a taxa do PIX come o pedido)
            # 27/10/26 (D1): o furar nunca abaixo de R$ 4 + R$ 1 = R$ 5 (custom antigo de R$ 3 da ponte)
            t['preco'] = max(float(custom[k]), _piso, PRECO_FLASH_EFI if k == 'flash' else 0)
        if teto is not None and t['preco'] > teto:
            t['preco'] = teto
        if k in TIPOS_SEMPRE_GRATIS:
            t['preco'] = 0.0          # decisão 11/09/26: pedir música é grátis em TODO bar, custom não sobrepõe
            tipos[k] = t
            continue
        if desconto_pct > 0 and k not in TIPOS_EQUIPE and k not in TIPOS_DONATE:   # gorjeta/donate: o cliente escolhe o valor
            preco_original = t['preco']
            # piso R$5 vale também no happy hour (15/10/26): o desconto nunca deixa abaixo do piso
            preco_hh = max(PIX_PISO_PRECO, round(preco_original * (1 - desconto_pct / 100), 2))
            if preco_hh < preco_original:
                t['preco'] = preco_hh
                t['preco_original'] = preco_original
                t['happy_hour'] = True
        tipos[k] = t
    try:
        if _promo_fds_valendo(b):
            for k, total in PROMO_FDS_TOTAL.items():
                _tx = _taxa_pix_bar(b, k)
                # celular, TV e painel somam a taxa do furar: taxa diferente não entra, para o número nunca divergir do PIX
                if k in tipos and _tx == _taxa_pix_bar(b, 'flash'):
                    _novo = max(round(total - _tx, 2), _piso)
                    if _novo < tipos[k]['preco']:   # só baixa: preço salvo menor continua menor
                        tipos[k]['preco'] = _novo
                        tipos[k]['promo_fds'] = True
    except Exception as ex:
        log.warning('[PUBSHOW] preço de lançamento: %s', ex)
    return tipos, desconto_pct


def _promo_fds_do_painel(b):
    # 06/11/26: só a tela do painel. Preço sujo no banco não pode tirar o painel do ar, e fora da promoção nem chama
    if not _promo_fds_valendo(b):
        return {}
    try:
        return {k: v['preco'] for k, v in _precos_do_bar(b)[0].items() if v.get('promo_fds')}
    except Exception as ex:
        log.warning('[PUBSHOW] preço de lançamento no painel: %s', ex)
        return {}


def _hh_maior_desconto(precos, visiveis):
    """Maior desconto REAL (%, arredondado pra baixo) entre os cards que o cliente vê (15/10/26).
    Com o piso de R$ 5, o % configurado no painel não vale pra todo item: o banner diz só o que é verdade (CDC)."""
    maior = 0
    for k, t in precos.items():
        if k in visiveis and t.get('happy_hour') and t.get('preco_original'):
            maior = max(maior, int(round((1 - t['preco'] / t['preco_original']) * 100, 2)))
    return maior


def _limite_atingido(b, ip):
    """Verifica se o IP já atingiu o limite de pedidos na última hora."""
    limite = b['limite_pedidos_hora'] or 10
    if limite <= 0:
        return False
    conn = get_pubshow_db()
    try:
        count = conn.execute(
            '''SELECT COUNT(*) FROM pubshow_pedidos
               WHERE business_id=? AND ip_cliente=?
               AND created_at >= datetime("now", "-1 hours")''',
            (b['id'], ip)
        ).fetchone()[0]
        return count >= limite
    except Exception:
        return False  # em caso de erro, não bloqueia o pedido
    finally:
        conn.close()  # A4 fix: sempre fecha a conexão

# Música GRÁTIS: 1 a cada N minutos por CELULAR (16/10/26, Diogo). Pago (furar a fila, momentos) = sem esse limite.
# Só vale quando o celular mandou o client_id (ip_cliente com '#'): sem ele, no Wi-Fi do bar todo mundo tem o
# mesmo IP e a trava pegaria a mesa vizinha. 0 desliga (env PUBSHOW_GRATIS_INTERVALO_MIN).
# 20/10/26 (pedido do Garage): 20 → 8 min. 23/10/26 (Diogo): 8 → 11 min.
try:
    GRATIS_INTERVALO_MIN = max(0, int(os.environ.get('PUBSHOW_GRATIS_INTERVALO_MIN', '11') or 0))
except (TypeError, ValueError):
    GRATIS_INTERVALO_MIN = 11


def _gratis_espera_min(b, ip):
    """Minutos que este celular ainda espera pra pedir outra música grátis (0 = pode pedir agora).
    🎤 09/11/26 (V2b): a vez paga no karaokê (karaoke_pago=1, também 'musica_externa') não conta: quem pagou R$ 3 pra
    cantar não perde a grátis dele."""
    if GRATIS_INTERVALO_MIN <= 0 or '#' not in (ip or ''):
        return 0
    conn = get_pubshow_db()
    try:
        marcas = ','.join('?' * len(TIPOS_SEMPRE_GRATIS))
        row = conn.execute(
            f"""SELECT (julianday(created_at) - julianday('now')) * 1440 + ? AS falta
                FROM pubshow_pedidos
                WHERE business_id=? AND ip_cliente=? AND tipo IN ({marcas})
                  AND status <> 'recusado' AND COALESCE(karaoke_pago,0)=0
                  AND created_at >= datetime('now', ?)
                ORDER BY created_at DESC LIMIT 1""",
            (GRATIS_INTERVALO_MIN, b['id'], ip, *TIPOS_SEMPRE_GRATIS, f'-{GRATIS_INTERVALO_MIN} minutes')
        ).fetchone()
        if not row or row[0] is None or row[0] <= 0:
            return 0
        return max(1, int(-(-row[0] // 1)))   # arredonda pra cima
    except Exception:
        return 0   # em erro, não bloqueia
    finally:
        conn.close()


TIPOS_MUSICA_FILA = ('musica_especifica', 'musica_externa', 'flash', 'vip', 'pular_espera')   # + ⏩ (20/10/26)
# 🎂 30/11/26 (leva30): a música escolhida num momento pago que ainda não ganhou a linha ⚡ dela (o 🎂 só a solta depois
# de passar na TV; a 😏 depois do OK do dono) já conta como "na fila": outro cliente que pede a MESMA ouviria 2 vezes.
# O PIX aberto do momento não conta (o mesmo celular reabre o mesmo PIX, crítico C2)
_SQL_MUSICA_DO_MOMENTO = ("SELECT musica_yt FROM pubshow_pedidos WHERE business_id=? AND musica_yt IN ({ph}) "
                          "AND tipo IN ('parabens','dedicatoria','brinde','cantada','salve') "
                          "AND status IN ('pendente','aguardando_ok') AND created_at >= datetime('now','-1 day')")


def _musica_na_fila(b, youtube_id, ip_cliente=None, tipo=None, nome=None):
    """True se esta música (youtube_id) já está na fila do bar — pendente, ou com PIX sendo pago agora
    (16/10/26, Diogo: cliente pedindo a mesma música várias vezes).
    Junção 17/10/26: o PIX aberto do PRÓPRIO celular (ip_cliente com o client_id) não conta — o mesmo pedido
    reenviado (voltou do banco, tocou 2x) reabre o MESMO PIX (crítico C2) em vez de dizer "já está na fila"."""
    yid = (youtube_id or '').strip()
    if not yid:
        return False
    conn = get_pubshow_db()
    try:
        marcas = ','.join('?' * len(TIPOS_MUSICA_FILA))
        # verificador (17/10/26, F3): só o MESMO pedido (mesmo celular, tipo e nome) fica de fora; outro tipo ou outro
        # nome do mesmo celular com a mesma música é recusado, como na produção (1dd1c74)
        _proprio = ("AND NOT (ip_cliente=? AND tipo=? AND COALESCE(nome_cliente,'')=?)"
                    if (ip_cliente and '#' in ip_cliente and tipo) else '')
        row = conn.execute(
            f"""SELECT 1 FROM pubshow_pedidos
                WHERE business_id=? AND youtube_id=? AND tipo IN ({marcas})
                  AND (status='pendente'
                       OR (status='aguardando_pix' AND created_at >= datetime('now', '-15 minutes') {_proprio}))
                LIMIT 1""",
            (b['id'], yid, *TIPOS_MUSICA_FILA, *((ip_cliente, tipo, nome or '') if _proprio else ()))
        ).fetchone()
        if not row:   # 🎂 30/11/26: a do momento que ainda não soltou a linha dela
            row = conn.execute(_SQL_MUSICA_DO_MOMENTO.format(ph='?') + ' LIMIT 1', (b['id'], yid)).fetchone()
        return bool(row)
    except Exception:
        return False   # em erro, não bloqueia
    finally:
        conn.close()



# 🚀 23/11/26 (Diogo: "Sim, assim"; pedidos22/super/trocas_super_srv.py): o Super fura fila é o tipo 'vip' de sempre
# (grupo 1 da fila: toca logo depois da música que está tocando, na frente de todo ⚡; entre dois, quem pagou primeiro,
# _vez_pelo_pix). Teto ANTES do PIX: SUPER_MAX_CEL esperando por celular e SUPER_MAX_BAR esperando no bar. Esperando =
# pago e ainda não começou a tocar (pendente/aguardando_ok da noite) + o PIX aberto do super há menos de 15 min com QR
# (sem ele, 4 pessoas abrem o QR juntas e a 4ª paga por cima do teto). PIX que cai depois disso entra assim mesmo (pago
# nunca é recusado). O ⚡ não tem teto: quem protege a grátis é a trava, e o super conta nela como pago.
SUPER_MAX_BAR = 3
SUPER_MAX_CEL = 1


def _super_para(b):
    """🚀 O super só existe com PIX automático (Asaas, ponte ou split): a vez dele é a hora do PIX, que confirma sozinho.
    Sem gateway (PIX manual do bar ou bar grátis) ele some do celular e do painel, e o POST recusa."""
    try:
        return bool(_gateway_ativo(b))
    except Exception:
        return False


def _super_conta(conn, bid, cid=''):
    """🚀 (supers esperando no bar, os deste celular). Sem cid (sem JS) o celular conta 0: só vale o teto do bar."""
    rows = conn.execute(
        f"""SELECT ip_cliente FROM pubshow_pedidos WHERE business_id=? AND tipo='vip'
              AND ((status IN ('pendente','aguardando_ok') AND created_at >= {_JANELA_FILA})
                   OR (status='aguardando_pix' AND COALESCE(pix_payload,'')<>''
                       AND created_at >= datetime('now','-15 minutes')))""", (bid,)).fetchall()
    cel = sum(1 for r in rows if (r[0] or '').endswith('#' + cid)) if cid else 0
    return len(rows), cel


def _super_teto(b, cid='', conn=None, curto=False):
    """🚀 '' = pode pedir o super; senão a mensagem pro cliente (curto=True: a linha pequena do botão no celular, pelo
    /api/fila-info). Oferece o ⚡ com o preço do bar quando o ⚡ está à venda. Erro no banco = '' (o teto nunca derruba o
    pedido; o log avisa)."""
    cx = conn or get_pubshow_db()
    try:
        bar, cel = _super_conta(cx, b['id'], cid)
    except Exception as ex:
        log.warning('[PUBSHOW] 🚀 teto do super no bar %s não lido (libera): %s', b['id'], ex)
        return ''
    finally:
        if conn is None:
            cx.close()
    if cel >= SUPER_MAX_CEL:
        if curto:
            return 'o teu ainda não tocou: 1 por vez'
        txt = '🚀 Teu Furar fila REI ainda não tocou. Espera ele tocar pra pedir outro'   # 💰 29/11/26: o nome novo
    elif bar >= SUPER_MAX_BAR:
        if curto:
            return f'já tem {SUPER_MAX_BAR} esperando: tenta daqui a pouco'
        txt = f'🚀 Já tem {SUPER_MAX_BAR} Furar fila REI esperando a vez. Tenta daqui a pouco'
    else:
        return ''
    try:
        fl = _precos_do_bar(b)[0].get('flash') if 'flash' in _tipos_disponiveis(b) else None
    except Exception:
        fl = None
    if fl and fl.get('preco', 0) > 0:
        return txt + f', ou fura a fila ⚡ por {_reais_curto(fl["preco"] + _taxa_pix_bar(b, "flash"))}.'
    return txt + '.'


def _teto_pedidos(b, tipo, usar_pix, cid):
    """Tetos anti-flood (15/10/26). '' = pode pedir; senão a mensagem pro cliente.
    PIX: no máx. 50 aguardando_pix abertos no bar (15 min) e 2 por celular (client_id, 30 min).
    Entrada direta na fila (grátis/balcão): fila no máx. 25 e 1 música grátis pendente por celular,
    contando só as últimas 12 h (pendente de outra noite não trava hoje, 16/10/26).
    Sem trava por IP; sem client_id, só valem os tetos do bar."""
    conn = get_pubshow_db()
    try:
        _por_cid = "instr(ip_cliente,'#')>0 AND substr(ip_cliente, instr(ip_cliente,'#')+1)=?"
        if usar_pix:
            abertos = conn.execute(
                "SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status='aguardando_pix' "
                "AND created_at >= datetime('now','-15 minutes')", (b['id'],)).fetchone()[0]
            if abertos >= MAX_PIX_ABERTOS_BAR:
                return 'Muitos pagamentos abertos agora. Tenta de novo em alguns minutos.'
            if cid and conn.execute(
                    "SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status='aguardando_pix' "
                    f"AND created_at >= datetime('now','-30 minutes') AND {_por_cid}",
                    (b['id'], cid)).fetchone()[0] >= MAX_PIX_ABERTOS_CLIENTE:
                return 'Você já tem PIX abertos. Paga ou espera uns minutos pra pedir outro.'
            return ''
        fila = conn.execute("SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status='pendente' "
                            f"AND created_at >= {_JANELA_FILA}", (b['id'],)).fetchone()[0]
        if fila >= MAX_FILA:
            # Com o Asaas o Furar a fila é PIX e não passa por este teto: aí a dica é verdade (16/10/26, V4-05)
            if _gateway_ativo(b) and 'flash' in _tipos_disponiveis(b):
                return 'A fila está cheia agora. Pede de novo daqui a pouco, ou fura a fila no PIX. ⚡'
            return 'A fila está cheia agora. Espera algumas músicas tocarem e pede de novo. 🎶'
        if cid and tipo in TIPOS_SEMPRE_GRATIS:
            _ph = ','.join('?' * len(TIPOS_SEMPRE_GRATIS))
            if conn.execute(
                    # 🎤 09/11/26 (V2b): o cantor pago na fila não tira a grátis do mesmo celular
                    f"SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status='pendente' "
                    f"AND created_at >= {_JANELA_FILA} AND tipo IN ({_ph}) AND COALESCE(karaoke_pago,0)=0 AND {_por_cid}",
                    (b['id'], *TIPOS_SEMPRE_GRATIS, cid)).fetchone()[0] >= 1:
                return 'Tua música já está na fila. Espera ela tocar pra pedir outra. 🎶'
        return ''
    finally:
        conn.close()


def _admin_ok():
    """Verifica se a sessão atual é admin — aceita login PUBSHOW ou SaaS master."""
    return session.get('pubshow_admin') is True or session.get('saas_admin') is True

def _admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not _admin_ok():
            return redirect('/pubshow/admin/login')
        return f(*args, **kwargs)
    return decorated


def _get_business():
    bid = session.get('pub_business_id')
    if not bid:
        return None
    conn = get_pubshow_db()
    b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
    conn.close()
    return b


def pubshow_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('pub_business_id'):
            return redirect('/pubshow/entrar')
        return f(*args, **kwargs)
    return decorated


def _asaas_headers():
    return {'access_token': os.environ.get('ASAAS_API_KEY', ''), 'Content-Type': 'application/json'}


def _asaas_req(method, endpoint, data=None):
    try:
        r = _requests.request(method, f'{_ASAAS_BASE}{endpoint}',
                              headers=_asaas_headers(), json=data, timeout=4)
        return r.json()
    except Exception as e:
        log.debug('[PUBSHOW] Asaas timeout/erro: %s %s — %s', method, endpoint, e)
        return {'error': str(e)}


def _asaas_descricao(texto: str) -> str:
    """Descrição que o Asaas aceita. Emoji de 4 bytes (🙏 🎂 🍻 🎉 😏 📣 💕, e os do título do
    YouTube) faz o Asaas recusar a cobrança inteira ("O campo 'description' não pode conter
    caracteres especiais") e o cliente via "Pagamento indisponível" — gorjeta no Garage, 18/10/26.
    Acento, ·, —, ⚡ e ❤️ passam (conferido na API), então só sai o que está fora do BMP."""
    texto = ''.join(c for c in (texto or '') if ord(c) <= 0xFFFF and c != '\u200d')
    return re.sub(r'\s+', ' ', texto).strip()[:500]


def _asaas_criar_ou_buscar_cliente(b, forcar_novo=False) -> str:
    if not forcar_novo and b['asaas_customer_id']:
        return b['asaas_customer_id']
    cpf = _doc_norm(b['cpf_cnpj'])   # 16/10/26 (V3-08): mantém as letras do CNPJ alfanumérico
    cid = None
    # Na recuperação (forcar_novo) pula a busca e cria um cliente NOVO direto —
    # a busca pode devolver justamente o cliente deletado que causou o erro.
    if not forcar_novo:
        busca = _asaas_req('GET', f'/customers?cpfCnpj={cpf}')
        # Ignora clientes REMOVIDOS — senão recria cobrança num cliente deletado (erro 400)
        validos = [c for c in (busca.get('data') or []) if not c.get('deleted')]
        if validos:
            cid = validos[0]['id']
    if not cid:
        resp = _asaas_req('POST', '/customers', {
            'name': b['nome'], 'email': b['email'],
            'mobilePhone': re.sub(r'\D', '', b['telefone'] or ''),
            'cpfCnpj': cpf,
            # 15/10/26: sem isso o Asaas cobra R$0,99 de notificação por PIX pago e liga (robô) pro
            # dono do bar a cada QR abandonado — os outros módulos do 4kitem já mandam
            'notificationDisabled': True,
        })
        cid = resp.get('id')
        if not cid:
            log.error('[PUBSHOW] Asaas criar customer falhou: %s', resp)
    if cid:
        conn = get_pubshow_db()
        conn.execute('UPDATE pubshow_businesses SET asaas_customer_id=? WHERE id=?', (cid, b['id']))
        conn.commit(); conn.close()
    return cid


def _primeiro_vencimento(b):
    """1ª cobrança da assinatura (16/10/26, críticos C3/C4): nunca antes de amanhã, nem antes do fim do
    teste grátis (o checkout promete 'a cobrança só começa depois do teste'), nem antes do fim do mês já
    pago de quem cancelou e reassinou (ativo_ate) — senão o bar pagava 2x os mesmos dias."""
    import datetime as _dt
    venc = (_dt.date.today() + _dt.timedelta(days=1)).strftime('%Y-%m-%d')
    if b:
        keys = b.keys() if hasattr(b, 'keys') else []
        for campo in ('trial_ends', 'ativo_ate'):
            v = ((b[campo] if campo in keys else None) or '')[:10]
            if len(v) == 10 and re.match(r'^\d{4}-\d{2}-\d{2}$', v) and v > venc:
                venc = v
    return venc


def _asaas_criar_assinatura(customer_id, plano, billing_type, business_id, primeiro_venc=None, p=None):
    # Lote D A1 (16/10/26): p = o plano com o preço DESTE bar (_plano_do_bar: fundador = o travado)
    p = p or PLANOS[plano]
    import datetime as _dt
    venc = primeiro_venc or (_dt.date.today() + _dt.timedelta(days=1)).strftime('%Y-%m-%d')
    return _asaas_req('POST', '/subscriptions', {
        'customer': customer_id,
        'billingType': billing_type,
        'value': p['preco'],
        'nextDueDate': venc,
        'cycle': 'MONTHLY',
        'description': f'PUBSHOW — {p["nome"]}',
        'externalReference': f'pubshow_{business_id}_{plano}',
    })


def _asaas_criar_cobranca_pix_jukebox(b, pedido_id: int, valor: float, descricao: str):
    """Cria cobrança PIX avulsa no Asaas para pedido de Jukebox.

    Retorna dict com {payment_id, qr_b64, payload, expiracao}
    ou None em caso de erro (usar fallback manual).
    """
    if not os.environ.get('ASAAS_API_KEY'):
        return None   # Asaas não configurado — usar PIX manual
    if round(float(valor or 0), 2) < 5.00:
        # crítico dinheiro B8 (17/10/26): abaixo de R$ 5 o Asaas recusa (16/10: o PIX caiu na chave do bar). Envs
        # PUBSHOW_PISO_PRECO/PUBSHOW_TAXA_CONVENIENCIA tortas não chegam ao Asaas: "Pagamento indisponível"
        log.error('[PUBSHOW] Asaas: cobrança de R$ %.2f abaixo do mínimo de R$ 5 (pedido #%s) — não criada',
                  float(valor or 0), pedido_id)
        return None

    # Garante que o bar tem cliente no Asaas
    customer_id = _asaas_criar_ou_buscar_cliente(b)
    if not customer_id:
        log.warning('[PUBSHOW] Asaas: sem customer para bar %s', b['id'])
        return None

    import datetime as _dt
    venc = (_dt.date.today() + _dt.timedelta(days=1)).strftime('%Y-%m-%d')

    def _criar_cobranca(cust):
        return _asaas_req('POST', '/payments', {
            'customer':          cust,
            'billingType':       'PIX',
            'value':             round(valor, 2),
            'dueDate':           venc,
            'description':       _asaas_descricao(f'Jukebox — {descricao} — {b["nome"]}'),
            'externalReference': f'jukebox_{pedido_id}',
            'postalService':     False,
        })

    # 1) Cria cobrança PIX avulsa
    resp = _criar_cobranca(customer_id)
    payment_id = resp.get('id')

    # Recuperação automática: se o cliente foi REMOVIDO no Asaas, limpa o cache,
    # recria o cliente e tenta a cobrança de novo (1x). Era isso que jogava no
    # PIX manual sem auto-confirmar.
    if not payment_id and any(e.get('code') == 'invalid_customer' for e in (resp.get('errors') or [])):
        log.warning('[PUBSHOW] Asaas customer removido (bar %s) — recriando e tentando de novo', b['id'])
        conn = get_pubshow_db()
        conn.execute('UPDATE pubshow_businesses SET asaas_customer_id=NULL WHERE id=?', (b['id'],))
        conn.commit(); conn.close()
        _b2 = dict(b); _b2['asaas_customer_id'] = None
        novo_cust = _asaas_criar_ou_buscar_cliente(_b2, forcar_novo=True)
        if novo_cust:
            resp = _criar_cobranca(novo_cust)
            payment_id = resp.get('id')

    if not payment_id:
        log.error('[PUBSHOW] Asaas criar cobrança falhou: %s', resp)
        return None

    # 2) Busca QR code PIX
    qr_resp = _asaas_req('GET', f'/payments/{payment_id}/pixQrCode')
    encoded  = qr_resp.get('encodedImage', '')
    payload  = qr_resp.get('payload', '')
    expira   = qr_resp.get('expirationDate', '')

    if not payload:
        log.error('[PUBSHOW] Asaas QR vazio para payment %s', payment_id)
        return None

    return {
        'payment_id': payment_id,
        'qr_b64':     encoded,
        'payload':    payload,
        'expiracao':  expira,
    }


# ── Efí direto (PONTE): cobrança + confirmação (16/10/26) ────────────────────
# O webhook da Efí não valida no Railway (ECONNRESET), então a baixa é por CONSULTA:
# a tela do cliente (polling) e um robô a cada 20 s perguntam à Efí se o PIX caiu.
# 17/10/26 (caminho único): pela MESMA conta do split (efi_client, _efi_cli), com txid NOSSO (PUT /v2/cob/:txid):
# re-tentar com o mesmo txid nunca cria 2 cobranças. O efi_pix.py (RifaJá) não é mais usado aqui.

def _ponte_txid(pedido_id):
    """txid da ponte: 'pp<pedido>x' + aleatório (26-35 letras/dígitos, padrão BCB). O split usa 'ps…': nunca colidem."""
    return (f'pp{int(pedido_id)}x' + secrets.token_hex(16))[:32]


def _efi_criar_cobranca_jukebox(pedido_id, valor, descricao):
    """Cobrança PIX imediata na Efí (15 min). Retorna {txid, copia_cola} ou None (erro no log)."""
    cli = _efi_cli()
    if cli is None:
        log.error('[PUBSHOW] Efí: cliente da conta Efí indisponível (pedido #%s)', pedido_id)
        return None
    txid = _ponte_txid(pedido_id)
    try:
        # pente fino DIN-2 (18/10/26): mesma limpeza do Asaas (sem emoji de 4 bytes)
        cob = cli.criar_cobranca_txid(txid, int(round(float(valor) * 100)), _asaas_descricao(descricao), expira=900)
    except Exception as e:
        cob = {'erro': str(e)[:200]}
    if not isinstance(cob, dict) or cob.get('erro') or not cob.get('txid') or not cob.get('copia_cola'):
        log.error('[PUBSHOW] Efí: cobrança falhou (pedido #%s, R$ %.2f): %s', pedido_id, float(valor),
                  (cob.get('erro') if isinstance(cob, dict) else cob) or cob)
        try:
            cli.cancelar_cobranca(txid)   # se o timeout escondeu uma cobrança criada, ela não fica viva
        except Exception:
            pass
        return None
    return {'txid': cob['txid'], 'copia_cola': cob['copia_cola']}


_EFI_FREIO_SEG = 5          # no máx. 1 consulta à Efí a cada 5 s por pedido (polling + robô somados)
_efi_ultima_consulta = {}   # pedido_id → time.monotonic() da última consulta
_efi_em_curso = set()       # pedidos com consulta em andamento (não dispara outra em paralelo)
_efi_lock = _threading.Lock()


def _efi_reservar_consulta(pedido_id):
    """Freio: True (e marca) se pode consultar a Efí agora pra este pedido."""
    agora = _time.monotonic()
    with _efi_lock:
        if pedido_id in _efi_em_curso:
            return False
        if agora - _efi_ultima_consulta.get(pedido_id, float('-inf')) < _EFI_FREIO_SEG:
            return False
        _efi_ultima_consulta[pedido_id] = agora
        _efi_em_curso.add(pedido_id)
        if len(_efi_ultima_consulta) > 5000:   # não deixa o dict crescer pra sempre
            for k in [k for k, v in _efi_ultima_consulta.items() if agora - v > 3 * 3600]:
                _efi_ultima_consulta.pop(k, None)
        return True


def _efi_consultar_e_confirmar(pedido_id, txid):
    """Pergunta à Efí; se CONCLUIDA, faz a MESMA transição do webhook do Asaas
    (aguardando_pix → pendente/aguardando_ok). Idempotente. True se ESTA chamada confirmou.
    Chamar só depois de _efi_reservar_consulta()."""
    try:
        try:
            cli = _efi_cli()
            r = cli.consultar(txid) if cli is not None else {'erro': 'cliente Efí indisponível'}
        except Exception as e:
            r = {'erro': str(e)[:200]}
        if not isinstance(r, dict) or not r.get('pago'):
            if isinstance(r, dict) and r.get('erro'):
                log.warning('[PUBSHOW] Efí: consulta do pedido #%s (%s) falhou: %s', pedido_id, txid, r['erro'])
            return False
        conn = get_pubshow_db()
        try:
            _novo = _status_apos_pix(conn, pedido_id)
            n = conn.execute(
                # junção 17/10/26: grava pago_em (as somas da versão grande só contam PIX com pago_em)
                "UPDATE pubshow_pedidos SET status=?, pago_em=COALESCE(pago_em, datetime('now')) "
                "WHERE id=? AND status='aguardando_pix' AND efi_txid=?",
                (_novo, pedido_id, txid)
            ).rowcount
            if n:
                _vez_pelo_pix(conn, pedido_id, r.get('horario'))   # 🔢 23/11/26: o ⚡/👑 entra na fila na hora do PIX
            if n and _K.pix_bares():
                _karaoke_pos_pix(conn, pedido_id, _novo)   # 🎤 03/11/26 (V2a): só mexe em linha paga
            conn.commit()
            if not n:
                # crítico dinheiro A2 (17/10/26): pago num pedido que já não espera PIX (recusado pelo bar) → grava
                # pago_em sem mexer no status: cai em "↩️ PIX a devolver" do admin (devolver pela Efí da RifaJá)
                if conn.execute("UPDATE pubshow_pedidos SET pago_em=datetime('now') WHERE id=? AND efi_txid=? "
                                "AND status='recusado' AND pago_em IS NULL AND estornado_em IS NULL",
                                (pedido_id, txid)).rowcount:
                    if _K.pix_bares():
                        # 🎤 03/11/26 (V2a): desistiu e o PIX caiu depois: o celular conta isso com as palavras certas
                        conn.execute('UPDATE pubshow_pedidos SET karaoke_pulado=? WHERE id=? AND karaoke_pago=1',
                                     (_K.PULADO_PIX_DEPOIS, pedido_id))
                    conn.commit()
                    log.warning('[PUBSHOW] Efí (ponte): PIX do pedido #%s (%s) caiu depois de recusado — '
                                'DEVOLVER pela conta Efí (ver "PIX a devolver" no admin)', pedido_id, txid)
        finally:
            conn.close()
        if n:
            log.info('[PUBSHOW] Jukebox PIX confirmado — pedido #%s (Efí %s) → %s', pedido_id, txid, _novo)
            if _novo == 'sistema':
                _avisar_donate_sistema(pedido_id)   # 27/10/26 (D6): só o Diogo fica sabendo
        return bool(n)
    finally:
        with _efi_lock:
            _efi_em_curso.discard(pedido_id)


def _efi_conferir_pedido(pedido_id, txid, espera_seg=None):
    """Consulta (com freio de 5 s) e confirma se pago. espera_seg=None: roda aqui mesmo (robô).
    espera_seg=N: roda numa thread e espera no máx. N s — com 1 worker gunicorn a tela do
    cliente não pode ficar presa se a Efí demorar (o resultado cai no próximo polling)."""
    if not txid or _efi_cli() is None or not _efi_reservar_consulta(pedido_id):
        return False
    if espera_seg is None:
        return _efi_consultar_e_confirmar(pedido_id, txid)
    _res = {}
    def _run():
        _res['ok'] = _efi_consultar_e_confirmar(pedido_id, txid)
    t = _threading.Thread(target=_run, daemon=True, name=f'pubshow-efi-{pedido_id}')
    t.start()
    t.join(espera_seg)
    return bool(_res.get('ok'))


_CONTAS_PENDENTES_SEG = 600     # a cada 10 min (o robô da ponte roda a cada 20 s)
_contas_pendentes_ultima = [float('-inf')]


def _efi_conferir_contas_pendentes(forcar=False):
    """Caminho único (17/10/26): bar da lista que salvou a conta Efí quando a Efí não respondeu fica na PONTE (a conta
    não foi aceita). Aqui a conta é conferida de novo (pubshow_pay.conferir_conta, a mesma config de split do passo 4):
    aceitou → o bar vai pro split no próximo pedido, sem o dono fazer nada. No máximo 1 rodada a cada 10 min.
    Devolve quantos bares a Efí aceitou nesta rodada."""
    agora = _time.monotonic()
    if not forcar and agora - _contas_pendentes_ultima[0] < _CONTAS_PENDENTES_SEG:
        return 0
    _contas_pendentes_ultima[0] = agora
    if not _efi_ligado():
        return 0
    conn = _pp_conn()
    try:
        bares = [dict(r) for r in conn.execute(
            'SELECT b.* FROM pubshow_businesses b JOIN pubshow_pay_contas c ON c.business_id=b.id AND c.ativo=1 '
            'WHERE COALESCE(b.suspenso,0)=0')]
        aceitas = 0
        for b in bares:
            if not _efi_lista(b) or pubshow_pay.conta_aceita(conn, b['id']):
                continue
            if pubshow_pay.conferir_conta(conn, b['id']).get('aceita'):
                aceitas += 1
        return aceitas
    finally:
        conn.close()


def _efi_robo_passada():
    """Uma volta do robô: confere os pedidos Efí aguardando_pix dos últimos 30 min (cobrança expira em 15). Retorna quantos confirmou.
    Roda até no botão de emergência (PUBSHOW_GATEWAY=asaas): ele só para as cobranças NOVAS; o PIX que já saiu confirma.
    17/10/26 (caminho único): também confere de novo, a cada 10 min, a conta Efí salva que a Efí ainda não aceitou.
    🎤 03/11/26 (V2a): a cada 10 min varre o pago do karaokê que não vai mais cantar (antes da guarda: não depende da Efí)."""
    try:
        _karaoke_varrer()
    except Exception as ex:
        log.warning('[PUBSHOW] robô Efí: varredor do karaokê falhou: %s', ex)
    if not _efi_cli_ok():
        return 0
    try:
        _efi_conferir_contas_pendentes()
    except Exception as ex:
        log.warning('[PUBSHOW] robô Efí: conferir as contas pendentes falhou: %s', ex)
    conn = get_pubshow_db()
    try:
        rows = conn.execute(
            """SELECT id, efi_txid FROM pubshow_pedidos
               WHERE (status='aguardando_pix' OR (status='recusado' AND pago_em IS NULL))   -- crítico dinheiro A2
               AND efi_txid IS NOT NULL AND efi_txid<>''
               AND created_at >= datetime('now','-30 minutes')
               ORDER BY id"""
        ).fetchall()
    finally:
        conn.close()
    confirmados = 0
    for r in rows:
        try:
            if _efi_conferir_pedido(r['id'], r['efi_txid']):
                confirmados += 1
        except Exception as ex:
            log.warning('[PUBSHOW] robô Efí: pedido #%s: %s', r['id'], ex)
    return confirmados


_ROBO_EFI_INICIADO = False

def iniciar_robo_efi(intervalo_seg=20, delay_inicial_seg=30):
    """Thread daemon que confere na Efí, a cada 20 s, os PIX dos pedidos aguardando_pix
    (pagou e fechou a tela? confirma igual). Mesmo padrão do faxineiro: idempotente,
    uma vez por processo. Só sobe se PUBSHOW_EFI_BARES não estiver vazio.
    🎤 03/11/26 (TRILHO_PIX): sobe também com PUBSHOW_KARAOKE_PIX preenchida. O Garage fica fora da EFI_BARES, e sem o robô
    quem paga e fecha a tela nunca entraria na fila."""
    global _ROBO_EFI_INICIADO
    if _ROBO_EFI_INICIADO:
        return
    if not _efi_bares() and not _K.pix_bares():
        log.info('[PUBSHOW] Robô Efí desligado (PUBSHOW_EFI_BARES vazio)')
        return
    _ROBO_EFI_INICIADO = True
    _sem_modo = _K.pix_bares() - _K.bares()
    if _sem_modo:
        log.warning('[PUBSHOW] karaokê: %s na PUBSHOW_KARAOKE_PIX e fora da PUBSHOW_KARAOKE_BARES: fica sem o modo, sem cobrar',
                    sorted(_sem_modo))

    def _loop():
        _time.sleep(delay_inicial_seg)
        while True:
            try:
                _efi_robo_passada()
            except Exception as ex:
                log.error('[PUBSHOW] robô Efí erro: %s', ex)
            _time.sleep(intervalo_seg)

    _threading.Thread(target=_loop, daemon=True, name='pubshow-robo-efi').start()
    log.info('[PUBSHOW] Robô Efí iniciado (a cada %ds)', intervalo_seg)


def _pubshow_notify_bar(b, mensagem: str):
    """Envia notificação WhatsApp para o dono do bar via Evolution API.
    Silencioso — nunca levanta exceção.
    """
    if b.get('whatsapp_notif') != 1:   # VDC-03 (16/10/26): 2 = desligado pelo dono (a chave segue no painel)
        return
    telefone = (b.get('telefone') or '').strip()
    if not telefone:
        return
    evo_url = os.environ.get('EVOLUTION_API_URL', '').rstrip('/')
    evo_key = os.environ.get('EVOLUTION_API_KEY', '')
    instance = os.environ.get('PUBSHOW_WA_INSTANCE', '')
    if not evo_url or not evo_key or not instance:
        return
    digits = re.sub(r'\D', '', telefone)
    if not digits.startswith('55'):
        digits = '55' + digits
    try:
        _requests.post(
            f'{evo_url}/message/sendText/{instance}',
            json={'number': digits + '@s.whatsapp.net', 'text': mensagem},
            headers={'apikey': evo_key},
            timeout=8
        )
    except Exception as ex:
        log.warning('[PUBSHOW] WhatsApp notify error: %s', ex)


def _yid_ok(yid):
    """id do YouTube tem 11 letras [A-Za-z0-9_-] (16/10/26, V4-01): o mesmo teste do POST do jukebox.
    Id fora disso não toca na TV e o pedido seria recusado, então nem aparece nas listas."""
    return bool(yid) and re.fullmatch(r'[A-Za-z0-9_-]{11}', yid) is not None


def _temas_do_bar(b):
    """Os temas acesos do bar (temas_habilitados) ou None (= tudo). 29/10/26: o Sertanejo antigo continua Sertanejo
    (_sem_country_legado)."""
    import json as _json
    try:
        v = _json.loads(b['temas_habilitados'] or 'null')
    except Exception:
        return None
    return _sem_country_legado([t for t in v if isinstance(t, str)], b) or None if isinstance(v, list) else None


def _selo_estilos(b):
    """Selo do topo do celular do cliente, com o nome do BOTÃO do painel: vários acesos (Variado só com eles) =
    '🎸 Rock · 🌴 Reggae'; 1 estilo = '🌴 Reggae'. '' = usa o nome do canal (Variado de verdade ou "Mais estilos").
    29/10/26 (estilos 2, pendência 4 do diagnóstico): o SALVO primeiro, os MESMOS acesos do painel (_estilo_estado),
    mesmo com a TV num estilo só da mistura (o menu da TV troca só o canal)."""
    try:
        if _temas_do_bar(b):
            _est = _estilo_estado(b)
            _ac = [k for k in _est['acesos'] if ESTILOS_BAR[k]['temas']]
            if _ac and not _est['nota']:   # 14/12/26 (fatia 2): o pacote com o rótulo do cliente ("🌎 Música de fora")
                return ' · '.join(f"{ESTILOS_BAR[k]['emoji']} {_rotulo_cliente(k, _est['acesos'])}" for k in _ac)
    except Exception:
        pass
    try:
        canal = b['canal_atual'] or ''
        if canal != 'variado':
            # o botão pelo canal também: ⚽ Esporte toca o canal 'sport_mix' (senão o selo dizia "Sport Mix")
            e = ESTILOS_BAR.get(canal) or next((x for x in ESTILOS_BAR.values() if x.get('canal') == canal), None)
            return f"{e['emoji']} {e['nome']}" if e else ''
        temas = _temas_do_bar(b)
    except Exception:
        return ''
    if not temas:
        return ''
    acesos = [e for e in ESTILOS_BAR.values() if e['temas'] and all(t in temas for t in e['temas'])]
    return ' · '.join(f"{e['emoji']} {e['nome']}" for e in acesos)


def _videos_do_canal(canal_key, limit=500, bloqueados=None, temas=None, legado=False):
    """bloqueados = youtube_ids que o bar baniu ("🚫 Nunca mais") — saem da lista da TV (15/10/26).
    temas = estilos acesos do bar (20/10/26, pedido do Garage: "clicar em 3 estilos e tocar só aquilo"): o Variado
    com vários botões acesos vira a mistura SÓ deles.
    legado = o salvo é de antes do estilos 2 (_legado): no rodízio o Punk roda junto com o Rock, como antes."""
    import random
    cat = CANAIS.get(canal_key, {}).get('cat', canal_key)
    grupo_de = {}   # 14/12/26 (fatia 2): categoria → grupo do rodízio quando há pacote aceso (o pacote inteiro é UM grupo)
    if canal_key == 'variado' and temas and isinstance(cat, list):
        # 14/12/26 (fatia 2): o pacote (🌎 Mundo / 🎉 Brasil) abre nas categorias dele e roda como UM grupo, embaralhado por
        # dentro (sozinho é a mistura natural, não 1 reggae a cada 9) e com PESO = quantas categorias dele têm clipe (🌎 + 📻 Rock
        # Nacional = ~9 de fora pra 1 nacional, como a clientela pede; não metade da noite). Botão simples cuja categoria já está
        # no pacote (🌎 + 🎸 Rock) fica dentro do pacote: acender os dois não muda a TV (o rock já está lá), só a busca.
        for t in temas:
            for c in pubshow_estilo.PACOTE_CATS.get(t) or ():
                grupo_de.setdefault(c, t)
        temas = _cats_dos_temas(temas)
        # 20/10/26: + Esporte e Comédia na mistura (as categorias deles não estão na lista do Variado)
        cat = [c for c in cat if c in temas] + [c for c in temas if c not in cat and c in _BOTAO_DA_CAT] or cat
    conn = get_pubshow_db()

    if isinstance(cat, list):
        # Multi-categoria (ex: sport_mix) — busca de todas e embaralha
        placeholders = ','.join('?' * len(cat))
        params, extra = list(cat), ''
        if _toca_pedidos_legado(canal_key, cat, temas, legado):
            # 14/12/26 (fatia 3): o legado toca também os PEDIDOS das categorias de _LEGADO_PEDIDOS (ver o comentário dele);
            # no rodízio da mistura antiga eles rodam com o Rock (_GRUPO_LEGADO)
            extra = f" OR (categoria IN ({','.join('?' * len(_LEGADO_PEDIDOS))}) AND subcategoria='pedido_publico')"
            params += list(_LEGADO_PEDIDOS)
        videos = conn.execute(
            f'SELECT * FROM pubshow_videos WHERE (categoria IN ({placeholders}){extra}) AND ativo=1',
            params
        ).fetchall()
        videos = [dict(v) for v in videos]
        random.shuffle(videos)
        if canal_key == 'variado' and temas:
            # vários estilos acesos: um de cada estilo, em rodízio (Rock, Reggae, Pop, Rock…). Embaralhar tudo junto
            # deixava o Rock (200+ clipes) abafar o Reggae (10 no ar em 20/10/26); o estilo pequeno se repete no rodízio.
            fam = {}
            for v in videos:
                _c = v.get('categoria')
                _ped = legado and _c in _LEGADO_PEDIDOS and _c not in cat and v.get('subcategoria') == 'pedido_publico'   # (fatia 3) o pedido de categoria fora da mistura roda com o Rock; com o 🎷/🤘 na mistura fica no grupo dele
                fam.setdefault(('rock' if _ped else None) or grupo_de.get(_c) or (legado and _GRUPO_LEGADO.get(_c))
                               or _BOTAO_DA_CAT.get(_c) or pubshow_estilo.CANAL_ESTILO.get(_c, _c), []).append(v)
            grupos = list(fam.items())
            random.shuffle(grupos)
            if len(grupos) == 1:
                videos = grupos[0][1]    # 14/12/26 (fatia 2): 1 grupo só (🌎 sozinho, ou 🌎 + 🎸 Rock) = a mistura embaralhada, sem repetir
            else:
                # 14/12/26 (fatia 2): peso do grupo = 1 (botão simples, como antes) ou o nº de categorias com clipe (pacote).
                # Como antes, o grupo pequeno se repete até o maior acabar (n rodadas)
                peso = {k: (len({x.get('categoria') for x in g}) if k in pubshow_estilo.PACOTE_CATS else 1) for k, g in grupos}
                # (revisão 14/12) ⚽ Esporte e 😂 Comédia não são música: pesam a média dos grupos de música (Rock + Comédia segue
                # 1 pra 1; 🌎 + Comédia = metade, não 1 comédia a cada 10)
                _mus = [p for k, p in peso.items() if k not in _ESTILO_SEMPRE]
                for k in peso:
                    if k in _ESTILO_SEMPRE and _mus:
                        peso[k] = max(1, round(sum(_mus) / len(_mus)))
                n = max((-(-len(g) // peso[k]) for k, g in grupos), default=0)
                pos = {k: 0 for k, _g in grupos}
                videos = []
                for _i in range(n):
                    for k, g in grupos:
                        for _j in range(peso[k]):
                            videos.append(g[pos[k] % len(g)])
                            pos[k] += 1
        videos = videos[:limit]
    else:
        # Pega um pool dos mais populares e embaralha — a TV nunca começa
        # sempre pelas mesmas músicas (pedido do dono: aleatório dentro do canal).
        if _toca_pedidos_legado(canal_key, cat, temas, legado):
            # 14/12/26 (fatia 3): canal 'rock' do salvo antigo (sem estilo_v2): os pedidos de metal continuam (eram 'rock')
            videos = conn.execute(
                f"SELECT * FROM pubshow_videos WHERE (categoria=? OR (categoria IN ({','.join('?' * len(_LEGADO_PEDIDOS))}) "
                "AND subcategoria='pedido_publico')) AND ativo=1 ORDER BY ordem, views_milhoes DESC LIMIT ?",
                (cat, *_LEGADO_PEDIDOS, limit)
            ).fetchall()
        else:
            videos = conn.execute(
                'SELECT * FROM pubshow_videos WHERE categoria=? AND ativo=1 ORDER BY ordem, views_milhoes DESC LIMIT ?',
                (cat, limit)
            ).fetchall()
        videos = [dict(v) for v in videos]
        random.shuffle(videos)

    conn.close()
    # 18/10/26 (trava eleitoral): jingle que entrou no acervo por pedido antigo não toca na rotação; na janela, filtro
    # estrito; no domingo, nada que entrou por pedido de cliente (C3 do verificador: o título engana)
    _jan, _vot = _janela_eleitoral(), _dia_da_votacao()
    _kv = _karaoke_ids()   # 🎤 18/11/26: playback sem cantor não roda (o karaokê de antes da trava)
    videos = [v for v in videos if _yid_ok(v.get('youtube_id')) and not _tem_politica(v.get('titulo'), _jan)
              and not (_vot and v.get('subcategoria') == 'pedido_publico')
              and not _karaoke_video(v.get('titulo'), v.get('artista'), v.get('youtube_id'), _kv)]
    if bloqueados:
        _ban = set(bloqueados)
        videos = [v for v in videos if v.get('youtube_id') not in _ban]
    return videos


# ── ROTAS PÚBLICAS ─────────────────────────────────────────────────────────────

def _reais_curto(v: float) -> str:
    """8.0 → 'R$ 8' · 7.5 → 'R$ 7,50' (preço de card: sem ',00')."""
    v = round(float(v), 2)
    return 'R$ ' + (f'{v:.0f}' if abs(v - round(v)) < 0.005 else f'{v:.2f}'.replace('.', ','))


def _site_modelo_novo() -> bool:
    """Site com o modelo NOVO (Efí, dinheiro na hora, mensalidade saindo de 30% dos momentos até fechar).
    Desligado por padrão (decisão padrão 7, 16/10/26): só liga junto com o Lote C."""
    return os.environ.get('PUBSHOW_SITE_MODELO_NOVO', '') == '1'


def _site_novo_regras():
    """Lote C, fatia b (16/10/26): o que o site NOVO (split Efí) diz sai das MESMAS regras do pubshow_pay:
    o R$ 1 do app, o R$ 1 na gorjeta (PUBSHOW_GORJETA_CONV) e o % da mensalidade (PUBSHOW_MENSAL_PCT).
    Lote D B (16/10/26): a garantia de 3 meses saiu do site (saiu do dinheiro no Lote D A2)."""
    if pubshow_pay is None:
        return {'taxa': PIX_TAXA_CONVENIENCIA, 'taxa_gorjeta': PIX_TAXA_CONVENIENCIA, 'pct': 30}
    return {'taxa': pubshow_pay.conv_cent_para('flash') / 100,
            'taxa_gorjeta': pubshow_pay.conv_cent_para('gorjeta') / 100,
            'pct': pubshow_pay.mensal_pct()}


def _texto_fundador(vagas: int) -> str:
    """Lote D B (16/10/26, aprovado): a oferta de fundador, com as vagas contadas no banco. '' quando acabaram.
    Nunca "pra sempre" nem "depois R$ X" (Lote D A1)."""
    if vagas <= 0:
        return ''
    return (f'{PLANO["preco_fmt"]} travado por {FUNDADOR_MESES} meses para os {FUNDADOR_VAGAS} primeiros bares. '
            + ('Resta 1 vaga.' if vagas == 1 else f'Restam {vagas} vagas.'))


# ── 26/10/26 (site = sistema, pedido do Diogo): a tabela de preços do site é o celular de um bar NOVO ───────────────
SITE_MOMENTOS = ('flash', 'garcom', 'parabens', 'dedicatoria', 'cantada', 'salve', 'brinde')   # 15/11/26: 🙋 no lugar do namoro
# 09/11/26: sem o ⏩ Pular a espera (saiu da oferta). 16/11/26 (L2): sem o 🎉 Chegamos (oculto)


def _site_bar_novo():
    """O bar que acabou de se cadastrar: sem preço próprio e sem conta Efí aceita (id 0 nunca existe no banco). O code
    vazio só entra na lista da Efí com '*' (aí é ponte); fora dela é Asaas ou PIX manual: o caminho do 1º PIX dele."""
    return {'id': 0, 'code': '', 'precos_custom': '{}', 'happy_hour_json': None}


def site_precos() -> dict:
    """{'taxa': float, 'momentos': [...]}: o que o site (landing e llms.txt) diz dos preços, pelas MESMAS funções do
    celular de um bar novo (_precos_do_bar, _taxa_pix_bar, _pular_espera_para). Preço = item + o R$ 1 do app, o número
    que o celular mostra. O ⏩ Pular a espera só entra quando o bar novo tem ele (ponte/split Efí; no Asaas não existe).
    Site do modelo novo (split): os preços da tabela + a taxa do split (_site_novo_regras), como já era."""
    try:
        if _site_modelo_novo():
            taxa = _site_novo_regras()['taxa']
            precos, tem_pular = TIPOS_PEDIDO, GRATIS_INTERVALO_MIN > 0
            tem_garcom = round(float(TIPOS_PEDIDO['garcom']['preco']) - taxa, 2) >= 0.01   # 🙋 16/11/26: só com preço que fecha
        else:
            b = _site_bar_novo()
            precos, taxa, tem_pular = _precos_do_bar(b)[0], _taxa_pix_bar(b), _pular_espera_para(b)
            tem_garcom = _garcom_para(b)   # 🙋 15/11/26: só na Efí
        gw = True if _site_modelo_novo() else _gateway_ativo(b)   # conserto 27/10/26: a parte do app vem do gateway
    except Exception as ex:   # nunca derruba o site: cai na tabela padrão do Asaas (a de antes)
        log.warning('[PUBSHOW] preços do site pelo bar novo falharam: %s', ex)
        precos, tem_pular, tem_garcom = TIPOS_PEDIDO, False, False
        taxa = PIX_TAXA_CONVENIENCIA if os.environ.get('ASAAS_API_KEY') else 0.0
        gw = bool(os.environ.get('ASAAS_API_KEY'))
    momentos = []
    for k in SITE_MOMENTOS:
        if (k == 'pular_espera' and not tem_pular) or (k == 'garcom' and not tem_garcom):
            continue
        t = precos[k]
        # 🙋 16/11/26: o garçom é R$ 1,40 no TOTAL em qualquer rota (na tabela o preço dele já é o total)
        # 💲 23/11/26: os momentos de total fixo dizem o total da tabela (o modelo novo e a reserva liam o TIPOS_PEDIDO)
        total = (round(float(TIPOS_PEDIDO['garcom']['preco']), 2) if k == 'garcom' else
                 round(float(PRECO_TOTAL_FIXO[k]), 2) if k in PRECO_TOTAL_FIXO else round(float(t['preco']) + taxa, 2))
        momentos.append({'tipo': k, 'emoji': t['emoji'], 'valor': total, 'preco': _reais_curto(total),
                         'nome': re.sub(r'\s*[^\w\s!?.,-]+$', '', t['nome']).strip(), 'ok': bool(t.get('ok')),
                         'obs': 'sem esperar a vez da grátis' if k == 'pular_espera' else ''})
    return {'taxa': taxa, 'momentos': momentos, 'gw': gw, 'donate_faixa': _donate_faixa_txt()}


@pubshow_bp.app_template_global('pubshow_site_precos')
def _pubshow_site_precos_global():
    """26/10/26: o llms.txt (rota do app.py) lê a MESMA tabela da landing, sem mexer no app.py."""
    return site_precos()


def taxa_app_txt() -> str:
    """Lote D B (16/10/26): o "R$ 1 do app" que o site diz (llms.txt), pela MESMA regra da landing.
    26/10/26: a do celular de um bar novo (site_precos); '' = não fala de valor a mais.
    27/10/26: a regra dos 20% (app_regra_txt) quando o bar novo paga app; '' = não fala de app."""
    return app_regra_txt() if site_precos()['gw'] else ''   # conserto 27/10/26: pelo gateway, não pelo somador


def _site_faq(taxa_txt: str, modelo_novo: bool, fundador: str = '') -> list:
    """Perguntas do site: a MESMA lista vai pra tela e pro JSON-LD (FAQPage) — nunca divergem."""
    preco = PLANO['preco_fmt']
    musica = ('Não. Música é grátis: escolhida na lista do bar ou buscada entre todas as músicas do estilo (se o bar liberar). '
              'O cliente paga só pelos momentos na TV.')
    # 27/10/26 (Diogo: "desfaz, não coloca nada"): o site não tem mais a pergunta do direito autoral
    # 05/11/26 (SEO): só o notebook foi provado; Smart TV e TV box dependem do aparelho
    instalar = ('Só uma TV com HDMI, um notebook ligado nela, internet e som. O cliente usa a câmera do celular, sem baixar app. '
                'Smart TV e TV box dependem do aparelho: a gente testa com você antes, pelo WhatsApp.')
    if modelo_novo:
        # Lote C, fatia b (16/10/26): o SPLIT aprovado pelo Diogo (RELATORIO_FINAL f.2, blocos 4-6). "Sem o R$ 1"
        # na gorjeta só quando for verdade (hoje PUBSHOW_GORJETA_CONV=1: o cliente paga o R$ 1 do app nela).
        # Lote D B (16/10/26, aprovado): a regra dos 30% no lugar de "os primeiros R$ 49,90"; sem garantia; fundador.
        rg = _site_novo_regras()
        pct = rg['pct']
        gorj_taxa = ('O cliente não paga nada a mais nela.' if rg['taxa_gorjeta'] <= 0 else
                     f'O cliente paga {_reais_curto(rg["taxa_gorjeta"])} do app por cima, que ele vê antes.')
        app_txt = (f'o {_reais_curto(rg["taxa"])} do app fica com o PubShow' if rg['taxa'] > 0
                   else 'o PubShow não fica com nada a mais')
        custa = (f'{preco} por mês, que saem de {pct}% de cada momento até fechar. '
                 'Você nunca tira do bolso.' + (f' Oferta de fundador: {fundador}' if fundador else ''))
        render_pouco = (f'A mensalidade sai de {pct}% de cada momento, até fechar {preco} no mês. Se render pouco, '
                        f'você paga só esses {pct}% e não paga a diferença: nunca tira do bolso.')
        return [
            ('Pedir música é pago?', musica),
            ('Quanto custa pro bar?', custa),
            ('Como e quando eu recebo?', 'Na hora, na conta Efí do bar. O PIX do cliente já cai dividido: o valor '
                                         f'do momento vai pra conta do bar e {app_txt}.'),
            ('Preciso abrir conta?', 'Sim, uma conta Efí grátis pelo app (uns 15 minutos), no mesmo CPF/CNPJ do '
                                     'cadastro do bar. Sem ela, só a música grátis funciona.'),
            ('E a gorjeta?', 'Vai inteira pra equipe, separada no painel. A gorjeta nunca paga a mensalidade. '
                             + gorj_taxa),
            ('E se o jukebox render pouco?', render_pouco),
            ('Preciso instalar algo?', instalar),
            ('Posso cancelar?', 'Sim, pelo painel, sem multa.'),
        ]
    faq = [
        ('O que é o PubShow?', 'Uma jukebox digital para bar e pub. A TV que o bar já tem vira a jukebox: o cliente pede música '
                               'pelo QR Code, sem baixar app, e o clipe entra na fila da TV.'),
        # 🎵 07/12/26 (leva32, Diogo 01/12): música grátis nos 3 planos: a mesma resposta com ou sem os planos no site
        ('Pedir música é pago?', musica),
        ('Quanto custa pro bar?', _planos_custa_txt(preco) if taxa_txt else
                                  f'{preco} por mês, plano único, tudo incluso. 7 dias grátis, sem cartão.'),
        ('Preciso comprar máquina de jukebox?', 'Não. Você usa a TV que já tem, com um notebook ligado nela.'),
        ('Posso controlar o que toca?', 'Sim. Você escolhe os estilos da casa, lista os artistas que não quer, pula e tira música da fila '
                                        'pelo celular. A cantada sempre espera o seu OK.'),
        ('E se ninguém pedir música?', 'A TV segue tocando clipes do estilo da casa, sozinha.'),
        ('Como eu acompanho o dinheiro?',
         'No painel você vê, a qualquer hora, quanto os momentos renderam pro bar. Dúvida sobre '
         'como o dinheiro chega até o bar? Chama a gente no WhatsApp antes de assinar.'),
        # 💰 29/11/26 (Diogo: "menos é mais"): o Donate para o bar saiu do celular, do painel e do site (o FAQ dele também)
    ]
    if taxa_txt:
        # Lote D B (16/10/26): nunca "taxa de serviço" (no bar isso é o 10% do garçom). 27/10/26 (D2): os 20% do app
        # 💎 23/11/26 (planos): depende do plano; karaokê e 🙋 garçom são metade/metade nos 3
        faq.append(('Quanto fica com o app?', f'Depende do plano. Do total que o cliente paga no PIX, o app fica com '
                                              f'{taxa_txt}; o resto é do bar. Vale pra todo pedido pago, inclusive '
                                              'karaokê e chamar o garçom. O cliente vê o total antes de pagar.'))   # 💰 29/11/26
    faq += [
        ('O que preciso ter no bar?', instalar),
        ('Funciona em qualquer cidade?', 'Sim. Funciona pela internet em todo o Brasil, e o suporte é pelo WhatsApp.'),
        ('Posso cancelar?', 'Sim, pelo painel, sem multa. O jukebox fica ativo até o fim do mês já pago.'),
    ]
    return faq


def _tem_assinatura_ativa(business_id) -> bool:
    """V6-05 (16/10/26): já existe assinatura status='ativo' no banco? (evita criar a 2ª no Asaas)."""
    if not business_id:
        return False
    conn = get_pubshow_db()
    r = conn.execute("SELECT 1 FROM pubshow_assinaturas WHERE business_id=? AND status='ativo' LIMIT 1",
                     (business_id,)).fetchone()
    conn.close()
    return bool(r)


@pubshow_bp.route('/')
def index():
    """Landing em 7 blocos (S6/B11, 16/10/26): preço, taxa, FAQ e JSON-LD saem do código, nunca à mão."""
    conn = get_pubshow_db()
    total_videos = conn.execute('SELECT COUNT(*) FROM pubshow_videos WHERE ativo=1').fetchone()[0]
    # 26/10/26 (site = sistema): "N estilos" = os canais de 1 estilo só que TÊM clipe ativo no acervo. Antes era
    # len(CANAIS) − Variado = 24, contando a mistura Sport Mix/Comédia e 10 canais vazios (o banco novo tem 13 com clipe)
    _cats = {r[0] for r in conn.execute('SELECT DISTINCT categoria FROM pubshow_videos WHERE ativo=1')}
    total_canais = len([k for k, c in CANAIS.items() if isinstance(c.get('cat'), str) and c['cat'] in _cats])
    conn.close()
    modelo_novo = _site_modelo_novo()
    # o "R$ 1 do app" (era "taxa de serviço") e os cards: o celular de um bar NOVO (site_precos, 26/10/26); no site do
    # modelo novo a taxa é a do split (pubshow_pay), como já era
    sp = site_precos()
    taxa = sp['taxa']
    rg = _site_novo_regras() if modelo_novo else None
    # Lote D B (16/10/26): oferta de fundador só no site do modelo novo, com as vagas contadas no banco (some no 0)
    vagas = fundador_vagas() if modelo_novo else 0
    fundador = _texto_fundador(vagas)
    # 💎 23/11/26 (planos): o site fala a regra dos 3 planos (o Donate para o bar segue a regra de antes, no FAQ)
    taxa_txt = (planos_regra_txt() if not modelo_novo else app_regra_txt()) if sp['gw'] else ''
    momentos = sp['momentos']
    faq = _site_faq(taxa_txt, modelo_novo, fundador)
    # V6-05: bar logado que já paga vê "Seu plano está ativo → Painel", não "Assinar" de novo
    _b = _get_business()
    plano_em_dia = bool(_b and _b['plano_ativo'] and _tem_assinatura_ativa(_b['id']))
    # VDB-06 (16/10/26): bar na Efí não assina pelo Asaas (a mensalidade sai dos momentos) → nunca "Assinar". Ativo =
    # "Seu plano está ativo → Painel"; cancelado = "Abrir o painel" (o /assinar já mandava ele pro Meu dinheiro)
    efi_logado = bool(_b and _efi_para(_b))
    if efi_logado and _b['plano_ativo']:
        plano_em_dia = True
    preco_str = f"{PLANO['preco_cent'] / 100:.2f}"
    ld = [
        {'@context': 'https://schema.org', '@type': 'SoftwareApplication', '@id': 'https://www.4kitem.com.br/pubshow/#app',
         'name': 'PubShow',
         'applicationCategory': 'BusinessApplication', 'operatingSystem': 'Navegador (web)',
         'url': 'https://www.4kitem.com.br/pubshow/',
         'description': ('Jukebox digital para bar: a TV do bar vira jukebox, o cliente pede música de graça pelo QR Code, '
                         'sem baixar app, e paga no PIX só pelos momentos na TV, como parabéns e chamar o garçom.')
                        if (modelo_novo or not taxa_txt) else   # 🎵 07/12/26 (leva32): música grátis nos 3 planos
                        ('Jukebox digital para bar: a TV do bar vira jukebox, o cliente pede música de graça pelo QR Code, '
                         'sem baixar app, e '
                         'paga no PIX pelos momentos na TV, como parabéns e chamar o garçom. 3 planos: '
                         + ', '.join(NIVEIS[k]['nome'] for k in NIVEIS_ORDEM[:-1]) + f" e {NIVEIS['vip']['nome']}."),
         'offers': {'@type': 'Offer', 'price': preco_str, 'priceCurrency': 'BRL',
                    'url': 'https://www.4kitem.com.br/pubshow/#preco',
                    'priceSpecification': {'@type': 'UnitPriceSpecification', 'price': preco_str,
                                           'priceCurrency': 'BRL', 'unitCode': 'MON',
                                           'referenceQuantity': {'@type': 'QuantitativeValue', 'value': 1,
                                                                 'unitCode': 'MON'}}},
         'publisher': {'@type': 'Organization', 'name': '4KITEM',
                       'legalName': 'LESSMANN COMÉRCIO, SERVIÇOS E TECNOLOGIA LTDA',
                       'url': 'https://www.4kitem.com.br/'}},
        {'@context': 'https://schema.org', '@type': 'FAQPage',
         'mainEntity': [{'@type': 'Question', 'name': q,
                         'acceptedAnswer': {'@type': 'Answer', 'text': a}} for q, a in faq]},
    ]
    return render_template('pubshow/landing.html',
                           planos=PLANOS, canais=CANAIS,
                           total_videos=total_videos, total_canais=total_canais,
                           modelo_novo=modelo_novo, taxa=taxa, taxa_txt=taxa_txt, momentos=momentos,
                           donate_txt=' · '.join(f'{v:.0f}' for v in DONATE_VALORES['donate_bar']),
                           gorjeta_sem_taxa=bool(modelo_novo and rg['taxa_gorjeta'] <= 0),
                           # Lote D B (16/10/26): a calculadora e o texto leem o MESMO % do FAQ (era a garantia, que saiu)
                           mensal_pct=(rg['pct'] if modelo_novo else 0),
                           fundador_vagas=vagas, fundador_txt=fundador,
                           faq=faq, ld_json=ld, plano_em_dia=plano_em_dia, efi_logado=efi_logado,
                           planos_site=planos_site(),   # 💎 23/11/26: os 3 planos do #preco
                           calc_val=calc_val_basico(momentos),   # 💎 a calculadora: a média do Básico
                           empresa_cnpj=os.environ.get('EMPRESA_CNPJ', '').strip())


# ── Limite de tentativas (15/10/26) — login, admin e "esqueci a senha" ──────────
# Em memória, por processo (1 worker hoje). 5 erros em 15 min por IP OU por e-mail = espera.
_RL_LOCK = _threading.Lock()
_RL_FALHAS = {}            # chave -> [timestamps]
_RL_MAX, _RL_JANELA = 5, 15 * 60


def _ip_real():
    """IP do visitante: Cloudflare (CF-Connecting-IP) → 1º do X-Forwarded-For → remote_addr."""
    ip = request.headers.get('CF-Connecting-IP') or \
        (request.headers.get('X-Forwarded-For') or '').split(',')[0].strip() or request.remote_addr or ''
    return ip[:64]


def _rl_bloqueado(*chaves, max_n=_RL_MAX, janela=_RL_JANELA):
    agora = _time.time()
    with _RL_LOCK:
        for k in chaves:
            v = [t for t in _RL_FALHAS.get(k, []) if agora - t < janela]
            if v:
                _RL_FALHAS[k] = v
            else:
                _RL_FALHAS.pop(k, None)
            if len(v) >= max_n:
                return True
    return False


def _rl_falhou(*chaves):
    agora = _time.time()
    with _RL_LOCK:
        if len(_RL_FALHAS) > 5000:      # não cresce sem fim
            for k in [k for k, v in _RL_FALHAS.items() if not v or agora - v[-1] >= _RL_JANELA]:
                _RL_FALHAS.pop(k, None)
        for k in chaves:
            _RL_FALHAS.setdefault(k, []).append(agora)


def _rl_limpar(*chaves):
    with _RL_LOCK:
        for k in chaves:
            _RL_FALHAS.pop(k, None)


_RL_MSG = 'Muitas tentativas. Espere 15 minutos e tente de novo.'


@pubshow_bp.route('/entrar', methods=['GET', 'POST'])
def entrar():
    if session.get('pub_business_id'):
        return redirect('/pubshow/painel')
    erro = ''
    if request.method == 'POST':
        email    = request.form.get('email', '').strip().lower()
        senha    = request.form.get('senha', '')
        _chaves  = ('login_ip:' + _ip_real(), 'login_email:' + email)
        if _rl_bloqueado(*_chaves):
            return render_template('pubshow/entrar.html', erro=_RL_MSG), 429
        conn     = get_pubshow_db()
        b = conn.execute('SELECT * FROM pubshow_businesses WHERE email=?', (email,)).fetchone()
        conn.close()
        if b and check_password_hash(b['password_hash'], senha):
            session['pub_business_id']   = b['id']
            session['pub_business_nome'] = b['nome']
            session['pub_canal']         = b['canal_atual']
            conn2 = get_pubshow_db()
            conn2.execute("UPDATE pubshow_businesses SET ultimo_acesso=datetime('now','-3 hours') WHERE id=?", (b['id'],))
            conn2.commit(); conn2.close()
            _rl_limpar('login_email:' + email)
            return redirect('/pubshow/painel')
        _rl_falhou(*_chaves)
        erro = 'E-mail ou senha incorretos.'
    return render_template('pubshow/entrar.html', erro=erro)


@pubshow_bp.route('/sair')
def sair():
    session.pop('pub_business_id', None)
    session.pop('pub_business_nome', None)
    session.pop('pub_canal', None)
    return redirect('/pubshow/entrar')


# ── RECUPERAÇÃO DE SENHA ───────────────────────────────────────────────────────

def _pubshow_send_wa(telefone: str, mensagem: str) -> bool:
    """Envia mensagem WhatsApp via Evolution API. Retorna True se enviou."""
    evo_url  = os.environ.get('EVOLUTION_API_URL', '').rstrip('/')
    evo_key  = os.environ.get('EVOLUTION_API_KEY', '')
    instance = os.environ.get('PUBSHOW_WA_INSTANCE', '')
    if not evo_url or not evo_key or not instance:
        return False
    digits = re.sub(r'\D', '', telefone)
    if not digits.startswith('55'):
        digits = '55' + digits
    try:
        r = _requests.post(
            f'{evo_url}/message/sendText/{instance}',
            json={'number': digits + '@s.whatsapp.net', 'text': mensagem},
            headers={'apikey': evo_key},
            timeout=8
        )
        return r.status_code < 300
    except Exception as ex:
        log.warning('[PUBSHOW] WA send error: %s', ex)
        return False


def _avisar_donate_sistema(pedido_id):
    """27/10/26 (D6): o Donate para o sistema pago chega ao Diogo pelo WhatsApp que o PubShow JÁ usa (Evolution,
    PUBSHOW_ADMIN_PHONE; vazio = SUPORTE_WA). No máximo 20 por hora (anti-spam do número); acima disso só a lista do
    SaaS Admin. Nunca derruba a confirmação do PIX."""
    try:
        conn = get_pubshow_db()
        try:
            r = conn.execute(
                "SELECT p.nome_cliente, p.mensagem, p.valor_cobrado, b.nome AS bar, b.code FROM pubshow_pedidos p "
                "JOIN pubshow_businesses b ON b.id = p.business_id "
                "WHERE p.id=? AND p.tipo='donate_sistema' AND p.status='sistema'", (int(pedido_id),)).fetchone()
        finally:
            conn.close()
        if not r or _rl_bloqueado('donate_wa', max_n=20, janela=3600):
            return
        _rl_falhou('donate_wa')
        tel = (os.environ.get('PUBSHOW_ADMIN_PHONE', '') or '').strip() or SUPORTE_WA
        _1l = lambda x: ' '.join(str(x or '').split()) or '—'   # conserto 27/10/26: texto do cliente numa linha só
        # conferência final 28/10/26 (D1): o nome do bar também (o cadastro aceita quebra de linha e forjava "Valor:")
        msg = (f'💙 *Donate para o sistema*\nBar: {_1l(r["bar"])[:60]} ({_1l(r["code"])})\n'
               f'Valor: {_reais_curto(float(r["valor_cobrado"] or 0))}\nNome: {_1l(r["nome_cliente"])}\n'
               f'Recado: {_1l(r["mensagem"])}\n{datetime.now().strftime("%d/%m %H:%M")}')
        _threading.Thread(target=_pubshow_send_wa, args=(tel, msg), daemon=True).start()
    except Exception as ex:
        log.warning('[PUBSHOW] aviso do donate pro sistema #%s falhou: %s', pedido_id, ex)


_MSG_RECUPERAR = ('Se este e-mail estiver cadastrado, enviamos o link pra criar uma senha nova no WhatsApp '
                  'do número cadastrado (ou no próprio e-mail). O link vale 2 horas.')


@pubshow_bp.route('/recuperar', methods=['GET', 'POST'])
def recuperar_senha():
    """15/10/26: NUNCA mostra o link na tela (antes, com o WhatsApp fora, qualquer um tomava a conta);
    a mesma frase sempre (não revela quais e-mails existem); token com secrets; 5 pedidos por IP a
    cada 15 min e no máximo 1 envio por conta a cada 10 min (não vira metralhadora de WhatsApp)."""
    msg  = ''
    erro = ''
    if request.method == 'POST':
        _chave_ip = 'recuperar_ip:' + _ip_real()
        if _rl_bloqueado(_chave_ip):
            return render_template('pubshow/recuperar.html', msg='', erro=_RL_MSG), 429
        _rl_falhou(_chave_ip)
        email = request.form.get('email', '').strip().lower()
        conn  = get_pubshow_db()
        b = conn.execute(
            'SELECT * FROM pubshow_businesses WHERE email=?', (email,)
        ).fetchone() if email else None
        msg = _MSG_RECUPERAR
        # Já mandou um link nos últimos 10 min (o token vale 2 h) → não manda outro
        _recente = bool(b and b['reset_expires'] and
                        b['reset_expires'] > (datetime.now() + timedelta(hours=2, minutes=-10)).isoformat())
        if b and not _recente:
            token   = secrets.token_urlsafe(32)
            expira  = (datetime.now() + timedelta(hours=2)).isoformat()
            conn.execute(
                'UPDATE pubshow_businesses SET reset_token=?, reset_expires=? WHERE id=?',
                (token, expira, b['id'])
            )
            conn.commit()
            _base = os.environ.get('BASE_URL', 'https://www.4kitem.com.br')
            link = f'{_base}/pubshow/recuperar/{token}'
            sent = _pubshow_send_wa(
                b['telefone'] or '',
                f'🔐 *PUBSHOW — Redefinição de senha*\n\n'
                f'Olá, {b["nome"]}!\n\n'
                f'Clique no link abaixo para criar uma nova senha. O link expira em 2 horas.\n\n'
                f'{link}\n\n'
                f'Se não foi você que pediu, ignore esta mensagem.'
            )
            if not sent:
                # WhatsApp fora → vai pro e-mail cadastrado (é o dono que recebe, nunca a tela)
                _nome = _html_escape(b['nome'] or '')
                sent = _pubshow_enviar_email(
                    b['email'], 'PUBSHOW — link pra criar uma senha nova',
                    _email_html_base('Senha nova',
                        f'<p style="color:#e5e7eb;font-size:15px">Olá, {_nome}!</p>'
                        f'<p style="color:#e5e7eb;font-size:15px">Clique no link pra criar uma senha nova. Ele vale 2 horas.</p>'
                        f'<p><a href="{link}" style="color:#4ade80;font-weight:700">Criar senha nova</a></p>'
                        f'<p style="color:#9ca3af;font-size:13px">Se não foi você que pediu, ignore este e-mail.</p>'))
            if not sent:
                log.warning('[PUBSHOW] recuperar senha: WhatsApp e e-mail falharam (bar %s)', b['id'])
        conn.close()
    return render_template('pubshow/recuperar.html', msg=msg, erro=erro)


def _avisar_senha_trocada(b):
    """Avisa o dono no WhatsApp que a senha mudou (15/10/26) — em fundo, não segura a resposta."""
    tel, nome = (b['telefone'] or ''), (b['nome'] or '')
    if not tel:
        return
    def _envia():
        try:
            _pubshow_send_wa(tel, f'🔐 *PUBSHOW*\n\nOlá, {nome}! A senha do seu painel acabou de ser trocada.\n\n'
                                  f'Se não foi você, fale com o suporte agora.')
        except Exception as ex:
            log.warning('[PUBSHOW] aviso de senha trocada falhou: %s', ex)
    _threading.Thread(target=_envia, daemon=True).start()


@pubshow_bp.route('/recuperar/<token>', methods=['GET', 'POST'])
def recuperar_senha_form(token):
    conn = get_pubshow_db()
    b = conn.execute(
        "SELECT * FROM pubshow_businesses WHERE reset_token=? AND reset_expires>?",
        (token, datetime.now().isoformat())
    ).fetchone()
    conn.close()
    if not b:
        return render_template('pubshow/recuperar.html',
                               msg='', erro='Link inválido ou expirado. Solicite um novo.')
    erro = ''
    if request.method == 'POST':
        nova = request.form.get('senha', '')
        conf = request.form.get('confirma', '')
        if len(nova) < 6:
            erro = 'A senha deve ter ao menos 6 caracteres.'
        elif nova != conf:
            erro = 'As senhas não coincidem.'
        else:
            conn2 = get_pubshow_db()
            conn2.execute(
                'UPDATE pubshow_businesses SET password_hash=?, reset_token=NULL, reset_expires=NULL WHERE id=?',
                (generate_password_hash(nova), b['id'])
            )
            conn2.commit(); conn2.close()
            _avisar_senha_trocada(b)
            return redirect('/pubshow/entrar?ok=senha')
    return render_template('pubshow/recuperar_form.html', token=token, erro=erro)


@pubshow_bp.route('/bem-vindo')
@pubshow_login_required
def bem_vindo():
    """Página de onboarding pós-cadastro — guia o bar pelos primeiros passos."""
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')
    # Lote D B (16/10/26): modo Efí → a frase "Sem mensalidade do bolso…" no lugar do teste grátis + passo da conta Efí
    # 17/10/26 (caminho único): o bar recém-cadastrado ainda não tem conta (vende pela ponte): conta a lista
    _efi = _efi_lista(b)
    return render_template('pubshow/bem_vindo.html', b=dict(b), planos=PLANOS, canais=CANAIS,
                           nivel=_nivel_do_bar(b), musica_preco_txt=_musica_preco_txt(b),   # 💎 23/11/26: o Zero
                           musica_paga=_musica_paga(b), plano_frase=plano_frase_txt(b),   # (a regra que cobra)
                           efi_modo=_efi, sem_bolso_txt=(_texto_sem_bolso(b) if _efi else ''),
                           dica_2_bares=_dica_2_bares(_efi))


def _doc_norm(doc):
    """CPF/CNPJ sem pontuação e em maiúscula (16/10/26, V3-08: o CNPJ novo da Receita, de jul/2026,
    pode ter LETRAS nas 12 primeiras posições; antes o filtro de só-números apagava as letras)."""
    return re.sub(r'[^0-9A-Z]', '', str(doc or '').upper())


def _doc_valido(doc):
    """CPF (11) ou CNPJ (14, numérico ou alfanumérico) com dígito verificador certo (mesma regra do pubshow_pay.doc_valido)."""
    d = _doc_norm(doc)
    if len(d) == 11 and d.isdigit() and d != d[0] * 11:
        for n in (9, 10):
            soma = sum(int(d[i]) * (n + 1 - i) for i in range(n))
            if int(d[n]) != (soma * 10 % 11) % 10:
                return False
        return True
    if len(d) == 14 and d[12:].isdigit() and d != d[0] * 14:
        for n in (12, 13):
            pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2] if n == 12 else [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
            r = sum((ord(d[i]) - 48) * pesos[i] for i in range(n)) % 11   # letra = ASCII − 48 (A=17)
            if int(d[n]) != (0 if r < 2 else 11 - r):
                return False
        return True
    return False


# Lote D A6 (16/10/26): saiu o _SQL_DOC_DIGITOS (só servia pra trava "1 teste por CPF/CNPJ", que caiu)


@pubshow_bp.route('/cadastro', methods=['GET', 'POST'])
def cadastro():
    """15/10/26: plano único (o ?plano= da URL é ignorado — link velho/errado não trava mais o
    cadastro em silêncio); CPF/CNPJ só dígitos e com dígito verificador; sem a trava "1 teste por IP"
    (no 4G muita gente divide o mesmo IP — barrava dono de bar de verdade); erro genérico na tela
    (detalhe no log); os campos voltam preenchidos (`form`) quando dá erro."""
    if session.get('pub_business_id'):
        return redirect('/pubshow/painel')
    erro = ''
    plano_sel = 'bar'
    form = {}
    if request.method == 'POST':
        nome     = request.form.get('nome', '').strip()
        tipo     = request.form.get('tipo', 'bar')
        email    = request.form.get('email', '').strip().lower()
        telefone = request.form.get('telefone', '').strip()
        cpf_cnpj = _doc_norm(request.form.get('cpf_cnpj', ''))
        senha    = request.form.get('senha', '')
        cupom_cod= request.form.get('cupom', '').strip()
        form = {'nome': nome, 'email': email, 'telefone': telefone,
                'cpf_cnpj': request.form.get('cpf_cnpj', '').strip(), 'cupom': cupom_cod}
        ip_cliente = _ip_real()   # só registro (signup_ip); não bloqueia mais nada
        if not all([nome, email, telefone, senha, cpf_cnpj]):
            erro = 'Preencha todos os campos obrigatórios.'
        elif len(senha) < 6:
            erro = 'A senha deve ter ao menos 6 caracteres.'
        elif not _doc_valido(cpf_cnpj):
            erro = 'CPF ou CNPJ inválido. Confere os números.'
        else:
            # Lote D A6 (16/10/26, aprovado pelo Diogo): 2º bar com o MESMO CPF/CNPJ é liberado (dono de 2 bares).
            # Saiu a trava "1 teste por CPF/CNPJ"; o e-mail continua único (cada bar entra com o seu). Os 2 bares
            # podem usar a mesma conta Efí do mesmo titular (o titular é conferido contra o CPF/CNPJ do cadastro).
            try:
                code  = _gerar_code()
                jtoken = _gerar_jukebox_token()
                # Aplica cupom — estende trial se válido
                trial_dias = 7
                # VDB-01 (16/10/26): bar que nasce na Efí não tem teste grátis — o cupom é ignorado (nem gasta uso)
                if cupom_cod and _efi_cadastro_novo():
                    cupom_cod = ''
                # 17/10/26 (decisão 6): o 2º bar do mesmo CPF/CNPJ nasce SEM teste grátis (plano_ativo=0, teste vencido) e
                # entra direto no Assinar. Na Efí não existe teste grátis (o interruptor é o plano_ativo). O cupom de
                # teste não vale (nem gasta uso).
                _cx = get_pubshow_db()
                try:
                    _sem_teste = (not _efi_cadastro_novo()) and _doc_ja_tem_bar(_cx, cpf_cnpj)
                finally:
                    _cx.close()
                if _sem_teste:
                    cupom_cod, trial_dias = '', 0
                cupom_dados = _aplicar_cupom(cupom_cod) if cupom_cod else None
                if cupom_dados and cupom_dados['tipo'] == 'trial':
                    trial_dias = int(cupom_dados['valor'])
                conn = get_pubshow_db()
                try:
                    # sem teste (decisão 6): o "teste" já nasce vencido (1 min atrás), nem o 1º segundo fica aberto
                    trial = (datetime.now() + (timedelta(minutes=-1) if _sem_teste else timedelta(days=trial_dias))).isoformat()
                    # Lote D A1: o bar guarda o preço do DIA do cadastro (PUBSHOW_PLANO_CENT agora).
                    # 17/10/26 (decisão 8): a vaga de fundador NÃO é mais dada no cadastro — só no 1º pagamento de
                    # verdade (assinatura paga no Asaas ou mensalidade saindo de um momento na Efí): _virar_fundador.
                    cur = conn.execute(
                        '''INSERT INTO pubshow_businesses
                           (nome, tipo, email, telefone, cpf_cnpj, password_hash, code,
                            plano, plano_ativo, canal_atual, trial_ends, jukebox_token, signup_ip, plano_cent, nivel)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (nome, tipo, email, telefone, cpf_cnpj,
                         generate_password_hash(senha), code, plano_sel, 0 if _sem_teste else 1, 'rock', trial,
                         jtoken, ip_cliente, _plano_cent(), _nivel_cadastro())   # 💎 23/11/26: o plano que o site vendeu
                    )
                    conn.commit()
                    b = conn.execute('SELECT * FROM pubshow_businesses WHERE email=?', (email,)).fetchone()
                finally:
                    # Lote D (16/10/26): fecha SEMPRE. Antes o e-mail repetido (UNIQUE) deixava esta conexão aberta com
                    # a transação do INSERT, e o banco ficava travado pra escrita ("database is locked") até o GC
                    conn.close()
                if _sem_teste:
                    log.info('[PUBSHOW] cadastro: bar %s é o 2º+ do mesmo CPF/CNPJ — sem teste grátis', b['id'])
                session['pub_business_id']   = b['id']
                session['pub_business_nome'] = b['nome']
                session['pub_canal']         = b['canal_atual']
                # Agenda sequência de emails de onboarding (sem teste grátis: só boas-vindas e dica, nada de "teste acaba")
                try:
                    _agendar_emails_onboarding(b['id'], trial, sem_teste=_sem_teste)
                except Exception:
                    pass
                return redirect('/pubshow/assinar/bar' if _sem_teste else '/pubshow/bem-vindo')
            except Exception as ex:
                if 'UNIQUE' in str(ex):
                    erro = ('Este e-mail já está cadastrado. Faça login. Tem mais de um bar? '
                            'Cadastre cada um com um e-mail diferente.')
                else:
                    log.exception('[PUBSHOW] erro no cadastro (%s)', email)
                    erro = 'Não deu pra criar a conta agora. Tenta de novo em instantes ou fale com o suporte.'
    # Lote D B (16/10/26): o cadastro fala do jeito do modo em que o bar NOVO vai nascer (Efí só com EFI_BARES='*')
    _efi = _efi_cadastro_novo()
    return render_template('pubshow/cadastro.html', erro=erro,
                           planos=PLANOS, plano_sel=plano_sel,
                           tipos=TIPOS_ESTABELECIMENTO, form=form,
                           efi_modo=_efi, sem_bolso_txt=(_texto_sem_bolso() if _efi else ''),
                           dica_2_bares=_dica_2_bares(_efi))


# ── TV PLAYER (roda na tela do bar) ───────────────────────────────────────────

# 📸 10/12/26 (leva34, fatia 1a; plano_v3 seção 3): fotos do próprio bar ENTRE as músicas, só no Premium (vip). Só nós
# pomos a foto (admin: upload-slide + "Ligar fotos na TV"); o dono apaga pelo cartão Propaganda. A lista sai do anuncios_json
# (zero tabela nova, zero chave nova no /api/status): as imagens sem 'off', em ordem de envio (as do admin e a do bar).
# Liga só com pelo menos 1 imagem do admin sem 'off'. Ligada, a propaganda antiga ("a cada 3") não passa na TV.
_FOTO_TETO_BYTES = 600 * 1024   # arte que o admin sobe pra bar vip (o Diogo exporta JPEG 1920 px até 400 KB)


def _fotos_cfg():
    """(segundos da foto, a cada quantas músicas). Env lida na hora; torta = padrão; fora da faixa = encosta na ponta."""
    seg = max(4, min(9, _env_int('PUBSHOW_FOTOS_SEG', 5)))
    cada = max(1, min(9, _env_int('PUBSHOW_FOTOS_CADA', 1)))
    return seg, cada


def _foto_tv_ok(code, url):
    """📸 Revisão da 1a: só vira foto o arquivo que está na pasta DESTE bar e tem até 600 KB. A imagem do próprio bar
    (o painel aceita até 8 MB) baixa durante o clipe na TV box: pesada ou sumida, fica fora das fotos."""
    p = str(url).split('/')
    if len(p) != 5 or p[:3] != ['', 'pubshow', 'slide'] or p[3] != code \
       or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', p[4]) or '..' in p[4]:
        return False
    try:
        return os.path.getsize(os.path.join(_SLIDES_DIR, code, p[4])) <= _FOTO_TETO_BYTES
    except OSError:
        return False


def _fotos_tv(b):
    """(fotos_on, [urls]) do bar. Fora do vip, ou sem imagem do admin ligada: (False, [])."""
    import json as _json
    if _nivel_do_bar(b) != 'vip':
        return False, []
    try:
        lista = _json.loads(b['anuncios_json'] or '[]')
    except Exception:
        lista = []
    imgs = [s for s in (lista if isinstance(lista, list) else [])
            if isinstance(s, dict) and s.get('tipo') == 'imagem' and s.get('url') and not s.get('off')
            and _foto_tv_ok(b['code'], s['url'])]
    if not any(s.get('admin') for s in imgs):
        return False, []
    return True, [str(s['url']) for s in imgs]


@pubshow_bp.route('/tv/<code>')
def tv(code):
    conn = get_pubshow_db()
    b = conn.execute('SELECT * FROM pubshow_businesses WHERE code=?', (code,)).fetchone()
    if not b:
        conn.close()
        return 'Estabelecimento não encontrado', 404
    if _efi_para(b):
        # Lote D A3 (16/10/26): bar pausado (60 dias sem momento pago) → a TV mostra "pausado, fale com o suporte"
        # e volta sozinha quando o suporte reativar (a tela pergunta o /api/status)
        _pz = _efi_pausa(b)
        if _pz and _pz['pausado']:
            conn.close()
            return render_template('pubshow/tv_pausado.html', b=dict(b), msg=MSG_PAUSADO)
    import json as _json
    canal_key = b['canal_atual'] or 'rock'
    canal     = CANAIS.get(canal_key, CANAIS['rock'])
    # 20/10/26: no modo fundo (Esporte + música) o esporte é o fundo; o YouTube da TV só toca a música
    fundo_clipes = _fundo_clipes(b)
    _temas_tv = _so_musica(_temas_do_bar(b)) if fundo_clipes else _temas_do_bar(b)
    videos    = _videos_do_canal(canal_key, bloqueados=_videos_bloqueados(b), temas=_temas_tv, legado=_legado(b))
    _nt = _artistas_bloqueados(b)   # 🚫 22/10/26: "Não tocar aqui" — a TV também não toca
    videos = [v for v in videos if not _nao_toca(_nt, v.get('titulo'), v.get('artista'))] if _nt else videos
    # 1) Filtra canais pelo plano do bar (grupos_tv)
    canais_plano = _plano_canais_permitidos(dict(b))
    # 2) Filtra pelos temas que o bar habilitou dentro do que o plano permite
    try:    temas_hab = _json.loads(b['temas_habilitados'] or 'null')
    except: temas_hab = None
    # 29/10/26 (estilos 2, pendência 1 do diagnóstico): com estilo escolhido, o menu 🎵 = SÓ os botões acesos no painel
    # (o salvo, _estilo_estado) + "🎶 Mistura" com 2 ou mais (volta à mistura). canais_estilo = a troca automática da TV
    # ("Tema temporariamente indisponível") só anda dentro dele. Sem estilo (Variado, nunca escolheu) = como antes.
    _ac_tv = [k for k in _estilo_estado(b)['acesos'] if ESTILOS_BAR[k]['temas']] if temas_hab else []
    canais_estilo = None
    if _ac_tv:
        canais_tv = {ESTILOS_BAR[k]['canal']: canais_plano[ESTILOS_BAR[k]['canal']] for k in _ac_tv
                     if ESTILOS_BAR[k]['canal'] in canais_plano}
        if len(_ac_tv) >= 2 and 'variado' in canais_plano:
            canais_tv['variado'] = dict(CANAIS['variado'], nome='Mistura')
            if canal_key == 'variado':
                canal = canais_tv['variado']
        elif len(_ac_tv) == 1 and ESTILOS_BAR[_ac_tv[0]].get('pacote') and 'variado' in canais_plano:
            # 14/12/26 (fatia 2): 1 pacote aceso = o menu e o selo dizem o botão ("🌎 De fora"), não "Variado"
            _pe = ESTILOS_BAR[_ac_tv[0]]
            canais_tv['variado'] = dict(CANAIS['variado'], nome=_pe['nome'], emoji=_pe['emoji'])
            if canal_key == 'variado':
                canal = canais_tv['variado']
        canais_estilo = list(canais_tv)
        if canal_key not in canais_tv:
            canais_tv[canal_key] = CANAIS.get(canal_key, CANAIS['rock'])
    elif temas_hab:
        canais_tv = {k: v for k, v in canais_plano.items() if k in temas_hab}
        # Garante que o canal atual sempre aparece
        if canal_key not in canais_tv:
            canais_tv[canal_key] = CANAIS.get(canal_key, CANAIS['rock'])
    else:
        canais_tv = canais_plano
    try:    anuncios = _json.loads(b['anuncios_json'] or '[]')
    except: anuncios = []
    # Slides do sistema: DESLIGADOS desde 11/09/26 (só propaganda que o gerente do bar lançar aparece na TV).
    # 16/10/26 (B7): saiu a consulta que a TV nunca usava.
    conn.close()
    fotos_on, fotos = _fotos_tv(b)   # 📸 10/12/26: fotos ligadas = a roda antiga da propaganda sai da TV
    if fotos_on:
        anuncios = []
    elif isinstance(anuncios, list):
        # "Tirar fotos da TV" (admin) marca 'off': a imagem tirada também não volta pela roda antiga. Sem 'off' = igual
        anuncios = [s for s in anuncios if not (isinstance(s, dict) and s.get('off'))]
    foto_s, foto_c = _fotos_cfg()

    # Gera QR do Jukebox server-side — mais confiável que API externa
    _jk_token = b['jukebox_token'] or b['code']
    _jk_url   = f"https://www.4kitem.com.br/pubshow/jukebox/{_jk_token}"
    try:
        import qrcode as _qrcode, io as _io, base64 as _base64
        _qr = _qrcode.QRCode(version=None,
                              error_correction=_qrcode.constants.ERROR_CORRECT_M,
                              box_size=7, border=2)
        _qr.add_data(_jk_url)
        _qr.make(fit=True)
        _img = _qr.make_image(fill_color='black', back_color='white')
        _buf = _io.BytesIO()
        _img.save(_buf, format='PNG')
        tv_qr_b64 = _base64.b64encode(_buf.getvalue()).decode()
    except Exception:
        tv_qr_b64 = None

    return render_template('pubshow/tv.html', b=dict(b), canal=canal,
                           canal_key=canal_key, videos=videos, canais=canais_tv,
                           anuncios=anuncios, qr_preco_txt=_qr_preco_tv(b),
                           tv_musica_txt=_tv_musica_txt(b),   # 💎 23/11/26: 'R$ 2' no Zero, 'GRÁTIS' nos outros
                           # 📸 10/12/26: o bloco das fotos só existe na página com fotos_on (bar não vip = página de antes)
                           # (só o nome do arquivo: a pasta /pubshow/slide/<code>/ a TV monta; poupa ~33 B por foto)
                           fotos_on=fotos_on, fotos=[u.rsplit('/', 1)[1] for u in fotos], foto_s=foto_s, foto_c=foto_c,
                           tv_qr_b64=tv_qr_b64, jukebox_url=_jk_url,
                           precos_canto=_precos_canto_tv(b),   # 24/10/26 (momentos no telão, visual): o canto das cenas
                           canais_estilo=canais_estilo,   # 29/10/26: a troca automática não sai do estilo do bar
                           # 🔇 17/10/26: grupo de TODO canal (o painel pode pôr a TV num canal fora da lista dela)
                           grupos_canal={k: v.get('grupo', 'musica') for k, v in CANAIS.items()},
                           # 20/10/26: grupo de cada CATEGORIA (canais de 1 categoria só): o mudo decide pelo vídeo,
                           # porque o 'variado' (2+ estilos acesos) mistura música e esporte na mesma lista
                           grupos_cat={v['cat']: v.get('grupo', 'musica') for v in CANAIS.values()
                                       if isinstance(v.get('cat'), str)},
                           # 20/10/26: categoria → botão do Estilo do bar (⚽ Esporte, 🎸 Rock…): o selo da faixa no 'variado'
                           rotulos_cat={t: f"{e['emoji']} {e['nome']}" for e in ESTILOS_BAR.values()
                                        for t in (e.get('temas') or [])},
                           fundo_clipes=fundo_clipes,   # 20/10/26: esporte no fundo + clipe na janela (None = desligado)
                           # 🎤 29/10/26: modo karaokê (a coluna diz quem canta, o QR fica sempre). Desligado = o HTML de
                           # sempre, byte a byte (cada pedaço do karaokê no tv.html está dentro de {% if karaoke %})
                           # 09/11/26 (V2b): karaoke = bar no piloto E modo ligado (_K.ligado já exige o piloto), só pra
                           # carregar o CSS e o JS do palco. Quem vira palco é o PEDIDO: o /api/status manda 'k': 1 só na
                           # linha de cantor (pedido_musica e itens da fila); ⚡ e grátis tocam como no bar sem o modo
                           karaoke=_K.ligado(b),
                           # 🎤 03/11/26 (V2a): a env deixa este bar cobrar. A TV nunca mostra valor nem "pago"
                           karaoke_pix=(_K.ligado(b) and _K.pix_permitido(b)))


def _qr_preco_tv(b):
    """Texto de preço do QR fixo da TV. O "furar a fila" = o MESMO que o celular mostra (preço do bar + taxa
    de serviço do PIX automático). 16/10/26: antes a TV dizia R$ 7 e o celular R$ 8; R$ 7,50 virava "R$ 8".
    Bar que desligou o furar a fila: só "GRÁTIS". V-S5-06: o /api/status manda este texto também, então o
    happy hour que começa/acaba com a TV aberta muda o preço da TV junto com o do celular."""
    fura = _furar_preco_tv(b)
    _mus = ('música ' + _musica_preco_txt(b)) if _musica_paga(b) else 'GRÁTIS'   # 💎 23/11/26: no Zero a música é paga
    if fura is None:
        return _mus
    pix = bool(_gateway_ativo(b) or (b['requer_pix'] and b['pix_key']))
    return f'{_mus} · furar a fila {fura}' + (' no PIX' if pix else '')


def _furar_preco_tv(b):
    """'R$ 5' / 'R$ 4' / 'R$ 7,50': o furar a fila que o celular cobra (preço do bar + taxa do PIX), ou None se o bar
    desligou o furar. 22/10/26: separado do _qr_preco_tv pra fila do canto da TV ("⚡ Furar R$ 5") e o QR nunca
    divergirem, nem no happy hour."""
    if 'flash' not in _tipos_disponiveis(b):
        return None
    _fl = round(_precos_do_bar(b)[0]['flash']['preco'] + _taxa_pix_bar(b, 'flash'), 2)
    return 'R$ ' + (f'{_fl:.0f}' if abs(_fl - round(_fl)) < 0.005 else f'{_fl:.2f}').replace('.', ',')


_TIPOS_CANTO_TV = ('flash', 'parabens', 'dedicatoria', 'brinde', 'chegada', 'casamento', 'donate_bar', 'cantada',
                   'salve', 'vip')   # 27/10/26: 'gorjeta' → 'donate_bar'. 🚀 23/11/26: + o super (na vinheta dele)


def _precos_canto_tv(b):
    """24/10/26 (momentos no telão, visual; decisão do Diogo: "no canto do QR fica o convite de cada momento com o preço
    do bar"): {tipo: 'R$ 6'} com o MESMO número que o cardápio do celular mostra no cartão daquele tipo (jukebox.html:
    preço do bar + o R$ 1 do app do pix_conv; o donate sem somar o app, porque o cardápio mostra "R$ 5+"). Tipo que o bar
    desligou fica de fora (a TV chama pra música grátis). Nunca derruba a TV nem o status."""
    try:
        precos = _precos_do_bar(b)[0]
        disp = _tipos_disponiveis(b)
        conv = _taxa_pix_bar(b, 'flash')
    except Exception:
        return {}
    out = {}
    for k in _TIPOS_CANTO_TV:
        if k not in disp or k not in precos:
            continue
        v = precos[k]['preco'] + (0 if k in TIPOS_DONATE else conv)
        # a regra do macro brl() do jukebox.html, igualzinha: inteiro sem centavos, senão com 2 casas
        out[k] = 'R$ ' + (f'{v:.0f}' if v == int(v) else f'{v:.2f}').replace('.', ',')
    return out


# ── JUKEBOX MOBILE (cliente do bar escaneia QR) ───────────────────────────────

def _nome_tv(nome, n=20):
    """Nome na TV: até n letras, cortando no último espaço ('Maria Eduarda Albuquerque' → 'Maria Eduarda')."""
    nome = ' '.join((nome or '').split())
    if len(nome) <= n:
        return nome
    corte = nome[:n]
    if nome[n] != ' ' and ' ' in corte:
        corte = corte[:corte.rfind(' ')]
    return corte.strip()


# 25/10/26 (leva 1 da fama, BRIEF_LEVA1_FRASES_NOME; Diogo ~01h15): o nome do ⚡ furar é o único texto que vai pra TV
# sem o OK de ninguém (49 vezes numa noite). Só o nome da pessoa: até 3 palavras, sem número, sem "@" e sem a palavra
# "mesa"/"mesas" (maiúscula e acento não contam). Vale no nome COMO A TV ESCREVE (sem caractere invisível, espaços
# juntados, cortado em 20 letras por palavra): o mesmo texto que passa pelo filtro de palavrão. O servidor manda; o
# celular repete a regra (_nomeFurarRuim do jukebox.html) só pra avisar antes do PIX. Os outros momentos não mudam.
MSG_NOME_FURAR = 'Põe só o teu nome (até 3 palavras).'
_MESA_PALAVRA = re.compile(r'(?<![^\W\d_])mesas?(?![^\W\d_])')   # a palavra inteira: "Mesada" e "Ramesa" passam


def _nome_furar_ruim(nome):
    """True se o nome do ⚡ furar não é só um nome: mais de 3 palavras, número, "@" ou a palavra "mesa"/"mesas".
    Vazio = False (vale o "Informe seu nome." de hoje)."""
    import unicodedata
    t = _nome_tv(_sem_invisiveis(nome))
    if not t:
        return False
    if len(t.split(' ')) > 3:
        return True
    # como o filtro de palavrão: sem acento e sem maiúscula, e o invisível que fica (o "junta emoji") não parte a palavra
    n = unicodedata.normalize('NFKD', t).casefold()
    n = ''.join(c for c in n if not unicodedata.combining(c) and unicodedata.category(c) not in ('Mn', 'Me', 'Cf'))
    return bool(re.search(r'\d', n)) or '@' in n or bool(_MESA_PALAVRA.search(n))


def _ponte_pix_vivo(row) -> bool:
    """Ponte Efí: a cobrança vale 15 min (_efi_criar_cobranca_jukebox, expira=900). Margem de 1 min pro cliente pagar."""
    try:
        criado = datetime.strptime(str(row['created_at'])[:19], '%Y-%m-%d %H:%M:%S')
    except Exception:
        return False
    return (datetime.utcnow() - criado).total_seconds() < 14 * 60


def _pix_pendente_de_pedido(b, row, precos_bar):
    """Tela do PIX de um pedido que JÁ existe (16/10/26, crítico C2): o celular que recarrega a página
    (volta do app do banco) ou reenvia o mesmo pedido vê o MESMO PIX, nunca uma 2ª cobrança."""
    row = dict(row)
    via_asaas = bool(row.get('asaas_payment_id'))
    cobrado = row.get('valor_cobrado')
    efi_tela = {}   # Lote C, fatia b: {'efi': True, 'expira_min', 'expira_hora'} só no pedido da Efí
    if via_asaas and cobrado is not None:
        # 27/10/26 (D3): o item é a parte do bar GRAVADA (pedido antigo = o item; novo = total − app) e a do app é o resto
        valor = float(cobrado)
        item = float(row.get('valor') or 0)
        taxa = round(valor - item, 2)
    elif via_asaas:
        # crítico dinheiro B3 (17/10/26): PIX do Asaas de antes do deploy (sem valor_cobrado) = item + R$ 1 do app
        item = float(row.get('valor') or 0)
        taxa = PIX_TAXA_CONVENIENCIA
        valor = round(item + taxa, 2)
    elif row.get('efi_txid') and cobrado is not None:
        # ponte Efí (junção 17/10/26): valor = o item (do bar), valor_cobrado = item + taxa; o recebedor é a conta
        # Efí do PubShow (não o bar): a tela não mostra "Recebedor"
        valor = float(cobrado)
        item = float(row.get('valor') or 0)
        taxa = round(valor - item, 2)
        efi_tela = {'via_efi': True}
    elif row.get('via_gateway') and cobrado is not None and _efi_ligado():
        # Lote C (16/10/26): pedido da Efí — valor = o item (do bar), valor_cobrado = item + taxa de serviço;
        # confirma sozinho (a tela consulta a Efí), como no Asaas
        valor, item = float(cobrado), float(row.get('valor') or 0)
        taxa = round(valor - item, 2)
        via_asaas = True
        # fatia b (16/10/26): a tela da Efí diz quanto tempo o QR ainda vale ("vale 15 min")
        try:
            _cx = _pp_conn()
            try:
                _c = _cx.execute('SELECT expira_em FROM pubshow_pay_cobrancas WHERE pedido_id=?', (row['id'],)).fetchone()
            finally:
                _cx.close()
            efi_tela = dict(_efi_validade(_c['expira_em'] if _c else ''), efi=True)
        except Exception:
            efi_tela = {'efi': True}
    else:
        valor = item = float(row.get('valor') or 0)
        taxa = 0.0
    if row.get('karaoke_pago'):
        # 🎤 03/11/26 (V2a): validade também na ponte; música e nome pro "Gerar outro PIX" depois de recarregar
        efi_tela = dict(efi_tela, **_karaoke_pix_validade(row), kara_vid=row.get('youtube_id') or '',
                        kara_tit=row.get('titulo_pedido') or '', kara_nome=row.get('nome_cliente') or '',
                        kara_mesa=row.get('karaoke_mesa') or '')   # 🎤 18/11/26: a mesa do cantor (antes do deploy: '')
    t = precos_bar.get(row.get('tipo')) or TIPOS_PEDIDO.get(row.get('tipo')) or {}
    payload = row.get('pix_payload') or ''
    return {**efi_tela,
        'pedido_id':  row['id'],
        'payload':    payload,
        'qr_b64':     _pix_qr_b64(payload) if payload else '',
        'valor':      valor,
        'valor_item': item,
        'taxa_conv':  taxa,
        'recebedor':  '' if row.get('efi_txid') else (b.get('pix_nome_recebedor') or b.get('nome')),
        'tipo_nome':  t.get('nome', row.get('tipo')),
        'tipo_emoji': t.get('emoji', '🎵'),
        'tipo':       row.get('tipo'),
        'via_asaas':  via_asaas or bool(row.get('efi_txid')),   # ponte Efí também confirma sozinha (sem "Já paguei")
        # 🎵 29/11/26 (leva29): a música que vai junto e o tema do 🎂 (a tela do PIX conta o que vem depois)
        'musica_tit': _yt_titulo_limpo(row.get('musica_tit') or '') if row.get('musica_yt') else '',
        'parab_tema': (_PT.ficha(row.get('parab_tema')) or {}).get('nome', ''),
    }


@pubshow_bp.route('/jukebox/<token>', methods=['GET', 'POST'])
# 16/10/26 (C2): GET da tela de um PIX já criado — o celular troca a URL pra cá (history.replaceState)
# depois do POST, então recarregar/voltar do banco reabre o MESMO PIX. Só abre pro mesmo celular (?c=).
@pubshow_bp.route('/jukebox/<token>/pix/<int:pix_id>', methods=['GET'])
def jukebox(token, pix_id=None):
    conn = get_pubshow_db()
    # Busca por jukebox_token primeiro; fallback para code (retrocompatibilidade)
    b = conn.execute(
        'SELECT * FROM pubshow_businesses WHERE jukebox_token=?', (token,)
    ).fetchone()
    if not b:
        b = conn.execute(
            'SELECT * FROM pubshow_businesses WHERE code=?', (token,)
        ).fetchone()
    conn.close()
    if not b:
        return render_template('pubshow/qr_invalido.html'), 404
    if b['suspenso']:
        # texto neutro (16/10/26, CEL-33): o dono que testa não pode achar que o QR quebrou
        return render_template('pubshow/qr_invalido.html', suspenso=True), 403
    b = dict(b)  # converte para dict — sqlite3.Row não tem .get() em Python < 3.12
    _efi   = _efi_para(b)          # Lote C (16/10/26): este bar cobra pela Efí com SPLIT (lista + conta Efí aceita)
    _ponte = _ponte_efi_para(b)    # ponte Efí (lista, sem conta aceita: conta Efí do PubShow); nunca junto do split
    _gw    = _gateway_ativo(b)     # Asaas, ponte ou split: cliente paga item + taxa, confirma sozinho

    sucesso      = None
    erro         = ''
    erro_tipo    = ''   # crítico leigo (17/10/26): 'gratis_espera' | 'musica_na_fila' | 'musica_longa' → a tela age diferente
    pix_pendente = None
    status_http  = 200
    _nome_lembrar = ''   # o nome que o celular lembra (no parabéns é o de quem MANDA, não o do aniversariante)
    _kara_mesa    = ''   # 🎤 18/11/26: a mesa do cantor ('7' / 'BALCÃO'): o microfone vai até ela
    ip_cliente   = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()
    # Identidade por CELULAR (11/09/26): no Wi-Fi do bar todos os clientes saem com o mesmo IP, então
    # limite/hora e dedup de 60 s por IP barravam o 2º cliente. O celular manda um client_id
    # (localStorage) e ele vira parte da chave; sem JS/localStorage cai no IP puro como antes.
    _cid = (request.form.get('client_id') or '').strip()
    if re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _cid):
        ip_cliente = f'{ip_cliente}#{_cid}'
    else:
        _cid = ''

    # Aviso temporário
    aviso = None
    if b['aviso_jukebox']:
        expira = b['aviso_expira'] or ''
        if not expira or expira > datetime.now().isoformat():
            aviso = b['aviso_jukebox']

    # Verifica horário e status
    aberto, motivo_fechado = _jukebox_aberto(b)
    tipos_bar              = _tipos_disponiveis(b)
    precos_bar, hh_desconto = _precos_do_bar(b)
    # 🎤 09/11/26 (V2b): "é karaokê" deixou de ser estado do bar e passou a ser da requisição. Só o pedido que vem do
    # cartão 🎤 (POST com karaoke=1) é karaokê; com o modo ligado o resto do cardápio segue as regras de sempre
    _kara_bar_rota         = _karaoke_cobranca(b) if _K.ligado(b) else None   # o cartão 🎤 aceso (decisão D2: só cobrando)
    _kara_pedido           = request.method == 'POST' and request.form.get('karaoke') == '1'
    _kara                  = _kara_pedido and _K.ligado(b)
    # 🎤 03/11/26 (V2a): 'ponte' ou 'split' se ESTE pedido novo paga; None = não paga (na V2b: recusado, sem karaokê grátis)
    _kara_rota             = _kara_bar_rota if _kara else None
    _kara_pix              = bool(_kara_rota)

    # banner do happy hour = maior desconto real dos cards visíveis, não o % do painel (piso R$ 5, 15/10/26)
    hh_desconto = _hh_maior_desconto(precos_bar, tipos_bar)

    if pix_id is not None and request.method == 'GET':
        _c = (request.args.get('c') or '').strip()
        _row = None
        if re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _c):
            _cx = get_pubshow_db()
            _row = _cx.execute('SELECT * FROM pubshow_pedidos WHERE id=? AND business_id=?', (pix_id, b['id'])).fetchone()
            _cx.close()
        if not _row or not (_row['ip_cliente'] or '').endswith('#' + _c) or not _row['pix_payload']:
            return redirect(f'/pubshow/jukebox/{token}')
        pix_pendente = _pix_pendente_de_pedido(b, _row, precos_bar)

    if request.method == 'POST':
        if not aberto:
            erro = motivo_fechado
        elif _limite_atingido(b, ip_cliente):
            erro = 'Muitos pedidos em pouco tempo. Aguarde um momento.'
        else:
            tipo          = request.form.get('tipo', '')
            # nome na TV: até 20 letras (16/10/26, B9), cortando no último espaço (C2)
            # 24/10/26 (F3-2): todo texto que vai pra TV perde o caractere invisível antes do filtro
            nome_cliente  = _nome_tv(_sem_invisiveis(request.form.get('nome_cliente', '')))
            if _kara:
                nome_cliente = _K.nome_curto(nome_cliente)   # 🎤 "Teu nome na TV": até 14 letras (apelido)
                # 🎤 18/11/26 (mesa do cantor): "Tô no balcão" = BALCÃO; senão só o número ('mesa 07' → '7', o mesmo do 🙋)
                _kara_mesa = (_K.BALCAO if request.form.get('balcao') == '1'
                              else _mesa_garcom(request.form.get('mesa', '')))
            if tipo == 'garcom':
                nome_cliente = _mesa_garcom(request.form.get('nome_cliente', ''))   # 🙋 15/11/26: a MESA vai no nome
            mensagem      = _sem_invisiveis(request.form.get('mensagem', '')).strip()[:RECADO_MAX]   # 16/11/26 (L2): 80 → 60
            # 🎵 29/11/26 (leva29): 💌 🍻 😏 = "pra quem" + texto de até 80 letras; a música que vai junto (opcional, 🎂 💌 🍻
            # 😏 📣); o tema do 🎂 (sem tema = a cena de antes: página aberta antes da subida)
            para_quem = ''
            if tipo in TIPOS_DE_PARA:
                mensagem  = _sem_invisiveis(request.form.get('mensagem', '')).strip()[:DE_PARA_TEXTO_MAX]
                para_quem = _nome_tv(_sem_invisiveis(request.form.get('para_quem', '')))
            _mm_yt  = (request.form.get('musica_yt') or '').strip() if tipo in TIPOS_COM_MUSICA else ''
            _mm_tit = _sem_invisiveis(request.form.get('musica_tit', '')).strip()[:80] if _mm_yt else ''
            _ptema  = _parab_tema_ok(request.form.get('tema')) if tipo == 'parabens' else ''
            if _ptema:
                mensagem = ''   # 🎂 com tema: o cliente só digita o NOME; as frases são nossas
            if tipo == 'garcom':
                mensagem = ''   # 🙋 15/11/26: só a mesa (a TV narra "Eiiii, garçom!", não a mesa)
            if tipo in TIPOS_RECADO_PRONTO:
                mensagem = _recado_pronto(request.form.get('recado'))   # 🎵 07/12/26 (leva32 C): só o nº de um recado pronto
            if tipo == 'donate_sistema':
                mensagem = ' '.join(mensagem.split())   # conserto 27/10/26: sem quebra de linha no WhatsApp do Diogo
            # 16/10/26 (C2): no parabéns o nome GRANDE da TV é o do aniversariante; quem manda é opcional e
            # sai pequeno, junto do recado ("· de Zé")
            remetente     = _nome_tv(_sem_invisiveis(request.form.get('remetente', ''))) if tipo == 'parabens' else ''
            _nome_lembrar = remetente if tipo == 'parabens' else ('' if tipo == 'garcom' else nome_cliente)   # 🙋 a mesa não vira o nome
            categoria     = _categoria_do_bar(b)   # do servidor, não do formulário (16/10/26, D3V-03)
            youtube_id    = request.form.get('youtube_id', '').strip()
            titulo_pedido = _sem_invisiveis(request.form.get('titulo_pedido', '')).strip()[:80]
            _recusa_marcar(origem='pedido', tipo_pedido=tipo, ip=ip_cliente)   # 🚫 15/12/26 (leva38): só pro registro da recusa
            thumb_url     = request.form.get('thumb_url', '').strip()[:200]

            if youtube_id and not re.fullmatch(r'[A-Za-z0-9_-]{11}', youtube_id):
                # id do YouTube tem 11 letras (16/10/26, CEL-31): lixo virava pedido que a TV não toca
                erro, status_http = 'Música inválida. Escolhe na lista. 🎵', 400
            elif _pago_na_pausa(b, tipo, precos_bar, _kara_pix):
                # ⏸️ 15/11/26 (travas): a pausa dura até o ▶️ do dono; pago criado agora esperaria a noite. Antes do PIX
                erro, erro_tipo = MSG_PAUSA_PAGO, 'musica_pausada'
            elif _kara_pedido and not _kara_pix:
                # 🎤 09/11/26 (V2b, D2): sem cobrança agora (freio, Efí fora, modo desligado) o karaokê não existe; nunca
                # vira pedido grátis nem cai na fila comum
                erro, erro_tipo = _K.MSG_PAUSADO, 'karaoke_pausado'
            elif _kara and tipo != 'musica_externa':
                erro = _K.MSG_SO_MUSICA   # 🎤 no karaokê só se pede música pra cantar (sem furar, momentos e Donate)
            elif _kara and not nome_cliente:
                erro, erro_tipo = _K.MSG_NOME_VAZIO, 'karaoke_nome'   # 🎤 o nome é a vez da pessoa na TV
            elif _kara and (_tem_palavrao(nome_cliente) or _tem_link_ou_fone(nome_cliente)):
                erro, erro_tipo = _K.MSG_NOME_RUIM, 'karaoke_nome'
            elif _kara and _karaoke_nome_repetido(b, nome_cliente, ip_cliente):
                # 🎤 dois "João" na fila: a TV diria "Próximo: João" e subiriam os dois
                erro, erro_tipo = _K.msg_nome_repetido(nome_cliente), 'karaoke_nome'
            elif _kara and not _karaoke_mesa_ok(_kara_mesa):
                # 🎤 18/11/26 (mesa do cantor): sem mesa (nem balcão), sem PIX. Antes da trava: reenviar com PIX aberto
                # também pede a mesa (o "Gerar outro PIX" do celular manda a do PIX)
                erro, erro_tipo = _K.MSG_MESA, 'karaoke_mesa'
            elif _kara_pix and (_kt := _karaoke_trava_pix(b, ip_cliente, _cid)):
                # 🎤 03/11/26 (V2a): as travas ANTES do QR (o _teto_pedidos com PIX não olha fila nem o "1 por vez")
                if _kt.get('reabrir'):
                    _rr = dict(_kt['reabrir'])
                    if _rr.get('karaoke_mesa') != _kara_mesa:
                        # 🎤 18/11/26: o PIX aberto volta com a mesa que a pessoa acabou de pôr (trocou de lugar)
                        _cm = get_pubshow_db()
                        try:
                            if _karaoke_mesa_grava(_cm, _rr['id'], _kara_mesa, so_aberto=True):
                                _cm.commit()
                                _rr['karaoke_mesa'] = _kara_mesa
                        finally:
                            _cm.close()
                    pix_pendente = _pix_pendente_de_pedido(b, _rr, precos_bar)   # 1 PIX aberto: o mesmo
                else:
                    erro, erro_tipo, _kara_meu = _kt['erro'], _kt['erro_tipo'], _kt.get('meu')
            elif tipo in TIPOS_DONATE + TIPOS_EQUIPE and tipo not in tipos_bar:
                # 💰 29/11/26: o POST antigo de donate/gorjeta (página aberta de antes) recebe o aviso, nunca erro 500
                erro, erro_tipo = MSG_DONATE_FORA, 'donate_fora'
            elif (tipo not in tipos_bar and not _kara) or tipo not in precos_bar:
                # 🎤 09/11/26 (V2b): o pedido do cartão 🎤 vale mesmo com o "Pedir qualquer música" fechado no bar
                erro = 'Tipo de pedido inválido.'
            elif not nome_cliente:
                erro = ('Informe o nome do aniversariante.' if tipo == 'parabens'
                        else 'Informe o número da tua mesa. 🙋' if tipo == 'garcom' else 'Informe seu nome.')
            elif tipo == 'garcom' and not _mesa_garcom_ok(nome_cliente):
                erro = 'Digite só o número da tua mesa.'   # 🙋 15/11/26 (travas): 1 a 3 dígitos
            elif tipo in TIPOS_PARA_OBRIGATORIO and 'para_quem' in request.form and not para_quem:
                # (o celular de antes da subida não manda o campo: segue como era, só o nome)
                erro, erro_tipo = MSG_PARA_QUEM, 'para_quem'   # 🎵 29/11/26: "Seu nome" → "Pra quem"
            elif para_quem and (_tem_palavrao(para_quem) or _texto_politico(para_quem) or _tem_link_ou_fone(para_quem)):
                erro, erro_tipo = MSG_PARA_QUEM_RUIM, 'para_quem'
            elif _tem_palavrao(nome_cliente) or _tem_palavrao(mensagem) or _tem_palavrao(remetente):
                erro = 'Sem palavrão, beleza? 😉 Troca o nome ou a mensagem, que aparecem na TV.'
            elif _texto_politico(nome_cliente, mensagem, remetente):
                erro = MSG_POLITICA   # 18/10/26: trava eleitoral (vale pro grátis e pro pago, antes de qualquer PIX)
            elif any(_tem_link_ou_fone(x) for x in (nome_cliente, remetente,
                                                    '' if tipo == 'donate_sistema' else mensagem)):
                erro = MSG_LINK_FONE
            elif tipo == 'donate_sistema' and _tem_link_ou_fone(_FONE.sub(' ', mensagem)):
                # 27/10/26 (D6): o recado pro sistema aceita telefone (é assim que um dono de bar pede o PubShow), link não
                erro = 'Sem link no recado, beleza? 🙏'
            elif tipo in ('flash', 'vip') and _nome_furar_ruim(nome_cliente):   # 🚀 23/11/26: o super também
                # 25/10/26 (leva 1 da fama): o nome do ⚡ é só o nome da pessoa, antes de qualquer pedido ou PIX
                # (Asaas, split ou ponte Efí: todos nascem lá embaixo, depois desta lista)
                erro, erro_tipo = MSG_NOME_FURAR, 'nome_furar'
            elif tipo == 'garcom' and (_ge := _garcom_espera_min(b, nome_cliente)) > 0:
                # 🙋 15/11/26 (Diogo): a mesma mesa chama de novo só depois de GARCOM_INTERVALO_MIN (antes do PIX)
                erro, erro_tipo = (f'🙋 A mesa {nome_cliente} acabou de chamar o garçom. Dá pra chamar de novo em '
                                   f'{_ge} min.'), 'garcom_espera'
            elif tipo == 'garcom' and (_gb := _garcom_bar_espera_min(b)) > 0:
                # 🙋 15/11/26 (travas): o bar inteiro, 1 a cada 2 min e 12 por hora (antes do PIX: nada a devolver)
                erro, erro_tipo = (f'O garçom acabou de ser chamado por outra mesa. Chama no aceno ou tenta de novo '
                                   f'em {_gb} min.'), 'garcom_espera'
            elif tipo == 'garcom' and (_gt := _garcom_tv_fora(b)):
                # 🙋 16/11/26 (L1): TV sem sinal há 3 min ou muda, a faixa não sairia. Antes do PIX: nada a devolver
                erro, erro_tipo = _gt, 'garcom_tv'
            elif tipo in TIPOS_MOMENTO_TV and (_gt := _garcom_tv_fora(b)):
                # 16/11/26 (L2): o momento do intervalo também (o cartão só sai com a TV ligada e com som). Antes do PIX
                erro, erro_tipo = (MSG_MOMENTO_TV_OFF if _gt == MSG_GARCOM_TV_OFF else MSG_MOMENTO_TV_MUDA), 'momento_tv'
            elif tipo in ('musica_especifica', 'musica_externa', 'flash', 'pular_espera', 'vip') and not youtube_id:
                # 🚀 23/11/26: o 'vip' (super) entrou na lista: antes passava sem música e cobrava por música nenhuma
                erro = 'Selecione uma música antes de confirmar.'
            elif tipo == 'cantada' and not mensagem:
                erro = 'Escreve a cantada antes de mandar. 😏'
            elif youtube_id and not _kara and _karaoke_video(titulo_pedido, '', youtube_id):
                # 🎤 18/11/26: o que se sabe sem rede (o card que o celular mostrou e os ids de karaokê conhecidos), antes da
                # espera da grátis (que oferecia ⚡ com o karaokê) e do estilo (que perguntava ao Gemini à toa)
                erro, erro_tipo = _msg_karaoke_so_cartao(b), 'karaoke_so_cartao'
            elif tipo in TIPOS_MUSICA_FILA and youtube_id and _musica_longa(b, youtube_id, tipo):
                # 17/10/26: máx. 10 min em todo pedido de música, grátis ou pago (antes de qualquer PIX)
                erro, erro_tipo = MSG_MUSICA_LONGA, 'musica_longa'
            elif (not _kara and tipo in TIPOS_MUSICA_FILA and youtube_id   # 🎤 karaokê: estilo desligado (busca e pedido)
                  and (_fe := _fora_do_estilo(b, youtube_id, titulo_pedido))):
                erro, erro_tipo = _fe, 'fora_estilo'   # 17/10/26: "aqui só toca rock" — antes de gerar o PIX
            elif (not _kara and tipo in TIPOS_MUSICA_PAGA and youtube_id
                  and (_ps := _pago_sem_certeza(b, youtube_id, titulo_pedido))):
                # 🎸 13/12/26 (leva36): furar a fila só com artista CONFIRMADO do estilo do bar (o Sami Rico pago no Garage).
                # Antes do PIX; erro nosso fecha
                erro, erro_tipo = _ps, 'so_gratis'
            elif (not _kara and tipo in TIPOS_MUSICA_FILA and youtube_id   # 🎤 karaokê: 2 pessoas cantam a mesma
                  and _musica_na_fila(b, youtube_id, ip_cliente, tipo, nome_cliente)):
                erro, erro_tipo = '🎵 Essa música já foi pedida e vai tocar. Escolhe outra pra ti.', 'musica_na_fila'
            elif not _kara and tipo in TIPOS_SEMPRE_GRATIS and (_espera := _gratis_espera_min(b, ip_cliente)) > 0:
                # 🎤 karaokê: sem os 11 min; a trava é só "1 na fila por celular" (_teto_pedidos)
                _fl = precos_bar.get('flash') if 'flash' in tipos_bar else None
                # 09/11/26 (V2b): saiu o ramo do ⏩ Pular a espera (fora da oferta desde hoje). Fica só o ⚡
                erro_tipo = 'gratis_espera'   # leigo A4: a tela troca o "tentar de novo" pelo caminho do furar a fila
                if youtube_id and _so_gratis_pergunta(b, youtube_id, titulo_pedido):
                    # 🚫 15/12/26 (leva38): só a pergunta: quem barra aqui é o relógio da grátis, não o estilo (não é recusa)
                    # 🎸 13/12/26 (leva36): a música não pode furar neste bar: nada de oferta de ⚡ e a tela não abre o
                    # caminho do furar (o POST pago seria recusado)
                    erro = f'⏳ Tua próxima música grátis libera em {_espera} min. {MSG_GRATIS_ESPERA_SO_GRATIS}'
                    erro_tipo = 'gratis_espera_so_gratis'
                elif _fl and _fl.get('preco', 0) > 0:
                    _tot = _fl['preco'] + _taxa_pix_bar(b, 'flash')
                    _tot_txt = ('%.0f' % _tot) if _tot == int(_tot) else ('%.2f' % _tot).replace('.', ',')
                    erro = (f'⏳ Tua próxima música grátis libera em {_espera} min. '
                            f'Quer tocar antes? ⚡ Fura a fila por R$ {_tot_txt}: passa na frente das músicas grátis.')
                else:
                    erro = f'⏳ Tua próxima música grátis libera em {_espera} min.'
            elif youtube_id and (_erro_yt := _validar_video_pedido(b, youtube_id, _info_yt := {}, karaoke=_kara)):
                erro = _erro_yt
            elif youtube_id and _tem_politica(_info_yt.get('titulo') or titulo_pedido, _janela_eleitoral()):
                erro, erro_tipo = MSG_POLITICA_MUSICA, 'politica_musica'   # 18/10/26: jingle não toca (acervo ou YouTube)
            elif youtube_id and not _kara and _info_yt.get('karaoke_video'):
                # 🎤 18/11/26: vídeo de karaokê só pelo cartão 🎤 (pago, com o nome na TV); grátis, ⚡ e 👑 não (o título e o
                # canal de verdade, do oEmbed ou do acervo). O 🎂 em karaokê não passa por aqui (a TV toca sozinha)
                erro, erro_tipo = _msg_karaoke_so_cartao(b), 'karaoke_so_cartao'
            elif _mm_yt and (_mm := _momento_musica_erro(b, _mm_yt, _mm_tit, ip_cliente, nome_cliente))[0]:
                # 🎵 29/11/26: a música que vai junto passa pelas travas do ⚡, antes de qualquer PIX
                erro, erro_tipo = 'A música que vai junto: ' + _mm[0], 'momento_musica'
            else:
                if _mm_yt:
                    _mm_tit = _mm[1].get('titulo') or ('' if _tem_palavrao(_mm_tit) else _mm_tit)   # o título de verdade
                # Título = o do acervo/oEmbed (15/10/26); o do formulário só se o YouTube não respondeu.
                # Sem vídeo não há título (antes um pedido 'musica' levava texto livre pro ranking da TV).
                if not youtube_id:
                    titulo_pedido = ''
                elif _info_yt.get('titulo'):
                    titulo_pedido = _info_yt['titulo']
                elif _tem_palavrao(titulo_pedido):
                    titulo_pedido = ''   # título do formulário (YouTube fora) com palavrão: a TV fica sem título
                if remetente:
                    mensagem = (f'{mensagem} · de {remetente}' if mensagem else f'de {remetente}')
                preco = precos_bar[tipo]['preco']
                if tipo in TIPOS_DONATE:
                    # 27/10/26 (D5/D6): valor TOTAL escolhido no celular; fora da lista = o menor
                    try:    _vd = float(request.form.get('valor_donate') or 0)
                    except (TypeError, ValueError): _vd = 0.0
                    preco = _vd if _vd in DONATE_VALORES[tipo] else DONATE_VALORES[tipo][0]
                    youtube_id = titulo_pedido = thumb_url = ''
                    if not mensagem and tipo == 'donate_bar':
                        mensagem = f'Mandou R$ {preco:.0f} de donate para o bar. Valeu! 🙏'
                # Asaas é o PADRÃO de pagamento: se está configurado, TODO pedido
                # passa por ele (cobrança automática + confirmação sozinha). O modo
                # manual (chave PIX do próprio bar) fica só como fallback p/ quem tem.
                # Lote C (16/10/26): com a Efí ligada pro bar, o gateway é a Efí (nunca a chave do bar).
                # Ponte Efí (produção 16/10/26): idem, pela conta Efí do PubShow (17/10/26: a mesma do split).
                _gateway = bool(os.environ.get('ASAAS_API_KEY')) or _efi or _ponte
                usar_pix = _gateway or (bool(b['requer_pix']) and bool(b['pix_key']))
                if preco <= 0:
                    usar_pix = False   # pedido GRÁTIS: entra direto na fila, sem cobrança
                if _kara_pix:
                    # 🎤 03/11/26 (V2a): preço fixo, sempre na Efí. O bar pode estar no Asaas pro resto (era o Garage até
                    # 15/11; desde então ele está na ponte Efí): daqui pra baixo este pedido é da rota do karaokê, e o
                    # _ponte/_efi desta requisição nunca chama o Asaas
                    preco, usar_pix, _gateway = _K.PIX_TOTAL_CENT / 100, True, True
                    _efi, _ponte = _kara_rota == 'split', _kara_rota == 'ponte'
                tipo_nome  = precos_bar[tipo]['nome']
                tipo_emoji = precos_bar[tipo]['emoji']

                # 16/10/26 (C2): o MESMO pedido com PIX ainda aberto (recarregou a página, voltou do banco,
                # tocou 2x) reabre o PIX que já existe — antes, depois de 60 s, criava a 2ª cobrança no Asaas
                # e a tela passava a esperar a 2ª, enquanto o cliente tinha pago a 1ª.
                # 🎤 03/11/26 (V2a): no karaokê pago quem reabre é o _karaoke_trava_pix, sem exigir a mesma música.
                if usar_pix and not _kara_pix:
                    _cx = get_pubshow_db()
                    _ab = _cx.execute(
                        """SELECT * FROM pubshow_pedidos
                           WHERE business_id=? AND ip_cliente=? AND tipo=?
                           AND COALESCE(youtube_id,'')=COALESCE(?,'') AND COALESCE(nome_cliente,'')=?
                           AND COALESCE(mensagem,'')=? AND status='aguardando_pix' AND COALESCE(pix_payload,'')<>''
                           AND created_at >= datetime('now', ?)
                           ORDER BY id DESC LIMIT 1""",
                        (b['id'], ip_cliente, tipo, youtube_id or None, nome_cliente, mensagem,
                         '-30 minutes' if _cid else '-60 seconds')
                    ).fetchone()
                    _cx.close()
                    try:
                        if _ab is not None and ((_ab['musica_yt'] or '') != _mm_yt or (_ab['para_quem'] or '') != para_quem
                                                or (_ab['parab_tema'] or '') != _ptema):
                            _ab = None   # 🎵 29/11/26: outra música / outro "pra quem" / outro tema = pedido novo
                    except (IndexError, KeyError):
                        pass
                    if (_ab and _ab['via_gateway'] and _ab['efi_txid'] is None and not _ab['asaas_payment_id']
                            and not _efi_pix_vivo(_ab['id'])):
                        # Lote C: o QR Efí do split vale 15 min — vencido/cancelado não reabre, sai um novo.
                        # 17/10/26 (caminho único): decide pelo PEDIDO (cobrança do split), não pela rota de agora:
                        # o bar que acabou de trocar ponte→split reabre o PIX da ponte que ainda vale (abaixo)
                        _ab = None
                    if _ab and _ab['efi_txid'] is not None and not _ponte_pix_vivo(_ab):
                        _ab = None   # ponte Efí: o QR vale 15 min — vencido não reabre, sai um novo
                    if _ab and (_ab['valor_cobrado'] is None or not _gateway or
                                abs(float(_ab['valor_cobrado']) - _total_cliente(b, tipo, preco)) < 0.005):
                        pix_pendente = _pix_pendente_de_pedido(b, _ab, precos_bar)

                # Tetos anti-flood (15/10/26): PIX abertos por bar/celular, fila, 1 grátis por celular
                erro = '' if pix_pendente else _teto_pedidos(b, tipo, usar_pix, _cid)
                if not erro and not pix_pendente and tipo == 'vip':
                    # 🚀 23/11/26: o teto do super (1 por celular, 3 no bar), antes do PIX; o MESMO PIX aberto reabre acima
                    erro = _super_teto(b, _cid)
                    if erro:
                        erro_tipo = 'super_teto'
                if _kara and erro.startswith('Tua música já está na fila'):
                    erro, erro_tipo = _K.MSG_JA_NA_FILA, 'karaoke_na_fila'   # 🎤 1 por vez: cantou, pede outra
                    try:   # o "Ver minha vez" do celular que perdeu o número do pedido (aba nova, outro navegador)
                        _ck = get_pubshow_db()
                        # pelo id do CELULAR (o mesmo do _teto_pedidos): trocar o Wi-Fi pelo 4G muda o IP, não o celular
                        _km = _ck.execute("SELECT id FROM pubshow_pedidos WHERE business_id=? AND "
                                          + ("ip_cliente LIKE ?" if _cid else "ip_cliente=?") + " AND karaoke=1 "
                                          "AND status IN ('pendente','aguardando_ok') ORDER BY id DESC LIMIT 1",
                                          (b['id'], ('%#' + _cid) if _cid else ip_cliente)).fetchone()
                        _ck.close()
                        _kara_meu = _km[0] if _km else None
                    except Exception as ex:
                        log.warning('[PUBSHOW] karaokê: pedido do celular na fila: %s', ex)
                if usar_pix and _efi and not erro and not pix_pendente and not _efi_conta_ok(b):
                    # Lote C: Efí ligada e o bar SEM conta Efí conectada → sem momento pago (o dinheiro dele nunca
                    # cai na conta do PubShow). A música grátis segue normal; o painel avisa o dono (passo 4).
                    erro = MSG_EFI_SEM_CONTA

                if usar_pix and not erro and not pix_pendente:
                    # ── Anti-spam: não cria pedido duplicado em menos de 60s ────────
                    conn_dedup = get_pubshow_db()
                    _dup = conn_dedup.execute(
                        """SELECT id FROM pubshow_pedidos
                           WHERE business_id=? AND ip_cliente=? AND tipo=?
                           AND COALESCE(youtube_id,'')=COALESCE(?,'')
                           AND status IN ('aguardando_pix','pendente')
                           AND created_at >= datetime('now','-60 seconds')
                           LIMIT 1""",
                        (b['id'], ip_cliente, tipo, youtube_id or None)
                    ).fetchone()
                    conn_dedup.close()
                    if _dup:
                        erro = 'Pedido já enviado! Aguarde um momento antes de tentar novamente.'

                if usar_pix and not erro and not pix_pendente:
                    # ── Incremento de centavos por pedido — facilita identificação no extrato ─
                    conn_off = get_pubshow_db()
                    _offset = conn_off.execute(
                        "SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND date(created_at,'-3 hours')=date('now','-3 hours')",
                        (b['id'],)
                    ).fetchone()[0]
                    conn_off.close()
                    # centavos de identificação só no PIX manual — no Asaas o payment_id identifica e o cliente vê o preço cheio
                    # (na Efí, split ou ponte, o txid identifica: preço cheio também)
                    preco_final = preco if _gateway else round(preco + _offset * 0.01, 2)
                    # 27/10/26 (D2): TOTAL do PIX e quem fica com quanto. valor = a parte do bar (o que vira repasse),
                    # valor_cobrado = o total. PIX manual (chave do bar): tudo do bar, sem app.
                    _valor_cobranca = _total_cliente(b, tipo, preco_final) if _gateway else preco_final
                    if not _gateway:
                        _bar_parte, _app_parte = preco_final, 0.0
                    elif tipo == 'donate_sistema':
                        _bar_parte, _app_parte = 0.0, _valor_cobranca
                    else:
                        # 💎 23/11/26 (planos): o % do plano DESTE bar (🙋 e ⏩ fixos; gorjeta e donate na regra de antes)
                        _bar_parte, _app_parte = divisao_do_tipo(tipo, _valor_cobranca, b)   # 🙋: R$ 0,70 + R$ 0,70
                    _valor_linha = _bar_parte   # o que o pedido grava em valor quando a cobrança abre
                    if _kara_pix:
                        # 🎤 03/11/26 (V2a): a parte do bar e a do app, de constante (nem APP_PCT nem PUBSHOW_CONV_CENT). A linha
                        # fica com valor=0 até a TV começar: assim repasse e somas nunca contam quem não cantou
                        _valor_cobranca = _K.PIX_TOTAL_CENT / 100
                        _kb, _ka = _karaoke_partes_cent(b, _K.PIX_TOTAL_CENT)   # 💰 29/11/26: o % do plano (sem plano: metade)
                        _bar_parte, _app_parte = _kb / 100, _ka / 100
                        _valor_linha = 0.0

                    # ── Cria pedido como aguardando_pix (sem asaas_payment_id ainda) ─
                    # via_gateway=1 já no INSERT (15/10/26): na janela até o Asaas responder, o
                    # "Já paguei" não consegue pôr o pedido na fila sem PIX.
                    # Ponte Efí: efi_txid nasce '' (não NULL) → o "Já paguei" sem cobrança nunca solta este pedido
                    txid = f'P{b["id"]}T{int(datetime.now().timestamp())}'
                    conn2 = get_pubshow_db()
                    cur = conn2.execute(
                        '''INSERT INTO pubshow_pedidos
                           (business_id, tipo, nome_cliente, mensagem, categoria, status, valor,
                            youtube_id, titulo_pedido, thumb_url, ip_cliente, pix_txid, via_gateway, efi_txid)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (b['id'], tipo, nome_cliente, mensagem, categoria,
                         'aguardando_pix', _valor_linha,
                         youtube_id or None, titulo_pedido or None, thumb_url or None,
                         ip_cliente, txid, 1 if _gateway else 0, '' if _ponte else None)
                    )
                    pedido_id = cur.lastrowid
                    _momento_extras_grava(conn2, pedido_id, para_quem, _mm_yt, _mm_tit, _ptema)   # 🎵 29/11/26
                    if _kara_pix:
                        # 🎤 03/11/26 (V2a): a marca nasce aqui e manda até o fim, mesmo que a env mude depois
                        conn2.execute('UPDATE pubshow_pedidos SET karaoke=1, karaoke_pago=1, karaoke_nome_oculto=? WHERE id=?',
                                      (1 if _karaoke_cid_oculto(conn2, b['id'], ip_cliente) else 0, pedido_id))
                        _karaoke_mesa_grava(conn2, pedido_id, _kara_mesa)   # 🎤 18/11/26: a mesa do cantor (UPDATE à parte)
                    conn2.commit(); conn2.close()

                    # ── Tenta Asaas primeiro (confirmação automática) ──────────
                    pix_qr = ''      # inicializa antes do if/else (Bug #1)
                    pix_payload = '' # evita NameError se algum ramo falhar
                    descricao_pedido = tipo_nome
                    if titulo_pedido:
                        descricao_pedido += f' — {titulo_pedido[:40]}'
                    if _kara_pix:
                        descricao_pedido = 'Karaokê: tua vez no palco'   # 🎤 03/11/26 (V2a): o serviço, sem o nome da música
                    _taxa_tela = _app_parte
                    _efi_ok = False
                    # Ponte Efí (produção 16/10/26): cobra SÓ pela Efí (nada de Asaas, nada de chave do bar se ela falhar)
                    efi_data   = (_efi_criar_cobranca_jukebox(pedido_id, _valor_cobranca, f'Jukebox — {descricao_pedido} — {b["nome"]}')
                                  if _ponte else None)
                    asaas_data = None if (_efi or _ponte) else _asaas_criar_cobranca_pix_jukebox(b, pedido_id, _valor_cobranca, descricao_pedido)

                    if _efi:
                        # Lote C (16/10/26): cobrança Efí com txid nosso (15 min) + split — a parte do bar cai na conta
                        # Efí dele na hora; a taxa de serviço e a mensalidade ficam com o PubShow (pubshow_pay)
                        try:
                            _cp = _pp_conn()
                            try:
                                # VCa-01/02 (16/10/26): a mensalidade nunca sai pelos 2 lados nem de quem cancelou:
                                # assinatura ativa no Asaas (migração) ou plano_ativo=0 (mês pago, ativo_ate) → 0
                                # 🎤 03/11/26 (V2a): o karaokê nunca paga mensalidade (a parte do bar é do bar, sempre)
                                _sem_mens = _kara_pix or (not b['plano_ativo']) or _tem_assinatura_ativa(b['id'])
                                # 💎 23/11/26 (planos): bar com nível nunca tem os 30% de mensalidade tirados da parte dele
                                _sem_mens = _sem_mens or bool(_nivel_do_bar(b))
                                # 27/10/26 (D9): item = a parte do bar, conv = a parte do app (os 20%)
                                pay = pubshow_pay.criar_cobranca_momento(_cp, b, pedido_id, int(round(_bar_parte * 100)),
                                                                         int(round(_app_parte * 100)),
                                                                         pubshow_pay.TIPO_KARAOKE if _kara_pix else tipo,
                                                                         _asaas_descricao(descricao_pedido),   # DIN-2: sem emoji de 4 bytes
                                                                         sem_mensalidade=_sem_mens)
                            finally:
                                _cp.close()
                        except Exception as _ex_pay:
                            log.error('[PUBSHOW] Efí: cobrança do pedido #%s falhou: %s', pedido_id, _ex_pay, exc_info=True)
                            pay = {'erro': 'excecao'}
                        if pay.get('ok') and pay.get('copia_cola'):
                            _efi_ok = True
                            pix_payload = pay['copia_cola']
                            pix_qr = _pix_qr_b64(pix_payload)
                            _valor_cobranca = pay['valor_cent'] / 100
                            _taxa_tela = pay['conv_cent'] / 100
                            conn3 = get_pubshow_db()
                            conn3.execute(
                                'UPDATE pubshow_pedidos SET pix_txid=?, pix_payload=?, valor=?, valor_cobrado=? WHERE id=?',
                                (pay['txid'], pix_payload, _valor_linha, _valor_cobranca, pedido_id)
                            )
                            conn3.commit(); conn3.close()
                        else:
                            if pay.get('ok'):
                                _efi_estornar(b, pedido_id, 'sem copia e cola')   # raro (hipótese 7): a cobrança não fica viva
                            # igual ao "gateway falhou" (A1.6): apaga o pedido, nada de QR quebrado nem chave do bar
                            conn3 = get_pubshow_db()
                            conn3.execute("DELETE FROM pubshow_pedidos WHERE id=? AND status='aguardando_pix'", (pedido_id,))
                            conn3.commit(); conn3.close()
                            erro = (MSG_EFI_SEM_CONTA if pay.get('erro') == 'bar_sem_conta_efi'
                                    else 'Pagamento indisponível agora, tenta de novo em instantes.')
                            if _kara_pix:   # 🎤 03/11/26 (TRILHO_PIX item 6): nunca vira grátis sozinho, e o dono fica sabendo
                                erro, erro_tipo = _K.MSG_PIX_FALHOU, 'karaoke_pix_falhou'
                                _karaoke_pix_falhou(b['id'])
                    elif efi_data:
                        # Ponte Efí gerou a cobrança: guarda o txid (coluna própria), o copia e cola, o valor do
                        # bar = preço do item (mesma regra do Asaas) e o total cobrado; QR feito aqui no servidor.
                        conn3 = get_pubshow_db()
                        conn3.execute(
                            'UPDATE pubshow_pedidos SET efi_txid=?, pix_payload=?, valor=?, valor_cobrado=? WHERE id=?',
                            (efi_data['txid'], efi_data['copia_cola'], _valor_linha, _valor_cobranca, pedido_id)
                        )
                        conn3.commit(); conn3.close()
                        pix_payload = efi_data['copia_cola']
                        pix_qr      = _pix_qr_b64(pix_payload)
                    elif _ponte:
                        # Ponte Efí falhou: apaga o pedido e pede pra tentar de novo (o erro já foi pro log)
                        conn3 = get_pubshow_db()
                        conn3.execute("DELETE FROM pubshow_pedidos WHERE id=? AND status='aguardando_pix'", (pedido_id,))
                        conn3.commit(); conn3.close()
                        erro = 'Pagamento indisponível agora, tenta de novo em instantes.'
                        if _kara_pix:   # 🎤 03/11/26 (TRILHO_PIX item 6): nunca vira grátis sozinho, e o dono fica sabendo
                            erro, erro_tipo = _K.MSG_PIX_FALHOU, 'karaoke_pix_falhou'
                            _karaoke_pix_falhou(b['id'])
                    elif asaas_data:
                        # Asaas gerou QR — salva payment_id e usa payload do Asaas.
                        # 27/10/26 (D2/C3): valor = a parte do bar (total − app); a tarifa do Asaas sai da parte do app
                        conn3 = get_pubshow_db()
                        conn3.execute(
                            'UPDATE pubshow_pedidos SET asaas_payment_id=?, pix_payload=?, valor=?, valor_cobrado=? WHERE id=?',
                            (asaas_data['payment_id'], asaas_data['payload'], _bar_parte, _valor_cobranca, pedido_id)
                        )
                        conn3.commit(); conn3.close()
                        pix_qr    = asaas_data['qr_b64']
                        pix_payload = asaas_data['payload']
                    elif b['pix_key'] and not _gateway:
                        # PIX manual (chave própria do bar — confirmar no painel): SÓ sem gateway configurado.
                        # Com gateway falhando, nunca cai na chave do bar (15/10/26): o dinheiro sairia do
                        # sistema e o "Já paguei" viraria momento de graça.
                        pix_payload = _pix_emv(
                            b['pix_key'], b['pix_tipo'] or 'telefone',
                            b['pix_nome_recebedor'] or b['nome'],
                            preco_final, txid
                        )
                        pix_qr = _pix_qr_b64(pix_payload)
                        conn3 = get_pubshow_db()
                        conn3.execute(
                            'UPDATE pubshow_pedidos SET pix_payload=? WHERE id=?',
                            (pix_payload, pedido_id)
                        )
                        conn3.commit(); conn3.close()
                    else:
                        # Gateway falhou (ou sem gateway e sem chave PIX manual) → não dá pra
                        # cobrar. Cancela o pedido e mostra erro (nada de QR quebrado).
                        conn3 = get_pubshow_db()
                        conn3.execute("DELETE FROM pubshow_pedidos WHERE id=? AND status='aguardando_pix'", (pedido_id,))
                        conn3.commit(); conn3.close()
                        erro = 'Pagamento indisponível agora, tenta de novo em instantes.'

                    if not erro:
                        # ── Notificação WhatsApp + Push em background (não bloqueia resposta) ──
                        _hh_txt = ' 🎉 Happy Hour!' if (precos_bar.get(tipo) or {}).get('happy_hour') else ''   # só se ESTE item teve desconto (15/10/26)
                        _bid, _emoji, _tnome, _nome, _preco = b['id'], tipo_emoji, tipo_nome, nome_cliente, _bar_parte
                        _via_asaas = bool(asaas_data or efi_data) or _efi_ok   # confirma sozinho (Asaas, ponte ou split)
                        _bd_copy = dict(b)
                        # 😏 29/11/26 (a cantada de 24/11 que "não apareceu"): o pedido que espera o OK do dono avisa ISSO
                        # (antes dizia "confirma sozinho" e ninguém abria o painel nos 10 min)
                        _ok_txt = ('\n🛡️ Quando o PIX cair, ele espera o TEU OK no painel (aba Controle)'
                                   + (f', em até {CANTADA_OK_SEG // 60} min.' if tipo == 'cantada' else '.')) if _precisa_ok(b, tipo) else ''
                        def _notif_pix():
                            if _via_asaas and _ok_txt:
                                _msg = f'🎵 *Novo pedido no Jukebox!*{_hh_txt}\n{_emoji} {_tnome}\n👤 {_nome}\n💰 {_reais_curto(_preco)} pro bar{_ok_txt}'
                            elif _via_asaas:
                                # Confirmação automática — o dono não precisa fazer nada (27/10/26: a parte do bar)
                                _msg = f'🎵 *Novo pedido no Jukebox!*{_hh_txt}\n{_emoji} {_tnome}\n👤 {_nome}\n💰 {_reais_curto(_preco)} pro bar\n✅ Confirma sozinho assim que o PIX cair.'
                            else:
                                # PIX manual — o dono precisa confirmar no painel
                                _msg = f'🎵 *Novo pedido PIX aguardando!*{_hh_txt}\n{_emoji} {_tnome}\n👤 {_nome}\n💰 R$ {_preco:.2f}\n📋 Acesse o painel para confirmar.'
                            try: _pubshow_notify_bar(_bd_copy, _msg)
                            except: pass
                            try: _enviar_push_pedido(_bid, _emoji, _tnome, _nome, _preco)
                            except: pass
                        # 27/10/26 (D6): o dono do bar não fica sabendo. 🎤 03/11/26 (V2a): nem do QR de cada música do
                        # karaokê pago (seriam dezenas por noite; o placar do painel mostra o que importa)
                        # 🙋 16/11/26 (L1): nem de cada Ei, garçom! (o chamado é pra TV; a lista do dia mostra)
                        if tipo not in ('donate_sistema', 'garcom') and not _kara_pix:
                            _threading.Thread(target=_notif_pix, daemon=True).start()

                        pix_pendente = {
                            'pedido_id':  pedido_id,
                            'payload':    pix_payload,
                            'qr_b64':     pix_qr,
                            # valor = total que o cliente paga (com taxa, se via Asaas ou Efí)
                            'valor':      _valor_cobranca if _via_asaas else preco_final,
                            'valor_item': _bar_parte,
                            'taxa_conv':  _taxa_tela if _via_asaas else 0.0,
                            # ponte Efí: o nome da conta recebedora não é o do bar — a tela não mostra "Recebedor"
                            'recebedor':  '' if efi_data else (b['pix_nome_recebedor'] or b['nome']),
                            'tipo_nome':  tipo_nome,
                            'tipo_emoji': tipo_emoji,
                            'tipo':       tipo,   # a tela do PIX troca o texto por tipo quando paga (16/10/26)
                            'musica_tit': _yt_titulo_limpo(_mm_tit) if _mm_yt else '',   # 🎵 29/11/26
                            'parab_tema': (_PT.ficha(_ptema) or {}).get('nome', ''),
                            'via_asaas':  _via_asaas,       # = gateway automático (Asaas, ponte ou split): sem "Já paguei"
                            'via_efi':    bool(efi_data),   # ponte Efí
                            # Lote C, fatia b (16/10/26): tela da Efí ("vale 15 min", "confirma sozinho em segundos")
                            **(dict(_efi_validade(pay.get('expira_em')), efi=True) if _efi_ok else {}),
                        }
                        if _kara_pix:
                            # 🎤 03/11/26 (V2a): a validade (a ponte vale 15 min; o split traz o expira_em) e o aviso
                            # do painel sai no 1º PIX que abre de novo
                            if not _efi_ok:
                                pix_pendente.update(_efi_validade(
                                    (datetime.utcnow() + timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M:%S')))
                            pix_pendente.update(kara_vid=youtube_id or '', kara_tit=titulo_pedido or '', kara_nome=nome_cliente,
                                                kara_mesa=_kara_mesa)   # 🎤 18/11/26: o "Gerar outro PIX" leva a mesa
                            _karaoke_pix_falhou(b['id'], limpar=True)
                        sucesso = None
                elif not erro and not usar_pix:
                    # ── Fluxo direto (sem PIX ou PIX não exigido) ─────────────
                    # Anti-spam: bloqueia duplicata em 60s
                    conn_dedup2 = get_pubshow_db()
                    _dup2 = conn_dedup2.execute(
                        """SELECT id FROM pubshow_pedidos
                           WHERE business_id=? AND ip_cliente=? AND tipo=?
                           AND COALESCE(youtube_id,'')=COALESCE(?,'')
                           AND status IN ('pendente','exibido')
                           AND created_at >= datetime('now','-60 seconds')
                           LIMIT 1""",
                        (b['id'], ip_cliente, tipo, youtube_id or None)
                    ).fetchone()
                    conn_dedup2.close()
                    if _dup2:
                        erro = 'Pedido já enviado! Aguarde antes de tentar novamente.'

                if not usar_pix and not erro:
                    # Aplica offset de centavos se bar tem PIX configurado (manual)
                    if b.get('pix_key'):
                        conn_off2 = get_pubshow_db()
                        _offset2 = conn_off2.execute(
                            "SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND date(created_at,'-3 hours')=date('now','-3 hours')",
                            (b['id'],)
                        ).fetchone()[0]
                        conn_off2.close()
                        preco_direto = round(preco + _offset2 * 0.01, 2)
                    else:
                        preco_direto = preco
                    if preco <= 0:
                        preco_direto = 0.0   # grátis não leva centavos de identificação

                    conn2 = get_pubshow_db()
                    _cur2 = conn2.execute(
                        '''INSERT INTO pubshow_pedidos
                           (business_id, tipo, nome_cliente, mensagem, categoria, status, valor,
                            youtube_id, titulo_pedido, thumb_url, ip_cliente)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                        (b['id'], tipo, nome_cliente, mensagem, categoria, ('aguardando_ok' if _precisa_ok(b, tipo) else 'pendente'), preco_direto,
                         youtube_id or None, titulo_pedido or None, thumb_url or None, ip_cliente)
                    )
                    # BUG antigo (corrigido 11/09/26): Connection não tem lastrowid — todo pedido
                    # sem PIX dava 500 e deixava a transação aberta (database is locked).
                    pedido_id_sucesso = _cur2.lastrowid
                    _momento_extras_grava(conn2, pedido_id_sucesso, para_quem, _mm_yt, _mm_tit, _ptema)   # 🎵 29/11/26
                    if _kara:   # 🎤 29/10/26: a marca do karaokê (o INSERT de sempre fica igual com o modo desligado)
                        # 🙈 celular que o dono escondeu nas últimas 12 h: o pedido novo já nasce "Convidado"
                        conn2.execute('UPDATE pubshow_pedidos SET karaoke=1, karaoke_sem_rank=?, karaoke_nome_oculto=? '
                                      'WHERE id=?',
                                      (1 if str(request.form.get('sem_rank', '')).strip().lower() in ('1', 'on', 'true')
                                       else 0, 1 if _karaoke_cid_oculto(conn2, b['id'], ip_cliente) else 0,
                                       pedido_id_sucesso))
                    conn2.commit(); conn2.close()
                    if _K.ligado(b):
                        # 🎤 09/11/26 (V2b): a fila é misturada: a grátis nova também muda o "entra em Nº" do cantor
                        _karaoke_cache_limpar(b['id'])
                    sucesso = tipo

                    # ── Notificação WhatsApp + Push em background (não bloqueia resposta) ──
                    _hh_txt2 = ' 🎉 Happy Hour!' if (precos_bar.get(tipo) or {}).get('happy_hour') else ''
                    _bid2, _emoji2, _tnome2, _nome2, _preco2 = b['id'], tipo_emoji, tipo_nome, nome_cliente, preco_direto
                    _bd_copy2 = dict(b)
                    _msg_extra = (f'\n📝 {mensagem}' if mensagem else '') + (f'\n🎶 {titulo_pedido}' if titulo_pedido else '')
                    def _notif_direto():
                        try: _pubshow_notify_bar(_bd_copy2, f'🎵 *Novo pedido no Jukebox!*{_hh_txt2}\n{_emoji2} {_tnome2}\n👤 {_nome2}{_msg_extra}\n💰 R$ {_preco2:.2f}')
                        except: pass
                        try: _enviar_push_pedido(_bid2, _emoji2, _tnome2, _nome2, _preco2)
                        except: pass
                    _threading.Thread(target=_notif_direto, daemon=True).start()

    # Fila atual (últimos 5 pedidos pendentes)
    conn3 = get_pubshow_db()
    fila = conn3.execute(   # crítico leigo A2 (17/10/26): a ordem da TV (vip, furar a fila, chegada)
        # 🎤 09/11/26 (V2b, D2): ⚡ → cantor pago → grátis (_SQL_GRUPO_FILA)
        f'''SELECT * FROM pubshow_pedidos
           WHERE business_id=? AND status="pendente"
           ORDER BY {_SQL_GRUPO_FILA}, created_at ASC, id ASC LIMIT 200''',
        (b['id'],)
    ).fetchall()
    # 09/11/26 (revisão V2b): LIMIT 10 → 200 e o corte em 10 só DEPOIS da trava (como o /api/status): a trava precisa
    # ver as grátis que esperam atrás das pagas, senão o "NA FILA AGORA" mostrava outra ordem que a TV
    fila = [dict(f) for f in _fila_com_trava(conn3, b['id'], fila)[:10]]   # 25/10/26: as músicas na ordem real da TV
    # 09/11/26 (revisão V2b): a linha de cantor (karaoke=1) sai como na TV: o nome que o dono escondeu vira "Convidado"
    # (no dia da votação, "alguém") e o título vem limpo ("... (Karaokê Version)" sai). O jukebox.html não muda
    _kfila = [f for f in fila if f.get('karaoke')]
    if _kfila and _K.ligado(b):   # 09/11/26 (revisão V2b, 2ª rodada): só com o modo ligado, igual à TV (/api/status)
        _vot, _kpid = _dia_da_votacao(), _K.acervo_por_id()
        for f in _kfila:
            f['nome_cliente'] = _K.nome_exibido(f, _vot) or 'alguém'
            f['titulo_pedido'] = _K.titulo_limpo(f.get('titulo_pedido') or '', f.get('youtube_id'), _kpid)
    canal        = CANAIS.get(b['canal_atual'], CANAIS['rock'])
    try:
        import json as _jsn
        _gj = _sem_country_legado(_jsn.loads(b.get('generos_jukebox') or 'null'), b)   # 29/10/26: o Sertanejo antigo
        _gj = _cats_dos_temas(_gj)   # 14/12/26 (fatia 2): o pacote conta as categorias dele
    except Exception:
        _gj = None
    _curta = f'AND COALESCE(duracao_seg, 0) <= {int(YT_DUR_MAX_SEG)}'   # 17/10/26: show longo não conta (não dá pra pedir)
    if _gj:
        _ph = ','.join('?' * len(_gj))
        total_videos = conn3.execute(f'SELECT COUNT(*) FROM pubshow_videos WHERE ativo=1 {_curta} AND categoria IN ({_ph})', tuple(_gj)).fetchone()[0]
    else:
        total_videos = conn3.execute(f'SELECT COUNT(*) FROM pubshow_videos WHERE ativo=1 {_curta}').fetchone()[0]

    # PIX cent offset — cada pedido do dia recebe +N centavos para identificação no extrato
    # Ex: 1º pedido = R$5,00 / 2º = R$5,01 / 3º = R$5,02 ...
    pix_offset = 0
    if b.get('pix_key') and not _gw:
        try:
            pix_offset = conn3.execute(
                "SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND date(created_at,'-3 hours')=date('now','-3 hours')",
                (b['id'],)
            ).fetchone()[0]
        except Exception:
            pix_offset = 0

    conn3.close()

    # Fechado por horário: "Volta às {hora}" (16/10/26, A4.3)
    volta_as = ''
    if not aberto and (motivo_fechado or '').startswith('Jukebox disponível das'):
        volta_as = b.get('jukebox_hora_ini') or ''

    # 🎤 09/11/26 (V2b): a tela de cantar (karaoke.html) só abre pelo cartão 🎤 (GET ?k=1), no POST do cartão
    # (karaoke=1) e no PIX de um pedido de karaokê (mesmo com o modo já desligado: quem pagou vê o que houve). O resto é
    # sempre o jukebox.html, com o modo ligado ou não
    _tela_k = (bool((pix_pendente or {}).get('kara_vid')) or (_K.ligado(b) and (
        _kara_pedido or (request.method == 'GET' and pix_id is None and request.args.get('k') == '1'))))
    # o cartão 🎤 do jukebox.html: None = fora do piloto (nada aparece); 'on' = modo ligado E cobrando; 'off' = cinza
    # 🎤 14/12/26 (Diogo: "o botão do karaokê só aparece se o bar libera no sistema; se não libera, não aparece na tela do
    # cliente"): o cartão só existe com o interruptor do bar LIGADO (modo_karaoke); ligado sem cobrar (freio, Efí fora, env PIX
    # vazia) continua cinza. Desligado = nada (antes: cinza em todo bar do piloto). karaoke_volta = a faixa "Tua vez no palco"
    # continua sendo decidida pelo piloto: quem tem PIX aberto acha a tela dele mesmo se o bar desligou no meio da noite
    # (revisão 14/12): o freio "🎤 Karaokê aberto hoje" desligado também some com o cartão (é o bar fechando o karaokê)
    _kvolta = bool(_K.permitido(b) and 'modo_karaoke' in b)
    _kcard = (None if not (_kvolta and _K.ligado(b) and _K.cobrar_aceso(b)) else ('on' if _kara_bar_rota else 'off'))
    return render_template(_karaoke_tpl(b, _tela_k),
                           b=b, canal=canal,
                           volta_as=volta_as,
                           pix_titular=os.environ.get('PUBSHOW_PIX_TITULAR', '').strip(),
                           # só os tipos que o bar NÃO bloqueou (antes o card aparecia e o POST dava 'Tipo de pedido inválido')
                           # 27/10/26 (D4): cada tipo leva a linha da divisão ('div'), a MESMA conta que o servidor cobra
                           tipos={k: dict(v, div=_div_do_tipo(b, k, v['preco'])) for k, v in precos_bar.items() if k in tipos_bar},
                           donates={k: {'valores': [int(x) for x in DONATE_VALORES[k]],
                                        'div': {str(int(x)): _div_do_tipo(b, k, x) for x in DONATE_VALORES[k]}}
                                    for k in TIPOS_DONATE if k in tipos_bar},
                           tipos_disponiveis=tipos_bar,
                           musica_paga=_musica_paga(b),   # 💎 23/11/26: no Zero a música é R$ 2 no PIX (o ⏩)
                           div_oculta=not _div_ao_cliente(b),   # 💎 24/11/26: a tela do PIX mostra só o total (todo plano)
                           hh_desconto=hh_desconto,
                           fila=[dict(f) for f in fila],
                           sucesso=sucesso, erro=erro,
                           pix_pendente=pix_pendente,
                           total_videos=total_videos,
                           # 20/10/26: filtros do cliente com nome simples ("Rock", não "Rock Clips")
                           canais_nomes={k: {'nome': re.sub(r'\s+Clips$', '', v['nome']),
                                             'emoji': ESTILOS_BAR.get(k, v)['emoji']}   # 🌴 Reggae (o canal usa 🎸)
                                         for k, v in CANAIS.items()},
                           selo_estilos=_selo_estilos(b),   # 20/10/26: "🎸 Rock · 🌴 Reggae" em vez de "Variado"
                           aqui_toca=_aqui_toca(b),   # 29/10/26: a faixa "🎶 Aqui toca:" perto da busca (o salvo)
                           youtube_liberado=_youtube_liberado(b),
                           aberto=aberto, motivo_fechado=motivo_fechado,
                           aviso=aviso, token=token,
                           pix_offset=pix_offset,
                           # asaas_ativo = "PIX por gateway" (Asaas, ponte Efí ou split): QR automático + taxa no total
                           asaas_ativo=_gw,
                           pix_conv=_taxa_pix_bar(b, 'flash'),
                           # Efí ligada e o bar sem a conta Efí conectada: momentos pagos indisponíveis (só música grátis)
                           efi_sem_conta=(_efi and not _efi_conta_ok(b)),
                           # o celular só lembra o nome que o servidor ACEITOU (16/10/26, V4-02); no parabéns, o
                           # de quem manda (C2); na reabertura por GET, nada muda
                           nome_aceito=(_nome_lembrar or '') if (sucesso or pix_pendente) else '',
                           pix_url=(f'/pubshow/jukebox/{b["jukebox_token"] or b["code"]}/pix/{pix_pendente["pedido_id"]}'
                                    if pix_pendente else ''),
                           erro_tipo=erro_tipo, gratis_min=GRATIS_INTERVALO_MIN,   # crítico leigo A4/M3/M4
                           eleicao=_janela_eleitoral(),   # 18/10/26: aviso "o bar confere antes da TV" nos momentos
                           pausado=_pausa_resta_s(b) > 0,   # ⏸️ 16/11/26 (L2, V5): o celular sabe da pausa antes do PIX
                           pausa_resta=_pausa_resta_s(b),   # ⏸️ o cinza sai sozinho quando a pausa acaba
                           # 😏 16/11/26 (L2): o prazo da cantada (0 = não vence: split ou PIX manual; nada de "10 min")
                           cantada_ok_min=(CANTADA_OK_SEG // 60) if (_gw and _rota_efi(b) != 'split') else 0,
                           recado_max=RECADO_MAX,   # 16/11/26 (L2): o campo do recado no celular
                           # 🎵 07/12/26 (leva32 C): o "Recado na TV" da folha da música; no modo fundo (esporte + clipe
                           # na janela) a TV não tem placa, então o celular não oferece
                           recados_prontos=() if _fundo_ativo(b) else RECADOS_PRONTOS,
                           # 🎵 29/11/26 (leva29): o texto do 💌 🍻 😏, quem leva música junto e os temas do 🎂
                           de_para_max=DE_PARA_TEXTO_MAX, tipos_de_para=list(TIPOS_DE_PARA),
                           tipos_com_musica=list(TIPOS_COM_MUSICA), tipos_musica_obrig=list(TIPOS_MUSICA_OBRIGATORIA), parab_temas=_PT.para_celular(),
                           tema_padrao=_PT.TEMA_PADRAO,
                           # 24/10/26 (momentos no telão, D8): "O próximo brinde sai lá pelas 22h40." antes do PIX
                           brinde_proximo=(_brinde_proximo(b, (pix_pendente or {}).get('pedido_id') or locals().get('pedido_id_sucesso'))
                                           if 'brinde' in tipos_bar else ''),
                           # revisão CEL-1: momentos pagos que a TV mostra antes deste (1 por intervalo)
                           momentos_frente=_momentos_na_frente(b, (pix_pendente or {}).get('pedido_id') or locals().get('pedido_id_sucesso')),
                           pedido_id_sucesso=locals().get('pedido_id_sucesso'),
                           karaoke_meu_id=locals().get('_kara_meu'),   # 🎤 só o karaoke.html lê
                           # 🎤 tela 1: "As mais cantadas" (acervo karaokê, sem gastar busca). Fora da tela de cantar, nem calcula
                           karaoke_mais=(_karaoke_mais_cards(b) if _tela_k and _K.ligado(b) and aberto else []),
                           # 🎤 03/11/26 (V2a): karaoke_pix = a env deixa este bar cobrar (as telas novas só existem com
                           # ela); karaoke_cobra = o pedido novo paga agora (o polling corrige se o dono apertar o freio).
                           # 09/11/26 (V2b): na tela do PIX de karaokê com o modo já desligado, as telas da cobrança seguem
                           karaoke_pix=(_tela_k and (_K.ligado(b) or bool((pix_pendente or {}).get('kara_vid')))
                                        and _K.pix_permitido(b)),
                           karaoke_cobra=bool(_kara_bar_rota),
                           # 🎤 23/11/26 (preço novo): o PIX reaberto mostra o que ESTE QR cobra e o "sair" dele
                           karaoke_preco=_K.reais(_karaoke_cent_tela(pix_pendente)),
                           karaoke_txt=_karaoke_txt_tela(_karaoke_cent_tela(pix_pendente)),
                           # 🎤 09/11/26 (V2b): o cartão "🎤 Cante sua música" do jukebox.html ('on' | 'off' | None)
                           karaoke_card=_kcard, karaoke_volta=_kvolta, karaoke_preco_txt=_K.PRECO_TXT), status_http


@pubshow_bp.route('/jukebox/<token>/ja-paguei/<int:pedido_id>', methods=['POST'])
def jukebox_ja_paguei(token, pedido_id):
    """Cliente avisa que pagou o PIX.
    Se o bar tem 'requer_pix=1' (confirmação manual ativa):
      → pedido fica em 'aguardando_pix', aguarda bar confirmar no painel
      → retorna ok=True com modo='aguardando_bar'
    Se requer_pix=0 (trust-based):
      → entra direto na fila (comportamento original)
    """
    conn = get_pubshow_db()
    b = conn.execute(
        'SELECT id, requer_pix FROM pubshow_businesses WHERE jukebox_token=? OR code=?',
        (token, token)
    ).fetchone()
    if not b:
        conn.close()
        return jsonify({'ok': False, 'error': 'Bar não encontrado'}), 404

    # Pedido de GATEWAY (15/10/26): só confirma pelo gateway (webhook / admin "PIX caiu").
    # "Já paguei" nunca muda o status dele — nem na janela antes do Asaas responder.
    ped = conn.execute(
        'SELECT status, asaas_payment_id, via_gateway, tipo, ip_cliente FROM pubshow_pedidos WHERE id=? AND business_id=?',
        (pedido_id, b['id'])
    ).fetchone()
    _c = (request.args.get('c') or '').strip()
    if ped and ped['tipo'] == 'donate_sistema' and not (
            re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _c) and (ped['ip_cliente'] or '').endswith('#' + _c)):
        # conferência final 28/10/26 (D2): o dono não descobre pelo id que o donate existiu. Responde o mesmo que um id
        # que não existe neste bar, sem mexer no banco
        conn.close()
        if b['requer_pix']:
            return jsonify({'ok': True, 'modo': 'aguardando_bar',
                            'msg': 'Aviso enviado! O bar vai confirmar seu pagamento em instantes.'})
        return jsonify({'ok': False, 'error': 'Pedido não encontrado ou já confirmado'})
    if ped and (ped['asaas_payment_id'] or ped['via_gateway']):
        conn.close()
        if ped['status'] in ('pendente', 'exibido'):
            return jsonify({'ok': True, 'modo': 'direto'})
        return jsonify({'ok': False, 'modo': 'gateway',
                        'error': 'Esse PIX confirma sozinho assim que cair. Espera uns segundinhos.'})

    # Verifica se o bar exige confirmação manual de PIX
    if b['requer_pix']:
        # Não move para 'pendente' — bar precisa confirmar no painel
        # Apenas registra que o cliente avisou que pagou
        conn.execute(
            """UPDATE pubshow_pedidos SET pix_cliente_avisou=1
               WHERE id=? AND business_id=? AND status='aguardando_pix'""",
            (pedido_id, b['id'])
        )
        conn.commit(); conn.close()
        return jsonify({'ok': True, 'modo': 'aguardando_bar',
                        'msg': 'Aviso enviado! O bar vai confirmar seu pagamento em instantes.'})

    # Trust-based: sem exigência de PIX — entra direto na fila
    updated = conn.execute(
        """UPDATE pubshow_pedidos SET status=?
           WHERE id=? AND business_id=? AND status='aguardando_pix' AND asaas_payment_id IS NULL
           AND COALESCE(via_gateway,0)=0
           AND efi_txid IS NULL""",   # pedido da ponte Efí só sai pela consulta (pago de verdade)
        (_status_apos_pix(conn, pedido_id), pedido_id, b['id'])
    ).rowcount
    if updated:
        _vez_pelo_pix(conn, pedido_id)   # 🔢 23/11/26: o ⚡/👑 entra na fila na hora do aviso
        conn.commit(); conn.close()
        return jsonify({'ok': True, 'modo': 'direto'})
    # Não estava mais 'aguardando_pix' — pode já ter sido confirmado (duplo
    # clique, webhook Asaas, bar confirmou). Se o pedido existe e já está na
    # fila/exibido, é sucesso de verdade — não mostra "erro" pro cliente.
    ja = conn.execute(
        'SELECT status FROM pubshow_pedidos WHERE id=? AND business_id=?',
        (pedido_id, b['id'])
    ).fetchone()
    conn.commit(); conn.close()
    if ja and ja['status'] in ('pendente', 'exibido'):
        return jsonify({'ok': True, 'modo': 'direto'})
    return jsonify({'ok': False, 'error': 'Pedido não encontrado ou já confirmado'})


# ── API (usada pelo TV player via JS polling) ─────────────────────────────────

# Campos do pedido que a TV usa (tv.html, conferido 15/10/26). Antes ia a linha inteira
# (SELECT *): IP do cliente, payload/txid do PIX, id do Asaas, valor — dado pessoal à toa.
_CAMPOS_PEDIDO_TV = ('id', 'tipo', 'nome_cliente', 'mensagem', 'youtube_id', 'titulo_pedido')


def _pedido_para_tv(row):
    if not row:
        return None
    d = {k: row[k] for k in _CAMPOS_PEDIDO_TV}
    if (d['tipo'] == 'musica' or d['tipo'] in TIPOS_MUSICA_FILA) and _dia_da_votacao():
        d['nome_cliente'] = ''   # 18/10/26 (C1): no domingo o nome livre da música não vai pra TV (ela mostra "alguém")
    if d['tipo'] in TIPOS_RECADO_PRONTO and d['mensagem'] and d['mensagem'] not in RECADOS_PRONTOS:
        d['mensagem'] = ''   # 🎵 07/12/26 (leva32 C): trava dupla (linha antiga ou POST forjado): música só com recado pronto
    try:
        _ks = row.keys()
        # 🎵 29/11/26: "pra quem" (💌 🍻 😏), o título da música que vem junto e o tema do 🎂 (só o que a TV precisa)
        if 'para_quem' in _ks and row['para_quem'] and not _dia_da_votacao():
            d['para'] = row['para_quem']
        if 'musica_yt' in _ks and row['musica_yt'] and d['tipo'] in TIPOS_COM_MUSICA:
            d['mt'] = _yt_titulo_limpo(row['musica_tit'] or '') or ''
        if d['tipo'] == 'parabens' and 'parab_tema' in _ks and row['parab_tema']:
            _t = _PT.ficha(row['parab_tema'])
            _vs = _PT.videos_ok(_t) if _t else []
            if _vs:
                d.update(tema=_t['id'], tv=_vs, tn=_t['nome'], te=_t['emoji'], tc=_t['cor'])
    except Exception as ex:
        log.warning('[PUBSHOW] 🎵 extras do pedido pra TV: %s', ex)
    return d


# ── 24/10/26 (momentos no telão): trava do brinde e pino do aniversariante ─────────────────────────────────────────
# O exibido_at é gravado no horário de Brasília (now -3 h), como no /api/pedido-exibido.
BRINDE_INTERVALO_MIN = 15    # D8: 1 brinde a cada 15 min por bar (o 2º espera; o celular avisa a hora antes do PIX)
ANIVERSARIO_PINO_H = 1       # D7: "🎂 Aniversariante na casa" por 1 h (26/10/26: 8 h ficou a noite toda no Garage e o bar leu como TV travada)
ANIVERSARIO_PINO_MAX = 3
MUSICA_MIN_EST = 4           # ~4 min por música (a mesma conta do /api/fila-info e do /api/pedido-status)


def _aniversariantes_do_bar(conn, bid):
    """O 1º nome de cada parabéns EXIBIDO neste bar na última ANIVERSARIO_PINO_H hora (o nome_cliente é o aniversariante),
    sem repetir, os 3 mais recentes, na ordem em que passaram na TV. Nunca derruba o status."""
    try:
        rows = conn.execute(
            """SELECT nome_cliente FROM pubshow_pedidos
               WHERE business_id=? AND tipo='parabens' AND status='exibido'
                 AND created_at >= datetime('now','-1 day')   -- revisão S1: só o índice do dia, nunca o histórico todo
                 AND exibido_at >= datetime('now','-3 hours',?) AND TRIM(COALESCE(nome_cliente,'')) <> ''
               ORDER BY exibido_at DESC, id DESC LIMIT 20""", (bid, f'-{ANIVERSARIO_PINO_H} hours')).fetchall()
    except Exception:
        return []
    nomes, vistos = [], set()
    for r in rows:
        n = (r[0] or '').split()[0][:20]
        if n.lower() not in vistos:
            vistos.add(n.lower())
            nomes.append(n)
        if len(nomes) >= ANIVERSARIO_PINO_MAX:
            break
    return nomes[::-1]


def _momentos_na_frente(b, ate_id=None):
    """revisão CEL-1: quantos momentos pagos ('pendente') deste bar a TV mostra antes de um pedido novo (ou antes do
    ate_id, o da própria tela do PIX/sucesso). A TV mostra 1 por intervalo: com N na frente, sai depois de N+1 músicas.
    Nunca derruba a página."""
    conn = get_pubshow_db()
    try:
        return conn.execute(
            f"""SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status='pendente'
                  AND tipo IN ('parabens','dedicatoria','brinde','chegada','casamento','gorjeta','donate_bar','cantada',
                               'salve')
                  AND created_at >= {_JANELA_FILA} AND (?=0 OR id < ?)""",
            (b['id'], int(ate_id or 0), int(ate_id or 0))).fetchone()[0]
    except Exception:
        return 0
    finally:
        conn.close()


# ── 🙋 15/11/26 (Diogo): Ei, garçom! ─────────────────────────────────────────────────────────────────────────────────
GARCOM_INTERVALO_MIN = 5    # a mesma mesa chama de novo só depois disso (trote)
GARCOM_TV_MAX_SEG = 210     # 16/11/26 (L1): a TV só recebe o 🙋 pago há menos disso (era 30 min): chama antes de vencer
GARCOM_VENCE_SEG = 240      # 16/11/26 (L1): pago e não mostrado em 4 min = vence: a TV não chama, o bar devolve no balcão
GARCOM_TV_SINAL_SEG = 180   # 16/11/26 (L1): TV sem sinal há 3 min = recusa antes do PIX (o tv_visto_em grava 1x por minuto)
GARCOM_TV_SOM_SEG = 15      # 16/11/26 (L1): "TV muda" só quando nenhuma TV do bar avisou som nesse tempo (2 TVs; o sinal vem a cada 2,5 s)
_TV_COM_SOM = {}            # bar → hora do último sinal de uma TV COM som (em memória: o Procfile roda 1 worker)
MSG_GARCOM_TV_OFF = '📺 A TV do bar está desligada agora. Chama no aceno e tenta de novo daqui a pouco.'
MSG_GARCOM_TV_MUDA = '🔇 A TV do bar está sem som agora. Chama no aceno e tenta de novo daqui a pouco.'
# 16/11/26 (L2): a mesma recusa antes do PIX pros momentos pagos do intervalo (⚡ e música não mudam)
# 17/11/26: o 🙏 Donate para o bar NÃO entra (doação não se recusa, nem com a TV fora)
TIPOS_MOMENTO_TV = ('parabens', 'dedicatoria', 'brinde', 'salve', 'cantada')
MSG_MOMENTO_TV_OFF = '📺 A TV do bar está desligada agora. Tenta de novo daqui a pouco.'
MSG_MOMENTO_TV_MUDA = '🔇 A TV do bar está sem som agora. Tenta de novo daqui a pouco.'
# ── 🎵 29/11/26 (Diogo, leva29 itens 1 e 2): TODO pedido pago (🎂 💌 🍻 😏 📣) dá direito a escolher 1 música que entra
# FURANDO A FILA, já inclusa no preço (um PIX, um preço). 🙋 garçom e 🎤 karaokê não. A escolha é opcional. É a mecânica
# do ⚡ que já existe: quando o momento fica pago (e aprovado, na cantada), nasce uma linha ⚡ 'flash' de valor 0 com
# musica_pai = o momento (_momento_musicas_soltar, no /api/status). O dinheiro é todo da linha do momento: a do ⚡ nunca
# cobra, nunca entra em repasse e nunca vira "PIX a devolver". 💌 🍻 😏 📣: o momento sai na TV no intervalo LOGO ANTES da
# música dele (o /api/status o manda quando o ⚡ dele é a próxima música) e a música toca com o recado na tarja. 🎂: a
# música nasce DEPOIS do momento do parabéns (status 'exibido'). Sem música escolhida, tudo igual a antes.
TIPOS_COM_MUSICA = ('parabens', 'dedicatoria', 'brinde', 'cantada', 'salve')
# 💌 🍻 😏: "Seu nome" → "Pra quem" + um texto curto de até DE_PARA_TEXTO_MAX letras (os outros seguem no RECADO_MAX)
TIPOS_DE_PARA = ('dedicatoria', 'brinde', 'cantada')
DE_PARA_TEXTO_MAX = 80
TIPOS_PARA_OBRIGATORIO = ('dedicatoria', 'cantada')   # 🍻 o brinde pode ser geral (sem "pra quem" = o bar todo)
MSG_PARA_QUEM = 'Diz pra quem é. O nome sai na TV. 💌'
MSG_PARA_QUEM_RUIM = 'Sem palavrão, política, link ou telefone no "pra quem", beleza? 😉'
# 🎵 04/12/26 (Garage, áudio do dono: "paguei 7,90 só pra aparecer uma mensagem"): no 💌 🍻 😏 📣 a música é OBRIGATÓRIA,
# como no ⚡ furar (o cliente não via que podia escolher). O 🎂 segue opcional (o parabéns já é a música dele).
# A trava é no celular (o envio sem música abre a busca); o servidor aceita como antes (página aberta antes da subida).
TIPOS_MUSICA_OBRIGATORIA = ('dedicatoria', 'brinde', 'cantada', 'salve')


def _momento_musica_erro(b, yt, tit, ip_cliente, nome):
    """🎵 29/11/26: a música que vai junto do momento passa pelas MESMAS travas do ⚡ furar (id, karaokê só no cartão,
    10 min, estilo do bar, já na fila, vídeo que não toca, política). Devolve (erro, info do vídeo); erro '' = pode."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', yt or ''):
        return 'Música inválida. Escolhe na lista. 🎵', {}
    if _karaoke_video(tit, '', yt):
        return _msg_karaoke_so_cartao(b), {}
    if _musica_longa(b, yt, 'flash'):
        return MSG_MUSICA_LONGA, {}
    with _recusa_contexto(origem='momento', ip=ip_cliente):   # 🚫 15/12/26 (leva38): a recusa fica marcada como do momento
        _fe = _fora_do_estilo(b, yt, tit)
        if _fe:
            return _fe, {}
        _ps = _pago_sem_certeza(b, yt, tit)   # 🎸 13/12/26 (leva36): a música do momento PAGO fura a fila: só confirmada
        if _ps:   # 14/12/26 (revisão 1a): momento não tem "Grátis": texto próprio
            return MSG_MOMENTO_SO_GRATIS, {}
    if _musica_na_fila(b, yt, ip_cliente, 'flash', nome):
        return '🎵 Essa música já foi pedida e vai tocar. Escolhe outra.', {}
    info = {}
    _e = _validar_video_pedido(b, yt, info)
    if _e:
        return _e, {}
    if _tem_politica(info.get('titulo') or tit, _janela_eleitoral()):
        return MSG_POLITICA_MUSICA, {}
    if info.get('karaoke_video'):
        return _msg_karaoke_so_cartao(b), {}
    return '', info


def _momento_extras_grava(conn, pid, para_quem, musica_yt, musica_tit, tema):
    """🎵 29/11/26: grava "pra quem", a música junto e o tema do 🎂 no pedido novo (UPDATE à parte, como o karaokê: banco
    sem as colunas perde só isso, nunca o pedido). Quem chama faz o commit."""
    if not (para_quem or musica_yt or tema):
        return
    try:
        conn.execute('UPDATE pubshow_pedidos SET para_quem=?, musica_yt=?, musica_tit=?, parab_tema=? WHERE id=?',
                     (para_quem or None, musica_yt or None, (musica_tit or '')[:80] or None, tema or None, pid))
    except sqlite3.OperationalError as ex:
        log.warning('[PUBSHOW] 🎵 os extras do pedido %s não gravaram: %s', pid, ex)


def _momento_musicas_soltar(conn, bid):
    """🎵 29/11/26: o momento PAGO com música escolhida ganha a linha ⚡ dela (1 vez só, valor 0). 💌 🍻 😏 📣: assim que
    o momento fica 'pendente' (pago, e aprovado na cantada); a vez é a hora do PIX (como o ⚡). 🎂: depois que o momento
    passou na TV ('exibido'), com musica_frente=1: 🎂 30/11/26 (Garage) ela é a PRÓXIMA música, na frente de 🚀, ⚡ e da
    trava (grupo 0 do _SQL_GRUPO_FILA). Roda no /api/status (a TV pergunta a cada ~3 s) e no /api/pedido-exibido do 🎂
    (nasce na hora em que o parabéns começa, sem esperar o poll). Dá o commit quando criou. Erro = 0 (nunca derruba a TV)."""
    try:
        rows = conn.execute(
            f"""SELECT * FROM pubshow_pedidos p WHERE business_id=? AND tipo IN ({','.join('?' * len(TIPOS_COM_MUSICA))})
                 AND status IN ('pendente','exibido') AND created_at >= {_JANELA_FILA}
                 AND musica_yt IS NOT NULL AND TRIM(musica_yt)<>'' AND (tipo<>'parabens' OR status='exibido')
                 AND NOT EXISTS (SELECT 1 FROM pubshow_pedidos f WHERE f.musica_pai=p.id)
               ORDER BY created_at, id LIMIT 20""", (bid, *TIPOS_COM_MUSICA)).fetchall()
        # ↑ "created_at, id" usa o idx_pedidos_musica_yt (o "ORDER BY id" levava o SQLite pro índice do bar inteiro: m14)
        n = 0
        for r in rows:
            vez = None if r['tipo'] == 'parabens' else (str(r['pago_em'] or '').strip()[:19] or None)
            conn.execute(
                """INSERT INTO pubshow_pedidos (business_id, tipo, nome_cliente, mensagem, categoria, status, valor,
                       valor_cobrado, youtube_id, titulo_pedido, ip_cliente, via_gateway, musica_pai, musica_frente,
                       created_at)
                   VALUES (?, 'flash', ?, '', ?, 'pendente', 0, 0, ?, ?, ?, 0, ?, ?, COALESCE(?, datetime('now')))""",
                (bid, r['nome_cliente'], r['categoria'], r['musica_yt'], r['musica_tit'], r['ip_cliente'], r['id'],
                 1 if r['tipo'] == 'parabens' else 0, vez))
            n += 1
        if n:
            conn.commit()
            _karaoke_cache_limpar(bid)   # a fila mudou (o "entra em Nº" do karaokê)
        return n
    except Exception as ex:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning('[PUBSHOW] 🎵 a música junto do momento (bar %s) não entrou: %s', bid, ex)
        return 0


def _rec_do_momento(conn, pai_id):
    """🎵 29/11/26: o recado que a TV escreve enquanto a música do momento toca: {t: tipo, e: emoji, de, para, msg}.
    None = o momento sumiu, ou o dono o tirou (revisão 29/11, B1: só 'pendente' ou 'exibido' vai pra tarja)."""
    try:
        r = conn.execute('SELECT tipo, nome_cliente, para_quem, mensagem, status FROM pubshow_pedidos WHERE id=?',
                         (pai_id,)).fetchone()
    except Exception:
        return None
    if not r or r['status'] not in ('pendente', 'exibido'):
        return None
    vot = _dia_da_votacao()
    pb = r['tipo'] == 'parabens'   # 🎂 01/12/26 (pente fino): no 🎂 o nome_cliente é o ANIVERSARIANTE: "🎂 pra NOME"
    return {'t': r['tipo'], 'e': TIPOS_PEDIDO.get(r['tipo'], {}).get('emoji', '🎵'),
            'de': '' if vot or pb else (r['nome_cliente'] or ''),
            'para': '' if vot else ((r['nome_cliente'] if pb else r['para_quem']) or ''),
            'msg': '' if r['tipo'] == 'parabens' else (r['mensagem'] or '')}


# ── 🎂 29/11/26 (Diogo, leva29 item 3): o PARABÉNS POR TEMA (fichas em pubshow_parabens_temas.py). O 🎂 com tema
# espera _PT.MUSICAS_ANTES músicas começarem na TV depois do PIX (a TV avisa pelo /api/tv-musica; teto de
# _PT.ESPERA_MAX_MIN min), com as chamadas na tarja (parabens_vem do /api/status). Depois é o momento: 3·2·1·CANTA!, o
# trecho do clipe do tema com o nome grande e 10-15 s de frases + a frase do bar. A música escolhida fura a fila depois.
# 🎂 30/11/26 (Garage, leva30): MUSICAS_ANTES = 2 (eram 3 que COMEÇAVAM depois do PIX: na prática 4, com a que tocava).
# Conta qualquer clipe que a TV começa (grátis, ⚡, 🚀, música da casa): pago depois do 🎂 não o empurra. A que JÁ tocava
# na hora do PIX conta como a 1ª quando ainda tem _PT.ATUAL_MIN_S pela frente (a TV sabe e avisa no /api/tv-musica);
# senão o 🎂 sai depois das 2 seguintes. A música escolhida no 🎂 toca LOGO depois dele (grupo 0 da fila).
_TV_MUSICA_ULT = {}   # {bar: o último clipe que a TV avisou} (1 worker: memória basta; reiniciou = conta 1 a mais, no máx.)


def _parab_tema_ok(tid):
    """O id do tema se ele existe e tem clipe válido; senão '' (o 🎂 sem tema = a cena de 16 s de antes)."""
    t = _PT.ficha(tid)
    return t['id'] if t and _PT.videos_ok(t) else ''


def _sql_parab_segura():
    """O pedaço do WHERE que SEGURA o 🎂 com tema até as músicas de antes começarem (ou o teto de minutos)."""
    return ("NOT (tipo='parabens' AND TRIM(COALESCE(parab_tema,''))<>'' AND COALESCE(parab_musicas,0) < %d "
            "AND datetime(COALESCE(NULLIF(TRIM(pago_em),''), created_at)) > datetime('now','-%d minutes'))"
            % (int(_PT.MUSICAS_ANTES), int(_PT.ESPERA_MAX_MIN)))


# 🎉 01/12/26 (leva30, etapa 2; Diogo: "o parabéns é o momento em que o bar inteiro olha; a plateia vira participante").
# (a) Do 1º aviso do 🎂 (pago, esperando) até PLATEIA_DEPOIS_S depois da cena, cada celular com o QR aberto manda 1
# "🎉 parabéns" GRÁTIS, sem texto livre; a TV escreve "🎉 A mesa 4 mandou parabéns!" ou "🎉 Mais um parabéns pra NOME!
# (7)" numa linha só (várias seguidas = a mesma linha com o número). Não é pedido: nada de fila, PIX, cota de busca ou
# dinheiro, e nada de placar entre mesas. O dono desliga no painel (parab_plateia, ligado por padrão). Sem endpoint de
# polling novo: a TV lê no /api/status (1 SELECT a mais, só com o interruptor ligado) e o celular no /api/fila-info?so=parab.
# (b) Logo depois da cena, o convite "🎁 Mandar uma música pra NOME": a 💌 dedicatória de hoje com o "pra quem" já
# preenchido (preço e divisão sem mudar). A TV mostra ~20 s (tv_pedidos.js); o celular, até a janela fechar.
PLATEIA_CENA_S = 60       # a cena do 🎂 (3·2·1, o trecho do tema e as frases) dura ~1 min depois do exibido_at
PLATEIA_DEPOIS_S = 120    # e o botão fica mais 2 min depois dela
PLATEIA_POR_IP = 40       # por 🎂, no mesmo IP: o Wi-Fi do bar inteiro sai num IP só (folga larga)
PLATEIA_TETO = 150        # por 🎂, no bar inteiro (revisão e2, C3: um bar não tem 400 celulares; o XFF vem do cliente)


def _plateia_ligada(b):
    """🎉 o interruptor do dono (ligado por padrão; banco sem a coluna = ligado)."""
    try:
        v = b['parab_plateia'] if 'parab_plateia' in b.keys() else 1
    except (AttributeError, IndexError, KeyError, TypeError):
        v = 1
    return v is None or bool(v)


def _plateia_parab(conn, bid, cid=''):
    """🎉 O 🎂 da plateia agora: o que acabou de passar (até PLATEIA_CENA_S + PLATEIA_DEPOIS_S do exibido_at, que o
    /api/pedido-exibido grava na hora de Brasília) ou, sem ele, o 1º pago que espera. 1 SELECT, pelo índice
    bar+status+created_at; as contas da plateia pelo índice único (parab_id, cid).
    Devolve {id, n (o nome como a TV escreve), f: 'vem' | 'agora' (a cena) | 'depois', q (quantos mandaram),
    m (a mesa do último, ou ''), ja (este celular já mandou)} ou None."""
    r = conn.execute(
        "SELECT p.id, p.nome_cliente, p.status, CAST(strftime('%s', datetime('now','-3 hours')) AS INTEGER) - "
        "CAST(strftime('%s', p.exibido_at) AS INTEGER) AS ha, "
        "(SELECT COUNT(*) FROM pubshow_parab_plateia x WHERE x.parab_id=p.id) AS q, "
        "(SELECT x.mesa FROM pubshow_parab_plateia x WHERE x.parab_id=p.id ORDER BY x.id DESC LIMIT 1) AS m, "
        "EXISTS (SELECT 1 FROM pubshow_parab_plateia x WHERE x.parab_id=p.id AND x.cid=?) AS ja "
        "FROM pubshow_pedidos p WHERE p.business_id=? AND p.status IN ('pendente','exibido') "
        "AND p.created_at >= datetime('now','-6 hours') AND p.tipo='parabens' "
        "AND (p.status='pendente' OR p.exibido_at >= datetime('now','-3 hours',?)) "
        "ORDER BY p.status='exibido' DESC, p.exibido_at DESC, p.created_at, p.id LIMIT 1",
        (cid or '', bid, f'-{PLATEIA_CENA_S + PLATEIA_DEPOIS_S} seconds')).fetchone()
    if not r:
        return None
    ha = r['ha'] if r['status'] == 'exibido' else None
    return {'id': int(r['id']), 'n': '' if _dia_da_votacao() else _nome_tv(r['nome_cliente']),
            'f': 'vem' if ha is None else ('agora' if ha < PLATEIA_CENA_S else 'depois'),
            'q': int(r['q'] or 0), 'm': str(r['m'] or ''), 'ja': bool(r['ja'])}


def _plateia_mesa(conn, bid, cid):
    """🎉 A mesa deste celular hoje: a do último 🙋 garçom pago ou do 🎤 cantor com mesa (últimas 4 h), só número de 1 a 3
    dígitos (o balcão e o resto = ''). O cliente nunca digita nada aqui."""
    try:
        r = conn.execute(
            "SELECT tipo, nome_cliente, karaoke_mesa FROM pubshow_pedidos WHERE business_id=? "
            "AND status IN ('pendente','exibido') AND created_at >= datetime('now','-4 hours') AND substr(ip_cliente, ?)=? "
            "AND (tipo='garcom' OR TRIM(COALESCE(karaoke_mesa,''))<>'') ORDER BY created_at DESC, id DESC LIMIT 1",
            (bid, -(len(cid) + 1), '#' + cid)).fetchone()
    except sqlite3.Error:
        return ''
    if not r:
        return ''
    m = _mesa_garcom(r['nome_cliente'] if r['tipo'] == 'garcom' else r['karaoke_mesa'])
    return m if re.fullmatch(r'[1-9][0-9]{0,%d}' % (GARCOM_MESA_MAX_DIGITOS - 1), m) else ''


# o 💌 😏 📣 com música só sai no intervalo logo antes da música dele (quem o manda é o /api/status); o ⚡ dele recusado
# ou tirado da fila = o momento volta a sair sozinho, como antes. 🍻 revisão 29/11 (C4): o brinde NÃO espera a música: ele
# segue a trava dele (1 a cada BRINDE_INTERVALO_MIN) e a música toca quando chegar a vez, com o recado na tarja
TIPOS_MOMENTO_SOZINHO = ('parabens', 'brinde')   # não sai "logo antes da música" nem conta exibido quando ela começa


def _sql_nao_sozinho():
    """O pedaço do WHERE do momento que sai logo antes da música dele (💌 😏 📣): fora o 🎂 e o 🍻."""
    return 'tipo NOT IN (' + ','.join("'%s'" % t for t in TIPOS_MOMENTO_SOZINHO) + ')'


_SQL_MOMENTO_ESPERA_MUSICA = ("NOT (tipo NOT IN ('parabens','brinde') AND TRIM(COALESCE(musica_yt,''))<>'' AND NOT EXISTS (SELECT 1 FROM "
                              "pubshow_pedidos f WHERE f.musica_pai=pubshow_pedidos.id AND f.status IN ('recusado','dispensado')))")
# 🎵 revisão 29/11 (C5): na fila do painel, a música que veio paga dentro de um momento leva o tipo e o nome do momento
# (o selo "🎵 JÁ PAGA" e o aviso da 🗑️); a linha dela não tem pago_em nem valor
_SQL_PAI_PAINEL = (", (SELECT x.tipo FROM pubshow_pedidos x WHERE x.id=pubshow_pedidos.musica_pai) AS pai_tipo"
                   ", (SELECT x.nome_cliente FROM pubshow_pedidos x WHERE x.id=pubshow_pedidos.musica_pai) AS pai_nome")
CANTADA_OK_SEG = 600       # 😏 16/11/26 (L2): a cantada paga sem o OK do dono em 10 min (do PIX) vence: o bar devolve no balcão
CANTADA_VENCE_ATE_SEG = 3600   # 😏 só vence a paga há menos disso (a antiga parada no OK fica no OK, como antes)
# 😏 só vence a paga na PONTE Efí ou no Asaas: o PIX está na conta do PubShow e volta 100% pro bar no repasse. No split o
# bar já recebeu só a parte dele e no PIX manual o dinheiro já é do bar: lá a cantada fica no OK do dono, sem prazo
_SQL_CANTADA_BALCAO = "(TRIM(COALESCE(efi_txid,''))<>'' OR TRIM(COALESCE(asaas_payment_id,''))<>'')"
# 🙋 16/11/26 (L1, Diogo: "o bar devolve na hora em espécie"): o 🙋 vencido é do balcão, nunca da Efí: fica fora de toda
# lista de "PIX a devolver" (admin, 💰 Dinheiro) e do aviso de devolução parada. 😏 16/11/26 (L2): a cantada vencida também
_SQL_GARCOM_BALCAO = f"(tipo IN ('garcom','cantada') AND COALESCE(karaoke_pulado,0)={_K.PULADO_FALHOU})"
# a cobrança do split que a Efí já devolveu, está devolvendo ou vai devolver (aprovada no saas-admin)
_SQL_COB_DEVOLVIDA = "status IN ('devolvendo','devolvida') OR COALESCE(dev_aprovacao,'') LIKE 'aprovada%'"
# 15/11/26 (travas, 40_PROPOSTA): tetos do BAR inteiro, contando os chamados PAGOS, conferidos ANTES do PIX
GARCOM_BAR_INTERVALO_SEG = 120   # 1 chamado pago a cada 2 min no bar (a TV não vira sirene)
GARCOM_BAR_HORA_MAX = 12         # no máximo 12 chamados pagos por hora no bar (janela corrida de 60 min)
GARCOM_MESA_MAX_DIGITOS = 3      # a mesa é só número, de 1 a 3 dígitos
_MESA_LIXO = re.compile(r'[^0-9A-Za-zÀ-ÖØ-öø-ÿ -]')


def _mesa_garcom(txt):
    """'mesa 12' / 'Mesa12' / ' 012 ' / 'Mesa b-3' → '12' / '12' / '12' / 'B-3': a mesa do Ei, garçom! (até 8 letras,
    maiúsculas). '' = vazia. 15/11/26 (travas): o POST só aceita 1 a GARCOM_MESA_MAX_DIGITOS dígitos; o zero da frente
    sai ('07' e '7' são a mesma mesa na trava de 5 min)."""
    s = _sem_invisiveis(str(txt or '')).strip()
    s = re.sub(r'(?i)^mesa(?:\b|(?=[0-9]))[\s:nº°#.-]*', '', s)
    s = ' '.join(_MESA_LIXO.sub('', s).split())
    if re.fullmatch(r'[0-9]+', s):
        s = s.lstrip('0') or '0'
    return s[:8].strip().upper()


def _mesa_garcom_ok(mesa):
    """15/11/26 (travas): a mesa do 🙋 é só número, de 1 a GARCOM_MESA_MAX_DIGITOS dígitos."""
    return bool(re.fullmatch(r'[0-9]{1,%d}' % GARCOM_MESA_MAX_DIGITOS, mesa or ''))


def _karaoke_mesa_ok(mesa):
    """🎤 18/11/26 (mesa do cantor): a mesa do cantor, já limpa pelo _mesa_garcom, vale se é o BALCÃO ou de 1 a
    GARCOM_MESA_MAX_DIGITOS dígitos SEM a mesa 0 (19/11, revisão). O 🙋 garçom segue no _mesa_garcom_ok."""
    return mesa == _K.BALCAO or bool(re.fullmatch(r'[1-9][0-9]{0,%d}' % (GARCOM_MESA_MAX_DIGITOS - 1), mesa or ''))


def _karaoke_mesa_grava(conn, pid, mesa, so_aberto=False):
    """🎤 18/11/26 (mesa do cantor): grava a mesa do pedido de karaokê ('7' / 'BALCÃO'; '' = NULL). UPDATE à parte: banco
    sem a coluna (migração falhou) perde só a mesa, nunca a marca do karaokê. so_aberto = só o PIX ainda aberto (a trava
    que reabre). Quem chama faz o commit. True = mudou a linha (19/11: o PIX que já caiu no meio não muda: False)."""
    try:
        cur = conn.execute('UPDATE pubshow_pedidos SET karaoke_mesa=? WHERE id=?'
                           + (" AND status='aguardando_pix'" if so_aberto else ''), (mesa or None, pid))
        return cur.rowcount > 0
    except sqlite3.OperationalError as ex:
        log.warning('[PUBSHOW] karaokê: a mesa do pedido %s não gravou: %s', pid, ex)
        return False


def _garcom_bar_espera_min(b):
    """15/11/26 (travas): minutos até o BAR aceitar outro 🙋 (0 = pode). Conta os chamados PAGOS do bar (pago_em,
    UTC), esperando a TV ou já mostrados: 1 a cada GARCOM_BAR_INTERVALO_SEG e até GARCOM_BAR_HORA_MAX por hora. PIX
    gerado e não pago não conta. Nunca derruba o pedido (erro = 0)."""
    conn = get_pubshow_db()
    try:
        pagos = [datetime.fromisoformat(str(r[0])[:19]) for r in conn.execute(
            """SELECT pago_em FROM pubshow_pedidos WHERE business_id=? AND tipo='garcom'
                 AND status IN ('pendente','exibido') AND pago_em >= datetime('now', '-60 minutes')
               ORDER BY pago_em ASC""", (b['id'],)).fetchall()]
        if not pagos:
            return 0
        agora = datetime.utcnow()
        falta = GARCOM_BAR_INTERVALO_SEG - (agora - pagos[-1]).total_seconds()
        if len(pagos) >= GARCOM_BAR_HORA_MAX:
            # o chamado que tem de sair da janela de 60 min pra sobrar vaga
            falta = max(falta, 3600 - (agora - pagos[len(pagos) - GARCOM_BAR_HORA_MAX]).total_seconds())
        return max(1, int(-(-falta // 60))) if falta > 0 else 0
    except Exception:
        return 0
    finally:
        conn.close()


def _garcom_espera_min(b, mesa):
    """Minutos até esta mesa poder chamar o garçom de novo (0 = pode). Conta os PAGOS da mesa (pago_em, UTC) nos
    últimos GARCOM_INTERVALO_MIN, esperando a TV ou já mostrados. Nunca derruba o pedido (erro = 0)."""
    conn = get_pubshow_db()
    try:
        ult = conn.execute(
            """SELECT MAX(pago_em) FROM pubshow_pedidos WHERE business_id=? AND tipo='garcom' AND nome_cliente=?
                 AND status IN ('pendente','exibido') AND pago_em >= datetime('now', ?)""",
            (b['id'], mesa, f'-{GARCOM_INTERVALO_MIN} minutes')).fetchone()[0]
        if not ult:
            return 0
        passou = (datetime.utcnow() - datetime.fromisoformat(str(ult)[:19])).total_seconds()
        return max(1, int(-(-(GARCOM_INTERVALO_MIN * 60 - passou) // 60)))
    except Exception:
        return 0
    finally:
        conn.close()


def _garcom_tv_fora(b):
    """🙋 16/11/26 (L1): '' = a TV pode chamar agora. Senão, o texto da recusa ANTES do PIX: a TV não dá sinal há mais de
    GARCOM_TV_SINAL_SEG (desligada ou sem internet: o tv_visto_em do /api/status) ou está muda (a faixa só sai com som).
    TV que nunca deu sinal não recusa (bar ainda montando): se alguém pagar, o vencimento de 4 min cobre."""
    try:
        visto = str((b['tv_visto_em'] if 'tv_visto_em' in b.keys() else '') or '')[:19]
        if not visto:
            return ''
        if (datetime.utcnow() - datetime.strptime(visto, _FMT_UTC)).total_seconds() > GARCOM_TV_SINAL_SEG:
            return MSG_GARCOM_TV_OFF
        # muda = o último sinal veio sem som E nenhuma TV do bar avisou som em GARCOM_TV_SOM_SEG: com 2 TVs no mesmo
        # código, uma muda de propósito, o tv_som troca a cada sinal e a recusa sairia ao acaso
        if ('tv_som' in b.keys() and b['tv_som'] == 0
                and _time.time() - _TV_COM_SOM.get(b['id'], 0) > GARCOM_TV_SOM_SEG):
            return MSG_GARCOM_TV_MUDA
    except Exception:
        return ''
    return ''


def _garcom_vencer(conn, bid):
    """🙋 16/11/26 (L1, o furo de dinheiro): o 🙋 PAGO que a TV não mostrou em GARCOM_VENCE_SEG vence. A TV não chama mais
    (o /api/status só manda o pago há menos de GARCOM_TV_MAX_SEG): a marca karaoke_pulado = PULADO_FALHOU (o celular
    lê "fala no balcão") e 'recusado' (fora do caixa do bar). Diogo: "o bar devolve na hora em espécie": NINGUÉM
    devolve pela Efí. O vencido fica fora de toda lista de "PIX a devolver" (_SQL_GARCOM_BALCAO) e, no split, fora da
    fila de OK (sem marcar_devolucao_manual). O bar devolve em dinheiro no balcão e o dono marca no painel
    (painel_garcom_devolvi). Sem rede. Roda no /api/status, no /api/pedido-status, no painel e no fila-json: a TV
    desligada não segura o vencimento. Uma vez só e sem corrida com o /api/pedido-exibido: os 2 só mudam a linha
    'pendente', e o 1º UPDATE daqui já segura a escrita do SQLite até o commit. Dá o commit. Devolve quantos
    venceram; erro = 0 (nunca derruba quem chama)."""
    try:
        ids = [r[0] for r in conn.execute(
            "SELECT id FROM pubshow_pedidos WHERE business_id=? AND tipo='garcom' AND status='pendente' "
            "AND COALESCE(karaoke_pulado,0)=0 AND datetime(COALESCE(pago_em, created_at)) <= datetime('now', ?)",
            (bid, f'-{GARCOM_VENCE_SEG} seconds')).fetchall()]
        # 😏 16/11/26 (L2): a cantada PAGA que o dono não liberou nem recusou em CANTADA_OK_SEG, contados do PIX (pago_em),
        # vence pelo MESMO caminho (o bar devolve no balcão). Corrida com o ✅ Mostrar (painel_aprovar) e o 🚫 Não mostrar
        # fechada no banco: os 3 só mudam a linha 'aguardando_ok'. Só a paga na ponte ou no Asaas (_SQL_CANTADA_BALCAO)
        # e há menos de CANTADA_VENCE_ATE_SEG; na janela eleitoral, não a que o /api/status devolveu pro OK
        _jan, _jp = ((" AND created_at >= ?", (_inicio_janela_utc(),)) if _janela_eleitoral() else ('', ()))
        ids_c = [r[0] for r in conn.execute(
            "SELECT id FROM pubshow_pedidos WHERE business_id=? AND tipo='cantada' AND status='aguardando_ok' "
            "AND COALESCE(karaoke_pulado,0)=0 AND TRIM(COALESCE(pago_em,''))<>'' AND " + _SQL_CANTADA_BALCAO +
            " AND datetime(pago_em) <= datetime('now', ?) AND datetime(pago_em) >= datetime('now', ?)" + _jan,
            (bid, f'-{CANTADA_OK_SEG} seconds', f'-{CANTADA_VENCE_ATE_SEG} seconds', *_jp)).fetchall()]
        n = nc = 0
        for pid in ids:
            if conn.execute("UPDATE pubshow_pedidos SET karaoke_pulado=?, status='recusado' WHERE id=? "
                            "AND status='pendente' AND COALESCE(karaoke_pulado,0)=0", (_K.PULADO_FALHOU, pid)).rowcount != 1:
                continue   # a TV marcou exibido antes: vale o exibido
            n += 1
        for pid in ids_c:
            if conn.execute("UPDATE pubshow_pedidos SET karaoke_pulado=?, status='recusado' WHERE id=? "
                            "AND status='aguardando_ok' AND COALESCE(karaoke_pulado,0)=0", (_K.PULADO_FALHOU, pid)).rowcount != 1:
                continue   # o dono decidiu antes: vale a decisão dele
            nc += 1
        if ids or ids_c:
            conn.commit()   # fecha a escrita também quando a outra ponta ganhou (nenhuma linha mudou)
        if n:
            log.warning('[PUBSHOW] bar %s: %s 🙋 pago(s) sem a TV chamar em %s s → recusado, o bar devolve no balcão',
                        bid, n, GARCOM_VENCE_SEG)
        if nc:
            log.warning('[PUBSHOW] bar %s: %s 😏 cantada(s) paga(s) sem o OK em %s s → recusado, o bar devolve no balcão',
                        bid, nc, CANTADA_OK_SEG)
        return n + nc
    except Exception as ex:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning('[PUBSHOW] 🙋 vencimento do bar %s falhou: %s', bid, ex)
        return 0


def _garcom_a_devolver(conn, bid):
    """🙋 16/11/26 (L1): o card do painel "A TV não chamou": os 🙋 vencidos (_garcom_vencer) dos últimos 7 dias que o dono
    ainda não marcou como devolvidos em dinheiro, nem devolvidos pela Efí, nem já num repasse. [{'id', 'mesa', 'hora',
    'valor_txt', 'visto'}], o mais antigo em cima; visto = o celular de quem pagou já leu "fala no balcão" (só aí o
    dono marca). Erro = [] (nunca derruba o painel)."""
    try:
        rows = conn.execute(
            "SELECT id, tipo, nome_cliente, pago_em, COALESCE(valor_cobrado, valor, 0) AS v, garcom_aviso_em FROM pubshow_pedidos "
            "WHERE business_id=? AND tipo IN ('garcom','cantada') AND status='recusado' AND COALESCE(karaoke_pulado,0)=? "
            "AND TRIM(COALESCE(pago_em,''))<>'' AND devolvido_dinheiro_em IS NULL AND estornado_em IS NULL "
            "AND repasse_manual_id IS NULL AND datetime(pago_em) >= datetime('now', '-7 days') "
            # sem o aviso lido pelo cliente a linha só fica a noite (12 h): quem nunca olhou o celular não vira card eterno.
            # 😏 17/11/26 (revisão A, M3): a cantada fica os 7 dias (o ✅ dela não espera o aviso; sem o card os R$ 6
            # ficavam sem lista nenhuma)
            "AND (garcom_aviso_em IS NOT NULL OR tipo='cantada' OR datetime(pago_em) >= datetime('now', '-12 hours')) "
            "ORDER BY id LIMIT 30",
            (bid, _K.PULADO_FALHOU)).fetchall()
        fora = set()
        if rows and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pubshow_pay_cobrancas'").fetchone():
            ids = [r['id'] for r in rows]
            fora = {r[0] for r in conn.execute(
                f"SELECT pedido_id FROM pubshow_pay_cobrancas WHERE ({_SQL_COB_DEVOLVIDA}) "
                f"AND pedido_id IN ({','.join('?' * len(ids))})", ids)}
        # 😏 16/11/26 (L2): 'tipo' = 'garcom' (mesa = a mesa) ou 'cantada' (mesa = o nome de quem mandou)
        return [{'id': r['id'], 'tipo': r['tipo'], 'mesa': r['nome_cliente'] or '', 'hora': _repasse_brt(r['pago_em'], '%H:%M'),
                 # 😏 16/11/26 (L2): na cantada o ✅ não espera o aviso lido (os 10 min foram ditos ANTES do PIX)
                 'valor_txt': _reais_curto(r['v']), 'visto': bool(r['garcom_aviso_em']) or r['tipo'] == 'cantada'}
                for r in rows if r['id'] not in fora]
    except Exception as ex:
        log.warning('[PUBSHOW] 🙋 a devolver do bar %s não leu: %s', bid, ex)
        return []


def _ok_com_prazo(rows):
    """😏 16/11/26 (L2): cada linha do "Precisa do seu OK" ganha ok_resta_s = segundos até a cantada paga vencer
    (CANTADA_OK_SEG contados do PIX; pago_em em UTC). None = sem prazo: a MESMA regra do _garcom_vencer (outro tipo,
    sem PIX, split ou PIX manual, paga há CANTADA_VENCE_ATE_SEG ou mais, devolvida pro OK na janela eleitoral).
    Chamar com o created_at do banco (antes do _pedidos_com_hora_local). Nunca derruba o painel."""
    agora = datetime.utcnow()
    _ini = _inicio_janela_utc() if _janela_eleitoral() else ''
    for p in rows:
        p['ok_resta_s'] = None
        try:
            if (p.get('tipo') == 'cantada' and str(p.get('pago_em') or '').strip()
                    and (str(p.get('efi_txid') or '').strip() or str(p.get('asaas_payment_id') or '').strip())
                    and not (_ini and str(p.get('created_at') or '') < _ini)):
                passou = (agora - datetime.fromisoformat(str(p['pago_em']).strip()[:19])).total_seconds()
                if passou < CANTADA_VENCE_ATE_SEG:
                    p['ok_resta_s'] = max(0, int(CANTADA_OK_SEG - passou))
        except Exception:
            p['ok_resta_s'] = None
    return rows


def _brinde_proximo(b, excluir_id=None):
    """'22h40' quando um brinde pedido AGORA cai dentro da trava de 15 min (o último exibido + os que já esperam);
    '' quando ele sai no próximo intervalo. Só avisa, nunca bloqueia a venda (D8). excluir_id: o brinde da própria
    tela do PIX (reaberta depois de pago, ele já está 'pendente' e não espera por ele mesmo)."""
    conn = get_pubshow_db()
    try:
        ult = conn.execute(
            """SELECT MAX(exibido_at) FROM pubshow_pedidos WHERE business_id=? AND tipo='brinde' AND status='exibido'
                 AND created_at >= datetime('now','-1 day')
                 AND exibido_at >= datetime('now','-3 hours',?)""", (b['id'], f'-{BRINDE_INTERVALO_MIN} minutes')).fetchone()[0]
        espera = conn.execute(
            f"""SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND tipo='brinde'
                  AND status IN ('pendente','aguardando_ok') AND created_at >= {_JANELA_FILA} AND id <> ?""",
            (b['id'], int(excluir_id or 0))).fetchone()[0]
    except Exception:
        return ''
    finally:
        conn.close()
    agora = datetime.utcnow() - timedelta(hours=3)
    try:
        livre = max(agora, datetime.fromisoformat(str(ult)[:19]) + timedelta(minutes=BRINDE_INTERVALO_MIN)) if ult else agora
    except Exception:
        livre = agora
    # revisão CEL-3: com brinde já esperando a vez, o 1º dele só sai no fim da música que está tocando (~4 min, a conta
    # do /api/fila-info). É estimativa ("lá pelas"): errar pra mais é melhor que prometer cedo
    if espera:
        livre = max(livre, agora + timedelta(minutes=MUSICA_MIN_EST))
    sai = livre + timedelta(minutes=BRINDE_INTERVALO_MIN * espera)
    if sai - agora < timedelta(minutes=1):
        return ''
    return f'{sai.hour}h{sai.minute:02d}'


# ── 25/10/26 (trava do ⚡ furar; Diogo 24/10: "Sim, liga a trava") ──────────────────────────────────────────────────────
# Depois de 2 ⚡ furar TOCADOS seguidos neste bar (na janela da noite), a 1ª música da fila que não é furar vai na frente
# das furadas que esperam. Uma só; depois volta a regra de sempre (👑 vip → ⚡ furar → chegada). 👑 vip não muda. Sem
# música não-furar esperando, o furar toca normal (a trava nunca deixa a TV parada nem segura furar à toa). "Seguidas" =
# sem música não-furar tocando entre elas; a rotação (vídeo do acervo) não é pedido e não conta. Preço não muda.
TIPOS_MUSICA_PEDIDO = ('musica',) + TIPOS_MUSICA_FILA   # as músicas da fila da TV (🎲 surpresa incluída)
FURAR_SEGUIDOS_MAX = 2
_NOVO_CRIADO = '9999-12-31 23:59:59'   # o pedido "virtual" do /api/fila-info: o mais novo da fila
# 🎤 09/11/26 (V2b): o cantor pago (karaoke_pago=1) vai à frente das grátis, na ordem do pagamento (_karaoke_pos_pix
# grava created_at = hora do PIX). A trava conta ⚡ e cantor juntos ("2 pagos tocados seguidos → a 1ª grátis passa").
# A MESMA regra no SQL (todo ORDER BY da fila) e na conta pura (_ordem_fila_musica)
# 🎤 09/11/26 (V2b, D2; Diogo: "Depois do ⚡"): o cantor pago tem grupo PRÓPRIO, depois do ⚡ e antes das grátis:
# 👑 vip (1) → ⚡ furar (2) → 🎤 cantor pago (3) → grátis e o resto (4). Um ⚡ novo passa na frente dos cantores que
# esperam. Dentro de cada grupo a ordem não muda (created_at, id); ⚡ e cantor não se misturam mais, então os relógios
# diferentes (QR do ⚡ × PIX do cantor, o F2) deixam de importar. Fora do piloto não há linha karaoke_pago=1: o grupo 3
# fica vazio e a ordem é a de sempre (vip, flash, chegada)
# 🎂 30/11/26 (Garage, leva30): grupo 0 = a música escolhida no 🎂 que acabou de passar (musica_frente=1): ela é a
# PRÓXIMA, na frente de 🚀, ⚡ e da trava (antes ela nascia como um ⚡ comum com a vez de agora e outra tocava no lugar)
_SQL_GRUPO_FILA = ("CASE WHEN COALESCE(musica_frente,0)=1 THEN 0 WHEN tipo='vip' THEN 1 WHEN tipo='flash' THEN 2 "
                   "WHEN COALESCE(karaoke_pago,0)=1 THEN 3 ELSE 4 END")


def _kpago(r):
    """1 se a linha da fila é um cantor pago (karaoke_pago=1). Aceita sqlite3.Row e dict; sem a coluna (SELECT que não
    a traz, ou os dicts dos testes) = 0, a regra de antes."""
    try:
        if isinstance(r, dict):
            v = r.get('karaoke_pago')
        else:
            v = r['karaoke_pago'] if 'karaoke_pago' in r.keys() else 0
        return 1 if int(v or 0) else 0
    except (TypeError, ValueError, KeyError, IndexError, AttributeError):
        return 0


def _frente(r):
    """🎂 30/11/26: 1 se a linha é a música do 🎂 que acabou de passar (musica_frente=1). Aceita sqlite3.Row e dict;
    sem a coluna (SELECT que não a traz, ou os dicts dos testes) = 0."""
    try:
        v = r.get('musica_frente') if isinstance(r, dict) else (r['musica_frente'] if 'musica_frente' in r.keys() else 0)
        return 1 if int(v or 0) else 0
    except (TypeError, ValueError, KeyError, IndexError, AttributeError):
        return 0


def _grupo_fila(r):
    """O grupo da linha na fila da TV, a MESMA conta do _SQL_GRUPO_FILA: 0 🎂 a música do parabéns que acabou de
    passar, 1 👑 vip, 2 ⚡ furar, 3 🎤 cantor pago, 4 grátis (e o ⏩ antigo); None = não é música (fica fora da conta).
    🎤 09/11/26 (V2b, D2): o cantor sai do grupo do ⚡. 🎂 30/11/26: o grupo 0 (antes o 0 era "não é música")."""
    t = r['tipo']
    if t not in TIPOS_MUSICA_PEDIDO:
        return None
    if _frente(r):
        return 0
    if t == 'vip':
        return 1
    if t == 'flash':
        return 2
    return 3 if _kpago(r) else 4


# 📺 18/11/26 (chamadas na TV, pacote 1; cham/trocas_cham_srv.py): a NOITE do bar e as marcas da PRÓXIMA. A noite corta
# ao meio-dia de Brasília (15h UTC): o 17h–2h do Garage (Manaus) e todo bar que fecha antes das 11h, sem fuso por bar.
# Uma consulta por poll na faixa do índice (business_id, status, created_at); as contas em Python. O celular é o
# client_id do ip_cliente ('IP#cid'): sem '#' fica fora (o IP do Wi-Fi juntaria a mesa) e nunca vai pra TV.
def _noite_corte(agora=None):
    """(início da noite em UTC, no formato do created_at; a chave da noite 'AAAA-MM-DD')."""
    a = agora or datetime.utcnow()
    ini = a.replace(hour=15, minute=0, second=0, microsecond=0)
    if a < ini:
        ini -= timedelta(days=1)
    return ini.strftime('%Y-%m-%d %H:%M:%S'), ini.strftime('%Y-%m-%d')


def _noite_linhas(conn, bid, agora=None):
    """Os pedidos de música da noite do bar, por (created_at, id). O ⚡ só entra depois do PIX."""
    corte, chave = _noite_corte(agora)
    tipos = ('vip', 'flash', 'musica', 'musica_especifica', 'musica_externa', 'pular_espera')
    return chave, [dict(r) for r in conn.execute(
        f"""SELECT id, tipo, ip_cliente, nome_cliente, status, created_at, pago_em, exibido_at FROM pubshow_pedidos
             WHERE business_id=? AND status IN ('pendente','aguardando_ok','exibido','recusado') AND created_at >= ?
               AND tipo IN ({','.join('?' * len(tipos))}) ORDER BY created_at, id""", (bid, corte, *tipos))]


def _noite_cid(r):
    ip = r.get('ip_cliente') or ''
    return ip.split('#', 1)[1] if '#' in ip else ''


def _noite_quem(r):
    """Quem pediu: o celular + o 1º nome (celular emprestado com outro nome não vira "de novo"); '' sem um dos dois."""
    cid, n = _noite_cid(r), ((r.get('nome_cliente') or '').strip().split(' ') + [''])[0].lower()
    return cid + '|' + n if cid and n else ''


def _noite_vale(r):
    """Conta: pendente, aguardando_ok, exibido; o recusado só se começou a tocar (o ⏭️ do pago)."""
    return r['status'] != 'recusado' or bool(r['exibido_at'])


def _noite_tocou(r):
    """Quando começou a tocar, em UTC (o exibido_at é Brasília); '' se não começou."""
    try:
        return (datetime.strptime(r['exibido_at'][:19], '%Y-%m-%d %H:%M:%S')
                + timedelta(hours=3)).strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        return ''


def _noite_entrou(r):
    """Quando entrou na fila: o pago (👑 ⚡) na hora do PIX, o resto na hora do pedido."""
    return (r['pago_em'] or r['created_at']) if r['tipo'] in ('vip', 'flash') else r['created_at']


def _noite_resumo(chave, rows, agora=None):
    v = [r for r in rows if _noite_vale(r)]
    m30 = 0
    if v:
        try:
            m30 = int((agora or datetime.utcnow()) - datetime.strptime(v[0]['created_at'][:19], '%Y-%m-%d %H:%M:%S')
                      >= timedelta(minutes=30))
        except Exception:
            pass
    return {'k': chave, 'cel': len({_noite_cid(r) for r in v} - {''}),
            'toc': sum(1 for r in v if r['exibido_at']), 'm30': m30}


def _noite_marcas(rows, pid):
    """As marcas da PRÓXIMA (só números; o celular não sai daqui). {} se ela não está na noite."""
    v = [r for r in rows if _noite_vale(r)]
    eu = next((r for r in v if r['id'] == pid), None)
    if not eu:
        return {}
    cid, quem = _noite_cid(eu), _noite_quem(eu)
    ch = {'p1': int(v[0]['id'] == pid),
          'np': sum(1 for r in v if _noite_quem(r) == quem and (r['created_at'], r['id']) <= (eu['created_at'], pid))
          if quem else 0}
    if eu['tipo'] == 'flash':
        def pg(r):
            return (r['pago_em'] or r['created_at'], r['id'])
        fl = sorted((r for r in v if r['tipo'] == 'flash'), key=pg)
        t = pg(eu)[0]
        ch['f1'] = int(fl[0]['id'] == pid)
        ch['nf'] = sum(1 for r in fl if _noite_quem(r) == quem and pg(r) <= pg(eu)) if quem else 0
        # ninguém esperando no PIX: nenhuma outra tinha entrado antes e ainda não tinha começado a tocar
        try:   # 19/11 (revisão): o t vai 1 vez pro fuso do exibido_at (Brasília) e o resto compara texto, sem strptime por linha
            tb = (datetime.strptime(t[:19], '%Y-%m-%d %H:%M:%S') - timedelta(hours=3)).strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            tb = ''
        ch['fv'] = int(not any(r['id'] != pid and _noite_entrou(r) < t and not (r['exibido_at'] and r['exibido_at'][:19] <= tb)
                               for r in v))
        ant = max((r for r in v if r['exibido_at'] and r['id'] != pid), key=lambda r: (r['exibido_at'][:19], r['id']),
                  default=None)
        ch['disp'] = int(bool(cid and ant and ant['tipo'] == 'flash' and _noite_cid(ant) not in ('', cid)))
    elif eu['tipo'] == 'vip':
        # 🚀 23/11/26: sn = o nº deste super na noite do bar e ns = o nº desta pessoa, pela hora do PIX (a vez real)
        def pgs(r):
            return (r['pago_em'] or r['created_at'], r['id'])
        sp = [r for r in v if r['tipo'] == 'vip']
        ch['sn'] = sum(1 for r in sp if pgs(r) <= pgs(eu))
        ch['ns'] = sum(1 for r in sp if _noite_quem(r) == quem and pgs(r) <= pgs(eu)) if quem else 0
    return ch


def _ultimas_tocadas(conn, bid):
    """Os tipos das FURAR_SEGUIDOS_MAX últimas músicas de pedido que a TV deste bar começou a tocar ('exibido': a TV
    marca quando a música COMEÇA, então a que está tocando já conta), a mais recente primeiro. 27/10/26 (revisão da
    fila, D): o pago que a TV começou e o dono ⏭️ pulou vira 'recusado' (PIX a devolver) e continua contando: só o
    Pular grava 'recusado' com exibido_at preenchido (exibido_at só nasce no /api/pedido-exibido). Só a janela da noite
    (created_at >= _JANELA_FILA, a faixa do índice do bar: nunca o histórico todo). Erro → [] (= a ordem de sempre).
    🎤 09/11/26 (V2b): o cantor pago que tocou volta como 'pago' (conta na trava junto do ⚡); o ⚡ segue 'flash'."""
    try:
        ph = ','.join('?' * len(TIPOS_MUSICA_PEDIDO))
        # 🚀 23/11/26: o super ('vip') tocado volta como 'pago' (conta na trava; antes o 'vip' no histórico a apagava)
        return [('pago' if (r[1] and r[0] != 'flash') or r[0] == 'vip' else r[0]) for r in conn.execute(
            f"""SELECT tipo, COALESCE(karaoke_pago,0) FROM pubshow_pedidos
                 WHERE business_id=? AND status IN ('exibido','recusado') AND exibido_at IS NOT NULL
                   AND created_at >= {_JANELA_FILA} AND tipo IN ({ph})
                 ORDER BY exibido_at DESC, id DESC LIMIT {FURAR_SEGUIDOS_MAX}""", (bid, *TIPOS_MUSICA_PEDIDO)).fetchall()]
    except Exception as ex:
        log.warning('[PUBSHOW] trava do furar: histórico do bar %s não lido (vai a ordem de sempre): %s', bid, ex)
        return []


def _ordem_fila_musica(pendentes, ultimas=()):
    """A ORDEM REAL em que a TV toca as músicas pendentes (função pura, sem banco). pendentes: linhas com tipo,
    created_at e id (o que não é música fica de fora); ultimas: _ultimas_tocadas. Passo a passo, como a TV vai tocar:
    👑 vip primeiro; senão, se as 2 últimas tocadas (as de verdade + as já postas nesta conta) foram ⚡ furar e espera
    música que não é furar, vai a 1ª delas; senão ⚡ furar; senão a chegada. Dentro de cada grupo: created_at, id.
    🎤 09/11/26 (V2b): o cantor pago (karaoke_pago=1) conta na trava como pago ('pago' no hist).
    🎤 09/11/26 (V2b, D2): o cantor pago tem grupo próprio (_grupo_fila): 👑 → ⚡ → 🎤 cantor → grátis. A trava continua
    "2 pagos (⚡ ou cantor) tocados seguidos → a 1ª GRÁTIS passa"; sem grátis esperando, segue ⚡ e depois cantor.
    🎂 30/11/26 (Garage): a música do 🎂 que acabou de passar (grupo 0) vem ANTES de tudo, trava inclusive; ela conta na
    trava como o ⚡ que é ('flash')."""
    from collections import deque

    parab, vips, furar, cantores, outros = (deque(sorted((r for r in pendentes if _grupo_fila(r) == g),
                                                         key=lambda r: (r['created_at'] or '', r['id'])))
                                            for g in (0, 1, 2, 3, 4))
    hist = list(ultimas)[:FURAR_SEGUIDOS_MAX]
    out = []
    while parab or vips or furar or cantores or outros:
        trava = len(hist) == FURAR_SEGUIDOS_MAX and all(t in ('flash', 'pago') for t in hist)
        r = (parab or vips or (outros if trava and outros else None) or furar or cantores or outros).popleft()
        out.append(r)
        # 🚀 23/11/26: o super não espera a grátis (sai antes da trava), mas conta nela como pago
        hist = ([('pago' if (_kpago(r) and r['tipo'] != 'flash') or r['tipo'] == 'vip' else r['tipo'])]
                + hist)[:FURAR_SEGUIDOS_MAX]
    return out


def _fila_com_trava(conn, bid, rows):
    """Uma lista que JÁ veio na ordem de sempre (vip → furar → chegada; pode ter momentos no meio) com as músicas na
    ORDEM REAL da TV; o que não é música fica no mesmo lugar. Sem a trava ativa, nada muda. Erro → a lista como veio."""
    try:
        mus = [r for r in rows if r['tipo'] in TIPOS_MUSICA_PEDIDO]
        real = iter(_ordem_fila_musica(mus, _ultimas_tocadas(conn, bid) if mus else []))
        return [next(real) if r['tipo'] in TIPOS_MUSICA_PEDIDO else r for r in rows]
    except Exception as ex:
        log.warning('[PUBSHOW] trava do furar: fila do bar %s na ordem de sempre: %s', bid, ex)
        return rows


def _na_frente_de_um_novo(pendentes, ultimas, tipo):
    """Quantas músicas tocam antes de um pedido NOVO deste tipo ('flash' ou uma grátis) criado agora, na ordem real
    (com a trava: uma grátis nova pode passar na frente de furadas que esperam; um furar novo pode esperar 1 grátis).
    🎤 09/11/26 (V2b): tipo='karaoke' = um cantor pago novo (musica_externa com karaoke_pago=1).
    🎤 09/11/26 (V2b, D2): o cantor novo entra depois de todos os ⚡ e dos cantores que esperam; um ⚡ novo ('flash')
    passa na frente dos cantores. Os dois saem da mesma _ordem_fila_musica, então a promessa = a ordem real da TV."""
    novo = ({'id': 1 << 62, 'tipo': 'musica_externa', 'created_at': _NOVO_CRIADO, 'karaoke_pago': 1}
            if tipo == 'karaoke' else {'id': 1 << 62, 'tipo': tipo, 'created_at': _NOVO_CRIADO})
    return next(i for i, r in enumerate(_ordem_fila_musica(list(pendentes) + [novo], ultimas)) if r is novo)


def _fila_real_e_frente(conn, bid, pendentes, karaoke=False, vip=False):   # 🚀 23/11/26: vip=True soma a chave 'vip'
    """(as músicas pendentes na ORDEM REAL da TV, {'gratis': N, 'flash': N} = quantas tocam antes de um pedido novo de
    cada tipo). Erro → a ordem e a conta de sempre (a página nunca cai por causa da trava).
    🎤 09/11/26 (V2b): karaoke=True soma a chave 'karaoke' (um cantor pago novo). Sem ele o dicionário é o de sempre."""
    try:
        ult = _ultimas_tocadas(conn, bid) if pendentes else []
        frente = {'gratis': _na_frente_de_um_novo(pendentes, ult, 'musica_externa'),
                  'flash': _na_frente_de_um_novo(pendentes, ult, 'flash')}
        if karaoke:
            frente['karaoke'] = _na_frente_de_um_novo(pendentes, ult, 'karaoke')
        if vip:   # 🚀 23/11/26: um super novo (depois dos supers que já esperam, antes de todo ⚡)
            frente['vip'] = _na_frente_de_um_novo(pendentes, ult, 'vip')
        return _ordem_fila_musica(pendentes, ult), frente
    except Exception as ex:
        log.warning('[PUBSHOW] trava do furar: fila do bar %s na ordem de sempre: %s', bid, ex)
        # 🎤 09/11/26 (V2b, D2): sem a conta, o ⚡ novo fica atrás de 👑 e ⚡ (passa os cantores); o cantor novo, atrás
        # de 👑, ⚡ e cantores (grupos 1-3)
        frente = {'gratis': len(pendentes), 'flash': sum(1 for r in pendentes if r['tipo'] in ('vip', 'flash'))}
        if karaoke:
            frente['karaoke'] = sum(1 for r in pendentes if _grupo_fila(r) in (0, 1, 2, 3))
        if vip:
            frente['vip'] = sum(1 for r in pendentes if _grupo_fila(r) in (0, 1))   # 🎂 30/11: a do parabéns também
        return list(pendentes), frente


def _parab_x_por_vir(conn, bid):
    """🎂 01/12/26 (pente fino da leva30, C1): a música escolhida no 🎂 que JÁ saiu da espera (pago e pendente: a TV já diz
    "Depois desta música") ainda não está na fila. Ela nasce no exibido do 🎂, na frente de tudo (grupo 0). Pra conta do
    "entra em Nº" (/api/fila-info e a posição do /api/pedido-status) ela entra como 1 linha virtual ⚡ do grupo 0 por 🎂
    desses (a trava conta sozinha): o "toca logo depois desta música" do 🚀/⚡ fica verdadeiro. Nunca entra na ordem que a
    TV toca. Erro → [] (a conta de antes)."""
    try:
        rows = conn.execute(
            f"""SELECT id FROM pubshow_pedidos p WHERE business_id=? AND tipo='parabens' AND status='pendente'
                 AND created_at >= {_JANELA_FILA} AND musica_yt IS NOT NULL AND TRIM(musica_yt)<>''
                 AND {_sql_parab_segura()} AND NOT EXISTS (SELECT 1 FROM pubshow_pedidos f WHERE f.musica_pai=p.id)
               ORDER BY created_at, id LIMIT 10""", (bid,)).fetchall()
    except sqlite3.Error as ex:
        log.warning('[PUBSHOW] 🎂 a música do parabéns na conta da fila (bar %s): %s', bid, ex)
        return []
    return [{'id': -int(r['id']), 'tipo': 'flash', 'created_at': '', 'karaoke_pago': 0, 'musica_frente': 1} for r in rows]


def _musicas_pendentes(conn, bid):
    """As músicas pendentes do bar (id, tipo, created_at, karaoke_pago), já na ordem de sempre (teto 200: a conta da
    trava precisa ver as grátis que esperam atrás das pagas). 🎤 09/11/26 (V2b, D2): o cantor pago depois do ⚡ e
    antes das grátis (_SQL_GRUPO_FILA)."""
    ph = ','.join('?' * len(TIPOS_MUSICA_PEDIDO))
    return conn.execute(
        f"""SELECT id, tipo, created_at, COALESCE(karaoke_pago,0) AS karaoke_pago,
                  COALESCE(musica_frente,0) AS musica_frente FROM pubshow_pedidos
             WHERE business_id=? AND status='pendente' AND tipo IN ({ph})
             ORDER BY {_SQL_GRUPO_FILA}, created_at ASC, id ASC LIMIT 200""",
        (bid, *TIPOS_MUSICA_PEDIDO)).fetchall()


# ── Sinal da TV + tutorial do dono (15/10/26, B6) ──────────────────────────────
_TV_GRAVA_A_CADA_S = 60      # /api/status chega a cada ~3 s; o banco só é escrito 1x por minuto
_TV_SEM_SINAL_MIN = 5        # depois disso o painel mostra "sem sinal há X min"
_FMT_UTC = '%Y-%m-%d %H:%M:%S'


def _marcar_tv_vista(conn, b, som=None):
    """Grava o sinal REAL da TV (tv_visto_em, UTC) no máximo 1x por minuto. Nunca derruba a TV.
    som (16/10/26, V-S5-02): 1/0 que a TV manda (?som=); mudou → grava na hora; None = TV antiga, não mexe."""
    try:
        agora = datetime.utcnow()
        visto = b['tv_visto_em'] if 'tv_visto_em' in b.keys() else None
        if som == 1:
            _TV_COM_SOM[b['id']] = _time.time()   # 🙋 16/11/26 (L1): uma TV do bar tem som (_garcom_tv_fora)
        elif som == 0 and _time.time() - _TV_COM_SOM.get(b['id'], 0) <= GARCOM_TV_SOM_SEG:
            # 17/11/26: outra TV do bar avisou som há pouco (2 TVs, uma muda de propósito): o BAR não está mudo. Sem isto o
            # tv_som trocava a cada sinal: o selo "TV sem som" do painel piscava e o banco gravava a cada 2,5 s
            som = 1
        som_mudou = som is not None and 'tv_som' in b.keys() and b['tv_som'] != som
        if not som_mudou and visto and visto > (agora - timedelta(seconds=_TV_GRAVA_A_CADA_S)).strftime(_FMT_UTC):
            return
        if som is None:
            conn.execute('UPDATE pubshow_businesses SET tv_visto_em=? WHERE id=?', (agora.strftime(_FMT_UTC), b['id']))
        else:
            conn.execute('UPDATE pubshow_businesses SET tv_visto_em=?, tv_som=? WHERE id=?',
                         (agora.strftime(_FMT_UTC), som, b['id']))
        conn.commit()
    except Exception as ex:
        log.warning('[PUBSHOW] tv_visto_em não gravou (bar %s): %s', b['id'], ex)


def _tempo_txt(minutos):
    if minutos < 120:
        return f'{minutos} min'
    if minutos < 48 * 60:
        return f'{minutos // 60} h'
    return f'{minutos // 1440} dias'


def _tv_sinal(bd):
    """Selo do painel: {'estado': 'nunca'|'ligada'|'sem_som'|'sem_sinal', 'min', 'texto'} — o texto sai daqui
    (o HTML do painel e o polling usam o mesmo)."""
    visto = (bd.get('tv_visto_em') or '')[:19]
    minutos = None
    if visto:
        try:
            minutos = int((datetime.utcnow() - datetime.strptime(visto, _FMT_UTC)).total_seconds() // 60)
        except Exception:
            minutos = None
    if minutos is None:
        return {'estado': 'nunca', 'min': None, 'texto': '📺 A TV ainda não foi ligada'}
    if minutos < _TV_SEM_SINAL_MIN:
        # 16/10/26 (V-S5-02): TV muda não mostra pedido nenhum (a fila espera) → o gerente precisa saber
        if bd.get('tv_som') == 0:
            return {'estado': 'sem_som', 'min': max(0, minutos),
                    'texto': '⚠️ TV sem som: toque nela. Os pedidos das mesas esperam até o som voltar.'}
        return {'estado': 'ligada', 'min': max(0, minutos), 'texto': '📺 TV ligada'}
    return {'estado': 'sem_sinal', 'min': minutos,
            'texto': f'⚠️ A TV parou de responder há {_tempo_txt(minutos)}. Confira se ela está ligada e na internet.'}


def _tutorial_do_bar(conn, bd, total_pedidos):
    """Checklist do topo da aba Hoje. Passos marcam por SINAL (nunca por clique): TV que respondeu,
    QR aberto/impresso, 1º pedido. O 4º (conta pra receber) só existe pros bares da Efí.
    Completo → grava tutorial_ok_em e some de vez. Devolve None quando não deve aparecer."""
    # VCa-03 (16/10/26): a mesma regra POR BAR do resto da integração (o code no PUBSHOW_EFI_BARES).
    # Ligar a Efí pro bar demo não pode dar o passo 4 pro Garage, que segue no Asaas.
    # 17/10/26 (caminho único): o bar da PONTE também vê o passo 4 — é por ele que vira split.
    gateway_efi = _efi_lista(bd)
    if bd.get('tutorial_ok_em') and not gateway_efi:
        return None
    conta = False
    if gateway_efi:
        try:
            pubshow_pay.init_tables(conn)
            # 17/10/26 (caminho único): o passo 4 só fica pronto com a conta ACEITA pela Efí — salva sem a Efí
            # responder, o bar segue na ponte e o formulário fica aberto pra salvar de novo (a Efí confere de novo)
            conta = bool(pubshow_pay.conta_aceita(conn, bd['id']))
        except Exception as ex:
            log.warning('[PUBSHOW] tutorial: conta Efí do bar %s não lida: %s', bd['id'], ex)
    if bd.get('tutorial_ok_em'):
        # 16/10/26 (V3-07): com o Efí ligado, quem já tinha concluído (ou veio do backfill, ex.: Garage)
        # mas ainda não disse onde o dinheiro cai vê só o passo 4 pendente
        if conta:
            return None
        return {'tv': True, 'qr': True, 'pedido': True, 'conta': False, 'feitos': 3, 'total': 4}
    passos = {'tv': bool(bd.get('tv_visto_em')), 'qr': bool(bd.get('qr_aberto_em')),
              'pedido': (total_pedidos or 0) > 0}
    if gateway_efi:
        passos['conta'] = conta
    if all(passos.values()):
        try:
            conn.execute('UPDATE pubshow_businesses SET tutorial_ok_em=? WHERE id=? AND tutorial_ok_em IS NULL',
                         (datetime.utcnow().strftime(_FMT_UTC), bd['id']))
            conn.commit()
        except Exception as ex:
            log.warning('[PUBSHOW] tutorial_ok_em não gravou (bar %s): %s', bd['id'], ex)
        return None
    passos['feitos'] = sum(1 for k, v in passos.items() if v is True)
    passos['total'] = 4 if 'conta' in passos else 3
    return passos


def _jukebox_ativo_tv(b):
    """🎵 07/12/26 (leva32 E, A2): o 'jukebox_ativo' do /api/status (a TV só convida "Escolhe a próxima" com o jukebox
    aberto de verdade). O status é o coração da TV: um erro na conta do horário/plano não pode derrubar ele. Em erro, vale
    o interruptor do painel (como era antes da leva32)."""
    try:
        return bool(b['jukebox_ativo']) and _jukebox_aberto(b)[0]
    except Exception:
        log.warning('[PUBSHOW] api_status: _jukebox_aberto falhou (bar %s); vale o interruptor', b['id'], exc_info=True)
        return bool(b['jukebox_ativo'])


@pubshow_bp.route('/api/status/<code>')
def api_status(code):
    conn = get_pubshow_db()
    b = conn.execute('SELECT * FROM pubshow_businesses WHERE code=?', (code,)).fetchone()
    if not b:
        conn.close()
        return jsonify({'error': 'not_found'}), 404
    if request.args.get('teste') != '1':   # 16/10/26 (V3-02): TV aberta no celular pelo "Testar" não é TV ligada
        _som = request.args.get('som')
        _marcar_tv_vista(conn, b, som=int(_som) if _som in ('0', '1') else None)

    if _janela_eleitoral():
        # 18/10/26 (trava eleitoral, M1): recado que entrou na fila ANTES da janela e ainda não passou na TV vai pro OK
        _ini, _mus = _inicio_janela_utc(), ('musica', 'musica_especifica', 'musica_externa', 'flash', 'vip', 'pular_espera')
        _q = (" FROM pubshow_pedidos WHERE business_id=? AND status='pendente' AND created_at < ? "
              "AND tipo NOT IN (?,?,?,?,?,?)")
        if conn.execute('SELECT 1' + _q + ' LIMIT 1', (b['id'], _ini, *_mus)).fetchone():
            conn.execute("UPDATE pubshow_pedidos SET status='aguardando_ok' WHERE id IN (SELECT id" + _q + ')',
                         (b['id'], _ini, *_mus))
            conn.commit()

    # 🎵 29/11/26: o momento pago com música escolhida ganha o ⚡ dela (antes de montar a fila)
    _momento_musicas_soltar(conn, b['id'])
    # Pedido especial (parabéns, dedicatória etc.). Só conta pedidos confirmados (pendente), nunca aguardando_pix.
    # 24/10/26 (momentos no telão): a TV não abre mais por cima do clipe; guarda, anuncia na coluna e mostra no
    # intervalo. Trava do brinde: 1 a cada BRINDE_INTERVALO_MIN — com um brinde exibido há menos que isso, vem o próximo
    # momento que não é brinde (o brinde espera a vez dele, ninguém perde nada)
    pedido_especial = conn.execute(
        '''SELECT * FROM pubshow_pedidos
           WHERE business_id=? AND status="pendente"
           AND tipo IN ("parabens","dedicatoria","brinde","chegada","casamento","gorjeta","donate_bar","cantada",
                       "salve")
           AND NOT (tipo="brinde" AND EXISTS (SELECT 1 FROM pubshow_pedidos x WHERE x.business_id=? AND x.tipo="brinde"
                    AND x.status="exibido" AND x.created_at >= datetime('now','-1 day')
                    AND x.exibido_at >= datetime('now','-3 hours',?)))
           AND ''' + _sql_parab_segura() + ' AND ' + _SQL_MOMENTO_ESPERA_MUSICA + '''
           ORDER BY (tipo<>'parabens'), created_at ASC LIMIT 1''',
        (b['id'], b['id'], f'-{BRINDE_INTERVALO_MIN} minutes')
    ).fetchone()
    # ↑ 🎂 29/11/26: o parabéns com tema espera as músicas de antes (_sql_parab_segura); 🎵 o 💌 🍻 😏 📣 com música espera
    # a música dele virar a próxima (abaixo, depois da fila)
    # ↑ 15/11/26 (Diogo: "quanto mais paga ... melhor e prioridades"): com mais de um momento pago esperando, o 🎂
    # parabéns sai primeiro; os outros seguem a ordem de sempre (created_at)
    # 🎂 24/10/26 (momentos no telão, D7): o pino "Aniversariante na casa" — o 1º nome dos parabéns EXIBIDOS neste bar
    # nas últimas ANIVERSARIO_PINO_H horas (até 3, na ordem em que passaram). TV antiga ignora o campo.
    aniversariantes = _aniversariantes_do_bar(conn, b['id'])
    # 🙋 15/11/26 (Diogo): o Ei, garçom! não espera a música acabar. Vem à parte, o mais antigo pago, e só dos últimos
    # GARCOM_TV_MAX_SEG (16/11/26, L1: era 30 min). Antes, o pago há mais de GARCOM_VENCE_SEG vence (o bar devolve)
    _garcom_vencer(conn, b['id'])
    pedido_garcom = conn.execute(
        '''SELECT * FROM pubshow_pedidos WHERE business_id=? AND status="pendente" AND tipo="garcom"
           AND datetime(COALESCE(pago_em, created_at)) >= datetime('now', ?) ORDER BY id ASC LIMIT 1''',
        (b['id'], f'-{GARCOM_TV_MAX_SEG} seconds')).fetchone()

    if _K.pix_bares() and _K.ligado(b):
        # 🎤 03/11/26 (V2a): pago de ontem não toca na abertura de hoje (freio de 60 s por bar). Antes de montar a fila
        try:
            _karaoke_varrer_bar(conn, b['id'])
        except Exception as ex:
            log.warning('[PUBSHOW] karaokê: varredor do status do bar %s falhou: %s', b['id'], ex)

    # Pedido de música — espera o vídeo atual acabar
    # VIP → toca na frente de tudo; flash → prioridade; restantes → ordem de chegada
    # 22/10/26 (fila no canto da TV, spec do juiz): a MESMA consulta, LIMIT 1 → 30; o 1º é o pedido_musica de sempre e o
    # resto vira a fila da TV (zero consulta e zero requisição nova: o servidor roda com 1 worker)
    _fila_rows = conn.execute(   # 🎤 09/11/26 (V2b, D2): ⚡ → cantor pago → grátis (_SQL_GRUPO_FILA)
        f'''SELECT * FROM pubshow_pedidos
           WHERE business_id=? AND status="pendente"
           AND tipo IN ("vip","flash","musica","musica_especifica","musica_externa","pular_espera")
           ORDER BY
             {_SQL_GRUPO_FILA},
             created_at ASC, id ASC
           LIMIT 200''',   # 25/10/26 (trava do furar): 30 → 200, a conta vê as grátis que esperam atrás das pagas
        (b['id'],)
    ).fetchall()
    # 25/10/26 (trava do ⚡ furar): a ORDEM REAL (2 furar tocados seguidos → 1 da fila), a mesma do celular e do painel: a
    # TV toca o 1º e desenha a coluna nesta ordem. _frente = quantas tocam antes de um pedido novo (o "⏳ Grátis" e o
    # "⚡ Furar" da coluna); a fila da TV segue com teto 30
    _fila_rows, _frente = _fila_real_e_frente(conn, b['id'], _fila_rows)
    _fila_rows = _fila_rows[:30]
    pedido_musica = _fila_rows[0] if _fila_rows else None
    _rec = None
    try:
        if pedido_musica is not None and pedido_musica['musica_pai']:
            # 🎵 29/11/26: a próxima música é a de um momento: o momento dele sai neste intervalo (antes de qualquer outro
            # que esperava: ele já está na vez) e a música toca com o recado na tarja
            _pai = conn.execute("SELECT * FROM pubshow_pedidos WHERE id=? AND business_id=? AND status='pendente' "
                                "AND " + _sql_nao_sozinho(),   # 🍻 revisão 29/11 (C4): o brinde segue a trava dele
                                (pedido_musica['musica_pai'], b['id'])).fetchone()
            # 🎂 30/11/26 (Garage): o parabéns que chegou na vez sai neste intervalo (depois das 2 músicas, sem esperar);
            # a música dele nasce na frente (grupo 0) e o 💌 sai no intervalo seguinte, logo antes da música dele
            if _pai is not None and not (pedido_especial is not None and pedido_especial['tipo'] == 'parabens'):
                pedido_especial = _pai
            _rec = _rec_do_momento(conn, pedido_musica['musica_pai'])
    except (IndexError, sqlite3.Error) as ex:
        log.warning('[PUBSHOW] 🎵 música do momento (bar %s): %s', b['id'], ex)

    # Contagem da fila: só pedidos confirmados (exclui aguardando_pix)
    total_fila = conn.execute(
        'SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status="pendente"',
        (b['id'],)
    ).fetchone()[0]

    # Pedidos aguardando PIX: para mostrar badge no painel do bar
    aguardando_pix = conn.execute(   # conferência final 28/10/26 (D2): sem o Donate para o sistema
        'SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status="aguardando_pix" AND tipo<>"donate_sistema"',
        (b['id'],)
    ).fetchone()[0]

    # Promoção Relâmpago — verifica se ainda está dentro do prazo
    promo = None
    if b['promo_msg'] and b['promo_expira']:
        if b['promo_expira'] > datetime.now().strftime('%Y-%m-%dT%H:%M:%S'):
            # segundos_restantes (15/10/26): a conta é feita aqui, no relógio do servidor que gravou o
            # promo_expira (sem fuso). A TV lia o texto como hora local e mostrava 3 h a mais.
            try:
                _rest = int((datetime.fromisoformat(b['promo_expira'][:19]) - datetime.now()).total_seconds())
            except Exception:
                _rest = 0
            promo = {
                'msg':    b['promo_msg'],
                'emoji':  b['promo_emoji'] or '🍺',
                'expira': b['promo_expira'],
                'segundos_restantes': max(0, _rest),
            }
        else:
            # Limpeza automática quando expirou
            conn.execute('UPDATE pubshow_businesses SET promo_msg=NULL, promo_expira=NULL WHERE id=?', (b['id'],))
            conn.commit()

    result = {
        'canal_atual':    b['canal_atual'],
        # 🎵 07/12/26 (leva32 C): fora do horário (ou sem plano) o celular não deixa pedir; a TV não convida ("Escolhe a
        # próxima") nesse tempo. Só o tv_pedidos.js lê este campo. Erro na conta = vale o interruptor (_jukebox_ativo_tv)
        'jukebox_ativo':  _jukebox_ativo_tv(b),
        'pedido':         _pedido_para_tv(pedido_especial),
        'pedido_musica':  _pedido_para_tv(pedido_musica),
        'garcom':         _pedido_para_tv(pedido_garcom),   # 🙋 15/11/26
        'total_fila':     total_fila,
        'aguardando_pix': aguardando_pix,
        'promo':          promo,
        'skip_seq':       b['skip_seq'] or 0,
        # ⏸️ 25/10/26: música pausada pelo dono (a TV antiga ignora). Não é o 'pausado' da Efí (esse tira a TV do ar)
        'musica_pausada': _pausa_resta_s(b) > 0,
        'pausa_resta_s':  _pausa_resta_s(b),
        'tv_volume':      b['tv_volume'] if b['tv_volume'] is not None else 100,
        'videos_version': _videos_version_tv(b),   # 🚫 13/12/26 (leva36, 1b): + a lista deste bar
        'tv_version':     _tv_version(b),
        'qr_preco':       _qr_preco_tv(b),   # V-S5-06: preço do QR da TV ao vivo (happy hour)
        # 🎶 22/10/26 (fila no canto da TV, pedido do Garage): as 10 próximas SEM nome de cliente, quantas músicas (teto 30),
        # quantas pagas (vip/flash: vão na frente) e o preço do furar (o mesmo do celular). TV antiga ignora.
        'fila':           [{'id': r['id'], 'tipo': r['tipo'], 't': (r['titulo_pedido'] or '')[:80],
                            'yt': 1 if r['youtube_id'] else 0} for r in _fila_rows[:10]],   # até 10 (a TV mostra 8 + "+N")
        'fila_n':         len(_fila_rows),
        # 🎤 09/11/26 (V2b, D2): fila_pagos volta a ser só 👑 e ⚡ (igual ao ar): é a conta do "⚡ Furar" da TV, e o ⚡
        # novo agora passa na frente dos cantores. A trava (cantor = pago) mora no _ordem_fila_musica, não aqui
        'fila_pagos':     sum(1 for r in _fila_rows if r['tipo'] in ('vip', 'flash')),
        'fila_frente':    _frente,   # 25/10/26 (trava do furar): {'gratis': N, 'flash': N} na frente de um pedido novo
        'furar_preco':    _furar_preco_tv(b),
        'aniversariantes': aniversariantes,   # 🎂 24/10/26 (momentos no telão): o pino da coluna
        'precos_canto':   _precos_canto_tv(b),   # 24/10/26 (momentos no telão, visual): o preço no canto das cenas
    }
    try:
        # 🍻 revisão 29/11 (C4): o brinde não espera a música; o "🎵 Já vem: …" do cartão só quando ela é mesmo a próxima
        if (result['pedido'] and result['pedido'].get('tipo') == 'brinde' and 'mt' in result['pedido']
                and not (pedido_musica is not None and pedido_musica['musica_pai'] == pedido_especial['id'])):
            result['pedido'].pop('mt', None)
    except (IndexError, KeyError, sqlite3.Error):
        pass
    if _rec and result['pedido_musica']:
        # 🎂 30/11/26 (revisão B1): + o id do momento: no fim do 🎂, a TV mostra o cartão dele antes da música (tv_pedidos.js)
        _rec['id'] = int(pedido_musica['musica_pai'])
        result['pedido_musica']['rec'] = _rec   # 🎵 29/11/26: "💌 DIOGO dedica pra THAIS" + o texto, na tarja da música dele
    try:
        # 🎂 29/11/26: o parabéns com tema que ainda espera as músicas de antes (as chamadas da tarja; a TV conta as músicas)
        # 🎂 30/11/26 (leva30): só o 🎂 que ainda ESPERA (o mesmo que o /api/tv-musica conta: NOT _sql_parab_segura)
        _pv = conn.execute("SELECT id, nome_cliente, parab_tema, COALESCE(parab_musicas,0) AS n FROM pubshow_pedidos "
                           "WHERE business_id=? AND status='pendente' AND tipo='parabens' AND TRIM(COALESCE(parab_tema,''))<>'' "
                           "AND created_at >= datetime('now','-1 day') AND id<>? AND NOT " + _sql_parab_segura() +
                           " ORDER BY created_at, id LIMIT 1",
                           (b['id'], int(pedido_especial['id']) if pedido_especial is not None else 0)).fetchone()
        # ↑ revisão 29/11 (C3): o 🎂 que está na vez não é chamada; a tarja já chama o próximo que espera
        if _pv is not None and _parab_tema_ok(_pv['parab_tema']):
            # 🎂 30/11/26 (leva30): faltam = quantas músicas ainda tocam antes do 🎂, CONTANDO a que está tocando (2 =
            # "Daqui a duas músicas"); c = quantas já contaram (0 = a que toca ainda não conta: a TV decide se ela é a 1ª)
            result['parabens_vem'] = {'id': _pv['id'], 'n': _nome_tv(_pv['nome_cliente']),   # 30/11: o nome todo (20 letras)
                                      'tema': _pv['parab_tema'], 'c': int(_pv['n']),
                                      'faltam': max(1, int(_PT.MUSICAS_ANTES) + 1 - int(_pv['n']))}
    except sqlite3.Error as ex:
        log.warning('[PUBSHOW] 🎂 parabéns que vem (bar %s): %s', b['id'], ex)
    if _plateia_ligada(b):
        try:
            # 🎉 01/12/26 (leva30, etapa 2): a plateia do 🎂 (do 1º aviso até 2 min depois da cena): quantos mandaram
            # parabéns e a mesa do último. 1 SELECT a mais; sem 🎂 na janela a chave nem existe (o JSON fica igual)
            _pl = _plateia_parab(conn, b['id'])
            if _pl:
                result['plateia'] = {'id': _pl['id'], 'n': _pl['n'], 'q': _pl['q'], 'm': _pl['m']}
        except sqlite3.Error as ex:
            log.warning('[PUBSHOW] 🎉 plateia do parabéns (bar %s): %s', b['id'], ex)
    try:
        # 🎁 01/12/26 (leva30, etapa 2): o 🎂 que vai pra cena leva cv=1 quando a 💌 dedicatória está à venda (e a música
        # não está em pausa): no fim da cena a TV convida ~20 s ("Quer mandar uma música pra NOME?"). Sem conta nova
        if (result['pedido'] and result['pedido'].get('tipo') == 'parabens'
                and 'dedicatoria' in _tipos_disponiveis(b) and _pausa_resta_s(b) <= 0):
            result['pedido']['cv'] = 1
    except Exception as ex:
        log.warning('[PUBSHOW] 🎁 convite do parabéns (bar %s): %s', b['id'], ex)
    # 📺 18/11/26 (chamadas, pacote 1): a noite do bar e as marcas da PRÓXIMA (só números: o celular não sai daqui)
    try:
        _nk, _nl = _noite_linhas(conn, b['id'])
        result['noite'] = _noite_resumo(_nk, _nl)
        if result['pedido_musica']:
            result['pedido_musica']['ch'] = _noite_marcas(_nl, pedido_musica['id'])
    except Exception as ex:
        log.warning('[PUBSHOW] chamadas: bar %s sem a noite: %s', b['id'], ex)
    if _K.ligado(b):
        # 🎤 29/10/26 (modo karaokê): agora no palco, a fila por NOME e o Rei da noite (cache de 5 s). Sem o modo a chave
        # nem existe (o JSON do Garage fica igual). Nome escondido pelo dono vira "Convidado" também no pedido_musica
        # 09/11/26 (V2b): saiu o qr_preco='' do V2a. Com o modo ligado o cardápio segue inteiro e o QR da TV volta a falar
        # do ⚡ (o mesmo texto do bar sem o modo). A decisão de palco é POR PEDIDO: 'k': 1 só na linha karaoke=1
        try:
            if request.args.get('teste') != '1' and 'kp' in request.args:
                # a TV diz qual pedido está tocando (0 = a rotação): o ⏭️ Pular marca só quem está cantando de verdade
                try:
                    _KARAOKE_TV[b['id']] = (_time.time(), max(0, int(request.args.get('kp') or 0)))
                except ValueError:
                    pass
            result['karaoke'] = _karaoke_bloco(conn, b)
            _vot = _dia_da_votacao()
            if pedido_musica is not None and result.get('pedido_musica') and pedido_musica['karaoke']:
                # 🎤 09/11/26 (V2b): o pedido é de cantor: a TV vira palco na vez dele (k) e escreve o nome (n)
                if pedido_musica['karaoke_nome_oculto']:
                    result['pedido_musica']['nome_cliente'] = _K.CONVIDADO
                result['pedido_musica'].update(k=1, n=_K.nome_exibido(dict(pedido_musica), _vot))
                if (_mesa := _K.mesa_txt(pedido_musica)):
                    # 🎤 18/11/26: "· mesa 7" / "· balcão" no aviso do cantor e na PRÓXIMA. Só aqui: o
                    # _karaoke_bloco vai pros celulares (a mesa não vaza); 'Convidado' (nome escondido) segue com a mesa
                    result['pedido_musica']['mesa'] = _mesa
            # 09/11/26 (V2b): na fila misturada só a linha de cantor (karaoke=1) leva 'k' e o NOME (a TV escreve
            # "🎤 Nome"); ⚡ e grátis seguem com o título, como no bar sem o modo. Mesmas linhas, mesma ordem; no dia da
            # votação o nome vai vazio e a TV escreve "alguém" (a regra que já existe)
            for _it, _r in zip(result['fila'], _fila_rows[:10]):
                if _r['karaoke']:
                    _it.update(k=1, n=_K.nome_exibido(dict(_r), _vot))
        except Exception as ex:
            log.warning('[PUBSHOW] karaokê: bloco do status do bar %s falhou: %s', b['id'], ex)
            result['karaoke'] = {'ligado': True, 'palco': None, 'fila': [], 'fila_n': 0, 'espera_min': 0,
                                 'rei': None, 'gratis': not _K.pix_permitido(b)}   # 🎤 V2a: na dúvida a TV não diz "grátis"
    conn.close()
    if _efi_para(b):
        # Lote D A3 (16/10/26): só no modo Efí (no Asaas o JSON fica igual). A TV aberta recarrega pela tv_version
        # (que muda quando pausa) e a tela de pausa volta sozinha quando 'pausado' vira false
        _pz = _efi_pausa(b)
        result['pausado'] = bool(_pz and _pz['pausado'])
        if result['pausado']:
            result['tv_version'] = result['tv_version'] + ':pausa'
    return jsonify(result)


@pubshow_bp.route('/api/pedido-status/<token>/<int:pedido_id>')
def api_pedido_status(token, pedido_id):
    """Polling do cliente: retorna status + posição na fila + tempo estimado."""
    conn = get_pubshow_db()
    _sql_ps = '''SELECT p.status, p.business_id, p.created_at, p.efi_txid, p.tipo, p.ip_cliente,
                  ((TRIM(COALESCE(p.pago_em,''))<>'' OR p.estornado_em IS NOT NULL)
                   AND (TRIM(COALESCE(p.asaas_payment_id,''))<>'' OR TRIM(COALESCE(p.efi_txid,''))<>'')
                   AND p.repasse_manual_id IS NULL
                   -- 27/10/26 (revisão da fila, A): a prova do _SQL_PIX_PROVA (o banco disse não pago/devolvido: não promete)
                   AND (p.pix_conferido IS NULL OR p.pix_conferido IN ('HISTORICO','ADMIN','RECEIVED','CONFIRMED','EFI:CONCLUIDA')
                        OR p.pix_conferido LIKE 'ERRO%')) AS pix_volta,
                  COALESCE(p.valor_cobrado, p.valor, 0) AS valor_cli,
                  {kara} p.exibido_at, p.youtube_id, p.nome_cliente, p.titulo_pedido,
                  (p.created_at >= datetime('now','-20 minutes')) AS efi_recente FROM pubshow_pedidos p
           JOIN pubshow_businesses b ON p.business_id = b.id
           WHERE p.id=? AND (b.jukebox_token=? OR b.code=?)'''
    try:
        # 🎤 03/11/26 (V2a): só com a env PIX a linha traz as marcas da cobrança (vazia = a consulta de sempre)
        row = conn.execute(_sql_ps.format(kara='p.karaoke, p.karaoke_pulado, p.karaoke_sem_rank,' + (
            ' p.karaoke_pago, p.karaoke_faltas, p.pago_em, p.valor_cobrado, p.repasse_manual_id, p.via_gateway,'
            if _K.pix_bares() else '')), (pedido_id, token, token)).fetchone()
    except sqlite3.OperationalError:   # 🎤 banco sem as colunas do karaokê (migração falhou): a consulta de sempre
        row = conn.execute(_sql_ps.format(kara='0 AS karaoke, 0 AS karaoke_pulado, 0 AS karaoke_sem_rank,'),
                           (pedido_id, token, token)).fetchone()
    _c = (request.args.get('c') or '').strip()
    if row and row['tipo'] == 'donate_sistema' and not (
            re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _c) and (row['ip_cliente'] or '').endswith('#' + _c)):
        row = None   # conserto 27/10/26 (D6): o dono não descobre pelo id que o donate existiu
    if not row:
        conn.close()
        return jsonify({'error': 'not_found'}), 404

    status = row['status']
    _garcom_venceu = False
    if row['tipo'] in ('garcom', 'cantada'):
        # 🙋 16/11/26 (L1): o celular de quem pagou pergunta a cada 5 s: o 🙋 vence aqui mesmo com a TV desligada.
        # 😏 16/11/26 (L2): a cantada paga esperando o OK também
        if status in ('pendente', 'aguardando_ok'):
            _garcom_vencer(conn, row['business_id'])
        _gv = conn.execute('SELECT status, COALESCE(karaoke_pulado,0) AS kp FROM pubshow_pedidos WHERE id=?',
                           (pedido_id,)).fetchone()
        status, _garcom_venceu = _gv['status'], (_gv['status'] == 'recusado' and int(_gv['kp']) == _K.PULADO_FALHOU)
    # Efí (sem webhook no Railway): a própria tela do cliente pergunta se o PIX caiu
    # — no máx. 1x a cada 5 s por pedido, só nos primeiros 20 min (a cobrança expira em 15),
    # esperando no máx. 0,5 s: com 1 worker a TV/painel não podem ficar lentos; se a Efí
    # demorar, a thread confirma sozinha e o próximo polling já vê.
    if status == 'aguardando_pix' and row['efi_txid'] and row['efi_recente']:
        if _efi_conferir_pedido(pedido_id, row['efi_txid'], espera_seg=0.5):
            status = conn.execute('SELECT status FROM pubshow_pedidos WHERE id=?', (pedido_id,)).fetchone()['status']
    posicao = None
    tempo_min = None
    dev_aprov = ''   # crítico leigo A5 (17/10/26): 'pendente' (com o suporte) | 'negada…' — só no split
    pix_efi = None   # Lote C (16/10/26): status da cobrança Efí deste pedido (só com PUBSHOW_GATEWAY=efi)
    pix_graca = False   # VCb-05: venceu agora há pouco, um PIX feito no prazo ainda confirma
    if _efi_ligado():
        try:
            pix_efi, pix_graca = _efi_pix_da_tela(conn, pedido_id, status)
            if pix_efi is not None:
                status = conn.execute('SELECT status FROM pubshow_pedidos WHERE id=?', (pedido_id,)).fetchone()['status']
        except Exception as ex:
            log.warning('[PUBSHOW] Efí: confirmação na tela do pedido #%s falhou: %s', pedido_id, ex)
    if _garcom_venceu and pix_efi in ('devolvendo', 'devolvida'):
        _garcom_venceu = False   # 🙋 16/11/26 (L1): a Efí devolveu esse PIX: vale o "Teu PIX já foi devolvido"
    if _garcom_venceu and ('#' not in (row['ip_cliente'] or '') or (row['ip_cliente'] or '').endswith('#' + _c)):
        # 🙋 16/11/26 (L1): a prova de que o celular de QUEM PAGOU (o c= dele) leu "fala no balcão" (sem ela o dono não
        # marca a devolução). Grava 1 vez
        try:
            if conn.execute("UPDATE pubshow_pedidos SET garcom_aviso_em=datetime('now') WHERE id=? "
                            "AND garcom_aviso_em IS NULL", (pedido_id,)).rowcount:
                conn.commit()
        except Exception as ex:
            log.warning('[PUBSHOW] 🙋 #%s: o aviso do balcão não gravou: %s', pedido_id, ex)

    if status == 'pendente' and row['tipo'] in TIPOS_MUSICA_FILA + ('musica',):
        # crítico leigo A2 (17/10/26) + busca 2.0 (16/10/26): música = a MESMA ordem da TV (/api/status): vip, furar a
        # fila, depois chegada (empate no mesmo segundo: quem entrou primeiro, pelo id). Os recados (parabéns etc.)
        # aparecem por cima da TV e não ocupam vez de música. O /api/fila-info promete "entra em Nº" com esta conta.
        # 25/10/26 (trava do ⚡ furar): a posição na ORDEM REAL da TV (2 furar tocados seguidos → 1 da fila), a mesma do
        # /api/status. Erro (ou fora das 200 pendentes) → a conta de sempre, abaixo
        try:
            if row['karaoke']:   # 🎤 a mesma ordem, com cache de 3 s por bar (30 celulares perguntam a cada 5 s)
                posicao = next((i + 1 for i, r in enumerate(_karaoke_ordem(conn, row['business_id']))
                                if r['id'] == pedido_id), None)
            else:
                posicao = next((i + 1 for i, r in enumerate(_ordem_fila_musica(   # 🎂 01/12/26 (C1): + _parab_x_por_vir
                    list(_musicas_pendentes(conn, row['business_id'])) + _parab_x_por_vir(conn, row['business_id']),
                    _ultimas_tocadas(conn, row['business_id']))) if r['id'] == pedido_id), None)
        except Exception as ex:
            log.warning('[PUBSHOW] trava do furar: posição do pedido #%s na conta de sempre: %s', pedido_id, ex)
            posicao = None
        if posicao is None:
            # 🎤 09/11/26 (V2b, D2): o grupo da linha pela mesma conta do _SQL_GRUPO_FILA (⚡ 2, cantor pago 3, grátis 4)
            _pr = _grupo_fila(row)
            _pr = 4 if _pr is None else _pr   # 🎂 30/11/26: o grupo 0 agora existe (a música do parabéns)
            posicao = conn.execute(
                f"""SELECT COUNT(*) FROM pubshow_pedidos
                   WHERE business_id=? AND status='pendente' AND id != ?
                     AND tipo IN ('vip','flash','musica','musica_especifica','musica_externa','pular_espera')
                     AND ({_SQL_GRUPO_FILA} < ?
                          OR ({_SQL_GRUPO_FILA} = ?
                              AND (created_at < ? OR (created_at = ? AND id < ?))))""",
                (row['business_id'], pedido_id, _pr, _pr, row['created_at'], row['created_at'], pedido_id)
            ).fetchone()[0] + 1  # posição 1-indexed
    elif status == 'pendente':
        # Conta pedidos confirmados ANTES deste na fila (pela data de criação)
        posicao = conn.execute(
            """SELECT COUNT(*) FROM pubshow_pedidos
               WHERE business_id=? AND status='pendente'
               AND created_at <= (SELECT created_at FROM pubshow_pedidos WHERE id=?)
               AND id != ?""",
            (row['business_id'], pedido_id, pedido_id)
        ).fetchone()[0] + 1  # posição 1-indexed
    if status == 'pendente':

        # Tempo estimado: 4 min por posição + 2 min de overhead do vídeo atual
        # Clips do YouTube duram em média 3-5 min, usando 4 como base
        if posicao == 1:
            tempo_min = None  # 1º = toca quando o atual acabar, sem estimativa fixa
        else:
            tempo_min = (posicao - 1) * 4 + 2  # músicas antes + metade do atual

    _kara_resp = None
    if row['karaoke']:
        # 🎤 29/10/26: tela 4 do celular. pulado = o dono apertou ⏭️ Pular na vez dele (falhou = a TV não conseguiu
        # tocar o vídeo); acabou = outra música começou depois da dele, ou passou a duração (+30 s) / 6 min. Na espera
        # vem junto o bloco do palco ('k': 1 GET por vez no celular). Só no pedido de karaokê (os outros não mudam)
        try:
            _kara_resp = _karaoke_pedido_resp(conn, row, pedido_id, status)
        except Exception as ex:
            log.warning('[PUBSHOW] karaokê: pedido-status #%s: %s', pedido_id, ex)
    conn.close()
    resp = {
        'status': status,
        'posicao': posicao,
        'tempo_min': tempo_min
    }
    if _kara_resp:
        resp.update(_kara_resp)
    # 💸 25/10/26 (pacote do dinheiro): música PAGA tirada da fila ou pulada, com o PIX na conta do PubShow → o celular
    # diz "Essa música não vai tocar. Teus R$ X voltam no teu PIX." (o Diogo devolve pelo "PIX a devolver")
    if status == 'recusado' and row['tipo'] in TIPOS_MUSICA_FILA and row['pix_volta']:
        resp['musica_volta'] = _brl(row['valor_cli'])
    # 💸 05/11/26: o vídeo não abriu na TV, fora do karaokê (_musica_nao_abriu): o celular diz onde está o PIX
    if (not row['karaoke'] and row['tipo'] not in ('garcom', 'cantada') and int(row['karaoke_pulado'] or 0) == _K.PULADO_FALHOU
            and status in ('recusado', 'exibido')):
        resp['musica_falhou'] = (f"Teus {_brl(row['valor_cli'])} voltam no teu PIX. {_K.MSG_PRAZO}" if status == 'recusado'
                                 else f"Teu PIX de {_brl(row['valor_cli'])} foi pra conta do bar. Fala no balcão.")
    if _garcom_venceu:   # 🙋 16/11/26 (L1, Diogo: o bar devolve na hora, em dinheiro; nunca "volta no teu PIX")
        resp['garcom_venceu'] = (("😏 O bar não liberou a tua cantada." if row['tipo'] == 'cantada'   # 😏 16/11/26 (L2)
                                  else "📺 A TV não conseguiu chamar.")
                                 + f" Fala no balcão: o bar devolve teus {_reais_curto(row['valor_cli'])} na hora.")
    if _efi_ligado():
        # Lote C: a tela diz "Teu PIX já foi devolvido" (recusa/atraso) ou "O QR venceu, pede de novo"
        # VCa-07 (16/10/26): "já foi devolvido" só depois da Efí confirmar (DEVOLVIDO); no meio do caminho é
        # pix_devolvendo ("estamos devolvendo")
        resp['pix_devolvido'] = pix_efi == 'devolvida'
        resp['pix_devolvendo'] = pix_efi == 'devolvendo'
        resp['pix_expirou'] = pix_efi == 'expirada'
        resp['pix_graca'] = bool(pix_graca)
        if status == 'recusado':   # crítico leigo A5 (17/10/26): passou do teto → "está com o suporte" / "não aprovada"
            try:
                _cx = get_pubshow_db()
                try:
                    _r = _cx.execute('SELECT dev_aprovacao FROM pubshow_pay_cobrancas WHERE pedido_id=?',
                                     (pedido_id,)).fetchone()
                finally:
                    _cx.close()
                dev_aprov = (_r['dev_aprovacao'] if _r else '') or ''
            except Exception:
                dev_aprov = ''
            resp['pix_devolucao_suporte'] = dev_aprov == 'pendente'
            resp['pix_devolucao_negada'] = dev_aprov.startswith('negada')
            if resp['pix_devolucao_negada'] and 'musica_falhou' in resp:   # 💸 05/11/26: negada: não promete o PIX de volta
                resp['musica_falhou'] = 'O suporte do jukebox não aprovou a devolução. Fala no balcão ou chama (47) 99776-6831.'
    return jsonify(resp)


# 📺 06/11/26 (Item 24, cartão "Tu apareceu na TV"): a imagem do story é desenhada no próprio celular (_cartao_tv.html, canvas,
# sem servidor de imagem). Esta rota só diz se o pedido já passou na TV e devolve os textos. Só leitura e nunca o valor: o
# cartão é igual pro grátis e pro pago. Só o celular que pediu recebe (o client_id do POST fica no fim do ip_cliente): o id é
# sequencial e a rota não pode virar lista de nomes. A hora vai com o fuso de Brasília (o do exibido_at) e o celular mostra na
# hora dele: o servidor não sabe o fuso do bar, e o Garage é em Manaus.
CARTAO_TV_ESPERA_SEG = 15   # a TV desiste de um vídeo em até 8 s (o stall detector): só oferece depois disso
_CARTAO_TV_ROTULO = {'flash': '⚡ Furou a fila', 'parabens': '🎂 Parabéns', 'brinde': '🍻 Brinde',
                     'dedicatoria': '💌 Dedicatória', 'chegada': '🎉 Chegamos', 'cantada': '😏 Cantada', 'salve': '📣 Salve pro pessoal',
                     'casamento': '💕 Pedido de namoro', 'gorjeta': '🙏 Gorjeta pra equipe', 'donate_bar': '🙏 Donate para o bar'}


def _cartao_tv_textos(row):
    """Os textos do cartão: o nome como a TV escreve, a música (sem ruído) e/ou o rótulo do tipo, o bar e a hora."""
    tipo = row.get('tipo') or ''
    eh_musica = tipo == 'musica' or tipo in TIPOS_MUSICA_FILA
    karaoke = bool(row.get('karaoke'))
    nome = ' '.join((row.get('nome_cliente') or '').split())
    if karaoke:
        nome = _K.nome_exibido(row, _dia_da_votacao())   # "Convidado" se o dono escondeu o nome
    elif eh_musica and _dia_da_votacao():
        nome = ''   # a mesma regra do _pedido_para_tv: no domingo da votação o nome da música não sai
    musica = ''
    if eh_musica:
        titulo = row.get('titulo_pedido') or ''
        musica = (_K.titulo_limpo(titulo, row.get('youtube_id'), _K.acervo_por_id()) if karaoke
                  else _yt_titulo_limpo(titulo))
        musica = ' '.join(re.sub(r'(?i)you\s*tube', ' ', musica or '').split()).strip(' -–—|·~:')
        if musica == (row.get('youtube_id') or ''):
            musica = ''   # sem título de verdade: o código do vídeo não vai pro story
    rotulo = '🎤 Karaokê' if karaoke else _CARTAO_TV_ROTULO.get(tipo, '')
    if not musica and not rotulo:
        rotulo = '🎵 Tua música'
    quando = str(row.get('exibido_at') or '')[:19]
    quando = quando.replace(' ', 'T') + '-03:00' if re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', quando) else ''
    # no parabéns o nome grande é o do aniversariante, não o de quem mandou: sem o "Tu"
    return {'tu': tipo != 'parabens', 'nome': nome, 'rotulo': rotulo, 'musica': musica,
            'bar': row.get('bar_nome') or '', 'quando': quando}


@pubshow_bp.route('/api/cartao-tv/<token>/<int:pedido_id>')
def api_cartao_tv(token, pedido_id):
    """{pronto: true, cartao: {...}} quando o pedido deste celular já passou na TV; {pronto: false} enquanto espera;
    {pronto: false, fim: true} quando não vai mais aparecer (o celular para de perguntar). 1 SELECT pela chave, sem escrever."""
    _c = (request.args.get('c') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _c):
        return jsonify({'error': 'not_found'}), 404
    if not _cartao_tv_ligado():   # 09/11/26: faixa desligada; o celular com a página antiga aberta para de perguntar
        return jsonify({'pronto': False, 'fim': True})
    conn = get_pubshow_db()
    try:
        row = conn.execute(
            "SELECT p.*, b.nome AS bar_nome, (p.created_at < datetime('now','-30 minutes')) AS pix_velho, "
            "(p.exibido_at <= datetime('now','-3 hours',?)) AS ja_passou "
            "FROM pubshow_pedidos p JOIN pubshow_businesses b ON p.business_id = b.id "
            "WHERE p.id=? AND (b.jukebox_token=? OR b.code=?)",
            (f'-{CARTAO_TV_ESPERA_SEG} seconds', pedido_id, token, token)).fetchone()
    finally:
        conn.close()
    row = dict(row) if row else None
    if not row or not (row.get('ip_cliente') or '').endswith('#' + _c):
        return jsonify({'error': 'not_found'}), 404
    status = row.get('status')
    if row.get('tipo') == 'donate_sistema' or (row.get('karaoke') and row.get('karaoke_pulado')):
        return jsonify({'pronto': False, 'fim': True})   # nunca passa na TV / a vez dele não aconteceu
    if status == 'exibido':
        if not row.get('ja_passou'):
            return jsonify({'pronto': False})
        return jsonify({'pronto': True, 'cartao': _cartao_tv_textos(row)})
    if status in ('pendente', 'aguardando_ok') or (status == 'aguardando_pix' and not row.get('pix_velho')):
        return jsonify({'pronto': False})
    return jsonify({'pronto': False, 'fim': True})


@pubshow_bp.route('/api/parabens-temas/<code>')
def api_parabens_temas(code):
    """🎂 29/11/26: as frases dos temas do parabéns + a frase do bar, pra TV (1 vez por página; fora do tv.html, que tem
    teto de peso). Só leitura."""
    conn = get_pubshow_db()
    try:
        b = conn.execute('SELECT nome FROM pubshow_businesses WHERE code=?', (code,)).fetchone()
    finally:
        conn.close()
    if not b:
        return jsonify({'error': 'not_found'}), 404
    r = jsonify(_PT.para_tv(b['nome']))
    r.headers['Cache-Control'] = 'public, max-age=600'
    return r


# revisão 29/11 (C3): a música nova conta só pro 🎂 com tema MAIS ANTIGO que AINDA ESPERA (o mesmo que o parabens_vem
# mostra na tarja). O que já chegou na vez (as músicas ou o teto de minutos) não leva mais; o 2º só começa a contar
# quando o 1º sai da espera, e ganha as chamadas "Faltam N" dele. {n}/{m} = _PT.MUSICAS_ANTES/_PT.ESPERA_MAX_MIN
_SQL_TV_MUSICA_SOMA = ("UPDATE pubshow_pedidos SET parab_musicas=COALESCE(parab_musicas,0)+1 WHERE id=(SELECT id FROM "
                       "pubshow_pedidos WHERE business_id=? AND tipo='parabens' AND status='pendente' "
                       "AND TRIM(COALESCE(parab_tema,''))<>'' AND created_at >= datetime('now','-1 day') "
                       "AND COALESCE(parab_musicas,0) < {n} "
                       "AND datetime(COALESCE(NULLIF(TRIM(pago_em),''), created_at)) > datetime('now','-{m} minutes') "
                       "ORDER BY created_at, id LIMIT 1)")


@pubshow_bp.route('/api/tv-musica/<code>', methods=['POST'])
def api_tv_musica(code):
    """🎂 29/11/26: a TV avisa que COMEÇOU uma música (só enquanto um parabéns com tema espera: parabens_vem). Cada
    clipe novo soma 1 no parab_musicas do 🎂 com tema mais antigo que espera neste bar; o mesmo clipe 2 vezes seguidas
    não soma."""
    v = str((request.get_json(silent=True) or {}).get('v') or request.form.get('v') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', v):
        return jsonify({'ok': False}), 400
    conn = get_pubshow_db()
    try:
        b = conn.execute('SELECT id FROM pubshow_businesses WHERE code=?', (code,)).fetchone()
        if not b:
            return jsonify({'error': 'not_found'}), 404
        if _TV_MUSICA_ULT.get(b['id']) == v:
            return jsonify({'ok': True, 'n': 0})
        _TV_MUSICA_ULT[b['id']] = v
        # revisão 29/11 (C3): soma só no 🎂 mais antigo que ainda espera (o mesmo do parabens_vem)
        n = conn.execute(_SQL_TV_MUSICA_SOMA.format(n=int(_PT.MUSICAS_ANTES), m=int(_PT.ESPERA_MAX_MIN)),
                         (b['id'],)).rowcount
        conn.commit()
        return jsonify({'ok': True, 'n': n})
    finally:
        conn.close()


@pubshow_bp.route('/api/pedido-exibido/<int:pedido_id>', methods=['POST'])
def api_pedido_exibido(pedido_id):
    """Marca pedido como exibido. Valida que a TV (code) é dona do pedido."""
    data = request.get_json(silent=True) or {}
    code = data.get('code') or request.form.get('code', '')
    conn = get_pubshow_db()
    try:
        pedido = conn.execute(
            'SELECT id, business_id, youtube_id, titulo_pedido, categoria, karaoke FROM pubshow_pedidos WHERE id=?',
            (pedido_id,)
        ).fetchone()
    except sqlite3.OperationalError:   # 🎤 banco sem a coluna karaoke (migração falhou): a consulta de sempre
        pedido = conn.execute(
            'SELECT id, business_id, youtube_id, titulo_pedido, categoria, 0 AS karaoke FROM pubshow_pedidos WHERE id=?',
            (pedido_id,)
        ).fetchone()
    if not pedido:
        conn.close()
        return jsonify({'error': 'not_found'}), 404
    if not code:  # code é obrigatório — sempre enviado pela TV
        conn.close()
        return jsonify({'error': 'unauthorized'}), 401
    b = conn.execute(
        'SELECT id FROM pubshow_businesses WHERE code=?', (code,)
    ).fetchone()
    if not b or b['id'] != pedido['business_id']:
        conn.close()
        return jsonify({'error': 'unauthorized'}), 403
    # Só pedido 'pendente' vira exibido (15/10/26 junção + 17/10/26 befa911): a TV só recebe pendente (/api/status).
    # Sem isso, um pedido não pago ou recusado virava 'exibido' e contava como pago; dispensado no meio fica dispensado.
    # 05/11/26: o exibido_at tem precisão de 1 s e "o último que começou" é ORDER BY exibido_at DESC, id DESC. Vídeo que falha
    # ao abrir + o próximo com id menor caíam no mesmo segundo, e o ⏭️ Pular e o "Não veio" pegavam o pedido errado (PIX da
    # pessoa errada). Cada início grava pelo menos 1 s depois do anterior do bar; horário torto lá na frente não contamina.
    ok = conn.execute(
        "UPDATE pubshow_pedidos SET status='exibido', exibido_at=MAX(datetime('now','-3 hours'), COALESCE("
        "(SELECT datetime(MAX(x.exibido_at),'+1 second') FROM pubshow_pedidos x WHERE x.business_id=? "
        "AND x.exibido_at <= datetime('now','-3 hours','+1 minutes')), '')) "
        "WHERE id=? AND business_id=? AND status='pendente'",
        (b['id'], pedido_id, b['id'])
    ).rowcount == 1
    if not ok:
        conn.close()
        return jsonify({'ok': False, 'error': 'status'}), 409
    try:
        # 🎵 29/11/26: começou a música de um momento → o momento dele também passou (a tarja escreve o recado)
        conn.execute("UPDATE pubshow_pedidos SET status='exibido', exibido_at=datetime('now','-3 hours') WHERE id=("
                     "SELECT musica_pai FROM pubshow_pedidos WHERE id=?) AND business_id=? AND status='pendente' "
                     "AND " + _sql_nao_sozinho(), (pedido_id, b['id']))   # 🍻 revisão 29/11 (C4)
    except sqlite3.Error as ex:
        log.warning('[PUBSHOW] 🎵 o momento da música #%s não marcou: %s', pedido_id, ex)
    if pedido['karaoke']:
        # 🎤 revisão 29/10 noite (fluxo-2): a TV começou ESTE pedido agora; o relato do kp só chegava no poll seguinte
        # (~2,5 s) e um 2º ⏭️ Pular nessa janela marcava quem já tinha saído do palco. Pedido sem karaokê não passa aqui
        _KARAOKE_TV[b['id']] = (_time.time(), pedido_id)
        # 🎤 03/11/26 (V2a): a TV começou a vez paga: agora a parte dele é do bar (grátis: nenhuma linha muda). A marca manda:
        # roda em qualquer estado das envs, senão quem pagou cantaria e o bar não receberia
        # 🎤 23/11/26 (preço novo): a parte do bar sai do que ESTA linha cobrou (R$ 3 de antes = R$ 1,50; R$ 3,90 = R$ 1,95),
        # na proporção de hoje; sem valor_cobrado, a constante
        _kn = _nivel_por_id(conn, b['id'])
        if _kn:
            # 💰 29/11/26: bar com plano = a regra única do plano (app = % do total, meio centavo pra cima; o bar o resto)
            _kpct = float(_regra_app({'nivel': _kn})[0])
            conn.execute('UPDATE pubshow_pedidos SET valor=CASE WHEN COALESCE(valor_cobrado,0) > 0 '
                         'THEN (ROUND(valor_cobrado * 100) - ROUND(ROUND(valor_cobrado * 100) * ? / 100.0)) / 100.0 '
                         'ELSE ? END WHERE id=? AND karaoke_pago=1',
                         (_kpct, _karaoke_partes_cent({'nivel': _kn}, _K.PIX_TOTAL_CENT)[0] / 100, pedido_id))
        else:
            conn.execute('UPDATE pubshow_pedidos SET valor=CASE WHEN COALESCE(valor_cobrado,0) > 0 '
                         'THEN ROUND(ROUND(valor_cobrado * 100) * ? / ?) / 100.0 ELSE ? END WHERE id=? AND karaoke_pago=1',
                         (_K.PIX_BAR_CENT, _K.PIX_TOTAL_CENT, _K.PIX_BAR_CENT / 100, pedido_id))
    # Acervo que cresce com o uso (11/09/26): música do YouTube que TOCOU na TV entra no acervo,
    # na categoria do canal que estava no ar. O cardápio vira o que o público daquele bar pede.
    _yid = (pedido['youtube_id'] or '').strip()
    _karaoke_cache_limpar(b['id'])   # 🎤 29/10/26: o palco do karaokê mudou (sem o modo o cache está vazio)
    # 18/10/26 (trava eleitoral): título político não entra no acervo dos outros bares
    # 🎤 29/10/26: pedido de KARAOKÊ não entra no acervo (senão a rotação e a lista do bar tocam karaokê depois que o modo
    # desliga). Só o pedido marcado: com o modo desligado nada muda (o filtro geral por título ficou pra V1.1)
    if (ok and _yid_ok(_yid) and not _tem_politica(pedido['titulo_pedido'])   # 11 letras, igual ao POST (16/10/26, V4-01)
            and not pedido['karaoke'] and not _karaoke_video(pedido['titulo_pedido'], '', _yid)   # 🎤 18/11/26
            and not _em_quarentena(conn, _yid)):   # 🧹 06/11/26: em quarentena não volta pelo pedido
        # 🎸 13/12/26 (leva36): a categoria é a do ARTISTA confirmado (o pagode pedido no bar de rock não vira "rock" pra
        # todos os bares); sem artista confirmado, 'sem_estilo' (fora da rotação). Nada mais entra em 'variado'
        _cat = _categoria_de_entrada(conn, b['id'], _yid, pedido['titulo_pedido'])
        _seg = _YT_DURACAO.get(_yid) or 180       # 17/10/26: a duração real que a busca viu (antes: 180 fixo)
        conn.execute(
            'INSERT OR IGNORE INTO pubshow_videos (youtube_id, titulo, artista, categoria, subcategoria, duracao_seg, views_milhoes, ativo) '
            'VALUES (?,?,?,?,?,?,0,1)',
            (_yid, (pedido['titulo_pedido'] or _yid)[:120], '', _cat, 'pedido_publico',
             _seg if _seg < _YT_SEG_AO_VIVO else 180)
        )
        if _yid in _YT_DURACAO and _seg < _YT_SEG_AO_VIVO:   # já estava no acervo com os 180 falsos: grava a real
            conn.execute("UPDATE pubshow_videos SET duracao_seg=? WHERE youtube_id=? AND subcategoria='pedido_publico'",
                         (_seg, _yid))
    conn.commit()
    try:
        # 🎂 30/11/26 (Garage): o parabéns começou na TV → a música escolhida nasce JÁ, na frente da fila (grupo 0), e o
        # próximo /api/status (durante a cena, ~1 min) a manda como pedido_musica. Depois do commit: o soltar faz rollback
        # no erro dele e nunca pode desfazer o 'exibido'
        if conn.execute("SELECT 1 FROM pubshow_pedidos WHERE id=? AND tipo='parabens' "
                        "AND TRIM(COALESCE(musica_yt,''))<>''", (pedido_id,)).fetchone():
            _momento_musicas_soltar(conn, b['id'])
    except sqlite3.Error as ex:
        log.warning('[PUBSHOW] 🎂 a música do parabéns #%s não nasceu no exibido (o /api/status tenta): %s', pedido_id, ex)
    conn.close()
    return jsonify({'ok': ok})


@pubshow_bp.route('/api/trocar-canal/<code>', methods=['POST'])
def api_trocar_canal(code):
    # Só a TV (code dela na URL) ou o painel logado do PRÓPRIO bar (15/10/26). Antes aceitava
    # o jukebox_token do QR da mesa: qualquer cliente trocava o canal da TV do bar.
    conn = get_pubshow_db()
    b = conn.execute(
        'SELECT id, plano FROM pubshow_businesses WHERE code=?', (code,)
    ).fetchone()
    conn.close()
    if not b:
        return jsonify({'error': 'não autorizado'}), 403
    if session.get('pub_business_id') and session['pub_business_id'] != b['id']:
        return jsonify({'error': 'não autorizado'}), 403
    data = (request.json or {}) if request.is_json else request.form
    canal = data.get('canal', 'rock')
    # Só canal que o plano do bar libera. (Os temas do bar não entram aqui: o fallback da TV
    # sem vídeos manda 'rock'/'pop' e recarrega — barrar isso faria a TV recarregar sem fim.)
    if canal not in CANAIS or canal not in _plano_canais_permitidos(dict(b)):
        return jsonify({'error': 'canal inválido'}), 400
    if request.args.get('teste') == '1':
        # 29/10/26 (pendência 3 do diagnóstico): a TV aberta pelo "Testar aqui" (?teste=1) troca só ela, nunca o bar
        return jsonify({'ok': True, 'canal': canal, 'teste': True})
    conn2 = get_pubshow_db()
    conn2.execute('UPDATE pubshow_businesses SET canal_atual=? WHERE id=?', (canal, b['id']))
    conn2.commit(); conn2.close()
    return jsonify({'ok': True, 'canal': canal})


@pubshow_bp.route('/api/videos/<categoria>')
def api_videos(categoria):
    # ?bar=<code da TV>: tira os vídeos que o bar baniu (15/10/26 — antes o "Nunca mais" não saía da TV)
    bloqueados = temas = None
    _leg = False
    _code = request.args.get('bar', '').strip()
    if _code:
        conn = get_pubshow_db()
        _b = conn.execute('SELECT * FROM pubshow_businesses WHERE code=?', (_code,)).fetchone()
        conn.close()
        if _b:
            bloqueados = _videos_bloqueados(_b)
            temas = _temas_do_bar(_b)   # 20/10/26: Variado com vários estilos acesos = mistura só deles
            _leg = _legado(_b)          # 29/10/26: salvo de antes do estilos 2 = o rodízio de antes
            if _fundo_ativo(_b):        # 20/10/26: esporte no fundo → o YouTube só toca a música
                temas = _so_musica(temas)
    videos = _videos_do_canal(categoria, bloqueados=bloqueados, temas=temas, legado=_leg)
    _nt = _artistas_bloqueados(_b) if _code and _b else []   # 🚫 22/10/26: "Não tocar aqui"
    if _nt:
        videos = [v for v in videos if not _nao_toca(_nt, v.get('titulo'), v.get('artista'))]
    return jsonify({'videos': videos, 'total': len(videos)})


@pubshow_bp.route('/api/ranking/<code>')
def api_ranking(code):
    """Retorna top músicas pedidas nas últimas 6h para o bar (ranking da noite)."""
    conn = get_pubshow_db()
    b = conn.execute('SELECT id FROM pubshow_businesses WHERE code=?', (code,)).fetchone()
    if not b:
        conn.close()
        return jsonify({'ranking': []})
    rows = conn.execute(
        '''SELECT titulo_pedido, COUNT(*) n
           FROM pubshow_pedidos
           WHERE business_id=? AND titulo_pedido IS NOT NULL
           AND status != "aguardando_pix"
           AND created_at >= datetime("now", "-6 hours")
           GROUP BY titulo_pedido
           ORDER BY n DESC
           LIMIT 5''',
        (b['id'],)
    ).fetchall()
    conn.close()
    return jsonify({'ranking': [dict(r) for r in rows]})


@pubshow_bp.route('/api/buscar-biblioteca')
def api_buscar_biblioteca():
    """Busca na biblioteca curada de vídeos (rápido, sem API externa).
    Se ?bar=<token> for passado, filtra pelos gêneros que o bar liberou.
    Se ?q= vazio → retorna top 150 por popularidade (lista completa inicial).
    Se ?q=termo  → filtra por título/artista (limite 30 resultados).
    """
    import json as _json
    q          = request.args.get('q', '').strip()
    bar_token  = request.args.get('bar', '').strip()
    lista_full = not q  # sem query = carregamento inicial completo

    conn = get_pubshow_db()

    # Descobre gêneros permitidos para este bar (opcional)
    generos_permitidos = None
    if bar_token:
        brow = conn.execute(   # 29/10/26: * = + estilo_v2 (o Sertanejo antigo continua sem os clipes do country)
            '''SELECT * FROM pubshow_businesses
               WHERE jukebox_token=? OR code=? LIMIT 1''',
            (bar_token, bar_token)
        ).fetchone()
        if brow and brow['generos_jukebox']:
            try:
                generos_permitidos = _sem_country_legado(_json.loads(brow['generos_jukebox']), brow)
                generos_permitidos = _cats_dos_temas(generos_permitidos)   # 14/12/26 (fatia 2): 🌎/🎉 → as categorias
            except Exception:
                generos_permitidos = None
    banidos = set()
    if bar_token:
        _bb = conn.execute('SELECT videos_bloqueados FROM pubshow_businesses WHERE jukebox_token=? OR code=? LIMIT 1',
                           (bar_token, bar_token)).fetchone()
        if _bb: banidos = set(_videos_bloqueados(_bb))

    # 11/09/26: lista inicial = acervo INTEIRO (cliente filtra por estilo no celular). 22/10/26: 600 → 1000 — com os
    # clipes de MPB/Blues/Reggae o acervo passa de 600 e o corte por popularidade tirava as músicas pedidas no bar
    # (sem contagem de views) e os clipes novos
    limite = 1000 if lista_full else 30

    if lista_full:
        # Carregamento inicial — top N por popularidade
        if generos_permitidos:
            placeholders = ','.join('?' * len(generos_permitidos))
            rows = conn.execute(
                f'''SELECT youtube_id, titulo, artista, categoria, duracao_seg
                    FROM pubshow_videos
                    WHERE ativo=1 AND categoria IN ({placeholders})
                    ORDER BY views_milhoes DESC LIMIT {limite}''',
                tuple(generos_permitidos)
            ).fetchall()
        else:
            rows = conn.execute(
                f'''SELECT youtube_id, titulo, artista, categoria, duracao_seg
                    FROM pubshow_videos WHERE ativo=1 AND categoria <> 'sem_estilo'
                    ORDER BY views_milhoes DESC LIMIT {limite}'''
            ).fetchall()
    else:
        # Busca por termo
        like = f'%{q}%'
        if generos_permitidos:
            placeholders = ','.join('?' * len(generos_permitidos))
            rows = conn.execute(
                f'''SELECT youtube_id, titulo, artista, categoria, duracao_seg
                    FROM pubshow_videos
                    WHERE ativo=1 AND categoria IN ({placeholders})
                      AND (titulo LIKE ? OR artista LIKE ?)
                    ORDER BY views_milhoes DESC LIMIT {limite}''',
                (*generos_permitidos, like, like)
            ).fetchall()
        else:
            rows = conn.execute(
                f'''SELECT youtube_id, titulo, artista, categoria, duracao_seg
                    FROM pubshow_videos
                    WHERE ativo=1 AND categoria <> 'sem_estilo' AND (titulo LIKE ? OR artista LIKE ?)
                    ORDER BY views_milhoes DESC LIMIT {limite}''',
                (like, like)
            ).fetchall()

    rows = [r for r in rows if _yid_ok(r['youtube_id'])]   # só o que o POST aceita (16/10/26, V4-01)
    _kv = _karaoke_ids()   # 🎤 18/11/26: o karaokê que entrou no acervo antes da trava some da lista (só pelo cartão 🎤)
    rows = [r for r in rows if not _karaoke_video(r['titulo'], r['artista'], r['youtube_id'], _kv)]
    if banidos:
        rows = [r for r in rows if r['youtube_id'] not in banidos]
    _nt = _artistas_bloqueados(_bar_por_token(bar_token)) if bar_token else []   # 🚫 22/10/26: "Não tocar aqui"
    if _nt:
        rows = [r for r in rows if not _nao_toca(_nt, r['titulo'], r['artista'])]
    if rows:   # 17/10/26: música de mais de 10 min nem aparece pra pedir (os shows longos seguem só na TV)
        _dur = _duracoes_conhecidas([r['youtube_id'] for r in rows], conn)
        rows = [r for r in rows if (_dur.get(r['youtube_id']) or 0) <= YT_DUR_MAX_SEG]
    # 16/10/26 (crítico C1): num moto pub de Rock a lista começava com Despacito e Gangnam Style — a lista
    # inicial começa pelo tema que está no ar no bar (o resto segue por popularidade)…
    if lista_full and bar_token:
        _cb = conn.execute('SELECT canal_atual, temas_habilitados FROM pubshow_businesses WHERE jukebox_token=? OR code=? LIMIT 1',
                           (bar_token, bar_token)).fetchone()
        _cat = (CANAIS.get((_cb['canal_atual'] if _cb else '') or '') or {}).get('cat')
        _cats = set(_cat) if isinstance(_cat, (list, tuple)) else ({_cat} if _cat else set())
        # 14/12/26 (fatia 2): com estilos acesos (pacote ou mistura), a lista começa pelas categorias DELES, não pelas do
        # Variado legado (no 🎉 Brasil o sertanejo vinha depois do MPB e do forró)
        _tm = _cats_dos_temas(_temas_do_bar(_cb)) if _cb else None
        if _tm:
            _cats = set(_tm)
        if _cats:
            rows.sort(key=lambda r: 0 if r['categoria'] in _cats else 1)   # sort estável: mantém a popularidade
    # …e a mesma música (título + artista) aparece 1 vez só ("Happy · Pharrell Williams" saía 2x)
    _vistos, _uni = set(), []
    for r in rows:
        k = ((r['titulo'] or '').strip().lower(), (r['artista'] or '').strip().lower())
        if k in _vistos:
            continue
        _vistos.add(k); _uni.append(r)
    rows = _uni
    # 17/10/26 ("aqui só toca rock") → 13/12/26 (leva36, gênero x país): o que entrou no acervo pela porta do cliente
    # ('pedido_publico') vale pelo ARTISTA, com o título e o canal do servidor e sem IA: o 'fora' sai, o 'so_gratis' vai
    # marcado (o celular tira o ⚡). O curado da categoria do bar fica. Erro: os pedido_publico saem (nunca "na dúvida, passa")
    rows = [dict(r) for r in rows]
    _pb = pubshow_estilo.pares_do_bar(_bar_por_token(bar_token)) if generos_permitidos else None
    if rows and _pb:
        _pp = set()
        try:
            _ids = [r['youtube_id'] for r in rows]
            for i in range(0, len(_ids), 400):
                _parte = _ids[i:i + 400]
                _pp |= {x[0] for x in conn.execute(
                    f"""SELECT youtube_id FROM pubshow_videos WHERE subcategoria='pedido_publico'
                        AND youtube_id IN ({','.join('?' * len(_parte))})""", tuple(_parte)).fetchall()}
            if _pp:
                _srv = _cards_do_servidor(list(_pp))
                _fs = pubshow_estilo.classificar_ficha(
                    [_srv.get(r['youtube_id']) or {'id': r['youtube_id'], 'titulo': r['titulo'] or ''}
                     for r in rows if r['youtube_id'] in _pp], espera=None)
                _out = []
                for r in rows:
                    if r['youtube_id'] in _pp:
                        _v = pubshow_estilo.veredito(_fs.get(r['youtube_id']), _pb)
                        if _v == 'fora':
                            continue
                        if _v == 'so_gratis':
                            r['so_gratis'] = True
                    _out.append(r)
                rows = _out
        except Exception as e:
            log.warning('[PUBSHOW] estilo da lista do bar falhou (os pedidos de cliente saem): %s', e)
            rows = [r for r in rows if r['youtube_id'] not in _pp and not r.get('so_gratis')]
    conn.close()
    return jsonify({'resultados': rows, 'total': len(rows)})


# ── Busca do YouTube no celular (16/10/26, Diogo: "digito a música, ele puxa imagens maiores pro cliente ver
# qual é o videoclipe; sempre filtrar só os mais vistos do assunto, não todos"). Base: REGRAS_MUSICA (27 buscas reais).
# Ranking: bate com o que digitou > canal oficial do artista > mais visto. Fora: menos de 1 ou mais de 10 min (peido,
# show, "10 horas"), ao vivo sem duração, Shorts, karaokê/aula/cover/react... (voltam se a pessoa digitar a palavra).
# Só áudio, letra ou foto parada (canal "- Topic", vídeo sem data) vai pro fim. O mesmo clipe em 2 canais conta 1.
YT_TOP, YT_JANELA = 15, 40           # 28/10/26 (Garage: "aparecem só 4"): 15 cards (eram 5) · cards no celular · candidatos lidos na ordem (relevância) do YouTube
YT_DUR_MIN_SEG, YT_DUR_MAX_SEG = 60, 600
_YT_CACHE = {}                       # termo normalizado → (instante, vídeos lidos): 1º cache (o 2º é o banco, 7 dias)
_YT_CACHE_SEG, _YT_CACHE_MAX = 600, 300
# Regra dos 10 min NO PEDIDO (17/10/26, Diogo: "precisa lançar a regra de vídeo com no máximo 10 min"): vale pra todo
# pedido de música (acervo, YouTube, furar a fila). O celular não manda duração: o servidor guarda a de tudo que a busca
# do YouTube leu e usa a do acervo. Duração desconhecida passa (e vai pro log): nada de barrar por engano.
_YT_DURACAO = {}                     # youtube_id → segundos (ao vivo sem fim = _YT_SEG_AO_VIVO)
_YT_DURACAO_MAX, _YT_SEG_AO_VIVO = 5000, 86400
MSG_MUSICA_LONGA = '🎵 Essa é longa demais (máx. 10 min). Escolhe outra!'
_YT_STOP = {'e', 'de', 'da', 'do', 'das', 'dos', 'o', 'a', 'os', 'as', 'no', 'na', 'nos', 'nas', 'em', 'um', 'uma',
            'com', 'pra', 'para', 'ao', 'the', 'of', 'and', 'ft', 'feat', 'musica', 'musicas', 'clipe', 'video',
            'videoclipe', 'oficial', 'official'}
_YT_CONECT = {'da', 'de', 'do', 'das', 'dos', 'e', 'na', 'no', 'nas', 'nos', 'em', 'a', 'o', 'as', 'os', 'um',
              'uma', 'com', 'pra', 'para', 'of', 'the', 'and', 'in', 'on', 'to'}
# os regex abaixo rodam no texto normalizado (_yt_norm: minúsculo e sem acento)
_YT_FORA_RE  = re.compile(r'\b(karaoke|playback|instrumental|backing ?track|covers?|aula|como tocar|tutorial|'
                          r'guitar tab|lesson|drum ?cover|react\w*|reacao|reagindo|8d|slowed|sped up|nightcore|'
                          r'bass ?boost\w*|10 ?horas?|10 ?hours?|1 ?hora|making ?of|bastidores|coreografia|'
                          r'filme completo|full movie)\b')
_YT_AUDIO_RE = re.compile(r'\b(audio|visuali[sz]er|lyrics?|letras?|legendad[oa]|traducao|sub esp|subtitulad[oa]|'
                          r'subtitled)\b')
_YT_VIVO_RE  = re.compile(r'\b(ao ?vivo|live|en vivo|en directo)\b')
_YT_RUIDO_RE = re.compile(r'\b(official|oficial|music ?video|videoclipe|videoclip|video ?clipe|clipe|clip|video|'
                          r'lyrics?|letras?|legendad[oa]|traducao|audio|visuali[sz]er|hd|hq|4k|8k|1080p?|720p|'
                          r'remaster\w*|full|completo|explicit|explicito|dvd|cd|album|single|lancamento|exclusivo|'
                          r'prod)\b')
_YT_BRK_RE   = re.compile(r'[\(\[\{]([^\(\)\[\]\{\}]*)[\)\]\}]')
_YT_SEP_RE   = re.compile(r'\s+(?:-{1,2}|–|—|\||·|~+)\s+')
_YID_RE      = re.compile(r'[A-Za-z0-9_-]{11}')


def _yt_norm(s):
    s = unicodedata.normalize('NFKD', (s or '').replace('&', ' e ')).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', s).split())


# 🎤 18/11/26 (Diogo: "tudo que tenha KARAOKE não possa ser tocado gratuitamente, exceto o parabéns que já vem no parabéns
# pago"): vídeo de karaokê só entra pelo cartão 🎤 (pago, com o nome na TV). Karaokê = karaokê/videokê/playback/backing
# track/instrumental com letra no título ou no canal, ou um id de karaokê conhecido. "Com letra" sozinho fica livre: tem a
# voz do cantor (clipe de letra). O 🎂 em karaokê não passa por pedido nem pelo acervo: é a TV que toca.
# Os regex rodam no texto do _yt_norm: "Karaokês", "ZoomKaraokeOfficial", "Videoquê" e "K A R A O K E" também.
_KARAOKE_VIDEO_RE = re.compile(r'karaok|videoke|videoque|karaoque|\bplay ?backs?\b|\bbacking ?tracks?\b'
                               r'|\binstrumental (com |con |with )?(letras?|lyrics)\b')
_KARAOKE_JUNTO_RE = re.compile(r'karaok|videoke')   # no texto sem espaço ("K A R A O K E")
_KARAOKE_TIRA_RE = re.compile(r'\bplay ?backs?\b|\bbacking ?tracks?\b|\binstrumental (com |con |with )?(letras?|lyrics)\b'
                              r'|\b\w*(karaok|videok|videoqu|karaoqu)\w*\b')
MSG_KARAOKE_SO_CARTAO = '🎤 Karaokê é no cartão 🎤 Cante sua música: tua vez no palco, com teu nome na TV.'
MSG_KARAOKE_PAUSADO = '🎤 O karaokê está pausado agora. Escolhe a versão normal da música. 🎵'
MSG_KARAOKE_DESLIGADO = 'Esse bar não está com o karaokê ligado. Escolhe a versão normal da música. 🎵'
_KARAOKE_IDS = {'t': float('-inf'), 'ids': frozenset()}
_KARAOKE_IDS_SEG = 600


def _karaoke_texto(*textos):
    """True = algum dos textos (título, canal, termo digitado) é de karaokê."""
    for t in textos:
        n = _yt_norm(t)
        if n and (_KARAOKE_VIDEO_RE.search(n) or _KARAOKE_JUNTO_RE.search(n.replace(' ', ''))):
            return True
    return False


def _karaoke_ids():
    """Os ids de karaokê que o título guardado nem sempre mostra: o acervo karaokê curado + todo vídeo que a busca leu (o
    acervo vivo, 25 dias) com karaokê no título ou no CANAL (o pedido_publico antigo tem o título cortado em 80 e o artista
    vazio). Cache de 10 min; erro = o que já tinha (nunca derruba a busca nem o pedido)."""
    agora = _time.time()
    if agora - _KARAOKE_IDS['t'] < _KARAOKE_IDS_SEG:
        return _KARAOKE_IDS['ids']
    ids = set()
    try:
        ids |= set(_K.acervo_ids())
    except Exception as e:
        log.warning('[PUBSHOW] 🎤 acervo karaokê curado falhou (segue sem ele): %s', e)
    try:
        conn = get_pubshow_db()
        try:
            for r in conn.execute(
                    "SELECT youtube_id, titulo, canal FROM pubshow_busca_videos WHERE "
                    + ' OR '.join(f"{c} LIKE '%{p}%'" for c in ('titulo', 'canal')
                                  for p in ('karaok', 'videok', 'videoqu', 'karaoqu', 'play%back', 'backing%track',
                                            'instrumental%letra', 'instrumental%lyric'))).fetchall():
                if _karaoke_texto(r['titulo'], r['canal']):
                    ids.add(r['youtube_id'])
        finally:
            conn.close()
    except Exception as e:
        log.warning('[PUBSHOW] 🎤 ids de karaokê do acervo vivo falharam (segue com o que tinha): %s', e)
        ids |= _KARAOKE_IDS['ids']
    _KARAOKE_IDS.update(t=agora, ids=frozenset(ids))
    return _KARAOKE_IDS['ids']


def _karaoke_video(titulo='', canal='', yid='', ids=None):
    """True = vídeo de karaokê, que só o cartão 🎤 pede."""
    return _karaoke_texto(titulo, canal) or (bool(yid) and yid in (_karaoke_ids() if ids is None else ids))


def _karaoke_sem_palavra(q):
    """O termo sem as palavras de karaokê ("Evidências Karaokê" → "evidencias"), pra busca de sempre."""
    return ' '.join(_KARAOKE_TIRA_RE.sub(' ', _yt_norm(q)).split())


def _msg_karaoke_so_cartao(b):
    """O aviso do pedido de sempre (grátis, ⚡, 👑) com vídeo de karaokê: o cartão 🎤 aceso, pausado ou o bar sem ele."""
    if not _K.ligado(b):
        return MSG_KARAOKE_DESLIGADO
    return MSG_KARAOKE_SO_CARTAO if _karaoke_cobranca(b) else MSG_KARAOKE_PAUSADO


def _yt_norm_canal(c):
    """'Legião Urbana - Topic' / 'ClassicoVEVO' / 'Zezo - Oficial' → nome do artista normalizado."""
    n = _yt_norm(c)
    n = re.sub(r'\s*\b(topic|oficial|official)$', '', n)
    return re.sub(r'vevo$', '', n).strip()


def _yt_views_txt(n):
    """112.519.286 → '113 mi de views' · 1.237.144.857 → '1,2 bi de views' · 45.300 → '45 mil views'"""
    if n >= 1_000_000_000:
        v, u = n / 1e9, 'bi de views'
    elif n >= 1_000_000:
        v, u = n / 1e6, 'mi de views'
    elif n >= 1_000:
        v, u = n / 1e3, 'mil views'
    else:
        return f'{n} views' if n else ''
    txt = f'{v:.1f}' if v < 9.95 else f'{v:.0f}'
    if txt.endswith('.0'):
        txt = txt[:-2]
    return f"{txt.replace('.', ',')} {u}"


def _yt_capitaliza(s):
    """Título TODO EM MAIÚSCULA ('NA HORA DA RAIVA') vira 'Na Hora da Raiva'; o resto fica como veio."""
    letras = [c for c in s if c.isalpha()]
    palavras = s.split(' ')
    if (len(letras) < 4 or sum(c.isupper() for c in letras) < 0.8 * len(letras)
            or sum(1 for w in palavras if any(c.isalpha() for c in w)) < 2):
        return s
    out = []
    for i, w in enumerate(palavras):
        if re.search(r'[\d/\.&\x00]', w):     # sigla e número ficam como vieram: AC/DC, R.E.M., 2pac
            out.append(w)
            continue
        lw = w.lower()
        out.append(lw if (i and lw in _YT_CONECT) else lw[:1].upper() + lw[1:])
    return ' '.join(out)


def _yt_canal_limpo(c):
    """'Legião Urbana - Topic' → 'Legião Urbana' · 'Zezo - Oficial' → 'Zezo' (nome pra mostrar)."""
    return re.sub(r'(?i)(\s*-\s*topic|\s*-?\s*oficial|\s*-?\s*official|vevo)$', '', (c or '').strip()).strip()


def _yt_titulo_limpo(titulo, canal_artista='', artistas=None):
    """'Pearl Jam - Black (Official Video) [HD]' → 'Black · Pearl Jam'. `canal_artista` = o canal, só quando ele é o
    próprio artista (selo oficial ou '- Topic'); `artistas` = {nome normalizado: nome} dos artistas da mesma busca.
    Sem saber quem é o artista, mantém a ordem e só tira o ruído. Máx. 80 letras (o mesmo corte do POST)."""
    t = re.sub(r'(^|\s)[@#][\w\.]+', ' ', (titulo or '').replace('\x00', ''))
    t = re.sub(r'[\*"“”]+', ' ', t)
    vivo = False
    guardados = []      # parêntese que fica: some do texto enquanto separa ("(Slane Castle - Meath, Ireland)")

    def _colchete(m):
        nonlocal vivo
        n = _yt_norm(m.group(1))
        if _YT_VIVO_RE.search(n):
            vivo = True
            return ' '
        if not n or _YT_RUIDO_RE.search(n):
            return ' '
        guardados.append(m.group(0))
        return f' \x00{len(guardados) - 1}\x00 '

    def _volta(s):
        return ' '.join(re.sub(r'\x00(\d+)\x00', lambda m: guardados[int(m.group(1))], s).split())

    t = ' '.join(_YT_BRK_RE.sub(_colchete, t).split()).strip(' -–—|·~:')
    sep = ' · ' if ' · ' in t else ' - '
    segs = [s.strip(' -–—|·~:') for s in _YT_SEP_RE.split(t)]
    segs = [s for s in segs if s]
    if not segs:
        return ' '.join((titulo or '').split())[:80]
    canal_artista = (canal_artista or '').replace('\x00', '')
    conhecidos = {k: str(v).replace('\x00', '') for k, v in (artistas or {}).items()}
    nc = _yt_norm_canal(canal_artista)
    if nc:
        conhecidos.setdefault(nc, _yt_canal_limpo(canal_artista))
    if len(segs) == 1 and ': ' in segs[0] and _yt_norm(segs[0].split(': ', 1)[0]) in conhecidos:
        segs = segs[0].split(': ', 1)          # "Metallica: One" → só quando a esquerda é o artista
    artista, musica, resto = '', '', []
    idx = next((i for i, s in enumerate(segs) if _yt_norm(s) in conhecidos), None)
    if idx is None and len(segs) > 1:
        n0 = f' {_yt_norm(segs[0])} '          # "Anitta, Mc Zaac & Maejor - Vai Malandra": a linha de crédito inteira
        if any(len(a) >= 4 and f' {a} ' in n0 for a in conhecidos):
            idx = 0
    if idx is not None:
        artista = segs[idx]
        resto = [s for i, s in enumerate(segs) if i != idx]
    elif len(segs) > 1:                        # "Paradinha - Anitta 16/06/2017 Centro de Eventos": começa com o artista
        for i, s in enumerate(segs[1:], 1):
            ns = _yt_norm(s)
            a = next((a for a in conhecidos if len(a) >= 4 and (ns == a or ns.startswith(a + ' '))), None)
            if a:
                artista, resto = conhecidos[a], [x for j, x in enumerate(segs) if j != i]
                break
    if artista:
        if not resto:
            return _volta(artista)[:80]
        musica = resto[0]
        extra = ''
        for s in resto[1:]:
            ns = _yt_norm(_volta(s))
            if _YT_VIVO_RE.search(ns):
                vivo = True
            elif not extra and ns and not _YT_RUIDO_RE.search(ns):
                extra = s                      # "Faroeste Caboclo | Globo de Ouro 1988"
        if extra and not vivo:
            musica = f'{musica} ({extra})'
    elif len(segs) == 1 and canal_artista:     # "Evidências" no canal oficial "Chitãozinho & Xororó"
        musica, artista = segs[0], _yt_canal_limpo(canal_artista)
    else:                                      # não sei quem é o artista: mantém a ordem, tira só o ruído
        extras = []
        for s in segs[2:]:
            ns = _yt_norm(_volta(s))
            if _YT_VIVO_RE.search(ns):
                vivo = True
            elif ns and not _YT_RUIDO_RE.search(ns):
                extras.append(s)
        musica = sep.join([_yt_capitaliza(s) for s in segs[:2]] + extras)
    musica = _volta(_yt_capitaliza(musica))
    artista = _volta(artista)
    if vivo and not _YT_VIVO_RE.search(_yt_norm(musica)):
        musica += ' (Ao Vivo)'
    if not artista:
        return musica[:80]
    if len(musica) + len(artista) + 3 > 80:
        musica = musica[:max(20, 76 - len(artista))].rstrip() + '…'
    return f'{musica} · {artista}'[:80]


def _yt_ranquear(lidos, q, top=YT_TOP, karaoke=False):
    """Os YT_TOP melhores pro celular: bate com o que digitou > oficial do artista > mais visto (só áudio no fim).
    Bar com estilo pede mais (top) pra sobrar 5 depois do filtro do estilo.
    🎤 29/10/26 (karaoke=True, modo karaokê): o contrário do normal: SÓ entra título com karaokê/playback/com letra/
    videokê (ou vídeo do acervo karaokê curado), e karaokê/playback/instrumental não cortam mais; "com letra" não vai
    pro fim. Desligado (o padrão), nada muda."""
    qn = _yt_norm(q)
    tokens = [w for w in qn.split() if w not in _YT_STOP and (len(w) >= 2 or w.isdigit())]
    fora_q = {m.group(0).replace(' ', '') for m in _YT_FORA_RE.finditer(qn)}
    audio_q = bool(_YT_AUDIO_RE.search(qn))
    _ids_ac = set()
    _ids_kv = frozenset() if karaoke else _karaoke_ids()   # 🎤 18/11/26: os ids de karaokê conhecidos, fora da busca de sempre
    if karaoke:
        # o canal de karaokê escreve "(Karaokê Version) (Cover)": no modo, cover com letra é exatamente o que se quer
        fora_q |= {'karaoke', 'playback', 'instrumental', 'backingtrack', 'cover', 'covers'}
        audio_q = True
        _ids_ac = _K.acervo_ids()
    artistas = {}
    for v in lidos:
        if v['oficial'] or v['topic']:
            a = _yt_norm_canal(v['canal'])
            if a:
                artistas.setdefault(a, _yt_canal_limpo(v['canal']))
    cands = []
    for v in lidos:
        if v['ao_vivo'] or v['shorts'] or not (YT_DUR_MIN_SEG <= v['dur'] <= YT_DUR_MAX_SEG):
            continue
        tn = _yt_norm(v['titulo'])
        if karaoke and not _K.titulo_ok(v['titulo'], v['id'], _ids_ac):
            continue                           # 🎤 karaokê: o clipe sem letra fica fora
        if not karaoke and _karaoke_video(v['titulo'], v['canal'], v['id'], _ids_kv):
            continue                           # 🎤 18/11/26: karaokê só pelo cartão 🎤 (nem digitando "karaoke")
        if ({m.group(0).replace(' ', '') for m in _YT_FORA_RE.finditer(tn)} - fora_q
                and not (karaoke and v['id'] in _ids_ac)):   # 🎤 o acervo karaokê curado já foi conferido a mão
            continue
        so_audio = v['topic'] or not v['publicado'] or (not audio_q and bool(_YT_AUDIO_RE.search(tn)))
        palavras = (tn + ' ' + _yt_norm(v['canal'])).split()
        bate = sum(1 for t in tokens if any(p.startswith(t) for p in palavras))
        cands.append((so_audio, -bate, not v['oficial'], -v['views'], len(cands), v))
        if len(cands) >= YT_JANELA:
            break
    cands.sort(key=lambda c: c[:5])
    out = []
    for so_audio, _b, _o, _v, _i, v in cands:
        dono = v['canal'] if (v['oficial'] or v['topic']) else ''
        limpo = _yt_titulo_limpo(v['titulo'], dono, artistas)
        chave = _yt_norm(limpo)
        if any(o['_chave'] == chave and abs(o['dur_seg'] - v['dur']) <= 2 for o in out):
            continue                           # o mesmo clipe repostado em outro canal
        out.append({
            'id': v['id'], 'titulo': limpo, 'titulo_original': v['titulo'][:100], 'canal': v['canal'][:40],
            'duracao': v['dur_txt'], 'dur_seg': v['dur'],
            'thumb': f"https://i.ytimg.com/vi/{v['id']}/hqdefault.jpg",
            'views': v['views'], 'views_txt': _yt_views_txt(v['views']),
            'oficial': bool(v['oficial']), 'so_audio': bool(so_audio), '_chave': chave,
        })
        if len(out) >= top:
            break
    for o in out:
        o.pop('_chave', None)
    if karaoke:
        # 🎤 o título que o celular e a TV mostram, sem "Karaokê Playback"/"(Com Letra)" (acervo: "Música · Artista")
        _pid = _K.acervo_por_id()
        for o in out:
            o['titulo'] = _K.titulo_limpo(o['titulo'], o['id'], _pid)
    return out


# ── 🔎 Busca livre pela API OFICIAL (26/10/26, pacote B "busca oficial") ─────────────────────────────────────────────
# Antes a busca lia a busca interna do site (proibido nas Developer Policies de 15/10/26: III.E.6 "scrape" e III.I.14
# "use any technology other than YouTube API Services"; e frágil: o IP do servidor podia ser bloqueado no meio da noite).
# Agora: YouTube Data API v3 (search.list + videos.list) com a chave da env YOUTUBE_API_KEY, mandada no cabeçalho
# x-goog-api-key (nunca na URL: erro de rede não grava a chave no log). Cota (determine_quota_cost, conferido 26/10/26):
# o search.list tem balde próprio de 100 chamadas/dia, o videos.list custa 1 unidade dos 10.000/dia e tudo zera à
# meia-noite do horário do Pacífico. Cada busca, do grátis pro pago:
#   1) local: acervo do bar + acervo vivo (_busca_local, 28/10/26)  2) cache em memória (10 min)  3) cache no banco
#   (25 dias)  4) API (1 da cota)
# Sem chave, ou com o dia no teto (PUBSHOW_BUSCA_TETO, padrão 90 das 100): "busca indisponível" (503 'youtube_fora')
# e o celular fica na lista do bar. NUNCA volta pra busca interna.
YT_API = 'https://www.googleapis.com/youtube/v3'
YT_BUSCA_COTA_DIA = 100              # balde do search.list: chamadas por dia (padrão da Google)
YT_BUSCA_TETO_PADRAO = 97            # 28/10/26: era 90 · para antes: sobra margem pro SaaS Admin e pra conta do dia fechar certa
# 27/10/26 (pente fino S1): a cota é uma só pra todos os bares. Um token (o do QR da mesa, ou um bar recém-cadastrado)
# não pode gastar o dia de todo mundo: teto por BAR no dia (env PUBSHOW_BUSCA_TETO_BAR) e por celular (IP) a cada
# 10 min. Os dois só contam a busca que vai pra API: acervo e cache não gastam nada.
YT_BUSCA_TETO_BAR_PADRAO = 97        # 28/10/26 (Garage sem busca às 22h29, ~400 pedidos na noite): era 40; o bar usa o dia todo
YT_BUSCA_MAX_IP, YT_BUSCA_JANELA_IP = 60, 10 * 60   # 28/10/26: era 15 (o Wi-Fi do bar inteiro) · IP folgado: no Wi-Fi do bar todos dividem o mesmo IP
YT_BUSCA_CACHE_DIAS = 25             # 28/10/26: era 7; a regra do Google deixa guardar até 30 dias (III.E.4.c)
YT_BUSCA_MAX_RESULT = 50             # o search.list custa o mesmo pra 5 ou 50 (28/10/26: era 20; 15 cards + o filtro do estilo)
# 28/10/26 (pacote "busca solta" v2, Diogo: "liberar mais música, diminuir as amarras"; o povo não aperta botão):
# B7 acervo vivo: todo vídeo que a API devolveu fica 25 dias numa tabela (pubshow_busca_videos + o índice das palavras)
# e a busca procura PRIMEIRO no local (acervo do bar + acervo vivo, os mesmos filtros e o mesmo ranking da API).
# ≥ YT_LOCAL_BASTA cards no local = nem gasta o Google; menos = junta com o Google; Google fora = responde o local.
# B2: saiu a regra "≥ 3 do acervo do bar" (YT_ACERVO_BASTA / env PUBSHOW_BUSCA_ACERVO).
YT_LOCAL_BASTA = 15                  # env PUBSHOW_BUSCA_LOCAL muda o número (0 = sempre tenta o Google; o local só junta)
# B3: o teto cheio do bar (YT_BUSCA_TETO_BAR_PADRAO) só vale pro bar com PIX pago de verdade nos últimos 14 dias; o
# resto (teste, recém-criado, abandonado) fica com 15 por dia (env PUBSHOW_BUSCA_TETO_TESTE). Por celular (IP#cid do
# jk_cid): 5 a cada 15 min (31/10/26); o de IP puro (YT_BUSCA_MAX_IP) segue 60. Só conta a busca que vai pro Google.
YT_BUSCA_TETO_TESTE_PADRAO, YT_BUSCA_PAGOU_DIAS = 15, 14
# 31/10/26 (sex 30/10 às 21h15 o Garage ficou sem busca nova: "A busca de hoje lotou"; Diogo: "pode setar 12 a 15
# minutos, pq se quiser pesquisar que pague o pula delay"): por celular, 5 buscas no Google a cada 15 min, numa janela
# PRÓPRIA (era 15 a cada 10 min, na janela do IP). Env PUBSHOW_BUSCA_MAX_CEL (0 = o celular não vai ao Google) e
# PUBSHOW_BUSCA_JANELA_CEL_MIN (minutos); valor ruim = o padrão. A casa (acervo do bar + acervo vivo) não conta.
YT_BUSCA_MAX_CEL, YT_BUSCA_JANELA_CEL = 5, 15 * 60
# B9 (28/10/26): bar COM estilo ranqueia no máximo 10 candidatos antes do filtro (como era antes do hotfix: 5 * 2); os
# do fim são upload de canal qualquer, de artista que o classificador não conhece, e "desconhecido passa" (Rock via Gusttavo)
YT_TOP_ESTILO = 10
_CID_RE = re.compile(r'[A-Za-z0-9_-]{8,40}')
_YT_ISO_RE = re.compile(r'P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)(?:\.\d+)?S)?)?')


class _BuscaIndisponivel(Exception):
    """A busca livre não roda agora: 'sem_chave' (YOUTUBE_API_KEY vazia) ou 'cota' (o dia chegou no teto)."""


def _busca_teto():
    try:
        return max(0, min(YT_BUSCA_COTA_DIA, int(os.environ.get('PUBSHOW_BUSCA_TETO') or YT_BUSCA_TETO_PADRAO)))
    except ValueError:
        return YT_BUSCA_TETO_PADRAO


def _busca_max_cel():
    """31/10/26: quantas buscas no Google cada celular faz na janela dele (env PUBSHOW_BUSCA_MAX_CEL, padrão 5)."""
    try:
        return max(0, int(os.environ.get('PUBSHOW_BUSCA_MAX_CEL') or YT_BUSCA_MAX_CEL))
    except ValueError:
        return YT_BUSCA_MAX_CEL


def _busca_janela_cel():
    """31/10/26: a janela do celular, em segundos (env PUBSHOW_BUSCA_JANELA_CEL_MIN em minutos, padrão 15). Zero,
    negativo ou texto = o padrão (janela de 0 min soltaria o celular)."""
    try:
        m = int(os.environ.get('PUBSHOW_BUSCA_JANELA_CEL_MIN') or 0)
    except ValueError:
        m = 0
    return m * 60 if m > 0 else YT_BUSCA_JANELA_CEL


def _dia_pacifico(agora_utc=None):
    """'AAAA-MM-DD' no horário do Pacífico: a cota da Google zera à meia-noite de lá = 04h de Brasília no horário de
    verão dos EUA (do 2º domingo de março ao 1º domingo de novembro, às 2h) e 05h no resto do ano. Calculado aqui,
    sem depender do tzdata do servidor."""
    u = agora_utc or datetime.utcnow()
    mar, nov = datetime(u.year, 3, 8), datetime(u.year, 11, 1)
    ini = mar + timedelta(days=(6 - mar.weekday()) % 7, hours=10)    # 2h PST = 10h UTC
    fim = nov + timedelta(days=(6 - nov.weekday()) % 7, hours=9)     # 2h PDT = 9h UTC
    return (u - timedelta(hours=7 if ini <= u < fim else 8)).strftime('%Y-%m-%d')


def _busca_cota_hoje(conn=None):
    """Quantas buscas da API oficial já saíram hoje (dia do Pacífico), somando o celular e o SaaS Admin."""
    fechar = conn is None
    conn = conn or get_pubshow_db()
    try:
        r = conn.execute('SELECT buscas FROM pubshow_busca_cota WHERE dia=?', (_dia_pacifico(),)).fetchone()
        return int(r[0] or 0) if r else 0
    except Exception:
        return 0
    finally:
        if fechar:
            conn.close()


def _busca_teto_bar():
    try:
        return max(0, int(os.environ.get('PUBSHOW_BUSCA_TETO_BAR') or YT_BUSCA_TETO_BAR_PADRAO))
    except ValueError:
        return YT_BUSCA_TETO_BAR_PADRAO


def _bar_pagou_pix(conn, bid, dias=YT_BUSCA_PAGOU_DIAS):
    """28/10/26 (B3): o bar teve PIX pago DE VERDADE nos últimos `dias` dias: pedido com cobrança no Asaas ou na ponte
    Efí e pago_em da confirmação (a mesma prova do 💸 Repasses: _repasse_where_pago) ou cobrança do split Efí paga.
    'Já paguei', balcão e pedido grátis não contam. NÃO usa plano_ativo: o Garage pode estar sem assinatura ativa."""
    corte = f'-{int(dias)} days'
    w, wp = _repasse_where_pago(STATUS_PAGOS)
    if conn.execute(f"SELECT 1 FROM pubshow_pedidos WHERE business_id=? AND {w} AND pago_em >= datetime('now', ?) "
                    "LIMIT 1", [bid, *wp, corte]).fetchone():
        return True
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pubshow_pay_cobrancas'").fetchone():
        return bool(conn.execute("SELECT 1 FROM pubshow_pay_cobrancas WHERE business_id=? AND status='paga' "
                                 "AND COALESCE(estornar,0)=0 AND pago_em >= datetime('now', ?) LIMIT 1", (bid, corte)).fetchone())
    return False


def _busca_teto_do_bar(bid, conn=None, karaoke=False):
    """28/10/26 (B3): teto do BAR no dia. PIX pago em 14 dias → o dia todo (_busca_teto_bar, env
    PUBSHOW_BUSCA_TETO_BAR); sem → env PUBSHOW_BUSCA_TETO_TESTE (padrão 15), nunca acima do cheio. Erro na conta = o
    teto cheio (erro nosso nunca prende o bar que paga).
    🎤 09/11/26 (V2b): karaoke=True = a busca do cartão 🎤 (/api/buscar?karaoke=1), com teto próprio. A busca normal de
    um bar com o modo ligado volta a ter o teto de sempre (antes o bar inteiro caía pra 8 por dia)."""
    cheio = _busca_teto_bar()
    try:
        teste = max(0, int(os.environ.get('PUBSHOW_BUSCA_TETO_TESTE') or YT_BUSCA_TETO_TESTE_PADRAO))
    except ValueError:
        teste = YT_BUSCA_TETO_TESTE_PADRAO
    fechar = conn is None
    conn = conn or get_pubshow_db()
    try:
        # 🎤 29/10/26: a busca do karaokê tem teto PRÓPRIO (PUBSHOW_KARAOKE_TETO, padrão 8), pago ou não: a cota do dia
        # é uma só pra todos os bares e a do Garage é sagrada. Com o balde do dia em PUBSHOW_KARAOKE_COTA_MAX (60), o
        # karaokê não vai mais no Google (teto 0 = "lotou": o celular mostra o acervo). Acervo e cache vêm antes.
        # 09/11/26 (V2b): vale só pra busca do cartão 🎤 (karaoke=True), não pro bar inteiro
        if karaoke:
            if _busca_cota_hoje(conn) >= _K.cota_max():
                return 0
            return min(cheio, _K.teto())
        return cheio if _bar_pagou_pix(conn, bid) else min(cheio, teste)
    except Exception as e:
        log.warning('[PUBSHOW] teto da busca do bar %s: conta do PIX falhou (teto cheio): %s', bid, e)
        return cheio
    finally:
        if fechar:
            conn.close()


def _busca_cota_reservar(teto=None, bid=None, karaoke=False):
    """Reserva 1 busca da cota de hoje (1 UPDATE só: 2 celulares juntos não passam do teto). False = no teto.
    27/10/26 (pente fino S1): com o bid, reserva também 1 do teto do BAR no dia, na mesma tabela (linha 'dia#bar<id>',
    que a conta do dia não lê) e na mesma transação: o bar no teto levanta _BuscaIndisponivel('cota_bar'), e o dia no
    teto desfaz a reserva do bar.
    🎤 09/11/26 (V2b): karaoke=True = a busca do cartão 🎤: o teto dela mora numa linha própria ('dia#kbar<id>') e não
    gasta o teto da busca normal do bar (nem a normal gasta o dela)."""
    teto = _busca_teto() if teto is None else teto
    dia = _dia_pacifico()
    conn = get_pubshow_db()
    try:
        if bid is not None:
            dia_bar = f'{dia}#{"kbar" if karaoke else "bar"}{int(bid)}'
            teto_bar = _busca_teto_do_bar(bid, conn, karaoke=karaoke)   # 28/10/26 (B3): cheio só com PIX pago em 14 dias
            conn.execute('INSERT OR IGNORE INTO pubshow_busca_cota (dia, buscas) VALUES (?, 0)', (dia_bar,))
            if conn.execute('UPDATE pubshow_busca_cota SET buscas=buscas+1 WHERE dia=? AND buscas<?',
                            (dia_bar, teto_bar)).rowcount != 1:
                conn.rollback()
                raise _BuscaIndisponivel('cota_bar')
        conn.execute('INSERT OR IGNORE INTO pubshow_busca_cota (dia, buscas) VALUES (?, 0)', (dia,))
        ok = conn.execute('UPDATE pubshow_busca_cota SET buscas=buscas+1 WHERE dia=? AND buscas<?',
                          (dia, teto)).rowcount == 1
        if ok:
            conn.commit()
        else:
            conn.rollback()
        return ok
    finally:
        conn.close()


def _busca_cota_esgotou():
    """A Google respondeu quotaExceeded: a busca livre fica fora até a cota zerar (meia-noite do Pacífico)."""
    dia = _dia_pacifico()
    conn = get_pubshow_db()
    try:
        conn.execute('INSERT OR IGNORE INTO pubshow_busca_cota (dia, buscas) VALUES (?, 0)', (dia,))
        conn.execute('UPDATE pubshow_busca_cota SET buscas=MAX(buscas, ?) WHERE dia=?', (YT_BUSCA_COTA_DIA, dia))
        conn.commit()
    finally:
        conn.close()


def _busca_cache_ler(chave):
    """Os vídeos que a API devolveu pra este termo nos últimos 7 dias (None = não tem)."""
    import json as _json
    conn = get_pubshow_db()
    try:
        r = conn.execute("SELECT lidos FROM pubshow_busca_cache WHERE termo=? AND criado_em >= datetime('now', ?)",
                         (chave, f'-{YT_BUSCA_CACHE_DIAS} days')).fetchone()
    finally:
        conn.close()
    try:
        lidos = _json.loads(r[0]) if r else None
    except Exception:
        return None
    return lidos if isinstance(lidos, list) else None


def _busca_cache_gravar(chave, lidos):
    import json as _json
    conn = get_pubshow_db()
    try:
        conn.execute("INSERT OR REPLACE INTO pubshow_busca_cache (termo, lidos, criado_em) VALUES (?, ?, datetime('now'))",
                     (chave, _json.dumps(lidos, ensure_ascii=False)))
        conn.execute("DELETE FROM pubshow_busca_cache WHERE criado_em < datetime('now', ?)",
                     (f'-{YT_BUSCA_CACHE_DIAS} days',))
        conn.commit()
    finally:
        conn.close()


def _busca_cache_apagar(chave):
    conn = get_pubshow_db()
    try:
        conn.execute('DELETE FROM pubshow_busca_cache WHERE termo=?', (chave,))
        conn.commit()
    finally:
        conn.close()


def _busca_tokens(q):
    """As palavras que a busca procura (a regra do acervo, 26/10/26): sem 'de', 'a', 'musica'...; 1 letra só se for número."""
    return list(dict.fromkeys(w for w in _yt_norm(q).split()
                              if w not in _YT_STOP and (len(w) >= 2 or w.isdigit())))[:10]


def _busca_vivo_gravar(lidos):
    """28/10/26 (B7): os vídeos que a API ACABOU de devolver entram no acervo vivo: 1 linha por youtube_id (o mesmo de
    novo só atualiza e renova o visto_em: 2 celulares juntos nunca duplicam) + as palavras do título e do canal. Uma
    transação curta; aproveita e apaga o que passou de YT_BUSCA_CACHE_DIAS (25; o Google deixa até 30)."""
    linhas = {}
    for v in lidos or []:
        vid = str(v.get('id') or '')
        if _YID_RE.fullmatch(vid) and v.get('titulo'):
            linhas[vid] = v
    conn = get_pubshow_db()
    try:
        velhos = [r[0] for r in conn.execute(
            "SELECT youtube_id FROM pubshow_busca_videos WHERE visto_em < datetime('now', ?) LIMIT 2000",
            (f'-{YT_BUSCA_CACHE_DIAS} days',))]
        ids = list(linhas) + velhos
        for i in range(0, len(ids), 400):
            parte = ids[i:i + 400]
            ph = ','.join('?' * len(parte))
            conn.execute(f'DELETE FROM pubshow_busca_palavras WHERE youtube_id IN ({ph})', parte)
            conn.execute(f'DELETE FROM pubshow_busca_videos WHERE youtube_id IN ({ph})', parte)
        for vid, v in linhas.items():
            texto = _yt_norm(f"{v.get('titulo') or ''} {v.get('canal') or ''}")
            conn.execute('INSERT INTO pubshow_busca_videos (youtube_id, titulo, canal, texto, dur, views, oficial, topic,'
                         " publicado, ao_vivo, shorts, visto_em) VALUES (?,?,?,?,?,?,?,?,?,?,?, datetime('now'))",
                         (vid, str(v['titulo'])[:200], str(v.get('canal') or '')[:100], texto[:400],
                          int(v.get('dur') or 0), int(v.get('views') or 0), int(bool(v.get('oficial'))),
                          int(bool(v.get('topic'))), int(bool(v.get('publicado'))), int(bool(v.get('ao_vivo'))),
                          int(bool(v.get('shorts')))))
            conn.executemany('INSERT OR IGNORE INTO pubshow_busca_palavras (palavra, youtube_id) VALUES (?, ?)',
                             [(p, vid) for p in set(texto.split()) if p not in _YT_STOP and (len(p) >= 2 or p.isdigit())])
        conn.commit()
    finally:
        conn.close()


def _busca_vivo_ler(q, limite=200):
    """28/10/26 (B7): os vídeos do acervo vivo (≤ 25 dias) em que CADA palavra digitada é começo de uma palavra do
    título ou do canal (a regra do acervo do bar). Pelo índice das palavras (faixa 'pal' ≤ x < 'pal{'), com LIMIT:
    nada de varrer JSON. Já sai sem ao vivo, Shorts e fora de 1–10 min; o resto dos filtros é o do ranking da API."""
    tokens = _busca_tokens(q)
    if not tokens:
        return []
    sub = ' AND '.join(['youtube_id IN (SELECT youtube_id FROM pubshow_busca_palavras WHERE palavra >= ? AND palavra < ?)']
                       * len(tokens))
    conn = get_pubshow_db()
    try:
        rows = conn.execute(
            f"""SELECT youtube_id, titulo, canal, dur, views, oficial, topic, publicado, ao_vivo, shorts
                FROM pubshow_busca_videos
                WHERE visto_em >= datetime('now', ?) AND ao_vivo=0 AND shorts=0 AND dur BETWEEN ? AND ? AND {sub}
                ORDER BY views DESC LIMIT ?""",
            [f'-{YT_BUSCA_CACHE_DIAS} days', YT_DUR_MIN_SEG, YT_DUR_MAX_SEG,
             *[x for t in tokens for x in (t, t + '{')], int(limite)]).fetchall()
    finally:
        conn.close()
    return [{'id': r['youtube_id'], 'titulo': r['titulo'], 'canal': r['canal'], 'dur': int(r['dur'] or 0),
             'dur_txt': _yt_dur_txt(int(r['dur'] or 0)), 'views': int(r['views'] or 0), 'oficial': bool(r['oficial']),
             'topic': bool(r['topic']), 'publicado': bool(r['publicado']), 'ao_vivo': bool(r['ao_vivo']),
             'shorts': bool(r['shorts'])} for r in rows]


def _busca_vivo_resumo():
    """B8 (SaaS Admin): quantas músicas o acervo vivo tem (25 dias) e quantas buscas de hoje saíram só do local."""
    conn = get_pubshow_db()
    try:
        n = conn.execute("SELECT COUNT(*) FROM pubshow_busca_videos WHERE visto_em >= datetime('now', ?)",
                         (f'-{YT_BUSCA_CACHE_DIAS} days',)).fetchone()[0]
        r = conn.execute('SELECT buscas FROM pubshow_busca_cota WHERE dia=?', (f'{_dia_pacifico()}#local',)).fetchone()
        return {'n': int(n or 0), 'local_hoje': int(r[0] or 0) if r else 0}
    except Exception:
        return None
    finally:
        conn.close()


def _busca_local_contar():
    """B8: +1 na linha 'dia#local' da tabela da cota (a conta do dia só lê a linha 'dia': não mistura)."""
    try:
        conn = get_pubshow_db()
        try:
            dia = f'{_dia_pacifico()}#local'
            conn.execute('INSERT OR IGNORE INTO pubshow_busca_cota (dia, buscas) VALUES (?, 0)', (dia,))
            conn.execute('UPDATE pubshow_busca_cota SET buscas=buscas+1 WHERE dia=?', (dia,))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        log.warning('[PUBSHOW] contador da busca local falhou: %s', e)


def _yt_iso_seg(iso):
    """'PT4M41S' → 281 · 'PT1H26M37S' → 5197 · 'P0D' (ao vivo) → 0"""
    m = _YT_ISO_RE.fullmatch(str(iso or '').strip())
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _yt_dur_txt(seg):
    """281 → '4:41' · 5197 → '1:26:37' · 0 → '' (ao vivo)"""
    if not seg:
        return ''
    h, r = divmod(int(seg), 3600)
    return f'{h}:{r // 60:02d}:{r % 60:02d}' if h else f'{r // 60}:{r % 60:02d}'


def _yt_api_get(rota, params, api_key):
    return _requests.get(f'{YT_API}/{rota}', params=params, timeout=5,   # 1 worker: busca travada segura a TV junto
                         headers={'x-goog-api-key': api_key, 'Accept': 'application/json'})


def _yt_api_motivo(r):
    """O 'reason' do erro da API ('quotaExceeded', 'keyInvalid'...), '' se não veio."""
    try:
        return str((((r.json() or {}).get('error') or {}).get('errors') or [{}])[0].get('reason') or '')
    except Exception:
        return ''


def _yt_api_conferir(r):
    """Resposta da API que não é 200 vira erro (sem a chave na mensagem). Só a cota do DIA (quotaExceeded) trava o
    dia; o rateLimitExceeded (muitas por segundo) é passageiro: a próxima busca tenta de novo (revisão 26/10)."""
    if r.status_code == 200:
        return
    motivo = _yt_api_motivo(r)
    if r.status_code == 403 and motivo in ('quotaExceeded', 'dailyLimitExceeded'):
        _busca_cota_esgotou()
        raise _BuscaIndisponivel('cota')
    raise RuntimeError(f'API oficial HTTP {r.status_code} {motivo}'.strip())


def _yt_api_ler(itens, detalhes):
    """Os vídeos do search.list + videos.list no MESMO formato que o ranking sempre usou, na ordem da API. Fica fora:
    o que não é vídeo, privado/removido (sumiu do videos.list), sem embed, bloqueado no Brasil."""
    import html as _html
    out = []
    for it in itens if isinstance(itens, list) else []:
        try:
            vid = str((it.get('id') or {}).get('videoId') or '')
            sn = it.get('snippet') or {}
            titulo = _html.unescape(str(sn.get('title') or '')).strip()      # a API devolve '&amp;' e '&#39;'
            d = detalhes.get(vid)
            if not (_YID_RE.fullmatch(vid) and titulo and isinstance(d, dict)):
                continue
            st, cd = d.get('status') or {}, d.get('contentDetails') or {}
            if st.get('embeddable') is False or (st.get('privacyStatus') or 'public') != 'public':
                continue
            rr = cd.get('regionRestriction') or {}
            if 'BR' in (rr.get('blocked') or []) or ('allowed' in rr and 'BR' not in (rr.get('allowed') or [])):
                continue
            canal = _html.unescape(str(sn.get('channelTitle') or '')).strip()
            seg = _yt_iso_seg(cd.get('duration'))
            vivo = str(sn.get('liveBroadcastContent') or 'none') in ('live', 'upcoming')
            views = int(re.sub(r'\D', '', str((d.get('statistics') or {}).get('viewCount') or ''))[:15] or 0)
            nc, artista_canal = _yt_norm(canal), _yt_norm_canal(canal)
            seg1 = _YT_SEP_RE.split(titulo)
            out.append({
                'id': vid, 'titulo': titulo, 'canal': canal, 'dur': seg, 'dur_txt': _yt_dur_txt(seg), 'views': views,
                # a API não tem o selo de artista: canal VEVO/oficial, ou o canal é o artista que abre o título
                'oficial': (nc.endswith('vevo') or nc.endswith((' oficial', ' official'))
                            or (len(seg1) > 1 and bool(artista_canal) and _yt_norm(seg1[0]) == artista_canal)),
                'topic': nc.endswith(' topic'),
                'publicado': not nc.endswith(' topic'),   # "- Topic" = só o áudio com a capa do disco
                'ao_vivo': vivo or not seg,
                'shorts': '#short' in (titulo + ' ' + str(sn.get('description') or '')).lower(),
            })
        except Exception:
            continue
    return out


def _busca_chave(q):
    """O termo do cache: sem acento, minúsculo, espaços limpos. Termo sem letra latina (só emoji, coreano...) fica como
    foi digitado (minúsculo), senão viraria '' e todos dividiriam o mesmo resultado (revisão 26/10)."""
    return _yt_norm(q) or ' '.join(str(q or '').lower().split())


def _yt_buscar_oficial(q, bid=None, ip=None, cid=None, karaoke=False):
    """Vídeos da busca livre (formato do ranking). Grátis primeiro: cache em memória (10 min) e no banco (7 dias); só
    então a API oficial, gastando 1 busca da cota do dia (e, com bid/ip, do teto do bar e do celular: 27/10/26, S1).
    28/10/26 (B3): com o cid (jk_cid do celular), teto também por IP#cid (YT_BUSCA_MAX_CEL); (B7) a resposta da API
    entra no acervo vivo.
    Levanta _BuscaIndisponivel (sem chave / cota / teto) ou outro erro (rede, resposta esquisita): o /api/buscar
    responde 503 e o celular fica na lista do bar."""
    chave = _busca_chave(q)
    agora = _time.time()
    hit = _YT_CACHE.get(chave)
    if hit and agora - hit[0] < _YT_CACHE_SEG:
        _yt_lembrar_duracao(hit[1])
        return hit[1]
    lidos = _busca_cache_ler(chave)
    if lidos is None:
        api_key = (os.environ.get('YOUTUBE_API_KEY') or '').strip()
        if not api_key:
            raise _BuscaIndisponivel('sem_chave')
        _rl_ip = 'busca_api_ip:' + ip if ip else None
        if _rl_ip and _rl_bloqueado(_rl_ip, max_n=YT_BUSCA_MAX_IP, janela=YT_BUSCA_JANELA_IP):
            raise _BuscaIndisponivel('teto_celular')
        _rl_cel = f'busca_api_cel:{ip or ""}#{cid}' if cid else None   # 28/10/26 (B3): o celular, não o Wi-Fi
        # 31/10/26: 5 a cada 15 min por celular, na janela dele (era 15 na janela do IP, de 10 min)
        if _rl_cel and _rl_bloqueado(_rl_cel, max_n=_busca_max_cel(), janela=_busca_janela_cel()):
            raise _BuscaIndisponivel('teto_celular')
        if not _busca_cota_reservar(bid=bid, karaoke=karaoke):   # 🎤 09/11/26 (V2b): o teto do cartão 🎤 é outro
            raise _BuscaIndisponivel('cota')
        if _rl_ip:
            _rl_falhou(_rl_ip)
        if _rl_cel:
            _rl_falhou(_rl_cel)
        r = _yt_api_get('search', {'part': 'snippet', 'type': 'video', 'q': q, 'maxResults': YT_BUSCA_MAX_RESULT,
                                   'regionCode': 'BR', 'relevanceLanguage': 'pt', 'videoEmbeddable': 'true',
                                   'videoSyndicated': 'true'}, api_key)
        _yt_api_conferir(r)
        itens = (r.json() or {}).get('items') or []
        itens = itens if isinstance(itens, list) else []
        ids = list(dict.fromkeys(str((i.get('id') or {}).get('videoId') or '') for i in itens if isinstance(i, dict)))
        ids = [i for i in ids if _YID_RE.fullmatch(i)][:50]
        detalhes = {}
        if ids:   # duração, embed, Brasil e views: 1 unidade do balde de 10.000 (não do das buscas)
            r2 = _yt_api_get('videos', {'part': 'contentDetails,status,statistics', 'id': ','.join(ids),
                                        'maxResults': 50}, api_key)
            _yt_api_conferir(r2)
            detalhes = {str(d.get('id')): d for d in ((r2.json() or {}).get('items') or []) if isinstance(d, dict)}
        lidos = _yt_api_ler([i for i in itens if isinstance(i, dict)], detalhes)
        _busca_cache_gravar(chave, lidos)   # vazio também: o mesmo termo não gasta de novo
        try:   # 28/10/26 (B7): a próxima busca parecida (outras palavras do mesmo artista) sai do local
            _busca_vivo_gravar(lidos)
        except Exception as e:   # nunca derruba a busca que já gastou a cota
            log.warning('[PUBSHOW] acervo vivo: gravar falhou: %s', e)
    _yt_lembrar_duracao(lidos)
    if len(_YT_CACHE) >= _YT_CACHE_MAX:
        for k in sorted(_YT_CACHE, key=lambda k: _YT_CACHE[k][0])[:_YT_CACHE_MAX // 4]:
            _YT_CACHE.pop(k, None)
    _YT_CACHE[chave] = (agora, lidos)
    return lidos


def _acervo_bate(b, q):
    """Cards do ACERVO do bar que batem com o termo (26/10/26): cada palavra digitada (sem 'de', 'a', 'musica'...) é
    começo de uma palavra do título ou do artista. Só acervo curado e ativo, nos estilos do bar, sem bloqueado, sem
    'Não tocar aqui' e sem música de mais de 10 min. 28/10/26 (B2): saiu o "≥ 3 = nem gasta a cota" (era
    _acervo_basta); agora estes são os primeiros do LOCAL (_busca_local) e vale o YT_LOCAL_BASTA."""
    import json as _json
    tokens = _busca_tokens(q)
    if not tokens or not b:
        return []
    try:
        gen = _json.loads(b.get('generos_jukebox') or 'null')
        gen = _sem_country_legado([g for g in gen if isinstance(g, str)], b) if isinstance(gen, list) else None
        gen = _cats_dos_temas(gen)   # 14/12/26 (fatia 2): 🌎/🎉 → as categorias do pacote
    except Exception:
        gen = None
    sql = ("SELECT youtube_id, titulo, artista, duracao_seg, views_milhoes FROM pubshow_videos "
           "WHERE ativo=1 AND COALESCE(subcategoria, '') <> 'pedido_publico'")
    if gen:
        sql += f" AND categoria IN ({','.join('?' * len(gen))})"
    conn = get_pubshow_db()
    try:
        rows = conn.execute(sql, tuple(gen or ())).fetchall()
    finally:
        conn.close()
    banidos, nt = set(_videos_bloqueados(b)), _artistas_bloqueados(b)
    bate, vistos = [], set()
    for r in rows:
        yid = r['youtube_id']
        if (not _yid_ok(yid) or yid in banidos or yid in vistos or int(r['duracao_seg'] or 0) > YT_DUR_MAX_SEG
                or _karaoke_video(r['titulo'], r['artista'], yid)):   # 🎤 18/11/26: karaokê só pelo cartão 🎤
            continue
        pt, pa = _yt_norm(r['titulo']).split(), _yt_norm(r['artista']).split()
        no_tit = {t for t in tokens if any(p.startswith(t) for p in pt)}
        no_art = {t for t in tokens if any(p.startswith(t) for p in pa)}
        if len(no_tit | no_art) < len(tokens) or (nt and _nao_toca(nt, r['titulo'], r['artista'])):
            continue
        vistos.add(yid)
        bate.append(r)
    bate.sort(key=lambda r: -(r['views_milhoes'] or 0))
    return [{'id': r['youtube_id'], 'titulo': (r['titulo'] or '')[:80], 'titulo_original': (r['titulo'] or '')[:100],
             'canal': (r['artista'] or '')[:40], 'duracao': _yt_dur_txt(int(r['duracao_seg'] or 0)),
             'dur_seg': int(r['duracao_seg'] or 0), 'thumb': f"https://i.ytimg.com/vi/{r['youtube_id']}/hqdefault.jpg",
             'views': 0, 'views_txt': '', 'oficial': False, 'so_audio': False, 'acervo': True}
            for r in bate[:YT_TOP]]


def _yt_lembrar_duracao(lidos):
    """Guarda a duração de TODO vídeo que a busca leu (até os longos e os ao vivo, que nem viram card)."""
    for v in lidos:
        seg = _YT_SEG_AO_VIVO if v.get('ao_vivo') else int(v.get('dur') or 0)
        if seg > 0:
            _YT_DURACAO.pop(v['id'], None)
            _YT_DURACAO[v['id']] = seg
    if len(_YT_DURACAO) > _YT_DURACAO_MAX:
        for k in list(_YT_DURACAO)[:len(_YT_DURACAO) - _YT_DURACAO_MAX + 500]:
            _YT_DURACAO.pop(k, None)


def _duracoes_conhecidas(ids, conn=None):
    """{youtube_id: segundos ou None}. Ordem: acervo curado > o que a busca do YouTube leu > pedido antigo que entrou
    no acervo com duração real (o 'pedido_publico' antigo grava 180 fixo: isso não vale como duração)."""
    ids = [i for i in dict.fromkeys(ids) if i]
    out = {i: None for i in ids}
    if not ids:
        return out
    fechar = conn is None
    conn = conn or get_pubshow_db()
    try:
        acervo = {r['youtube_id']: r for r in conn.execute(
            f"SELECT youtube_id, duracao_seg, subcategoria FROM pubshow_videos WHERE youtube_id IN ({','.join('?' * len(ids))})",
            tuple(ids)).fetchall()}
    finally:
        if fechar:
            conn.close()
    for i in ids:
        r = acervo.get(i)
        seg = int(r['duracao_seg'] or 0) if r else 0
        if r and seg > 0 and (r['subcategoria'] or '') != 'pedido_publico':
            out[i] = seg
        elif i in _YT_DURACAO:
            out[i] = _YT_DURACAO[i]
        elif r and seg > 0 and seg != 180:
            out[i] = seg
    return out


def _musica_longa(b, youtube_id, tipo):
    """True se a duração conhecida passa de 10 min. Desconhecida: deixa passar e grava no log."""
    seg = _duracoes_conhecidas([youtube_id]).get(youtube_id)
    if seg is None:
        log.warning('[PUBSHOW] pedido com duração desconhecida (passou): bar=%s tipo=%s yid=%s',
                    b.get('code') if hasattr(b, 'get') else '', tipo, youtube_id)
        return False
    return seg > YT_DUR_MAX_SEG


def _palpites_artista(card):
    """Quem é o artista de um card: o do título limpo ('Back In Black · AC/DC') e o canal, quando é do próprio
    artista (selo oficial ou '- Topic')."""
    canal = card.get('canal') or ''
    ps = [pubshow_estilo.artista_do_titulo(card.get('titulo'))]
    if card.get('oficial') or _yt_norm(canal).endswith(' topic'):
        ps.append(_yt_canal_limpo(canal))
    return [p for p in ps if p]


def _categorias_curadas(ids):
    """{youtube_id: categoria} do acervo CURADO e ativo (o 'pedido_publico' fica fora: entrou pela porta do cliente)."""
    ids = [i for i in dict.fromkeys(ids) if i]
    out = {}
    if not ids:
        return out
    conn = get_pubshow_db()
    try:
        for i in range(0, len(ids), 400):
            parte = ids[i:i + 400]
            out.update({r['youtube_id']: r['categoria'] for r in conn.execute(
                f"""SELECT youtube_id, categoria FROM pubshow_videos
                    WHERE youtube_id IN ({','.join('?' * len(parte))}) AND ativo=1
                      AND COALESCE(subcategoria, '') <> 'pedido_publico'""", tuple(parte)).fetchall()})
    finally:
        conn.close()
    return out


def _cards_do_servidor(ids):
    """🎸 13/12/26 (leva36): {youtube_id: item do pubshow_estilo.classificar_ficha} com o título e o canal que o SERVIDOR
    viu: o acervo vivo da busca (pubshow_busca_videos, 25 dias) e, sem ele, o acervo (curado: o artista; pedido_publico:
    o título gravado quando tocou). O título que o celular manda nunca entra aqui ("· AC/DC" forjado não paga)."""
    ids = [i for i in dict.fromkeys(ids) if i]
    out = {}
    if not ids:
        return out
    conn = get_pubshow_db()
    try:
        for i in range(0, len(ids), 400):
            parte = ids[i:i + 400]
            try:
                for r in conn.execute(
                        f"""SELECT youtube_id, titulo, canal, oficial, topic FROM pubshow_busca_videos
                            WHERE youtube_id IN ({','.join('?' * len(parte))})""", tuple(parte)).fetchall():
                    dono = (r['canal'] or '') if (r['oficial'] or r['topic']) else ''
                    out[r['youtube_id']] = {'id': r['youtube_id'], 'titulo': _yt_titulo_limpo(r['titulo'] or '', dono, {}),
                                            'titulo_original': (r['titulo'] or '')[:100], 'canal': (r['canal'] or '')[:40],
                                            'oficial': bool(r['oficial']), 'topic': bool(r['topic'])}
            except sqlite3.OperationalError:
                pass                     # banco sem o acervo vivo: vale o acervo
            falta = [x for x in parte if x not in out]
            if falta:
                for r in conn.execute(
                        f"""SELECT youtube_id, titulo, artista, subcategoria FROM pubshow_videos
                            WHERE youtube_id IN ({','.join('?' * len(falta))})""", tuple(falta)).fetchall():
                    cur = (r['subcategoria'] or '') != 'pedido_publico'
                    out[r['youtube_id']] = {'id': r['youtube_id'], 'titulo': r['titulo'] or '',
                                            'titulo_original': (r['titulo'] or '')[:100],
                                            'canal': (r['artista'] or '')[:40] if cur else '',
                                            'artista': (r['artista'] or '') if cur else ''}
    finally:
        conn.close()
    return out


def _so_do_estilo(b, ests_bar, cards, espera=pubshow_estilo.ESPERA_BUSCA, so_sabido=False):
    """Os cards que podem aparecer no estilo do bar ("aqui só toca rock", 17/10/26; GÊNERO x PAÍS, 13/12/26, leva36):
    o veredito 'fora' sai; o 'so_gratis' (artista não confirmado do estilo) fica com c['so_gratis']=True e o celular
    tira o "⚡ Furar". Acervo curado: a categoria prova o par (CAT_PAR; a 'acervo_pais_v1' arrumou as categorias). O
    resto vale pelo ARTISTA (pubshow_estilo.classificar_ficha). Card sem canal (mais pedidas): o título e o canal vêm do
    servidor; o título do card só como 2ª opinião quando o do servidor não diz quem é (nunca paga: _fichas_pelo_titulo).
    so_sabido (28/10/26, item 9): o "só da casa", que não pergunta à IA: o card sem artista conhecido nem aparece."""
    if not ests_bar or not cards:
        return list(cards)
    pares = pubshow_estilo.pares_do_bar(b) or pubshow_estilo.pares_de_estilos(ests_bar)
    if not pares:
        return list(cards)
    ids = [c['id'] for c in cards if c.get('id')]
    cat = _categorias_curadas(ids) if ids else {}
    sem_canal = [c['id'] for c in cards if c.get('id') and 'canal' not in c and c['id'] not in cat]
    srv = _cards_do_servidor(sem_canal) if sem_canal else {}
    pelo_artista = [c for c in cards if c.get('id') and pubshow_estilo.CAT_PAR.get(cat.get(c['id'])) not in pares]
    itens = [srv.get(c['id']) or {'id': c['id'], 'titulo': c.get('titulo') or '',
                                   'titulo_original': c.get('titulo_original') or '', 'canal': c.get('canal') or '',
                                   'oficial': bool(c.get('oficial')), 'topic': bool(c.get('topic')),
                                   'artista': (c.get('canal') or '') if c.get('acervo') else ''}
             for c in pelo_artista]
    fichas = pubshow_estilo.classificar_ficha(itens, espera) if itens else {}
    fichas.update(_fichas_pelo_titulo([c for c in pelo_artista if c['id'] in srv], fichas))
    out = []
    for c in cards:
        c.pop('so_gratis', None)
        if pubshow_estilo.CAT_PAR.get(cat.get(c.get('id'))) in pares:
            out.append(c)
            continue
        f = fichas.get(c.get('id'))
        v = pubshow_estilo.veredito(f, pares)
        if v == 'fora' or (so_sabido and not (f and f.get('gens'))):
            continue
        if v == 'so_gratis':
            c['so_gratis'] = True
        out.append(c)
    return out


def _fichas_pelo_titulo(cards, fichas):
    """🎸 13/12/26 (leva36): o servidor tem o vídeo mas o título dele não diz quem é (pedido antigo gravado só com o id,
    título sem artista): vale o título do card/celular como 2ª opinião, só com teto 'so_gratis' (nunca paga; o sertanejo
    "Henrique e Juliano - ..." das mais pedidas some do bar de rock). {youtube_id: ficha} só dos que melhoraram."""
    falta = [c for c in cards if c.get('id') and c.get('titulo') and not (fichas.get(c['id']) or {}).get('gens')]
    if not falta:
        return {}
    fs = pubshow_estilo.classificar_ficha([{'id': c['id'], 'titulo': c['titulo'][:120]} for c in falta], espera=None)
    return {i: dict(f, teto='so_gratis') for i, f in fs.items() if f.get('gens')}


def _so_curado_ok(b, cards):
    """🎸 13/12/26 (leva36): erro no filtro de estilo = só o acervo curado da categoria do bar (o que se prova sem
    classificar). Nunca a busca inteira sem filtro."""
    try:
        pares = pubshow_estilo.pares_do_bar(b) or ()
        cat = _categorias_curadas([c['id'] for c in cards if c.get('id')])
        return [c for c in cards if pubshow_estilo.CAT_PAR.get(cat.get(c.get('id'))) in pares]
    except Exception as e:
        log.warning('[PUBSHOW] filtro de estilo de reserva falhou (busca vazia): %s', e)
        return []


def _botoes_do_estilo(b):
    """🎸 13/12/26 (leva36): (nomes, emoji) dos BOTÕES de música que o dono ligou (generos_jukebox), na ordem do painel:
    "Rock, Heavy Metal e Punk", não "Rock e Blues". O emoji é o do botão (🎶 com 2 ou mais). Salvo de antes do estilos 2:
    o Punk ia junto do Rock (era 1 botão só). None = nenhum botão de música."""
    gs = set(pubshow_estilo._generos_salvos(b) or [])
    acesos = [k for k, e in ESTILOS_BAR.items() if k not in _ESTILO_SEMPRE and e['temas'] and gs & set(e['temas'])]
    if 'rock' in acesos and 'punk' in acesos and _legado(b):
        acesos.remove('punk')
    if not acesos:
        return None
    # 14/12/26 (fatia 2): o pacote fala como o cliente entende ("música de fora", "música do Brasil, menos funk"), não o nome
    # do botão. 🎉 Brasil + 🔊 Funk acesos = "música do Brasil" (o funk entrou; o botão Funk some da frase pra não se repetir)
    if 'variado_br' in acesos and 'funk' in acesos:
        acesos = [k for k in acesos if k != 'funk']
    # 14/12/26 (fatia 3, revisão de telas): o botão simples que já está DENTRO de um pacote aceso sai da frase ("música do
    # Brasil, menos funk e Pop Nacional" lia como "menos Pop Nacional"; 🎉 + 📻 idem). O rodízio da TV já trata assim (fatia 2)
    dentro = set()
    for k in acesos:
        if ESTILOS_BAR[k].get('pacote'):
            pares_p = pubshow_estilo.PACOTE_PARES.get((ESTILOS_BAR[k]['temas'] or [''])[0], frozenset())
            dentro |= {x for x in acesos if not ESTILOS_BAR[x].get('pacote') and x not in _ESTILO_SEMPRE
                       and all(pubshow_estilo.CAT_PAR.get(t) in pares_p for t in (ESTILOS_BAR[x]['temas'] or []))}
    acesos = [k for k in acesos if k not in dentro]
    # (revisão 14/12) o pacote vem primeiro: "qualquer música de fora e Rock Nacional", não "de Rock Nacional e música de fora"
    acesos = [k for k in acesos if ESTILOS_BAR[k].get('pacote')] + [k for k in acesos if not ESTILOS_BAR[k].get('pacote')]
    nomes = [ESTILOS_BAR[k].get('fala') or ESTILOS_BAR[k]['nome'] for k in acesos]
    txt = pubshow_estilo._junta(nomes)
    if 'funk' not in gs and any(ESTILOS_BAR[k].get('sem_funk') for k in acesos):
        txt += ', menos funk'              # 🎉 / 💿 / 🗣️ sem o 🔊: o funk não toca; avisa 1 vez, no FIM ("…e Rock, menos funk")
    return (txt, ESTILOS_BAR[acesos[0]]['emoji'] if len(acesos) == 1 else '🎶')


def _veredito_pedido(b, youtube_id, titulo):
    """🎸 13/12/26 (leva36): o veredito ('ok' | 'so_gratis' | 'fora') do vídeo de um pedido (grátis, ⚡, 🚀, ⏩ e a música
    do momento): o MESMO da busca, sem IA, com o título e o canal do servidor (acervo vivo ou acervo). Vídeo que o
    servidor nunca viu: o título do celular, e aí nunca 'ok' (não paga). None = bar sem filtro. 1 conta por pedido."""
    pares = pubshow_estilo.pares_do_bar(b)
    if not pares:
        return None
    try:
        from flask import g as _g, has_request_context as _hrc
        memo = _g.setdefault('_veredito_pedido', {}) if _hrc() else None
    except Exception:
        memo = None
    k = (pubshow_estilo._campo(b, 'id'), youtube_id, titulo or '', pares)
    if memo is not None and k in memo:
        return memo[k]
    if pubshow_estilo.CAT_PAR.get(_categorias_curadas([youtube_id]).get(youtube_id)) in pares:
        v = 'ok'
    else:
        it = _cards_do_servidor([youtube_id]).get(youtube_id)
        celular = it is None
        it = it or {'id': youtube_id, 'titulo': (titulo or '')[:120]}
        f = pubshow_estilo.classificar_ficha([it], espera=None).get(youtube_id)
        if celular:
            f = dict(f or {}, teto='so_gratis')
        elif titulo:   # 14/12/26 (revisão 1a): a 2ª opinião do celular só PIORA o veredito do servidor (vira um fato)
            f2 = _fichas_pelo_titulo([{'id': youtube_id, 'titulo': titulo}], {youtube_id: f}).get(youtube_id)
            f = dict(f or {}, fatos=tuple((f or {}).get('fatos') or ()) + (f2,)) if f2 else f
        v = pubshow_estilo.veredito(f, pares)
    if memo is not None:
        memo[k] = v
    return v


# 🚫 15/12/26 (leva38): o pedido que o filtro de estilo barra fica gravado em pubshow_estilo_recusas, SÓ pra medir se o
# filtro protege a casa ou espanta cliente (/pubshow/admin/recusas, só o admin). Nunca muda o veredito nem o texto: erro
# aqui vai pro log e o pedido segue igual. As travas (_fora_do_estilo, _pago_sem_certeza) continuam com os 3 argumentos
# de sempre: o que o registro precisa a mais (origem, tipo do pedido, celular, registrar) vai pelo contexto da requisição
# (_recusa_marcar no POST do pedido, _recusa_contexto na música do momento); fora de requisição, por um dicionário do módulo.
from contextlib import contextmanager as _contextmanager
_RECUSA_FORA_REQ = {}        # o contexto fora de requisição (linha de comando, testes)
_RECUSA_DEDUP_MIN = 10       # o mesmo celular na mesma música (ou na mesma busca) dentro de 10 min conta 1
_RECUSA_TETO_HORA = 30       # teto de linhas por celular por hora (ninguém enche o volume pelo QR)
_RECUSA_ESPERA_MS = 500      # o pedido nunca espera mais que isto pela linha (banco ocupado = a linha se perde, vai pro log)
_RECUSA_CORTE_H = 8          # a "noite" do bar vai das 08h às 07h59 do dia seguinte, no relógio do bar
_RECUSAS_PERDIDAS = [0]      # linhas não gravadas desde o boot (sai no JSON do admin)
_AUSENTE = object()


def _recusa_ctx():
    try:
        from flask import g as _g, has_request_context as _hrc
        if _hrc():
            return _g.setdefault('_recusa_ctx', {})
    except Exception:
        pass
    return _RECUSA_FORA_REQ


def _recusa_marcar(**kw):
    """Guarda, só pro registro da recusa, o que a trava não recebe (origem, tipo_pedido, ip). O POST do pedido chama."""
    try:
        _recusa_ctx().update(kw)
    except Exception:
        pass


@_contextmanager
def _recusa_contexto(**kw):
    """O mesmo, valendo só dentro do bloco (a música do momento marca origem='momento'; a pergunta da espera, registrar=False)."""
    ctx = _recusa_ctx()
    antes = {k: ctx.get(k, _AUSENTE) for k in kw}
    ctx.update(kw)
    try:
        yield
    finally:
        for k, v in antes.items():
            if v is _AUSENTE:
                ctx.pop(k, None)
            else:
                ctx[k] = v


def _recusa_garantir(conn):
    """A tabela, se o banco for de antes (o init_pubshow_db também cria; o INSERT chama isto só no 'no such table')."""
    conn.executescript(ESTILO_RECUSAS_SQL)


def _recusa_ja_gravada(k):
    """True se esta recusa (bar, vídeo, tipo, origem) já foi gravada NESTA requisição. Fora de requisição: nunca."""
    try:
        from flask import g as _g, has_request_context as _hrc
        if not _hrc():
            return False
        feitas = _g.setdefault('_recusas_gravadas', set())
        if k in feitas:
            return True
        feitas.add(k)
    except Exception:
        return False
    return False


def _recusa_titulo(youtube_id, titulo):
    """O título do servidor (o mesmo que o veredito usou), não o texto que o celular mandou; sem vídeo conhecido, o do celular."""
    if not youtube_id:
        return titulo
    try:
        it = _cards_do_servidor([youtube_id]).get(youtube_id)
        return (it or {}).get('titulo') or titulo
    except Exception:
        return titulo


def _recusa_inserir(conn, bid, youtube_id, titulo, tipo, origem, tipo_pedido, estilos, ip):
    """O INSERT com as duas contas, ambas só com celular conhecido: o mesmo celular na mesma música (ou busca) e tipo em
    _RECUSA_DEDUP_MIN min conta 1; mais de _RECUSA_TETO_HORA linhas do celular na última hora = não grava. True = gravou."""
    if ip:
        chave = youtube_id or titulo or ''
        if _RECUSA_DEDUP_MIN > 0 and conn.execute(
                "SELECT 1 FROM pubshow_estilo_recusas WHERE business_id=? AND ip=? AND tipo=? AND COALESCE(youtube_id, titulo, '')=? "
                "AND created_at >= datetime('now', ?) LIMIT 1",
                (bid, ip, tipo, chave, f'-{int(_RECUSA_DEDUP_MIN)} minutes')).fetchone():
            return False
        n = conn.execute("SELECT COUNT(*) FROM pubshow_estilo_recusas WHERE business_id=? AND ip=? "
                         "AND created_at >= datetime('now', '-1 hour')", (bid, ip)).fetchone()[0]
        if n >= _RECUSA_TETO_HORA:
            return False
    conn.execute('INSERT INTO pubshow_estilo_recusas (business_id, youtube_id, titulo, tipo, origem, tipo_pedido, estilos, ip) '
                 'VALUES (?,?,?,?,?,?,?,?)', (bid, youtube_id, titulo, tipo, origem, tipo_pedido, estilos, ip))
    return True


def _recusa_gravar(b, youtube_id, titulo, tipo, origem='pedido', tipo_pedido=None, ip=None):
    """A gravação, sem a rede de proteção (quem chama é _registrar_recusa). True = gravou."""
    import json as _json
    bid = pubshow_estilo._campo(b, 'id')
    if _recusa_ja_gravada((bid, youtube_id, tipo, origem)):
        return False
    args = (bid, youtube_id, (_recusa_titulo(youtube_id, titulo) or '')[:120] or None, tipo, origem, tipo_pedido,
            _json.dumps(pubshow_estilo._generos_salvos(b) or []), (ip or '')[:80] or None)
    conn = get_pubshow_db()
    try:
        conn.execute(f'PRAGMA busy_timeout={int(_RECUSA_ESPERA_MS)}')   # o pedido nunca espera por esta linha
        try:
            gravou = _recusa_inserir(conn, *args)
        except sqlite3.OperationalError as e:
            if 'no such table' not in str(e):
                raise
            _recusa_garantir(conn)
            gravou = _recusa_inserir(conn, *args)
        if gravou:
            conn.commit()
    finally:
        conn.close()
    return gravou


def _registrar_recusa(b, youtube_id, titulo, tipo, **extra):
    """tipo: 'fora' ("Aqui só toca", grátis ou pago) | 'so_gratis' (pago recusado antes do PIX) | 'erro' (o filtro falhou e
    o pago fechou) | 'busca' (a busca inteira era de fora do estilo: o cliente viu o aviso). origem, tipo_pedido e ip vêm do
    contexto da requisição (extra sobrepõe); registrar=False no contexto = não grava. Nunca levanta: erro = aviso no log e
    +1 em _RECUSAS_PERDIDAS."""
    try:
        ctx = dict(_recusa_ctx())
        ctx.update(extra)
        if ctx.get('registrar', True) is False:
            return False
        return _recusa_gravar(b, youtube_id, titulo, tipo, ctx.get('origem') or 'pedido', ctx.get('tipo_pedido'), ctx.get('ip'))
    except Exception as e:
        _RECUSAS_PERDIDAS[0] += 1
        log.warning('[PUBSHOW] recusa do estilo não gravada (o pedido segue igual): %s', e)
        return False


_RECUSA_CHAVE_SQL = 'COALESCE(r.youtube_id, r.titulo)'   # o vídeo, ou o texto buscado (a 'busca' não tem vídeo)


def _recusa_janela(off, dias):
    """O começo da janela, em UTC: as últimas `dias` noites do bar, a de hoje inclusive (a noite começa às _RECUSA_CORTE_H no
    relógio do bar). Só números do servidor na expressão (fuso validado em _fuso_do_bar, dias preso entre 1 e 365)."""
    return (f"datetime(date('now', '{int(off):+d} hours', '-{int(_RECUSA_CORTE_H)} hours', '-{int(dias) - 1} days'), "
            f"'+{int(_RECUSA_CORTE_H)} hours', '{-int(off):+d} hours')")


def _recusas_resumo(conn, bid=None, dias=7, fuso=None):
    """🚫 15/12/26 (leva38): o resumo das recusas do filtro nas últimas `dias` NOITES do bar (a de hoje inclusive; a noite vai
    das 08h às 07h59 do dia seguinte, _RECUSA_CORTE_H). created_at é UTC; hora_bar e por_noite saem no relógio do bar (fuso =
    _fuso_do_bar; sem ele, Brasília). bid=None = todos os bares (traz a lista por bar; tudo em Brasília)."""
    try:
        _recusa_garantir(conn)
    except Exception:
        pass
    off = int(fuso) if fuso is not None else -3
    noite = f"date(r.created_at, '{off:+d} hours', '-{int(_RECUSA_CORTE_H)} hours')"
    hora = f"datetime(r.created_at, '{off:+d} hours')"
    w, a = [f'r.created_at >= {_recusa_janela(off, dias)}'], []
    if bid is not None:
        w.append('r.business_id=?')
        a.append(bid)
    W = ' AND '.join(w)

    def q(sql):
        return conn.execute(sql.replace('{W}', W), a).fetchall()
    t = q('SELECT COUNT(*) n, COUNT(DISTINCT r.ip) cel FROM pubshow_estilo_recusas r WHERE {W}')[0]
    por_tipo = {x['tipo']: x['n'] for x in q('SELECT r.tipo, COUNT(*) n FROM pubshow_estilo_recusas r WHERE {W} GROUP BY r.tipo')}
    por_origem = {x['origem']: x['n'] for x in
                  q('SELECT r.origem, COUNT(*) n FROM pubshow_estilo_recusas r WHERE {W} GROUP BY r.origem')}
    por_noite = {}
    for x in q(f'SELECT {noite} noite, r.tipo, COUNT(*) n FROM pubshow_estilo_recusas r WHERE {{W}} GROUP BY noite, r.tipo'):
        por_noite.setdefault(x['noite'], {})[x['tipo']] = x['n']
    res = {'dias': dias, 'fuso': off, 'total': t['n'], 'celulares': t['cel'], 'por_tipo': por_tipo, 'por_origem': por_origem,
           'por_noite': [dict(noite=d, total=sum(v.values()), **v) for d, v in sorted(por_noite.items())],
           'mais_barradas': [dict(x) for x in q('SELECT r.youtube_id, MAX(r.titulo) titulo, r.tipo, COUNT(*) n '
                                                f'FROM pubshow_estilo_recusas r WHERE {{W}} GROUP BY {_RECUSA_CHAVE_SQL}, r.tipo '
                                                f'ORDER BY n DESC, {_RECUSA_CHAVE_SQL} LIMIT 20')],
           'ultimas': [dict(x) for x in q(f'SELECT r.*, {hora} hora_bar FROM pubshow_estilo_recusas r WHERE {{W}} '
                                          'ORDER BY r.id DESC LIMIT 50')],
           'nao_gravadas_desde_o_boot': _RECUSAS_PERDIDAS[0]}
    if bid is None:
        res['bares'] = [dict(x) for x in q('SELECT r.business_id, b.nome, b.code, COUNT(*) n FROM pubshow_estilo_recusas r '
                                           'LEFT JOIN pubshow_businesses b ON b.id=r.business_id WHERE {W} '
                                           'GROUP BY r.business_id ORDER BY n DESC')]
    return res


def _fora_do_estilo(b, youtube_id, titulo):
    """'' se a música pode tocar no estilo do bar; senão a mensagem pro cliente ("Aqui só toca Rock!"). Vale pro grátis
    e pro pago; recusa só o veredito 'fora'. Erro nosso LIBERA o grátis (o pago tem a trava dele, _pago_sem_certeza).
    15/12/26 (leva38): a recusa fica gravada (_registrar_recusa; o contexto diz origem, tipo do pedido e celular)."""
    if not pubshow_estilo.pares_do_bar(b):
        return ''
    try:
        v = _veredito_pedido(b, youtube_id, titulo)
    except Exception as e:      # nunca barra o pedido grátis por erro nosso
        log.warning('[PUBSHOW] estilo do pedido falhou (o grátis passou): %s', e)
        return ''
    if v != 'fora':
        return ''
    _registrar_recusa(b, youtube_id, titulo, 'fora')
    return pubshow_estilo.msg_fora(b, pubshow_estilo.estilos_do_bar(b), _botoes_do_estilo(b))


# 🎸 13/12/26 (leva36): furar a fila (⚡ 🚀 ⏩ e a música do momento) só com artista CONFIRMADO do estilo do bar
MSG_SO_GRATIS = 'Essa não dá pra furar a fila aqui. Pede no Grátis.'
MSG_GRATIS_ESPERA_SO_GRATIS = 'Essa só entra grátis. Pede ela quando a tua grátis liberar.'   # 14/12/26: é o relógio
MSG_MOMENTO_SO_GRATIS = 'Essa não dá pra ir num momento aqui. Escolhe outra. 🎵'
TIPOS_MUSICA_PAGA = ('flash', 'vip', 'pular_espera')


def _pago_sem_certeza(b, youtube_id, titulo):
    """🎸 13/12/26 (leva36): '' se a música pode ir no PAGO (veredito 'ok': artista confirmado do estilo do bar); senão a
    mensagem, ANTES de gerar o PIX. Erro nosso FECHA (nunca "na dúvida, paga"). Bar sem estilo: sempre ''.
    15/12/26 (leva38): a recusa fica gravada ('so_gratis'; 'erro' quando o filtro falhou), salvo registrar=False no contexto
    (_so_gratis_pergunta: a espera da grátis só troca o texto, quem barra ali é o relógio)."""
    if not pubshow_estilo.pares_do_bar(b):
        return ''
    try:
        v = _veredito_pedido(b, youtube_id, titulo)
    except Exception as e:
        log.warning('[PUBSHOW] estilo do pedido pago falhou (recusado antes do PIX): %s', e)
        _registrar_recusa(b, youtube_id, titulo, 'erro')
        return MSG_SO_GRATIS
    if v in (None, 'ok'):
        return ''
    _registrar_recusa(b, youtube_id, titulo, 'fora' if v == 'fora' else 'so_gratis')
    return MSG_SO_GRATIS


def _so_gratis_pergunta(b, youtube_id, titulo):
    """A pergunta de _pago_sem_certeza sem gravar recusa (a espera da grátis usa a resposta pra trocar o texto)."""
    with _recusa_contexto(registrar=False):
        return _pago_sem_certeza(b, youtube_id, titulo)


def _busca_aviso(b, av, q, ip, cid):
    """🚫 15/12/26 (leva38): o aviso que esvaziou a busca, nos 3 caminhos (Google de pé, sem cota, erro); se foi o estilo
    ("Aqui só toca"), a recusa fica gravada como 'busca' com o texto buscado."""
    if av.get('fora_estilo'):
        _registrar_recusa(b, None, q, 'busca', origem='busca', ip=ip + ('#' + cid if cid else ''))
    return jsonify(av)


def _categoria_de_entrada(conn, bid, youtube_id, titulo):
    """🎸 13/12/26 (leva36): a categoria do acervo em que um pedido que TOCOU entra, regra única pra todo bar
    (pubshow_estilo.categoria_de_entrada): o par do artista confirmado (base, manual ou IA alta), com o título e o canal
    do servidor; o 1º gênero aceso no bar, senão o 1º do artista; sem artista confirmado = 'sem_estilo' (fora dos canais,
    da rotação e da lista do bar). Sem IA. Erro = 'sem_estilo' (nunca entra na rotação por engano)."""
    try:
        b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
        it = _cards_do_servidor([youtube_id]).get(youtube_id)
        if not it:
            return pubshow_estilo.SEM_ESTILO   # o servidor nunca viu o vídeo: o título é do celular (não prova nada)
        f = pubshow_estilo.classificar_ficha([it], espera=None).get(youtube_id)
        return pubshow_estilo.categoria_de_entrada(f, pubshow_estilo.pares_do_bar(b))
    except Exception as e:
        log.warning('[PUBSHOW] categoria do pedido que tocou falhou (sem_estilo): %s', e)
        return pubshow_estilo.SEM_ESTILO

def _bar_por_token(token):
    token = (token or '').strip()
    if not token or len(token) > 40:
        return None
    conn = get_pubshow_db()
    try:
        b = conn.execute('''SELECT * FROM pubshow_businesses
                            WHERE (jukebox_token=? OR code=?) AND COALESCE(suspenso, 0)=0 LIMIT 1''',
                         (token, token)).fetchone()   # bar suspenso: o jukebox dá 403, as rotas novas também somem
        return dict(b) if b else None
    finally:
        conn.close()


def _yt_selos(business_id, itens, ip_proprio=None):
    """Marca em cada vídeo: 'na_fila' (mesma regra do _musica_na_fila) e 'tocou_min' (tocou neste bar nas últimas 3 h).
    ip_proprio (IP#client_id do celular, rebase 17/10/26): o PIX aberto DESTE celular não conta como "na fila" — na
    junção o mesmo pedido do mesmo celular reabre o mesmo PIX (crítico C2), não pode aparecer como música bloqueada."""
    ids = [i['id'] for i in itens if i.get('id')]
    fila, tocou = set(), {}
    if ids:
        ph = ','.join('?' * len(ids))
        marcas = ','.join('?' * len(TIPOS_MUSICA_FILA))
        _proprio = 'AND ip_cliente <> ?' if (ip_proprio and '#' in ip_proprio) else ''
        conn = get_pubshow_db()
        try:
            fila = {r[0] for r in conn.execute(
                f"""SELECT DISTINCT youtube_id FROM pubshow_pedidos
                    WHERE business_id=? AND youtube_id IN ({ph}) AND tipo IN ({marcas})
                      AND (status='pendente'
                           OR (status='aguardando_pix' AND created_at >= datetime('now', '-15 minutes') {_proprio}))""",
                (business_id, *ids, *TIPOS_MUSICA_FILA, *((ip_proprio,) if _proprio else ()))).fetchall()}
            # 🎂 30/11/26: a mesma regra do _musica_na_fila (a música de um momento que ainda não soltou a linha dela)
            fila |= {r[0] for r in conn.execute(_SQL_MUSICA_DO_MOMENTO.format(ph=ph), (business_id, *ids)).fetchall()}
            # exibido_at é gravado no horário de Brasília (now -3 h)
            tocou = {r[0]: r[1] for r in conn.execute(
                f"""SELECT youtube_id, MIN((julianday(datetime('now', '-3 hours')) - julianday(exibido_at)) * 1440)
                    FROM pubshow_pedidos
                    WHERE business_id=? AND youtube_id IN ({ph}) AND status='exibido'
                      AND exibido_at >= datetime('now', '-3 hours', '-180 minutes')
                    GROUP BY youtube_id""",
                (business_id, *ids)).fetchall()}
        except Exception:
            fila, tocou = set(), {}
        finally:
            conn.close()
    for i in itens:
        i['na_fila'] = i.get('id') in fila
        m = tocou.get(i.get('id'))
        i['tocou_min'] = max(0, int(m)) if m is not None else None
    return itens


_BUSCAR_MAX_BAR, _BUSCAR_MAX_IP = 120, 150   # buscas por minuto (15/10/26); IP ≥ bar: no Wi-Fi do bar todos têm o mesmo IP (16/10/26, C5)
# 28/10/26 (item 9, "automático esperto"): o pedido "só da casa" (/api/buscar-local) sai a cada pausa da digitação:
# conta à parte, pra não comer o teto por minuto da busca de verdade. O cartão do SaaS Admin conta no máximo 1 por
# celular a cada _BUSCA_LOCAL_CONTA_SEG (quem digita devagar manda 1 por letra)
_BUSCAR_LOCAL_MAX = 150
_BUSCA_LOCAL_CONTA_SEG = 15


def _busca_local(b, q, top=YT_TOP, karaoke=False):
    """28/10/26 (B7): os cards do LOCAL, sem gastar o Google: acervo do bar primeiro (_acervo_bate), depois o acervo
    vivo pelo MESMO ranking da API (_yt_ranquear: 10 min, ao vivo, Shorts, karaokê/cover/aula...). Sem repetir.
    🎤 29/10/26 (karaoke=True): sem a lista do bar (clipe sem letra) e com o ranking do karaokê (só versão com letra)."""
    cards = []
    if not karaoke:
        try:
            cards = _acervo_bate(b, q)
        except Exception as e:
            log.warning('[PUBSHOW] acervo do bar na busca falhou (segue sem ele): %s', e)
            cards = []
    vivos = _busca_vivo_ler(q)
    if vivos:
        _yt_lembrar_duracao(vivos)   # a regra dos 10 min do pedido conhece a duração
        ja = {c['id'] for c in cards}
        # 🎤 o karaoke= só vai com o modo ligado: desligado, a chamada é a de sempre
        cards += [c for c in _yt_ranquear(vivos, q, top=top, **({'karaoke': True} if karaoke else {}))
                  if c['id'] not in ja]
    return cards


def _busca_filtrar(b, cards, ests_bar, nt, top=YT_TOP, **estilo_kw):
    """Os filtros do bar em cima dos cards, os MESMOS pra API e pro local (28/10/26, B7; antes ficavam no corpo do
    /api/buscar): bloqueado do bar, jingle político, estilo ("aqui só toca rock"), 🚫 Não tocar aqui.
    Devolve (cards, aviso): aviso = o JSON de quando o filtro esvaziou a lista (fora do estilo / não toca aqui)."""
    _ban = set(_videos_bloqueados(b))   # 26/10/26: o que o bar bloqueou nem aparece na busca
    if _ban:
        cards = [c for c in cards if c.get('id') not in _ban]
    _jan = _janela_eleitoral()   # 26/10/26: jingle nem aparece (a mesma regra do pedido, MSG_POLITICA_MUSICA)
    cards = [c for c in cards if not _tem_politica(c.get('titulo_original') or c.get('titulo'), _jan)]
    if ests_bar and cards:
        try:
            cards = _so_do_estilo(b, ests_bar, cards, **estilo_kw)[:top]   # item 9: o "só da casa" manda espera=None
        except Exception as e:   # erro nosso no filtro (nunca 500): 13/12/26 (leva36) só o acervo curado do estilo
            log.warning('[PUBSHOW] filtro de estilo falhou (só o acervo curado do estilo): %s', e)
            cards = _so_curado_ok(b, cards)[:top]
        if not cards:   # 13/12/26 (leva36): "Aqui só toca X!" com os nomes dos BOTÕES que o dono ligou
            return [], {'resultados': [], 'fora_estilo': True, **pubshow_estilo.aviso_fora(ests_bar, _botoes_do_estilo(b))}
    if nt and cards:   # 🚫 o que o bar não quer some da busca (título, canal e o nome que a busca achou)
        cards = [c for c in cards
                 if not _nao_toca(nt, c.get('titulo_original') or c.get('titulo'), c.get('titulo'), c.get('canal'))][:top]
        if not cards:
            return [], {'resultados': [], 'nao_toca': True, 'msg': MSG_NAO_TOCA}
    return cards, None


def _busca_responder_local(b, cards):
    """B7: responde só com o local (sem gastar o Google) e conta pro cartão do SaaS Admin (B8)."""
    _yt_selos(b['id'], cards)
    _busca_local_contar()
    return jsonify({'resultados': cards, 'local': True})


# ── 🎤 MODO KARAOKÊ (29/10/26, V1 de sexta, GRÁTIS pro cliente) ─────────────────────────────────────────────────────
# Interruptor do bar (coluna modo_karaoke, rota própria /painel/karaoke com o aceite do ECAD + sem prêmio). Ligado: a
# busca só traz versão com letra, cada um põe o nome e canta na ordem (1 por vez por celular), a TV mostra quem canta,
# quem vem e o Rei da noite. Desligado (o padrão) = o PubShow de sempre: nenhuma rota de hoje muda de resposta.
# As contas moram no pubshow_karaoke.py (funções puras); aqui só o banco e as rotas. A cobrança NÃO existe no V1.
_KARAOKE_CACHE = {}             # bid -> (hora, bloco): o /api/status chega a cada ~3 s e o servidor tem 1 worker
_KARAOKE_ORDEM = {}             # bid -> (hora, [linhas na ordem real da TV]): cache de 3 s (pedido-status de 30 celulares)
_KARAOKE_TV = {}                # bid -> (hora, pedido_id tocando ou 0 = rotação): o que a TV disse no último /api/status
_KARAOKE_ORDEM_SEG = 3
_KARAOKE_TV_SEG = 15            # o relato da TV vale 15 s (ela pergunta a cada ~3 s)
_KARAOKE_ACEITE_VERSAO = 'v1'   # o texto do aceite (ECAD + sem prêmio + sem couvert) que o dono confirmou
_KARAOKE_SEMEADO = {'dia': None}


def _karaoke_tpl(b, tela_k=False):
    """O template do celular: karaoke.html quando a requisição é da tela de cantar (quando ele existir), senão o
    jukebox.html de sempre. 09/11/26 (V2b): quem decide é a requisição (tela_k, calculado no jukebox()), não o modo do
    bar: com o modo ligado o jukebox continua sendo a página inicial."""
    if tela_k and os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                    'templates', 'pubshow', 'karaoke.html')):
        return 'pubshow/karaoke.html'
    return 'pubshow/jukebox.html'


def _karaoke_cache_limpar(bid=None):
    if bid is None:
        _KARAOKE_CACHE.clear()
        _KARAOKE_ORDEM.clear()
    else:
        _KARAOKE_CACHE.pop(bid, None)
        _KARAOKE_ORDEM.pop(bid, None)


# ── 🎤 09/11/26 (V2b): a migração do "Pedir qualquer música" dos bares que estavam com o modo ligado ──────────────────────
# Até a V2a, ligar o modo tirava o 'musica_externa' dos bloqueados e guardava como estava em karaoke_yt_antes (1 = o bar
# tinha a busca livre FECHADA). Na V2b o modo não mexe mais nisso; sem esta migração, o bar que estava ligado na subida
# ficaria com a busca livre aberta pra sempre. Roda sozinha no 1º request do PubShow depois da subida (nada de pedir ao
# dono pra desligar e religar): devolve o 'musica_externa' aos bloqueados de quem tinha 1, zera o karaoke_yt_antes de
# todos e recarrega a TV aberta dos bares com o modo ligado (o JS novo do palco por pedido). Idempotente e com trava:
# a marca 'karaoke_v2b_yt_antes' no pubshow_meta e o BEGIN IMMEDIATE (2 processos juntos: o 2º acha a marca e sai).
_KARAOKE_V2B_CHAVE = 'karaoke_v2b_yt_antes'
_KARAOKE_V2B_FEITO = {}   # {caminho do banco: True}: depois da 1ª vez, o before_request não abre o banco
_KARAOKE_V2B_TENTATIVAS = {}   # erro de banco (travado): tenta de novo nos próximos requests, até 5 vezes por processo


def _karaoke_v2b_migrar():
    """A migração da V2b (comentário acima). Devolve a lista dos ids que voltaram a ter a busca fechada ([] se nada a
    fazer ou já feito). Nunca levanta: erro fica no log e o request segue."""
    import json as _json
    try:
        import pubshow_db as _psdb
        chave_db = str(getattr(_psdb, 'DB_PATH', '') or '')
    except Exception:
        chave_db = ''
    if _KARAOKE_V2B_FEITO.get(chave_db):
        return []
    conn = None
    try:
        conn = get_pubshow_db()
        conn.execute('CREATE TABLE IF NOT EXISTS pubshow_meta (chave TEXT PRIMARY KEY, valor TEXT)')
        conn.commit()
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT 1 FROM pubshow_meta WHERE chave=?', (_KARAOKE_V2B_CHAVE,)).fetchone():
            conn.rollback()
            _KARAOKE_V2B_FEITO[chave_db] = True
            return []
        fechados = []
        fora = []   # 09/11/26 (revisão V2b): bar fora do piloto não muda nada (só o id no log, pro Diogo decidir)
        migrados = []   # 09/11/26 (revisão V2b, 2ª rodada): os bares do piloto que esta rodada migrou (a TV recarrega)
        for r in conn.execute('SELECT id, code, tipos_bloqueados, karaoke_yt_antes FROM pubshow_businesses '
                              'WHERE karaoke_yt_antes IS NOT NULL').fetchall():
            if not _K.permitido(r):
                fora.append(r['id'])
                continue
            migrados.append(r['id'])
            if r['karaoke_yt_antes'] != 1:
                continue
            try:
                bl = _json.loads(r['tipos_bloqueados'] or '[]')
                bl = bl if isinstance(bl, list) else []
            except Exception:
                bl = []
            if 'musica_externa' not in bl:
                bl.append('musica_externa')   # tinha a busca fechada antes do karaokê: volta fechada
                conn.execute('UPDATE pubshow_businesses SET tipos_bloqueados=? WHERE id=?', (_json.dumps(bl), r['id']))
                fechados.append(r['id'])
        conn.execute('UPDATE pubshow_businesses SET karaoke_yt_antes=NULL WHERE karaoke_yt_antes IS NOT NULL'
                     + (f" AND id NOT IN ({','.join('?' * len(fora))})" if fora else ''), tuple(fora))
        # 09/11/26 (revisão V2b, 2ª rodada): a TV recarrega só nos bares migrados AGORA (nunca a de bar fora do piloto).
        # Ligar o modo sempre gravou o karaoke_yt_antes (as 2 colunas nasceram juntas, 29/10), então todo bar do piloto
        # com o modo ligado está nos migrados na 1ª rodada; numa rodada seguinte os já migrados não estão (NULL)
        if migrados:
            conn.execute('UPDATE pubshow_businesses SET tv_version=? WHERE COALESCE(modo_karaoke,0)=1 '
                         f"AND id IN ({','.join('?' * len(migrados))})", (str(int(_time.time() * 1000)), *migrados))
        if not fora:
            # 09/11/26 (revisão V2b, 2ª rodada): com bar fora do piloto a marca NÃO é gravada: o próximo restart roda de
            # novo (1 SELECT) e migra o bar que voltou pra env. Os já migrados ficam com karaoke_yt_antes NULL: sem efeito
            conn.execute("INSERT OR REPLACE INTO pubshow_meta (chave, valor) VALUES (?, datetime('now') || ' fechados=' || ?)",
                         (_KARAOKE_V2B_CHAVE, ','.join(str(i) for i in fechados) or '-'))
        conn.commit()
        _KARAOKE_V2B_FEITO[chave_db] = True
        if fechados:
            log.info('[PUBSHOW] karaokê V2b: o "Pedir qualquer música" voltou fechado nos bares %s', fechados)
        if fora:
            log.warning('[PUBSHOW] karaokê V2b: bares fora do piloto com karaoke_yt_antes, NÃO mexidos (o Diogo decide): '
                        '%s', fora)
        return fechados
    except sqlite3.OperationalError as ex:
        try:
            conn.rollback()
        except Exception:
            pass
        if 'no such column' in str(ex):   # banco sem as colunas do karaokê: não há o que migrar
            _KARAOKE_V2B_FEITO[chave_db] = True
            return []
        n = _KARAOKE_V2B_TENTATIVAS[chave_db] = _KARAOKE_V2B_TENTATIVAS.get(chave_db, 0) + 1
        if n >= 5:
            _KARAOKE_V2B_FEITO[chave_db] = True   # desiste até reiniciar (a marca não foi gravada: a próxima subida tenta)
        log.warning('[PUBSHOW] karaokê V2b: a migração do "Pedir qualquer música" falhou (tentativa %s): %s', n, ex)
        return []
    except Exception as ex:
        try:
            conn.rollback()
        except Exception:
            pass
        _KARAOKE_V2B_FEITO[chave_db] = True
        log.error('[PUBSHOW] karaokê V2b: a migração do "Pedir qualquer música" falhou: %s', ex, exc_info=True)
        return []
    finally:
        if conn is not None:
            conn.close()


@pubshow_bp.before_request
def _karaoke_v2b_antes():
    """🎤 09/11/26 (V2b): roda a migração 1 vez (depois é um dicionário em memória). Nunca responde nada."""
    try:
        _karaoke_v2b_migrar()
    except Exception:
        pass


# ── 🎸 13/12/26 (leva36): 'acervo_pais_v1', o acervo da TV arrumado por GÊNERO x PAÍS ─────────────────────────────────
# Rock, Heavy Metal e Punk passaram a ser só de fora: Legião, Titãs, Skank e Sepultura iam pro canal Rock; o pagode e o
# sertanejo que clientes pediram em bar de rock entraram na categoria 'rock' ('pedido_publico') e tocavam sozinhos na TV
# do Garage. 1 vez por banco, no 1º request depois da subida (como a V2b do karaokê): toda linha ATIVA de categoria do CAT_PAR
# ('variado' fica intocada; só conta quanto daria cada par, insumo da fatia 2) com veredito 'fora' no par da própria
# categoria vai pro par do artista confirmado (Legião rock → rock_br) ou, sem artista confirmado, pra 'sem_estilo'. O
# 'ok' e o 'so_gratis' ficam (a rotação não envolve dinheiro). Sem IA (BASE + correção manual). Rollback = 1 UPDATE com
# o JSON guardado em pubshow_meta ('acervo_pais_v1_rollback'):
#   UPDATE pubshow_videos SET categoria=(SELECT value FROM json_each(:j) WHERE key=youtube_id)
#    WHERE youtube_id IN (SELECT key FROM json_each(:j))
_ACERVO_PAIS_CHAVE = 'acervo_pais_v1'
# 14/12/26 (leva36, fatia 2): 'acervo_variado_v1', a 2ª passada, só sobre a categoria 'variado' (o que os bares no Variado
# pediram e tocou, país desconhecido): cada clipe com ARTISTA confirmado vai pra categoria do par dele (Iron Maiden → rock,
# Legião → rock_br, Gusttavo → sertanejo); sem artista confirmado FICA em 'variado' (continua na rotação do Variado legado e
# nunca entra em canal filtrado). Rollback = o mesmo UPDATE, com o JSON de 'acervo_variado_v1_rollback'.
_ACERVO_VARIADO_CHAVE = 'acervo_variado_v1'
# 14/12/26 (leva36, fatia 3): 'acervo_cru_v1', a 3ª passada, só sobre os PEDIDOS ('pedido_publico') que entraram em 'rock':
# o artista da BASE cujo gênero cru é metal ou punk (Iron Maiden, Ramones) vai pra 'metal' / 'punk', o só-blues (B.B. King)
# pra 'blues' (pubshow_estilo.CRU_CAT / _cat_crua). O ROCK CURADO (Rock Clips, com Metallica e Black Sabbath de propósito)
# não é tocado. Rollback = o mesmo UPDATE, com o JSON de 'acervo_cru_v1_rollback'. No Garage (14/12): 256 pedidos → metal,
# 17 → punk, que o 🎶 Variado legado continua tocando (_LEGADO_PEDIDOS em _videos_do_canal).
_ACERVO_CRU_CHAVE = 'acervo_cru_v1'
# 14/12/26 (leva36, fatia 3): 'acervo_variado_v2' = a passada da fatia 2 de novo, porque pop e rap do Brasil ganharam categoria
# (pop_br, rap_br): o 'variado' que sobrou com artista da base desses pares vai pra categoria dele (no Garage: 13 + 4).
_ACERVO_VARIADO2_CHAVE = 'acervo_variado_v2'
_CRU_MOVE = frozenset(pubshow_estilo.CRU_CAT.values()) | {'blues'}   # pra onde a 'acervo_cru_v1' pode mover
_ACERVO_PAIS_FEITO = {}   # {(caminho do banco, chave): True}: depois da 1ª vez, o before_request não abre o banco


def _acervo_pais_plano(linhas, busca, banco=True, variado=False, cru=False):
    """O que a 'acervo_pais_v1' faria (sem gravar; a migração em seco do JSON da TV usa a mesma função).
    linhas = [(youtube_id, titulo, artista, categoria, subcategoria)]; busca = {youtube_id: (titulo, canal, oficial,
    topic)} do acervo vivo (o pedido_publico guarda só o título). Devolve ({youtube_id: (categoria velha, nova)},
    Counter do que os 'variado' dariam).
    variado=True (14/12/26, fatia 2, 'acervo_variado_v1'): só as linhas 'variado'; move as de artista confirmado pra
    categoria do par (categoria_de_entrada); 'sem_estilo' = fica em 'variado' (não entra em mud).
    cru=True (14/12/26, fatia 3, 'acervo_cru_v1'): só as linhas 'rock' de pedido_publico; a de artista da BASE cujo gênero
    cru manda pra 'metal', 'punk' ou 'blues' (categoria_de_entrada com o par rock de fora aceso) move; o resto fica."""
    from collections import Counter
    itens, cat_de = [], {}
    for yid, tit, art, cat, sub in linhas:
        if variado and cat != 'variado':
            continue
        if cru and not (cat == 'rock' and (sub or '') == 'pedido_publico'):
            continue
        if cat != 'variado' and cat not in pubshow_estilo.CAT_PAR:
            continue
        if (sub or '') == 'pedido_publico':
            bv = busca.get(yid)
            if bv:
                t, c, of, tp = bv
                it = {'id': yid, 'titulo': _yt_titulo_limpo(t or '', (c or '') if (of or tp) else '', {}),
                      'titulo_original': (t or '')[:100], 'canal': (c or '')[:40], 'oficial': bool(of), 'topic': bool(tp)}
            else:
                it = {'id': yid, 'titulo': tit or '', 'titulo_original': (tit or '')[:100], 'canal': ''}
        else:
            it = {'id': yid, 'titulo': tit or '', 'titulo_original': (tit or '')[:100], 'canal': (art or '')[:40],
                  'artista': art or '', 'acervo': True}
        itens.append(it)
        cat_de[yid] = cat
    fichas = pubshow_estilo.classificar_ficha(itens, espera=None, banco=banco)
    mud, var = {}, Counter()
    for yid, cat in cat_de.items():
        f = fichas.get(yid)
        if cru:
            nova = pubshow_estilo.categoria_de_entrada(f, frozenset([('rock', 'fora')]))
            if nova != cat and nova in _CRU_MOVE and (f or {}).get('fonte') == 'base':
                mud[yid] = (cat, nova)
            continue
        if cat == 'variado':
            nova = pubshow_estilo.categoria_de_entrada(f)
            var[nova] += 1
            # (revisão 14/12) só a base revisada e a correção manual movem o 'variado'; a IA (certeza alta com país) não,
            # porque o ensaio em seco só mediu a base
            if variado and nova != pubshow_estilo.SEM_ESTILO and (f or {}).get('fonte') in ('base', 'manual'):
                mud[yid] = (cat, nova)
            continue
        if pubshow_estilo.veredito(f, frozenset([pubshow_estilo.CAT_PAR[cat]])) != 'fora':
            continue
        nova = pubshow_estilo.categoria_de_entrada(f)
        if nova != cat:
            mud[yid] = (cat, nova)
    return mud, var


def _acervo_pais_migrar(chave=_ACERVO_PAIS_CHAVE, variado=False, cru=False):
    """A 'acervo_pais_v1' (comentário acima) e, com chave=_ACERVO_VARIADO_CHAVE e variado=True, a 'acervo_variado_v1'
    (14/12/26, fatia 2); com chave=_ACERVO_CRU_CHAVE e cru=True, a 'acervo_cru_v1' (14/12/26, fatia 3). Devolve
    {youtube_id: (velha, nova)} do que mudou ({} se nada ou já feito). Nunca levanta: erro fica no log e o request segue
    (tenta de novo no próximo processo)."""
    import json as _json
    from collections import Counter
    try:
        import pubshow_db as _psdb
        chave_db = (str(getattr(_psdb, 'DB_PATH', '') or ''), chave)
    except Exception:
        chave_db = ('', chave)
    if (_v := _ACERVO_PAIS_FEITO.get(chave_db)) is True or (_v and _time.time() < _v):   # erro: tenta de novo em 10 min
        return {}
    conn = None
    try:
        conn = get_pubshow_db()
        conn.execute('CREATE TABLE IF NOT EXISTS pubshow_meta (chave TEXT PRIMARY KEY, valor TEXT)')
        conn.commit()
        if conn.execute('SELECT 1 FROM pubshow_meta WHERE chave=?', (chave,)).fetchone():
            _ACERVO_PAIS_FEITO[chave_db] = True
            return {}
        if len(pubshow_estilo.BASE) < 3000:
            # 14/12/26 (revisão 1a): pubshow_artistas.jsonl fora do deploy = BASE vazia: a migração mandaria o curado
            # inteiro pra 'sem_estilo' e gravaria a marca. Não roda e não marca: o próximo boot com a base tenta
            _ACERVO_PAIS_FEITO[chave_db] = True
            log.error('[PUBSHOW] acervo por país (%s) NÃO rodou: a base de artistas tem só %d chave(s)',
                      chave, len(pubshow_estilo.BASE))
            return {}
        # só o que está ATIVO (o que toca) e o que a quarentena vai religar (14/12/26, revisão 1a: senão volta na
        # categoria velha); o desligado de vez (os shows de SHOWS_FORA, o que o admin tirou) fica como está
        linhas = [tuple(r) for r in conn.execute(
            'SELECT youtube_id, titulo, artista, categoria, subcategoria FROM pubshow_videos WHERE (ativo=1 OR youtube_id '
            'IN (SELECT youtube_id FROM pubshow_video_quarentena WHERE religar=1))'
            + (" AND categoria='variado'" if variado else " AND categoria='rock' AND subcategoria='pedido_publico'" if cru else '')).fetchall()]
        pp = [r[0] for r in linhas if (r[4] or '') == 'pedido_publico']
        busca = {}
        try:
            for i in range(0, len(pp), 400):
                parte = pp[i:i + 400]
                busca.update({r[0]: (r[1], r[2], r[3], r[4]) for r in conn.execute(
                    f"""SELECT youtube_id, titulo, canal, oficial, topic FROM pubshow_busca_videos
                        WHERE youtube_id IN ({','.join('?' * len(parte))})""", tuple(parte)).fetchall()})
        except sqlite3.OperationalError:
            pass                         # banco sem o acervo vivo: o pedido_publico vale pelo título
        conn.close()
        conn = None
        mud, var = _acervo_pais_plano(linhas, busca, variado=variado, cru=cru)
        conn = get_pubshow_db()
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT 1 FROM pubshow_meta WHERE chave=?', (chave,)).fetchone():
            conn.rollback()              # outro processo fez enquanto este classificava
            _ACERVO_PAIS_FEITO[chave_db] = True
            return {}
        for yid, (velha, nova) in mud.items():
            conn.execute('UPDATE pubshow_videos SET categoria=? WHERE youtube_id=? AND categoria=?', (nova, yid, velha))
        conn.execute('INSERT OR REPLACE INTO pubshow_meta (chave, valor) VALUES (?, ?)',
                     (chave + '_rollback', _json.dumps({y: v for y, (v, _n) in mud.items()})))
        conn.execute("INSERT OR REPLACE INTO pubshow_meta (chave, valor) VALUES (?, datetime('now') || ' movidos=' || ?)",
                     (chave, str(len(mud))))
        conn.commit()
        _ACERVO_PAIS_FEITO[chave_db] = True
        canais = {r[0]: r[1] for r in conn.execute(
            'SELECT categoria, COUNT(*) FROM pubshow_videos WHERE ativo=1 GROUP BY categoria').fetchall()}
        conn.close()
        conn = None
        if mud:
            _bump_videos_version()       # as TVs abertas trocam a lista em memória
        log.info('[PUBSHOW] acervo por país (%s): %d clipe(s) mudaram de categoria; saíram %s; entraram %s; '
                 'clipes por canal agora %s; os %d "variado" dariam %s; rollback em pubshow_meta %s_rollback',
                 chave, len(mud), dict(Counter(v for v, _n in mud.values())), dict(Counter(n for _v, n in mud.values())),
                 {k: canais.get(k, 0) for k in pubshow_estilo.CAT_PAR}, sum(var.values()), dict(var), chave)
        return mud
    except Exception as ex:
        try:
            if conn is not None:
                conn.rollback()
        except Exception:
            pass
        _ACERVO_PAIS_FEITO[chave_db] = _time.time() + 600   # 14/12/26 (revisão 1a): sem marca gravada, tenta de novo em 10 min
        log.error('[PUBSHOW] acervo por país (%s) falhou: %s', chave, ex, exc_info=True)
        return {}
    finally:
        if conn is not None:
            conn.close()


@pubshow_bp.before_request
def _acervo_pais_antes():
    """🎸 13/12/26 (leva36): roda a 'acervo_pais_v1' 1 vez (depois é um dicionário em memória). Nunca responde nada.
    14/12/26 (fatia 2): depois dela, a 'acervo_variado_v1' (a categoria 'variado' arrumada pelo artista), também 1 vez.
    14/12/26 (fatia 3): depois, a 'acervo_cru_v1' (os pedidos de metal, punk e blues que entraram em 'rock'), também 1 vez."""
    try:
        _acervo_pais_migrar()
    except Exception:
        pass
    try:
        _acervo_pais_migrar(_ACERVO_VARIADO_CHAVE, variado=True)
    except Exception:
        pass
    try:
        _acervo_pais_migrar(_ACERVO_CRU_CHAVE, cru=True)
    except Exception:
        pass
    try:
        _acervo_pais_migrar(_ACERVO_VARIADO2_CHAVE, variado=True)   # fatia 3: pop_br e rap_br que ficaram em 'variado'
    except Exception:
        pass


def _karaoke_ordem(conn, bid):
    """As músicas pendentes do bar na ORDEM REAL da TV (a mesma do /api/status), com cache de 3 s."""
    agora = _time.time()
    hit = _KARAOKE_ORDEM.get(bid)
    if hit and agora - hit[0] < _KARAOKE_ORDEM_SEG:
        return hit[1]
    real = list(_ordem_fila_musica(_musicas_pendentes(conn, bid), _ultimas_tocadas(conn, bid)))
    if len(_KARAOKE_ORDEM) > 500:
        _KARAOKE_ORDEM.clear()
    _KARAOKE_ORDEM[bid] = (agora, real)
    return real


def _karaoke_cid_oculto(conn, bid, ip_cliente):
    """🙈 O dono escondeu o nome deste celular nas últimas 12 h: o pedido novo dele já nasce como "Convidado"."""
    c = _K.cid(ip_cliente)
    if not c or '#' not in (ip_cliente or ''):
        return False
    return bool(conn.execute(
        "SELECT 1 FROM pubshow_pedidos WHERE business_id=? AND karaoke=1 AND karaoke_nome_oculto=1 "
        "AND ip_cliente LIKE ? AND created_at >= datetime('now', '-12 hours') LIMIT 1",
        (bid, '%#' + c)).fetchone())


def _karaoke_nome_repetido(b, nome, ip_cliente):
    """Dois 'João' na fila: o mesmo nome já está esperando, vindo de OUTRO celular (o mesmo celular cai no 1 por vez)."""
    alvo = _K.norm(_K.nome_curto(nome))   # "João" e "joao" são o mesmo nome na TV
    if not alvo:
        return False
    meu = _K.cid(ip_cliente)
    # 🎤 03/11/26 (V2a): com a cobrança, quem está pagando o PIX (vivo) também segura o nome
    _st = "status IN ('pendente','aguardando_ok')"
    if _K.pix_bares():
        _st = ("(status IN ('pendente','aguardando_ok') OR (status='aguardando_pix' AND karaoke_pago=1 "
               "AND created_at >= datetime('now','-15 minutes')))")
    conn = get_pubshow_db()
    try:
        rows = conn.execute(
            f"""SELECT nome_cliente, ip_cliente FROM pubshow_pedidos
                 WHERE business_id=? AND karaoke=1 AND {_st}
                   AND created_at >= {_JANELA_FILA}""", (b['id'],)).fetchall()
    except Exception as ex:
        log.warning('[PUBSHOW] karaokê: conferência do nome repetido falhou: %s', ex)
        return False
    finally:
        conn.close()
    return any(_K.norm(_K.nome_curto(r['nome_cliente'] or '')) == alvo and _K.cid(r['ip_cliente']) != meu for r in rows)


def _karaoke_pedido_resp(conn, row, pedido_id, status):
    """O pedaço do karaokê no /api/pedido-status: pulado, falhou, acabou, a música, o bloco do palco (na espera) e,
    quando acabou, onde a pessoa está no ranking ("Tu tá em 3º...")."""
    _pul = int(row['karaoke_pulado'] or 0)
    acabou = status == 'exibido' and (bool(_pul) or _karaoke_pedido_acabou(
        conn, row['business_id'], pedido_id, row['exibido_at'], row['youtube_id']))
    out = {'karaoke': True, 'pulado': bool(_pul), 'falhou': _pul == 2, 'acabou': acabou,
           'titulo': _K.titulo_limpo(row['titulo_pedido'] or '', row['youtube_id'], _K.acervo_por_id())}
    b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (row['business_id'],)).fetchone()
    b = dict(b) if b else None
    out['ligado'] = _K.ligado(b)
    if 'karaoke_pago' in row.keys() and row['karaoke_pago']:
        return _karaoke_resp_pago(conn, row, pedido_id, status, out, b)   # 🎤 03/11/26 (V2a): sem ranking e com a tabela 2.3
    if not out['ligado']:
        return out
    if status in ('pendente', 'aguardando_ok'):
        out['k'] = _karaoke_bloco(conn, b)
    elif acabou and not _pul and not int(row['karaoke_sem_rank'] or 0):
        # 🎤 04/11/26 (B5): mesma regra da TV e do painel. Noite com música paga, ou cobrando: sem Rei, nem no celular
        if _K.pix_bares() and (_karaoke_cobranca(b) or _karaoke_noite(conn, b['id'])['pagas']):
            return out
        rank = _karaoke_ranking(conn, b)
        meu = (_K.cid(row['ip_cliente']), _K.nome_curto(row['nome_cliente'] or '').lower())
        pos = next((i + 1 for i, g in enumerate(rank) if (g['cid'], g['nome'].lower()) == meu), None)
        if pos:
            out['rank'] = {'pos': pos, 'n': rank[pos - 1]['musicas'],
                           'lider': {'nome': rank[0]['nome'], 'n': rank[0]['musicas']}}
    return out


def _karaoke_agora_br(conn):
    return conn.execute("SELECT datetime('now', '-3 hours')").fetchone()[0]


def _karaoke_dur(conn, yid):
    """Duração conhecida do vídeo (acervo curado, o que a busca leu, ou o acervo vivo/karaokê), ou None."""
    if not yid:
        return None
    try:
        d = _duracoes_conhecidas([yid], conn).get(yid)
        if d:
            return int(d)
        r = conn.execute('SELECT dur FROM pubshow_busca_videos WHERE youtube_id=?', (yid,)).fetchone()
        return int(r[0]) if r and r[0] else None
    except Exception:
        return None


def _karaoke_palco(conn, bid, folga=_K.PALCO_FOLGA_SEG):
    """A música de karaokê no palco AGORA: a última música de pedido que a TV começou neste bar, se for de karaokê, não
    foi pulada e ainda não acabou (duração + folga, ou 6 min sem a duração). Senão None. O ⏭️ Pular usa folga=0."""
    ph = ','.join('?' * len(TIPOS_MUSICA_PEDIDO))
    r = conn.execute(
        f"""SELECT id, tipo, nome_cliente, titulo_pedido, youtube_id, exibido_at, status, karaoke, karaoke_pulado,
                   karaoke_nome_oculto
              FROM pubshow_pedidos
             WHERE business_id=? AND status IN ('exibido','recusado') AND exibido_at IS NOT NULL
               AND created_at >= {_JANELA_FILA} AND tipo IN ({ph})
             ORDER BY exibido_at DESC, id DESC LIMIT 1""", (bid, *TIPOS_MUSICA_PEDIDO)).fetchone()
    if not r or not r['karaoke'] or r['karaoke_pulado'] or r['status'] != 'exibido':
        return None
    rel = _KARAOKE_TV.get(bid)
    if rel and _time.time() - rel[0] <= _KARAOKE_TV_SEG and rel[1] and rel[1] != r['id']:
        return None   # a TV disse que toca OUTRO pedido: este já saiu do palco
    if _K.acabou(r['exibido_at'], _karaoke_agora_br(conn), _karaoke_dur(conn, r['youtube_id']), folga=folga):
        return None
    return dict(r)


def _karaoke_pulado_alvo(conn, bid):
    """O pedido de karaokê que o ⏭️ Pular tira do ranking: o que a TV DISSE que está tocando (relato de até 15 s; 0 = a
    rotação, ninguém é marcado). Sem relato (TV antiga ou sem rede): a música no palco SEM a folga dos 30 s."""
    rel = _KARAOKE_TV.get(bid)
    if rel and _time.time() - rel[0] <= _KARAOKE_TV_SEG:
        if not rel[1]:
            return None
        r = conn.execute("SELECT id FROM pubshow_pedidos WHERE id=? AND business_id=? AND karaoke=1 AND status='exibido'",
                         (rel[1], bid)).fetchone()
        return r['id'] if r else None
    pk = _karaoke_palco(conn, bid, folga=0)
    return pk['id'] if pk else None


def _karaoke_pedido_acabou(conn, bid, pid, exibido_at, yid):
    """O pedido de karaokê que já passou na TV acabou? Outra música de pedido começou depois dele, ou passou o tempo."""
    if not exibido_at:
        return False
    ph = ','.join('?' * len(TIPOS_MUSICA_PEDIDO))
    depois = conn.execute(
        f"""SELECT 1 FROM pubshow_pedidos
             WHERE business_id=? AND id<>? AND exibido_at IS NOT NULL AND tipo IN ({ph})
               AND created_at >= {_JANELA_FILA}
               AND (exibido_at > ? OR (exibido_at = ? AND id > ?)) LIMIT 1""",
        (bid, pid, *TIPOS_MUSICA_PEDIDO, exibido_at, exibido_at, pid)).fetchone()
    return _K.acabou(exibido_at, _karaoke_agora_br(conn), _karaoke_dur(conn, yid), tem_depois=bool(depois))


def _karaoke_fila(conn, bid):
    """As músicas pendentes na ORDEM REAL da TV (a mesma do /api/status), com o nome de cada uma.
    🎤 09/11/26 (V2b): a fila é misturada; o tipo e o karaoke_pago vão junto pro _K.bloco separar os cantores (nomes e
    fila_n) do que toca antes de um cantor novo (a espera)."""
    real = _karaoke_ordem(conn, bid)[:30]
    ids = [r['id'] for r in real]
    if not ids:
        return []
    det = {r['id']: dict(r) for r in conn.execute(
        f"""SELECT id, tipo, nome_cliente, titulo_pedido, karaoke, karaoke_pago, karaoke_nome_oculto FROM pubshow_pedidos
             WHERE id IN ({','.join('?' * len(ids))})""", ids).fetchall()}
    return [det[i] for i in ids if i in det]


def _karaoke_ranking(conn, b):
    """O ranking da noite do bar (janela da fila: 12 h; depois do "Zerar a noite").
    🎤 03/11/26 (V2a): com a env PIX, a coluna da cobrança vem junto: música paga nunca conta (_K.conta_no_ranking)."""
    rows = conn.execute(
        f"""SELECT id, ip_cliente, nome_cliente, status, exibido_at, karaoke, karaoke_sem_rank, karaoke_pulado,
                   karaoke_nome_oculto{', karaoke_pago' if _K.pix_bares() else ''}
              FROM pubshow_pedidos
             WHERE business_id=? AND karaoke=1 AND status='exibido' AND created_at >= {_JANELA_FILA}""",
        (b['id'],)).fetchall()
    zer = b['karaoke_zerado_em'] if 'karaoke_zerado_em' in b.keys() else None
    return _K.ranking([dict(r) for r in rows], zer)


def _karaoke_bloco_montar(conn, b):
    if _K.pix_bares():
        # 🎤 03/11/26 (V2a, TRILHO_PIX item 7): cobrando, ou com música paga nesta noite (o freio pode ter desligado a
        # cobrança no meio dela), o Rei fica fora e entra "Hoje já cantaram". Noite só de grátis segue como sempre
        _cob = bool(_karaoke_cobranca(b))
        _noite = _karaoke_noite(conn, b['id'])
        if _cob or _noite['pagas']:
            bl = _K.bloco(_karaoke_palco(conn, b['id']), _karaoke_fila(conn, b['id']), [], votacao=_dia_da_votacao(),
                          pago=_cob, sem_rei=True, cantaram=_noite['pessoas'], voltou=_noite['voltou_ids'])
            if _cob:
                # 09/11/26 (revisão V2b, 2ª rodada): o "entra em Nº" de um cantor pago novo vem no bloco (cache de 5 s),
                # com a MESMA conta da chave 'karaoke' do /api/fila-info. A t1 não chama mais o fila-info a cada tick
                bl['karaoke'] = _fila_estimativa(_fila_real_e_frente(
                    conn, b['id'], _musicas_pendentes(conn, b['id']), karaoke=True)[1]['karaoke'])
            return bl
    return _K.bloco(_karaoke_palco(conn, b['id']), _karaoke_fila(conn, b['id']), _karaoke_ranking(conn, b),
                    votacao=_dia_da_votacao())


def _karaoke_bloco(conn, b):
    """O bloco 'karaoke' (palco, fila por nome, rei) com cache de _K.CACHE_SEG s por bar."""
    agora = _time.time()
    hit = _KARAOKE_CACHE.get(b['id'])
    if hit and agora - hit[0] < _K.CACHE_SEG:
        return hit[1]
    bl = _karaoke_bloco_montar(conn, b)
    if len(_KARAOKE_CACHE) > 500:
        _KARAOKE_CACHE.clear()
    _KARAOKE_CACHE[b['id']] = (agora, bl)
    return bl


# ── 🎤 03/11/26 (V2a): cobrança no karaokê ───────────────────────────────────────────────────────────────────────────
# Chave: _karaoke_cobranca. Preço, textos e contas puras: pubshow_karaoke.py. O pedido segue 'musica_externa', com a marca
# karaoke_pago=1: valor=0 até a TV começar, valor_cobrado=3,00 desde o QR, valor=1,50 quando canta. Nenhuma devolução sai
# sem uma pessoa: "PIX a devolver" na ponte, "Devoluções esperando seu OK" no split. O Asaas nunca entra aqui.
_KARAOKE_FALHA_MIN = 15          # o aviso "a Efí falhou" do painel vale 15 min depois da última falha
_KARAOKE_VARRE_SEG = 600         # o robô varre a cada 10 min
_KARAOKE_VARRE_BAR_SEG = 60      # o /api/status varre 1 vez por minuto por bar
_karaoke_varre_ultima = [float('-inf')]
_KARAOKE_VARRE_BAR = {}


def _karaoke_rota_pix(b):
    """TRILHO_PIX item 2: por onde sai o PIX do karaokê deste bar. O _rota_efi NÃO muda (o Garage segue no Asaas pro resto).
    Bar da lista PIX: o trilho que o bar já tem; sem trilho, a ponte, se a conta Efí do PubShow está configurada. Botão de
    emergência PUBSHOW_GATEWAY=asaas ou Efí sem configuração = None (grátis, o painel diz por quê)."""
    if not _K.pix_bares() or not _K.pix_permitido(b):
        return None
    rota = _rota_efi(b)
    if rota:
        return rota
    if (os.environ.get('PUBSHOW_GATEWAY') or '').strip().lower() == 'asaas':
        return None
    return 'ponte' if _efi_cli_ok() else None


def _karaoke_cobranca(b):
    """A chave: 'ponte' ou 'split' se pedido NOVO deste bar paga agora; senão None. Env PIX vazia: nada mais roda."""
    if not _K.pix_bares():
        return None
    rota = _karaoke_rota_pix(b)
    return rota if _K.cobra(b, rota) else None


def _karaoke_pix_falhou(bid, limpar=False):
    """TRILHO_PIX item 6: grava (ou limpa) quando a Efí falhou ao criar o PIX deste bar. O painel avisa em destaque. Erro
    aqui nunca atrapalha o cliente."""
    try:
        conn = get_pubshow_db()
        try:
            if limpar:
                conn.execute('UPDATE pubshow_businesses SET karaoke_pix_falha_em=NULL WHERE id=? '
                             'AND karaoke_pix_falha_em IS NOT NULL', (bid,))
            else:
                conn.execute("UPDATE pubshow_businesses SET karaoke_pix_falha_em=datetime('now') WHERE id=?", (bid,))
            conn.commit()
        finally:
            conn.close()
    except Exception as ex:
        log.warning('[PUBSHOW] karaokê: aviso de falha do PIX do bar %s não gravou: %s', bid, ex)


def _karaoke_falha_recente(b):
    """A Efí falhou nos últimos 15 min? (o aviso do painel)"""
    try:
        q = datetime.strptime(str(b.get('karaoke_pix_falha_em') or '')[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return False
    return (datetime.utcnow() - q).total_seconds() < _KARAOKE_FALHA_MIN * 60


def _karaoke_pix_validade(row):
    """Quanto falta pro PIX desta linha paga vencer: {'expira_min': N, ...}. Ponte: 15 min do QR. Split: a cobrança. Vazio se
    não deu pra ler. 04/11/26 (B3): a tela usa só os minutos. Relógio de Brasília estaria errado em Manaus."""
    try:
        if row.get('efi_txid'):
            ini = datetime.strptime(str(row.get('created_at') or '')[:19], '%Y-%m-%d %H:%M:%S')
            return _efi_validade((ini + timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M:%S'))
        conn = get_pubshow_db()
        try:
            c = conn.execute('SELECT expira_em FROM pubshow_pay_cobrancas WHERE pedido_id=?', (row['id'],)).fetchone()
        finally:
            conn.close()
        return _efi_validade(c['expira_em']) if c else {}
    except Exception:
        return {}


def _karaoke_trava_pix(b, ip_cliente, cid):
    """Tudo o que barra ANTES do QR. None = pode gerar o PIX. {'reabrir': linha} = já tem PIX vivo: volta pra ele, mesmo
    que escolheu outra música. {'erro', 'erro_tipo', 'meu'} = barrou, com o texto do celular. Identifica pelo id do
    celular: trocar o Wi-Fi pelo 4G muda o IP, não o celular."""
    quem, val = ('ip_cliente LIKE ?', '%#' + cid) if cid else ('ip_cliente=?', ip_cliente)
    conn = get_pubshow_db()
    try:
        na_fila = conn.execute(
            f"""SELECT id FROM pubshow_pedidos WHERE business_id=? AND {quem} AND karaoke=1
                 AND status IN ('pendente','aguardando_ok') AND created_at >= {_JANELA_FILA}
                 ORDER BY id DESC LIMIT 1""", (b['id'], val)).fetchone()
        if na_fila:
            return {'erro': _K.MSG_JA_NA_FILA, 'erro_tipo': 'karaoke_na_fila', 'meu': na_fila[0]}
        for r in conn.execute(
                f"""SELECT * FROM pubshow_pedidos WHERE business_id=? AND {quem} AND karaoke_pago=1
                     AND status='aguardando_pix' AND COALESCE(pix_payload,'')<>''
                     AND created_at >= datetime('now','-30 minutes') ORDER BY id DESC""", (b['id'], val)).fetchall():
            if (_ponte_pix_vivo(r) if r['efi_txid'] else _efi_pix_vivo(r['id'])):
                return {'reabrir': r}
        if _karaoke_pagas_celular(conn, b['id'], ip_cliente) >= _K.teto_celular():
            return {'erro': _K.MSG_TETO_CELULAR.format(n=_K.teto_celular()), 'erro_tipo': 'karaoke_teto'}
        # 🎤 09/11/26 (V2b): só o grupo pago (👑, ⚡ e cantor pago) conta no teto. A fila é misturada: 25 grátis
        # esperando não barram a venda do cantor, que passa na frente delas (o ⚡ no PIX também não passa por este teto)
        fila = conn.execute(f"SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status='pendente' "
                            f"AND created_at >= {_JANELA_FILA} "
                            f"AND (tipo IN ('vip','flash') OR COALESCE(karaoke_pago,0)=1)", (b['id'],)).fetchone()[0]
        if fila >= MAX_FILA:
            return {'erro': _K.MSG_FILA_CHEIA, 'erro_tipo': 'karaoke_fila_cheia'}
    finally:
        conn.close()
    return None


def _karaoke_pagas_celular(conn, bid, ip_cliente):
    """Quantas pagas este celular tem na noite, contando a fila. É a conta do teto de 5. Devolvida não conta."""
    ip = ip_cliente or ''
    quem, val = ('ip_cliente LIKE ?', '%#' + _K.cid(ip)) if '#' in ip else ('ip_cliente=?', ip)
    return conn.execute(
        f"""SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND {quem} AND karaoke_pago=1
             AND status IN ('pendente','aguardando_ok','exibido') AND created_at >= {_JANELA_FILA}""",
        (bid, val)).fetchone()[0]


def _karaoke_pago_na_fila(conn, bid, pid):
    """Outro pedido pago do mesmo celular já está na fila? (o 2º PIX de quem abriu 2 e pagou os 2)"""
    r = conn.execute('SELECT ip_cliente FROM pubshow_pedidos WHERE id=?', (pid,)).fetchone()
    c = _K.cid(r['ip_cliente']) if r else ''
    if not c:
        return False
    quem, val = ('ip_cliente LIKE ?', '%#' + c) if '#' in (r['ip_cliente'] or '') else ('ip_cliente=?', r['ip_cliente'])
    return bool(conn.execute(
        f"""SELECT 1 FROM pubshow_pedidos WHERE business_id=? AND id<>? AND karaoke_pago=1 AND {quem}
             AND status IN ('pendente','aguardando_ok') AND created_at >= {_JANELA_FILA} LIMIT 1""",
        (bid, pid, val)).fetchone())


def _karaoke_status_pago(conn, pid, bid):
    """Para onde vai a linha PAGA quando o PIX cai: 'pendente' (fila) ou 'recusado' (a devolver: modo desligado, ou o mesmo
    celular já tem outra paga na fila). None = não é linha paga. O freio não entra aqui: PIX que já saiu entra e canta."""
    p = conn.execute('SELECT karaoke_pago FROM pubshow_pedidos WHERE id=?', (pid,)).fetchone()
    if not p or not p['karaoke_pago']:
        return None
    b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
    if not _K.ligado(dict(b) if b else None) or _karaoke_pago_na_fila(conn, bid, pid):
        return 'recusado'
    return 'pendente'


def _karaoke_pos_pix(conn, pid, novo):
    """Logo depois do UPDATE de status da confirmação, na transação de quem chama (ponte e split). Na fila: created_at=agora
    (quem pagou antes canta antes, mesmo tendo aberto o QR depois). Recusado: o código certo pro celular e valor=0."""
    r = conn.execute('SELECT business_id, karaoke_pago FROM pubshow_pedidos WHERE id=?', (pid,)).fetchone()
    if not r or not r['karaoke_pago']:
        return
    if novo == 'pendente':
        conn.execute("UPDATE pubshow_pedidos SET created_at=datetime('now') WHERE id=?", (pid,))
    elif novo == 'recusado':
        cod = _K.PULADO_PIX_A_MAIS if _karaoke_pago_na_fila(conn, r['business_id'], pid) else _K.PULADO_FECHOU
        conn.execute('UPDATE pubshow_pedidos SET valor=0, karaoke_pulado=? WHERE id=?', (cod, pid))
    _karaoke_cache_limpar(r['business_id'])


def _karaoke_on_pago(conn, cob):
    """Split: o PIX Efí da cobrança do karaokê caiu. Roda dentro da transação do pubshow_pay.confirmar (sem commit).
    True = entrou na fila. False = o módulo marca a devolução (que espera o OK de uma pessoa). cob['karaoke_tardio'] = o
    módulo já decidiu devolver (cancelada, ou PIX depois do prazo): aqui só grava o pago_em e o motivo, senão a linha fica
    fora das telas de devolução."""
    pid, bid = cob['pedido_id'], cob['business_id']
    if cob.get('karaoke_tardio'):
        n = conn.execute("UPDATE pubshow_pedidos SET status='recusado', valor=0, karaoke_pulado=?, "
                         "pago_em=COALESCE(pago_em, datetime('now')) WHERE id=? AND business_id=? AND status='aguardando_pix'",
                         (_K.PULADO_PIX_TARDE, pid, bid)).rowcount
        if not n:   # desistiu antes (já está recusado): o PIX caiu depois
            conn.execute("UPDATE pubshow_pedidos SET karaoke_pulado=?, pago_em=COALESCE(pago_em, datetime('now')) "
                         "WHERE id=? AND business_id=? AND status='recusado' AND karaoke_pago=1",
                         (_K.PULADO_PIX_DEPOIS, pid, bid))
        return False
    novo = _status_apos_pix(conn, pid)
    n = conn.execute("UPDATE pubshow_pedidos SET status=?, pago_em=COALESCE(pago_em, datetime('now')) "
                     "WHERE id=? AND business_id=? AND status='aguardando_pix' AND estornado_em IS NULL",
                     (novo, pid, bid)).rowcount
    if n != 1:
        return False
    _karaoke_pos_pix(conn, pid, novo)
    return novo != 'recusado'


def _karaoke_devolver(conn, bid, pid, codigo, de=('pendente',)):
    """A função única de "pagou e não vai cantar", nos 2 trilhos. Só SQL, na transação de quem chama, sem rede: a linha vira
    recusado, valor=0, com o código. Só linha paga, e só se ainda não entrou num repasse (o bar já recebeu: fica como
    está, a mesma regra do _tirar_da_fila). Ponte: para aqui e cai em "PIX a devolver". Split: marca a cobrança
    "esperando seu OK". True se ESTA chamada devolveu."""
    n = conn.execute(
        f"""UPDATE pubshow_pedidos SET status='recusado', valor=0, karaoke_pulado=?
             WHERE id=? AND business_id=? AND karaoke_pago=1 AND repasse_manual_id IS NULL
               AND status IN ({','.join('?' * len(de))})""", (int(codigo), pid, bid, *de)).rowcount
    if n != 1:
        return False
    if pubshow_pay is not None and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                                "AND name='pubshow_pay_cobrancas'").fetchone():
        pubshow_pay.marcar_devolucao_manual(conn, pid, _K.MOTIVO_PULADO.get(int(codigo), 'karaokê'))
    _karaoke_cache_limpar(bid)
    return True


def _karaoke_varrer_linhas(conn, rows):
    """Linhas pagas na fila: passou de PAGO_MAX_H ou o bar saiu do modo → recusado, 5 (a devolver). Quem chama dá o commit."""
    bares, n = {}, 0
    for r in rows:
        if r['business_id'] not in bares:
            _b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (r['business_id'],)).fetchone()
            bares[r['business_id']] = dict(_b) if _b else None
        if r['velho'] or not _K.ligado(bares[r['business_id']]):
            if _karaoke_devolver(conn, r['business_id'], r['id'], _K.PULADO_FECHOU):
                n += 1
    return n


_SQL_KARAOKE_VARRE = (f"SELECT id, business_id, (created_at < datetime('now', '-{_K.PAGO_MAX_H} hours')) AS velho "
                      "FROM pubshow_pedidos WHERE karaoke_pago=1 AND status='pendente'")


def _karaoke_varrer(forcar=False):
    """Varredor do robô (no máximo 1 vez a cada 10 min): olha a linha paga em qualquer estado das envs. Assim esvaziar a env
    não deixa pago de ontem tocar hoje. Devolve quantas viraram "a devolver"."""
    agora = _time.monotonic()
    if not forcar and agora - _karaoke_varre_ultima[0] < _KARAOKE_VARRE_SEG:
        return 0
    _karaoke_varre_ultima[0] = agora
    conn = get_pubshow_db()
    try:
        rows = conn.execute(_SQL_KARAOKE_VARRE).fetchall()
        if not rows:
            return 0
        n = _karaoke_varrer_linhas(conn, rows)
        conn.commit()
    finally:
        conn.close()
    if n:
        log.warning('[PUBSHOW] karaokê: %s pago(s) saíram da fila sem cantar: vão pro "PIX a devolver"', n)
    return n


def _karaoke_varrer_bar(conn, bid):
    """O mesmo varredor no /api/status deste bar (1 vez por minuto): a TV que abre não toca o pago de ontem."""
    agora = _time.monotonic()
    if agora - _KARAOKE_VARRE_BAR.get(bid, float('-inf')) < _KARAOKE_VARRE_BAR_SEG:
        return 0
    if len(_KARAOKE_VARRE_BAR) > 500:
        _KARAOKE_VARRE_BAR.clear()
    _KARAOKE_VARRE_BAR[bid] = agora
    rows = conn.execute(_SQL_KARAOKE_VARRE + ' AND business_id=?', (bid,)).fetchall()
    if not rows:
        return 0
    n = _karaoke_varrer_linhas(conn, rows)
    conn.commit()
    return n


def _karaoke_noite(conn, bid):
    """O que aconteceu nesta noite (12 h): cantadas (pagas), bar (R$ que fica pro bar), fila (pagas esperando), voltou
    (pagas que voltam pro cliente), pagas (com PIX: o Rei fica fora), pessoas (quem já cantou, pago ou grátis: nunca
    músicas, senão a TV contaria quanto alguém gastou) e voltou_ids (o "Não veio": a TV esquece que já tocou)."""
    r = conn.execute(
        f"""SELECT COALESCE(SUM(karaoke_pago=1 AND status='exibido'),0) AS cantadas,
                   COALESCE(SUM(CASE WHEN karaoke_pago=1 AND status='exibido' THEN valor ELSE 0 END),0) AS bar,
                   COALESCE(SUM(karaoke_pago=1 AND status='pendente'),0) AS fila,
                   COALESCE(SUM(karaoke_pago=1 AND status='recusado' AND pago_em IS NOT NULL),0) AS voltou,
                   COALESCE(SUM(karaoke_pago=1 AND pago_em IS NOT NULL),0) AS pagas
              FROM pubshow_pedidos WHERE business_id=? AND karaoke=1 AND created_at >= {_JANELA_FILA}""", (bid,)).fetchone()
    pessoas = {_K.cid(x['ip_cliente']) for x in conn.execute(
        f"""SELECT ip_cliente FROM pubshow_pedidos WHERE business_id=? AND karaoke=1 AND status='exibido'
             AND COALESCE(karaoke_pulado,0)=0 AND created_at >= {_JANELA_FILA}""", (bid,)).fetchall()}
    voltou_ids = [x['id'] for x in conn.execute(
        f"""SELECT id FROM pubshow_pedidos WHERE business_id=? AND karaoke_pago=1 AND status='pendente'
             AND COALESCE(karaoke_faltas,0)>0 AND created_at >= {_JANELA_FILA}""", (bid,)).fetchall()]
    return {'cantadas': int(r['cantadas']), 'bar': round(float(r['bar']), 2), 'fila': int(r['fila']),
            'voltou': int(r['voltou']), 'pagas': int(r['pagas']), 'pessoas': len(pessoas), 'voltou_ids': voltou_ids}


def _karaoke_cantadas_n(conn, bid, de, ate):
    """Quantas das músicas pagas contadas na soma do período são karaokê (não são "momentos"). Com a env PIX vazia: 0, sem
    consulta nenhuma."""
    if not _K.pix_bares():
        return 0
    return somar_pagos(conn, bid, de, ate, 'casa', por='tipo').get('karaoke', {}).get('n', 0)


def _karaoke_texto_cobranca(b, rota):
    """A frase do cartão do painel: por que está grátis, ou que a cobrança está ligada."""
    return _K.motivo_gratis(b, rota) or (f'Cobrança ligada: {_K.PRECO_TXT} por vez no palco, no PIX. '
                                         f'{_karaoke_bar_txt(_K.PIX_TOTAL_CENT, b)} é do bar.')   # 💰 29/11/26: o plano


def _karaoke_painel_extra(conn, b, pk):
    """O que o cartão do karaokê do painel lê a cada 30 s, só em bar da lista PIX. modo_pago = cobrando, ou noite com música
    paga: sai o ranking e entra "Quem cantou hoje", na ordem em que cantaram, sem hora, sem número de músicas e sem posição.
    palco = o "Não veio". 04/11/26 (B4): cada vez paga é uma linha, com o "Não cantou, devolver" enquanto não entrou em repasse."""
    rota = _karaoke_rota_pix(b)
    cobrando = _K.cobra(b, rota)
    noite = _karaoke_noite(conn, b['id'])
    grupos = {}
    for r in conn.execute(
            f"""SELECT id, ip_cliente, nome_cliente, exibido_at, karaoke_nome_oculto, karaoke_pago, repasse_manual_id, valor_cobrado
                  FROM pubshow_pedidos
                 WHERE business_id=? AND karaoke=1 AND status='exibido' AND COALESCE(karaoke_pulado,0)=0
                   AND created_at >= {_JANELA_FILA} ORDER BY exibido_at, id""", (b['id'],)).fetchall():
        nome = _K.nome_curto(r['nome_cliente'] or '')
        pago = bool(r['karaoke_pago'])
        g = grupos.setdefault((_K.cid(r['ip_cliente']), nome.lower(), r['id'] if pago else 0),
                              {'nome': nome, 'pid': r['id'], 'oculto': False,
                               'devolver': pago and r['repasse_manual_id'] is None})
        if pago:   # 🎤 23/11/26: o "Não cantou" diz o valor DESTA linha (quem pagou R$ 3 antes do preço novo)
            g.update(valor_txt=_karaoke_txt_cent(_karaoke_cent(r)), bar_txt=_karaoke_bar_txt(_karaoke_cent(r), b))
        g['pid'] = r['id']
        g['oculto'] = g['oculto'] or bool(r['karaoke_nome_oculto'])
    palco = {}
    _pl = conn.execute('SELECT karaoke_pago, karaoke_faltas, valor_cobrado FROM pubshow_pedidos WHERE id=?', (pk['id'],)).fetchone() if pk else None
    if _pl and _pl['karaoke_pago']:
        faltas = int(_pl['karaoke_faltas'] or 0)
        fila_vazia = not conn.execute(f"SELECT 1 FROM pubshow_pedidos WHERE business_id=? AND status='pendente' AND karaoke=1 "
                                      f"AND created_at >= {_JANELA_FILA} LIMIT 1", (b['id'],)).fetchone()
        palco = {'pago': True, 'faltas': faltas, 'so_devolve': faltas >= 1 or fila_vazia,
                 'valor_txt': _karaoke_txt_cent(_karaoke_cent(_pl))}   # 🎤 23/11/26: o valor da linha
    return {'modo_pago': bool(cobrando or noite['pagas']), 'cobrando': bool(cobrando),
            'cobra_txt': _karaoke_texto_cobranca(b, rota), 'falha': bool(cobrando and _karaoke_falha_recente(b)),
            'placar': {k: noite[k] for k in ('cantadas', 'bar', 'fila', 'voltou')},
            'placar_txt': (f"Hoje: {noite['cantadas']} {'vez no palco' if noite['cantadas'] == 1 else 'vezes no palco'} · "
                           f"{_brl(noite['bar'])} pro bar · {noite['fila']} na fila · {noite['voltou']} voltou pro cliente"
                           if noite['pagas'] or cobrando else ''),
            'cantou': list(grupos.values()), 'palco': palco}


def _karaoke_painel_flags(bd):
    """O que o painel() passa pro cartão. karaoke_pix = env preenchida e cartão visível (a frase do motivo aparece até pro bar
    fora da lista); karaoke_cobrar_ok = o interruptor "💰 Cobrar" aparece (bar na lista, com rota Efí)."""
    if not (_K.pix_bares() and _K.permitido(bd) and 'modo_karaoke' in bd):
        # 🎤 23/11/26: os textos fixos do cartão leem o preço do _K (nunca número escrito no painel.html)
        return {'karaoke_pix': False, 'k_preco_txt': _K.PRECO_TXT, 'k_bar_txt': _karaoke_bar_txt(_K.PIX_TOTAL_CENT, bd)}
    rota = _karaoke_rota_pix(bd)
    cobrando = _K.cobra(bd, rota)
    return {'karaoke_pix': True, 'karaoke_cobrando': cobrando, 'karaoke_cobrar_on': _K.cobrar_aceso(bd),
            'karaoke_cobrar_ok': _K.pix_permitido(bd) and rota in ('ponte', 'split'),
            'karaoke_na_lista': _K.pix_permitido(bd), 'karaoke_cobra_txt': _karaoke_texto_cobranca(bd, rota),
            'karaoke_falha': bool(cobrando and _karaoke_falha_recente(bd)),
            'k_preco_txt': _K.PRECO_TXT, 'k_bar_txt': _karaoke_bar_txt(_K.PIX_TOTAL_CENT, bd)}   # 💰 29/11/26: o plano


def _karaoke_resp_pago(conn, row, pedido_id, status, out, b):
    """O /api/pedido-status de uma linha PAGA: nunca ranking, e os textos da tabela 2.3 do desenho. Vale em qualquer estado
    do modo (o dono desligou, o bar fechou): quem pagou sempre fica sabendo o que houve com o PIX dele."""
    _pul, tem_pix = int(row['karaoke_pulado'] or 0), bool(str(row['pago_em'] or '').strip())
    _kc = _karaoke_cent(row)   # 🎤 23/11/26: o que ESTA linha cobrou (quem pagou R$ 3 antes recebe de volta R$ 3)
    out.update(karaoke_pago=True, cobrado=_K.reais(_kc), cobrando=bool(_karaoke_cobranca(b)),
               karaoke_sair={'sair_pago': _karaoke_com_valor(_K.MSG_SAIR_PAGO, _kc),
                             'sair_talvez': _karaoke_com_valor(_K.MSG_SAIR_TALVEZ, _kc)})
    if out['cobrando'] and status in ('exibido', 'recusado'):
        # 🎤 04/11/26 (M3): com o teto batido a tela não oferece a próxima (a mesma conta da trava antes do QR)
        out['teto_batido'] = _karaoke_pagas_celular(conn, row['business_id'], row['ip_cliente']) >= _K.teto_celular()
    if status == 'recusado':
        out['karaoke_volta'] = _karaoke_com_valor(_K.texto_volta(_pul, tem_pix) or (
            _K.VOLTA_TXT[_K.PULADO_TIRADO] if tem_pix else _K.MSG_SAIU_SEM_PIX), _kc)
        out['karaoke_devolve'] = tem_pix
        if tem_pix:
            out['karaoke_prazo'] = _K.MSG_PRAZO   # 🎤 04/11/26 (B1): prazo e canal em toda tela de devolução
    elif status == 'aguardando_pix':
        val = _karaoke_pix_validade(dict(row, id=pedido_id))
        out['pix_min'] = val.get('expira_min', 0)   # 04/11/26 (B3): "Vale por 15 min", sem relógio
        out['pix_venceu'] = val.get('expira_min', 1) == 0
    elif status in ('pendente', 'aguardando_ok') and int(row['karaoke_faltas'] or 0):
        out['karaoke_faltou'] = _K.MSG_NAO_VEIO_FILA
    if out['ligado'] and status in ('pendente', 'aguardando_ok', 'aguardando_pix'):
        out['k'] = _karaoke_bloco(conn, b)
    return out


@pubshow_bp.route('/jukebox/<token>/karaoke-desistir/<int:pedido_id>', methods=['POST'])
def jukebox_karaoke_desistir(token, pedido_id):
    """"Desistir e sair da fila" do karaokê pago. Só o próprio celular (a mesma prova do c da tela do PIX), só linha paga.
    Com o PIX aberto, confere na Efí ANTES (molde do painel_recusar_pix): se já caiu, sai e a devolução fica pra uma pessoa.
    Efí fora do ar: a pessoa sai igual, sem ficar presa. Nada se perde: aqui nenhuma devolução é automática, e o PIX que
    aparecer depois vira "a devolver" (robô da ponte, confirmar do split). Música no palco: 409."""
    d = request.get_json(silent=True) or request.form
    _c = str(d.get('c') or '').strip()
    b = _bar_por_token(token)
    if not b or not re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _c):
        return jsonify({'ok': False, 'erro': 'nao_achei'}), 404
    conn = get_pubshow_db()
    try:
        r = conn.execute('SELECT * FROM pubshow_pedidos WHERE id=? AND business_id=? AND karaoke_pago=1',
                         (pedido_id, b['id'])).fetchone()
        if not r or not (r['ip_cliente'] or '').endswith('#' + _c):
            return jsonify({'ok': False, 'erro': 'nao_achei'}), 404
        status, txid_ponte = r['status'], r['efi_txid']
    finally:
        conn.close()
    if status == 'exibido':
        return jsonify({'ok': False, 'erro': 'no_palco'}), 409
    conferiu = False   # a Efí respondeu que o PIX ainda não caiu? Sem resposta, o texto não pode dizer "nada foi cobrado"
    if status == 'aguardando_pix':
        # A confirmação roda FORA de qualquer transação: 2 toques ou o robô ao mesmo tempo dão 1 resultado só
        try:
            if txid_ponte:
                with _efi_lock:
                    _efi_ultima_consulta.pop(pedido_id, None)   # sem o freio de 5 s: a pessoa clicou agora
                cli = _efi_cli()
                c = cli.consultar(txid_ponte) if cli is not None else {'erro': 'cliente'}
                conferiu = isinstance(c, dict) and not c.get('erro')
                if conferiu and c.get('pago'):
                    _efi_conferir_pedido(pedido_id, txid_ponte)
            else:
                cx = _pp_conn()
                try:
                    cobranca = cx.execute('SELECT txid, status FROM pubshow_pay_cobrancas WHERE pedido_id=?',
                                          (pedido_id,)).fetchone()
                    if cobranca and cobranca['status'] in ('criando', 'ativa', 'expirada'):
                        conferiu = bool(pubshow_pay.confirmar(cx, cobranca['txid'], on_pago=_pubshow_on_pago).get('ok'))
                finally:
                    cx.close()
        except Exception as ex:
            log.warning('[PUBSHOW] karaokê: conferir antes de desistir (pedido #%s) falhou: %s', pedido_id, ex)
    conn = get_pubshow_db()
    try:
        cod = _K.PULADO_DESISTIU
        if status == 'aguardando_pix' and conn.execute(
                "UPDATE pubshow_pedidos SET status='recusado', valor=0, karaoke_pulado=? "
                "WHERE id=? AND business_id=? AND status='aguardando_pix'", (cod, pedido_id, b['id'])).rowcount:
            conn.commit()
            try:
                if txid_ponte:
                    if _efi_cli() is not None:
                        _efi_cli().cancelar_cobranca(txid_ponte)
                else:
                    # Split: cancela a cobrança. O PIX que cair depois vira "esperando seu OK" (nunca devolve sozinho)
                    cx = _pp_conn()
                    try:
                        pubshow_pay.estornar(cx, pedido_id, motivo=_K.MOTIVO_PULADO[cod], business_id=b['id'])
                    finally:
                        cx.close()
            except Exception as ex:
                log.warning('[PUBSHOW] karaokê: cancelar o PIX do pedido #%s falhou: %s', pedido_id, ex)
            _karaoke_cache_limpar(b['id'])
            return jsonify({'ok': True, 'status': 'recusado', 'devolve': False,
                            'prazo': '' if conferiu else _K.MSG_PRAZO,
                            'msg': _K.MSG_SAIU_SEM_PIX if conferiu else
                            _karaoke_com_valor(_K.MSG_SAIU_TALVEZ, _karaoke_cent(r))})   # 🎤 23/11/26: o valor da linha
        # O PIX caiu no meio (ou já estava na fila): sai da fila e a devolução fica pra uma pessoa
        if _karaoke_devolver(conn, b['id'], pedido_id, cod, de=('pendente', 'aguardando_ok')):
            conn.commit()
            return jsonify({'ok': True, 'status': 'recusado', 'devolve': True, 'prazo': _K.MSG_PRAZO,
                            'msg': _karaoke_com_valor(_K.MSG_SAIU_COM_PIX, _karaoke_cent(r))})   # 🎤 23/11/26
        atual = conn.execute('SELECT status, pago_em, karaoke_pulado FROM pubshow_pedidos WHERE id=?', (pedido_id,)).fetchone()
        if atual and atual['status'] == 'exibido':
            return jsonify({'ok': False, 'erro': 'no_palco'}), 409
        # 2º toque: já saiu. Devolve o mesmo texto de quem saiu
        _dev = bool(atual and atual['pago_em'])
        return jsonify({'ok': True, 'status': atual['status'] if atual else 'recusado', 'devolve': _dev,
                        'prazo': _K.MSG_PRAZO if _dev else '',
                        'msg': _karaoke_com_valor(_K.texto_volta(atual['karaoke_pulado'], bool(atual['pago_em'])),
                                                  _karaoke_cent(r)) if atual else ''})   # 🎤 23/11/26: o valor da linha
    finally:
        conn.close()


@pubshow_bp.route('/painel/karaoke/cobrar', methods=['POST'])
@pubshow_login_required
def painel_karaoke_cobrar():
    """TRILHO_PIX item 5: o freio "💰 Cobrar R$ 3 pela vez no palco". Desligado: pedido novo sai grátis na hora; quem já pagou segue
    a tabela de estados (canta). Sem deploy e sem reiniciar. Só onde a env PIX permite; fora dela, 403."""
    b, erro = _karaoke_dono()
    if erro:
        return erro
    if not _K.pix_permitido(b):
        return jsonify({'ok': False, 'erro': 'karaoke_fora'}), 403
    d = request.get_json(silent=True) or request.form
    cobrar = _sim(d.get('cobrar'))
    conn = get_pubshow_db()
    try:
        conn.execute('UPDATE pubshow_businesses SET karaoke_cobrar=?, karaoke_pix_falha_em=NULL WHERE id=?',
                     (1 if cobrar else 0, b['id']))
        conn.commit()
    finally:
        conn.close()
    _karaoke_cache_limpar(b['id'])
    return jsonify({'ok': True, 'cobrar': cobrar})


@pubshow_bp.route('/painel/karaoke/<int:pid>/nao-veio', methods=['POST'])
@pubshow_login_required
def painel_karaoke_nao_veio(pid):
    """"Não veio" na vez paga. 1ª vez: o MESMO pedido volta pro fim da fila, sem pagar de novo (uma linha = um PIX). 2ª vez, ou
    fila vazia: recusado, 3 (a devolver). Pula a TV nos 2 casos. Duplo clique não conta 2 faltas: só age em 'exibido'."""
    b, erro = _karaoke_dono()
    if erro:
        return erro
    conn = get_pubshow_db()
    try:
        r = conn.execute('SELECT status, karaoke_pago, karaoke_faltas, repasse_manual_id FROM pubshow_pedidos '
                         'WHERE id=? AND business_id=?', (pid, b['id'])).fetchone()
        if not r or not r['karaoke_pago'] or r['status'] != 'exibido' or r['repasse_manual_id'] is not None:
            return jsonify({'ok': False, 'erro': 'fora_do_palco'}), 409
        palco = _karaoke_palco(conn, b['id'])
        if not palco or palco['id'] != pid:
            return jsonify({'ok': False, 'erro': 'fora_do_palco'}), 409
        fila_vazia = not conn.execute("SELECT 1 FROM pubshow_pedidos WHERE business_id=? AND status='pendente' "
                                      f"AND karaoke=1 AND created_at >= {_JANELA_FILA} LIMIT 1", (b['id'],)).fetchone()
        if int(r['karaoke_faltas'] or 0) >= 1 or fila_vazia:
            ok = _karaoke_devolver(conn, b['id'], pid, _K.PULADO_NAO_VEIO, de=('exibido',))
            res = 'devolve'
        else:
            ok = conn.execute(
                "UPDATE pubshow_pedidos SET status='pendente', valor=0, exibido_at=NULL, created_at=datetime('now'), "
                "karaoke_faltas=1 WHERE id=? AND business_id=? AND status='exibido' AND COALESCE(karaoke_faltas,0)=0",
                (pid, b['id'])).rowcount == 1
            res = 'fila'
        if not ok:
            return jsonify({'ok': False, 'erro': 'fora_do_palco'}), 409
        conn.execute('UPDATE pubshow_businesses SET skip_seq = COALESCE(skip_seq,0) + 1 WHERE id=?', (b['id'],))
        conn.commit()
    finally:
        conn.close()
    _KARAOKE_TV.pop(b['id'], None)
    _karaoke_cache_limpar(b['id'])
    return jsonify({'ok': True, 'resultado': res})


@pubshow_bp.route('/painel/karaoke/<int:pid>/nao-cantou', methods=['POST'])
@pubshow_login_required
def painel_karaoke_nao_cantou(pid):
    """🎤 04/11/26 (B4): "↩️ Não cantou, devolver" em "Quem cantou hoje". A TV pode marcar que tocou sem ninguém cantar (a
    internet caiu e o aviso de falha se perdeu). Vale enquanto a linha não entrou em repasse. Só linha paga, e só SQL: a
    devolução segue pela tela de sempre. Duplo clique não devolve 2 vezes: só age em 'exibido'."""
    b, erro = _karaoke_dono()
    if erro:
        return erro
    conn = get_pubshow_db()
    try:
        palco = _karaoke_palco(conn, b['id'])
        if not _karaoke_devolver(conn, b['id'], pid, _K.PULADO_NAO_CANTOU, de=('exibido',)):
            return jsonify({'ok': False, 'erro': 'nao_da'}), 409
        no_palco = bool(palco and palco['id'] == pid)
        if no_palco:   # ainda tocando: a TV pula, como no "Não veio"
            conn.execute('UPDATE pubshow_businesses SET skip_seq = COALESCE(skip_seq,0) + 1 WHERE id=?', (b['id'],))
        conn.commit()
    finally:
        conn.close()
    if no_palco:
        _KARAOKE_TV.pop(b['id'], None)
    _karaoke_cache_limpar(b['id'])
    return jsonify({'ok': True})


@pubshow_bp.route('/admin/pix-devolvido/<int:pid>', methods=['POST'])
@_admin_required
def admin_pix_devolvido(pid):
    """🎤 "Já devolvi" (só linha paga do karaokê, na ponte): uma pessoa devolveu pelo app da Efí e marca aqui. Grava
    estornado_em, que tira a linha das 3 listas de "a devolver". Não chama API nenhuma. O split sai pelo botão "↩️ Devolver"
    do saas-admin, que chama a Efí com o clique."""
    if not _admin_csrf_ok():
        return redirect('/pubshow/admin')
    conn = get_pubshow_db()
    try:
        conn.execute("UPDATE pubshow_pedidos SET estornado_em=datetime('now') WHERE id=? AND karaoke_pago=1 "
                     "AND status='recusado' AND pago_em IS NOT NULL AND estornado_em IS NULL "
                     "AND TRIM(COALESCE(efi_txid,''))<>''", (pid,))
        conn.commit()
    finally:
        conn.close()
    return redirect('/pubshow/admin')


# ── Acervo karaokê curado (pubshow_karaoke_acervo.py) → acervo vivo (pubshow_busca_videos) ──────────────────────────
def _karaoke_acervo_gravar(conn, lidos):
    """Grava os vídeos do acervo karaokê no acervo vivo (1 linha por id + as palavras). O texto da busca leva sempre a
    palavra 'karaoke' (a busca do modo acrescenta " karaoke" ao termo: o acervo tem que bater). Não dá commit."""
    for i in range(0, len(lidos), 400):
        parte = [v['id'] for v in lidos[i:i + 400]]
        ph = ','.join('?' * len(parte))
        conn.execute(f'DELETE FROM pubshow_busca_palavras WHERE youtube_id IN ({ph})', parte)
        conn.execute(f'DELETE FROM pubshow_busca_videos WHERE youtube_id IN ({ph})', parte)
    for v in lidos:
        texto = _yt_norm(f"{v.get('titulo') or ''} {v.get('canal') or ''}")
        if 'karaoke' not in texto.split():
            texto = (texto + ' karaoke').strip()
        conn.execute('INSERT INTO pubshow_busca_videos (youtube_id, titulo, canal, texto, dur, views, oficial, topic,'
                     " publicado, ao_vivo, shorts, visto_em) VALUES (?,?,?,?,?,?,?,?,?,?,?, datetime('now'))",
                     (v['id'], str(v['titulo'])[:200], str(v.get('canal') or '')[:100], texto[:400],
                      int(v.get('dur') or 0), int(v.get('views') or 0), int(bool(v.get('oficial'))),
                      int(bool(v.get('topic'))), int(bool(v.get('publicado', True))), int(bool(v.get('ao_vivo'))),
                      int(bool(v.get('shorts')))))
        conn.executemany('INSERT OR IGNORE INTO pubshow_busca_palavras (palavra, youtube_id) VALUES (?, ?)',
                         [(p, v['id']) for p in set(texto.split()) if p not in _YT_STOP and (len(p) >= 2 or p.isdigit())])


def _karaoke_acervo_semear():
    """Loader IDEMPOTENTE do acervo karaokê (pubshow_karaoke_acervo.ACERVO). Rodar 2x seguidas não muda nada.
    - Falta no acervo vivo, ou foi visto há mais de 20 dias: confere no videos.list (1 unidade por 50 vídeos, do balde
      de 10.000, NUNCA do balde das buscas) e grava com visto_em de agora. O que a API não devolveu (removido, privado,
      sem embed, fora do Brasil) sai do acervo vivo.
    - Sem a chave da API (ou a API fora): só semeia o que FALTA, com os dados do módulo; o que já está fica como está.
    Devolve {'conferidos', 'gravados', 'removidos', 'chamadas'}."""
    out = {'conferidos': 0, 'gravados': 0, 'removidos': 0, 'chamadas': 0}
    validos = _K.acervo_validos()
    if not validos:
        return out
    por_id = {a['id']: a for a in validos}
    conn = get_pubshow_db()
    try:
        vistos = {}
        ids = list(por_id)
        for i in range(0, len(ids), 400):
            parte = ids[i:i + 400]
            vistos.update({r[0]: r[1] for r in conn.execute(
                f"SELECT youtube_id, visto_em FROM pubshow_busca_videos WHERE youtube_id IN ({','.join('?' * len(parte))})",
                parte).fetchall()})
        precisa = _K.acervo_precisa(validos, vistos)
        if not precisa:
            return out
        api_key = (os.environ.get('YOUTUBE_API_KEY') or '').strip()
        lidos, conferidos = [], set()
        if api_key:
            for i in range(0, len(precisa), 50):
                parte = precisa[i:i + 50]
                try:
                    r = _yt_api_get('videos', {'part': 'snippet,contentDetails,status,statistics', 'id': ','.join(parte),
                                               'maxResults': 50}, api_key)
                    out['chamadas'] += 1
                    if r.status_code != 200:
                        break   # cota ou erro: o resto fica pra amanhã (nunca trava o dia das buscas)
                    det = {str(d.get('id')): d for d in ((r.json() or {}).get('items') or []) if isinstance(d, dict)}
                except Exception as ex:
                    log.warning('[PUBSHOW] karaokê: videos.list do acervo falhou: %s', ex)
                    break
                itens = []
                for vid in parte:
                    d = det.get(vid)
                    if not d:
                        continue
                    sn = d.get('snippet') or {}
                    itens.append({'id': {'videoId': vid}, 'snippet': {
                        'title': sn.get('title') or por_id[vid]['titulo'],
                        'channelTitle': sn.get('channelTitle') or por_id[vid]['canal'],
                        'liveBroadcastContent': sn.get('liveBroadcastContent') or 'none'}})
                lidos += _yt_api_ler(itens, det)
                conferidos.update(parte)
        ok_ids = {v['id'] for v in lidos}
        for vid in precisa:   # sem a API: só o que falta, com os dados do módulo
            if vid not in conferidos and vid not in vistos:
                a = por_id[vid]
                lidos.append({'id': vid, 'titulo': a['titulo'], 'canal': a['canal'], 'dur': a['seg'], 'views': 0,
                              'oficial': False, 'topic': False, 'publicado': True, 'ao_vivo': False, 'shorts': False})
        removidos = [vid for vid in conferidos if vid not in ok_ids and vid in vistos]
        for vid in removidos:
            conn.execute('DELETE FROM pubshow_busca_palavras WHERE youtube_id=?', (vid,))
            conn.execute('DELETE FROM pubshow_busca_videos WHERE youtube_id=?', (vid,))
        _karaoke_acervo_gravar(conn, lidos)
        conn.commit()
        _yt_lembrar_duracao(lidos)
        out.update(conferidos=len(conferidos), gravados=len(lidos), removidos=len(removidos))
        return out
    finally:
        conn.close()


def _karaoke_acervo_garantir(forcar=False, em_thread=True):
    """1º acesso do DIA (horário de Brasília) em modo karaokê: roda o loader (em 2º plano: nunca segura a busca nem a
    TV). forcar = roda de novo hoje (ex.: o dono acabou de ligar o modo)."""
    dia = (datetime.utcnow() - timedelta(hours=3)).strftime('%Y-%m-%d')
    if _KARAOKE_SEMEADO['dia'] == dia and not forcar:
        return False
    _KARAOKE_SEMEADO['dia'] = dia

    def _roda():
        try:
            r = _karaoke_acervo_semear()
            if r.get('gravados') or r.get('removidos'):
                log.info('[PUBSHOW] karaokê: acervo semeado %s', r)
        except Exception as ex:
            log.warning('[PUBSHOW] karaokê: acervo não semeou: %s', ex)
    if em_thread:
        _threading.Thread(target=_roda, daemon=True).start()
    else:
        _roda()
    return True


def _karaoke_acervo_cards(b, n=30):
    """As "mais cantadas" (acervo karaokê no acervo vivo, ≤ 25 dias), no formato dos cards da busca, sem o que o bar
    bloqueou. É o que o celular mostra quando a busca do dia lotou."""
    ids = list(_K.acervo_ids())
    if not ids:
        return []
    conn = get_pubshow_db()
    try:
        rows = []
        for i in range(0, len(ids), 400):
            parte = ids[i:i + 400]
            rows += conn.execute(
                f"""SELECT youtube_id, titulo, canal, dur, views, oficial, topic, publicado, ao_vivo, shorts
                      FROM pubshow_busca_videos
                     WHERE visto_em >= datetime('now', ?) AND youtube_id IN ({','.join('?' * len(parte))})""",
                [f'-{YT_BUSCA_CACHE_DIAS} days', *parte]).fetchall()
    finally:
        conn.close()
    vivos = [{'id': r['youtube_id'], 'titulo': r['titulo'], 'canal': r['canal'], 'dur': int(r['dur'] or 0),
              'dur_txt': _yt_dur_txt(int(r['dur'] or 0)), 'views': int(r['views'] or 0), 'oficial': bool(r['oficial']),
              'topic': bool(r['topic']), 'publicado': bool(r['publicado']), 'ao_vivo': bool(r['ao_vivo']),
              'shorts': bool(r['shorts'])} for r in rows]
    vivos.sort(key=lambda v: -v['views'])
    cards = _yt_ranquear(vivos, '', top=n, karaoke=True)
    cards, _av = _busca_filtrar(b, cards, None, _artistas_bloqueados(b), top=n)
    if cards:
        _yt_selos(b['id'], cards)
    return cards


def _karaoke_mais_cards(b, n=8):
    """🎤 Tela 1 do celular: "As mais cantadas" (8 do acervo karaokê, 1 por gênero na volta), botão Cantar direto,
    sem gastar busca. Erro ou acervo vazio = [] (a tela fica só com a busca). O 1º acesso do dia semeia o acervo."""
    try:
        _karaoke_acervo_garantir()
        cards = _karaoke_acervo_cards(b, n=40)
    except Exception as ex:
        log.warning('[PUBSHOW] karaokê: mais cantadas falhou: %s', ex)
        return []
    gen = {a['id']: a['genero'] for a in _K.acervo_validos()}
    grupos = {}
    for c in cards:
        grupos.setdefault(gen.get(c['id'], ''), []).append(c)
    out = []
    while len(out) < n and any(grupos.values()):
        for g in list(grupos):
            if grupos[g] and len(out) < n:
                out.append(grupos[g].pop(0))
    return [{'id': c['id'], 'titulo': c['titulo']} for c in out]


def _karaoke_lotou(b, motivo):
    """A busca do Google não roda (teto próprio de 20, cota do dia, sem chave): 200 com a lista do acervo karaokê."""
    try:
        cards = _karaoke_acervo_cards(b)
    except Exception as ex:
        log.warning('[PUBSHOW] karaokê: acervo da busca lotada falhou: %s', ex)
        cards = []
    return jsonify({'resultados': [], 'lotou': True, 'indisponivel': motivo, 'msg': _K.MSG_LOTOU, 'acervo': cards})


@pubshow_bp.route('/api/karaoke/palco/<token>')
def api_karaoke_palco(token):
    """🎤 O bloco das telas do celular (palco, fila por nome, rei, espera), com o mesmo cache de 5 s do /api/status e SEM
    marcar "TV ligada". Bar sem o modo = 404 {'ligado': False}."""
    b = _bar_por_token(token)
    if not b or not _K.ligado(b):
        return jsonify({'ligado': False}), 404
    _karaoke_acervo_garantir()
    conn = get_pubshow_db()
    try:
        return jsonify(_karaoke_bloco(conn, b))
    finally:
        conn.close()


# ── Painel do dono ────────────────────────────────────────────────────────────────────────────────────────────────────
def _sim(v):
    return v is True or str(v if v is not None else '').strip().lower() in ('1', 'true', 'on', 'sim')


def _karaoke_dono():
    """O bar logado, se ele está na lista do piloto (PUBSHOW_KARAOKE_BARES). (bar, None) ou (None, resposta 401/403):
    fora da lista as rotas do karaokê não existem pra ele (o card nem aparece no painel)."""
    b = _get_business()
    if not b:
        return None, (jsonify({'ok': False, 'erro': 'não autorizado'}), 401)
    b = dict(b)   # sqlite3.Row não tem .get()
    if not _K.permitido(b) or 'modo_karaoke' not in b:
        return None, (jsonify({'ok': False, 'erro': 'karaoke_fora'}), 403)
    return b, None


@pubshow_bp.route('/painel/karaoke', methods=['POST'])
@pubshow_login_required
def painel_karaoke():
    """🎤 Interruptor do modo karaokê (rota própria: o f-config nunca liga nem desliga). JSON (ou form) {ligado, aceite}.
    Só pra bar da lista do piloto (PUBSHOW_KARAOKE_BARES); fora dela, 403.
    Ligar exige aceite=true (ECAD + sem prêmio + sem couvert) e grava karaoke_aceite_em
    ("AAAA-MM-DD HH:MM|<e-mail do bar>|v1", horário de Brasília). Devolve {ok, ligado}.
    🎤 09/11/26 (V2b): ligar e desligar não mexem mais no "Pedir qualquer música" (tipos_bloqueados) nem no
    karaoke_yt_antes: o karaokê tem busca própria (/api/buscar?karaoke=1) e o cardápio segue como o dono deixou. Os
    bares que estavam ligados na subida voltam ao que eram antes por _karaoke_v2b_migrar (1 vez, sozinho)."""
    import json as _json
    b, erro = _karaoke_dono()
    if erro:
        return erro
    d = request.get_json(silent=True) or request.form
    ligar, aceite = _sim(d.get('ligado')), _sim(d.get('aceite'))
    if ligar and not aceite:
        return jsonify({'ok': False, 'ligado': _K.ligado(b), 'erro': 'aceite',
                        'msg': 'Pra ligar o karaokê, confirma o aviso do ECAD e do prêmio.'}), 400
    # 🎤 03/11/26 (V2a): desligar com paga na fila pergunta antes: elas não cantam e o PIX volta (linha 20 da tabela)
    _kpagas = []
    if not ligar and _K.pix_bares():
        _cx = get_pubshow_db()
        try:
            _kpagas = [r[0] for r in _cx.execute("SELECT id FROM pubshow_pedidos WHERE business_id=? AND karaoke_pago=1 "
                                                 "AND status='pendente'", (b['id'],)).fetchall()]
        finally:
            _cx.close()
        if _kpagas and not _sim(d.get('confirmar')):
            return jsonify({'ok': False, 'ligado': _K.ligado(b), 'confirmar': True, 'pagas': len(_kpagas)})
    try:
        bl = _json.loads(b['tipos_bloqueados'] or '[]')
        bl = bl if isinstance(bl, list) else []
    except Exception:
        bl = []
    conn = get_pubshow_db()
    try:
        for _kp in _kpagas:
            _karaoke_devolver(conn, b['id'], _kp, _K.PULADO_FECHOU)
        if ligar:
            quando = (datetime.utcnow() - timedelta(hours=3)).strftime('%Y-%m-%d %H:%M')
            conn.execute('UPDATE pubshow_businesses SET modo_karaoke=1, karaoke_aceite_em=? WHERE id=?',
                         # 🎤 03/11/26 (V2a): o bar da cobrança aceita o texto novo (v2)
                         (f"{quando}|{(b['email'] or '').strip()[:120]}|{'v2' if _K.pix_permitido(b) else _KARAOKE_ACEITE_VERSAO}",
                          b['id']))
        else:
            conn.execute('UPDATE pubshow_businesses SET modo_karaoke=0 WHERE id=?', (b['id'],))
        conn.commit()
    finally:
        conn.close()
    _karaoke_cache_limpar(b['id'])
    if bool(ligar) != _K.ligado(b):
        # a TV aberta recarrega (tv_version do bar) e vira a coluna do karaokê, ou volta à de sempre. Com um pedido
        # tocando ela espera a música acabar (a regra de sempre do tv_version)
        _bump_tv_bar(b['id'])
    if ligar:
        _karaoke_acervo_garantir(forcar=True)
        return jsonify({'ok': True, 'ligado': True})
    # revisão 29/10 noite (tela-4): o painel acerta a chave do "Pedir qualquer música" com o que está gravado
    # (09/11/26, V2b: o desligar não mexe mais nela; a chave vai igual, pro painel aberto antes da subida)
    return jsonify({'ok': True, 'ligado': False, 'yt_bloqueado': 'musica_externa' in bl})


@pubshow_bp.route('/painel/karaoke/ranking-json')
@pubshow_login_required
def painel_karaoke_ranking():
    """🏆 Ranking da noite do PRÓPRIO bar: {noite: [{pid, nome, musicas}], zerado_em, rei, ligado, palco}. Só cantadas:
    pulada, escondida e "não quero ranking" não contam. palco = quem está cantando agora ({pid, nome, oculto}), pro
    "🙈 Esconder" na hora (quem canta com "não aparecer no ranking" não está na tabela)."""
    b, erro = _karaoke_dono()
    if erro:
        return erro
    conn = get_pubshow_db()
    _kx = None
    try:
        rank = _karaoke_ranking(conn, b)
        pk = _karaoke_palco(conn, b['id']) if _K.ligado(b) else None
        if _K.pix_permitido(b):
            _kx = _karaoke_painel_extra(conn, b, pk)   # 🎤 03/11/26 (V2a): placar, "Quem cantou hoje" e o "Não veio"
    finally:
        conn.close()
    _resp = {'ok': True, 'ligado': _K.ligado(b), 'zerado_em': b['karaoke_zerado_em'],
             'noite': [{'pid': r['pid'], 'nome': r['nome'], 'musicas': r['musicas']} for r in rank],
             'rei': _K.rei(rank),
             'palco': ({'pid': pk['id'], 'nome': _K.nome_curto(pk['nome_cliente'] or ''),
                        'oculto': bool(pk['karaoke_nome_oculto'])} if pk else None)}
    if _kx:
        if _kx['modo_pago']:   # noite com música paga: nunca um ranking que some música paga (TRILHO_PIX item 7)
            _resp['noite'], _resp['rei'] = [], None
        if _resp['palco']:
            _resp['palco'].update(_kx.pop('palco'))
        _kx.pop('palco', None)
        _resp.update(_kx)
    return jsonify(_resp)


@pubshow_bp.route('/painel/karaoke/zerar', methods=['POST'])
@pubshow_login_required
def painel_karaoke_zerar():
    """"Zerar a noite": o ranking conta só o que passar na TV depois de agora (horário de Brasília, igual ao exibido_at)."""
    b, erro = _karaoke_dono()
    if erro:
        return erro
    conn = get_pubshow_db()
    try:
        conn.execute("UPDATE pubshow_businesses SET karaoke_zerado_em=datetime('now', '-3 hours') WHERE id=?", (b['id'],))
        conn.commit()
        zer = conn.execute('SELECT karaoke_zerado_em FROM pubshow_businesses WHERE id=?', (b['id'],)).fetchone()[0]
    finally:
        conn.close()
    _karaoke_cache_limpar(b['id'])
    return jsonify({'ok': True, 'zerado_em': zer})


@pubshow_bp.route('/painel/karaoke/<int:pid>/esconder', methods=['POST'])
@pubshow_login_required
def painel_karaoke_esconder(pid):
    """"🙈 Esconder nome": todos os pedidos de karaokê da noite do mesmo celular + nome viram "Convidado" na TV e nos
    celulares e saem do ranking. Pedido NOVO desse celular nas próximas 12 h já nasce escondido (_karaoke_cid_oculto).
    Só pedido do próprio bar."""
    b, erro = _karaoke_dono()
    if erro:
        return erro
    conn = get_pubshow_db()
    try:
        alvo = conn.execute('SELECT id, ip_cliente, nome_cliente FROM pubshow_pedidos WHERE id=? AND business_id=? '
                            'AND karaoke=1', (pid, b['id'])).fetchone()
        if not alvo:
            return jsonify({'ok': False, 'erro': 'não encontrado'}), 404
        cid, nome = _K.cid(alvo['ip_cliente']), _K.nome_curto(alvo['nome_cliente'] or '').lower()
        ids = [r['id'] for r in conn.execute(
            f"""SELECT id, ip_cliente, nome_cliente FROM pubshow_pedidos
                 WHERE business_id=? AND karaoke=1 AND created_at >= {_JANELA_FILA}""", (b['id'],)).fetchall()
               if _K.cid(r['ip_cliente']) == cid and _K.nome_curto(r['nome_cliente'] or '').lower() == nome]
        ids = sorted(set(ids) | {pid})
        conn.execute(f"UPDATE pubshow_pedidos SET karaoke_nome_oculto=1 WHERE business_id=? AND id IN "
                     f"({','.join('?' * len(ids))})", (b['id'], *ids))
        conn.commit()
    finally:
        conn.close()
    _karaoke_cache_limpar(b['id'])
    return jsonify({'ok': True, 'escondidos': len(ids)})


@pubshow_bp.route('/api/pedido-falhou/<int:pedido_id>', methods=['POST'])
def api_pedido_falhou(pedido_id):
    """🎤 A TV do karaokê não conseguiu tocar o vídeo do pedido (erro 100/150 ou travou nos 8 s) e pulou: a vez não conta
    no ranking (karaoke_pulado=2) e o celular diz que a música não carregou. Mesma prova do /api/pedido-exibido (o code
    da TV). Só pedido de karaokê que a TV acabou de começar (até 2 min).
    💸 05/11/26: fora do karaokê quem decide é o _musica_nao_abriu. Pedido que não é dele segue a resposta de antes."""
    data = request.get_json(silent=True) or {}
    code = data.get('code') or request.form.get('code', '')
    if not code:
        return jsonify({'error': 'unauthorized'}), 401
    conn = get_pubshow_db()
    try:
        b = conn.execute('SELECT * FROM pubshow_businesses WHERE code=?', (code,)).fetchone()
        if not b:
            return jsonify({'error': 'unauthorized'}), 403
        modo = _K.ligado(dict(b))
        # 🎤 09/11/26 (V2b): a vez PAGA que falha devolve sempre, mesmo com o modo já desligado (antes ficava cobrada).
        # A grátis antiga de karaokê segue exigindo o modo, como antes
        ok = conn.execute(
            "UPDATE pubshow_pedidos SET karaoke_pulado=2 WHERE id=? AND business_id=? AND karaoke=1 "
            "AND (COALESCE(karaoke_pago,0)=1 OR ?) "
            "AND status='exibido' AND COALESCE(karaoke_pulado,0)=0 "
            "AND exibido_at >= datetime('now', '-3 hours', '-2 minutes')", (pedido_id, b['id'], 1 if modo else 0)).rowcount == 1
        if ok:
            # 🎤 03/11/26 (V2a): vez paga que não carregou: o PIX volta (grátis: 1 comando sem efeito). A marca manda
            _karaoke_devolver(conn, b['id'], pedido_id, _K.PULADO_FALHOU, de=('exibido',))
        fora = None if ok else _musica_nao_abriu(conn, b['id'], pedido_id)   # 💸 05/11/26
        if fora is not None:
            try:
                _video_nao_abre(conn, pedido_id, data.get('erro'))
            except sqlite3.Error as ex:   # 🧹 06/11/26: o acervo nunca derruba o PIX marcado acima
                log.error('[PUBSHOW] quarentena do pedido #%s falhou: %s', pedido_id, ex)
        conn.commit()
    finally:
        conn.close()
    if ok:
        _karaoke_cache_limpar(b['id'])
    if fora is not None:
        return jsonify({'ok': fora}), 200
    if not modo and not ok:   # 🎤 09/11/26 (V2b): a paga devolvida com o modo desligado responde ok
        return jsonify({'error': 'unauthorized'}), 403
    return jsonify({'ok': ok}), (200 if ok else 409)


@pubshow_bp.route('/api/buscar')
@pubshow_bp.route('/api/buscar-local', endpoint='api_buscar_local')   # url_for('pubshow.api_buscar') segue /api/buscar
def api_buscar():
    """Busca livre de música (API oficial, 26/10/26): os 5 melhores, com capa grande e selos do bar. Acervo do bar e
    cache primeiro (não gastam a cota); sem chave ou sem cota = 503 'youtube_fora' (o celular fica na lista do bar).
    28/10/26 (B7): ≥ 15 no LOCAL (acervo do bar + acervo vivo) = 200 'local' sem o Google; Google fora com algo no
    local = 200 'local'; o 503 só sem nada no local.
    28/10/26 (item 9): /api/buscar-local = só a casa (acervo do bar + acervo vivo), NUNCA o Google e nunca conta nos
    tetos do Google. 'basta' diz se o local já é a resposta inteira; sem ele o celular vai ao Google na pausa de 2 s ou
    no ↵. Rota própria, não um ?local=1: um servidor antigo responde 404 (com ?local=1 ele ia ao Google a cada pausa).
    No bar com estilo o local nem pergunta ao Gemini (1 worker só: esperar 3 s a cada pausa travava o 4kitem), só
    mostra o que já se sabe que é do estilo (so_sabido) e nunca basta: quem decide é a busca dos 2 s, que espera o
    Gemini 1 vez."""
    # 15/10/26: só com o token de um bar de verdade (?bar=) e com teto por bar + teto alto por IP.
    # Antes era pública e sem limite: um loop aqui (timeout 8 s) segurava o worker do 4kitem inteiro.
    # No Wi-Fi do bar todo mundo divide o IP (decisão 11/09/26), por isso o teto principal é do BAR.
    bar_token = request.args.get('bar', '').strip()
    b = _bar_por_token(bar_token)   # 27/10/26 (pente fino S1): bar suspenso fica de fora, como no jukebox (403)
    if not b:
        return jsonify({'resultados': [], 'error': 'não autorizado'}), 403
    q = request.args.get('q', '').strip()[:80]
    if not q or len(q) < 2:
        return jsonify({'resultados': []})
    # 🎤 09/11/26 (V2b): só a busca do cartão 🎤 (?karaoke=1) é karaokê. Desligado, ou sem o parâmetro = a busca de
    # sempre, linha por linha (antes o modo ligado punha " karaoke" em toda busca do bar)
    _kara = _K.ligado(b) and request.args.get('karaoke') == '1'
    if _kara and not _karaoke_cobranca(b):
        # 09/11/26 (revisão V2b): sem cobrança agora (freio, Efí fora) o karaokê não vende: a busca do cartão 🎤 não
        # gasta cota nem teto e responde só o aviso de pausado (antes o cliente buscava e só o POST recusava no fim)
        return jsonify({'resultados': [], 'pausado': True, 'msg': _K.MSG_PAUSADO})
    # 27/10/26 (pente fino S1): busca livre só com o jukebox aberto e a busca ligada no bar. Antes, o token de um bar
    # fechado ou com a busca desligada também gastava a cota do dia, que é de todos os bares.
    # 🎤 09/11/26 (V2b): a do cartão 🎤 vale com o "Pedir qualquer música" fechado (nunca no dia da votação)
    if not (_youtube_liberado(b) or (_kara and not _dia_da_votacao())) or not _jukebox_aberto(b)[0]:
        return jsonify({'resultados': [], 'erro': 'youtube_fora', 'indisponivel': 'bar'}), 503
    if not _kara and _karaoke_texto(q):
        # 🎤 18/11/26: "evidencias karaoke" na busca de sempre. Com o cartão 🎤 aceso, a dica dele (nem gasta a cota, nem no
        # "só da casa"); sem karaokê no bar ou com ele pausado, a palavra sai e vem a música normal
        if _K.ligado(b) and _karaoke_cobranca(b):
            if request.path.endswith('/api/buscar-local'):
                return jsonify({'resultados': [], 'local': True, 'basta': True, 'karaoke_dica': True})
            return jsonify({'resultados': [], 'karaoke_dica': True})
        q = _karaoke_sem_palavra(q)
        if len(q) < 2:
            return jsonify({'resultados': []})
    _so_local = request.path.endswith('/api/buscar-local')
    if _so_local and len(re.sub(r'\s', '', q)) < 3:   # 2 letras: o prefixo varre o acervo vivo inteiro; fica pra pausa
        return jsonify({'resultados': [], 'local': True, 'basta': False})
    if _kara:   # 🎤 29/10/26 (09/11/26: só a busca do cartão 🎤)
        q = _K.termo_busca(q)          # "evidencias" → "evidencias karaoke" (o cache do termo fica separado sozinho)
        _karaoke_acervo_garantir()     # 1º acesso do dia: semeia/confere o acervo karaokê (em 2º plano)
    _ip = _ip_real()
    _pre = 'buscar_local' if _so_local else 'buscar'
    _chave_bar, _chave_ip = f'{_pre}_bar:{b["id"]}', f'{_pre}_ip:' + _ip
    if _rl_bloqueado(_chave_bar, max_n=_BUSCAR_LOCAL_MAX if _so_local else _BUSCAR_MAX_BAR, janela=60) or \
       _rl_bloqueado(_chave_ip, max_n=_BUSCAR_LOCAL_MAX if _so_local else _BUSCAR_MAX_IP, janela=60):
        return jsonify({'resultados': [], 'error': 'Muitas buscas agora. Espera uns segundos e tenta de novo.'}), 429
    _rl_falhou(_chave_bar, _chave_ip)
    _cid = request.args.get('cid', '').strip()   # 28/10/26 (B3): o jk_cid do celular (teto por aparelho)
    _cid = _cid if _CID_RE.fullmatch(_cid) else None
    # 17/10/26: "aqui só toca rock" (None = tudo liberado). 🎤 karaokê: estilo desligado (busca e pedido)
    ests_bar = None if _kara else pubshow_estilo.estilos_do_bar(b)
    _nt = _artistas_bloqueados(b)                  # 🚫 22/10/26: "Não tocar aqui"
    # 14/12/26 (fatia 2, revisão): bar só com pacote (🌎/🎉, filtro largo: quase tudo passa) fica com os 15 de sempre
    _so_pacote = bool(ests_bar) and all(x in pubshow_estilo.PACOTE_PARES for x in (pubshow_estilo._generos_salvos(b) or []))
    _top = (YT_TOP if _so_pacote else YT_TOP_ESTILO) if ests_bar else (YT_TOP * 2 if _nt else YT_TOP)   # B9: com estilo, 10 (Google e local)
    try:
        basta = int(os.environ.get('PUBSHOW_BUSCA_LOCAL') or YT_LOCAL_BASTA)
    except ValueError:
        basta = YT_LOCAL_BASTA
    if ests_bar:   # com estilo o Google também entrega no máximo 10 (B9): 10 no local já é a resposta inteira
        basta = min(basta, YT_TOP_ESTILO)
    if _kara:      # 🎤 3 karaokês no local já bastam (o acervo karaokê vem antes do Google: teto próprio de 20/dia)
        basta = _K.basta()
    try:   # 28/10/26 (B7): LOCAL primeiro (acervo do bar + acervo vivo), os mesmos filtros da API
        local, aviso_local = _busca_filtrar(b, _busca_local(b, q, top=_top, **({'karaoke': True} if _kara else {})),
                                            ests_bar, _nt,
                                            top=YT_TOP * 2,
                                            **({'espera': None, 'so_sabido': True} if _so_local and ests_bar else {}))
    except Exception as e:
        log.warning('[PUBSHOW] busca local falhou (segue pro Google): %s', e)
        local, aviso_local = [], None
    if _so_local:   # item 9: o que a casa tem, na hora; o Google fica pra pausa de 2 s (ou o ↵) se não bastar
        ok = bool(local) and basta > 0 and len(local) >= basta and not ests_bar
        if local:
            _yt_selos(b['id'], local)
        _conta = f'busca_local_conta:{b["id"]}:{_cid or _ip}'
        if ok and not _rl_bloqueado(_conta, max_n=1, janela=_BUSCA_LOCAL_CONTA_SEG):
            _rl_falhou(_conta)   # o celular fica com esta resposta (a busca de verdade nem sai): conta no SaaS Admin
            _busca_local_contar()
        return jsonify({'resultados': local, 'local': True, 'basta': ok})
    if local and basta > 0 and len(local) >= basta:   # achou bastante: nem gasta o Google
        return _busca_responder_local(b, local)
    try:
        lidos = _yt_buscar_oficial(q, bid=b['id'], ip=_ip, cid=_cid, karaoke=_kara)
    except _BuscaIndisponivel as e:   # sem chave ou sem cota hoje: nunca cai pra busca interna
        log.warning('[PUBSHOW] busca livre indisponível (bar %s): %s', b['id'], e)   # 27/10/26: qual bar parou no teto
        if local:   # B7: o Google não roda, mas o local achou → responde com ele
            return _busca_responder_local(b, local)
        if aviso_local:   # achou no local, mas o bar não toca (estilo / Não tocar aqui): o aviso certo, não o 503
            return _busca_aviso(b, aviso_local, q, _ip, _cid)
        if _kara:   # 🎤 busca lotada: o celular mostra "as mais cantadas" (acervo karaokê), nunca a lista do bar
            return _karaoke_lotou(b, str(e))
        return jsonify({'resultados': [], 'erro': 'youtube_fora', 'indisponivel': str(e)}), 503
    except Exception as e:
        log.error('Busca livre (API oficial) falhou: %s', e)
        if local:
            return _busca_responder_local(b, local)
        if aviso_local:
            return _busca_aviso(b, aviso_local, q, _ip, _cid)
        if _kara:
            return _karaoke_lotou(b, 'erro')
        # crítico leigo A3 (17/10/26): fora do ar ≠ "nenhum resultado" — o celular libera o furar a fila no acervo
        return jsonify({'resultados': [], 'erro': 'youtube_fora'}), 503
    try:
        resultados = _yt_ranquear(lidos, q, top=_top, **({'karaoke': True} if _kara else {}))   # 🎤 só com o modo
    except Exception as e:   # resposta esquisita: nunca 500, e sai dos 2 caches (a próxima busca tenta de novo)
        log.error('Busca livre: ranking falhou: %s', e)
        _YT_CACHE.pop(_busca_chave(q), None)
        try:
            _busca_cache_apagar(_busca_chave(q))
        except Exception:
            pass
        if local:
            return _busca_responder_local(b, local)
        return jsonify({'resultados': [], 'erro': 'youtube_fora'}), 503
    resultados, aviso = _busca_filtrar(b, resultados, ests_bar, _nt)
    if local:   # B7: local primeiro (acervo do bar, depois o acervo vivo), depois o Google, sem repetir
        ja = {c['id'] for c in local}
        resultados = (local + [c for c in resultados if c.get('id') not in ja])[:YT_TOP * 2]
    if not resultados and (aviso or aviso_local):
        return _busca_aviso(b, aviso or aviso_local, q, _ip, _cid)   # 🚫 15/12/26 (leva38): fora do estilo = recusa 'busca'
    if _kara and not resultados:   # 🎤 "Não achei essa com letra. Tenta só o nome da música."
        return jsonify({'resultados': [], 'msg': _K.MSG_NADA})
    if resultados:   # selos "já na fila" / "tocou há X min" do bar do token (já conferido acima)
        _yt_selos(b['id'], resultados)
    return jsonify({'resultados': resultados})


@pubshow_bp.route('/api/mais-pedidas/<token>')
def api_mais_pedidas(token):
    """🔥 Mais pedidas no bar: as músicas que mais tocaram por pedido nos últimos 7 dias (antes de digitar)."""
    b = _bar_por_token(token)
    if not b:
        return jsonify({'resultados': []}), 404
    banidos = set(_videos_bloqueados(b))
    conn = get_pubshow_db()
    try:
        # 🎤 29/10/26: pedido de karaokê não é "mais pedida". 09/11/26 (V2b): o filtro vale sempre (a env do piloto
        # esvaziada não pode vazar a versão de karaokê pras mais pedidas do bar)
        rows = conn.execute(
            f"""SELECT youtube_id, COUNT(*) AS vezes, MAX(id) AS ultimo
               FROM pubshow_pedidos
               WHERE business_id=? AND status='exibido' AND youtube_id IS NOT NULL
                 AND exibido_at >= datetime('now', '-3 hours', '-7 days') AND COALESCE(karaoke, 0)=0
               GROUP BY youtube_id
               ORDER BY vezes DESC, ultimo DESC
               LIMIT 20""",
            (b['id'],)).fetchall()
        rows = [r for r in rows if r['youtube_id'] not in banidos and _YID_RE.fullmatch(r['youtube_id'] or '')]
        # 17/10/26: só música com duração CONHECIDA e de até 10 min (no ar, um show de 2 h pedido antes da regra,
        # sem duração, aparecia aqui). A lista se refaz sozinha: a busca e a TV vão aprendendo as durações.
        _dur = _duracoes_conhecidas([r['youtube_id'] for r in rows], conn)
        rows = [r for r in rows if _dur.get(r['youtube_id']) is not None
                and _dur[r['youtube_id']] <= YT_DUR_MAX_SEG]
        _ests_bar = pubshow_estilo.estilos_do_bar(b)   # 17/10/26: bar de rock não mostra o sertanejo de antes
        _nt = _artistas_bloqueados(b)                  # 🚫 22/10/26: "Não tocar aqui"
        # 🎤 18/11/26: o corte de 6 foi pro fim (o karaokê de antes da trava sai antes de contar)
        ids = [r['youtube_id'] for r in rows]
        titulos = {}
        if ids:
            ph = ','.join('?' * len(ids))
            # o título que o celular manda é texto livre: vale o do acervo curado e, fora dele, o MAIS repetido
            # (1 pedido forjado não troca o card de todo mundo por 7 dias)
            for t in conn.execute(
                    f"""SELECT youtube_id, titulo_pedido FROM pubshow_pedidos
                        WHERE business_id=? AND youtube_id IN ({ph}) AND status='exibido' AND titulo_pedido IS NOT NULL
                        GROUP BY youtube_id, titulo_pedido
                        ORDER BY COUNT(*) ASC, MAX(id) ASC""", (b['id'], *ids)).fetchall():
                titulos[t[0]] = t[1]          # o último de cada vídeo (o mais repetido) fica
            for v in conn.execute(
                    f"""SELECT youtube_id, titulo, artista FROM pubshow_videos
                        WHERE youtube_id IN ({ph}) AND COALESCE(subcategoria, '') <> 'pedido_publico'""",
                    tuple(ids)).fetchall():
                tit, art = (v['titulo'] or '').strip(), (v['artista'] or '').strip()
                if tit:
                    titulos[v['youtube_id']] = f'{tit} · {art}' if art and art.lower() not in tit.lower() else tit
    finally:
        conn.close()
    out = []
    _kv = _karaoke_ids()
    for r in rows:
        yid = r['youtube_id']
        t = (titulos.get(yid) or '').strip()
        if _karaoke_video(t, '', yid, _kv):
            continue                           # 🎤 18/11/26: o karaokê pedido pelo caminho de sempre (antes da trava)
        titulo = t if ' · ' in t else _yt_titulo_limpo(t)   # " · " = já veio limpo da busca nova
        out.append({'id': yid, 'titulo': titulo[:80] or 'Música pedida',
                    'vezes': r['vezes'], 'thumb': f'https://i.ytimg.com/vi/{yid}/hqdefault.jpg'})
    if _ests_bar and out:
        try:
            out = _so_do_estilo(b, _ests_bar, out, espera=None)   # só o que já se sabe (título vem do celular)
        except Exception as e:
            log.warning('[PUBSHOW] estilo das mais pedidas falhou (só o curado): %s', e)
            out = _so_curado_ok(b, out)   # 14/12/26 (revisão 1a): erro fecha, igual à busca
        out = out[:6]
    if _nt:
        out = [o for o in out if not _nao_toca(_nt, o['titulo'])][:6]
    out = out[:6]
    _yt_selos(b['id'], out)
    return jsonify({'resultados': out})


def _fila_estimativa(na_frente):
    """Mesma conta do /api/pedido-status: 4 min por música + metade da atual. 09/11/26 (revisão V2b, 2ª rodada): saiu de
    dentro do /api/fila-info (a saída dele é a mesma) pro bloco do karaokê usar a mesma conta."""
    return {'na_frente': na_frente, 'posicao': na_frente + 1,
            'min': None if na_frente == 0 else na_frente * MUSICA_MIN_EST + 2}


@pubshow_bp.route('/api/fila-info/<token>')
def api_fila_info(token):
    """O que o celular mostra ao escolher a música: em que lugar entra (grátis e furando a fila), quanto falta pra
    próxima grátis deste celular e, com ?yid=, se ela já está na fila ou tocou há pouco."""
    b = _bar_por_token(token)
    if not b:
        return jsonify({'error': 'not_found'}), 404
    if request.args.get('so') == 'pausa':   # ⏸️ 17/11/26 (L2): o celular com os pagos cinza, a cada 20 s
        return jsonify({'pausado': _pausa_resta_s(b) > 0})
    if request.args.get('so') == 'parab':
        # 🎉 01/12/26 (leva30, etapa 2): o celular com o QR aberto pergunta a cada 20 s (só com a página à vista) se tem
        # 🎂 na janela da plateia: o botão "🎉 Mandar parabéns" (pl = o interruptor do dono; ja = este celular já mandou)
        # e, depois da cena (f='depois'), o convite da 💌. 1 SELECT, nada da fila
        _c = (request.args.get('cid') or '').strip()
        conn = get_pubshow_db()
        try:
            _pl = _plateia_parab(conn, b['id'], _c if re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _c) else '')
        except sqlite3.Error as ex:
            log.warning('[PUBSHOW] 🎉 plateia no celular (bar %s): %s', b['id'], ex)
            _pl = None
        finally:
            conn.close()
        return jsonify({'parab': _pl and {'id': _pl['id'], 'n': _pl['n'], 'f': _pl['f'], 'ja': _pl['ja'],
                                          'pl': 1 if _plateia_ligada(b) else 0}})
    ip_cliente = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()
    _cid = (request.args.get('cid') or '').strip()
    if re.fullmatch(r'[A-Za-z0-9_-]{8,40}', _cid):
        ip_cliente = f'{ip_cliente}#{_cid}'   # mesma chave do POST do jukebox (1 grátis a cada 20 min por celular)
    conn = get_pubshow_db()
    try:
        # 25/10/26 (trava do ⚡ furar): em que lugar entra um pedido NOVO na ORDEM REAL da TV (a do /api/status e do
        # /api/pedido-status): com 2 furar tocados seguidos, o furar novo pode esperar 1 grátis, e a grátis nova pode
        # passar na frente de furadas que esperam. Os momentos não tomam vez de música (1 por intervalo, entre as músicas)
        # 🎤 09/11/26 (V2b): com o modo ligado, também onde entra um cantor pago novo (chave 'karaoke'; D2: depois dos ⚡
        # e dos cantores que esperam, antes das grátis)
        _kara_on = _K.ligado(b)
        # 🚀 23/11/26: com o super à venda, onde entra um super novo e se o teto dele já encheu (o bar ou este celular)
        _sup = 'vip' in _tipos_disponiveis(b)
        # 🎂 01/12/26 (pente fino, C1): + a música do 🎂 que já saiu da espera (vai nascer na frente de tudo); _npar =
        # quantas músicas de 🎂 tocam antes de um 🚀 novo (as que vão nascer + as que já nasceram), pro texto do celular
        _pend = list(_musicas_pendentes(conn, b['id'])) + _parab_x_por_vir(conn, b['id'])
        _npar = sum(1 for r in _pend if _grupo_fila(r) == 0)
        _frente = _fila_real_e_frente(conn, b['id'], _pend, karaoke=_kara_on, vip=_sup)[1]
        _sup_cheio = (_super_teto(b, _cid if '#' in ip_cliente else '', conn, curto=True) if _sup else '')
    finally:
        conn.close()

    _estimativa = _fila_estimativa   # 09/11/26 (revisão V2b, 2ª rodada): a conta saiu daqui (o bloco do karaokê usa)

    out = {'gratis': _estimativa(_frente['gratis']),
           'flash': _estimativa(_frente['flash']),
           'espera_gratis_min': _gratis_espera_min(b, ip_cliente),
           # 24/10/26 (momentos no telão, revisão S2/CEL-1): o celular pergunta de novo ao abrir um momento (a página
           # fica aberta na mesa): a hora do próximo brinde e quantos momentos já esperam a TV
           'brinde_proximo': _brinde_proximo(b),
           'momentos_frente': _momentos_na_frente(b)}
    if _kara_on:
        out['karaoke'] = _estimativa(_frente['karaoke'])   # 🎤 09/11/26 (V2b): o "Entra em Nº" da tela de cantar
    if _sup:
        out['vip'] = dict(_estimativa(_frente['vip']), cheio=_sup_cheio)   # 🚀 23/11/26: o "entra em Nº" e o teto
        if _npar:
            out['vip']['parab'] = _npar   # 🎂 01/12/26: "depois da música do parabéns", não "depois de 1 REI"
    yid = (request.args.get('yid') or '').strip()
    if _YID_RE.fullmatch(yid):
        s = _yt_selos(b['id'], [{'id': yid}], ip_cliente)[0]
        out['na_fila'], out['tocou_min'] = s['na_fila'], s['tocou_min']
    return jsonify(out)


@pubshow_bp.route('/api/parabens-plateia/<token>', methods=['POST'])
def api_parabens_plateia(token):
    """🎉 01/12/26 (leva30, etapa 2): o "Mandar parabéns" GRÁTIS do celular. JSON {id: o 🎂, cid}. Quem trava é o
    servidor: 1 por celular (cid) por 🎂, PLATEIA_POR_IP no mesmo IP (folga pro Wi-Fi do bar), PLATEIA_TETO no bar, e só
    o 🎂 que está na janela agora. Não cria pedido, não mexe em fila, PIX, cota de busca nem dinheiro."""
    b = _bar_por_token(token)
    if not b:
        return jsonify({'ok': False, 'erro': 'not_found'}), 404
    if not _plateia_ligada(b):
        return jsonify({'ok': False, 'erro': 'desligado'}), 409
    d = request.get_json(silent=True) or {}
    if not isinstance(d, dict):   # revisão e2 (C4): corpo em lista/texto = dados ruins (400), não 500
        d = {}
    cid = str(d.get('cid') or '').strip()
    try:
        pid = int(d.get('id') or 0)
    except (TypeError, ValueError, OverflowError):   # Infinity / 1e400 viram float infinito
        pid = 0
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,40}', cid) or pid <= 0:
        return jsonify({'ok': False, 'erro': 'dados'}), 400
    ip = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()[:64]
    conn = get_pubshow_db()
    try:
        r = _plateia_parab(conn, b['id'], cid)
        if not r or r['id'] != pid:
            return jsonify({'ok': False, 'erro': 'fora'}), 409   # o 🎂 já saiu da janela (ou nunca esteve)
        if r['ja']:
            return jsonify({'ok': True, 'ja': True})
        n_ip, n = conn.execute('SELECT COALESCE(SUM(ip=?),0), COUNT(*) FROM pubshow_parab_plateia WHERE parab_id=?',
                               (ip, pid)).fetchone()
        if n_ip >= PLATEIA_POR_IP or n >= PLATEIA_TETO:
            return jsonify({'ok': False, 'erro': 'cheio'}), 429
        cur = conn.execute('INSERT OR IGNORE INTO pubshow_parab_plateia (business_id, parab_id, cid, ip, mesa) '
                           'VALUES (?,?,?,?,?)', (b['id'], pid, cid, ip, _plateia_mesa(conn, b['id'], cid)))
        conn.commit()
        return jsonify({'ok': True, 'ja': cur.rowcount != 1})
    except sqlite3.Error as ex:
        log.warning('[PUBSHOW] 🎉 plateia: o parabéns do celular não gravou (bar %s): %s', b['id'], ex)
        return jsonify({'ok': False, 'erro': 'banco'}), 500
    finally:
        conn.close()


# ── PAINEL DO BAR ─────────────────────────────────────────────────────────────

@pubshow_bp.route('/painel')
@pubshow_login_required
def painel():
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')
    # Fila de e-mails: em FUNDO (rate-limited: 1x/10min por processo) — o painel não espera o Resend
    try:
        _processar_fila_emails_em_fundo()
    except Exception:
        pass
    conn = get_pubshow_db()
    _garcom_vencer(conn, b['id'])   # 🙋 16/11/26 (L1): o painel aberto também vence o 🙋 que a TV não chamou
    # 27/10/26 (D6): o Donate para o sistema não existe pro dono do bar (pedidos de hoje, PIX aberto, total)
    pedidos_hoje = conn.execute(
        '''SELECT * FROM pubshow_pedidos WHERE business_id=? AND tipo<>"donate_sistema"
           AND date(created_at, "-3 hours")=date("now", "-3 hours")
           ORDER BY created_at DESC''',
        (b['id'],)
    ).fetchall()
    # Dinheiro = só pagamento CONFIRMADO, pela soma única (15/10/26): casa (sem gorjeta) e equipe
    _hoje = _hoje_brt()
    _7d = _hoje - timedelta(days=6)
    _casa = somar_pagos(conn, b['id'], _hoje, _hoje, 'casa')
    total_hoje = _casa['total']
    # 17/10/26 (decisão 1): "N momentos pagos" = só PIX confirmado, sem gorjeta. 🎤 03/11/26 (V2a): karaokê não é momento
    momentos_hoje_n = _casa['n'] - _karaoke_cantadas_n(conn, b['id'], _hoje, _hoje)
    _gorj = somar_pagos(conn, b['id'], _hoje, _hoje, 'gorjeta')
    gorjeta_hoje   = _gorj['total']
    gorjeta_hoje_n = _gorj['n']
    gorjeta_7dias = [{'dia': d, 'n': v['n'], 'tot': v['total']} for d, v in
                     sorted(somar_pagos(conn, b['id'], _7d, _hoje, 'gorjeta', por='dia').items(), reverse=True)]
    def _fila_painel(pai):
        return conn.execute(   # crítico leigo A2 (17/10/26): a ordem da TV (vip, furar a fila, chegada)
            # 25/10/26: pix_volta = pago com o PIX na conta do PubShow (a 🗑️ avisa "o PIX volta pro cliente")
            # 🎤 09/11/26 (V2b, D2): ⚡ → cantor pago → grátis (_SQL_GRUPO_FILA), a mesma ordem da TV
            f'''SELECT *, {_SQL_PIX_VOLTA} AS pix_volta{pai} FROM pubshow_pedidos WHERE business_id=? AND status="pendente"
               AND tipo<>"garcom" ORDER BY {_SQL_GRUPO_FILA}, created_at ASC, id ASC LIMIT 200''',   # 🙋 16/11/26: não é fila
            (b['id'],)
        ).fetchall()
    try:   # 🎵 revisão 29/11 (C5): + o momento da música que veio junto; banco sem a coluna = a consulta de antes
        fila = _fila_painel(_SQL_PAI_PAINEL)
    except sqlite3.OperationalError:
        fila = _fila_painel('')
    # 09/11/26 (revisão V2b): LIMIT 20 → 200 e o corte em 20 só DEPOIS da trava (a mesma ordem da TV)
    fila = _fila_com_trava(conn, b['id'], fila)[:20]   # 25/10/26 (trava do ⚡ furar): as músicas na ordem real da TV
    aguardando_pix = conn.execute(
        # 🎤 03/11/26 (V2a): o QR aberto do karaokê pago não é assunto do dono (seriam dezenas por noite)
        f'''SELECT * FROM pubshow_pedidos WHERE business_id=? AND status="aguardando_pix" AND tipo<>"donate_sistema"
           AND created_at >= datetime('now','-30 minutes'){" AND COALESCE(karaoke_pago,0)=0" if _K.pix_bares() else ""}
           ORDER BY created_at DESC LIMIT 20''',
        (b['id'],)
    ).fetchall()
    # 🛡️ mensagens pagas esperando o OK do gerente (cantada / pedido de namoro)
    aguardando_ok = conn.execute(
        '''SELECT * FROM pubshow_pedidos WHERE business_id=? AND status="aguardando_ok"
           ORDER BY created_at ASC LIMIT 20''',
        (b['id'],)
    ).fetchall()
    total_pedidos_bar = conn.execute(
        "SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND tipo<>'donate_sistema'", (b['id'],)
    ).fetchone()[0]

    # ── Receita acumulada (casa, só pago confirmado — soma única) ────────────
    receita_semana = somar_pagos(conn, b['id'], _7d, _hoje, 'casa')['total']
    receita_mes    = somar_pagos(conn, b['id'], _hoje.replace(day=1), _hoje, 'casa')['total']
    receita_total  = somar_pagos(conn, b['id'], conta='casa')['total']
    # Últimos 7 dias para mini-gráfico
    receita_7dias = {str(d): v['total'] for d, v in
                     sorted(somar_pagos(conn, b['id'], _7d, _hoje, 'casa', por='dia').items())}

    assinatura = conn.execute(
        'SELECT * FROM pubshow_assinaturas WHERE business_id=?', (b['id'],)
    ).fetchone()
    # 16/10/26 (V3-03): o passo 3 ("seu 1º pedido chegou") só conta pedido que chegou na fila/TV —
    # PIX abandonado (aguardando_pix), recusado ou parado na moderação não fecha o tutorial
    pedidos_que_chegaram = conn.execute(
        "SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status IN ('pendente','exibido','dispensado')",
        (b['id'],)
    ).fetchone()[0]
    tutorial = _tutorial_do_bar(conn, dict(b), pedidos_que_chegaram)   # checklist do topo de "Hoje" (B6)
    garcom_devolver = _garcom_a_devolver(conn, b['id'])   # 🙋 16/11/26 (L1): o card "A TV não chamou"
    conn.close()
    import json as _json
    bd = dict(b)
    bd['total_pedidos'] = total_pedidos_bar
    bloqueados_parsed = _bloqueados_do_bar(bd)   # 27/10/26: gorjeta desligada = Donate para o bar desligado
    try:    precos_parsed = _json.loads(bd.get('precos_custom') or '{}')
    except: precos_parsed = {}
    # VDA-01 (16/10/26): no modo Efí o preço salvo acima do teto aparece JÁ cortado (R$ 50). Assim o campo nunca
    # nasce acima do max (o navegador travaria o "Salvar" do formulário inteiro) e o dono vê o que o cliente paga.
    # 17/10/26 (Lote D, críticos CD2/CD3): precos_salvos = o que está no banco, sem corte. O campo leva ele em
    # data-salvo e o "salva sozinho" manda ele enquanto o dono não mexer naquele preço: salvar outra chave nunca mais
    # grava R$ 50 por cima do R$ 120 (nem R$ 5 por cima dos R$ 4 do Garage). A cobrança corta do mesmo jeito.
    # precos_cortados = [{'k', 'nome', 'antes', 'depois', 'motivo': 'teto'|'piso'}]: o aviso diz QUAL momento mudou.
    precos_salvos = dict(precos_parsed) if isinstance(precos_parsed, dict) else {}
    _fixo_painel = _preco_fixo_do_painel(bd)   # 💲 23/11/26: total fixo: o salvo não vale (nem dá aviso de corte)
    precos_cortados = []
    _teto_painel = _preco_teto(bd)
    if isinstance(precos_parsed, dict):
        for _k, _v in list(precos_parsed.items()):
            if _k not in TIPOS_PEDIDO or _k in TIPOS_SEMPRE_GRATIS or _k in _fixo_painel:
                continue
            try:
                _f = float(_v)
            except (TypeError, ValueError):
                continue
            _nome = TIPOS_PEDIDO[_k].get('nome', _k)
            # 27/10/26 (D1): o piso do furar vale na tela também (R$ 4 + R$ 1 = R$ 5); o banco guarda o custom
            _piso_k = max(_piso_do_bar(bd), PRECO_FLASH_EFI) if _k == 'flash' else _piso_do_bar(bd)
            if _teto_painel is not None and _f > _teto_painel:
                precos_parsed[_k] = _teto_painel
                precos_cortados.append({'k': _k, 'nome': _nome, 'antes': _f, 'depois': _teto_painel, 'motivo': 'teto'})
            elif 0 < _f < _piso_k:
                precos_parsed[_k] = _piso_k
                precos_cortados.append({'k': _k, 'nome': _nome, 'antes': _f, 'depois': _piso_k, 'motivo': 'piso'})
    try:    temas_habilitados = _json.loads(bd.get('temas_habilitados') or 'null')
    except: temas_habilitados = None
    try:    anuncios_parsed = _json.loads(bd.get('anuncios_json') or '[]')
    except: anuncios_parsed = []
    _fotos_on_painel, _fotos_painel = _fotos_tv(bd)   # 📸 10/12/26: o cartão Propaganda vira "N fotos na TV"
    if isinstance(anuncios_parsed, list):   # 📸 arte nossa 'off' (fora da TV) não aparece nem conta no cartão do dono
        anuncios_parsed = [s for s in anuncios_parsed if not (isinstance(s, dict) and s.get('off'))]
    try:    happy_hour = _json.loads(bd.get('happy_hour_json') or 'null')
    except: happy_hour = None
    try:    generos_jukebox = _json.loads(bd.get('generos_jukebox') or 'null')
    except: generos_jukebox = None
    hh_desconto_atual = _happy_hour_desconto(bd)
    # Canais que o plano do bar permite ver/selecionar na TV
    canais_plano = _plano_canais_permitidos(bd)
    # Lote C, fatia b (16/10/26): card "💰 Meu dinheiro" (só Efí ligada pro bar E conta conectada) e o retorno
    # do formulário do passo 4 (?conta_efi=ok|<erro>). Falhou a leitura do livro-caixa = sem card, nunca 500.
    _efi_bar = _efi_para(bd)
    _efi_sem_conta = _efi_bar and not _efi_conta_ok(bd)
    # 17/10/26 (caminho único): bar da lista sem a conta aceita vende pela PONTE e vê o passo 4 pra conectar a conta
    # (aí vira split). efi_conta_salva = salvou, mas a Efí ainda não aceitou (o robô confere de novo a cada 10 min).
    _efi_lista_bar = _efi_lista(bd)
    efi_ponte = _ponte_efi_para(bd)
    efi_conta_salva = bool(efi_ponte and _efi_conta_ok(bd))
    # CC2 (16/10/26), só Efí: quanto dos momentos do mês paga a mensalidade (texto do passo 4: "cai na hora" só
    # depois disso) e, nas cantadas/namoros esperando o OK, o que o cliente pagou e o que já caiu na conta do bar
    # (texto do "Não mostrar"). Falhou a leitura = textos genéricos, nunca 500.
    efi_mens_cent, efi_ok_info = 0, {}
    if _efi_lista_bar:
        try:
            _cm = _pp_conn()
            try:
                # 💎 23/11/26 (planos): bar com nível não tem mensalidade saindo dos momentos (o mesmo _sem_mens)
                if not (_tem_assinatura_ativa(bd['id']) or not bd.get('plano_ativo', 1) or _nivel_do_bar(bd)):
                    efi_mens_cent = pubshow_pay.plano_do_bar(_cm, bd)
                _ids_ok = [int(p['id']) for p in aguardando_ok] if _efi_bar else []
                if _ids_ok:
                    efi_ok_info = {r[0]: {'valor_cent': int(r[1]), 'bar_cent': int(r[2]) if r[3] else 0}
                                   for r in _cm.execute(
                                       'SELECT pedido_id, valor_cent, bar_cent, split_ok FROM pubshow_pay_cobrancas '
                                       'WHERE pedido_id IN (%s)' % ','.join('?' * len(_ids_ok)), _ids_ok)}
            finally:
                _cm.close()
        except Exception as _ex_cm:
            log.warning('[PUBSHOW] textos da Efí do bar %s não leram: %s', bd['id'], _ex_cm)
    meu_dinheiro = None
    if _efi_bar and not _efi_sem_conta:
        try:
            meu_dinheiro = _meu_dinheiro(bd)
        except Exception as _ex_md:
            log.warning('[PUBSHOW] Meu dinheiro do bar %s não leu: %s', bd['id'], _ex_md)
    _ce = (request.args.get('conta_efi') or '').strip()
    conta_efi_msg = ('' if not (_efi_lista_bar and _ce) else 'ok' if _ce in _OK_CONTA_EFI
                     else _erro_conta_efi(_ce, bd))
    conta_efi_ok_txt = _OK_CONTA_EFI.get(_ce, '') if conta_efi_msg == 'ok' else ''
    if conta_efi_msg == 'ok' and efi_ponte:
        conta_efi_ok_txt = _OK_CONTA_EFI_PONTE   # a Efí ainda não aceitou: o bar segue na ponte por enquanto
    # VCb-01 (16/10/26): a conta passou no passo 4 mas a Efí recusou o split no último momento pago (todo momento
    # dá "Pagamento indisponível"): aviso fixo no topo de Hoje + o formulário do passo 4 reaberto pra corrigir
    efi_split_recusado = False
    if _efi_bar and not _efi_sem_conta:
        try:
            _cs = _pp_conn()
            try:
                efi_split_recusado = bool(pubshow_pay.split_recusado(_cs, bd['id']))
            finally:
                _cs.close()
        except Exception as _ex_sr:
            log.warning('[PUBSHOW] split recusado do bar %s não lido: %s', bd['id'], _ex_sr)
    if efi_split_recusado:
        conta_efi_msg, conta_efi_ok_txt = ('' if conta_efi_msg == 'ok' else conta_efi_msg), ''
        if tutorial is None:
            tutorial = {'tv': True, 'qr': True, 'pedido': True, 'conta': False, 'feitos': 3, 'total': 4}
        elif tutorial.get('conta'):
            tutorial = dict(tutorial, conta=False, feitos=max(0, (tutorial.get('feitos') or 1) - 1))
    # Lote D (16/10/26): A3 aviso/pausa (só Efí), A5 faixa do "dia do pagamento" (os 2 modos), A4 "o PIX caiu" do
    # Recusar PIX (só Efí) e o teto de R$ 50 no formulário de preços (só Efí). Sem nada disso o HTML fica igual.
    efi_pausa = _efi_pausa(bd) if _efi_bar else None
    if efi_pausa and not (efi_pausa['pausado'] or efi_pausa['aviso']):
        efi_pausa = None
    faixa_semana = _faixa_semana(bd['id'])
    musicas_bloqueadas, ultimo_repasse = _painel_bloqueadas_e_repasse(bd, _efi_bar)
    repasse_pedido = _painel_pedido_repasse(bd, _efi_bar)
    return render_template('pubshow/painel.html',
                           karaoke_soma=(None if _efi_bar else _painel_karaoke_soma(bd)),   # 🎤 04/11/26: só mostra
                           musicas_bloqueadas=musicas_bloqueadas,   # painel por assunto (17/10/26): aba 🎵 Estilo
                           nao_tocar_txt=', '.join(_artistas_bloqueados(bd)),   # 🚫 22/10/26: "Não tocar aqui"
                           ultimo_repasse=ultimo_repasse,           # aba 💰 Dinheiro ("quando cai na sua conta")
                           repasse_pedido=repasse_pedido,           # aba 💰 Dinheiro: "Pedir meu repasse" no WhatsApp
                           gratis_min=GRATIS_INTERVALO_MIN,         # aba ✨ Pedidos: "1 música grátis a cada N min"
                           pausa_resta_s=_pausa_resta_s(bd),        # ⏸️ 25/10/26: o botão abre já no estado da TV
                           eleicao=_janela_eleitoral(),             # 18/10/26: 🛡️ "todo recado passa por aqui" (24-25/10)
                           # 🔇 modo esporte (outra sessão): a chave só aparece com a coluna E a rota no ar juntas
                           rota_modo_esporte=_rota_modo_esporte(),
                           meu_dinheiro=meu_dinheiro, conta_efi_msg=conta_efi_msg, brl_cent=_brl_cent,
                           conta_efi_ok_txt=conta_efi_ok_txt, efi_split_recusado=efi_split_recusado,
                           efi_mens_cent=efi_mens_cent, efi_ok_info=efi_ok_info,
                           efi_mens_pct=(pubshow_pay.mensal_pct() if _efi_lista_bar else 0),
                           efi_pausa=efi_pausa, faixa_semana=faixa_semana,
                           pix_caiu=(_efi_bar and (request.args.get('pix_caiu') or '').isdigit()),
                           pix_conferir_erro=(_efi_bar and request.args.get('pix_conferir') == 'erro'),
                           devolucao_suporte=(request.args.get('devolucao') == 'suporte'),   # 17/10/26 (decisão 3b)
                           preco_teto=_preco_teto(bd),
                           # VDB-02 (16/10/26): no modo Efí o "o cliente paga" dos Ajustes usa o MESMO R$ 1 do app do
                           # celular e da cobrança (pubshow_pay.conv_cent_para); no Asaas fica o do context_processor
                           # conserto 27/10/26: o MESMO somador do celular em toda rota (_taxa_pix_bar)
                           TAXA_SERVICO=_taxa_pix_bar(bd, 'flash'),
                           # Lote D A1: o preço DESTE bar (fundador: o travado) no "Assinar R$ X/mês"
                           PLANO=_plano_do_bar(bd),
                           b=bd, canais=canais_plano,
                           # 🎤 29/10/26: o card do karaokê só pro bar do piloto (PUBSHOW_KARAOKE_BARES); fora = nada
                           karaoke_ok=(_K.permitido(bd) and 'modo_karaoke' in bd), karaoke_on=_K.ligado(bd),
                           # 🎤 03/11/26 (V2a): com a env PIX vazia, tudo isto é vazio e o cartão é o de sempre
                           **_karaoke_painel_flags(bd),
                           estilos_bar=ESTILOS_BAR,   # Lote D C (16/10/26): os 5 botões do Estilo do bar
                           no_ar_txt=_no_ar_txt(bd), yt_txt=_yt_txt(bd),   # 20/10/26: 📺 No ar e o Pedir do YouTube
                           pedidos_hoje=_pedidos_com_hora_local([dict(p) for p in pedidos_hoje]),
                           # 29/10/26 (estilos 2): o que acende (o salvo, a mesma regra da TV e do celular), os botões
                           # com acervo e os títulos pequenos dos grupos
                           estilo_estado=_estilo_estado(bd), estilos_visiveis=_estilos_com_acervo(),
                           grupos_estilo=GRUPOS_ESTILO,
                           total_hoje=total_hoje, momentos_hoje_n=momentos_hoje_n,
                           # 17/10/26 (decisão 6): sem teste grátis (2º bar do CPF/CNPJ) ou teste já vencido
                           teste_acabou=((bd.get('trial_ends') or '')[:19] <= datetime.now().isoformat()[:19]),
                           segundo_bar=_segundo_bar_do_doc(bd),   # crítico leigo A1
                           gorjeta_hoje=gorjeta_hoje, gorjeta_hoje_n=gorjeta_hoje_n,
                           gorjeta_7dias=[dict(r) for r in gorjeta_7dias],
                           # verificador B12: no bar da ponte Efí o furar a fila padrão é R$ 4 (+ R$ 1 do app = R$ 5)
                           # 🙋 16/11/26: o garçom mostra o item deste bar (total R$ 1,40 menos a taxa), na ponte e no split
                           tipos_config=({k: (dict(v, preco=PRECO_FLASH_EFI) if k == 'flash' else
                                              dict(v, preco=PRECO_PULAR_EFI) if k == 'pular_espera' else
                                              dict(v, preco=_preco_garcom(bd) or 0) if k == 'garcom' else v)
                                          for k, v in _tipos_config(bd).items()} if _ponte_efi_para(bd) else
                                         {k: (dict(v, preco=_preco_garcom(bd) or 0) if k == 'garcom' else v)
                                          for k, v in _tipos_config(bd).items()}),
                           fila=_pedidos_com_hora_local([dict(f) for f in fila]),
                           aguardando_pix=_pedidos_com_hora_local([dict(p) for p in aguardando_pix]),
                           # 😏 16/11/26 (L2): "⏱️ falta X min" em cada cantada paga (_ok_com_prazo)
                           aguardando_ok=_pedidos_com_hora_local(_ok_com_prazo([dict(p) for p in aguardando_ok])),
                           cantada_ok_min=CANTADA_OK_SEG // 60,
                           garcom_devolver=garcom_devolver,   # 🙋 16/11/26 (L1): "✅ Devolvi em dinheiro"
                           # 27/10/26 (D6): o Donate para o sistema não existe pro dono (nem no TIPOS_INFO do JS)
                           tipos={k: v for k, v in TIPOS_PEDIDO.items() if k != 'donate_sistema'},
                           planos=PLANOS,
                           bloqueados_parsed=bloqueados_parsed,
                           precos_parsed=precos_parsed, precos_cortados=precos_cortados,
                           precos_salvos=precos_salvos,   # 17/10/26 (CD2/CD3): o salvo, sem corte (data-salvo)
                           piso_preco=_piso_do_bar(bd),   # 17/10/26 (CD3): o "o cliente paga" segue o piso da cobrança
                           # 06/11/26 (preço de lançamento): só a tela; o campo escondido segue com precos_salvos
                           promo_fds=_promo_fds_do_painel(bd),
                           preco_fixo=_fixo_painel,   # 💲 23/11/26: o item dos momentos de total fixo (selo = o PIX)
                           temas_habilitados=temas_habilitados,
                           anuncios_parsed=anuncios_parsed,
                           happy_hour=None,               # 17/10/26 (decisão 2): sem happy hour, o card some
                           hh_desconto_atual=0,
                           generos_jukebox=generos_jukebox,
                           canais_todos=CANAIS,
                           plano_max_anuncios=_plano_max_anuncios(bd),
                           fotos_on=_fotos_on_painel, fotos_tv_n=len(_fotos_painel),
                           tutorial=tutorial,
                           tv_sinal=_tv_sinal(bd),
                           tipos_gratis=TIPOS_SEMPRE_GRATIS,
                           # 💎 23/11/26 (planos): a regra do plano DESTE bar (passa por cima do context_processor, que não
                           # sabe o bar): o selo de cada momento, a frase da regra e o 🙋
                           divisao_txt=lambda total, tipo=None: divisao_txt(total, tipo, bd),
                           APP_REGRA_TXT=app_regra_txt(bd),
                           # 💰 29/11/26: no plano o 🙋 segue a mesma regra (nada de "no 🙋, R$ 0,70") e o donate saiu
                           GARCOM_APP_TXT='' if _nivel_do_bar(bd) else garcom_app_txt(bd), DONATE_APP_TXT='',
                           musica_div_txt='',   # 🎵 07/12/26 (leva32): música grátis nos 3 planos
                           nivel=_nivel_do_bar(bd), nivel_info=_nivel_info(bd), nivel_rotulo=nivel_txt(bd),
                           musica_paga=_musica_paga(bd), musica_preco_txt=_musica_preco_txt(bd),
                           # conserto da revisão: a frase do plano lida da regra que cobra; Básico/VIP no split sem
                           # assinatura ativa veem o "Assinar" (a mensalidade deles é só no Asaas)
                           plano_frase=plano_frase_txt(bd),
                           nivel_assinar=bool(_nivel_do_bar(bd) in ('basico', 'vip') and _efi_bar
                                              and not _tem_assinatura_ativa(bd['id'])),
                           receita_semana=receita_semana,
                           receita_mes=receita_mes,
                           receita_total=receita_total,
                           receita_7dias=receita_7dias,
                           now_brt=datetime.utcnow() - timedelta(hours=3),
                           timedelta=timedelta,
                           assinatura=dict(assinatura) if assinatura else None,
                           asaas_ativo=_gateway_ativo(bd),   # Asaas, ponte Efí ou split: PIX confirma sozinho
                           # Lote C (16/10/26): Efí ligada pro bar (link "Meu dinheiro") e, sem a conta Efí
                           # conectada, o aviso de que os momentos pagos estão indisponíveis (passo 4)
                           efi=_efi_bar,
                           efi_sem_conta=_efi_sem_conta,
                           efi_passo4=_efi_lista_bar, efi_ponte=efi_ponte, efi_conta_salva=efi_conta_salva,
                           promo_ativa=bool(bd.get('promo_msg') and bd.get('promo_expira') and bd['promo_expira'] > datetime.now().strftime('%Y-%m-%dT%H:%M:%S')))


def _rota_modo_esporte():
    """Painel por assunto (17/10/26): a chave "🔇 Vídeo sem música → sem som" (sessão "modo esporte") só aparece quando a
    rota dela existe neste deploy — coluna sem rota = chave que sempre falha."""
    from flask import current_app
    try:
        return any(r.rule == '/pubshow/painel/tv-mudo-sem-musica' for r in current_app.url_map.iter_rules())
    except Exception:
        return False


def _painel_bloqueadas_e_repasse(bd, efi_bar):
    """Painel por assunto (17/10/26). Só leitura; falhou = lista vazia / sem repasse, nunca 500.
    → ([{'id', 'titulo'}] das músicas do "🚫 nunca mais", mais nova em cima (até 50),
       {'valor_bar', 'valor_gorjeta', 'quando'} do último repasse manual do bar ou None — só fora da Efí do split,
       onde o dinheiro cai na conta do PubShow e o suporte repassa)."""
    ids = list(reversed(_videos_bloqueados(bd)))[:50]
    lista, rep = [{'id': y, 'titulo': ''} for y in ids], None
    try:
        conn = get_pubshow_db()
        try:
            if ids:
                q = ','.join('?' * len(ids))
                tit = {r[0]: r[1] for r in conn.execute(
                    f'SELECT youtube_id, titulo_pedido FROM pubshow_pedidos WHERE business_id=? AND youtube_id IN ({q}) '
                    "AND TRIM(COALESCE(titulo_pedido,''))<>'' ORDER BY id", [bd['id']] + ids)}
                tit.update({r[0]: (r[1] + (' - ' + r[2] if r[2] else '')) for r in conn.execute(
                    f'SELECT youtube_id, titulo, artista FROM pubshow_videos WHERE youtube_id IN ({q})', ids)})
                for m in lista:
                    m['titulo'] = tit.get(m['id']) or ''
            if not efi_bar:
                r = conn.execute('SELECT valor_bar, valor_gorjeta, ate_em, criado_em FROM pubshow_repasses_manuais '
                                 'WHERE business_id=? ORDER BY id DESC LIMIT 1', (bd['id'],)).fetchone()
                if r:
                    rep = {'valor_bar': float(r[0] or 0), 'valor_gorjeta': float(r[1] or 0),
                           'quando': _repasse_brt(r[3] or r[2], '%d/%m')}
        finally:
            conn.close()
    except Exception as ex:
        log.warning('[PUBSHOW] painel: bloqueadas/repasse do bar %s não leram: %s', bd.get('id'), ex)
    return lista, rep


def _painel_karaoke_soma(bd):
    """🎤 04/11/26: a linha "Do karaokê" do cartão "Quando cai na sua conta". None sem vez no palco a receber."""
    if not _K.pix_bares():
        return None
    try:
        conn = get_pubshow_db()
        try:
            k = _karaoke_no_repasse(conn, bd['id']).get(bd['id'])
        finally:
            conn.close()
        return f"{_brl(k['valor'])} · {_karaoke_vezes(k['n'])}" if k else None
    except Exception as ex:
        log.warning('[PUBSHOW] painel: soma do karaokê do bar %s não leu: %s', bd.get('id'), ex)
        return None


def _painel_pedido_repasse(bd, efi_bar):
    """20/10/26 (Diogo: "como sacar vai ser manual, poderia ter aqui o pedido via WhatsApp, e ele já me manda qual é o
    bar, o pix do bar e o valor somado do dia X ao Y"): o que o bar tem a receber — a MESMA conta da tela 💸 Repasses
    (só PIX com prova, ainda não marcado como repassado) — e o link do WhatsApp do suporte com tudo escrito.
    Bar no split Efí não tem repasse (cai na conta dele). Erro aqui nunca derruba o painel."""
    if efi_bar:
        return None
    from urllib.parse import quote as _quote
    try:
        conn = get_pubshow_db()
        try:
            a = _utc_txt(_utc_agora())
            d = _repasse_somar(conn, 'AND repasse_manual_id IS NULL AND datetime(created_at) <= datetime(?)', [a])
            d = d.get(bd['id']) or {}
            # 💎 23/11/26 (planos): o MESMO helper da tela 💸 Repasses (por tipo, em centavos)
            try:
                _pt = _repasse_por_tipo(conn, 'AND business_id=? AND repasse_manual_id IS NULL '
                                              'AND datetime(created_at) <= datetime(?)', [bd['id'], a]).get(bd['id'])
            except Exception as _ex_pt:
                log.warning('[PUBSHOW] 💎 repasse por tipo do bar %s: %s', bd.get('id'), _ex_pt)
                _pt = None
            w, wp = _repasse_where_pago()
            ini = conn.execute(f'SELECT MIN(created_at) FROM pubshow_pedidos WHERE business_id=? AND repasse_manual_id IS NULL '
                               f'AND datetime(created_at) <= datetime(?) AND {w}', [bd['id'], a] + wp).fetchone()[0]
        finally:
            conn.close()
        bar, gorj = round(float(d.get('bar') or 0), 2), round(float(d.get('gorj') or 0), 2)
        if _pt:
            bar, gorj = _pt['pix_bar_cent'] / 100, _pt['gorj_cent'] / 100
        total = round(bar + gorj, 2)
        reais = lambda v: f'R$ {v:.2f}'.replace('.', ',')
        de, ate = (_repasse_brt(ini, '%d/%m') if ini else ''), _repasse_brt(a, '%d/%m')
        chave = (bd.get('pix_key') or '').strip()
        titular = (bd.get('pix_nome_recebedor') or '').strip()
        linhas = ['💸 Pedido de repasse PubShow',
                  f'Bar: {bd.get("nome") or ""} (código {bd.get("code") or ""})',
                  f'Período: {de} a {ate}' if de else f'Até {ate}',
                  f'Plano: {nivel_txt(bd)}',   # 💎 23/11/26
                  f'Momentos (caixa da casa): {reais(bar)}',
                  *[f"  · {l['nome']}: {l['n']} · {reais(l['bar_cent'] / 100)}" for l in ((_pt or {}).get('linhas') or [])],
                  *([f'Gorjetas da equipe: {reais(gorj)}'] if gorj > 0 else []),   # 27/10/26: só o histórico
                  # 🙋 16/11/26 (L1): o PIX que o bar devolveu em dinheiro no balcão (já no total, 100% do bar). 24/11/26
                  # (acabamento): com a lista por tipo (_pt) ele já sai lá ('_balcao'); a linha antiga só sem ela
                  *([f"🙋 Devolvidos no balcão: {d['dev_n']} · {reais(d['dev'])} (100% do bar)"]
                    if d.get('dev_n') and not _pt else []),
                  f'Total: {reais(total)}',
                  f'Chave PIX: {chave}' if chave else 'Chave PIX: ainda não cadastrada no painel']
        if titular:
            linhas.append(f'Titular: {titular}')
        return {'bar': bar, 'gorj': gorj, 'total': total, 'de': de, 'ate': ate,
                'bar_fmt': reais(bar), 'gorj_fmt': reais(gorj), 'total_fmt': reais(total),
                'chave': chave, 'titular': titular,
                'wa_url': f'https://wa.me/{SUPORTE_WA}?text=' + _quote('\n'.join(linhas))}
    except Exception as ex:
        log.warning('[PUBSHOW] painel: pedido de repasse do bar %s não montou: %s', bd.get('id'), ex)
        return None


# ── Lote C (16/10/26): "Meu dinheiro" e a conta Efí do bar (só com a Efí ligada pro bar) ─────────────────
def _mes_mais(mes, n):
    """'2026-10' + n meses (n pode ser negativo)."""
    a, m = int(mes[:4]), int(mes[5:7]) - 1 + n
    return f'{a + m // 12:04d}-{m % 12 + 1:02d}'


def _utc_para_brt(ts):
    try:
        return datetime.strptime((ts or '')[:19], '%Y-%m-%d %H:%M:%S') - timedelta(hours=3)
    except ValueError:
        return None


def _meu_dinheiro(b, mes=None):
    """Lote C, fatia b (16/10/26): tudo que a tela "Meu dinheiro" (e o card do painel) mostra, lido do
    livro-caixa do pubshow_pay. Só com a Efí ligada pro bar. Não grava nada. Tudo em centavos."""
    atual = pubshow_pay.competencia()
    if not (mes and re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', mes)):
        mes = atual
    conn = _pp_conn()
    try:
        f = pubshow_pay.fechamento_mes(conn, b, mes)   # só relatório (split-only)
        ex = pubshow_pay.extrato(conn, b['id'], mes)
        conta = pubshow_pay.conta_do_bar(conn, b['id'])
        estornados = {r[0] for r in conn.execute(
            "SELECT pedido_id FROM pubshow_ledger WHERE business_id=? AND tipo='estorno' AND pedido_id IS NOT NULL",
            (b['id'],))}
        pids = sorted({l['pedido_id'] for l in ex['linhas'] if l['pedido_id']})
        # CC2 (16/10/26): momento recusado com a devolução ainda em andamento (o robô fecha em até 60 s, ou a Efí
        # demora) ainda está nas somas: a tela diz quanto está voltando pro cliente, em vez de somar calada
        em_devolucao = sum(int(r[0] or 0) for r in conn.execute(
            '''SELECT item_cent FROM pubshow_pay_cobrancas WHERE business_id=? AND competencia=?
                 AND (status='devolvendo' OR (status='paga' AND estornar=1))''', (b['id'], mes)))
        cobs = {}
        if pids:
            cobs = {r['pedido_id']: dict(r) for r in conn.execute(
                'SELECT pedido_id, tipo, recupera_cent FROM pubshow_pay_cobrancas WHERE pedido_id IN (%s)'
                % ','.join('?' * len(pids)), pids)}
    finally:
        conn.close()
    hoje = _hoje_brt()
    # VCa-07 (16/10/26): o que caiu DE VERDADE na conta Efí do bar = os repasses do split (rsp) do mês, não o
    # total dos momentos (a mensalidade e a compensação saem antes). E o "Hoje" não lista momento estornado.
    caiu = {c: -sum(l['valor_cent'] for l in ex['linhas'] if l['tipo'] == 'repasse_split' and l['conta'] == c)
            for c in ('casa', 'gorjeta')}
    hoje_linhas = [l for l in ex['linhas'] if l['tipo'] == 'credito' and l['pedido_id'] not in estornados
                   and (_utc_para_brt(l['criado_em']) or datetime.min).date() == hoje]
    hoje_cent = {c: sum(l['valor_cent'] for l in hoje_linhas if l['conta'] == c) for c in ('casa', 'gorjeta')}

    # Extrato simples: 1 linha por momento/gorjeta (o que entrou, o que pagou a mensalidade, o que caiu na conta),
    # estorno como linha própria (pode ser de um momento do mês passado) e ajuste manual. Mais novo em cima.
    por_pedido, outros = {}, []
    for l in ex['linhas']:
        if l['pedido_id'] and l['conta'] in ('casa', 'gorjeta'):
            por_pedido.setdefault(l['pedido_id'], []).append(l)
        elif l['tipo'] == 'ajuste' and l['conta'] in ('casa', 'gorjeta'):
            outros.append(l)
    extrato_simples = []
    for pid, ls in por_pedido.items():
        tipo = (cobs.get(pid) or {}).get('tipo') or ''
        # 🎤 03/11/26 (V2a): a cobrança do karaokê não é "Momento"
        t = {'emoji': '🎤', 'nome': 'Karaokê'} if tipo == 'karaoke' else TIPOS_PEDIDO.get(tipo, {})
        _n = re.sub(r'^[^\w]+|[^\w!?.)]+$', '', t.get('nome') or '').strip()   # "🍻 Brinde Geral! 🍻" → "Brinde Geral!"
        nome = (_n or ('Gorjeta' if ls[0]['conta'] == 'gorjeta' else 'Momento')) + f' #{pid}'
        cred = [l for l in ls if l['tipo'] == 'credito']
        if cred:
            item = cred[0]['valor_cent']
            mens = -sum(l['valor_cent'] for l in ls if l['tipo'] == 'mensalidade')
            bar = -sum(l['valor_cent'] for l in ls if l['tipo'] == 'repasse_split')
            partes = []
            if bar:
                partes.append(f'{_brl_cent(bar)} caiu na conta Efí do bar')
            if mens:
                partes.append(f'{_brl_cent(mens)} pagou a mensalidade')
            resto = item - mens - bar
            if resto > 0:   # CC2 (16/10/26): sem jargão (era "acertou estorno anterior")
                partes.append(f'{_brl_cent(resto)} cobriu um momento devolvido antes')
            if pid in estornados:
                partes.append('depois devolvido ao cliente')
            dt = _utc_para_brt(cred[0]['criado_em'])
            extrato_simples.append({'id': cred[0]['id'], 'emoji': t.get('emoji', '💰'), 'nome': nome,
                                    'conta': cred[0]['conta'], 'valor_cent': item,
                                    'quando': dt.strftime('%d/%m %H:%M') if dt else '',
                                    'dia': dt.strftime('%d/%m') if dt else '', 'caiu_cent': bar,
                                    'detalhe': ' · '.join(partes)})
        for l in ls:
            if l['tipo'] == 'estorno':
                dt = _utc_para_brt(l['criado_em'])
                extrato_simples.append({'id': l['id'], 'emoji': '↩️', 'nome': f'Devolvido ao cliente ({nome})',
                                        'conta': l['conta'], 'valor_cent': l['valor_cent'],
                                        'quando': dt.strftime('%d/%m %H:%M') if dt else '',
                                        'dia': dt.strftime('%d/%m') if dt else '', 'caiu_cent': 0,
                                        'detalhe': 'O PIX voltou pro cliente (a devolução saiu da conta do PubShow).'})
    for l in outros:
        dt = _utc_para_brt(l['criado_em'])
        extrato_simples.append({'id': l['id'], 'emoji': '✍️', 'nome': 'Ajuste', 'conta': l['conta'],
                                'valor_cent': l['valor_cent'], 'quando': dt.strftime('%d/%m %H:%M') if dt else '',
                                'dia': dt.strftime('%d/%m') if dt else '', 'caiu_cent': 0, 'detalhe': ''})
    extrato_simples.sort(key=lambda e: e['id'], reverse=True)
    # CC2 (16/10/26): com 200 momentos no mês, 1 linha por momento vira rolagem sem fim. Agrupa por dia (mais novo
    # em cima): total do dia (o que entrou menos o devolvido) e quanto caiu na conta; os detalhes abrem ao tocar.
    extrato_dias = []
    for e in extrato_simples:
        if not extrato_dias or extrato_dias[-1]['dia'] != e['dia']:
            extrato_dias.append({'dia': e['dia'], 'total_cent': 0, 'caiu_cent': 0, 'n': 0, 'itens': []})
        d = extrato_dias[-1]
        d['itens'].append(e)
        d['total_cent'] += e['valor_cent']
        d['caiu_cent'] += e['caiu_cent']
        d['n'] += 1 if (e['valor_cent'] > 0 and e['emoji'] != '✍️') else 0

    _mens_asaas = _tem_assinatura_ativa(b['id'])
    _mens_nivel = _nivel_info(b)   # 💎 23/11/26 (planos): com plano, a mensalidade nunca sai dos momentos
    # Seletor de mês: do mês do cadastro (no máximo 12 pra trás) até o mês atual
    ini = _utc_para_brt(b.get('created_at') or '')
    primeiro = max(ini.strftime('%Y-%m') if ini else atual, _mes_mais(atual, -12))
    return {'f': f, 'ex': ex, 'mes': mes, 'conta': conta, 'caiu_cent': caiu, 'hoje_linhas': hoje_linhas,
            'hoje_cent': hoje_cent, 'extrato_simples': extrato_simples, 'extrato_dias': extrato_dias,
            'em_devolucao_cent': em_devolucao,
            'recupera_cent': sum((c.get('recupera_cent') or 0) for p, c in cobs.items() if p in por_pedido),
            'mes_atual': mes == atual, 'mes_nome': f'{_MESES_PT[int(mes[5:7]) - 1]} {mes[:4]}',
            'mes_ant': _mes_mais(mes, -1) if mes > primeiro else '',
            'mes_prox': _mes_mais(mes, 1) if mes < atual else '',
            # VCa-02: bar que ainda paga a assinatura no Asaas não tem mensalidade tirada no split (jukebox())
            'mens_no_asaas': _mens_asaas or bool(_mens_nivel),
            'mens_nivel': _mens_nivel, 'mens_tem_ass': _mens_asaas,   # 💎 23/11/26: o plano e se já assinou
            # VCb-02 (16/10/26): o MESMO critério do jukebox() (sem_mensalidade): quem cancelou (plano_ativo=0) e segue
            # aberto até o fim do mês pago (ativo_ate) não tem mensalidade tirada dos momentos. Só no mês atual.
            'mens_mes_pago': bool(mes == atual and not _mens_asaas and not b.get('plano_ativo', 1))}


@pubshow_bp.route('/painel/dinheiro')
@pubshow_login_required
def painel_dinheiro():
    """Tela "Meu dinheiro" (§3.5 do PAGAMENTO_NOVO): o mês ao vivo, do livro-caixa. Não grava nada.
    ?mes=AAAA-MM (torto = mês atual). Lote C fatia b (16/10/26): a conta sai do _meu_dinheiro()."""
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')
    if not _efi_para(b):
        return redirect('/pubshow/painel')
    md = _meu_dinheiro(dict(b), (request.args.get('mes') or '').strip())
    return render_template('pubshow/dinheiro.html', b=dict(b), tipos=TIPOS_PEDIDO, brl_cent=_brl_cent, **md)


_ERROS_CONTA_EFI = {
    'titular_diferente_do_cadastro': 'A conta Efí tem que estar no MESMO CPF/CNPJ do cadastro do bar.',
    # CC1 X7 (16/10/26): trocar a conta já conectada (e que a Efí não recusou) só pelo suporte
    'conta_ja_conectada': ('A conta Efí do bar já está conectada. Pra trocar de conta, chama o suporte no WhatsApp '
                           f'{SUPORTE_WA_FMT}.'),
    'documento_invalido': 'CPF/CNPJ inválido. Confere os números.',
    'conta_invalida': 'Número da conta Efí inválido. Ele aparece no app da Efí, em "Minha conta".',
    # VCb-01 (16/10/26): a Efí conferiu e recusou (conta de outro titular, número errado, PJ com outro CNPJ)
    'efi_recusou_conta': 'A Efí não achou essa conta nesse CPF/CNPJ. Confere o número da conta no app da Efí, em "Minha conta".',
    # 17/10/26 (decisão 3c): conta Efí (ou titular) com devolução em aberto em outro bar
    'conta_com_divida': ('Essa conta Efí tem devolução em aberto em outro bar. Pra conectar, fale com o suporte no '
                         f'WhatsApp {SUPORTE_WA_FMT}.'),
}
# VCb-01: os 2 "deu certo" do passo 4 — a Efí aceitou a conta, ou não respondeu agora (a conta fica salva)
# CC2 (16/10/26): "o 1º momento confirma" era falso — os primeiros momentos do mês pagam a mensalidade e não caem
# na conta do bar (o 1º split só sai depois). O texto agora aponta pro "Meu dinheiro", onde ele vê cada centavo.
_OK_CONTA_EFI = {
    'ok': '✅ Conta salva e aceita pela Efí. Você vê cada centavo em 💰 Meu dinheiro.',
    'salva': ('✅ Conta salva. A Efí não respondeu agora: se ela recusar a conta quando o dinheiro for cair nela, '
              'o painel avisa aqui. Você vê cada centavo em 💰 Meu dinheiro.'),
}
# 17/10/26 (caminho único): conta salva sem a Efí aceitar = o bar segue na PONTE até ela aceitar (o robô confere)
_OK_CONTA_EFI_PONTE = ('✅ Conta salva. A Efí não respondeu agora: até ela confirmar a conta, o dinheiro dos momentos '
                       'segue no repasse de toda semana. Quando ela confirmar, cada momento cai na hora na tua conta.')


def _erro_conta_efi(cod, b):
    """Texto do erro do passo 4. CC2 (16/10/26): no 'titular diferente', diz em qual documento está o cadastro
    (só o fim) e o que fazer: o dono não consegue trocar o CPF/CNPJ do cadastro sozinho."""
    if cod == 'titular_diferente_do_cadastro':
        doc = re.sub(r'[^0-9A-Z]', '', str((b['cpf_cnpj'] if b else '') or '').upper())
        if len(doc) in (11, 14):
            tipo = 'CPF' if len(doc) == 11 else 'CNPJ'
            return (f'A conta Efí tem que estar no MESMO CPF/CNPJ do cadastro do bar. Teu cadastro está no {tipo} '
                    f'terminado em {doc[-2:]} e essa conta é de outro documento: abra a conta Efí nesse {tipo}, ou '
                    f'chama o suporte no WhatsApp {SUPORTE_WA_FMT} se o cadastro está errado.')
    return _ERROS_CONTA_EFI.get(cod, 'Não deu pra salvar. Tenta de novo.')


def _avisar_conta_efi(b, conta, trocou):
    """CC1 X7 (16/10/26): avisa o dono no WhatsApp (e no e-mail) quando a conta Efí que recebe os momentos é
    conectada ou trocada. Em fundo, não segura a resposta. Se não foi ele, chama o suporte."""
    tel, nome, email = (b['telefone'] or ''), (b['nome'] or ''), (b['email'] or '')
    fim = str(conta or '')[-4:]
    acao = 'trocada' if trocou else 'conectada'
    txt = (f'💰 *PUBSHOW*\n\nOlá, {nome}! A conta Efí que recebe o dinheiro dos momentos foi {acao}: '
           f'conta final {fim}.\n\nSe não foi você, fale com o suporte agora: {SUPORTE_WA_FMT}.')
    def _envia():
        try:
            if tel:
                _pubshow_send_wa(tel, txt)
            if email:
                _pubshow_enviar_email(email, f'PUBSHOW — conta Efí do bar {acao}',
                                      f'<p>Olá, {_html_escape(nome)}!</p><p>A conta Efí que recebe o dinheiro dos '
                                      f'momentos foi {acao}: conta final <strong>{_html_escape(fim)}</strong>.</p>'
                                      f'<p>Se não foi você, fale com o suporte agora: WhatsApp {SUPORTE_WA_FMT}.</p>')
        except Exception as ex:
            log.warning('[PUBSHOW] aviso de conta Efí falhou: %s', ex)
    _threading.Thread(target=_envia, daemon=True).start()


@pubshow_bp.route('/painel/conta-efi', methods=['POST'])
@pubshow_login_required
def painel_conta_efi():
    """Passo 4 do tutorial (§3.6): o dono diz em qual conta Efí o dinheiro dos momentos cai. O titular tem que
    ser o CPF/CNPJ do cadastro (C7: conta de outra pessoa é recusada; a Efí confere de novo no split)."""
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')
    xhr = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    if not _efi_lista(b):   # 17/10/26 (caminho único): o bar da ponte conecta aqui (e vira split)
        if xhr:
            return jsonify({'ok': False, 'erro': 'Recebimento pela Efí ainda não está ligado pra este bar.'}), 400
        return redirect('/pubshow/painel')
    conn = _pp_conn()
    try:
        # CC1 X7 (16/10/26): a rota não tem CSRF (SameSite=None no app inteiro, A2.11) e trocava em silêncio uma conta
        # já conectada. Agora: conta que a Efí JÁ ACEITOU só troca pelo suporte. Salvar de novo só vale quando ela
        # nunca foi aceita (a Efí não respondeu no passo 4) ou quando a Efí recusou o split no último momento pago
        # (o aviso "Corrigir a conta" do VCb-01). E o dono recebe aviso no WhatsApp/e-mail a cada conta salva.
        _antes = pubshow_pay.conta_do_bar(conn, b['id'])
        if (_antes and pubshow_pay.conta_aceita(conn, b['id'])
                and not pubshow_pay.split_recusado(conn, b['id'])):
            r = {'erro': 'conta_ja_conectada'}
        else:
            # VCb-01 (16/10/26): conferir=True → a Efí confere a conta (config de split de verdade) ANTES de gravar
            r = pubshow_pay.salvar_conta_efi(conn, b['id'], request.form.get('conta_efi', ''),
                                             request.form.get('doc', ''), b['cpf_cnpj'],
                                             (request.form.get('titular_nome') or '').strip(), conferir=True)
    finally:
        conn.close()
    _c_rota = _cache_rota()
    if _c_rota is not None:
        _c_rota.pop(int(b['id']), None)   # a conta mudou: a rota (ponte/split) deste bar é lida de novo
    erro = '' if r.get('ok') else _erro_conta_efi(r.get('erro'), b)
    msg = '' if erro else ('ok' if r.get('conferida') else 'salva')
    if not erro:
        log.info('[PUBSHOW] Efí: bar %s conectou a conta Efí %s (%s)', b['id'], r.get('efi_conta'),
                 'aceita pela Efí' if msg == 'ok' else 'a Efí não respondeu')
        _avisar_conta_efi(b, r.get('efi_conta'), bool(_antes))
    if xhr:
        return jsonify({'ok': not erro, 'erro': erro, 'msg': msg}), (200 if not erro else 400)
    # 09/11/26: o formulário da conta Efí mora no pé do 💰 Dinheiro: a volta abre essa aba
    return redirect('/pubshow/painel?aba=dinheiro&conta_efi=' + (msg if not erro else (r.get('erro') or 'erro')))


# ── Lote D A5 (16/10/26): "dia do pagamento" — toda segunda às 10h (Brasília), 1 aviso por bar por semana ──────
# WhatsApp do bar (e-mail de reserva) + faixa no painel até o dono fechar. Os 2 modos: na Efí o valor é o que CAIU na
# conta Efí do bar (repasses do split) e a frase termina com "Já está na sua conta Efí."; no Asaas, os momentos e as
# gorjetas pagos na semana, sem essa frase. Semana com R$ 0 não manda nada. A chave (bar, semana) impede mandar 2x.
_SEMANA_HORA_BRT = 10


def _aviso_semana_asaas() -> bool:
    """17/10/26 (decisão 7 do Diogo): no modo Asaas o dinheiro dos momentos está na conta do PubShow (repasse manual)
    e o Garage tem o acumulado desde 12/set pra acertar: o aviso "rendeu R$ X" fica DESLIGADO no Asaas (hoje = só o
    Garage) até o Diogo pôr PUBSHOW_AVISO_SEMANA_ASAAS=1. Na Efí (dinheiro já na conta do bar) segue ligado."""
    return (os.environ.get('PUBSHOW_AVISO_SEMANA_ASAAS') or '0').strip() == '1'


def _texto_semana(b, momentos_cent, gorjeta_cent, efi):
    # 27/10/26: sem gorjeta na semana, sem a frase (o Donate para o bar já está em momentos_cent, a conta 'casa')
    txt = f'🎉 Semana passada o PubShow rendeu {_brl_cent(momentos_cent)} pro {b["nome"]}'
    txt += f' e {_brl_cent(gorjeta_cent)} de gorjeta pra equipe.' if gorjeta_cent else '.'
    return txt + (' Já está na sua conta Efí.' if efi else '')


def _faixa_semana(bid):
    """Faixa do painel: o aviso da semana mais nova que o dono ainda não fechou ({'semana', 'texto'}) ou None."""
    try:
        conn = get_pubshow_db()
        try:
            r = conn.execute('''SELECT semana, texto FROM pubshow_semana_aviso WHERE business_id=? AND fechado_em IS NULL
                                ORDER BY semana DESC LIMIT 1''', (bid,)).fetchone()
        finally:
            conn.close()
        return dict(r) if r else None
    except Exception as ex:
        log.warning('[PUBSHOW] faixa da semana do bar %s não lida: %s', bid, ex)
        return None


def _manda_ao_dono(b, txt, assunto, titulo, os_dois=False):
    """WhatsApp do bar; o e-mail é a reserva (ou vai junto, com os_dois=True). Devolve o canal que saiu."""
    tel, email = (b.get('telefone') or '').strip(), (b.get('email') or '').strip()
    canal = ''
    try:
        if tel and _pubshow_send_wa(tel, txt):
            canal = 'whatsapp'
    except Exception as ex:
        log.warning('[PUBSHOW] WhatsApp pro bar %s falhou: %s', b.get('id'), ex)
    if email and (os_dois or not canal):
        try:
            if _pubshow_enviar_email(email, assunto, _email_html_base(
                    titulo, f'<p style="color:#e5e7eb;font-size:16px;line-height:1.6;margin:0">{_html_escape(txt)}</p>')):
                canal = f'{canal}+email' if canal else 'email'
        except Exception as ex:
            log.warning('[PUBSHOW] e-mail pro bar %s falhou: %s', b.get('id'), ex)
    return canal or 'nenhum'


def dia_do_pagamento(agora=None):
    """Roda o "dia do pagamento" (o robô chama a cada 10 min; só faz algo na segunda depois das 10h de Brasília).
    agora = UTC naive (testes). Devolve um resumo {'rodou', 'semana', 'enviados', 'zerados', 'ja'}."""
    agora = agora or datetime.utcnow()
    brt = agora - timedelta(hours=3)
    if brt.weekday() != 0 or brt.hour < _SEMANA_HORA_BRT:
        return {'rodou': False}
    seg, dom = brt.date() - timedelta(days=7), brt.date() - timedelta(days=1)   # a semana passada (seg a dom)
    ini_utc = datetime(seg.year, seg.month, seg.day) + timedelta(hours=3)
    fim_utc = datetime(brt.year, brt.month, brt.day) + timedelta(hours=3)
    semana = seg.isoformat()
    out = {'rodou': True, 'semana': semana, 'enviados': 0, 'zerados': 0, 'ja': 0, 'desligados': 0}
    conn = get_pubshow_db()
    try:
        bares = [dict(r) for r in conn.execute('SELECT * FROM pubshow_businesses WHERE COALESCE(suspenso,0)=0')]
        ja = {r[0] for r in conn.execute('SELECT business_id FROM pubshow_semana_aviso WHERE semana=?', (semana,))}
    finally:
        conn.close()
    for b in bares:
        if b['id'] in ja:
            out['ja'] += 1
            continue
        try:
            efi = _efi_para(b)
            modo = 'efi' if efi else 'asaas'
            if efi:
                cx = _pp_conn()
                try:
                    # VDA-03 (16/10/26): o líquido (momento devolvido não conta), igual ao Asaas (STATUS_PAGOS)
                    v = pubshow_pay.rendeu_no_periodo(cx, b['id'], ini_utc, fim_utc)
                    # 17/10/26 (Lote D, críticos CD2): na semana da migração o bar também vendeu pelo Asaas (antes de
                    # entrar na lista): soma os 2. Pedido com cobrança Efí fica de fora daqui (já está no da Efí).
                    va = {c: _somar_pagos_fora_da_efi(cx, b['id'], seg, dom, c) for c in ('casa', 'gorjeta')}
                finally:
                    cx.close()
                mc, gc = v['casa'] + va['casa'], v['gorjeta'] + va['gorjeta']
                # o dinheiro do Asaas não está na conta Efí: com ele na soma, a frase sai sem "Já está na sua conta Efí."
                efi = not (va['casa'] or va['gorjeta'])
                modo = 'efi' if efi else 'misto'
            else:
                if not _aviso_semana_asaas():
                    out['desligados'] += 1   # decisão 7: sem aviso no modo Asaas até o acerto do Garage
                    continue
                cx = get_pubshow_db()
                try:
                    mc = int(round(somar_pagos(cx, b['id'], seg, dom, 'casa')['total'] * 100))
                    gc = int(round(somar_pagos(cx, b['id'], seg, dom, 'gorjeta')['total'] * 100))
                finally:
                    cx.close()
            if mc + gc <= 0:
                out['zerados'] += 1          # semana com R$ 0: não manda nada (nem faixa)
                continue
            txt = _texto_semana(b, mc, gc, efi)
            cx = get_pubshow_db()
            try:
                n = cx.execute('''INSERT OR IGNORE INTO pubshow_semana_aviso
                                  (business_id, semana, modo, momentos_cent, gorjeta_cent, texto, criado_em)
                                  VALUES (?,?,?,?,?,?,datetime('now'))''',
                               (b['id'], semana, modo, mc, gc, txt)).rowcount
                cx.commit()
            finally:
                cx.close()
            if n != 1:                       # outro worker já reservou esta semana deste bar
                out['ja'] += 1
                continue
            canal = _manda_ao_dono(b, txt, 'PUBSHOW — sua semana', 'Sua semana no PubShow')
            cx = get_pubshow_db()
            try:
                cx.execute("UPDATE pubshow_semana_aviso SET canal=?, enviado_em=datetime('now') "
                           "WHERE business_id=? AND semana=?", (canal, b['id'], semana))
                cx.commit()
            finally:
                cx.close()
            out['enviados'] += 1
        except Exception as ex:
            log.error('[PUBSHOW] dia do pagamento do bar %s falhou: %s', b.get('id'), ex)
    return out


# ── Lote D A3 (16/10/26): aviso de pausa 7 dias antes (só modo Efí) ─────────────────────────────────────────────
def _texto_pausa(b, pz, sem_conta=False):
    if pz['pausado']:
        return ('⏸️ O PubShow está pausado neste bar: faz mais de 60 dias sem nenhum momento pago. Os momentos, a '
                f'música e a TV estão parados. Pra religar, fale com o suporte no WhatsApp {SUPORTE_WA_FMT}.')
    return (f'⚠️ Faz {pz["dias"]} dias que nenhum momento é pago no PubShow do {b["nome"]}. Se nenhum momento for '
            f'pago até {pz["pausa_em_brt"]}, o PubShow pausa neste bar (momentos, música e TV). '
            + ('Pra continuar, conecte a conta Efí do bar no passo 4 do painel ou fale com o suporte no WhatsApp '
               f'{SUPORTE_WA_FMT}.' if sem_conta else
               f'Pra continuar, é só vender um momento, ou fale com o suporte no WhatsApp {SUPORTE_WA_FMT}.'))


def _precos_acima_do_teto(b):
    """[(nome do momento, preço salvo)] dos preços salvos acima do teto da Efí (R$ 50), em ordem de TIPOS_PEDIDO."""
    import json as _json
    try:
        custom = _json.loads(b.get('precos_custom') or '{}')
    except Exception:
        return []
    if not isinstance(custom, dict):
        return []
    out = []
    for k, t in TIPOS_PEDIDO.items():
        # 💲 23/11/26: momento de total fixo (PRECO_TOTAL_FIXO) não usa o preço salvo: nada foi cortado nele (a mesma
        # condição do _precos_do_bar e do aviso do painel); sem isto o WhatsApp dizia "R$ 50" e o cliente paga a tabela
        if k in TIPOS_SEMPRE_GRATIS or k not in custom or _preco_total_fixo(b, k) is not None:
            continue
        try:
            v = float(custom[k])
        except (TypeError, ValueError):
            continue
        if math.isfinite(v) and v > PRECO_TETO_EFI:
            out.append(((t.get('nome') or k).replace(t.get('emoji') or '', '').strip(), v))
    return out


def _avisar_precos_teto(b):
    """Lote D, críticos (17/10/26, CD2): bar que entrou na Efí com preço salvo acima de R$ 50 recebe 1 WhatsApp (e-mail
    de reserva) dizendo QUAIS momentos passaram a sair por R$ 50. 1 vez por bar (pubshow_meta). Só na Efí (ponte ou
    split: o teto vale nos 2 desde o caminho único, 17/10/26)."""
    if not _rota_efi(b):
        return False
    cortados = _precos_acima_do_teto(b)
    if not cortados:
        return False
    conn = get_pubshow_db()
    try:
        conn.execute('CREATE TABLE IF NOT EXISTS pubshow_meta (chave TEXT PRIMARY KEY, valor TEXT)')
        n = conn.execute("INSERT OR IGNORE INTO pubshow_meta (chave, valor) VALUES (?, datetime('now'))",
                         (f'aviso_teto_efi:{b["id"]}',)).rowcount
        conn.commit()
    finally:
        conn.close()
    if n != 1:
        return False
    lista = '; '.join(f'{nome}: era {_brl_cent(int(round(v * 100)))}' for nome, v in cortados)
    txt = (f'⚠️ PubShow do {b["nome"]}: no pagamento novo, cada momento custa no máximo '
           f'{_brl_cent(int(PRECO_TETO_EFI * 100))}. Estes passaram a sair por {_brl_cent(int(PRECO_TETO_EFI * 100))}: '
           f'{lista}. Pra mudar, abra o painel em 💰 Dinheiro. Dúvida? WhatsApp {SUPORTE_WA_FMT}.')
    _manda_ao_dono(b, txt, 'PUBSHOW — preços dos momentos', 'Preços dos momentos')
    return True


def avisos_pausa(agora=None):
    """Manda o aviso dos 7 dias antes da pausa (WhatsApp E e-mail), 1 vez por ciclo por bar. Só modo Efí.
    17/10/26 (Lote D, críticos CD2): também o aviso dos preços cortados no teto (1 vez por bar, _avisar_precos_teto)."""
    if not _efi_ligado():
        return {'rodou': False}
    out = {'rodou': True, 'avisados': 0}
    conn = get_pubshow_db()
    try:
        bares = [dict(r) for r in conn.execute('SELECT * FROM pubshow_businesses WHERE COALESCE(suspenso,0)=0')]
    finally:
        conn.close()
    hoje = datetime.now().strftime('%Y-%m-%d')
    for b in bares:
        _rota = _rota_efi(b)
        if not _rota:
            continue
        # VDA-05 (16/10/26): bar cancelado (plano_ativo=0 e sem mês pago valendo) já está fechado: não recebe aviso
        if not b.get('plano_ativo') and not ((b.get('ativo_ate') or '')[:10] >= hoje):
            continue
        try:
            # 17/10/26 (Lote D, críticos CD2): 1 WhatsApp (1 vez só) com os preços que viraram R$ 50 ao entrar na Efí
            if _avisar_precos_teto(b):
                out['teto'] = out.get('teto', 0) + 1
        except Exception as ex:
            log.error('[PUBSHOW] aviso dos preços cortados do bar %s falhou: %s', b.get('id'), ex)
        if _rota != 'split':
            continue   # caminho único (17/10/26): a pausa de 60 dias é só do split (o bar da ponte segue o Asaas)
        try:
            cx = _pp_conn()
            try:
                # robo=True: o robô marca que viu o bar na Efí (17/10/26, CD2: quem volta depois de 1 dia fora recomeça)
                pz = pubshow_pay.pausa_do_bar(cx, b, agora, robo=True)
                sem_conta = not pubshow_pay.conta_do_bar(cx, b['id'])
                mandar = (pz['aviso'] and not pz['avisado']
                          and pubshow_pay.marcar_aviso_pausa(cx, b['id'], pz['ref'], agora))
            finally:
                cx.close()
            if mandar:
                # VDA-05: sem conta Efí ele não consegue "vender um momento" (momentos pagos ficam indisponíveis)
                _manda_ao_dono(b, _texto_pausa(b, pz, sem_conta), 'PUBSHOW — aviso de pausa', 'Aviso de pausa',
                               os_dois=True)
                out['avisados'] += 1
        except Exception as ex:
            log.error('[PUBSHOW] aviso de pausa do bar %s falhou: %s', b.get('id'), ex)
    return out


def rodar_avisos(agora=None):
    """1 rodada do robô de avisos do Lote D: dia do pagamento (os 2 modos) + aviso de pausa (só Efí)."""
    return {'semana': dia_do_pagamento(agora), 'pausa': avisos_pausa(agora)}


_AVISOS_INICIADO = False


def iniciar_avisos(intervalo_min=10, delay_inicial_seg=180):
    """Thread daemon do Lote D (a cada 10 min). 1 por processo; vários workers não mandam 2x (a chave no banco).
    Desliga com PUBSHOW_AVISOS=0 (e com PUBSHOW_FAXINEIRO=0, a chave que os testes usam pros robôs de fundo)."""
    global _AVISOS_INICIADO
    if _AVISOS_INICIADO:
        return False
    if os.environ.get('PUBSHOW_AVISOS', '1') == '0' or os.environ.get('PUBSHOW_FAXINEIRO', '1') == '0':
        log.info('[PUBSHOW] robô de avisos desligado (PUBSHOW_AVISOS/PUBSHOW_FAXINEIRO=0)')
        return False
    _AVISOS_INICIADO = True

    def _loop():
        _time.sleep(delay_inicial_seg + random.randint(0, 60))
        while True:
            try:
                r = rodar_avisos()
                if (r.get('semana') or {}).get('enviados') or (r.get('pausa') or {}).get('avisados'):
                    log.info('[PUBSHOW] avisos: %s', r)
            except Exception as ex:
                log.error('[PUBSHOW] robô de avisos: %s', ex)
            _time.sleep(intervalo_min * 60)

    _threading.Thread(target=_loop, daemon=True, name='pubshow-avisos').start()
    log.info('[PUBSHOW] robô de avisos iniciado (a cada %d min)', intervalo_min)
    return True


@pubshow_bp.route('/painel/semana/fechar', methods=['POST'])
@pubshow_login_required
def painel_semana_fechar():
    """Lote D A5: o dono fechou a faixa do "dia do pagamento" (ela some até a próxima segunda)."""
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')
    conn = get_pubshow_db()
    conn.execute("UPDATE pubshow_semana_aviso SET fechado_em=datetime('now') WHERE business_id=? AND fechado_em IS NULL",
                 (b['id'],))
    conn.commit(); conn.close()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True})
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/fila-json')
@pubshow_login_required
def painel_fila_json():
    """Retorna fila + aguardando_pix como JSON — usado pelo polling do painel sem recarregar a página."""
    b = _get_business()
    if not b:
        return jsonify({'error': 'não autorizado'}), 401
    conn = get_pubshow_db()
    _garcom_vencer(conn, b['id'])   # 🙋 16/11/26 (L1): o painel aberto vence o 🙋 que a TV não chamou

    def _fila_sql(kara, ordem):
        return conn.execute(
            f'''SELECT id, nome_cliente, tipo, mensagem, valor, created_at, youtube_id, titulo_pedido,
                      pago_em, valor_cobrado, {_SQL_PIX_VOLTA} AS pix_volta{kara}
               FROM pubshow_pedidos WHERE business_id=? AND status="pendente" AND tipo<>"garcom"   -- 🙋 16/11/26: não é fila
               ORDER BY {ordem}, created_at ASC, id ASC LIMIT 200''',   # crítico leigo A2: a ordem da TV
            (b['id'],)
        ).fetchall()
    # 🎤 29/10/26: só com o modo karaokê a linha leva as 2 colunas (o "🙈 Esconder nome" da fila); desligado = igual
    # 09/11/26 (revisão V2b): o karaoke_pago vem SEMPRE (antes só com as envs do piloto): o _fila_com_trava põe o cantor
    # depois do ⚡ como a TV (D2), mesmo com as envs vazias. Banco sem a coluna (migração falhou) = a consulta de antes.
    # LIMIT 20 → 200 e o corte em 20 só DEPOIS da trava (a mesma ordem da TV)
    _kcols = ((', karaoke, karaoke_nome_oculto, karaoke_mesa' if _K.ligado(b) else '')   # 🎤 18/11/26: + a mesa
              + ', COALESCE(karaoke_pago,0) AS karaoke_pago, COALESCE(musica_frente,0) AS musica_frente'   # 🎂 30/11
              + (', karaoke_faltas' if _K.pix_bares() else ''))
    try:
        try:   # 🎵 revisão 29/11 (C5): + o momento da música que veio junto; banco sem a coluna = sem ele
            fila = _fila_sql(_kcols + _SQL_PAI_PAINEL, _SQL_GRUPO_FILA)
        except sqlite3.OperationalError:
            fila = _fila_sql(_kcols, _SQL_GRUPO_FILA)
    except sqlite3.OperationalError:
        fila = _fila_sql('', 'CASE tipo WHEN "vip" THEN 1 WHEN "flash" THEN 2 ELSE 3 END')
    fila = _fila_com_trava(conn, b['id'], fila)[:20]   # 25/10/26 (trava do ⚡ furar): as músicas na ordem real da TV
    aguardando = conn.execute(
        f'''SELECT id, nome_cliente, tipo, mensagem, valor, created_at, youtube_id, titulo_pedido
           FROM pubshow_pedidos WHERE business_id=? AND status="aguardando_pix" AND tipo<>"donate_sistema"
           AND created_at >= datetime('now','-30 minutes'){" AND COALESCE(karaoke_pago,0)=0" if _K.pix_bares() else ""}
           ORDER BY created_at DESC LIMIT 20''',
        (b['id'],)
    ).fetchall()
    aguardando_ok_n = conn.execute(
        'SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND status="aguardando_ok"', (b['id'],)
    ).fetchone()[0]
    _gdv = _garcom_a_devolver(conn, b['id'])   # 🙋 16/11/26 (L1): o card "A TV não chamou"
    _hoje = _hoje_brt()   # mesma soma do painel (15/10/26) — só pago confirmado
    _casa = somar_pagos(conn, b['id'], _hoje, _hoje, 'casa')
    pedidos_hoje = _casa['total']
    gorjeta_hoje = somar_pagos(conn, b['id'], _hoje, _hoje, 'gorjeta')['total']
    _kara_n = _karaoke_cantadas_n(conn, b['id'], _hoje, _hoje)   # 🎤 03/11/26 (V2a): karaokê não é momento
    conn.close()
    return jsonify({
        'fila': [{k: v for k, v in dict(r).items() if k != 'musica_frente'} for r in fila],   # 🎂 30/11: interna
        'aguardando_pix': [dict(r) for r in aguardando],
        'total_hoje': float(pedidos_hoje),
        'momentos_hoje_n': int(_casa['n']) - _kara_n,   # 17/10/26 (decisão 1): "N momentos pagos" ao vivo
        'gorjeta_hoje': float(gorjeta_hoje),
        'aguardando_ok': int(aguardando_ok_n),
        'fila_count': len(fila),
        'tv_sinal': _tv_sinal(dict(b)),   # selo "TV ligada / sem sinal há X min" ao vivo (15/10/26)
        # 🙋 16/11/26 (L1): mudou (um vencido a mais, ou o cliente viu o aviso) = o painel recarrega e mostra o card
        'garcom_devolver': len(_gdv),
        'garcom_aviso': sum(1 for g in _gdv if g['visto']),
    })


@pubshow_bp.route('/painel/canal', methods=['POST'])
@pubshow_login_required
def painel_canal():
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    canal = request.form.get('canal', 'rock')
    if canal in CANAIS:
        conn = get_pubshow_db()
        conn.execute('UPDATE pubshow_businesses SET canal_atual=? WHERE id=?', (canal, b['id']))
        conn.commit(); conn.close()
        session['pub_canal'] = canal
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/promo', methods=['POST'])
@pubshow_login_required
def painel_promo():
    """Inicia ou encerra uma Promoção Relâmpago na TV."""
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    acao = request.form.get('acao', 'iniciar')
    conn = get_pubshow_db()
    if acao == 'encerrar':
        conn.execute('UPDATE pubshow_businesses SET promo_msg=NULL, promo_expira=NULL WHERE id=?', (b['id'],))
    else:
        msg    = request.form.get('promo_msg', '').strip()[:80]
        emoji  = request.form.get('promo_emoji', '🍺').strip()[:4]
        try: minutos = int(request.form.get('promo_minutos', 10) or 10)
        except (ValueError, TypeError): minutos = 10
        minutos = max(1, min(minutos, 120))  # entre 1 e 120 min
        expira  = (datetime.now() + timedelta(minutes=minutos)).strftime('%Y-%m-%dT%H:%M:%S')
        if msg:
            conn.execute('UPDATE pubshow_businesses SET promo_msg=?, promo_expira=?, promo_emoji=? WHERE id=?',
                         (msg, expira, emoji, b['id']))
    conn.commit(); conn.close()
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/push/subscribe', methods=['POST'])
@pubshow_login_required
def painel_push_subscribe():
    """Salva subscription Web Push do dispositivo do bar."""
    import json as _json
    b = _get_business()
    sub = request.json
    if not sub or 'endpoint' not in sub:
        return jsonify({'ok': False, 'erro': 'subscription inválida'}), 400
    conn = get_pubshow_db()
    try:
        conn.execute(
            'INSERT OR REPLACE INTO pubshow_push_subscriptions (business_id, subscription) VALUES (?,?)',
            (b['id'], _json.dumps(sub))
        )
        conn.commit()
    except Exception as _e:
        log.warning('[Push] Erro ao salvar subscription: %s', _e)
    finally:
        conn.close()
    return jsonify({'ok': True})


@pubshow_bp.route('/painel/push/unsubscribe', methods=['POST'])
@pubshow_login_required
def painel_push_unsubscribe():
    """Remove subscription Web Push do dispositivo."""
    import json as _json
    b = _get_business()
    sub = request.json
    if not sub:
        return jsonify({'ok': False}), 400
    conn = get_pubshow_db()
    conn.execute(
        'DELETE FROM pubshow_push_subscriptions WHERE business_id=? AND subscription=?',
        (b['id'], _json.dumps(sub))
    )
    conn.commit(); conn.close()
    return jsonify({'ok': True})


@pubshow_bp.route('/painel/push/test', methods=['POST'])
@pubshow_login_required
def painel_push_test():
    """Envia push de teste para confirmar que está funcionando."""
    b = _get_business()
    if not b: return jsonify({'ok': False}), 401
    _enviar_push_pedido(b['id'], '🧪', 'Teste', 'Sistema PUBSHOW', 0.0)
    return jsonify({'ok': True})


# ── Cupons de desconto ────────────────────────────────────────────────────────

@pubshow_bp.route('/api/validar-cupom/<codigo>')
def api_validar_cupom(codigo):
    """Valida um cupom e retorna seus benefícios (público — sem login)."""
    # VDB-01 (16/10/26): bar novo nasce na Efí (EFI_BARES='*') = sem teste grátis e sem desconto no 1º mês: nenhum
    # cupom vale (antes o PUBSHOW30 respondia "30 dias grátis" na tela que diz "sem mensalidade do bolso")
    if _efi_cadastro_novo():
        return jsonify({'ok': False, 'erro': 'Cupom não vale neste plano.'})
    conn = get_pubshow_db()
    try:
        c = conn.execute(
            "SELECT * FROM pubshow_cupons WHERE codigo=? COLLATE NOCASE AND ativo=1",
            (codigo.strip().upper(),)
        ).fetchone()
    finally:
        conn.close()
    if not c:
        return jsonify({'ok': False, 'erro': 'Cupom inválido ou expirado.'})
    c = dict(c)
    # Verifica validade por data
    if c.get('valido_ate') and c['valido_ate'] < datetime.now().isoformat():
        return jsonify({'ok': False, 'erro': 'Este cupom expirou.'})
    # Verifica limite de usos
    if c.get('max_usos') is not None and c['usos'] >= c['max_usos']:
        return jsonify({'ok': False, 'erro': 'Cupom esgotado.'})
    # Monta mensagem
    if c['tipo'] == 'trial':
        msg = f"🎉 {c['valor']} dias grátis (em vez de 7)"
    elif c['tipo'] == 'desconto_pct':
        msg = f"💸 {c['valor']}% de desconto no primeiro mês"
    else:
        msg = f"✅ Benefício aplicado: {c['descricao'] or c['codigo']}"
    return jsonify({'ok': True, 'tipo': c['tipo'], 'valor': c['valor'],
                    'descricao': c['descricao'], 'msg': msg})


def _aplicar_cupom(codigo: str) -> dict | None:
    """Aplica um cupom — incrementa uso atomicamente. M5 fix: sem race condition."""
    if not codigo:
        return None
    conn = get_pubshow_db()
    try:
        c = conn.execute(
            "SELECT * FROM pubshow_cupons WHERE codigo=? COLLATE NOCASE AND ativo=1",
            (codigo.strip().upper(),)
        ).fetchone()
        if not c:
            return None
        c = dict(c)
        if c.get('valido_ate') and c['valido_ate'] < datetime.now().isoformat():
            return None
        # M5 fix: UPDATE atômico com verificação de max_usos — evita race condition
        # Se max_usos for NULL (ilimitado) ou usos < max_usos, incrementa e retorna 1 row
        if c.get('max_usos') is not None:
            updated = conn.execute(
                "UPDATE pubshow_cupons SET usos=usos+1 WHERE id=? AND usos < max_usos",
                (c['id'],)
            ).rowcount
        else:
            updated = conn.execute(
                "UPDATE pubshow_cupons SET usos=usos+1 WHERE id=?",
                (c['id'],)
            ).rowcount
        if not updated:
            return None  # max_usos atingido por outro request simultâneo
        conn.commit()
        return c
    except Exception as _e:
        log.warning('[Cupom] Erro ao aplicar: %s', _e)
        return None
    finally:
        conn.close()


@pubshow_bp.route('/admin/cupons')
@_admin_required
def admin_cupons():
    conn = get_pubshow_db()
    cupons = [dict(c) for c in conn.execute(
        'SELECT * FROM pubshow_cupons ORDER BY criado_em DESC'
    ).fetchall()]
    conn.close()
    return render_template('pubshow/admin_cupons.html', cupons=cupons)


@pubshow_bp.route('/admin/cupons/criar', methods=['POST'])
@_admin_required
def admin_cupons_criar():
    codigo   = request.form.get('codigo', '').strip().upper()
    descricao= request.form.get('descricao', '').strip()
    tipo     = request.form.get('tipo', 'trial')
    valor    = int(request.form.get('valor', 30))
    max_usos = request.form.get('max_usos', '').strip()
    max_usos = int(max_usos) if max_usos else None
    valido_ate = request.form.get('valido_ate', '').strip() or None
    if not codigo:
        return redirect('/pubshow/admin/cupons')
    conn = get_pubshow_db()
    try:
        conn.execute(
            'INSERT OR IGNORE INTO pubshow_cupons (codigo, descricao, tipo, valor, max_usos, valido_ate) VALUES (?,?,?,?,?,?)',
            (codigo, descricao, tipo, valor, max_usos, valido_ate)
        )
        conn.commit()
    except Exception: pass
    finally: conn.close()
    return redirect('/pubshow/admin/cupons')


@pubshow_bp.route('/admin/cupons/toggle/<int:cid>', methods=['POST'])
@_admin_required
def admin_cupons_toggle(cid):
    conn = get_pubshow_db()
    atual = conn.execute('SELECT ativo FROM pubshow_cupons WHERE id=?', (cid,)).fetchone()
    if atual:
        conn.execute('UPDATE pubshow_cupons SET ativo=? WHERE id=?', (0 if atual[0] else 1, cid))
        conn.commit()
    conn.close()
    return redirect('/pubshow/admin/cupons')


@pubshow_bp.route('/admin/cupons/excluir/<int:cid>', methods=['POST'])
@_admin_required
def admin_cupons_excluir(cid):
    conn = get_pubshow_db()
    conn.execute('DELETE FROM pubshow_cupons WHERE id=?', (cid,))
    conn.commit(); conn.close()
    return redirect('/pubshow/admin/cupons')


@pubshow_bp.route('/painel/push/vapid-key')
@pubshow_login_required
def painel_push_vapid_key():
    """Retorna a chave pública VAPID para o cliente registrar o SW."""
    pub, _ = _vapid_keys()
    return jsonify({'publicKey': pub})


@pubshow_bp.route('/painel/toggle-slides-sistema', methods=['POST'])
@pubshow_login_required
def painel_toggle_slides_sistema():
    """Bar ativa/desativa slides globais do sistema na sua TV."""
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    conn = get_pubshow_db()
    atual = conn.execute('SELECT usar_slides_sistema FROM pubshow_businesses WHERE id=?', (b['id'],)).fetchone()
    novo = 0 if (atual and atual[0]) else 1
    conn.execute('UPDATE pubshow_businesses SET usar_slides_sistema=? WHERE id=?', (novo, b['id']))
    conn.commit(); conn.close()
    _bump_tv_bar(b['id'])   # só a TV deste bar recarrega (15/10/26)
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/anuncios', methods=['POST'])
@pubshow_login_required
def painel_anuncios():
    """Salva a propaganda de texto do bar (o plano tem 1; bar com mais, do plano antigo, guarda as dele)."""
    import json as _json
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    # 15/10/26 (D4-16): salvar os textos NÃO apaga mais os slides de imagem (antes sumiam da TV)
    try:
        _atuais = _json.loads(b['anuncios_json'] or '[]')
    except Exception:
        _atuais = []
    imagens = [s for s in _atuais if isinstance(s, dict) and s.get('tipo') == 'imagem']
    # 16/10/26 (V3-04): imagem ocupa vaga — texto + imagem nunca passa do máximo de slides
    # 17/10/26 (Lote D, críticos CD3): bar que JÁ tem mais textos que isso (Garage no Pro: 3 textos + 2 imagens) guarda
    # os que já tinha: corrigir 1 letra não apaga mais os outros do banco. Só não cresce (o painel bloqueia "Adicionar").
    _textos_atuais = len([s for s in _atuais if isinstance(s, dict) and s.get('tipo') != 'imagem'])
    # 📸 10/12/26: arte nossa 'off' (fora da TV, o dono nem vê) não ocupa vaga
    vagas_texto = max(0, _plano_max_anuncios(b) - len([s for s in imagens if not s.get('off')]), _textos_atuais)
    slides = []
    for i in range(1, max(_plano_max_anuncios(b), vagas_texto) + 1):
        titulo    = request.form.get(f'slide_{i}_titulo', '').strip()[:60]
        subtitulo = request.form.get(f'slide_{i}_sub', '').strip()[:80]
        emoji     = request.form.get(f'slide_{i}_emoji', '').strip()[:4]
        cor       = request.form.get(f'slide_{i}_cor', '#ef4444').strip()[:7]
        if titulo:
            slides.append({'titulo': titulo, 'subtitulo': subtitulo, 'emoji': emoji or '📢', 'cor': cor})
    slides = slides[:vagas_texto]
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET anuncios_json=? WHERE id=?',
                 (_json.dumps(slides + imagens, ensure_ascii=False), b['id']))
    conn.commit(); conn.close()
    _bump_tv_bar(b['id'])   # só a TV deste bar recarrega e aplica os anúncios (15/10/26)
    if _xhr():   # Lote D C (16/10/26): o painel salva sozinho ("✓ salvo"), sem recarregar
        return jsonify({'ok': True, 'textos': len(slides)})
    return redirect('/pubshow/painel')


def _xhr():
    """Lote D C (16/10/26): pedido do "salva sozinho" do painel (fetch com X-Requested-With)."""
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'


_SLIDE_MAX_BYTES = 8 * 1024 * 1024
# 15/10/26 (V-S2-01): teto em PIXELS, lido do cabeçalho antes de decodificar. Um PNG de 500 KB
# pode abrir como 144 Mpx (~1,2 GB de RAM no worker = o 4kitem inteiro). Medido no Pillow 12:
# PNG/WEBP gastam ~10-16 bytes por pixel no thumbnail; JPEG com draft() ~2; GIF animado ~1,2 por
# pixel × quadro. Foto real de até 8 MB cabe (JPEG de celular 48-50 Mpx passa).
_SLIDE_MAX_LADO = 10000
_SLIDE_MAX_PX_JPEG = 50_000_000
_SLIDE_MAX_PX = 16_000_000                 # PNG, WEBP e GIF parado
_SLIDE_GIF_MAX_LADO, _SLIDE_GIF_MAX_QUADROS, _SLIDE_GIF_MAX_PX_TOTAL = 1920, 300, 150_000_000
_SLIDE_VOLTAR = '/pubshow/painel?aba=ajustes'
# 413 com página simples e link de volta (V-S2-05). O painel já barra no celular antes de enviar.
_SLIDE_GRANDE_HTML = ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
                      '<meta name="viewport" content="width=device-width,initial-scale=1"><title>Imagem grande</title></head>'
                      '<body style="font-family:sans-serif;background:#0d0d14;color:#e5e7eb;padding:32px;text-align:center">'
                      '<p style="font-size:17px">Imagem grande demais (máximo 8 MB).</p>'
                      f'<p><a href="{_SLIDE_VOLTAR}&erro=imagem_grande" style="color:#4ade80;font-weight:700">'
                      'Voltar pro painel e escolher outra</a></p></body></html>')


def _slide_grande_resp():
    return (_SLIDE_GRANDE_HTML, 413, {'Content-Type': 'text/html; charset=utf-8'})


def _slide_dimensao_ok(img, fmt, animado):
    """Confere o tamanho em pixels SEM decodificar (img.size e n_frames vêm do cabeçalho)."""
    w, h = img.size
    if w < 1 or h < 1 or max(w, h) > _SLIDE_MAX_LADO:
        return False
    if animado:
        if max(w, h) > _SLIDE_GIF_MAX_LADO:
            return False
        n = getattr(img, 'n_frames', 1)
        return n <= _SLIDE_GIF_MAX_QUADROS and n * w * h <= _SLIDE_GIF_MAX_PX_TOTAL
    return w * h <= (_SLIDE_MAX_PX_JPEG if fmt == 'jpg' else _SLIDE_MAX_PX)


@pubshow_bp.route('/painel/upload-slide', methods=['POST'])
@pubshow_login_required
def painel_upload_slide():
    """Upload de imagem como slide de propaganda."""
    import json as _json
    # 15/10/26: limite de 8 MB NESTA rota (não global — o resto do 4kitem tem outros uploads);
    # antes qualquer conta nova mandava arquivo de qualquer tamanho e enchia o volume.
    if (request.content_length or 0) > _SLIDE_MAX_BYTES:
        return _slide_grande_resp()
    b = dict(_get_business())  # dict() para .get() funcionar em _plano_max_anuncios
    max_slides = _plano_max_anuncios(b)
    try:
        anuncios = _json.loads(b['anuncios_json'] or '[]')
    except Exception:
        anuncios = []
    # Remove slides de imagem existentes para contar total
    imgs_existentes = [s for s in anuncios if s.get('tipo') == 'imagem' and not s.get('off')]   # 📸 'off' não conta
    texto_existentes = [s for s in anuncios if s.get('tipo') != 'imagem']
    total = len(texto_existentes) + len(imgs_existentes)
    if total >= max_slides:
        return redirect(_SLIDE_VOLTAR + '&erro=limite_slides')
    f = request.files.get('imagem')
    if not f or not f.filename:
        return redirect('/pubshow/painel')
    ext = f.filename.rsplit('.', 1)[-1].lower()
    if ext not in ('png', 'jpg', 'jpeg', 'gif', 'webp'):
        return redirect(_SLIDE_VOLTAR + '&erro=formato_invalido')
    dados = f.stream.read(_SLIDE_MAX_BYTES + 1)
    if len(dados) > _SLIDE_MAX_BYTES:
        # sem Content-Length (raro): o formulário já foi lido inteiro, então dá pra voltar pro painel
        return redirect(_SLIDE_VOLTAR + '&erro=imagem_grande')
    # Regrava com o Pillow: só imagem de verdade entra (arquivo disfarçado de .png é recusado),
    # sem metadados, no máx. 1920 px (TV). Nome aleatório (uuid4), nunca o do usuário.
    try:
        from PIL import Image
        try:
            img = Image.open(io.BytesIO(dados))
        except Image.DecompressionBombError:
            return redirect(_SLIDE_VOLTAR + '&erro=imagem_grande')
        # MPO = JPEG de alguns celulares (foto com "profundidade"); o Pillow chama de MPO
        fmt = {'JPEG': 'jpg', 'MPO': 'jpg', 'PNG': 'png', 'GIF': 'gif', 'WEBP': 'webp'}.get(img.format or '')
        if not fmt:
            return redirect(_SLIDE_VOLTAR + '&erro=formato_invalido')
        animado = fmt == 'gif' and getattr(img, 'is_animated', False)
        # ANTES de verify/thumbnail/save (que decodificam): teto de pixels e de quadros
        if not _slide_dimensao_ok(img, fmt, animado):
            log.warning('[PUBSHOW] slide recusado por tamanho em pixels (bar %s): %sx%s',
                        b.get('id'), *img.size)
            return redirect(_SLIDE_VOLTAR + '&erro=imagem_grande')
        img.verify()
        img = Image.open(io.BytesIO(dados))
        if not animado:
            if fmt == 'jpg':
                img.draft(None, (1920, 1920))   # o libjpeg já decodifica reduzido (RAM ~4x menor)
            img.thumbnail((1920, 1920))
            if fmt == 'jpg' and img.mode not in ('RGB', 'L'):
                img = img.convert('RGB')
        code = b['code']
        pasta = os.path.join(_SLIDES_DIR, code)
        os.makedirs(pasta, exist_ok=True)
        fname = f'{uuid.uuid4().hex}.{fmt}'
        if animado:
            img.save(os.path.join(pasta, fname), format='GIF', save_all=True)
        else:
            img.save(os.path.join(pasta, fname), format={'jpg': 'JPEG'}.get(fmt, fmt.upper()))
    except Exception as ex:
        log.warning('[PUBSHOW] upload de slide recusado (bar %s): %s', b.get('id'), ex)
        return redirect(_SLIDE_VOLTAR + '&erro=formato_invalido')
    url = f'/pubshow/slide/{code}/{fname}'
    anuncios.append({'tipo': 'imagem', 'url': url, 'titulo': ''})
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET anuncios_json=? WHERE id=?',
                 (_json.dumps(anuncios, ensure_ascii=False), b['id']))
    conn.commit(); conn.close()
    _bump_tv_bar(b['id'])   # só a TV deste bar recarrega e aplica o slide novo (15/10/26)
    return redirect('/pubshow/painel')


@pubshow_bp.route('/slide/<code>/<filename>')
def slide_serve(code, filename):
    """Serve imagens de slide do bar."""
    # Segurança (11/09/26): 'code' e 'filename' vêm da URL. Sem esta trava, '..' sobe
    # até o DATA_DIR e serve qualquer .db do monólito — sem login.
    if not re.fullmatch(r'[A-Za-z0-9]{4,16}', code or '') \
       or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', filename or '') or '..' in filename:
        return ('', 404)
    pasta = os.path.join(_SLIDES_DIR, code)
    return send_from_directory(pasta, filename)


# ── Cron externo — ping por UptimeRobot/Railway Cron ────────────────────────

@pubshow_bp.route('/_cron/emails')
def cron_emails():
    """Endpoint para disparar o processamento de emails via cron externo.
    Requer header X-Cron-Key com PUBSHOW_CRON_KEY do environment.
    Se a variável não estiver configurada, qualquer chamada funciona (desenvolvimento)."""
    from flask import Response as _Response
    cron_key = os.environ.get('PUBSHOW_CRON_KEY', '')
    req_key  = request.headers.get('X-Cron-Key', request.args.get('key', ''))
    if cron_key and req_key != cron_key:
        return _Response('Unauthorized', status=401)
    # M8 fix: não reseta _email_last_check — respeita o rate-limit de 10min
    # mesmo quando chamado pelo cron externo, evitando emails duplicados
    global _email_last_check
    try:
        _processar_fila_emails()
        return jsonify({'ok': True, 'ts': datetime.now().isoformat()})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@pubshow_bp.route('/_cron/sync-assinaturas')
def cron_sync_assinaturas():
    """Sync proativo de assinaturas com Asaas.
    Verifica o status real de cada assinatura e corrige discrepâncias.
    Deve ser chamado 1x/dia (Railway Cron, UptimeRobot, etc)."""
    cron_key = os.environ.get('PUBSHOW_CRON_KEY', '')
    req_key  = request.headers.get('X-Cron-Key', request.args.get('key', ''))
    if cron_key and req_key != cron_key:
        return jsonify({'error': 'unauthorized'}), 401

    if not os.environ.get('ASAAS_API_KEY'):
        return jsonify({'ok': False, 'msg': 'ASAAS_API_KEY não configurada'}), 200

    resultado = {'verificados': 0, 'ativados': 0, 'suspensos': 0, 'erros': 0}

    try:
        conn = get_pubshow_db()
        assinaturas = conn.execute(
            '''SELECT a.*, b.nome, b.email, b.telefone, b.plano_ativo
               FROM pubshow_assinaturas a
               JOIN pubshow_businesses b ON b.id = a.business_id
               WHERE a.asaas_subscription_id IS NOT NULL
                 AND a.status NOT IN ("cancelado")
               LIMIT 100'''
        ).fetchall()
        conn.close()
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

    for ass in assinaturas:
        resultado['verificados'] += 1
        try:
            sub_data = _asaas_req('GET', f'/subscriptions/{ass["asaas_subscription_id"]}')
            asaas_status = sub_data.get('status', '')
            next_due     = sub_data.get('nextDueDate', '')

            conn = get_pubshow_db()
            conn.execute(
                'UPDATE pubshow_assinaturas SET asaas_sub_status=?, proximo_vencimento=?, ultima_sync=? WHERE id=?',
                (asaas_status, next_due, datetime.now().isoformat(), ass['id'])
            )
            conn.commit()
            conn.close()

            if asaas_status == 'ACTIVE' and not ass['plano_ativo']:
                # Asaas diz ativo mas nós temos desativado — reativa
                _assinatura_ativar(ass['business_id'], ass['plano'], ass['asaas_subscription_id'], next_due)
                resultado['ativados'] += 1
                log.info('[PUBSHOW sync] Reativado business_id=%s (Asaas ACTIVE, local inativo)', ass['business_id'])

            elif asaas_status in ('CANCELLED', 'INACTIVE') and ass['plano_ativo']:
                # Asaas diz cancelado mas nós temos ativo — desativa
                _assinatura_cancelar(ass['business_id'])
                resultado['suspensos'] += 1
                log.info('[PUBSHOW sync] Suspenso business_id=%s (Asaas %s, local ativo)', ass['business_id'], asaas_status)

            elif asaas_status == 'OVERDUE':
                # Verifica carência
                conn2 = get_pubshow_db()
                ass2 = conn2.execute('SELECT * FROM pubshow_assinaturas WHERE id=?', (ass['id'],)).fetchone()
                conn2.close()
                ass2 = dict(ass2) if ass2 else None   # sqlite3.Row não tem .get() (15/10/26)
                if ass2 and not ass2.get('inadimplente_desde'):
                    _assinatura_inadimplente(ass['business_id'], ass['id'])
                    _notify_assinatura(ass['business_id'], 'inadimplente')
                elif ass2 and ass2.get('inadimplente_desde'):
                    _assinatura_inadimplente(ass['business_id'], ass['id'])

        except Exception as e:
            log.error('[PUBSHOW sync] Erro business_id=%s: %s', ass['business_id'], e)
            resultado['erros'] += 1

    log.info('[PUBSHOW sync] Resultado: %s', resultado)
    return jsonify({'ok': True, **resultado, 'ts': datetime.now().isoformat()})


# ── Service Worker do Painel (Push Notifications) ────────────────────────────

@pubshow_bp.route('/painel/manifest.json')
def painel_manifest():  # público — browser busca sem session
    """Web App Manifest para o painel do bar — PWA instalável."""
    import json as _json2
    from flask import Response as _Resp2
    b = _get_business()
    nome = dict(b)['nome'] if b else 'PUBSHOW'
    manifest = {
        'name': f'PUBSHOW — {nome}',
        'short_name': 'PUBSHOW',
        'description': 'Painel de gestão do Jukebox',
        'start_url': '/pubshow/painel',
        'display': 'standalone',
        'background_color': '#08080f',
        'theme_color': '#ef4444',
        'orientation': 'portrait',
        'icons': [
            {'src': '/static/pubshow/icon-192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any maskable'},
            {'src': '/static/pubshow/icon-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any maskable'},
        ]
    }
    return _Resp2(_json2.dumps(manifest), mimetype='application/manifest+json')


@pubshow_bp.route('/sw-painel.js')
def painel_sw():
    """Serve o Service Worker do painel com escopo /pubshow/ permitido.
    Precisa estar em /pubshow/sw-painel.js (não em /static/) para que o
    browser aceite o escopo /pubshow/ via header Service-Worker-Allowed.
    """
    import os as _os
    sw_path = _os.path.join(_os.path.dirname(__file__), 'static', 'pubshow', 'sw-painel.js')
    try:
        with open(sw_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except FileNotFoundError:
        content = '// sw-painel.js not found'
    from flask import Response as _Resp
    resp = _Resp(content, mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/pubshow/'
    resp.headers['Cache-Control'] = 'no-store'
    return resp


# ── PWA — Manifest dinâmico + Ícone ──────────────────────────────────────────

@pubshow_bp.route('/manifest/<token>.json')
def jukebox_manifest(token):
    """Web App Manifest dinâmico — nome do bar, start_url com o token correto."""
    import json as _json2
    from flask import Response as _Response
    conn = get_pubshow_db()
    b = conn.execute(
        'SELECT nome FROM pubshow_businesses WHERE jukebox_token=? OR code=? LIMIT 1',
        (token, token)
    ).fetchone()
    conn.close()
    nome = (b['nome'] if b else 'Jukebox') or 'Jukebox'
    manifest = {
        'name':             f'Jukebox — {nome}',
        'short_name':       'Jukebox',
        'description':      f'Peça músicas no {nome} direto pelo seu celular',
        'start_url':        f'/pubshow/jukebox/{token}',
        'scope':            f'/pubshow/jukebox/{token}',
        'display':          'standalone',
        'background_color': '#08080f',
        'theme_color':      '#08080f',
        'orientation':      'portrait',
        'lang':             'pt-BR',
        'icons': [
            {'src': f'/pubshow/pwa-icon/{token}/192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any maskable'},
            {'src': f'/pubshow/pwa-icon/{token}/512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any maskable'},
        ],
        'screenshots': [],
    }
    return _Response(
        _json2.dumps(manifest, ensure_ascii=False),
        mimetype='application/manifest+json',
        headers={'Cache-Control': 'public, max-age=3600'}
    )


@pubshow_bp.route('/pwa-icon/<token>/<int:size>.png')
def pwa_icon(token, size):
    """Gera ícone PNG para o PWA do Jukebox — fundo escuro + nota musical verde."""
    from flask import Response as _Response
    if size not in (192, 512):
        size = 192
    try:
        from PIL import Image, ImageDraw, ImageFont
        import io as _io2

        img  = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # ── Fundo com cantos arredondados ─────────────────────────────────────
        r = size // 6
        draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=(8, 8, 15))

        # ── Círculo de brilho (glow) ──────────────────────────────────────────
        glow_r = size // 3
        cx = cy = size // 2
        for spread in range(glow_r, 0, -4):
            alpha = int(40 * spread / glow_r)
            draw.ellipse([cx - spread, cy - spread, cx + spread, cy + spread],
                         fill=(74, 222, 128, alpha))

        # ── Nota musical desenhada com formas básicas ─────────────────────────
        # Cabeça da nota (elipse inclinada)
        u = size // 20
        # Nota simples: haste vertical + cabeça oval
        stem_x = cx + u * 3
        stem_y_top = cy - u * 5
        stem_y_bot = cy + u * 3
        head_cx  = cx
        head_cy  = cy + u * 3
        head_rx  = u * 4
        head_ry  = u * 2

        # Haste
        draw.rectangle([stem_x - u, stem_y_top, stem_x + u, stem_y_bot],
                       fill=(74, 222, 128))
        # Cabeça oval
        draw.ellipse([head_cx - head_rx, head_cy - head_ry,
                      head_cx + head_rx, head_cy + head_ry],
                     fill=(74, 222, 128))
        # Bandeirinha
        bx, by = stem_x + u, stem_y_top
        draw.line([(bx, by), (bx + u*3, by + u*2), (bx, by + u*4)],
                  fill=(74, 222, 128), width=max(2, u))

        buf = _io2.BytesIO()
        img.save(buf, format='PNG', optimize=True)
        buf.seek(0)
        return _Response(buf.read(), mimetype='image/png',
                         headers={'Cache-Control': 'public, max-age=86400'})

    except Exception as ex:
        log.warning('[PWA] icon gen error: %s', ex)
        # Fallback: PNG 1×1 transparente
        import base64 as _b64
        px = _b64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVQI12NgAAIABQ'
            'AABjkB6QAAAABJRU5ErkJggg=='
        )
        return _Response(px, mimetype='image/png')


@pubshow_bp.route('/painel/delete-slide', methods=['POST'])
@pubshow_login_required
def painel_delete_slide():
    """Remove um slide de imagem."""
    import json as _json
    b = _get_business()
    url_del = request.form.get('url', '')
    try:
        anuncios = _json.loads(b['anuncios_json'] or '[]')
    except Exception:
        anuncios = []
    anuncios = [s for s in anuncios if s.get('url') != url_del]
    # Apaga o arquivo físico
    if url_del.startswith('/pubshow/slide/'):
        partes = url_del.split('/')
        # só apaga dentro da pasta do PRÓPRIO bar e só nome de arquivo simples (sem '..')
        if len(partes) >= 5 and partes[3] == b['code'] \
           and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', partes[4]) and '..' not in partes[4]:
            try:
                os.remove(os.path.join(_SLIDES_DIR, partes[3], partes[4]))
            except Exception:
                pass
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET anuncios_json=? WHERE id=?',
                 (_json.dumps(anuncios, ensure_ascii=False), b['id']))
    conn.commit(); conn.close()
    if _nivel_do_bar(b) == 'vip':
        _bump_tv_bar(b['id'])   # 📸 10/12/26: no Premium a imagem é foto da TV; a TV deste bar recarrega no fim da música
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/temas', methods=['POST'])
@pubshow_login_required
def painel_temas():
    """Salva quais temas o bar quer habilitar na TV."""
    import json as _json
    b = _get_business()
    selecionados = request.form.getlist('temas')
    # Filtra só keys válidas
    validos = [k for k in selecionados if k in CANAIS]
    # Se marcou tudo ou nada → NULL (= todos habilitados)
    if not validos or len(validos) == len(CANAIS):
        valor = None
    else:
        valor = _json.dumps(validos)
    conn = get_pubshow_db()
    # 15/10/26 (B10): UMA lista "Estilos do bar" — os mesmos estilos valem pra TV e pra busca do
    # jukebox (antes eram 2 listas de 23 gêneros, uma em cada canto do painel)
    conn.execute('UPDATE pubshow_businesses SET temas_habilitados=?, generos_jukebox=? WHERE id=?',
                 (valor, valor, b['id']))
    conn.commit(); conn.close()
    return redirect('/pubshow/painel?aba=ajustes')


def _acesos_do_bar(b):
    """Os botões grandes acesos, lidos do que está salvo (mesma regra do painel.html): Variado com temas = cada botão
    cujos temas estão todos lá; senão o botão do canal no ar (ou da família dele: Punk → Rock, Skate → Esporte)."""
    ck = (b.get('canal_atual') if hasattr(b, 'get') else b['canal_atual']) or 'rock'
    ck = ck if ck in CANAIS else 'rock'          # VDC-06: vazio ou inexistente = Rock, o fallback da TV
    tm = set(_temas_do_bar(b) or [])
    if ck == 'variado' and tm:
        ac = [k for k, e in ESTILOS_BAR.items() if e['temas'] and set(e['temas']) <= tm]
        if ac:
            return ac
    # 14/12/26 (fatia 2): o pacote nunca acende pelo canal (canal 'variado' sem temas = 🎶 Variado legado)
    return [k for k, e in ESTILOS_BAR.items() if not e.get('pacote') and (ck == e['canal'] or (e['temas'] and ck in e['temas']))][:1]


def _no_ar_txt(b):
    """'⚽ Esporte + 🎸 Rock' / '🎶 Variado' / '🛹 Skate Clips' (canal antigo que não é botão): a linha 📺 No ar."""
    ck = (b.get('canal_atual') if hasattr(b, 'get') else b['canal_atual']) or 'rock'
    ck = ck if ck in CANAIS else 'rock'
    ac = _acesos_do_bar(b)
    if ck not in {e['canal'] for e in ESTILOS_BAR.values()}:
        return f"{CANAIS[ck]['emoji']} {CANAIS[ck]['nome']}"
    return ' + '.join(f"{ESTILOS_BAR[k]['emoji']} {ESTILOS_BAR[k]['nome']}" for k in ac) or '🎶 Variado'


def _yt_txt(b):
    """O "Pedir do YouTube": ligado, o cliente busca só nos estilos acesos (antes dizia "qualquer música" sempre)."""
    ests = pubshow_estilo.estilos_do_bar(b)
    if ests:
        # 14/12/26 (fatia 2): os NOMES DOS BOTÕES acesos (com um pacote, os gêneros seriam "Rock, Sertanejo, Pagode, Pop, …").
        # O pacote fala "música de fora"/"música do Brasil": a frase vira "qualquer música de fora", não "música de música de fora"
        bt = _botoes_do_estilo(b)
        nomes = bt[0] if bt else pubshow_estilo.nomes_txt(ests)
        de = 'qualquer ' if nomes.startswith('música ') else 'qualquer música de '
        return f'Ligado: o cliente acha {de}{nomes}. Desligado: só a lista do bar.'
    return 'Ligado: o cliente acha qualquer música. Desligado: só a lista do bar.'   # 26/10/26: "Pedir qualquer música"


@pubshow_bp.route('/painel/estilo', methods=['POST'])
@pubshow_login_required
def painel_estilo():
    """Lote D C (16/10/26): 1 toque no Estilo do bar = canal da TV + o que o cliente acha na busca (ESTILOS_BAR).
    Canal de "mais estilos" = só a TV troca e a busca fica inteira. Salva sozinho (fetch) ou volta pra aba."""
    import json as _json
    b = _get_business()
    if not b:
        return (jsonify({'ok': False, 'erro': 'não autorizado'}), 401) if _xhr() else redirect('/pubshow/entrar')
    k = (request.form.get('estilo') or '').strip()
    acesos = None
    if 'estilos' in request.form:
        # 20/10/26 (pedido do Garage: "clicar em 3 estilos e vai tocar só aquilo"): os botões grandes acendem
        # vários. 1 aceso = igual antes; 2 ou mais = Variado SÓ com eles (TV, lista do bar e YouTube); Variado = tudo.
        acesos = [x for x in dict.fromkeys(s.strip() for s in request.form.get('estilos', '').split(','))
                  if x in ESTILOS_BAR]
        if not acesos:
            # 29/10/26 (consertador, crítico leigo 1): tocar no ÚNICO aceso não apaga tudo e não vira Variado sem
            # aviso. O painel nem manda (mostra a dica); o servidor também não muda nada. Variado só pelo botão dele
            return (jsonify({'ok': False, 'erro': 'nenhum estilo', 'nada_mudou': True}), 400) if _xhr() \
                else redirect('/pubshow/painel?aba=musica')
        if 'variado' in acesos:
            acesos = ['variado']
        k = acesos[0]
    if acesos and len(acesos) > 1:
        canal, k = 'variado', 'variado'
        temas = list(dict.fromkeys(t for x in acesos for t in (ESTILOS_BAR[x]['temas'] or [])))
    elif k in ESTILOS_BAR:
        canal, temas = ESTILOS_BAR[k]['canal'], ESTILOS_BAR[k]['temas']
    elif k in _plano_canais_permitidos(dict(b)):
        canal, temas = k, None
    else:
        return (jsonify({'ok': False, 'erro': 'estilo inválido'}), 400) if _xhr() else redirect('/pubshow/painel?aba=musica')
    valor = _json.dumps(temas) if temas else None
    # 20/10/26: Esporte/Comédia acesos mexem só na TV (temas_habilitados); o celular e o YouTube ficam com a música
    musica = _so_musica(temas)
    valor_cel = _json.dumps(musica) if musica else None
    conn = get_pubshow_db()
    pubshow_estilo.garantir_coluna(conn)   # 17/10/26: o toque também vale pra busca do YouTube ("aqui só toca rock")
    _antes = conn.execute('SELECT canal_atual, temas_habilitados FROM pubshow_businesses WHERE id=?', (b['id'],)).fetchone()
    # 29/10/26 (consertador): estilo_v2 = 1 = o salvo é do estilos 2 (Rock = só rock); sem ela a TV lê como antes (_legado)
    conn.execute('UPDATE pubshow_businesses SET canal_atual=?, temas_habilitados=?, generos_jukebox=?, estilo_yt=?, '
                 'estilo_v2=1 WHERE id=?',
                 (canal, valor, valor_cel, 1 if musica else 0, b['id']))
    conn.commit(); conn.close()
    # o canal não mudou (Variado → Variado) mas a mistura sim: a TV só troca quando o canal muda, então recarrega
    # (com pedido tocando, ela espera a música acabar — TVP-1)
    if _antes and (_antes['canal_atual'] or '') == canal == 'variado' and (_antes['temas_habilitados'] or None) != valor:
        _bump_tv_bar(b['id'])
    # 20/10/26: entrou ou saiu do modo fundo (Esporte + música): a TV troca o layout, então recarrega (espera o pedido)
    elif _antes and _fundo_ativo(_antes) != _fundo_ativo({'canal_atual': canal, 'temas_habilitados': valor}):
        _bump_tv_bar(b['id'])
    session['pub_canal'] = canal   # a TV aberta troca sozinha pelo /api/status (canal_atual)
    if _xhr():
        resp = {'ok': True, 'estilo': k, 'canal': canal}
        if acesos is not None:
            resp['acesos'] = acesos
        # 20/10/26: as 2 linhas que mudam junto (📺 No ar: … e o "Pedir do YouTube")
        _nb = {'canal_atual': canal, 'temas_habilitados': valor, 'generos_jukebox': valor_cel, 'estilo_yt': 1 if musica else 0,
               'estilo_v2': 1}
        resp.update(no_ar=_no_ar_txt(_nb), yt_txt=_yt_txt(_nb))
        return jsonify(resp)
    return redirect('/pubshow/painel?aba=musica')


@pubshow_bp.route('/painel/happy-hour', methods=['POST'])
@pubshow_login_required
def painel_happy_hour():
    """Salva configuração de Happy Hour do bar."""
    import json as _json
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    ativo = request.form.get('hh_ativo') == '1'
    # VDC-03 (16/10/26): desligar NÃO apaga mais horário/desconto/dias (1 toque sem querer sumia com tudo e o card
    # saía do painel). Guarda a configuração com 'ativo': False; o card continua e dá pra religar.
    try:
        salvo = _json.loads(b['happy_hour_json'] or 'null')
    except Exception:
        salvo = None
    salvo = salvo if isinstance(salvo, dict) else {}
    if not ativo and not salvo and 'hh_ini' not in request.form:
        conn = get_pubshow_db()
        conn.execute('UPDATE pubshow_businesses SET happy_hour_json=NULL WHERE id=?', (b['id'],))
        conn.commit(); conn.close()
        if _xhr():   # Lote D C (16/10/26): salva sozinho
            return jsonify({'ok': True, 'ativo': False})
        return redirect('/pubshow/painel?aba=config')
    ini      = request.form.get('hh_ini', salvo.get('ini', '18:00')).strip()
    fim      = request.form.get('hh_fim', salvo.get('fim', '20:00')).strip()
    try:
        desconto = max(1, min(80, int(request.form.get('hh_desconto', salvo.get('desconto', 20)) or '20')))
    except Exception:
        desconto = 20
    if 'hh_dias' in request.form or 'hh_ini' in request.form:   # veio do formulário: vale o que está marcado
        dias = [int(d) for d in request.form.getlist('hh_dias') if d.isdigit() and 0 <= int(d) <= 6]
    else:
        dias = [int(d) for d in (salvo.get('dias') or []) if str(d).isdigit() and 0 <= int(d) <= 6]
    if not dias:
        dias = [0, 1, 2, 3, 4, 5, 6]
    hh = {'ini': ini, 'fim': fim, 'desconto': desconto, 'dias': dias}
    if not ativo:
        hh['ativo'] = False
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET happy_hour_json=? WHERE id=?',
                 (_json.dumps(hh), b['id']))
    conn.commit(); conn.close()
    if _xhr():   # Lote D C (16/10/26): salva sozinho
        return jsonify({'ok': True, 'ativo': ativo})
    return redirect('/pubshow/painel?aba=config')


@pubshow_bp.route('/painel/notif', methods=['POST'])
@pubshow_login_required
def painel_notif():
    """Ativa/desativa notificações WhatsApp ao bar."""
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    ativo = 1 if request.form.get('whatsapp_notif') else 0
    # VDC-03 (16/10/26): 2 = "desligado pelo dono" — a chave continua no painel pra religar (0 = nunca usou: não
    # aparece). Só o 1 manda aviso (_pubshow_notify_bar).
    _grava = ativo if ativo else (2 if b['whatsapp_notif'] else 0)
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET whatsapp_notif=? WHERE id=?', (_grava, b['id']))
    conn.commit(); conn.close()
    if _xhr():   # Lote D C (16/10/26): salva sozinho
        return jsonify({'ok': True, 'ativo': bool(ativo)})
    return redirect('/pubshow/painel?aba=config')


@pubshow_bp.route('/painel/pix', methods=['POST'])
@pubshow_login_required
def painel_pix():
    b = _get_business()
    pix_key  = request.form.get('pix_key', '').strip()
    # a chave pra receber o repasse (aba 💰 Dinheiro, 20/10/26) vem sem o tipo: o banco reconhece sozinho; mantém o salvo
    pix_tipo = request.form.get('pix_tipo') or (b['pix_tipo'] if b and b['pix_tipo'] else 'telefone')
    pix_nome = request.form.get('pix_nome', '').strip()
    conn = get_pubshow_db()
    conn.execute(
        'UPDATE pubshow_businesses SET pix_key=?, pix_tipo=?, pix_nome_recebedor=? WHERE id=?',
        (pix_key, pix_tipo, pix_nome, b['id'])
    )
    conn.commit(); conn.close()
    # 20/10/26: a chave pra RECEBER o repasse é salva na aba 💰 Dinheiro e volta pra ela
    if request.form.get('volta') == 'dinheiro':
        return redirect('/pubshow/painel?aba=dinheiro#sec-repasse')
    return redirect('/pubshow/painel?aba=config')


@pubshow_bp.route('/painel/qrcode')
@pubshow_login_required
def painel_qrcode():
    """Página de impressão de QR Codes para as mesas."""
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')

    token = b['jukebox_token'] or b['code']
    jukebox_url = f"https://www.4kitem.com.br/pubshow/jukebox/{token}"

    # Passo 2 do tutorial (15/10/26): abriu a página de imprimir o QR = marcado (1x só)
    if not b['qr_aberto_em']:
        try:
            _c = get_pubshow_db()
            _c.execute('UPDATE pubshow_businesses SET qr_aberto_em=? WHERE id=? AND qr_aberto_em IS NULL',
                       (datetime.utcnow().strftime(_FMT_UTC), b['id']))
            _c.commit(); _c.close()
        except Exception as ex:
            log.warning('[PUBSHOW] qr_aberto_em não gravou: %s', ex)

    # Gera QR como PNG base64
    try:
        import qrcode
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=10,
            border=2,
        )
        qr.add_data(jukebox_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color='black', back_color='white')
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        qr_b64 = base64.b64encode(buf.getvalue()).decode()
    except Exception as ex:
        log.error('QR error: %s', ex)
        qr_b64 = None

    # dict(b): sqlite3.Row não tem .get() → _plano_permite estourava 500 no QR (bug 11/09/26)
    # 16/10/26 (integração): o cartão impresso diz o MESMO preço do celular e da TV (_qr_preco_tv:
    # item + taxa de serviço, centavos com vírgula). Antes: "R$ 7" no papel e "R$ 8 no PIX" no celular.
    _qp = _qr_preco_tv(dict(b))
    furar_txt = _qp.split(' · ', 1)[1] if ' · ' in _qp else ''
    return render_template('pubshow/qrcode.html', precos=_precos_do_bar(dict(b))[0],
                           furar_txt=furar_txt, youtube_ok=_youtube_liberado(dict(b)),
                           b=dict(b),
                           jukebox_url=jukebox_url,
                           qr_b64=qr_b64)


# 💸 25/10/26 (pacote do dinheiro, decisão do Diogo): pedido PAGO que sai da fila sem tocar (🗑️ lixeira, 🚫 "nunca
# mais", 🗑️ "Limpar fila" do admin, ⏭️ Pular com ele tocando) vira 'recusado': sai do caixa (STATUS_PAGOS) e do repasse
# do bar e entra no "↩️ PIX a devolver" do admin. NENHUM estorno é chamado aqui: o Diogo devolve na mão. Vale pro PIX
# que está na conta do PubShow: Asaas ou ponte Efí (a mesma prova dos Repasses, _TEM_ASAAS/_TEM_EFI). O SPLIT Efí (a
# parte do bar já caiu na conta dele; o pedido não tem asaas_payment_id nem efi_txid) e o PIX na chave do bar ficam
# 'dispensado', como antes (o log registra). O grátis segue 'dispensado'.
# 27/10/26 (conferente do dinheiro, risco 1): o pedido que já entrou num repasse (o bar já recebeu) NÃO volta como
# "PIX a devolver" (o Diogo pagaria 2 vezes): fica 'dispensado', como antes.
# 27/10/26 (revisão da fila, A + verificador): fica de fora SÓ o que a conferência já marcou como NÃO pago ou JÁ
# devolvido (REFUNDED, PENDING, OVERDUE, EFI:DEVOLVIDO, NAO_ACHADO, ID_INVALIDO…): vira 'dispensado', como antes do
# pacote, e o celular não promete o PIX. O pago ainda SEM conferir (vazio, ADMIN do "PIX caiu", HISTORICO, ERRO…) entra
# no "PIX a devolver": é o mesmo filtro do caixa (somar_pagos). Se ficasse 'dispensado', a conferência dos Repasses o
# confirmaria depois e o dinheiro iria pro bar, de música que não tocou.
_SQL_PIX_PROVA = ("(pix_conferido IS NULL OR pix_conferido IN ('HISTORICO','ADMIN','RECEIVED','CONFIRMED','EFI:CONCLUIDA') "
                  "OR pix_conferido LIKE 'ERRO%')")
_SQL_PIX_VOLTA = ("(TRIM(COALESCE(pago_em,''))<>'' AND (TRIM(COALESCE(asaas_payment_id,''))<>'' "
                  "OR TRIM(COALESCE(efi_txid,''))<>'') AND repasse_manual_id IS NULL AND " + _SQL_PIX_PROVA + ")")


def _tirar_da_fila(conn, bid, pid=None, de='pendente', resto='dispensado', motivo=''):
    """Tira da fila (de='pendente') ou corta na TV (de='exibido') sem tocar até o fim. Só SQL, na transação de quem
    chama (sem commit). pid=None = todos os pedidos do bar nesse status (Limpar fila). O pago com PIX na conta do
    PubShow vira 'recusado'; o resto (grátis, split, chave do bar) vira `resto` (None = fica como está: ⏭️ Pular).
    Devolve os ids que viraram 'recusado'."""
    filtro, params = 'business_id=? AND status=?', [bid, de]
    if pid is not None:
        filtro += ' AND id=?'
        params.append(int(pid))
    else:   # 🙋 16/11/26 (L1): o Ei, garçom! não é fila: o "Limpar fila" não leva (ele vence sozinho em 4 min)
        filtro += " AND tipo<>'garcom'"
    _kvolta = []
    if _K.pix_bares():
        # 🎤 03/11/26 (V2a): a linha paga do karaokê, nos 2 trilhos (no split o _SQL_PIX_VOLTA não a vê): recusado com o
        # código, valor=0 e a devolução esperando uma pessoa. Já em repasse: fica como está (o bar já recebeu)
        _kcod = _K.PULADO_TIRADO if de == 'pendente' else _K.PULADO_PULAR
        _kvolta = [r[0] for r in conn.execute(f'SELECT id FROM pubshow_pedidos WHERE {filtro} AND karaoke_pago=1', params).fetchall()
                   if _karaoke_devolver(conn, bid, r[0], _kcod, de=(de,))]
    cand = [r[0] for r in conn.execute(f'SELECT id FROM pubshow_pedidos WHERE {filtro} AND {_SQL_PIX_VOLTA}', params)]
    volta = [i for i in cand if conn.execute(
        f"UPDATE pubshow_pedidos SET status='recusado' WHERE id=? AND status=? AND {_SQL_PIX_VOLTA}", (i, de)).rowcount]
    if volta:
        log.warning('[PUBSHOW] bar %s: pago %s saiu sem tocar (%s) → recusado, vai pro "PIX a devolver" do admin '
                    '(sem estorno automático)', bid, volta, motivo)
    if resto:
        fora = [r[0] for r in conn.execute(
            f"SELECT id FROM pubshow_pedidos WHERE {filtro} AND TRIM(COALESCE(pago_em,''))<>''", params)]
        if fora:
            log.warning('[PUBSHOW] bar %s: pago %s saiu sem tocar (%s), mas o PIX caiu na conta do bar (split Efí ou '
                        'chave do bar), já entrou num repasse ou o banco não confirma o pagamento → %s, como antes',
                        bid, fora, motivo, resto)
        conn.execute(f'UPDATE pubshow_pedidos SET status=? WHERE {filtro}', [resto, *params])
    _musicas_do_momento_tirar(conn, bid, motivo)
    return volta + _kvolta


def _musicas_do_momento_tirar(conn, bid, motivo=''):
    """🎵 revisão 29/11 (B1): o momento que saiu sem passar (o dono tirou da fila, ou o PIX volta pro cliente) leva junto
    a música dele que ainda não tocou: vira 'dispensado'. Ela não tem pago_em nem valor (o dinheiro é todo do momento),
    então nunca entra no "PIX a devolver". Sem isso ela tocava de graça, furando a fila, com o recado tirado na tarja.
    Só SQL, na transação de quem chama. Erro = nada muda (nunca derruba a lixeira)."""
    try:
        n = conn.execute(
            "UPDATE pubshow_pedidos SET status='dispensado' WHERE business_id=? AND status='pendente' "
            "AND musica_pai IS NOT NULL AND EXISTS (SELECT 1 FROM pubshow_pedidos x WHERE x.id=pubshow_pedidos.musica_pai "
            "AND x.business_id=? AND x.status IN ('recusado','dispensado'))", (bid, bid)).rowcount
        if n:
            log.warning('[PUBSHOW] bar %s: %s música(s) de momento tirado saíram junto (%s)', bid, n, motivo)
        return n
    except sqlite3.Error as ex:
        log.warning('[PUBSHOW] 🎵 bar %s: a música do momento tirado não saiu junto: %s', bid, ex)
        return 0


def _musica_nao_abriu(conn, bid, pid):
    """💸 05/11/26: a TV não abriu o vídeo de uma música de pedido fora do karaokê (erro 100/150 ou travou nos 8 s, sem nunca
    tocar). None = não vale (outro bar, karaokê, ainda não 'exibido', já marcado ou fora do prazo). False = grátis, nada a
    fazer. True = marcou. Asaas e ponte: a regra do ⏭️ Pular ('recusado', "PIX a devolver"). Split: 'recusado' e "Devoluções
    esperando seu OK", como no karaokê. Chave do bar: o dinheiro está com o bar; fica 'exibido', só com a marca. Só SQL, na
    transação de quem chama: nenhuma devolução sai sem uma pessoa. Prazo: os 2 min do karaokê + a pausa máxima do ⏸️ (o ⚡
    pausado na vinheta só carrega o vídeo depois da pausa)."""
    r = conn.execute(
        "SELECT pago_em FROM pubshow_pedidos WHERE id=? AND business_id=? AND COALESCE(karaoke,0)=0 AND status='exibido' "
        "AND COALESCE(karaoke_pulado,0)=0 AND TRIM(COALESCE(youtube_id,''))<>'' AND exibido_at >= datetime('now','-3 hours',?)",
        (pid, bid, f'-{120 + _pausa_janela_seg(conn, bid)} seconds')).fetchone()   # 15/11/26: 7 min, ou + a pausa longa
    if not r:
        return None
    if not str(r['pago_em'] or '').strip():
        return False
    conn.execute('UPDATE pubshow_pedidos SET karaoke_pulado=? WHERE id=?', (_K.PULADO_FALHOU, pid))
    motivo = 'o vídeo não abriu na TV'
    if (not _tirar_da_fila(conn, bid, pid, de='exibido', resto=None, motivo=motivo) and pubshow_pay is not None
            and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pubshow_pay_cobrancas'").fetchone()
            and pubshow_pay.marcar_devolucao_manual(conn, pid, motivo)):
        conn.execute("UPDATE pubshow_pedidos SET status='recusado' WHERE id=? AND status='exibido'", (pid,))
    log.warning('[PUBSHOW] bar %s: pedido pago #%s: %s', bid, pid, motivo)
    return True


_YT_ERROS_DO_VIDEO = (100, 101, 150)        # 🧹 06/11/26: a resposta do player sobre o vídeo. Sem internet o player não dá erro nenhum
_QUARENTENA_HORAS = (12, 7 * 24, 30 * 24)   # 1ª falha, 2ª, da 3ª em diante. 30 dias de volta ao acervo sem falhar: conta do zero
_QUARENTENA_POR_HORA = 5                    # além disso a TV é que está com defeito, não o vídeo (em 127.0.0.1 tudo dá 150)


def _video_nao_abre(conn, pid, erro):
    """🧹 06/11/26: o pedido não abriu na TV (quem chama já provou: deste bar, fora do karaokê, dentro do prazo). Vídeo do
    público que nunca tocou: desfaz o INSERT do /api/pedido-exibido; o 1º pedido que tocar grava de novo. Quarentena só com a
    resposta do próprio YouTube (_YT_ERROS_DO_VIDEO): travou (erro 0), nem conta, porque pode ser a rede. Sai do acervo com
    ativo=0 e volta sozinho quando o prazo vence (_quarentena_soltar). Só SQL, na transação de quem chama."""
    yid = (conn.execute('SELECT youtube_id FROM pubshow_pedidos WHERE id=?', (pid,)).fetchone()[0] or '').strip()
    v = conn.execute('SELECT subcategoria, ativo FROM pubshow_videos WHERE youtube_id=?', (yid,)).fetchone()
    if v and v['subcategoria'] == 'pedido_publico' and not conn.execute(
            "SELECT 1 FROM pubshow_pedidos WHERE youtube_id=? AND id<>? AND status='exibido' AND COALESCE(karaoke,0)=0 "
            "AND COALESCE(karaoke_pulado,0)=0 LIMIT 1", (yid, pid)).fetchone():
        conn.execute('DELETE FROM pubshow_videos WHERE youtube_id=?', (yid,))
        v = None
    if erro not in _YT_ERROS_DO_VIDEO or _em_quarentena(conn, yid):
        return
    if conn.execute("SELECT COUNT(*) FROM pubshow_video_quarentena WHERE falhou_em>datetime('now','-1 hour')"
                    ).fetchone()[0] >= _QUARENTENA_POR_HORA:
        log.error('[PUBSHOW] quarentena TRAVADA: mais de %d vídeos na última hora; %s fica no acervo', _QUARENTENA_POR_HORA, yid)
        return
    q = conn.execute("SELECT falhas, religar, ate>datetime('now','-30 days') AS recente "
                     'FROM pubshow_video_quarentena WHERE youtube_id=?', (yid,)).fetchone()
    falhas = q['falhas'] + 1 if q and q['recente'] else 1
    horas = _QUARENTENA_HORAS[min(falhas, len(_QUARENTENA_HORAS)) - 1]
    conn.execute("INSERT OR REPLACE INTO pubshow_video_quarentena (youtube_id, falhas, falhou_em, ate, religar) "
                 "VALUES (?,?,datetime('now'),datetime('now',?),?)",
                 (yid, falhas, f'+{horas} hours', 1 if (v and v['ativo']) or (q and q['religar']) else 0))
    conn.execute('UPDATE pubshow_videos SET ativo=0 WHERE youtube_id=?', (yid,))
    log.warning('[PUBSHOW] vídeo %s em quarentena por %d h (erro %s, %dª falha)', yid, horas, erro, falhas)


_PULAR_FOLGA_SEG = 10   # o ⚡ abre com a "Entrada de estrela" (4 s) e o YouTube leva uns segundos pra carregar
# 27/10/26 (revisão da fila, C): os 10 s são só do ⚡ (tipo 'flash', o único com vinheta). Os outros pagos (👑, ⏩, 🎵)
# ganham 3 s: depois disso a música tocou inteira e o Pular não pergunta "o PIX volta pro cliente".
_PULAR_FOLGA_OUTROS_SEG = 3
# 27/10/26 (revisão da fila, B): a consulta olha o teto da TV (11 min) + a pausa máxima do ⏸️ (PAUSA_MUSICA_MIN; só a
# última pausa conta, _pausa_seg_desde). Quem decide se a música ainda toca é a conta janela + pausa, embaixo.
_PULAR_TETO_TV_SEG = 660
# Revisão 25/10/26: sem duração conhecida (acervo ou _YT_DURACAO, que zera quando o servidor reinicia), a janela é
# curta. Errar pra mais devolvia o PIX de música que tocou inteira; errar pra menos só pula sem perguntar (como antes).
_PULAR_SEM_DUR_SEG = 270
_PULAR_VINHETA_SEG = 10  # ⚡ nos primeiros segundos: a TV está na "Entrada de estrela" (4 s; 7 s com a torcida, 10/11/26) e ignora o pular


def _pausa_seg_desde(conn, bid, ini_brt):
    """27/10/26 (pacote do dinheiro + ⏸️ pausa): segundos da última pausa do bar que caíram depois de ini_brt (o
    exibido_at, horário de Brasília). A pausa guarda a hora do servidor (datetime.now()): converte antes de comparar.
    Só a ÚLTIMA pausa conta (uma 2ª pausa na mesma música esquece a 1ª: a janela fecha antes e o Pular corta sem
    perguntar, como antes do pacote). Qualquer erro = 0."""
    try:
        r = conn.execute('SELECT pausa_ini, pausa_ate FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
        if not r or not r['pausa_ini'] or not r['pausa_ate']:
            return 0
        agora = datetime.now()
        p_ini = datetime.fromisoformat(str(r['pausa_ini'])[:19])
        p_fim = min(agora, datetime.fromisoformat(str(r['pausa_ate'])[:19]))
        ini_local = ini_brt + (agora - (datetime.utcnow() - timedelta(hours=3)))
        return max(0, int((p_fim - max(p_ini, ini_local)).total_seconds()))
    except Exception:
        return 0


def _pausa_janela_seg(conn, bid):
    """15/11/26 (⏸️ sem relógio): a folga da pausa nas janelas do ⏭️ Pular da paga e do 'vídeo pago não abriu'. Era a
    pausa máxima fixa (5 min); agora é 5 min, ou a última pausa inteira se ela durou mais (até a trava de 6 h)."""
    agora_brt = datetime.utcnow() - timedelta(hours=3)
    return max(300, _pausa_seg_desde(conn, bid, agora_brt - timedelta(minutes=PAUSA_MUSICA_MIN)))


def _pago_tocando(conn, bid):
    """⏭️ Pular (25/10/26): o pedido de música PAGA (PIX na conta do PubShow) que a TV deste bar toca agora, ou None.
    A TV não conta ao servidor o que toca: só avisa quando COMEÇA um pedido (/api/pedido-exibido grava exibido_at).
    Regra: o ÚLTIMO pedido que a TV começou nos últimos 11 min (o teto dela, _pedidoTocandoAgora; + a pausa máxima do
    ⏸️, 27/10/26). É ele se for música
    (youtube_id), ainda 'exibido', pago com _SQL_PIX_VOLTA e se a música dele ainda não acabou (exibido_at + duração
    conhecida + folga; sem duração conhecida, _PULAR_SEM_DUR_SEG). O último é momento (cena), grátis, split,
    chave do bar, ou a música já acabou: None (pula direto, como antes)."""
    # 🎤 03/11/26 (V2a): a vez paga do karaokê entra na pergunta nos 2 trilhos (no split o _SQL_PIX_VOLTA não a vê)
    _volta = (f"({_SQL_PIX_VOLTA} OR (karaoke_pago=1 AND repasse_manual_id IS NULL)) AS volta, karaoke_pago"
              if _K.pix_bares() else f"{_SQL_PIX_VOLTA} AS volta")
    r = conn.execute(
        f"SELECT id, status, tipo, youtube_id, titulo_pedido, valor, valor_cobrado, exibido_at, {_volta} "
        "FROM pubshow_pedidos WHERE business_id=? AND exibido_at >= datetime('now','-3 hours',?) "
        "ORDER BY exibido_at DESC, id DESC LIMIT 1",
        (bid, f'-{int(_PULAR_TETO_TV_SEG + _pausa_janela_seg(conn, bid))} seconds')).fetchone()   # 15/11/26
    if not r or r['status'] != 'exibido' or not r['volta'] or not (r['youtube_id'] or '').strip():
        return None
    try:
        ini = datetime.strptime(str(r['exibido_at'])[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None
    seg = _duracoes_conhecidas([r['youtube_id']], conn).get(r['youtube_id'])
    folga = _PULAR_FOLGA_SEG if r['tipo'] in ('flash', 'vip') else _PULAR_FOLGA_OUTROS_SEG   # 🚀 o super tem a vinheta do ⚡
    janela = min(seg, YT_DUR_MAX_SEG) + folga if seg else _PULAR_SEM_DUR_SEG
    janela += _pausa_seg_desde(conn, bid, ini)   # 27/10/26: a música pausada pelo ⏸️ ainda não acabou
    idade = (datetime.utcnow() - timedelta(hours=3) - ini).total_seconds()
    if idade > janela:
        return None
    _pg = {'id': r['id'], 'valor': _brl(r['valor_cobrado'] or r['valor'] or 0), 'titulo': (r['titulo_pedido'] or '')[:80],
           'na_vinheta': r['tipo'] in ('flash', 'vip') and idade < _PULAR_VINHETA_SEG}
    if 'karaoke_pago' in r.keys() and r['karaoke_pago']:
        _pg['karaoke'] = True   # 🎤 o painel troca o texto da pergunta
        _pg['k_valor'] = _karaoke_txt_cent(_karaoke_cent(r))   # 🎤 23/11/26: o valor DESTA linha e a parte do bar
        _pg['k_bar'] = _karaoke_bar_txt(_karaoke_cent(r), {'nivel': _nivel_por_id(conn, bid)})   # 💰 29/11/26
    return _pg


@pubshow_bp.route('/painel/pedido/<int:pid>/dispensar', methods=['POST'])
@pubshow_login_required
def painel_dispensar_pedido(pid):
    b = _get_business()
    conn = get_pubshow_db()
    # só da fila (15/10/26): pedido não pago (aguardando_pix) não vira 'dispensado'
    # 25/10/26: o PAGO vira 'recusado' (PIX a devolver, sem estorno); o grátis segue 'dispensado'
    _tirar_da_fila(conn, b['id'], pid, motivo='lixeira do painel')
    conn.commit(); conn.close()
    return redirect('/pubshow/painel?aba=fila')


@pubshow_bp.route('/painel/pular-musica', methods=['POST'])
@pubshow_login_required
def painel_pular_musica():
    """Botão do dono: pula a música/vídeo que está tocando na TV agora.
    Incrementa skip_seq; a TV detecta no polling (~2,5s) e avança a fila.
    25/10/26 (pacote do dinheiro): com música PAGA tocando (_pago_tocando) o painel confirma antes ("o PIX volta pro
    cliente"): sem o pedido_id dela, devolve {'confirmar': True, ...} e NÃO pula. Com ele, o pedido vira 'recusado'
    (PIX a devolver, sem estorno) e a TV pula. Grátis, cena e o resto pulam direto, como antes."""
    b = _get_business()
    conn = get_pubshow_db()
    pago = _pago_tocando(conn, b['id'])
    pid_conf = (request.form.get('pedido_id') or '').strip()
    _ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    # 27/10/26 (revisão da fila, E): o painel NOVO manda sempre v=2. Sem o campo é o painel aberto antes do deploy, que
    # não sabe mostrar a pergunta (mostrava "✅ Pulou!" sem pular): conta como confirmado, pula e o pago vai pro "PIX a
    # devolver" (a regra do Diogo pra pago tirado da fila). Na vinheta do ⚡ continua esperando (a TV ignora o pular).
    _painel_velho = 'v' not in request.form
    # Revisão 25/10/26: ⚡ na "Entrada de estrela" a TV ignora o pular; marcar 'recusado' aqui devolveria o PIX de
    # uma música que toca inteira. Não marca nem pula: o painel pede pra esperar ela começar.
    if pago and pago['na_vinheta']:
        conn.close()
        if _ajax:
            return jsonify({'ok': False, 'aguarde': True, 'msg': '⏳ Espera a música começar e aperta de novo'})
        return redirect('/pubshow/painel')
    # Revisão 25/10/26: 2º "Pular" confirmado do mesmo pedido (duplo clique): ele já saiu, não pula a música seguinte
    if not pago and pid_conf.isdigit() and (conn.execute(
            "SELECT status FROM pubshow_pedidos WHERE id=? AND business_id=?", (int(pid_conf), b['id'])).fetchone()
            or [''])[0] == 'recusado':
        conn.close()
        return jsonify({'ok': True}) if _ajax else redirect('/pubshow/painel')
    if pago and _painel_velho:
        pid_conf = str(pago['id'])
    if pago and pid_conf != str(pago['id']):
        conn.close()
        if _ajax:
            return jsonify({'ok': False, 'confirmar': True, 'pedido_id': pago['id'], 'valor': pago['valor'],
                            'titulo': pago['titulo'], **({'karaoke': True, 'k_valor': pago.get('k_valor', ''),
                                                          'k_bar': pago.get('k_bar', '')} if pago.get('karaoke') else {})})
        return redirect('/pubshow/painel')
    if _K.permitido(b):
        # 🎤 29/10/26: no karaokê o Pular também tira a vez do ranking (pago ou grátis): "pulada não conta". Só quem a
        # TV diz que está tocando (com a rotação no ar ninguém é marcado); sem o relato da TV, o palco sem a folga
        # 09/11/26 (V2b): quem decide é o pedido tocando ser karaokê (_karaoke_pulado_alvo só acha linha karaoke=1),
        # não o modo: a fila é misturada e o dono pode ter desligado o modo com um cantor no palco
        try:
            _pk = _karaoke_pulado_alvo(conn, b['id'])
            if _pk:
                # 🎤 03/11/26 (V2a): na vez paga quem marca é o _karaoke_devolver. Pular depois de a música acabar = cantou
                conn.execute('UPDATE pubshow_pedidos SET karaoke_pulado=1 WHERE id=? AND business_id=? '
                             'AND COALESCE(karaoke_pulado,0)=0' + (' AND COALESCE(karaoke_pago,0)=0' if _K.pix_bares() else ''),
                             (_pk, b['id']))
        except Exception as ex:
            log.warning('[PUBSHOW] karaokê: Pular não marcou o pedido (bar %s): %s', b['id'], ex)
        _karaoke_cache_limpar(b['id'])
    if pago:
        _tirar_da_fila(conn, b['id'], pago['id'], de='exibido', resto=None, motivo='Pular com a música paga tocando')
    conn.execute(
        'UPDATE pubshow_businesses SET skip_seq = COALESCE(skip_seq,0) + 1 WHERE id=?',
        (b['id'],)
    )
    conn.commit(); conn.close()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True})
    return redirect('/pubshow/painel')


# ⏸️ 25/10/26 (Garage: "cantaram parabéns e não tem pause"): o dono pausa a música da TV pelo painel. O estado mora no
# banco (pausa_ate, vale com mais de um processo); a TV lê no polling do /api/status (~2,5 s), pausa o player e a fila,
# a cena e o slide esperam.
# 15/11/26 (Diogo: "ele precisa ficar parado até o dono do bar liberar"): sem o relógio de 5 min. A pausa fica até o
# ▶️ Voltar do painel. Trava escondida: PAUSA_MUSICA_MIN (6 h). A pausa esquecida no fechamento não amanhece na abertura
# do dia seguinte. As janelas do ⏭️ Pular da paga e do "vídeo não abriu" seguem com 5 min de folga e só crescem com
# uma pausa mais longa (_pausa_janela_seg); a TV volta no prazo do servidor (pausa_resta_s), sem mudança nela.
PAUSA_MUSICA_MIN = 6 * 60


def _pausa_resta_s(b) -> int:
    """Segundos que faltam pra música voltar sozinha (0 = tocando). Banco sem a coluna = 0."""
    try:
        ate = b['pausa_ate']
    except (KeyError, IndexError):
        return 0
    if not ate:
        return 0
    try:
        return max(0, int((datetime.fromisoformat(str(ate)[:19]) - datetime.now()).total_seconds()))
    except Exception:
        return 0


MSG_PAUSA_PAGO = '⏸️ A música do bar está em pausa agora. Tenta de novo quando ela voltar.'


def _pago_na_pausa(b, tipo, precos_bar, kara_pix=False):
    """⏸️ 15/11/26 (travas): True = este pedido é PAGO (preço > 0, donate ou karaokê pago) e a música do bar está em
    pausa. O POST do celular recusa antes do PIX; a música grátis segue como sempre."""
    pago = bool(kara_pix) or tipo in TIPOS_DONATE or ((precos_bar.get(tipo) or {}).get('preco') or 0) > 0
    return pago and _pausa_resta_s(b) > 0


@pubshow_bp.route('/painel/pausar-musica', methods=['POST'])
@pubshow_login_required
def painel_pausar_musica():
    """⏸️/▶️ do dono: acao=pausar (já pausada: mantém o prazo, toque duplo não estica) ou acao=voltar."""
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')
    acao = (request.form.get('acao') or '').strip()
    conn = get_pubshow_db()
    # 27/10/26 (pacote do dinheiro): pausa_ini = quando a pausa começou; o ▶️ grava o fim no pausa_ate (hora passada =
    # tocando, como a volta sozinha). O ⏭️ Pular da música paga desconta esse tempo (_pausa_seg_desde)
    if acao == 'voltar':
        if _pausa_resta_s(b) > 0:
            conn.execute('UPDATE pubshow_businesses SET pausa_ate=? WHERE id=?',
                         (datetime.now().strftime('%Y-%m-%dT%H:%M:%S'), b['id']))
    elif _pausa_resta_s(b) <= 0:
        agora = datetime.now()
        ate = (agora + timedelta(minutes=PAUSA_MUSICA_MIN)).strftime('%Y-%m-%dT%H:%M:%S')
        conn.execute('UPDATE pubshow_businesses SET pausa_ate=?, pausa_ini=? WHERE id=?',
                     (ate, agora.strftime('%Y-%m-%dT%H:%M:%S'), b['id']))
    conn.commit()
    b2 = conn.execute('SELECT pausa_ate FROM pubshow_businesses WHERE id=?', (b['id'],)).fetchone()
    conn.close()
    resta = _pausa_resta_s(b2)
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'pausada': resta > 0, 'resta_s': resta})
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/bloquear-video', methods=['POST'])
@pubshow_login_required
def painel_bloquear_video():
    """🚫 "Nunca mais": bane um youtube_id neste bar (some da lista e é recusado no pedido)
    e dispensa o pedido que o trouxe, se informado."""
    import json as _json
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    yid = (request.form.get('youtube_id') or '').strip()[:20]
    if not re.fullmatch(r'[A-Za-z0-9_-]{6,20}', yid):
        return redirect('/pubshow/painel')
    lista = _videos_bloqueados(b)
    _novo = yid not in lista
    if _novo:
        lista.append(yid)
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET videos_bloqueados=? WHERE id=?', (_json.dumps(lista[-300:]), b['id']))
    if _novo:
        _bump_lista_bar(conn, b['id'])   # 🚫 13/12/26 (leva36, 1b): a TV larga o vídeo sem recarregar a página
    pid = request.form.get('pedido_id', '')
    if pid.isdigit():
        # só da fila (15/10/26): aguardando_pix dispensado entrava no caixa sem ter sido pago
        # 25/10/26: o PAGO vira 'recusado' (PIX a devolver, sem estorno); o grátis segue 'dispensado'
        _tirar_da_fila(conn, b['id'], int(pid), motivo='nunca mais')
    conn.commit(); conn.close()
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/desbloquear-video', methods=['POST'])
@pubshow_login_required
def painel_desbloquear_video():
    """Painel por assunto (17/10/26): "Liberar de novo" uma música do "🚫 nunca mais" (aba 🎵 Estilo).
    Só tira o youtube_id da lista do bar; não mexe em pedido nenhum."""
    import json as _json
    b = _get_business()
    if not b:
        return (jsonify({'ok': False, 'erro': 'não autorizado'}), 401) if _xhr() else redirect('/pubshow/entrar')
    yid = (request.form.get('youtube_id') or '').strip()[:20]
    lista = _videos_bloqueados(b)
    if yid in lista:
        conn = get_pubshow_db()
        conn.execute('UPDATE pubshow_businesses SET videos_bloqueados=? WHERE id=?',
                     (_json.dumps([y for y in lista if y != yid]), b['id']))
        _bump_lista_bar(conn, b['id'])   # 🚫 13/12/26 (leva36, 1b): a TV volta a ter o vídeo sem recarregar a página
        conn.commit(); conn.close()
    if _xhr():
        return jsonify({'ok': True, 'youtube_id': yid})
    return redirect('/pubshow/painel?aba=estilo')


@pubshow_bp.route('/painel/volume', methods=['POST'])
@pubshow_login_required
def painel_volume():
    """Controle remoto de volume da TV (0-100). A TV lê tv_volume no polling
    de /api/status e aplica no player — o gerente ajusta pelo celular."""
    b = _get_business()
    # `is None` (15/10/26): volume 0 em JSON era "falso" e virava 100 — mutar punha a TV no talo
    _v = request.form.get('volume')
    if _v is None or _v == '':
        _v = (request.get_json(silent=True) or {}).get('volume')
    try:
        vol = int(100 if _v is None or _v == '' else _v)
    except (TypeError, ValueError):
        vol = 100
    vol = max(0, min(100, vol))
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET tv_volume=? WHERE id=?', (vol, b['id']))
    conn.commit(); conn.close()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'volume': vol})
    return redirect('/pubshow/painel')


# 🔇 21/10/26 (Diogo: "Esporte sempre mudo, sem interruptor"): saiu a rota POST /painel/tv-mudo-sem-musica. A TV
# muda o vídeo de esporte sozinha (tv.html); a coluna tv_mudo_sem_musica fica no banco, sem uso.


@pubshow_bp.route('/painel/nao-tocar', methods=['POST'])
@pubshow_login_required
def painel_nao_tocar():
    """🚫 22/10/26 (Garage): "Não tocar aqui" — os artistas/bandas que o bar não quer (aba 🎵 Estilo). Só JSON
    {"nomes": "Anitta, Pabllo Vittar"}: o app não tem CSRF (SameSite=None) e um form de outro site não manda JSON.
    Mudou a lista: a TV deste bar troca a lista de clipes em memória (lista_version no videos_version do /api/status),
    sem recarregar a página. 13/12/26 (leva36, 1b): antes recarregava (_bump_tv_bar) e a TV podia ficar muda."""
    import json as _json
    b = _get_business()
    if not b:
        return jsonify({'ok': False, 'erro': 'sessao'}), 401
    d = request.get_json(silent=True)
    txt = d.get('nomes') if isinstance(d, dict) else None
    if not isinstance(txt, str) or len(txt) > 3000:
        return jsonify({'ok': False, 'erro': 'nomes_invalidos'}), 400
    nomes = _nao_tocar_lista(txt)
    antes = _artistas_bloqueados(b)
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET artistas_bloqueados=? WHERE id=?',
                 (_json.dumps(nomes, ensure_ascii=False) if nomes else None, b['id']))
    if nomes != antes:
        _bump_lista_bar(conn, b['id'])
    conn.commit(); conn.close()
    return jsonify({'ok': True, 'nomes': nomes})


@pubshow_bp.route('/painel/pedido/<int:pid>/confirmar-pix', methods=['POST'])
@pubshow_login_required
def painel_confirmar_pix(pid):
    """Bar confirma que o PIX foi recebido → pedido entra na fila.
    Só PIX MANUAL (chave do bar): pedido de gateway só confirma pelo gateway (15/10/26)."""
    b = _get_business()
    conn = get_pubshow_db()
    if conn.execute(
        """UPDATE pubshow_pedidos SET status=?, pago_em=datetime('now')
           WHERE id=? AND business_id=? AND status='aguardando_pix'
           AND asaas_payment_id IS NULL AND COALESCE(via_gateway,0)=0
           AND efi_txid IS NULL""",   # crítico dinheiro B2: QR da ponte (até os de antes do deploy) só pela consulta
        (_status_apos_pix(conn, pid), pid, b['id'])
    ).rowcount:
        _vez_pelo_pix(conn, pid)   # 🔢 23/11/26: o ⚡/👑 entra na fila na hora em que o dono confirma o PIX
    conn.commit(); conn.close()
    return redirect('/pubshow/painel?aba=fila')


@pubshow_bp.route('/admin/devolucao/<int:pid>/<acao>', methods=['POST'])
@_admin_required
def admin_devolucao_ok(pid, acao):
    """17/10/26 (decisão 3b): devolução de momento já pago que passou do teto do dono (R$ 100/dia) — o Diogo aprova
    (devolve agora) ou nega (o PIX fica como pago) no /saas-admin. Só existe com a Efí ligada."""
    if acao not in ('aprovar', 'negar') or not _efi_ligado():
        return redirect('/saas-admin')
    try:
        conn = _pp_conn()
        try:
            if acao == 'aprovar':
                r = pubshow_pay.aprovar_devolucao(conn, pid, 'saas-admin')
            else:
                r = pubshow_pay.negar_devolucao(conn, pid, 'saas-admin', (request.form.get('obs') or '')[:80])
        finally:
            conn.close()
        log.warning('[PUBSHOW] devolução do pedido #%s: %s pelo saas-admin → %s', pid, acao, r)
    except Exception as ex:
        log.error('[PUBSHOW] devolução do pedido #%s (%s) falhou: %s', pid, acao, ex, exc_info=True)
    return redirect('/saas-admin')


@pubshow_bp.route('/painel/pedido/<int:pid>/aprovar', methods=['POST'])
@pubshow_login_required
def painel_aprovar(pid):
    """🛡️ Gerente liberou a mensagem → entra na fila da TV."""
    b = _get_business()
    conn = get_pubshow_db()
    conn.execute("UPDATE pubshow_pedidos SET status='pendente' WHERE id=? AND business_id=? AND status='aguardando_ok'", (pid, b['id']))
    conn.commit(); conn.close()
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/garcom/<int:pid>/devolvi', methods=['POST'])
@pubshow_login_required
def painel_garcom_devolvi(pid):
    """🙋 16/11/26 (L1, Diogo: "o bar devolve na hora em espécie"; "Sim" pro dono marcar no painel): o 🙋 que a TV não
    chamou (_garcom_vencer), que o cliente viu no celular (garcom_aviso_em), e o dono devolveu em dinheiro no balcão.
    Grava devolvido_dinheiro_em (no repasse esse PIX conta 100% pro bar: _SQL_DEV_DINHEIRO) e estornado_em. Nunca marca
    o PIX que já voltou pro cliente (estornado_em, cobrança Efí devolvendo/devolvida/aprovada) nem o que já entrou num
    repasse: o cliente não recebe 2 vezes e o bar não paga do bolso. Sem rede, 1 vez."""
    b = _get_business()
    if not b:
        return redirect('/pubshow/entrar')
    conn = get_pubshow_db()
    try:
        _cob = (f" AND id NOT IN (SELECT pedido_id FROM pubshow_pay_cobrancas WHERE {_SQL_COB_DEVOLVIDA})" if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pubshow_pay_cobrancas'").fetchone() else '')
        n = conn.execute(
            "UPDATE pubshow_pedidos SET devolvido_dinheiro_em=datetime('now'), estornado_em=datetime('now') "
            "WHERE id=? AND business_id=? AND tipo IN ('garcom','cantada') AND status='recusado' AND COALESCE(karaoke_pulado,0)=? "
            "AND TRIM(COALESCE(pago_em,''))<>'' AND devolvido_dinheiro_em IS NULL AND estornado_em IS NULL "
            # 😏 16/11/26 (L2): na cantada não espera o aviso lido (os 10 min foram ditos antes do PIX)
            "AND repasse_manual_id IS NULL AND (garcom_aviso_em IS NOT NULL OR tipo='cantada')" + _cob,
            (pid, b['id'], _K.PULADO_FALHOU)).rowcount
        conn.commit()
        if n:
            log.info('[PUBSHOW] bar %s: 🙋 #%s devolvido em dinheiro no balcão (o repasse conta 100%% pro bar)', b['id'], pid)
    finally:
        conn.close()
    return redirect('/pubshow/painel#sec-garcom-dev')


@pubshow_bp.route('/painel/pedido/<int:pid>/recusar', methods=['POST'])
@pubshow_login_required
def painel_recusar(pid):
    """🛡️ Gerente NÃO liberou a mensagem → 'recusado' (não vai pra TV, fora do caixa).
    Estorno: manual no Asaas; AUTOMÁTICO com a Efí ligada pro bar (Lote C, 16/10/26)."""
    b = _get_business()
    conn = get_pubshow_db()
    # 😏 17/11/26 (revisões A e B, M2): a cantada com o prazo dos 10 min (_ok_com_prazo: paga na ponte ou no Asaas há
    # menos de 1 h) recusada aqui vai pelo caminho do balcão, igual à vencida: o celular já prometeu "o bar devolve no
    # balcão". Card "💵 Devolver em dinheiro", ✅ e 100% no repasse; nunca o "PIX a devolver" (o cliente receberia 2 vezes)
    _r = conn.execute("SELECT * FROM pubshow_pedidos WHERE id=? AND business_id=? AND status='aguardando_ok'",
                      (pid, b['id'])).fetchone()
    _balcao = bool(_r) and _ok_com_prazo([dict(_r)])[0]['ok_resta_s'] is not None
    n = conn.execute("UPDATE pubshow_pedidos SET status='recusado', karaoke_pulado=CASE WHEN ? THEN ? ELSE karaoke_pulado END "
                     "WHERE id=? AND business_id=? AND status='aguardando_ok'",
                     (1 if _balcao else 0, _K.PULADO_FALHOU, pid, b['id'])).rowcount
    conn.commit(); conn.close()
    if n == 1 and _balcao:
        log.info('[PUBSHOW] bar %s: 😏 #%s recusada no prazo → o bar devolve no balcão', b['id'], pid)
    if n == 1 and not _balcao:   # só quem ESTE clique recusou (pedido já liberado/na TV nunca é devolvido)
        r = _efi_estornar(b, pid, 'recusado pelo gerente')
        if r and r.get('aprovacao') == 'pendente':
            # 17/10/26 (decisão 3b): passou de R$ 100 de devolução no dia (por dono) → o suporte aprova
            return redirect('/pubshow/painel?devolucao=suporte')
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/pedido/<int:pid>/recusar-pix', methods=['POST'])
@pubshow_login_required
def painel_recusar_pix(pid):
    """Bar recusa o pedido PIX (não recebeu pagamento) → 'recusado' (fora do caixa).
    Com a Efí ligada pro bar (Lote C, 16/10/26): cancela a cobrança; se o PIX cair depois, o robô devolve.
    Lote D A4 (16/10/26, crítico CC1 X1b): no modo Efí confere na Efí ANTES (confirmar). Se o PIX JÁ caiu, o pedido
    segue como pago (fila ou OK do gerente), NÃO é recusado nem devolvido, e o painel avisa "o PIX caiu". Antes o
    dono que clicava antes do robô fazia o PubShow devolver um PIX pago cuja parte já tinha caído na conta do bar."""
    b = _get_business()
    pix_caiu = False
    conferir_erro = False   # VDA-02 (16/10/26): a conferência falhou → NÃO recusa (falha fechada)
    # crítico dinheiro A2 (17/10/26): na PONTE Efí, confere na Efí antes de recusar (o QR vive 15 min)
    try:
        _cx = get_pubshow_db()
        try:
            _pr = _cx.execute("SELECT efi_txid FROM pubshow_pedidos WHERE id=? AND business_id=? "
                              "AND status='aguardando_pix'", (pid, b['id'])).fetchone()
        finally:
            _cx.close()
        if _pr and _pr['efi_txid'] and _efi_cli() is not None:
            with _efi_lock:
                _efi_ultima_consulta.pop(pid, None)   # sem o freio de 5 s: o dono clicou agora
            if _efi_conferir_pedido(pid, _pr['efi_txid']):
                return redirect(f'/pubshow/painel?aba=fila&pix_caiu={int(pid)}')
    except Exception as ex:
        log.warning('[PUBSHOW] ponte Efí: conferir antes de recusar o pedido #%s falhou: %s', pid, ex)
    if _efi_ligado():
        tem_cob = None      # None = nem deu pra ler se tem cobrança Efí; False = não tem (Asaas/sem PIX)
        try:
            cx = _pp_conn()
            try:
                c = cx.execute('SELECT txid, status FROM pubshow_pay_cobrancas WHERE pedido_id=? AND business_id=?',
                               (pid, b['id'])).fetchone()
                tem_cob = bool(c and c['status'] in ('criando', 'ativa', 'expirada'))
                if tem_cob:
                    r = pubshow_pay.confirmar(cx, c['txid'], on_pago=_pubshow_on_pago)
                    if r.get('ok'):
                        pix_caiu = bool(r.get('pago')) and not r.get('estorno')
                    elif r.get('erro') != 'valor_divergente':
                        # Efí fora do ar / timeout / 5xx: não sabemos se o PIX caiu. Recusar agora cancelaria a
                        # cobrança e, se tiver caído, o PubShow devolveria o PIX inteiro (a parte do bar vira dívida)
                        conferir_erro = True
            finally:
                cx.close()
        except Exception as ex:
            log.warning('[PUBSHOW] Efí: conferir antes de recusar o pedido #%s falhou: %s', pid, ex)
            if tem_cob is None:
                try:
                    conferir_erro = _efi_para(b)
                except Exception:
                    conferir_erro = True
            else:
                conferir_erro = bool(tem_cob)
    if conferir_erro:
        return redirect('/pubshow/painel?aba=fila&pix_conferir=erro')
    conn = get_pubshow_db()
    n = conn.execute(
        """UPDATE pubshow_pedidos SET status='recusado'
           WHERE id=? AND business_id=? AND status='aguardando_pix' AND tipo<>'donate_sistema'""",
        (pid, b['id'])
    ).rowcount
    conn.commit(); conn.close()
    if n == 1:
        r = _efi_estornar(b, pid, 'recusado pelo bar')
        if r and r.get('aprovacao') == 'pendente':   # 17/10/26 (decisão 3b): passou do teto do dono no dia
            return redirect('/pubshow/painel?aba=fila&devolucao=suporte')
    if pix_caiu:
        return redirect(f'/pubshow/painel?aba=fila&pix_caiu={int(pid)}')
    return redirect('/pubshow/painel?aba=fila')


@pubshow_bp.route('/painel/toggle-pix', methods=['POST'])
@pubshow_login_required
def painel_toggle_pix():
    """Ativa/desativa a exigência de PIX — atualiza APENAS requer_pix, sem tocar em outras configs."""
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    requer_pix = 1 if request.form.get('requer_pix') else 0
    conn = get_pubshow_db()
    conn.execute(
        'UPDATE pubshow_businesses SET requer_pix=? WHERE id=?',
        (requer_pix, b['id'])
    )
    conn.commit(); conn.close()
    return redirect('/pubshow/painel?aba=config')


@pubshow_bp.route('/painel/jukebox-ativo', methods=['POST'])
@pubshow_login_required
def painel_jukebox_ativo():
    """Interruptor do jukebox no topo de "Hoje" (15/10/26, B10): salva sozinho, sem botão Salvar.
    Antes ficava no meio do formulário de Ajustes e só valia depois de rolar até "Salvar"."""
    b = _get_business()
    if not b:
        return jsonify({'ok': False, 'erro': 'não autorizado'}), 401
    ativo = 1 if str(request.form.get('ativo', '')).strip() in ('1', 'true', 'on') else 0
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET jukebox_ativo=? WHERE id=?', (ativo, b['id']))
    conn.commit(); conn.close()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'ativo': bool(ativo)})
    return redirect('/pubshow/painel')


@pubshow_bp.route('/painel/config', methods=['POST'])
@pubshow_login_required
def painel_config():
    """Salva todas as configurações do Jukebox do bar."""
    import json
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')

    # Lote D C (16/10/26): o painel enxuto não mostra mais o limite por cliente/hora nem os campos escondidos de
    # boas-vindas/aviso. Campo que NÃO veio no formulário = fica o que está salvo (antes virava 10/vazio).
    f = request.form

    # Horário
    hora_ini = f['hora_ini'].strip() if 'hora_ini' in f else b['jukebox_hora_ini']
    hora_fim = f['hora_fim'].strip() if 'hora_fim' in f else b['jukebox_hora_fim']

    # Fuso do horário (leva31): campo que não veio no formulário (painel velho) = fica o que está salvo
    fuso = _fuso_do_bar(b)
    if 'jukebox_fuso' in f:
        _fz = f.get('jukebox_fuso', '').strip()
        fuso = int(_fz) if _fz in ('-2', '-3', '-4', '-5') else fuso

    # Mensagem de boas-vindas
    mensagem = f.get('mensagem_jukebox', '').strip()[:120] if 'mensagem_jukebox' in f else b['mensagem_jukebox']

    # Aviso temporário
    if 'aviso_jukebox' in f:
        aviso      = f.get('aviso_jukebox', '').strip()[:120]
        aviso_horas= f.get('aviso_horas', '4')
        aviso_expira = None
        if aviso:
            try:
                horas = max(1, min(72, int(aviso_horas)))
                aviso_expira = (datetime.now() + timedelta(hours=horas)).isoformat()
            except Exception:
                aviso_expira = None
    else:
        aviso, aviso_expira = b['aviso_jukebox'], b['aviso_expira']

    # Limite anti-spam (saiu da tela; o valor salvo continua valendo)
    if 'limite_pedidos_hora' in f:
        try:
            limite = max(1, min(50, int(f.get('limite_pedidos_hora', 10))))
        except Exception:
            limite = 10
    else:
        limite = b['limite_pedidos_hora'] or 10

    # Tipos bloqueados
    # 27/10/26: a gorjeta (histórico) e o Donate para o sistema não têm chave no painel; salvar não grava nada deles
    todos_tipos = [t for t in TIPOS_PEDIDO if t not in ('gorjeta', 'donate_sistema')]
    ativos      = request.form.getlist('tipos_ativos')
    bloqueados  = [t for t in todos_tipos if t not in ativos]
    # 🎤 09/11/26 (V2b): saiu a trava do karaokê (o modo ligado segurava o "Pedir qualquer música" ligado). O karaokê
    # tem busca própria; a chave é do dono, com o modo ligado ou não
    if 'cfg_v2b' not in f and _K.ligado(b):
        # 09/11/26 (revisão V2b): painel aberto desde antes da subida (sem o campo cfg_v2b) manda a chave travada e
        # marcada; gravar isso desfazia a migração. Nesse caso o "Pedir qualquer música" fica como está salvo
        try:
            _bl_ant = json.loads(b['tipos_bloqueados'] or '[]')
        except Exception:
            _bl_ant = []
        bloqueados = [t for t in bloqueados if t != 'musica_externa'] + (
            ['musica_externa'] if 'musica_externa' in _bl_ant else [])
    if not _pular_espera_para(b):
        # ⏩ Pular a espera (20/10/26) só aparece no painel do bar da Efí: fora dela, salvar não liga nem desliga
        try:
            _bl_ant = json.loads(b['tipos_bloqueados'] or '[]')
        except Exception:
            _bl_ant = []
        bloqueados = [t for t in bloqueados if t != 'pular_espera'] + (['pular_espera'] if 'pular_espera' in _bl_ant else [])
    if not _garcom_para(b):
        # 🙋 15/11/26: o Ei, garçom! só aparece no painel do bar da Efí; fora dela, salvar não liga nem desliga
        try:
            _bl_ant = json.loads(b['tipos_bloqueados'] or '[]')
        except Exception:
            _bl_ant = []
        bloqueados = [t for t in bloqueados if t != 'garcom'] + (['garcom'] if 'garcom' in _bl_ant else [])
    if not _super_para(b) or 'cfg_super' not in f:
        # 🚀 23/11/26: o super só aparece no painel do bar com PIX automático, e o painel aberto desde antes da subida
        # (sem o campo cfg_super) não tem a chave dele: nos 2 casos, salvar não liga nem desliga o super
        try:
            _bl_ant = json.loads(b['tipos_bloqueados'] or '[]')
        except Exception:
            _bl_ant = []
        bloqueados = [t for t in bloqueados if t != 'vip'] + (['vip'] if 'vip' in _bl_ant else [])

    # Preços custom — só dos itens pagos (música é sempre grátis; o campo nem aparece mais)
    # Lote D A4 (16/10/26): no modo Efí o preço máximo é R$ 50 (o que passar disso grava R$ 50)
    _teto = _preco_teto(b)
    # 17/10/26 (Lote D, críticos CD2/CD3): veio o MESMO valor que já está salvo = fica o salvo, sem cortar. É o preço
    # que o dono não mexeu (o painel manda o data-salvo): o R$ 120 de antes da Efí não vira R$ 50 de vez (e continua
    # R$ 120 num rollback pro Asaas), e os R$ 4 do Garage não viram R$ 5. Quem cobra já corta: _precos_do_bar.
    try:
        _salvos = json.loads(b['precos_custom'] or '{}')
        if not isinstance(_salvos, dict):
            _salvos = {}
    except Exception:
        _salvos = {}
    precos = {}
    for k in todos_tipos:
        if k in TIPOS_SEMPRE_GRATIS or k in ('pular_espera', 'garcom'):   # ⏩ e 🙋: preço fixo (R$ 2 e R$ 1,40), o bar não muda
            continue
        val = request.form.get(f'preco_{k}', '').strip()
        if val:
            try:
                _v = float(val.replace(',', '.'))
                # VDC-07 (16/10/26): só número finito ('nan'/'inf' passavam até pelo teto da Efí) e dentro da
                # faixa da tela: de R$ 5 (piso) até R$ 50 no modo Efí ou R$ 200 no Asaas
                if math.isfinite(_v):
                    try:
                        _ant = float(_salvos[k]) if k in _salvos else None
                    except (TypeError, ValueError):
                        _ant = None
                    if _ant is not None and math.isfinite(_ant) and abs(_v - _ant) < 0.005:
                        precos[k] = _salvos[k]
                    else:
                        precos[k] = round(min(max(_v, _piso_do_bar(b)), _teto if _teto is not None else 200.0), 2)
            except Exception:
                pass

    # requer_pix NÃO é deste form (só /painel/toggle-pix) — salvar config zerava e o celular passava a mostrar a chave PIX do bar
    moderar_ok = 1 if request.form.get('moderar_ok') else 0
    # 🎉 01/12/26 (leva30, etapa 2): a plateia no parabéns. Painel aberto desde antes da subida (sem o cfg_plateia) não
    # tem a chave: salvar não liga nem desliga (fica o que está no banco)
    plateia = (1 if request.form.get('parab_plateia') else 0) if 'cfg_plateia' in request.form else (
        1 if _plateia_ligada(b) else 0)

    # 15/10/26 (B10): o liga/desliga do jukebox saiu daqui (interruptor que salva sozinho em
    # /painel/jukebox-ativo) e os gêneros viraram a lista única "Estilos do bar" (/painel/temas).
    # Este formulário NÃO mexe mais nessas 2 colunas (antes salvar aqui desligava o jukebox).
    conn = get_pubshow_db()
    conn.execute(
        '''UPDATE pubshow_businesses SET
           jukebox_hora_ini=?, jukebox_hora_fim=?, jukebox_fuso=?,
           mensagem_jukebox=?, aviso_jukebox=?, aviso_expira=?,
           limite_pedidos_hora=?, tipos_bloqueados=?, precos_custom=?,
           moderar_ok=?
           WHERE id=?''',
        (hora_ini, hora_fim, fuso,
         mensagem or None, aviso or None, aviso_expira,
         limite, json.dumps(bloqueados), json.dumps(precos),
         moderar_ok, b['id'])
    )
    try:   # 🎉 à parte: banco sem a coluna (migração falhou) não derruba o salvar dos Ajustes
        conn.execute('UPDATE pubshow_businesses SET parab_plateia=? WHERE id=?', (plateia, b['id']))
    except sqlite3.Error as ex:
        log.warning('[PUBSHOW] 🎉 plateia: o interruptor não gravou (bar %s): %s', b['id'], ex)
    conn.commit(); conn.close()
    if _xhr():   # Lote D C (16/10/26): salva sozinho; devolve o que gravou (preço cortado no teto, por ex.)
        return jsonify({'ok': True, 'precos': precos})
    return redirect('/pubshow/painel?aba=config')


@pubshow_bp.route('/painel/senha', methods=['POST'])
@pubshow_login_required
def painel_senha():
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    atual  = request.form.get('senha_atual', '')
    nova   = request.form.get('senha_nova', '')
    conf   = request.form.get('senha_conf', '')
    if not check_password_hash(b['password_hash'], atual):
        return redirect('/pubshow/painel?aba=conta&erro=senha_errada')
    if len(nova) < 6:
        return redirect('/pubshow/painel?aba=conta&erro=senha_curta')
    if nova != conf:
        return redirect('/pubshow/painel?aba=conta&erro=senha_diferente')
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET password_hash=? WHERE id=?',
                 (generate_password_hash(nova), b['id']))
    conn.commit(); conn.close()
    _avisar_senha_trocada(b)
    return redirect('/pubshow/painel?aba=conta&ok=senha')


@pubshow_bp.route('/painel/relatorio')
@pubshow_login_required
def painel_relatorio():
    import json
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    conn = get_pubshow_db()

    # Dinheiro (15/10/26): a MESMA soma do painel — só pagamento confirmado; casa = sem gorjeta.
    # Semana = últimos 7 dias de Brasília (igual ao painel). As contagens de pedidos (tipos,
    # músicas, horários) seguem contando pedidos, pagos ou grátis.
    _hoje_d = _hoje_brt()
    _ini_mes = _hoje_d.replace(day=1)
    _fim_mes_ant = _ini_mes - timedelta(days=1)
    receita_hoje   = somar_pagos(conn, b['id'], _hoje_d, _hoje_d, 'casa')['total']
    receita_semana = somar_pagos(conn, b['id'], _hoje_d - timedelta(days=6), _hoje_d, 'casa')['total']
    _mes           = somar_pagos(conn, b['id'], _ini_mes, _hoje_d, 'casa')
    receita_mes    = _mes['total']
    receita_total  = somar_pagos(conn, b['id'], conta='casa')['total']

    # Top tipos pedidos (último mês) — contagem de pedidos; a receita vem da soma única
    # 27/10/26 (D6): as contagens do relatório nunca veem o Donate para o sistema (status 'sistema')
    _rec_tipo = somar_pagos(conn, b['id'], _hoje_d - timedelta(days=29), _hoje_d, 'tudo', por='tipo')
    # 🎤 03/11/26 (V2a): com a env, o karaokê pago tem linha própria (não é música grátis) e a devolvida não conta
    _kpx = bool(_K.pix_bares())
    top_tipos = [dict(t, receita=_rec_tipo.get(t['tipo'], {}).get('total', 0.0)) for t in conn.execute(
        f'''SELECT {"CASE WHEN COALESCE(karaoke_pago,0)=1 THEN 'karaoke' ELSE tipo END AS tipo" if _kpx else "tipo"}, COUNT(*) n
           FROM pubshow_pedidos WHERE business_id=? AND status!="aguardando_pix" AND tipo<>"donate_sistema"
           AND created_at>=datetime("now", "-30 days"){" AND NOT (COALESCE(karaoke_pago,0)=1 AND status='recusado')" if _kpx else ""}
           GROUP BY {"1" if _kpx else "tipo"} ORDER BY n DESC''', (b['id'],)
    ).fetchall()]

    # Músicas mais pedidas (último mês — apenas pagas)
    top_musicas = conn.execute(
        '''SELECT titulo_pedido, COUNT(*) n FROM pubshow_pedidos
           WHERE business_id=? AND titulo_pedido IS NOT NULL AND status!="aguardando_pix"
           AND created_at>=datetime("now", "-30 days")
           GROUP BY titulo_pedido ORDER BY n DESC LIMIT 10''', (b['id'],)
    ).fetchall()

    # Pedidos por dia (últimos 14 dias): n = pedidos; r = dinheiro da casa (soma única)
    _n_dia = {r['dia']: r['n'] for r in conn.execute(
        '''SELECT date(created_at,"-3 hours") dia, COUNT(*) n
           FROM pubshow_pedidos WHERE business_id=? AND status!="aguardando_pix" AND tipo<>"donate_sistema"
           AND created_at>=datetime("now", "-14 days")
           GROUP BY dia ORDER BY dia''', (b['id'],)
    ).fetchall()}
    _rec_dia = somar_pagos(conn, b['id'], _hoje_d - timedelta(days=13), _hoje_d, 'casa', por='dia')
    por_dia = [{'dia': d, 'n': _n_dia.get(d, 0), 'r': _rec_dia.get(d, {}).get('total', 0.0)}
               for d in sorted(set(_n_dia) | set(_rec_dia))]

    # Pedidos por hora do dia — últimos 30 dias (horários de pico)
    por_hora_raw = conn.execute(
        '''SELECT CAST(strftime('%H', datetime(created_at, '-3 hours')) AS INTEGER) hora, COUNT(*) n
           FROM pubshow_pedidos WHERE business_id=? AND status!="aguardando_pix" AND tipo<>"donate_sistema"
           AND created_at>=datetime("now", "-30 days")
           GROUP BY hora ORDER BY hora''', (b['id'],)
    ).fetchall()
    # Normaliza para 0..23 com zeros nos horários sem pedido
    horas_dict = {row['hora']: row['n'] for row in por_hora_raw}
    por_hora = [{'hora': h, 'n': horas_dict.get(h, 0)} for h in range(24)]

    # Pedidos por dia da semana (0=Dom ... 6=Sáb) — últimos 30 dias
    por_weekday_raw = conn.execute(
        '''SELECT CAST(strftime('%w', datetime(created_at, '-3 hours')) AS INTEGER) wd, COUNT(*) n
           FROM pubshow_pedidos WHERE business_id=? AND status!="aguardando_pix" AND tipo<>"donate_sistema"
           AND created_at>=datetime("now", "-30 days")
           GROUP BY wd''', (b['id'],)
    ).fetchall()
    dias_semana = ['Dom','Seg','Ter','Qua','Qui','Sex','Sáb']
    wd_dict = {row['wd']: row['n'] for row in por_weekday_raw}
    por_weekday = [{'dia': dias_semana[i], 'n': wd_dict.get(i, 0)} for i in range(7)]

    # Total de pedidos do mês (contagem) e ticket médio dos PAGOS (música grátis não puxa pra baixo)
    mes_stats = conn.execute(
        '''SELECT COUNT(*) n
           FROM pubshow_pedidos WHERE business_id=? AND status!="aguardando_pix" AND tipo<>"donate_sistema"
           AND strftime("%Y-%m",datetime(created_at,"-3 hours"))=strftime("%Y-%m",date("now","-3 hours"))''',
        (b['id'],)
    ).fetchone()
    total_pedidos_mes = mes_stats['n'] if mes_stats else 0
    ticket_medio = round(_mes['total'] / _mes['n'], 2) if _mes['n'] else 0.0
    # 16/10/26 (C1-12): a conta fecha — momentos pagos, músicas grátis e gorjetas separados
    momentos_mes = _mes['n'] - _karaoke_cantadas_n(conn, b['id'], _ini_mes, _hoje_d)   # 🎤 V2a: karaokê não é momento
    gorjetas_mes = somar_pagos(conn, b['id'], _ini_mes, _hoje_d, 'gorjeta')['n']
    _phg = ','.join('?' * len(TIPOS_SEMPRE_GRATIS))
    musicas_mes = conn.execute(
        f'''SELECT COUNT(*) FROM pubshow_pedidos WHERE business_id=? AND tipo IN ({_phg})
            AND status NOT IN ("aguardando_pix","recusado"){" AND COALESCE(karaoke_pago,0)=0" if _kpx else ""}
            AND strftime("%Y-%m",datetime(created_at,"-3 hours"))=strftime("%Y-%m",date("now","-3 hours"))''',
        (b['id'], *TIPOS_SEMPRE_GRATIS)).fetchone()[0]

    # Receita mês anterior — mesmo critério do mês atual (antes somava gorjeta e recusado)
    receita_mes_anterior = somar_pagos(conn, b['id'], _fim_mes_ant.replace(day=1), _fim_mes_ant, 'casa')['total']

    # Projeção do mês (ritmo atual × dias restantes)
    import calendar as _cal
    _hoje = datetime.utcnow() - timedelta(hours=3)
    _dias_no_mes = _cal.monthrange(_hoje.year, _hoje.month)[1]
    _dia_atual = _hoje.day
    # 16/10/26 (C1-12): o ritmo conta só os dias em que o bar EXISTIA no mês, e com menos de 7 dias de
    # dados não tem projeção (1 dia de dados virava "Projeção R$ 10")
    _dias_dados = _dia_atual
    try:
        _cad = datetime.strptime((b['created_at'] or '')[:19], _FMT_UTC) - timedelta(hours=3)
        if (_cad.year, _cad.month) == (_hoje.year, _hoje.month):
            _dias_dados = _dia_atual - _cad.day + 1
    except Exception:
        pass
    if _dias_dados >= 7:
        projecao_mes = float(receita_mes) + float(receita_mes) / _dias_dados * (_dias_no_mes - _dia_atual)
    else:
        projecao_mes = 0

    # Melhor dia da semana e melhor hora
    melhor_wd = max(por_weekday, key=lambda x: x['n']) if por_weekday else None
    melhor_hora = max(por_hora, key=lambda x: x['n']) if por_hora else None

    conn.close()
    return render_template('pubshow/relatorio.html',
                           b=dict(b),
                           receita_hoje=float(receita_hoje),
                           receita_semana=float(receita_semana),
                           receita_mes=float(receita_mes),
                           receita_total=float(receita_total),
                           receita_mes_anterior=receita_mes_anterior,
                           total_pedidos_mes=total_pedidos_mes,
                           momentos_mes=momentos_mes, musicas_mes=musicas_mes, gorjetas_mes=gorjetas_mes,
                           ticket_medio=ticket_medio,
                           projecao_mes=projecao_mes,
                           melhor_wd=melhor_wd,
                           melhor_hora=melhor_hora,
                           top_tipos=top_tipos,
                           top_musicas=[dict(m) for m in top_musicas],
                           por_dia=por_dia,
                           por_hora=por_hora,
                           por_weekday=por_weekday,
                           tipos=(dict(TIPOS_PEDIDO, karaoke={'emoji': '🎤', 'nome': 'Karaokê'}) if _kpx else TIPOS_PEDIDO),
                           # '%B' saía em inglês no servidor ("October de 2026")
                           mes_atual=f'{_MESES_PT[_hoje.month - 1]} de {_hoje.year}'.capitalize())


@pubshow_bp.route('/painel/novo-qr', methods=['POST'])
@pubshow_login_required
def painel_novo_qr():
    """Gera novo jukebox_token — invalida QR codes antigos imediatamente."""
    b = _get_business()
    if not b: return redirect('/pubshow/entrar')
    # 15/10/26 (D4-10): só com "NOVO QR" digitado — um toque sem querer matava os QRs de todas as mesas
    if request.form.get('confirmar', '').strip().upper() != 'NOVO QR':
        return redirect('/pubshow/painel?aba=ajustes&erro=novo_qr')
    novo = _gerar_jukebox_token()
    conn = get_pubshow_db()
    conn.execute('UPDATE pubshow_businesses SET jukebox_token=? WHERE id=?', (novo, b['id']))
    conn.commit(); conn.close()
    _bump_tv_bar(b['id'])   # a TV mostra o QR novo (antes ficava com o velho até alguém recarregar)
    log.info('[PUBSHOW] Novo QR gerado para business_id=%s', b['id'])
    return redirect('/pubshow/painel/qrcode')


# ── MULTI-LOCAIS (plano Rede) ─────────────────────────────────────────────────

@pubshow_bp.route('/painel/rede')
@pubshow_login_required
def painel_rede():
    """Painel unificado para donos com múltiplos locais (plano Rede)."""
    if not _rede_ligada():   # Rede desligada no plano único (15/10/26): 404, dados ficam
        return 'Página não encontrada', 404
    b = _get_business()
    conn = get_pubshow_db()
    # Busca todas as filiais vinculadas a este dono
    filiais = [dict(f) for f in conn.execute(
        '''SELECT b.*,
           (SELECT COUNT(*) FROM pubshow_pedidos p WHERE p.business_id=b.id AND p.status="pendente") fila
           FROM pubshow_businesses b
           WHERE b.owner_business_id=? OR b.id=?
           ORDER BY b.nome''',
        (b['id'], b['id'])
    ).fetchall()]
    # receita de hoje = a mesma soma do painel de cada filial (15/10/26)
    _hoje = _hoje_brt()
    _rec = somar_pagos(conn, None, _hoje, _hoje, 'casa', por='bar')
    for f in filiais:
        f['receita_hoje'] = _rec.get(f['id'], {}).get('total', 0.0)
    conn.close()
    return render_template('pubshow/painel_rede.html',
                           b=dict(b),
                           filiais=filiais,
                           planos=PLANOS)


@pubshow_bp.route('/painel/rede/nova-filial', methods=['GET', 'POST'])
@pubshow_login_required
def painel_rede_nova_filial():
    """Cadastra uma nova unidade/filial vinculada ao dono atual (plano Rede)."""
    if not _rede_ligada():   # Rede desligada no plano único (15/10/26): 404, dados ficam
        return 'Página não encontrada', 404
    b = dict(_get_business())  # dict() para .get() funcionar abaixo
    erro = ''
    if request.method == 'POST':
        nome     = request.form.get('nome', '').strip()
        tipo     = request.form.get('tipo', 'bar')
        email    = request.form.get('email', '').strip().lower()
        telefone = request.form.get('telefone', '').strip()
        senha    = request.form.get('senha', '')
        if not all([nome, email, telefone, senha]):
            erro = 'Preencha todos os campos.'
        elif len(senha) < 6:
            erro = 'Senha mínima de 6 caracteres.'
        else:
            try:
                code   = _gerar_code()
                jtoken = _gerar_jukebox_token()
                trial  = (datetime.now() + timedelta(days=365 * 10)).isoformat()  # plano herdado do dono
                conn = get_pubshow_db()
                conn.execute(
                    '''INSERT INTO pubshow_businesses
                       (nome, tipo, email, telefone, cpf_cnpj, password_hash, code,
                        plano, plano_ativo, canal_atual, trial_ends, jukebox_token, owner_business_id)
                       VALUES (?,?,?,?,?,?,?,?,1,?,?,?,?)''',
                    (nome, tipo, email, telefone,
                     f'filial_{b["id"]}_{_gerar_code(6)}',  # CPF/CNPJ sintético
                     generate_password_hash(senha), code,
                     'bar', 'rock', trial, jtoken, b['id'])
                )
                conn.commit(); conn.close()
                log.info('[PUBSHOW-REDE] Nova filial criada por business_id=%s: %s', b['id'], nome)
                return redirect('/pubshow/painel/rede?ok=filial')
            except Exception as ex:
                if 'UNIQUE' in str(ex):
                    erro = 'Este e-mail já está cadastrado.'
                else:
                    erro = f'Erro ao cadastrar filial: {ex}'
    return render_template('pubshow/painel_rede_nova.html',
                           b=dict(b), erro=erro, tipos=TIPOS_ESTABELECIMENTO)


# ── ADMIN MASTER ──────────────────────────────────────────────────────────────

_ADMIN_MAX_GLOBAL = 10


@pubshow_bp.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    erro = ''
    if request.method == 'POST':
        _chave = 'admin_ip:' + _ip_real()
        # + teto GLOBAL (15/10/26): o IP vem de cabeçalho; quem chama a origem direto troca a cada
        # tentativa. 10 erros em 15 min no total travam o admin pra todos (o /saas-admin segue).
        if _rl_bloqueado(_chave) or _rl_bloqueado('admin_global', max_n=_ADMIN_MAX_GLOBAL):
            return render_template('pubshow/admin_login.html', erro=_RL_MSG), 429
        senha = request.form.get('senha', '')
        admin_pass = os.environ.get('PUBSHOW_ADMIN_PASS', '')
        if admin_pass and hmac.compare_digest(senha.encode(), admin_pass.encode()):
            session['pubshow_admin'] = True
            return redirect('/pubshow/admin')
        _rl_falhou(_chave, 'admin_global')
        erro = 'Senha incorreta.'
    return render_template('pubshow/admin_login.html', erro=erro)


@pubshow_bp.route('/admin/logout')
def admin_logout():
    session.pop('pubshow_admin', None)
    return redirect('/pubshow/admin/login')


@pubshow_bp.route('/admin')
@_admin_required
def admin_dashboard():
    conn = get_pubshow_db()
    bars = [dict(r) for r in conn.execute(
        '''SELECT b.*,
           (SELECT COUNT(*) FROM pubshow_pedidos p WHERE p.business_id=b.id) total_pedidos,
           (SELECT COUNT(*) FROM pubshow_pedidos p WHERE p.business_id=b.id AND p.status="pendente") fila_atual
           FROM pubshow_businesses b ORDER BY b.created_at DESC'''
    ).fetchall()]
    # Receita Jukebox = a mesma soma do painel (15/10/26): só pago confirmado, casa sem gorjeta
    _rec = somar_pagos(conn, None, conta='casa', por='bar')
    for _b in bars:
        _b['total_receita'] = _rec.get(_b['id'], {}).get('total', 0.0)
    total_videos = conn.execute('SELECT COUNT(*) FROM pubshow_videos WHERE ativo=1').fetchone()[0]
    total_pedidos_hoje = conn.execute(
        '''SELECT COUNT(*) FROM pubshow_pedidos
           WHERE date(created_at,'-3 hours')=date("now","-3 hours")'''
    ).fetchone()[0]
    _hoje = _hoje_brt()
    receita_hoje = somar_pagos(conn, None, _hoje, _hoje, 'casa')['total']
    # Emails pendentes de enviar
    emails_pendentes = conn.execute(
        '''SELECT COUNT(*) FROM pubshow_email_queue
           WHERE sent_at IS NULL AND scheduled_at <= ?''',
        (datetime.now().isoformat(),)
    ).fetchone()[0]
    emails_total = conn.execute('SELECT COUNT(*) FROM pubshow_email_queue').fetchone()[0]
    # 16/10/26 (crítico C3): PIX PAGO e recusado pelo gerente = dinheiro do cliente parado na conta do
    # PubShow, fora de toda soma. Lista pra devolver (até ter o estorno automático).
    pix_a_devolver = [dict(r) for r in conn.execute(
        # 🎤 03/11/26 (V2a): com a env PIX, a linha traz a marca do karaokê (selo, motivo e o "Já devolvi")
        f'''SELECT p.id, p.business_id, b.nome AS bar_nome, p.tipo, p.nome_cliente, p.valor, p.valor_cobrado,
                  p.pago_em, p.asaas_payment_id, p.efi_txid{", p.karaoke_pago, p.karaoke_pulado" if _K.pix_bares() else ""}
           FROM pubshow_pedidos p JOIN pubshow_businesses b ON b.id = p.business_id
           WHERE p.status='recusado' AND p.pago_em IS NOT NULL AND p.estornado_em IS NULL
             AND NOT (p.tipo IN ('garcom','cantada') AND COALESCE(p.karaoke_pulado,0)=2)   -- 🙋 L1 + 😏 L2: o bar devolve no balcão
           ORDER BY p.pago_em DESC LIMIT 100''').fetchall()]
    _espera_ok = set()   # 💸 05/11/26: devolução que espera o clique no saas-admin: a linha não diz "o robô devolve sozinho"
    if pix_a_devolver and _efi_ligado():
        # Lote C (16/10/26): o PIX Efí que o robô já está devolvendo (ou devolveu) não é "a devolver na mão".
        # A devolução recusada pela Efí (devolver_erro) continua aqui e no card "devoluções travadas" do saas-admin.
        try:
            _cx = _pp_conn()
            _auto = {r[0] for r in _cx.execute("SELECT pedido_id FROM pubshow_pay_cobrancas "
                                               "WHERE status IN ('devolvendo','devolvida')")}
            _espera_ok = {r[0] for r in _cx.execute("SELECT pedido_id FROM pubshow_pay_cobrancas WHERE dev_aprovacao='pendente'")}
            _cx.close()
            pix_a_devolver = [p for p in pix_a_devolver if p['id'] not in _auto]
        except Exception as ex:
            log.warning('[PUBSHOW] admin: devoluções Efí não lidas: %s', ex)
    # VCa-05 (16/10/26): o texto do card depende do gateway do PEDIDO. Pedido com cobrança Efí não se estorna
    # no Asaas. Só SQL (a tabela pode nem existir): no modo asaas o pubshow_pay continua sem ser chamado.
    _efi_ped = set()
    if pix_a_devolver and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                       "AND name='pubshow_pay_cobrancas'").fetchone():
        _ids = [p['id'] for p in pix_a_devolver]
        _efi_rows = {r[0]: (r[1], r[2]) for r in conn.execute(
            f"SELECT pedido_id, status, estornar FROM pubshow_pay_cobrancas WHERE pedido_id IN ({','.join('?' * len(_ids))})",
            _ids)}
        _efi_st = {k: v[0] for k, v in _efi_rows.items()}
        # já devolvido/devolvendo pela Efí não é "a devolver" (também depois de um rollback pro asaas)
        pix_a_devolver = [p for p in pix_a_devolver if _efi_st.get(p['id']) not in ('devolvendo', 'devolvida')]
        _efi_ped = set(_efi_st)
        # 🎤 03/11/26 (V2a): linha paga com a devolução NEGADA no saas-admin: o PIX fica como pago, não é "a devolver"
        if _K.pix_bares() and any(p.get('karaoke_pago') for p in pix_a_devolver):
            try:
                _neg = {r[0] for r in conn.execute("SELECT pedido_id FROM pubshow_pay_cobrancas "
                                                   "WHERE dev_aprovacao LIKE 'negada%'")}
                pix_a_devolver = [p for p in pix_a_devolver if not (p.get('karaoke_pago') and p['id'] in _neg)]
            except Exception as ex:
                log.warning('[PUBSHOW] admin: devoluções negadas não lidas: %s', ex)
    for p in pix_a_devolver:
        p['efi'] = p['id'] in _efi_ped
        # CC3 R3 (16/10/26): o texto do card sai do status REAL da cobrança Efí (não só do gateway)
        if p['efi']:
            p['efi_status'], p['efi_marcado'] = _efi_rows[p['id']][0], bool(_efi_rows[p['id']][1])
            p['efi_espera_ok'] = p['id'] in _espera_ok
        if p.get('karaoke_pago'):
            p['karaoke_motivo'] = _K.MOTIVO_PULADO.get(int(p.get('karaoke_pulado') or 0), 'karaokê')
    _garc = _garcom_contador(conn)   # 🙋 29/11/26: o contador do garçom de cada bar
    conn.close()
    for _b in bars:
        _b['_garcom'] = _garc.get(_b['id'], _GARCOM_ZERO)
    # Lote D A3 (16/10/26): pausa de 60 dias (só bar com a Efí ligada) — o admin vê quem está pausado ou perto disso
    # e reativa com 1 botão. No modo Asaas nada disso é lido (o pubshow_pay não é chamado).
    for _b in bars:
        _pz = _efi_pausa(_b) if _efi_ligado() else None
        _b['_pausa'] = _pz if (_pz and (_pz['pausado'] or _pz['aviso'])) else None
    return render_template('pubshow/admin.html',
                           pix_a_devolver=pix_a_devolver,
                           # 🎤 03/11/26 (V2a): o "Já devolvi" (só existe em linha paga do karaokê)
                           admin_csrf=(_admin_csrf_token() if any(p.get('karaoke_pago') for p in pix_a_devolver) else ''),
                           efi_robo=_efi_ligado(),   # VCa-05: o robô Efí só roda com PUBSHOW_GATEWAY=efi
                           bars=[dict(b) for b in bars],
                           total_videos=total_videos,
                           total_pedidos_hoje=total_pedidos_hoje,
                           receita_hoje=receita_hoje,
                           emails_pendentes=emails_pendentes,
                           emails_total=emails_total,
                           canais=CANAIS, planos=PLANOS,
                           # 🔎 26/10/26: a busca livre (API oficial) gastou quanto da cota de hoje
                           busca_hoje=_busca_cota_hoje(), busca_teto=_busca_teto(),
                           busca_vivo=_busca_vivo_resumo(),   # 28/10/26 (B8): acervo vivo + buscas só do local hoje
                           busca_chave=bool((os.environ.get('YOUTUBE_API_KEY') or '').strip()),
                           now=datetime.now().isoformat())


_NIVEL_MSGS = {
    'ok':            ('ok', '✅ Plano salvo. A mensalidade e a assinatura não mudaram.'),
    'sem_efi':       ('erro', f"⚠️ O {NIVEIS['zero']['nome']} só vale em bar que vende pela Efí: põe o código em PUBSHOW_EFI_BARES (e no karaokê, "
                              'se tiver) antes.'),
    'sem_efi_vip':   ('erro', f"⚠️ O {NIVEIS['vip']['nome']} só vale em bar que vende pela Efí (no Asaas a tarifa do PIX come a parte "
                              'do app): põe o código em PUBSHOW_EFI_BARES (e no karaokê, se tiver) antes.'),
    'sem_efi_plano': ('erro', f"⚠️ O {NIVEIS['basico']['nome']} só vale em bar que vende pela Efí (o PIX do PubShow é sempre pela "
                              'Efí): põe o código em PUBSHOW_EFI_BARES (e no karaokê, se tiver) antes.'),
    'invalido':      ('erro', 'Plano inválido. Nada mudou.'),
    'mens_ok':       ('ok', '✅ Mensalidade salva. Agora atualize o valor da assinatura no Asaas (nunca cancele a assinatura).'),
    'mens_invalida': ('erro', 'Valor inválido (de R$ 1 a R$ 1.000). Nada mudou.'),
}


def _admin_nivel_ctx(b):
    """💎 23/11/26 (planos): o card "Plano do bar" do admin. Erro aqui nunca derruba a tela."""
    try:
        n = _nivel_do_bar(b)
        _ass = _tem_assinatura_ativa(b['id'])
        return {'niveis': NIVEIS, 'niveis_ordem': NIVEIS_ORDEM, 'nivel': n, 'nivel_rotulo': nivel_txt(b),
                'rota_efi': _rota_efi(b), 'tem_ass_ativa': _ass,
                'mensal_fmt': _plano_do_bar(b)['preco_fmt'],
                # o Zero com assinatura ativa no Asaas: cancelar LÁ (o Zero não tem mensalidade; o webhook não fecha ele)
                'zero_com_ass': bool(n == 'zero' and _ass),
                'nivel_msg': _NIVEL_MSGS.get(request.args.get('nivel_msg', ''))}
    except Exception as ex:
        log.warning('[PUBSHOW] 💎 plano do bar %s no admin: %s', b.get('id'), ex)
        return {'niveis': NIVEIS, 'niveis_ordem': NIVEIS_ORDEM, 'nivel': None, 'nivel_rotulo': '', 'rota_efi': None,
                'tem_ass_ativa': False, 'mensal_fmt': '', 'zero_com_ass': False, 'nivel_msg': None}


def _garcom_contador(conn, bid=None):
    """🙋 29/11/26 (Diogo: "contador de uso por bar no SaaS Admin"): {business_id: {'hoje', 'd7', 'd30', 'total'}} das
    chamadas de garçom PAGAS (o pedido 'garcom' que o PIX confirmou: os status pagos do pubshow_db, o mesmo que a TV
    recebe). Lê o que já é gravado (pubshow_pedidos), nada novo no banco. Hoje = o dia de Brasília. Erro = {}."""
    try:
        from pubshow_db import STATUS_PAGOS as _SP
        _ph = ','.join('?' * len(_SP))
        sql = (f"SELECT business_id, "
               f"SUM(CASE WHEN date(created_at,'-3 hours') = date('now','-3 hours') THEN 1 ELSE 0 END), "
               f"SUM(CASE WHEN created_at >= datetime('now','-7 days') THEN 1 ELSE 0 END), "
               f"SUM(CASE WHEN created_at >= datetime('now','-30 days') THEN 1 ELSE 0 END), COUNT(*) "
               f"FROM pubshow_pedidos WHERE tipo='garcom' AND status IN ({_ph})"
               + (' AND business_id=?' if bid is not None else '') + ' GROUP BY business_id')
        args = list(_SP) + ([int(bid)] if bid is not None else [])
        return {r[0]: {'hoje': r[1] or 0, 'd7': r[2] or 0, 'd30': r[3] or 0, 'total': r[4] or 0}
                for r in conn.execute(sql, args).fetchall()}
    except Exception as ex:
        log.warning('[PUBSHOW] 🙋 contador do garçom: %s', ex)
        return {}


_GARCOM_ZERO = {'hoje': 0, 'd7': 0, 'd30': 0, 'total': 0}


@pubshow_bp.route('/admin/bar/<int:bid>')
@_admin_required
def admin_bar(bid):
    import json as _json
    conn = get_pubshow_db()
    b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
    if not b:
        conn.close(); return redirect('/pubshow/admin')
    pedidos = conn.execute(
        '''SELECT * FROM pubshow_pedidos WHERE business_id=?
           ORDER BY created_at DESC LIMIT 50''', (bid,)
    ).fetchall()
    ass = conn.execute(
        'SELECT * FROM pubshow_assinaturas WHERE business_id=?', (bid,)
    ).fetchone()
    garcom_n = _garcom_contador(conn, bid).get(bid, _GARCOM_ZERO)   # 🙋 29/11/26: o contador do garçom
    conn.close()
    try:
        anuncios_list = _json.loads(b['anuncios_json'] or '[]')
    except Exception:
        anuncios_list = []
    return render_template('pubshow/admin_bar.html',
                           b=dict(b), pedidos=[dict(p) for p in pedidos],
                           # Lote D A3 (16/10/26): estado da pausa de 60 dias (só com a Efí ligada pro bar)
                           pausa=(_efi_pausa(dict(b)) if _efi_ligado() else None),
                           ass=dict(ass) if ass else None,
                           canais=CANAIS, planos=PLANOS, tipos=TIPOS_PEDIDO,
                           asaas_ativo=bool(os.environ.get('ASAAS_API_KEY')),
                           anuncios_list=anuncios_list, garcom_n=garcom_n,
                           fotos_tv=_fotos_tv(b),   # 📸 10/12/26: (ligadas?, [urls]) do cartão das fotos na TV
                           **_admin_nivel_ctx(dict(b)))   # 💎 23/11/26: o plano do bar e a mensalidade


# ── 💸 REPASSES MANUAIS (16/10/26; junção 17/10/26: + PIX da ponte Efí) ─────────────────────────────────────
# Sem split ligado: todo PIX do jukebox cai na conta do Diogo — no Asaas, ou na conta Efí da RifaJá (ponte Efí,
# bares de PUBSHOW_EFI_BARES) — e ele repassa ao bar toda segunda, em 2 valores: BAR (momentos) e GORJETA (equipe).
# Bar no SPLIT (PUBSHOW_GATEWAY=efi) não entra aqui: a parte dele já cai na conta Efí dele na hora.
#
# "PAGO" aqui = pago DE VERDADE pelo gateway, com PROVA:
#   - cobrança no gateway (asaas_payment_id OU efi_txid) E pago_em preenchido E status liberado;
#   - E a prova: pago_em gravado por uma CONFIRMAÇÃO (webhook do Asaas, consulta da Efí, "PIX caiu" do admin: nesses o
#     pix_conferido fica vazio) OU a conferência no gateway (pix_conferido = RECEIVED/CONFIRMED/EFI:CONCLUIDA).
#     O boot da versão grande preenche o histórico (pago_em vazio) confiando no STATUS e marca pix_conferido='HISTORICO':
#     o status sozinho não prova pagamento (rotas antigas do painel/TV mudavam status de QR não pago). Esses só contam
#     depois de conferidos no gateway (_repasse_conferir: GET /payments/{id} no Asaas, GET /v2/cob/{txid} na Efí).
# Status que entra no devido: 'pendente', 'exibido', 'dispensado'. 'aguardando_ok' (pago, gerente ainda não decidiu)
# fica À PARTE ("em moderação"). 'aguardando_pix' e 'recusado' NUNCA contam.
# Pedido pago SEM cobrança no gateway (PIX manual na chave do bar / "já paguei") não passou pela conta do Diogo:
# aparece à parte, "conferir à mão", sem somar.
_REPASSE_STATUS_DEVIDO = ('pendente', 'exibido', 'dispensado')
_REPASSE_STATUS_PAGO = ('pendente', 'aguardando_ok', 'exibido', 'dispensado')   # "parece pago"
_ASAAS_STATUS_PAGO = ('RECEIVED', 'CONFIRMED')   # PIX caiu (RECEIVED_IN_CASH = baixa manual, sem dinheiro no Asaas)
_BRT_OFFSET = timedelta(hours=-3)   # Brasília (sem horário de verão desde 2019); o banco grava UTC
_TEM_ASAAS = "TRIM(COALESCE(asaas_payment_id,''))<>''"
_TEM_EFI = "TRIM(COALESCE(efi_txid,''))<>''"
# 🙋 16/11/26 (L1, Diogo: "o bar devolve na hora em espécie"): o PIX 'recusado' que o BAR devolveu em dinheiro (o dono
# marca no painel, painel_garcom_devolvi) entra no DEVIDO do repasse com 100% do que o cliente pagou (valor_cobrado) e 0
# pro app: o dinheiro está na conta do PubShow e o bar pagou do bolso. Caixa do bar e margem do app não mudam
_SQL_DEV_DINHEIRO = "TRIM(COALESCE(devolvido_dinheiro_em,''))<>''"
_SQL_VALOR_REPASSE = f"(CASE WHEN {_SQL_DEV_DINHEIRO} THEN COALESCE(valor_cobrado, valor) ELSE valor END)"


def _brl(v):
    """1234.5 → 'R$ 1.234,50'."""
    try:
        v = float(v or 0)
    except Exception:
        v = 0.0
    s = f'{abs(v):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return ('-R$ ' if v < 0 else 'R$ ') + s


def _utc_agora():
    from datetime import timezone as _tz
    return datetime.now(_tz.utc).replace(tzinfo=None, microsecond=0)


def _utc_txt(dt):
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def _repasse_brt(s, fmt='%d/%m %H:%M'):
    """'2026-10-20 15:00:00' (UTC do banco) → '20/10 12:00' (Brasília)."""
    try:
        dt = datetime.strptime(str(s)[:19].replace('T', ' '), '%Y-%m-%d %H:%M:%S')
        return (dt + _BRT_OFFSET).strftime(fmt)
    except Exception:
        return str(s or '')


def _repasse_semanas(agora_utc):
    """Fronteiras da semana de Brasília (segunda 00:00 BRT), devolvidas em UTC.
    → (ini_semana_passada_utc, ini_esta_semana_utc, segunda_brt)."""
    agora_brt = agora_utc + _BRT_OFFSET
    seg_brt = datetime(agora_brt.year, agora_brt.month, agora_brt.day) - timedelta(days=agora_brt.weekday())
    ini_esta = seg_brt - _BRT_OFFSET          # 00:00 BRT = 03:00 UTC
    return ini_esta - timedelta(days=7), ini_esta, seg_brt


def _repasse_where_pago(statuses=_REPASSE_STATUS_DEVIDO):
    """Pago COM prova (ver o cabeçalho): cobrança no gateway + pago_em de uma confirmação ou conferido no gateway.
    🙋 16/11/26 (L1): só no DEVIDO (os status padrão) entra também o 'recusado' devolvido em dinheiro pelo bar, e o 🙋
    ainda 'pendente' fica fora (pode vencer e voltar pro cliente no balcão): entra só exibido ou devolvido em dinheiro."""
    st = ','.join('?' * len(statuses))
    _devido = tuple(statuses) == _REPASSE_STATUS_DEVIDO
    _dev = f" OR (status='recusado' AND {_SQL_DEV_DINHEIRO})" if _devido else ''
    _sem_gp = " AND NOT (tipo='garcom' AND status='pendente')" if _devido else ''
    pagos = ','.join('?' * len(_ASAAS_STATUS_PAGO))
    return (f"({_TEM_ASAAS} OR {_TEM_EFI}) "
            f"AND TRIM(COALESCE(pago_em,''))<>'' "
            f"AND (pix_conferido IS NULL OR pix_conferido IN ({pagos}, 'EFI:CONCLUIDA')) "
            f"AND (status IN ({st}){_dev}){_sem_gp} AND COALESCE(valor,0) > 0"), list(_ASAAS_STATUS_PAGO) + list(statuses)


def _repasse_somar(conn, extra_sql, extra_params, statuses=_REPASSE_STATUS_DEVIDO):
    """{business_id: {bar, bar_n, gorj, gorj_n, asaas, efi}} dos pedidos pagos com prova (+ filtro extra).
    asaas/efi = quanto do total (bar + gorjeta) está em cada conta do Diogo."""
    w, wp = _repasse_where_pago(statuses)
    eq = ','.join('?' * len(TIPOS_EQUIPE))
    rows = conn.execute(
        f'''SELECT business_id,
               COALESCE(SUM(CASE WHEN tipo IN ({eq}) THEN 0 ELSE {_SQL_VALOR_REPASSE} END),0) AS bar,
               COALESCE(SUM(CASE WHEN tipo IN ({eq}) THEN 0 ELSE 1 END),0)     AS bar_n,
               COALESCE(SUM(CASE WHEN tipo IN ({eq}) THEN {_SQL_VALOR_REPASSE} ELSE 0 END),0) AS gorj,
               COALESCE(SUM(CASE WHEN tipo IN ({eq}) THEN 1 ELSE 0 END),0)     AS gorj_n,
               COALESCE(SUM(CASE WHEN {_TEM_EFI} THEN {_SQL_VALOR_REPASSE} ELSE 0 END),0)     AS efi,
               COALESCE(SUM(CASE WHEN {_SQL_DEV_DINHEIRO} THEN 1 ELSE 0 END),0) AS dev_n,
               COALESCE(SUM(CASE WHEN {_SQL_DEV_DINHEIRO} THEN {_SQL_VALOR_REPASSE} ELSE 0 END),0) AS dev,
               COALESCE(MAX(id),0) AS max_id
            FROM pubshow_pedidos WHERE {w} {extra_sql} GROUP BY business_id''',
        list(TIPOS_EQUIPE) * 4 + wp + list(extra_params)
    ).fetchall()
    out = {}
    for r in rows:
        bar, gorj, efi = round(float(r['bar']), 2), round(float(r['gorj']), 2), round(float(r['efi']), 2)
        out[r['business_id']] = {'bar': bar, 'bar_n': int(r['bar_n']), 'gorj': gorj, 'gorj_n': int(r['gorj_n']),
                                 'efi': efi, 'asaas': round(bar + gorj - efi, 2), 'max_id': int(r['max_id']),
                                 # 🙋 16/11/26 (L1): os devolvidos no balcão (já somados no bar), pra conferir à parte
                                 'dev_n': int(r['dev_n']), 'dev': round(float(r['dev']), 2)}
    return out


def _karaoke_no_repasse(conn, bid=None, agora_utc=None):
    """🎤 04/11/26 (Diogo: "faz uma somatorio do karaoke separado [...] assim posso pagar corretamente"): SÓ MOSTRA, não entra
    em conta nenhuma. {business_id: {valor, n}} do que o bar ainda tem a receber de karaokê: o MESMO filtro do devido de
    _repasses_calcular, mais karaoke_pago=1, então zera quando o repasse é marcado. Env vazia: nenhum SQL. Erro: {} com log."""
    if not _K.pix_bares():
        return {}
    try:
        w, wp = _repasse_where_pago()
        params = wp + [_utc_txt(agora_utc or _utc_agora())] + ([bid] if bid is not None else [])
        rows = conn.execute(
            f'''SELECT business_id, COALESCE(SUM(valor),0) AS valor, COUNT(*) AS n FROM pubshow_pedidos
                WHERE {w} AND repasse_manual_id IS NULL AND datetime(created_at) <= datetime(?) AND karaoke_pago=1
                {'AND business_id=?' if bid is not None else ''} GROUP BY business_id''', params).fetchall()
        return {r['business_id']: {'valor': round(float(r['valor']), 2), 'n': int(r['n'])} for r in rows}
    except Exception as ex:
        log.warning('[PUBSHOW] soma do karaokê não lida: %s', ex)
        return {}


def _karaoke_vezes(n):
    return f"{n} {'vez' if n == 1 else 'vezes'} no palco"


_ROT_REPASSE = {'_balcao': '🙋 Devolvidos no balcão (100% do bar)', '_karaoke': '🎤 Karaokê',
                'pular_espera': '🎵 Música no PIX (⏩)'}


def _repasse_por_tipo(conn, extra_sql, extra_params):
    """💎 23/11/26 (planos): o repasse POR TIPO de pedido, em CENTAVOS inteiros, com o MESMO filtro do _repasse_somar (pago
    com prova + o extra). Cada linha soma o que FICOU gravado no pedido (valor = a parte do bar, valor_cobrado = o total):
    pedido antigo não muda com o plano novo. Grupos: 🙏 gorjeta (à parte: é da equipe), 🙋 devolvido no balcão (100% do
    bar), 🎤 karaokê (karaoke_pago; o que não cantou tem valor 0 e nem entra) e cada tipo.
    {business_id: {'linhas': [{tipo, nome, n, cobrado_cent, app_cent, bar_cent}], 'n', 'cobrado_cent', 'app_cent',
    'bar_cent', 'gorj_cent', 'gorj_n', 'pix_bar_cent'}}. pix_bar_cent = o PIX a fazer pro bar (sem a gorjeta)."""
    w, wp = _repasse_where_pago()
    cols = {r[1] for r in conn.execute('PRAGMA table_info(pubshow_pedidos)')}
    _kp = 'COALESCE(karaoke_pago,0)=1' if 'karaoke_pago' in cols else '0'
    _cob = 'COALESCE(valor_cobrado, valor)' if 'valor_cobrado' in cols else 'valor'
    eq = ','.join('?' * len(TIPOS_EQUIPE))
    grupo = (f"CASE WHEN tipo IN ({eq}) THEN '_gorjeta' WHEN {_SQL_DEV_DINHEIRO} THEN '_balcao' "
             f"WHEN {_kp} THEN '_karaoke' ELSE tipo END")
    rows = conn.execute(
        f'''SELECT business_id, {grupo} AS g, COUNT(*) AS n,
               COALESCE(SUM(CAST(ROUND({_cob} * 100) AS INTEGER)),0) AS cob,
               COALESCE(SUM(CAST(ROUND({_SQL_VALOR_REPASSE} * 100) AS INTEGER)),0) AS bar
            FROM pubshow_pedidos WHERE {w} {extra_sql} GROUP BY business_id, g''',
        list(TIPOS_EQUIPE) + wp + list(extra_params)).fetchall()
    ordem = {k: i for i, k in enumerate(TIPOS_PEDIDO)}
    out = {}
    for r in rows:
        d = out.setdefault(r['business_id'], {'linhas': [], 'n': 0, 'cobrado_cent': 0, 'app_cent': 0, 'bar_cent': 0,
                                               'gorj_cent': 0, 'gorj_n': 0, 'pix_bar_cent': 0})
        g, n, cob, bar = r['g'], int(r['n'] or 0), int(r['cob'] or 0), int(r['bar'] or 0)
        if g == '_gorjeta':
            d['gorj_cent'] += bar
            d['gorj_n'] += n
            continue
        t = TIPOS_PEDIDO.get(g) or {}
        nome = _ROT_REPASSE.get(g) or (t.get('emoji', '') + ' '
                                       + re.sub(r'\s*[^\w\s!?.,-]+$', '', t.get('nome') or g).strip()).strip()
        d['linhas'].append({'tipo': g, 'nome': nome, 'n': n, 'cobrado_cent': cob, 'bar_cent': bar, 'app_cent': cob - bar})
        d['n'] += n
        d['cobrado_cent'] += cob
        d['bar_cent'] += bar
        d['app_cent'] += cob - bar
    for d in out.values():
        d['pix_bar_cent'] = d['bar_cent']
        d['linhas'].sort(key=lambda x: (x['tipo'] == '_balcao', x['tipo'] == '_karaoke', ordem.get(x['tipo'], 99), x['tipo']))
    return out


def _planos_no_repasse(conn, bares, a, ini_p, ini_e):
    """💎 23/11/26 (planos): põe em cada bar da tela 💸 Repasses o rótulo do plano, a tabela por tipo (o devido e as 2
    semanas), o PIX a fazer pro bar (centavos) e se a soma por tipo bate com a soma de sempre. Erro = a tela de antes."""
    try:
        dev = _repasse_por_tipo(conn, 'AND repasse_manual_id IS NULL AND datetime(created_at) <= datetime(?)', [a])
        est = _repasse_por_tipo(conn, 'AND datetime(created_at) >= datetime(?) AND datetime(created_at) <= datetime(?)',
                                [_utc_txt(ini_e), a])
        pas = _repasse_por_tipo(conn, 'AND datetime(created_at) >= datetime(?) AND datetime(created_at) < datetime(?)',
                                [_utc_txt(ini_p), _utc_txt(ini_e)])
        linhas_b = {r['id']: dict(r) for r in conn.execute('SELECT * FROM pubshow_businesses').fetchall()}
    except Exception as ex:
        log.warning('[PUBSHOW] 💎 repasse por tipo não leu: %s', ex)
        dev, est, pas, linhas_b = {}, {}, {}, None
    for x in bares:
        _leg_bar = int(round(float(x['devido']['bar']) * 100))
        _leg_gorj = int(round(float(x['devido']['gorj']) * 100))
        if linhas_b is None:
            x.update(plano_txt='', tabela=None, tabela_esta=None, tabela_passada=None, pix_bar_cent=_leg_bar,
                     soma_ok=True)
            continue
        tb = dev.get(x['id'])
        x['plano_txt'] = nivel_txt(linhas_b.get(x['id']) or {})
        x['tabela'] = tb
        x['tabela_esta'], x['tabela_passada'] = est.get(x['id']), pas.get(x['id'])
        x['pix_bar_cent'] = tb['pix_bar_cent'] if tb else 0
        # o aviso vermelho: a soma por tipo (centavo por centavo) tem que dar a soma de sempre do bar e da gorjeta
        x['soma_ok'] = ((tb['bar_cent'] if tb else 0) == _leg_bar and (tb['gorj_cent'] if tb else 0) == _leg_gorj)


def _repasses_calcular(conn, agora_utc=None):
    """Tudo que a tela /admin/repasses mostra (sem os saldos)."""
    agora = agora_utc or _utc_agora()
    a = _utc_txt(agora)
    ini_p, ini_e, seg_brt = _repasse_semanas(agora)
    # Devido = pago com prova, ainda não marcado por nenhum repasse (marca é por pedido)
    devido  = _repasse_somar(conn, 'AND repasse_manual_id IS NULL AND datetime(created_at) <= datetime(?)', [a])
    esta    = _repasse_somar(conn, 'AND datetime(created_at) >= datetime(?) AND datetime(created_at) <= datetime(?)',
                             [_utc_txt(ini_e), a])
    passada = _repasse_somar(conn, 'AND datetime(created_at) >= datetime(?) AND datetime(created_at) < datetime(?)',
                             [_utc_txt(ini_p), _utc_txt(ini_e)])
    # Pago mas o gerente ainda não decidiu (aguardando_ok): mostra, NÃO soma
    moder   = _repasse_somar(conn, 'AND repasse_manual_id IS NULL AND datetime(created_at) <= datetime(?)', [a],
                             statuses=('aguardando_ok',))
    ultimos = {r['business_id']: dict(r) for r in conn.execute(
        '''SELECT r.* FROM pubshow_repasses_manuais r
           JOIN (SELECT business_id, MAX(id) AS mid FROM pubshow_repasses_manuais GROUP BY business_id) u
             ON u.mid = r.id''').fetchall()}
    nomes = {r['id']: r['nome'] for r in conn.execute('SELECT id, nome FROM pubshow_businesses').fetchall()}
    zero = {'bar': 0.0, 'bar_n': 0, 'gorj': 0.0, 'gorj_n': 0, 'asaas': 0.0, 'efi': 0.0, 'max_id': 0}
    bares = []
    for bid in set(devido) | set(esta) | set(passada) | set(ultimos) | set(moder):
        d = devido.get(bid, zero)
        u = ultimos.get(bid)
        if u:
            u['ate_brt'] = _repasse_brt(u['ate_em'])
        bares.append({
            'id': bid, 'nome': nomes.get(bid) or f'Bar #{bid}',
            'devido': d, 'devido_total': round(d['bar'] + d['gorj'], 2),
            'esta': esta.get(bid, zero), 'passada': passada.get(bid, zero),
            'moderacao': moder.get(bid, zero),
            'ultimo': u,
        })
    _planos_no_repasse(conn, bares, a, ini_p, ini_e)   # 💎 23/11/26: plano, tabela por tipo e o PIX a fazer
    bares.sort(key=lambda x: (-x['devido_total'], (x['nome'] or '').lower()))
    total_bar  = round(sum(x['devido']['bar'] for x in bares), 2)
    total_gorj = round(sum(x['devido']['gorj'] for x in bares), 2)
    total_efi  = round(sum(x['devido']['efi'] for x in bares), 2)

    # À parte: pagos SEM cobrança no gateway (PIX manual na chave do bar / "já paguei") — NÃO somam
    st = ','.join('?' * len(_REPASSE_STATUS_PAGO))
    conferir = [dict(r) for r in conn.execute(
        f'''SELECT p.id, p.business_id, p.tipo, p.valor, p.status, p.nome_cliente, p.created_at,
                   b.nome AS bar_nome
            FROM pubshow_pedidos p LEFT JOIN pubshow_businesses b ON b.id = p.business_id
            WHERE TRIM(COALESCE(p.asaas_payment_id,''))='' AND TRIM(COALESCE(p.efi_txid,''))=''
              AND COALESCE(p.via_gateway,0)=0
              AND p.status IN ({st}) AND COALESCE(p.valor,0) > 0
              AND datetime(p.created_at) >= datetime(?, '-30 days')
            ORDER BY p.created_at DESC LIMIT 100''',
        list(_REPASSE_STATUS_PAGO) + [a]).fetchall()]
    for c in conferir:
        c['quando'] = _repasse_brt(c['created_at'])
        c['tipo_nome'] = TIPOS_PEDIDO.get(c['tipo'], {}).get('nome', c['tipo'])
        c['equipe'] = c['tipo'] in TIPOS_EQUIPE

    # À parte: status "de pago" + cobrança no gateway, mas SEM prova — não somam. Ou ainda não conferido (histórico
    # de antes da versão grande / confirmação perdida), ou o gateway disse que NÃO foi pago (QR abandonado).
    w_ok, wp_ok = _repasse_where_pago(_REPASSE_STATUS_PAGO)
    sem_prova = [dict(r) for r in conn.execute(
        f'''SELECT p.id, p.business_id, p.tipo, p.valor, p.status, p.created_at, p.pix_conferido,
                   ({_TEM_EFI.replace('efi_txid', 'p.efi_txid')}) AS eh_efi, b.nome AS bar_nome
            FROM pubshow_pedidos p LEFT JOIN pubshow_businesses b ON b.id = p.business_id
            WHERE ({_TEM_ASAAS.replace('asaas_payment_id', 'p.asaas_payment_id')}
                   OR {_TEM_EFI.replace('efi_txid', 'p.efi_txid')})
              AND p.repasse_manual_id IS NULL
              AND p.status IN ({st}) AND COALESCE(p.valor,0) > 0
              AND p.id NOT IN (SELECT id FROM pubshow_pedidos WHERE {w_ok})
            ORDER BY p.created_at DESC LIMIT 100''',
        list(_REPASSE_STATUS_PAGO) + wp_ok).fetchall()]
    for c in sem_prova:
        c['quando'] = _repasse_brt(c['created_at'])
        c['tipo_nome'] = TIPOS_PEDIDO.get(c['tipo'], {}).get('nome', c['tipo'])
        _ac = c['pix_conferido'] or ''
        c['pendente_conf'] = (not _ac) or _ac.startswith('ERRO') or _ac in ('HISTORICO', 'ADMIN')
        _onde = 'Efí' if c['eh_efi'] else 'Asaas'
        c['gateway_txt'] = (f'ainda não conferido na {_onde}' if c['pendente_conf']
                            else f'{_onde} diz: {_ac.replace("EFI:", "")}')

    _pend_bar = {}
    for c in sem_prova:
        if c['pendente_conf']:
            _pend_bar[c['business_id']] = _pend_bar.get(c['business_id'], 0) + 1
    for x in bares:
        x['pendente_conf_n'] = _pend_bar.get(x['id'], 0)   # crítico dinheiro C1: conferir antes de repassar
    historico = [dict(r) for r in conn.execute(
        '''SELECT r.*, b.nome AS bar_nome FROM pubshow_repasses_manuais r
           LEFT JOIN pubshow_businesses b ON b.id = r.business_id
           ORDER BY r.id DESC LIMIT 30''').fetchall()]
    for h in historico:
        h['ate_brt'] = _repasse_brt(h['ate_em'])

    return {
        'agora_brt': _repasse_brt(a, '%d/%m %H:%M'),
        'seg_brt': seg_brt.strftime('%d/%m'),
        'passada_ini': (seg_brt - timedelta(days=7)).strftime('%d/%m'),
        'passada_fim': (seg_brt - timedelta(days=1)).strftime('%d/%m'),
        'bares': bares,
        'total_bar': total_bar, 'total_gorj': total_gorj,
        'total_devido': round(total_bar + total_gorj, 2),
        'total_efi': total_efi, 'total_asaas': round(total_bar + total_gorj - total_efi, 2),
        'total_moderacao': round(sum(x['moderacao']['bar'] + x['moderacao']['gorj'] for x in bares), 2),
        'conferir': conferir, 'historico': historico, 'sem_prova': sem_prova,
        'sem_prova_pend': sum(1 for c in sem_prova if c['pendente_conf']),
    }


def _asaas_saldo():
    """Saldo da conta Asaas. GET /v3/finance/balance → {"balance": 5210.96}
    (docs.asaas.com, 'Recuperar saldo da conta'). None se não der pra ler."""
    if not os.environ.get('ASAAS_API_KEY'):
        return None
    try:
        r = _asaas_req('GET', '/finance/balance')
    except Exception as ex:
        r = {'error': str(ex)}
    bal = r.get('balance') if isinstance(r, dict) else None
    if isinstance(bal, (int, float)) and not isinstance(bal, bool):
        return round(float(bal), 2)
    log.warning('[PUBSHOW] Repasses: não consegui ler o saldo do Asaas: %s', str(r)[:200])
    return None


def _repasse_conferir(bid=None, limite=15):
    """Pedido com status "de pago" + cobrança no gateway mas SEM prova (pago_em vazio, ou o histórico preenchido no boot:
    pix_conferido='HISTORICO') → pergunta ao gateway: Asaas GET /payments/{id} (RECEIVED/CONFIRMED = pago); ponte
    Efí GET /v2/cob/{txid} pela conta Efí do PubShow (_efi_cli; CONCLUIDA e sem devolução = pago). Grava em pix_conferido
    (e pago_em, se pago). Falha de rede/erro → 'ERRO|<utc>', tenta de novo depois (o mais antigo primeiro).
    Retorna quantos conferiu. Só leitura nos gateways."""
    st = ','.join('?' * len(_REPASSE_STATUS_PAGO))
    filtro_bar = 'AND business_id=?' if bid is not None else ''
    # 🙋😏 17/11/26 (revisão A, M1): também o 'recusado' que o bar devolveu em dinheiro (🙋/😏 vencido): sem a
    # conferência, o liberado pelo "PIX caiu" do admin (ADMIN) nunca entrava no devido e o bar pagava do bolso
    conn = get_pubshow_db()
    try:
        rows = conn.execute(
            f'''SELECT id, asaas_payment_id, efi_txid FROM pubshow_pedidos
                WHERE ({_TEM_ASAAS} OR {_TEM_EFI})
                  AND ((TRIM(COALESCE(pago_em,''))='' AND pix_conferido IS NULL)
                       OR pix_conferido IN ('HISTORICO','ADMIN') OR pix_conferido LIKE 'ERRO%')
                  AND repasse_manual_id IS NULL
                  AND (status IN ({st}) OR (status='recusado' AND {_SQL_DEV_DINHEIRO})) AND COALESCE(valor,0) > 0 {filtro_bar}
                ORDER BY (CASE WHEN pix_conferido LIKE 'ERRO%' THEN 1 ELSE 0 END), pix_conferido, id
                LIMIT ?''',
            list(_REPASSE_STATUS_PAGO) + ([bid] if bid is not None else []) + [int(limite)]
        ).fetchall()
        feitos, erros_seguidos = 0, 0
        for r in rows:
            efi_tx = (r['efi_txid'] or '').strip()
            pay = (r['asaas_payment_id'] or '').strip()
            res = None
            if efi_tx:
                _cli = _efi_cli()
                if _cli is None:
                    continue
                try:
                    c = _cli.consultar(efi_tx)
                except Exception as ex:
                    c = {'erro': str(ex)[:200]}
                if isinstance(c, dict) and not c.get('erro') and c.get('status'):
                    _dev = any(str(d.get('status') or '').upper() == 'DEVOLVIDO'
                               for p in (c.get('pix') or []) for d in (p.get('devolucoes') or []))
                    res = 'EFI:DEVOLVIDO' if _dev else f"EFI:{str(c['status']).strip().upper()[:30]}"
            else:
                if not os.environ.get('ASAAS_API_KEY'):
                    continue
                if not re.fullmatch(r'[A-Za-z0-9_-]{3,64}', pay):
                    conn.execute('UPDATE pubshow_pedidos SET pix_conferido=? WHERE id=?', ('ID_INVALIDO', r['id']))
                    conn.commit()
                    continue
                try:
                    resp = _asaas_req('GET', f'/payments/{pay}')
                except Exception as ex:
                    resp = {'error': str(ex)}
                ast = resp.get('status') if isinstance(resp, dict) else None
                if isinstance(ast, str) and ast.strip():
                    res = ast.strip().upper()[:40]
                elif isinstance(resp, dict) and resp.get('errors'):
                    res = 'NAO_ACHADO'   # o Asaas respondeu que não existe: definitivo (não trava a fila da conferência)
            if res:
                erros_seguidos = 0
                if res in _ASAAS_STATUS_PAGO or res == 'EFI:CONCLUIDA':
                    conn.execute(
                        "UPDATE pubshow_pedidos SET pago_em=COALESCE(NULLIF(TRIM(pago_em),''), created_at, CURRENT_TIMESTAMP), "
                        "pix_conferido=? WHERE id=?", (res, r['id']))
                else:
                    conn.execute('UPDATE pubshow_pedidos SET pix_conferido=? WHERE id=?', (res, r['id']))
                feitos += 1
            else:
                erros_seguidos += 1
                conn.execute('UPDATE pubshow_pedidos SET pix_conferido=? WHERE id=?',
                             ('ERRO|' + _utc_txt(_utc_agora()), r['id']))
            conn.commit()
            if erros_seguidos >= 3:   # gateway fora / chave errada: não trava a tela
                log.warning('[PUBSHOW] Repasses: conferência no gateway parou (3 erros seguidos)')
                break
        return feitos
    except Exception as ex:
        log.error('[PUBSHOW] Repasses: conferência no gateway erro: %s', ex, exc_info=True)
        return 0
    finally:
        conn.close()


def _repasse_registrar(bid, obs='', agora_utc=None, ate_id=None, total_cent=None):
    """Grava 1 repasse do bar com o valor calculado AQUI (nunca o do formulário) e marca os pedidos que ele pagou.
    Crítico dinheiro C1 (17/10/26): só os pedidos que a TELA somou (id <= ate_id) e só se o total recalculado bater
    com o que a tela mostrou (total_cent); mudou (PIX novo, conferência achou mais) → 'mudou', nada gravado.
    Retorna {'codigo': ok|duplo|zero|bar|mudou|erro, ...}."""
    agora = agora_utc or _utc_agora()
    a = _utc_txt(agora)
    conn = get_pubshow_db()
    try:
        conn.execute('BEGIN IMMEDIATE')   # serializa cliques simultâneos
        if not conn.execute('SELECT 1 FROM pubshow_businesses WHERE id=?', (bid,)).fetchone():
            conn.rollback(); return {'codigo': 'bar'}
        # Clique duplo: outro repasse deste bar há menos de 60 s → ignora
        if conn.execute(
            "SELECT 1 FROM pubshow_repasses_manuais WHERE business_id=? "
            "AND datetime(criado_em) > datetime(?, '-60 seconds')", (bid, a)
        ).fetchone():
            conn.rollback(); return {'codigo': 'duplo'}
        w, wp = _repasse_where_pago()
        rows = conn.execute(
            f'''SELECT id, tipo, {_SQL_VALOR_REPASSE} AS valor FROM pubshow_pedidos
                WHERE business_id=? AND {w} AND repasse_manual_id IS NULL
                  AND datetime(created_at) <= datetime(?) AND id <= ?''',
            [bid] + wp + [a, int(ate_id) if ate_id is not None else 2 ** 62]
        ).fetchall()
        if not rows:
            conn.rollback(); return {'codigo': 'zero'}
        # 💎 23/11/26 (planos): a soma em CENTAVOS inteiros, linha por linha (a mesma conta da tabela por tipo)
        _vb = sum(int(round(float(r['valor'] or 0) * 100)) for r in rows if r['tipo'] not in TIPOS_EQUIPE)
        _vg = sum(int(round(float(r['valor'] or 0) * 100)) for r in rows if r['tipo'] in TIPOS_EQUIPE)
        vb, vg = _vb / 100, _vg / 100
        if total_cent is not None and _vb + _vg != int(total_cent):
            conn.rollback(); return {'codigo': 'mudou'}
        rid = conn.execute(
            '''INSERT INTO pubshow_repasses_manuais
               (business_id, valor_bar, valor_gorjeta, ate_em, criado_em, obs)
               VALUES (?,?,?,?,?,?)''',
            (bid, vb, vg, a, a, (obs or '').strip()[:300] or None)
        ).lastrowid
        ids = [r['id'] for r in rows]
        for i in range(0, len(ids), 500):
            parte = ids[i:i + 500]
            conn.execute(
                f"UPDATE pubshow_pedidos SET repasse_manual_id=? "
                f"WHERE repasse_manual_id IS NULL AND id IN ({','.join('?' * len(parte))})",
                [rid] + parte
            )
        conn.commit()
        log.info('[PUBSHOW] Repasse manual #%s bar=%s bar=%.2f gorjeta=%.2f (%d pedidos)', rid, bid, vb, vg, len(ids))
        return {'codigo': 'ok', 'id': rid, 'valor_bar': vb, 'valor_gorjeta': vg, 'n': len(ids)}
    except Exception as ex:
        try: conn.rollback()
        except Exception: pass
        log.error('[PUBSHOW] Repasse manual erro bar=%s: %s', bid, ex, exc_info=True)
        return {'codigo': 'erro'}
    finally:
        conn.close()


def _admin_csrf_token():
    t = session.get('pubshow_admin_csrf')
    if not t:
        t = secrets.token_urlsafe(24)
        session['pubshow_admin_csrf'] = t
    return t


def _admin_csrf_ok():
    import hmac as _hmac
    t = session.get('pubshow_admin_csrf') or ''
    f = request.form.get('csrf') or ''
    return bool(t) and _hmac.compare_digest(str(t), str(f))


_REPASSE_MSGS = {
    'ok':    ('ok',   '✅ Repasse registrado. O "devido" desse bar zerou.'),
    'duplo': ('aviso', '⏳ Esse bar acabou de ter um repasse registrado (menos de 1 min). Não gravei de novo.'),
    'zero':  ('aviso', 'Nada a repassar pra esse bar agora.'),
    'mudou': ('aviso', '⚠️ O valor desse bar mudou desde que a tela abriu (entrou PIX novo ou a conferência achou mais). '
                       'Nada foi gravado: confira o valor novo e repasse de novo.'),
    'bar':   ('erro', 'Bar não encontrado.'),
    'erro':  ('erro', 'Deu erro ao gravar o repasse. Nada foi gravado — tente de novo.'),
}


_REPASSE_CONF_LOCK = _threading.Lock()


def _repasse_conferir_fundo(limite=30):
    """Crítico operação M1 (17/10/26): confere no gateway numa thread (o gunicorn tem 1 worker: a tela de repasses
    consultando o Asaas 15-60x na própria requisição deixava o site inteiro parado). 1 por vez."""
    if not _REPASSE_CONF_LOCK.acquire(blocking=False):
        return False
    def _run():
        try:
            _repasse_conferir(limite=limite)
        finally:
            _REPASSE_CONF_LOCK.release()
    _threading.Thread(target=_run, daemon=True, name='pubshow-repasse-conferir').start()
    return True


@pubshow_bp.route('/admin/recusas')
@_admin_required
def admin_recusas():
    """🚫 15/12/26 (leva38): JSON, só pro admin: quantos pedidos o filtro de estilo barrou (_recusas_resumo).
    ?bar=<code ou id> filtra 1 bar (e usa o fuso dele); ?dias=7 (1 a 365). Não aparece pro bar nem pro cliente."""
    try:
        dias = max(1, min(int(request.args.get('dias') or 7), 365))
    except ValueError:
        dias = 7
    bar = (request.args.get('bar') or '').strip()
    conn = get_pubshow_db()
    try:
        bid = binfo = fuso = None
        if bar:
            r = conn.execute('SELECT id, nome, code, jukebox_fuso FROM pubshow_businesses '
                             'WHERE UPPER(code)=UPPER(?) OR CAST(id AS TEXT)=?', (bar, bar)).fetchone()
            if not r:
                return jsonify({'ok': False, 'erro': 'bar não encontrado', 'bar': bar}), 404
            fuso = _fuso_do_bar(r)
            bid, binfo = r['id'], {'id': r['id'], 'nome': r['nome'], 'code': r['code'], 'fuso': fuso}
        res = _recusas_resumo(conn, bid, dias, fuso)
    finally:
        conn.close()
    nota = ('created_at em UTC; hora_bar e por_noite no relógio do bar (sem fuso gravado, e na visão sem ?bar: Brasília); a '
            'noite vai das 08h às 07h59 do dia seguinte; dias = as últimas N noites, a de hoje inclusive. tipo: fora = "Aqui só toca" no pedido; so_gratis = pago recusado antes do PIX; erro = o '
            'filtro falhou e o pago fechou; busca = a busca inteira era de fora do estilo (o cliente viu o aviso): é o número '
            'que mais pesa, porque a busca esconde a música de fora antes do pedido. O mesmo celular na mesma música (ou busca) '
            'em 10 min conta 1; teto de 30 linhas por celular por hora. celulares = ids que o celular manda (sem id, o IP do '
            'Wi-Fi do bar junta mesas).')
    return jsonify({'ok': True, 'bar': binfo, 'nota': nota, **res})


@pubshow_bp.route('/admin/repasses')
@_admin_required
def admin_repasses():
    _repasse_conferir_fundo(limite=30)   # histórico/sem confirmação: pergunta ao gateway (em segundo plano)
    conn = get_pubshow_db()
    try:
        d = _repasses_calcular(conn)
        karaoke = _karaoke_no_repasse(conn)   # 🎤 04/11/26: só mostra
    finally:
        conn.close()
    saldo = _asaas_saldo()
    falta = None if saldo is None else round(max(0.0, d['total_asaas'] - saldo), 2)
    msg = _REPASSE_MSGS.get(request.args.get('msg', ''))
    return render_template('pubshow/admin_repasses.html', d=d, saldo=saldo, falta=falta,
                           brl=_brl, csrf=_admin_csrf_token(), msg=msg, karaoke=karaoke, karaoke_vezes=_karaoke_vezes)


@pubshow_bp.route('/admin/repasses/<int:bid>/repassei', methods=['POST'])
@_admin_required
def admin_repasse_registrar(bid):
    if not _admin_csrf_ok():
        return 'Sessão expirada — volte e recarregue a tela de repasses.', 403
    # 06/11/26: a tela simples do dinheiro dá baixa por aqui e volta pra ela. Só o valor exato: nunca URL do formulário
    para_dinheiro = request.form.get('volta') == 'dinheiro'
    # crítico dinheiro C1: nada de conferir aqui (mudaria o valor depois do PIX feito); grava o que a tela mostrou
    try:
        ate_id, total_cent = int(request.form.get('ate_id', '')), int(request.form.get('total_cent', ''))
    except (TypeError, ValueError):
        return redirect(f"/saas-admin/pubshow?msg=mudou#conta-{bid}" if para_dinheiro
                        else '/pubshow/admin/repasses?msg=mudou')
    res = _repasse_registrar(bid, request.form.get('obs', ''), ate_id=ate_id, total_cent=total_cent)
    if para_dinheiro:
        return redirect(f"/saas-admin/pubshow?msg={res['codigo']}#conta-{bid}")
    return redirect(f"/pubshow/admin/repasses?msg={res['codigo']}#bar-{bid}")


@pubshow_bp.route('/admin/bar/<int:bid>/acao', methods=['POST'])
@_admin_required
def admin_bar_acao(bid):
    acao = request.form.get('acao', '')
    conn = get_pubshow_db()
    if acao == 'ativar_plano':
        plano = request.form.get('plano', 'bar')
        plano = plano if plano in PLANOS else 'bar'   # plano único: nunca grava chave inválida (15/10/26)
        conn.execute('UPDATE pubshow_businesses SET plano=?, plano_ativo=1 WHERE id=?', (plano, bid))
    elif acao == 'definir_nivel':
        # 💎 23/11/26 (planos): o nível do bar. NUNCA mexe no plano_cent nem na assinatura (o Garage é VIP pagando R$ 79,90,
        # fundador). Zero só em bar que vende pela Efí (ponte ou split): sem ela os momentos do FREE não cobram. O Zero liga o
        # plano_ativo (não tem mensalidade); sair do Zero não desliga nada
        _nv = (request.form.get('nivel') or '').strip().lower()
        _bn = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
        if _bn is None or (_nv and _nv not in NIVEIS):
            _nivel_msg = 'invalido'
        elif _nv and _rota_efi(dict(_bn)) not in ('ponte', 'split'):
            # 💰 29/11/26 16h (Diogo: "o pagamento sempre será pelo Efí"): plano (FREE, Inicial, Premium) só em bar na Efí
            # (no Asaas a tarifa fixa do PIX come a parte do app no Premium: ⚡ 1,48, 😏/📣 1,73, 🍻 1,98). Tirar o plano
            # (voltar pra regra antiga) segue livre; o bar que já tem plano no Asaas não muda sozinho
            _nivel_msg = {'zero': 'sem_efi', 'vip': 'sem_efi_vip'}.get(_nv, 'sem_efi_plano')
        else:
            conn.execute('UPDATE pubshow_businesses SET nivel=? WHERE id=?', (_nv or None, bid))
            if _nv == 'zero':
                conn.execute('UPDATE pubshow_businesses SET plano_ativo=1 WHERE id=?', (bid,))
            _nivel_msg = 'ok'
            log.info('[PUBSHOW] 💎 nível do bar %s: %s', bid, _nv or 'regra antiga')
    elif acao == 'definir_mensalidade':
        # 💎 23/11/26 (planos): só o plano_cent (o que o painel mostra e o /assinar cobra de quem assina depois). A assinatura
        # que já existe no Asaas NÃO muda daqui: atualizar o valor lá, nunca cancelar a assinatura
        try:
            _mc = int(round(float((request.form.get('mensal') or '').replace('R$', '').replace(',', '.').strip()) * 100))
        except ValueError:
            _mc = -1
        if 100 <= _mc <= 100000:
            conn.execute('UPDATE pubshow_businesses SET plano_cent=? WHERE id=?', (_mc, bid))
            _nivel_msg = 'mens_ok'
            log.info('[PUBSHOW] 💎 mensalidade do bar %s: %s centavos', bid, _mc)
        else:
            _nivel_msg = 'mens_invalida'
    elif acao == 'desativar_plano':
        conn.execute('UPDATE pubshow_businesses SET plano_ativo=0, ativo_ate=NULL WHERE id=?', (bid,))
    elif acao == 'suspender':
        conn.execute('UPDATE pubshow_businesses SET suspenso=1 WHERE id=?', (bid,))
    elif acao == 'reativar':
        conn.execute('UPDATE pubshow_businesses SET suspenso=0 WHERE id=?', (bid,))
    elif acao == 'reativar_pausa' and _efi_ligado():
        # Lote D A3 (16/10/26): bar pausado por 60 dias sem momento pago → o relógio recomeça agora
        _cx = _pp_conn()
        try:
            pubshow_pay.reativar_pausa(_cx, bid, 'admin')
        finally:
            _cx.close()
        _bump_tv_bar(bid)   # a TV pausada volta na hora (também volta sozinha pelo /api/status)
    elif acao == 'novo_qr':
        novo = _gerar_jukebox_token()
        conn.execute('UPDATE pubshow_businesses SET jukebox_token=?, tv_version=? WHERE id=?',
                     (novo, str(int(_time.time() * 1000)), bid))   # a TV deste bar recarrega com o QR novo
    elif acao == 'toggle_jukebox':
        atual = conn.execute('SELECT jukebox_ativo FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()[0]
        conn.execute('UPDATE pubshow_businesses SET jukebox_ativo=? WHERE id=?', (0 if atual else 1, bid))
    elif acao == 'trocar_canal':
        canal = request.form.get('canal', 'rock')
        if canal in CANAIS:
            conn.execute('UPDATE pubshow_businesses SET canal_atual=? WHERE id=?', (canal, bid))
    elif acao == 'nota':
        nota = request.form.get('nota', '').strip()[:500]
        conn.execute('UPDATE pubshow_businesses SET notas_admin=? WHERE id=?', (nota, bid))
    elif acao == 'limpar_fila':
        # 25/10/26: o PAGO da fila vira 'recusado' (PIX a devolver, sem estorno); o grátis segue 'dispensado'
        _tirar_da_fila(conn, bid, motivo='Limpar fila do admin')
        # QR abandonado há mais de 2 h vira 'recusado' (some do painel do gerente)
        # Lote C (16/10/26): com a Efí, esses pedidos têm a cobrança cancelada (PIX que cair depois volta sozinho)
        _recusados_efi = [r[0] for r in conn.execute(
            "SELECT id FROM pubshow_pedidos WHERE business_id=? AND status='aguardando_pix' AND created_at < datetime('now','-2 hours')",
            (bid,))] if _efi_ligado() else []
        conn.execute(
            "UPDATE pubshow_pedidos SET status='recusado' WHERE business_id=? AND status='aguardando_pix' AND created_at < datetime('now','-2 hours')",
            (bid,)
        )
    elif acao == 'confirmar_pix':
        # suporte: webhook não chegou mas o PIX caiu no Asaas → libera na mão
        _pid = request.form.get('pedido_id', '')
        _da_efi = False
        if _pid.isdigit() and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                           "AND name='pubshow_pay_cobrancas'").fetchone():
            # Lote C (16/10/26): pedido da Efí só confirma pela Efí (tela/robô). Liberar na mão poria o momento na TV
            # sem dinheiro no livro-caixa — e, se o PIX caísse depois, o robô devolveria (momento de graça).
            # CC3 R2 (16/10/26): a trava é a EXISTÊNCIA da cobrança Efí (só SQL), não o gateway: vale também no
            # rollback pra asaas (antes o "PIX caiu" liberava, e na volta pra efi o robô devolvia o momento que tocou).
            _da_efi = bool(conn.execute('SELECT 1 FROM pubshow_pay_cobrancas WHERE pedido_id=?', (int(_pid),)).fetchone())
        if _pid.isdigit() and not _da_efi:
            # "PIX caiu" do admin é confirmação de pagamento → grava pago_em (15/10/26)
            # 🔢 23/11/26: aqui NÃO chama o _vez_pelo_pix: a confirmação é atrasada (o webhook não chegou) e a hora do
            # PIX é desconhecida; a vez do ⚡/👑 fica na hora do QR, a mais perto do PIX (trocas_ordem_srv.py)
            # crítico dinheiro M2 (17/10/26): com cobrança no gateway, marca 'ADMIN' — os Repasses conferem no
            # gateway antes de mandar repassar (o painel conta na hora, como antes)
            conn.execute("UPDATE pubshow_pedidos SET status=?, pago_em=datetime('now'), "
                         "pix_conferido=CASE WHEN TRIM(COALESCE(asaas_payment_id,''))<>'' "
                         "OR TRIM(COALESCE(efi_txid,''))<>'' THEN 'ADMIN' ELSE pix_conferido END "
                         "WHERE id=? AND business_id=? AND status='aguardando_pix'",
                         (_status_apos_pix(conn, int(_pid)), int(_pid), bid))
    elif acao in ('fotos_tv_ligar', 'fotos_tv_tirar', 'foto_tv_apagar'):
        # 📸 10/12/26 (leva34, fatia 1a): fotos na TV (só nós pomos). Ligar tira o 'off' de todas as imagens; Tirar põe
        # 'off' só nas NOSSAS (admin): a propaganda do próprio bar volta pra roda de antes (a TV fica igual à do c8c928f);
        # apagar tira 1 imagem do json e apaga o arquivo (a trava do painel_delete_slide: só a pasta DESTE bar)
        import json as _json
        _foto_arquivo = None
        _r = conn.execute('SELECT code, anuncios_json FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
        try:
            _an = _json.loads((_r['anuncios_json'] if _r else None) or '[]')
        except Exception:
            _an = []
        _an = _an if isinstance(_an, list) else []
        if acao == 'foto_tv_apagar':
            _url = request.form.get('url', '')
            _fica = [s for s in _an if not (isinstance(s, dict) and s.get('tipo') == 'imagem' and s.get('url') == _url)]
            _p = _url.split('/')
            if _r and len(_fica) < len(_an) and _url.startswith('/pubshow/slide/') and len(_p) == 5 \
               and _p[3] == _r['code'] and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', _p[4]) and '..' not in _p[4]:
                _foto_arquivo = os.path.join(_SLIDES_DIR, _p[3], _p[4])
            _an = _fica
        else:
            for _s in _an:
                if isinstance(_s, dict) and _s.get('tipo') == 'imagem':
                    if acao == 'fotos_tv_ligar':
                        _s.pop('off', None)
                    elif _s.get('admin'):
                        _s['off'] = True
        if _r:
            conn.execute('UPDATE pubshow_businesses SET anuncios_json=? WHERE id=?',
                         (_json.dumps(_an, ensure_ascii=False), bid))
    conn.commit(); conn.close()
    if acao in ('fotos_tv_ligar', 'fotos_tv_tirar', 'foto_tv_apagar'):
        if _foto_arquivo:
            try:
                os.remove(_foto_arquivo)   # depois do banco: a linha sai antes do arquivo
            except OSError:
                pass
        _bump_tv_bar(bid)   # só a TV deste bar recarrega (tocando pedido: no fim da música)
        log.info('[PUBSHOW-ADMIN] 📸 %s no bar %s', acao, bid)
        return redirect(f'/pubshow/admin/bar/{bid}?fotos_msg={acao}#fotos-tv')
    if acao == 'limpar_fila' and _recusados_efi:
        _cx = get_pubshow_db()
        _bar = _cx.execute('SELECT * FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
        _cx.close()
        for _p in (_recusados_efi if _bar else []):
            _efi_estornar(_bar, _p, 'fila limpa pelo admin')
    if acao in ('definir_nivel', 'definir_mensalidade'):
        if acao == 'definir_nivel' and _nivel_msg == 'ok':
            _bump_tv_bar(bid)   # 💎 a TV do bar recarrega com o texto do plano novo ('R$ 2' ou 'GRÁTIS')
        return redirect(f'/pubshow/admin/bar/{bid}?nivel_msg={_nivel_msg}#plano-bar')
    return redirect(f'/pubshow/admin/bar/{bid}')


@pubshow_bp.route('/admin/bar/<int:bid>/upload-slide', methods=['POST'])
@_admin_required
def admin_bar_upload_slide(bid):
    """Admin envia um slide de imagem para a TV de um bar (venda de mídia)."""
    import json as _json
    conn = get_pubshow_db()
    b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (bid,)).fetchone()
    if not b:
        conn.close(); return redirect('/pubshow/admin')
    # 📸 10/12/26 (leva34): no Premium a imagem vira foto da TV; arte pesada trava o clipe na TV box. Recusa ANTES de ler
    # o corpo e de gravar (o corpo inteiro é >= o arquivo; sem Content-Length também recusa)
    if _nivel_do_bar(b) == 'vip' and (request.content_length is None or request.content_length > _FOTO_TETO_BYTES):
        conn.close(); return redirect(f'/pubshow/admin/bar/{bid}?erro=peso#fotos-tv')
    f = request.files.get('imagem')
    if not f or not f.filename:
        conn.close(); return redirect(f'/pubshow/admin/bar/{bid}')
    ext = f.filename.rsplit('.', 1)[-1].lower()
    if ext not in ('png', 'jpg', 'jpeg', 'gif', 'webp'):
        conn.close(); return redirect(f'/pubshow/admin/bar/{bid}?erro=formato')
    code = b['code']
    pasta = os.path.join(_SLIDES_DIR, code)
    os.makedirs(pasta, exist_ok=True)
    fname = f'adm_{random.randint(10000,99999)}.{ext}'
    f.save(os.path.join(pasta, fname))
    url = f'/pubshow/slide/{code}/{fname}'
    try:
        anuncios = _json.loads(b['anuncios_json'] or '[]')
    except Exception:
        anuncios = []
    # 📸 10/12/26 (revisão da 1a): no Premium a arte entra FORA da TV ('off'); só o "Ligar fotos na TV" põe no ar
    # (e recarrega a TV deste bar). Sem isso a 1ª recarga qualquer da noite ligava as fotos pela metade
    _vip = _nivel_do_bar(b) == 'vip'
    anuncios.append({'tipo': 'imagem', 'url': url, 'titulo': '', 'admin': True, **({'off': True} if _vip else {})})
    conn.execute('UPDATE pubshow_businesses SET anuncios_json=? WHERE id=?',
                 (_json.dumps(anuncios, ensure_ascii=False), bid))
    conn.commit(); conn.close()
    log.info('[PUBSHOW-ADMIN] Slide enviado para bar %s: %s', bid, url)
    return redirect(f'/pubshow/admin/bar/{bid}' + ('?fotos_msg=foto_tv_enviada#fotos-tv' if _vip else ''))


# ── ADMIN — SLIDES DO SISTEMA (globais, aparecem em todas as TVs) ─────────────

@pubshow_bp.route('/admin/slides-sistema')
@_admin_required
def admin_slides_sistema():
    conn = get_pubshow_db()
    slides = conn.execute(
        'SELECT * FROM pubshow_slides_sistema ORDER BY ordem, id'
    ).fetchall()
    conn.close()
    return render_template('pubshow/admin_slides_sistema.html',
                           slides=[dict(s) for s in slides])


@pubshow_bp.route('/admin/slides-sistema/add', methods=['POST'])
@_admin_required
def admin_slides_sistema_add():
    import json as _json
    titulo    = request.form.get('titulo', '').strip()[:60]
    subtitulo = request.form.get('subtitulo', '').strip()[:80]
    emoji     = request.form.get('emoji', '📺').strip()[:4]
    cor       = request.form.get('cor', '#ef4444').strip()[:7]
    if titulo:
        conn = get_pubshow_db()
        conn.execute(
            'INSERT INTO pubshow_slides_sistema (tipo,titulo,subtitulo,emoji,cor) VALUES (?,?,?,?,?)',
            ('texto', titulo, subtitulo, emoji or '📺', cor)
        )
        conn.commit(); conn.close()
        _bump_videos_version()
    return redirect('/pubshow/admin/slides-sistema')


@pubshow_bp.route('/admin/slides-sistema/upload', methods=['POST'])
@_admin_required
def admin_slides_sistema_upload():
    f = request.files.get('imagem')
    if not f or not f.filename:
        return redirect('/pubshow/admin/slides-sistema')
    ext = f.filename.rsplit('.', 1)[-1].lower()
    if ext not in ('png', 'jpg', 'jpeg', 'gif', 'webp'):
        return redirect('/pubshow/admin/slides-sistema?erro=formato')
    pasta = os.path.join(_SLIDES_DIR, 'sistema')
    os.makedirs(pasta, exist_ok=True)
    fname = f'sis_{random.randint(100000, 999999)}.{ext}'
    f.save(os.path.join(pasta, fname))
    url = f'/pubshow/slide-sistema/{fname}'
    conn = get_pubshow_db()
    conn.execute(
        'INSERT INTO pubshow_slides_sistema (tipo,url) VALUES (?,?)',
        ('imagem', url)
    )
    conn.commit(); conn.close()
    _bump_videos_version()
    return redirect('/pubshow/admin/slides-sistema')


@pubshow_bp.route('/slide-sistema/<filename>')
def slide_sistema_serve(filename):
    """Serve imagens dos slides globais do sistema."""
    pasta = os.path.join(_SLIDES_DIR, 'sistema')
    return send_from_directory(pasta, filename)


@pubshow_bp.route('/admin/slides-sistema/toggle/<int:sid>', methods=['POST'])
@_admin_required
def admin_slides_sistema_toggle(sid):
    conn = get_pubshow_db()
    row = conn.execute('SELECT ativo FROM pubshow_slides_sistema WHERE id=?', (sid,)).fetchone()
    if row:
        conn.execute('UPDATE pubshow_slides_sistema SET ativo=? WHERE id=?', (0 if row[0] else 1, sid))
        conn.commit()
    conn.close()
    _bump_videos_version()   # avisa as TVs: recarregam e respeitam o ativo/OFF na hora
    return redirect('/pubshow/admin/slides-sistema')


@pubshow_bp.route('/admin/slides-sistema/delete/<int:sid>', methods=['POST'])
@_admin_required
def admin_slides_sistema_delete(sid):
    conn = get_pubshow_db()
    row = conn.execute('SELECT url FROM pubshow_slides_sistema WHERE id=?', (sid,)).fetchone()
    if row and row['url'] and '/slide-sistema/' in (row['url'] or ''):
        try:
            fname = row['url'].split('/')[-1]
            os.remove(os.path.join(_SLIDES_DIR, 'sistema', fname))
        except Exception:
            pass
    conn.execute('DELETE FROM pubshow_slides_sistema WHERE id=?', (sid,))
    conn.commit(); conn.close()
    _bump_videos_version()
    return redirect('/pubshow/admin/slides-sistema')


# ── ADMIN — GESTÃO DE VÍDEOS ───────────────────────────────────────────────────

@pubshow_bp.route('/admin/videos')
@_admin_required
def admin_videos():
    conn = get_pubshow_db()
    videos = conn.execute(
        'SELECT id, youtube_id, titulo, artista, categoria, ativo FROM pubshow_videos ORDER BY categoria, titulo'
    ).fetchall()
    conn.close()

    # Monta por_cat (categoria → lista de vídeos)
    por_cat = {}
    for v in videos:
        cat = v['categoria']
        por_cat.setdefault(cat, []).append(dict(v))

    # Ordem e rótulos dos nichos
    _NICHO_META = {
        'musica':         ('🎵', 'Música'),
        'sport':          ('🏆', 'Esporte'),
        'viral':          ('💥', 'Viral'),
        'entretenimento': ('🎭', 'Entretenimento'),
    }
    _NICHO_ORDEM = ['musica', 'sport', 'viral', 'entretenimento']   # 17/10/26: 'shows' saiu (desligados ficam em "Outros")

    # Estrutura nicho → [(cat_key, canal_info, vids)]
    por_nicho = []
    cats_mapeadas = set()
    for gkey in _NICHO_ORDEM:
        gemoji, glabel = _NICHO_META.get(gkey, ('📁', gkey))
        cats_nicho = []
        for cat_key, cinfo in CANAIS.items():
            if cinfo.get('grupo') == gkey and isinstance(cinfo.get('cat'), str):
                if cat_key in por_cat:
                    cats_nicho.append((cat_key, cinfo, por_cat[cat_key]))
                    cats_mapeadas.add(cat_key)
        if cats_nicho:
            total_nicho = sum(len(vids) for _, _, vids in cats_nicho)
            por_nicho.append((gkey, gemoji, glabel, cats_nicho, total_nicho))

    # Categorias sem nicho (multi-cat como sport_mix, ou categorias órfãs)
    sem_nicho = [(cat, {'nome': cat, 'emoji': '📁', 'cor': '#64748b'}, vids)
                 for cat, vids in por_cat.items() if cat not in cats_mapeadas]
    if sem_nicho:
        total_sem = sum(len(v) for _, _, v in sem_nicho)
        por_nicho.append(('outros', '📁', 'Outros / Multi-cat', sem_nicho, total_sem))

    # Canais agrupados para os <select> dos modais
    canais_grupos = []
    for gkey in _NICHO_ORDEM:
        gemoji, glabel = _NICHO_META.get(gkey, ('', gkey))
        itens = [(k, v) for k, v in CANAIS.items()
                 if v.get('grupo') == gkey and isinstance(v.get('cat'), str)]
        if itens:
            canais_grupos.append((f'{gemoji} {glabel}', itens))

    return render_template('pubshow/admin_videos.html',
                           por_nicho=por_nicho,
                           total=len(videos),
                           canais_grupos=canais_grupos)


@pubshow_bp.route('/admin/import-playlist', methods=['POST'])
@_admin_required
def admin_import_playlist():
    """Importa todos os vídeos de uma playlist do YouTube via Data API v3."""
    try:
        return _import_playlist_impl()
    except Exception as _e:
        import traceback as _tb
        log.error('[PUBSHOW] import-playlist crash: %s', _tb.format_exc())
        return jsonify({'ok': False, 'erro': f'{type(_e).__name__}: {str(_e)[:200]}'})


def _import_playlist_impl():
    import os, re
    api_key = os.environ.get('YOUTUBE_API_KEY', '')
    if not api_key:
        return jsonify({'ok': False, 'erro': 'Configure YOUTUBE_API_KEY nas variáveis do Railway'})

    data      = request.get_json() or {}
    url_input = data.get('playlist_url', '').strip()
    categoria = data.get('categoria', 'rock').strip()
    subcategoria = data.get('subcategoria', '').strip() or 'playlist'
    if categoria in SHOWS_FORA:   # 17/10/26: o grupo Shows saiu
        return jsonify({'ok': False, 'erro': 'Shows ao vivo saíram do PubShow (passam de 10 min). Escolha outra categoria.'})

    # Extrai playlist ID da URL ou aceita ID direto
    m = re.search(r'[?&]list=([A-Za-z0-9_-]+)', url_input)
    playlist_id = m.group(1) if m else url_input

    # Guarda anti-"lista toda": Mixes/Radios automáticos do YouTube têm list=RD…
    # São listas infinitas geradas pelo algoritmo. Colar um link de vídeo comum
    # (que vem com &list=RD…) importaria dezenas de vídeos aleatórios sem querer.
    if playlist_id.startswith('RD'):
        return jsonify({'ok': False, 'erro':
            'Esse link é um Mix automático do YouTube (lista RD…), não uma playlist real. '
            'Para um vídeo só, use "Importar em Lote". Para uma playlist de verdade, '
            'cole a URL dela (o ID começa com PL…).'})

    videos     = []
    page_token = None
    paginas    = 0

    while paginas < 100:  # máx 5000 vídeos (100 × 50)
        params = {
            'part':       'snippet',
            'playlistId': playlist_id,
            'maxResults': 50,
        }
        if page_token:
            params['pageToken'] = page_token

        try:
            r = _requests.get(
                'https://www.googleapis.com/youtube/v3/playlistItems',
                params=params, timeout=15, headers={'x-goog-api-key': api_key}
            )
        except Exception as e:
            return jsonify({'ok': False, 'erro': f'Erro de rede: {e}'})

        if r.status_code == 400:
            return jsonify({'ok': False, 'erro': 'Playlist ID inválido'})
        if r.status_code == 403:
            return jsonify({'ok': False, 'erro': 'API Key inválida ou cota excedida'})
        if r.status_code != 200:
            return jsonify({'ok': False, 'erro': f'YouTube API HTTP {r.status_code}'})

        d = r.json()
        for item in d.get('items', []):
            sn     = item.get('snippet', {})
            vid_id = sn.get('resourceId', {}).get('videoId', '')
            titulo = sn.get('title', '')
            artista = sn.get('videoOwnerChannelTitle', '') or sn.get('channelTitle', '')
            # Ignora vídeos privados/removidos
            if vid_id and titulo and titulo not in ('Private video', 'Deleted video'):
                videos.append((vid_id, titulo, artista, categoria, subcategoria))

        page_token = d.get('nextPageToken')
        paginas   += 1
        if not page_token:
            break

    if not videos:
        return jsonify({'ok': False, 'erro': 'Playlist vazia ou não encontrada'})

    # Insere no banco (INSERT OR IGNORE — não duplica)
    conn     = get_pubshow_db()
    inseridos = 0
    for vid_id, titulo, artista, cat, subcat in videos:
        conn.execute(
            '''INSERT OR IGNORE INTO pubshow_videos
               (youtube_id, titulo, artista, categoria, subcategoria, duracao_seg, qualidade, ativo)
               VALUES (?,?,?,?,?,180,'HD',1)''',
            (vid_id, titulo, artista, cat, subcat)
        )
        inseridos += conn.execute('SELECT changes()').fetchone()[0]
    conn.commit()
    conn.close()
    if inseridos:
        _bump_videos_version()

    return jsonify({
        'ok':       True,
        'total':    len(videos),
        'inseridos': inseridos,
        'duplicados': len(videos) - inseridos,
        'msg': f'✅ {inseridos} vídeos novos importados de {len(videos)} na playlist!'
    })


@pubshow_bp.route('/admin/videos/check-one', methods=['POST'])
@_admin_required
def admin_videos_check_one():
    """Verifica se um vídeo específico está disponível e embeddable via oEmbed."""
    yid = (request.json or {}).get('youtube_id', '')
    if not yid:
        return jsonify({'ok': False, 'erro': 'ID vazio'})
    try:
        r = _requests.get(
            'https://www.youtube.com/oembed',
            params={'url': f'https://www.youtube.com/watch?v={yid}', 'format': 'json'},
            timeout=8
        )
        if r.status_code == 200:
            data = r.json()
            return jsonify({'ok': True, 'titulo': data.get('title',''), 'autor': data.get('author_name','')})
        elif r.status_code == 401:
            return jsonify({'ok': False, 'erro': 'Embed bloqueado (401)'})
        elif r.status_code == 404:
            return jsonify({'ok': False, 'erro': 'Vídeo removido (404)'})
        else:
            return jsonify({'ok': False, 'erro': f'HTTP {r.status_code}'})
    except Exception as e:
        return jsonify({'ok': False, 'erro': str(e)[:80]})


@pubshow_bp.route('/admin/videos/check-bulk', methods=['POST'])
@_admin_required
def admin_videos_check_bulk():
    """Verifica uma lista de youtube_ids em paralelo via oEmbed.
    Retorna {ok: True, resultados: [{youtube_id, ok, erro}]}
    Muito mais rápido que check-one sequencial no cliente."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    ids = (request.json or {}).get('ids', [])
    if not ids:
        return jsonify({'ok': False, 'erro': 'Lista vazia'})
    ids = ids[:600]   # limite de segurança

    def _check(yid):
        try:
            r = _requests.get(
                'https://www.youtube.com/oembed',
                params={'url': f'https://www.youtube.com/watch?v={yid}', 'format': 'json'},
                timeout=7
            )
            if r.status_code == 200:
                return {'youtube_id': yid, 'ok': True}
            elif r.status_code == 401:
                return {'youtube_id': yid, 'ok': False, 'erro': 'embed bloqueado'}
            elif r.status_code == 404:
                return {'youtube_id': yid, 'ok': False, 'erro': 'removido'}
            else:
                return {'youtube_id': yid, 'ok': False, 'erro': f'HTTP {r.status_code}'}
        except Exception as e:
            return {'youtube_id': yid, 'ok': False, 'erro': 'timeout'}

    resultados = []
    # 20 threads paralelas — rápido sem sobrecarregar o YouTube
    with ThreadPoolExecutor(max_workers=20) as ex:
        futuros = {ex.submit(_check, yid): yid for yid in ids}
        for fut in as_completed(futuros):
            try:
                resultados.append(fut.result())
            except Exception:
                resultados.append({'youtube_id': futuros[fut], 'ok': False, 'erro': 'erro'})

    quebrados = [r['youtube_id'] for r in resultados if not r['ok']]
    ok_count  = sum(1 for r in resultados if r['ok'])
    log.info('[PUBSHOW admin] check-bulk: %d ok, %d quebrados', ok_count, len(quebrados))
    return jsonify({'ok': True, 'resultados': resultados,
                    'total': len(resultados), 'quebrados': quebrados,
                    'ok_count': ok_count})


def _videos_version(chave='videos_version') -> str:
    """Versão GLOBAL guardada no pubshow_meta. 'videos_version' = acervo (o admin apaga/adiciona): a
    TV troca a LISTA em memória, sem recarregar. 'tv_reload_version' = só o botão "Atualizar TVs"
    do admin: todas as TVs recarregam a página (15/10/26)."""
    try:
        conn = get_pubshow_db()
        row = conn.execute("SELECT valor FROM pubshow_meta WHERE chave=?", (chave,)).fetchone()
        conn.close()
        return (row['valor'] if row else '0') or '0'
    except Exception:
        return '0'


def _bump_videos_version(chave='videos_version'):
    """Marca que a biblioteca mudou — as TVs buscam a lista nova no próximo poll."""
    try:
        conn = get_pubshow_db()
        conn.execute("CREATE TABLE IF NOT EXISTS pubshow_meta (chave TEXT PRIMARY KEY, valor TEXT)")
        conn.execute("INSERT OR REPLACE INTO pubshow_meta (chave, valor) VALUES (?, ?)",
                     (chave, str(int(_time.time() * 1000))))
        conn.commit(); conn.close()
    except Exception as ex:
        log.error('[PUBSHOW] bump %s: %s', chave, ex)


def _bump_tv_bar(bid):
    """Versão da TV de UM bar (15/10/26): anúncio, slide, Novo QR. Só a TV DESTE bar recarrega —
    antes a versão era global e um bar salvando propaganda recarregava a TV de todos os bares."""
    try:
        conn = get_pubshow_db()
        conn.execute('UPDATE pubshow_businesses SET tv_version=? WHERE id=?',
                     (str(int(_time.time() * 1000)), bid))
        conn.commit(); conn.close()
    except Exception as ex:
        log.error('[PUBSHOW] bump tv_version bar %s: %s', bid, ex)


def _bump_lista_bar(conn, bid):
    """🚫 13/12/26 (leva36, 1b): a lista de UM bar mudou ("Não tocar aqui" ou "🚫 Tirar e nunca mais tocar"). Na transação
    de quem chama (sem commit). A TV vê pelo videos_version e troca a lista em memória (/api/videos já tira as duas
    listas), sem recarregar a página: a música que está tocando vai até o fim. Coluna faltando não derruba o ban."""
    try:
        conn.execute('UPDATE pubshow_businesses SET lista_version=COALESCE(lista_version,0)+1 WHERE id=?', (bid,))
    except sqlite3.Error as ex:
        log.error('[PUBSHOW] bump lista_version bar %s: %s', bid, ex)


def _videos_version_tv(b) -> str:
    """O videos_version do /api/status: acervo global + lista deste bar ("<global>:<n>"). Bar que nunca mexeu na lista
    (0, NULL ou sem a coluna) = só o global, igual ao de antes (a TV aberta não vê mudança no deploy)."""
    v = _videos_version()
    try:
        n = int((b['lista_version'] if 'lista_version' in b.keys() else 0) or 0)
    except Exception:
        n = 0
    return f'{v}:{n}' if n else v


def _tv_version(b) -> str:
    """O que a TV compara pra decidir recarregar a página: botão global do admin + versão do bar."""
    try:
        v_bar = (b['tv_version'] if 'tv_version' in b.keys() else None) or '0'
    except Exception:
        v_bar = '0'
    return f"{_videos_version('tv_reload_version')}:{v_bar}"


@pubshow_bp.route('/admin/videos/atualizar-tvs', methods=['POST'])
@_admin_required
def admin_videos_atualizar_tvs():
    """Botão 'Atualizar TVs': todas as TVs pegam a lista nova E recarregam a página (como antes)."""
    _bump_videos_version()
    _bump_videos_version('tv_reload_version')
    return jsonify({'ok': True})


def _quarentena_soltar(conn):
    """🧹 06/11/26: prazo vencido, o vídeo volta pro acervo. Só quem a quarentena desligou (religar=1): o que já estava
    desligado segue desligado. Não dá commit."""
    agora = conn.execute("SELECT datetime('now')").fetchone()[0]
    conn.execute('UPDATE pubshow_videos SET ativo=1 WHERE youtube_id IN '
                 '(SELECT youtube_id FROM pubshow_video_quarentena WHERE religar=1 AND ate<=?)', (agora,))
    conn.execute('UPDATE pubshow_video_quarentena SET religar=0 WHERE religar=1 AND ate<=?', (agora,))


def _limpar_videos_quebrados(max_videos=None):
    """Checa todos os vídeos ativos via oEmbed (em paralelo) e desativa
    (ativo=0) os comprovadamente quebrados — 404 (removido) ou 401 (embed
    bloqueado). Timeouts são ignorados (dúvida não remove).

    É o coração do faxineiro: usado tanto pelo botão 1-click do admin quanto
    pelo agendador automático. Retorna (verificados, removidos, ids_removidos).
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    conn = get_pubshow_db()
    _quarentena_soltar(conn)   # 🧹 06/11/26: antes da leitura: quem volta já passa pela conferência abaixo
    conn.commit()
    todos = conn.execute(
        'SELECT youtube_id FROM pubshow_videos WHERE ativo=1'
    ).fetchall()
    conn.close()

    ids = [r['youtube_id'] for r in todos]
    if max_videos:
        ids = ids[:max_videos]
    if not ids:
        return 0, 0, []

    def _check(yid):
        try:
            r = _requests.get(
                'https://www.youtube.com/oembed',
                params={'url': f'https://www.youtube.com/watch?v={yid}', 'format': 'json'},
                timeout=7
            )
            # 15/10/26: só 400/401/403/404 = quebrado. 429 ("muitas requisições"), 5xx e outros = DÚVIDA
            # (antes qualquer resposta != 200 desligava vídeo bom e podia esvaziar a biblioteca)
            if r.status_code == 200:
                return yid, True
            if r.status_code in (400, 401, 403, 404):
                return yid, False
            return yid, None
        except Exception:
            return yid, None   # None = timeout, não remove (dúvida)

    quebrados = []
    with ThreadPoolExecutor(max_workers=20) as ex:
        futuros = {ex.submit(_check, yid): yid for yid in ids}
        for fut in as_completed(futuros):
            yid, ok = fut.result()
            if ok is False:   # explicitamente quebrado (não timeout)
                quebrados.append(yid)

    # Trava (15/10/26): se o lote for desligar mais de 10% do que checou, algo está errado do lado do
    # YouTube/rede — não desliga nada e avisa no log.
    if quebrados and len(quebrados) > max(1, int(len(ids) * 0.10)):
        log.error('[PUBSHOW] faxineiro ABORTADO: %d de %d vídeos dariam como quebrados (> 10%%) — nada desligado',
                  len(quebrados), len(ids))
        return len(ids), 0, []

    removidos = 0
    if quebrados:
        conn2 = get_pubshow_db()
        ph = ','.join('?' * len(quebrados))
        conn2.execute(f'UPDATE pubshow_videos SET ativo=0 WHERE youtube_id IN ({ph})', quebrados)
        removidos = conn2.execute('SELECT changes()').fetchone()[0]
        conn2.commit()
        conn2.close()

    log.info('[PUBSHOW] faxineiro: %d verificados, %d desativados', len(ids), removidos)
    # 15/10/26: o faxineiro NÃO avisa as TVs (a TV já pula vídeo quebrado sozinha). Antes cada rodada
    # (5 min depois de todo deploy) recarregava todas as TVs — e elas voltavam mudas.
    return len(ids), removidos, quebrados


# ── Faxineiro automático de vídeos ──────────────────────────────────────────
_FAXINEIRO_INICIADO = False

def iniciar_faxineiro_videos(intervalo_horas=12, delay_inicial_seg=300):
    """Inicia uma thread daemon que limpa vídeos quebrados periodicamente,
    sem o dono precisar abrir o admin. Idempotente — só inicia uma vez por
    processo. Desligável via env PUBSHOW_FAXINEIRO=0.
    """
    global _FAXINEIRO_INICIADO
    # Robô da Efí sobe junto (mesmo ponto de partida no app.py), independente do faxineiro
    try:
        iniciar_robo_efi()
    except Exception as _re:
        log.warning('[PUBSHOW] Robô Efí não iniciou: %s', _re)
    if _FAXINEIRO_INICIADO:
        return
    if os.environ.get('PUBSHOW_FAXINEIRO', '1') == '0':
        log.info('[PUBSHOW] Faxineiro de vídeos desativado (PUBSHOW_FAXINEIRO=0)')
        return
    _FAXINEIRO_INICIADO = True

    import time as _time
    def _loop():
        # Jitter no boot: evita que múltiplos workers batam no YouTube ao mesmo tempo
        _time.sleep(delay_inicial_seg + random.randint(0, 120))
        while True:
            try:
                _limpar_videos_quebrados()
            except Exception as ex:
                log.error('[PUBSHOW] faxineiro erro: %s', ex)
            _time.sleep(intervalo_horas * 3600)

    _threading.Thread(target=_loop, daemon=True, name='pubshow-faxineiro').start()
    log.info('[PUBSHOW] Faxineiro de vídeos iniciado (a cada %dh)', intervalo_horas)


@pubshow_bp.route('/admin/videos/remover-quebrados', methods=['POST'])
@_admin_required
def admin_videos_remover_quebrados():
    """Verifica TODOS os vídeos ativos em paralelo e remove os quebrados.
    Endpoint de 1-click para limpeza manual da biblioteca."""
    verificados, removidos, quebrados = _limpar_videos_quebrados()
    if not verificados:
        return jsonify({'ok': True, 'removidos': 0, 'msg': 'Nenhum vídeo na biblioteca'})
    return jsonify({'ok': True, 'verificados': verificados,
                    'quebrados': len(quebrados), 'removidos': removidos,
                    'ids_removidos': quebrados})


@pubshow_bp.route('/admin/videos/deletar', methods=['POST'])
@_admin_required
def admin_videos_deletar():
    """Deleta vídeos pelo youtube_id (lista de IDs ruins)."""
    ids = (request.json or {}).get('ids', [])
    if not ids:
        return jsonify({'ok': False})
    conn = get_pubshow_db()
    placeholders = ','.join('?' * len(ids))
    deleted = conn.execute(f'DELETE FROM pubshow_videos WHERE youtube_id IN ({placeholders})', ids).rowcount
    conn.commit(); conn.close()
    log.info(f'[PUBSHOW ADMIN] Deletados {deleted} vídeos quebrados')
    if deleted:
        _bump_videos_version()   # avisa as TVs pra recarregarem a lista
    return jsonify({'ok': True, 'deleted': deleted})


@pubshow_bp.route('/admin/videos/add', methods=['POST'])
@_admin_required
def admin_videos_add():
    """Adiciona um vídeo manualmente à biblioteca."""
    data = request.json or {}
    yid      = (data.get('youtube_id') or '').strip()
    titulo   = (data.get('titulo') or '').strip()
    artista  = (data.get('artista') or '').strip()
    categoria = (data.get('categoria') or '').strip()
    if not yid or not titulo or not categoria:
        return jsonify({'ok': False, 'erro': 'Campos obrigatórios: youtube_id, titulo, categoria'})
    if categoria in SHOWS_FORA:   # 17/10/26: o grupo Shows saiu
        return jsonify({'ok': False, 'erro': 'Shows ao vivo saíram do PubShow (passam de 10 min). Escolha outra categoria.'})
    try:
        conn = get_pubshow_db()
        conn.execute(
            'INSERT OR IGNORE INTO pubshow_videos (youtube_id, titulo, artista, categoria, subcategoria, duracao_seg, views_milhoes, ativo) VALUES (?,?,?,?,?,?,?,1)',
            (yid, titulo, artista, categoria, '', 0, 0)
        )
        conn.commit(); conn.close()
        _bump_videos_version()
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'ok': False, 'erro': str(e)[:100]})


@pubshow_bp.route('/admin/videos/add-batch', methods=['POST'])
@_admin_required
def admin_videos_add_batch():
    """Insere vários vídeos de uma vez. Recebe lista de {youtube_id, titulo, artista, categoria}.
    Respeita um teto de vídeos por categoria (padrão 50, via PUBSHOW_MAX_POR_CATEGORIA)."""
    items = request.json or []
    if not isinstance(items, list):
        return jsonify({'ok': False, 'erro': 'Esperado uma lista JSON'})
    MAX_POR_CAT = int(os.environ.get('PUBSHOW_MAX_POR_CATEGORIA', '50'))
    conn = get_pubshow_db()
    inseridos = 0
    duplicados = 0
    erros = 0
    limitados = 0
    _cont_cat = {}  # cache da contagem atual por categoria
    for item in items:
        yid  = (item.get('youtube_id') or '').strip()
        tit  = (item.get('titulo') or '').strip()
        art  = (item.get('artista') or '').strip()
        cat  = (item.get('categoria') or '').strip()
        if not yid or not tit or not cat or cat in SHOWS_FORA:   # 17/10/26: o grupo Shows saiu
            erros += 1
            continue
        # Teto por categoria: não deixa passar de MAX_POR_CAT
        if cat not in _cont_cat:
            _cont_cat[cat] = conn.execute(
                'SELECT COUNT(*) FROM pubshow_videos WHERE categoria=?', (cat,)
            ).fetchone()[0]
        if _cont_cat[cat] >= MAX_POR_CAT:
            limitados += 1
            continue
        try:
            conn.execute(
                'INSERT OR IGNORE INTO pubshow_videos '
                '(youtube_id, titulo, artista, categoria, subcategoria, duracao_seg, views_milhoes, ativo) '
                'VALUES (?,?,?,?,?,0,0,1)',
                (yid, tit, art, cat, '')
            )
            changed = conn.execute('SELECT changes()').fetchone()[0]
            if changed:
                inseridos += 1
                _cont_cat[cat] += 1
            else:
                duplicados += 1
        except Exception:
            erros += 1
    conn.commit()
    conn.close()
    if inseridos:
        _bump_videos_version()
    resp = {'ok': True, 'inseridos': inseridos, 'duplicados': duplicados, 'erros': erros}
    if limitados:
        resp['limitados'] = limitados
        resp['msg_limite'] = f'{limitados} barrados — categoria no limite de {MAX_POR_CAT}.'
    return jsonify(resp)


@pubshow_bp.route('/admin/videos/oembed', methods=['POST'])
@_admin_required
def admin_videos_oembed():
    """Busca título e autor via oEmbed (sem API key). Recebe {youtube_id}."""
    yid = (request.json or {}).get('youtube_id', '').strip()
    if not yid:
        return jsonify({'ok': False})
    try:
        r = _requests.get(
            'https://www.youtube.com/oembed',
            params={'url': f'https://www.youtube.com/watch?v={yid}', 'format': 'json'},
            timeout=8
        )
        if r.status_code == 200:
            d = r.json()
            return jsonify({'ok': True, 'titulo': d.get('title', ''), 'artista': d.get('author_name', '')})
        return jsonify({'ok': False, 'erro': f'HTTP {r.status_code}'})
    except Exception as e:
        return jsonify({'ok': False, 'erro': str(e)[:60]})


@pubshow_bp.route('/admin/videos/seed-categorias', methods=['POST'])
@_admin_required
def admin_videos_seed_categorias():
    """Busca e importa vídeos para categorias vazias via YouTube Search API.
    Usa queries curadas por categoria — importa até 20 vídeos por categoria.
    Só importa categorias que têm menos de MIN_VIDEOS vídeos ativos."""

    api_key = os.environ.get('YOUTUBE_API_KEY', '')
    if not api_key:
        return jsonify({'ok': False, 'erro': 'YOUTUBE_API_KEY não configurada'})

    MIN_VIDEOS = 5   # só seed se tiver menos que isso

    # Queries curadas por categoria — ajustadas para conteúdo viral de qualidade
    SEED_QUERIES = {
        'rally': [
            'Ken Block Gymkhana official',
            'WRC Rally onboard highlights',
            'rally car drift extreme',
            'rally crash compilation',
        ],
        'wingsuit': [
            'wingsuit proximity flying POV',
            'BASE jump wingsuit extreme',
            'wingsuit flying compilation 4K',
            'wingsuit aerobatics highlights',
        ],
        'aviacao': [
            'fighter jet aerobatics airshow',
            'Blue Angels airshow 4K',
            'F-22 Raptor extreme maneuvers',
            'airshow best moments compilation',
        ],
        'lutas': [
            'UFC best knockouts compilation',
            'UFC highlights official',
            'MMA incredible moments',
            'UFC greatest fights highlights',
        ],
        'skate': [
            'skateboarding best tricks compilation',
            'street skateboarding highlights',
            'Tony Hawk skateboarding',
            'skate best moments viral',
        ],
        'kitesurf': [
            'kitesurfing tricks compilation 4K',
            'kiteboarding best moments',
            'wakeboarding extreme tricks',
            'kitesurf highlights viral',
        ],
        'batidas': [
            'crash compilation funny',
            'epic fail compilation viral',
            'amazing catches fails compilation',
            'sports crash compilation',
        ],
        'standup': [
            'stand up comedy viral moments',
            'comédia stand up brasileiro',
            'Whindersson Nunes stand up',
            'stand up comedy best moments',
        ],
    }

    conn = get_pubshow_db()
    resultado = {}
    total_inseridos = 0

    for categoria, queries in SEED_QUERIES.items():
        # Checa quantos vídeos já existem
        atual = conn.execute(
            'SELECT COUNT(*) FROM pubshow_videos WHERE categoria=? AND ativo=1', (categoria,)
        ).fetchone()[0]

        if atual >= MIN_VIDEOS:
            resultado[categoria] = {'skip': True, 'existentes': atual}
            continue

        inseridos_cat = 0
        vistos = set()

        for query in queries:
            if inseridos_cat >= 20:
                break
            if not _busca_cota_reservar():   # 26/10/26: o balde de 100 buscas/dia é o mesmo da busca livre
                resultado[categoria] = {'erro': 'cota de buscas do dia acabou'}
                break
            try:
                r = _requests.get(
                    'https://www.googleapis.com/youtube/v3/search',
                    headers={'x-goog-api-key': api_key},   # 26/10/26: chave no cabeçalho, nunca na URL
                    params={
                        'part': 'snippet',
                        'q': query,
                        'type': 'video',
                        'videoDuration': 'medium',   # 4-20 min
                        'videoEmbeddable': 'true',
                        'maxResults': 10,
                        'relevanceLanguage': 'pt',
                        'safeSearch': 'moderate',
                    },
                    timeout=12
                )
                if r.status_code == 403:
                    _mot = _yt_api_motivo(r)
                    resultado[categoria] = {'erro': 'API quota excedida' if _mot in ('quotaExceeded', 'dailyLimitExceeded')
                                            else f'API recusou (403 {_mot})'.strip()}
                    if _mot in ('quotaExceeded', 'dailyLimitExceeded'):   # revisão 26/10: chave errada não trava o dia
                        _busca_cota_esgotou()
                    break
                if r.status_code != 200:
                    continue

                for item in r.json().get('items', []):
                    if inseridos_cat >= 20:
                        break
                    vid_id = item.get('id', {}).get('videoId', '')
                    sn = item.get('snippet', {})
                    titulo = sn.get('title', '').strip()
                    artista = sn.get('channelTitle', '').strip()

                    if not vid_id or not titulo or vid_id in vistos:
                        continue
                    if any(w in titulo.lower() for w in ['private', 'deleted', '#shorts']):
                        continue
                    vistos.add(vid_id)

                    try:
                        conn.execute(
                            '''INSERT OR IGNORE INTO pubshow_videos
                               (youtube_id, titulo, artista, categoria, subcategoria, duracao_seg, qualidade, ativo)
                               VALUES (?,?,?,?,?,180,"HD",1)''',
                            (vid_id, titulo, artista, categoria, query[:30])
                        )
                        if conn.execute('SELECT changes()').fetchone()[0]:
                            inseridos_cat += 1
                            total_inseridos += 1
                    except Exception:
                        pass

            except Exception as e:
                log.error('[PUBSHOW seed] Erro query "%s": %s', query, e)

        conn.commit()
        # revisão 26/10: o aviso de erro da categoria (cota acabou / API recusou) não some debaixo da contagem
        resultado[categoria] = {**(resultado.get(categoria) or {}), 'inseridos': inseridos_cat, 'existentes': atual}

    conn.close()
    log.info('[PUBSHOW seed] Total inseridos: %d', total_inseridos)
    return jsonify({'ok': True, 'total': total_inseridos, 'categorias': resultado})


# ── CHECKOUT / ASSINATURA ─────────────────────────────────────────────────────

@pubshow_bp.route('/assinar/<plano>', methods=['GET', 'POST'])
@pubshow_login_required
def assinar(plano):
    if plano not in PLANOS:
        # plano único (15/10/26): link velho /assinar/pro|starter|rede cai no plano único
        return redirect('/pubshow/assinar/bar' if plano in PLANOS_LEGADOS else '/pubshow/planos')
    b = _get_business()
    # 💎 23/11/26 (planos): o Zero não tem mensalidade (nem Assinar nem Cancelar): volta pro painel
    if b and _nivel_do_bar(b) == 'zero':
        return redirect('/pubshow/painel')
    # VCa-02 (16/10/26): bar na Efí paga a mensalidade pelo split (sai dos momentos). Assinar no Asaas seria
    # cobrar 2x → nunca chama o Asaas; vai pro "Meu dinheiro", que mostra a mensalidade do mês
    # 💎 23/11/26 (planos): só o bar SEM plano; Básico e VIP no split pagam a mensalidade só no Asaas (_sem_mens)
    if b and _efi_para(b) and not _nivel_do_bar(b):
        return redirect('/pubshow/painel/dinheiro')
    # V6-05 (16/10/26): já paga → não cria a 2ª assinatura no Asaas (a antiga continuaria cobrando)
    if b and _tem_assinatura_ativa(b['id']):
        return redirect('/pubshow/painel')
    # 16/10/26 (C3, D1-6): assinatura pendente/atrasada → manda pra fatura que JÁ existe no Asaas
    # (o "Regularizar → Assinar" criava a 2ª assinatura e a 1ª seguia cobrando)
    if b:
        _fatura = _fatura_aberta_da_assinatura(b['id'])
        if _fatura:
            return redirect(_fatura)
    erro = ''
    _p_bar = _plano_do_bar(b)   # Lote D A1 (16/10/26): o preço guardado deste bar (fundador: o travado)
    if request.method == 'POST':
        billing_type = request.form.get('billing_type', 'PIX')
        try:
            customer_id = _asaas_criar_ou_buscar_cliente(b)
            if not customer_id:
                erro = 'Erro ao criar perfil de pagamento.'
            else:
                sub = _asaas_criar_assinatura(customer_id, plano, billing_type, b['id'],
                                              primeiro_venc=_primeiro_vencimento(b), p=_p_bar)
                if sub.get('id'):
                    conn = get_pubshow_db()
                    conn.execute(
                        '''INSERT OR REPLACE INTO pubshow_assinaturas
                           (business_id, plano, valor, status, asaas_subscription_id, billing_type)
                           VALUES (?,?,?,?,?,?)''',
                        (b['id'], plano, _p_bar['preco'], 'pendente', sub['id'], billing_type)
                    )
                    conn.commit(); conn.close()
                    # 18/10/26 (pente fino DIN-1): a assinatura não traz invoiceUrl (a fatura é um pagamento à
                    # parte) e o cliente tem as notificações desligadas → sem isto o dono caía no "Aguardando"
                    # sem link e esperando um e-mail que não sai. Busca a 1ª fatura da assinatura recém-criada.
                    pay_url = (sub.get('invoiceUrl') or sub.get('bankSlipUrl')
                               or _fatura_aberta_da_assinatura(b['id']) or '')
                    if pay_url:
                        return redirect(pay_url)
                    return redirect('/pubshow/aguardando')
                else:
                    erro = sub.get('errors', [{}])[0].get('description', 'Erro ao criar assinatura.')
        except Exception as ex:
            log.error('[PUBSHOW] Erro assinar: %s', ex, exc_info=True)
            erro = 'Erro ao processar. Tente novamente.'
    # crítico leigo A1 (17/10/26): o 2º bar do mesmo CPF/CNPJ (ou teste vencido) não lê "período gratuito de 7 dias"
    teste_vigente = ((b['trial_ends'] or '')[:19] > datetime.now().isoformat()[:19]) if b else False
    return render_template('pubshow/checkout.html', b=dict(b), plano=plano, p=_p_bar, PLANO=_p_bar, erro=erro,
                           teste_vigente=teste_vigente)


def _fatura_aberta_da_assinatura(business_id):
    """URL da fatura em aberto (PENDING/OVERDUE) da assinatura pendente/inadimplente/suspensa do bar no
    Asaas, ou '' (16/10/26). Só leitura; sem Asaas, sem assinatura ou em erro → '' (segue o fluxo normal)."""
    if not os.environ.get('ASAAS_API_KEY'):
        return ''
    try:
        conn = get_pubshow_db()
        ass = conn.execute(
            "SELECT asaas_subscription_id FROM pubshow_assinaturas WHERE business_id=? "
            "AND status IN ('pendente','inadimplente','suspenso') AND COALESCE(asaas_subscription_id,'')<>''",
            (business_id,)).fetchone()
        conn.close()
        if not ass:
            return ''
        r = _asaas_req('GET', f'/subscriptions/{ass[0]}/payments') or {}
        for pg in (r.get('data') or []):
            if (pg.get('status') in ('PENDING', 'OVERDUE')) and pg.get('invoiceUrl'):
                return pg['invoiceUrl']
    except Exception as ex:
        log.warning('[PUBSHOW] fatura aberta da assinatura (bar %s): %s', business_id, ex)
    return ''


@pubshow_bp.route('/aguardando')
@pubshow_login_required
def aguardando():
    b = _get_business()
    # DIN-1 (18/10/26): botão "Abrir a fatura" (o Asaas não manda e-mail: notificações desligadas)
    fatura = _fatura_aberta_da_assinatura(b['id'])
    if not fatura.startswith('https://'):
        fatura = ''
    return render_template('pubshow/aguardando.html', b=dict(b), fatura=fatura)


def _cancelar_fica_ate(ass):
    """Cancelar = não renovar (15/10/26): com assinatura ativa e vencimento no futuro, o PubShow fica
    ativo até o proximo_vencimento ('AAAA-MM-DD'). Sem mês pago (trial/atrasado) → None (desliga na hora)."""
    _pv = ((ass or {}).get('proximo_vencimento') or '')[:10]
    if ass and ass.get('status') == 'ativo' and _pv >= datetime.now().strftime('%Y-%m-%d'):
        return _pv
    return None


def _data_br(iso):
    """'AAAA-MM-DD...' → 'DD/MM/AAAA' ('' se vazio)."""
    iso = (iso or '')[:10]
    return '/'.join(reversed(iso.split('-'))) if len(iso) == 10 else ''


@pubshow_bp.route('/painel/cancelar', methods=['GET', 'POST'])
@pubshow_login_required
def painel_cancelar():
    """Cancelamento de assinatura pelo próprio bar."""
    b = _get_business()
    bd = dict(b)
    if _nivel_do_bar(bd) == 'zero':   # 💎 23/11/26 (planos): o Zero não tem assinatura pra cancelar
        return redirect('/pubshow/painel')
    conn = get_pubshow_db()
    ass = conn.execute(
        'SELECT * FROM pubshow_assinaturas WHERE business_id=?', (b['id'],)
    ).fetchone()
    conn.close()
    ass = dict(ass) if ass else None   # sqlite3.Row não tem .get() — dava 500 ao cancelar (15/10/26)

    if request.method == 'POST':
        confirmacao = request.form.get('confirmar', '').strip().upper()
        if confirmacao != 'CANCELAR':
            return render_template('pubshow/cancelar.html', planos=PLANOS, b=bd, ass=ass,
                                   PLANO=_plano_do_bar(bd),   # crítico operação A1: o preço DESTE bar (fundador)
                                   fica_ate=_data_br(_cancelar_fica_ate(ass)),
                                   erro='Digite CANCELAR para confirmar.')
        # Tenta cancelar no Asaas
        if ass and ass.get('asaas_subscription_id'):
            try:
                _asaas_req('DELETE', f'/subscriptions/{ass["asaas_subscription_id"]}', {})
            except Exception as ex:
                log.warning('[PUBSHOW] Erro ao cancelar Asaas: %s', ex)
        # Cancelar = não renovar (15/10/26): com o mês pago, o jukebox fica ativo até o
        # proximo_vencimento (ativo_ate). Sem mês pago (trial/atrasado), desliga como antes.
        ativo_ate = _cancelar_fica_ate(ass)
        # Marca como cancelado no banco
        conn2 = get_pubshow_db()
        if ass:
            conn2.execute(
                "UPDATE pubshow_assinaturas SET status='cancelado' WHERE business_id=?", (b['id'],)
            )
        conn2.execute(
            'UPDATE pubshow_businesses SET plano_ativo=0, ativo_ate=? WHERE id=?', (ativo_ate, b['id'])
        )
        conn2.commit(); conn2.close()
        log.info('[PUBSHOW] Assinatura cancelada por business_id=%s', b['id'])
        # Notifica admin via WhatsApp
        _pubshow_send_wa(
            os.environ.get('PUBSHOW_ADMIN_PHONE', ''),
            f'⚠️ *PUBSHOW — Cancelamento*\n'
            f'Bar: {bd["nome"]}\n'
            f'E-mail: {bd["email"]}\n'
            f'Plano: {bd.get("plano","—")}\n'
            f'Data: {datetime.now().strftime("%d/%m/%Y %H:%M")}'
        )
        return redirect('/pubshow/painel?ok=cancelamento')

    return render_template('pubshow/cancelar.html', planos=PLANOS, b=bd, ass=ass,
                           PLANO=_plano_do_bar(bd),   # crítico operação A1: o preço DESTE bar (fundador)
                           fica_ate=_data_br(_cancelar_fica_ate(ass)), erro='')


@pubshow_bp.route('/planos')
def planos():
    # Plano único (S6, 16/10/26): a página de planos virou o bloco de preço da landing. Link velho
    # (Google, e-mail, painel) cai lá; logado, o botão do bloco já é "Assinar".
    return redirect('/pubshow/#preco', code=301)


# ── Cobrança Automática — Helpers ─────────────────────────────────────────────

_GRACE_PERIOD_DAYS = 3   # dias de carência após vencimento antes de desativar

def _assinatura_ativar(business_id: int, plano: str, sub_id: str = None,
                       proximo_venc: str = None):
    """Ativa plano de um bar no DB."""
    plano = plano if plano in PLANOS else 'bar'   # plano único: chave antiga vira 'bar' (15/10/26)
    conn = get_pubshow_db()
    conn.execute(
        'UPDATE pubshow_businesses SET plano=?, plano_ativo=1, ativo_ate=NULL WHERE id=?',
        (plano, business_id)
    )
    conn.execute(
        '''UPDATE pubshow_assinaturas
           SET status="ativo", plano=?, inadimplente_desde=NULL,
               asaas_sub_status="ACTIVE", ultima_sync=?, proximo_vencimento=?
           WHERE business_id=?''',
        (plano, datetime.now().isoformat(), proximo_venc, business_id)
    )
    conn.commit(); conn.close()
    log.info('[PUBSHOW] Assinatura ATIVADA: business_id=%s plano=%s', business_id, plano)


def _assinatura_inadimplente(business_id: int, ass_id: int):
    """Marca assinatura como inadimplente. Desativa após carência."""
    conn = get_pubshow_db()
    ass = conn.execute(
        'SELECT inadimplente_desde FROM pubshow_assinaturas WHERE id=?', (ass_id,)
    ).fetchone()
    agora = datetime.now()

    if not ass or not ass['inadimplente_desde']:
        # Primeira vez — registra início da inadimplência, mantém ativo
        conn.execute(
            "UPDATE pubshow_assinaturas SET status='inadimplente', inadimplente_desde=? WHERE id=?",
            (agora.isoformat(), ass_id)
        )
        conn.commit(); conn.close()
        log.info('[PUBSHOW] Assinatura INADIMPLENTE (inicio carencia): business_id=%s', business_id)
    else:
        # Verifica se passou a carência
        try:
            desde = datetime.fromisoformat(ass['inadimplente_desde'][:19])
            if (agora - desde).days >= _GRACE_PERIOD_DAYS:
                if _nivel_por_id(conn, business_id) != 'zero':   # 💎 23/11/26: o Zero nunca fecha por mensalidade
                    conn.execute('UPDATE pubshow_businesses SET plano_ativo=0 WHERE id=?', (business_id,))
                conn.execute(
                    "UPDATE pubshow_assinaturas SET status='suspenso' WHERE id=?", (ass_id,)
                )
                conn.commit()
                log.info('[PUBSHOW] Assinatura SUSPENSA (apos carencia): business_id=%s', business_id)
            else:
                conn.commit()
        except Exception as e:
            log.error('[PUBSHOW] Erro carencia: %s', e)
        conn.close()


def _assinatura_cancelar(business_id: int):
    """Cancela e desativa assinatura."""
    conn = get_pubshow_db()
    # 💎 23/11/26 (planos): webhook e sync de assinatura cancelada não fecham o Zero (ele não tem mensalidade)
    if _nivel_por_id(conn, business_id) != 'zero':
        conn.execute('UPDATE pubshow_businesses SET plano_ativo=0 WHERE id=?', (business_id,))
    conn.execute(
        "UPDATE pubshow_assinaturas SET status='cancelado', asaas_sub_status='CANCELLED' WHERE business_id=?",
        (business_id,)
    )
    conn.commit(); conn.close()
    log.info('[PUBSHOW] Assinatura CANCELADA: business_id=%s', business_id)


def _notify_assinatura(b_id: int, tipo: str):
    """Envia notificações (email + WA) sobre eventos de assinatura."""
    try:
        conn = get_pubshow_db()
        b = conn.execute('SELECT * FROM pubshow_businesses WHERE id=?', (b_id,)).fetchone()
        ass = conn.execute('SELECT * FROM pubshow_assinaturas WHERE business_id=?', (b_id,)).fetchone()
        conn.close()
        if not b:
            return
        bd = dict(b)
        _nome_html = _html_escape(((bd.get('nome') or '').split() or [''])[0])   # 15/10/26: escapa no HTML
        base_url = os.environ.get('BASE_URL', 'https://www.4kitem.com.br')
        planos_url = f'{base_url}/pubshow/planos'
        # plano único (15/10/26); VDA-04 (16/10/26): com o preço guardado DESTE bar, o mesmo que o /assinar cobra
        nome_plano, preco_plano = PLANO['nome'], _plano_do_bar(bd)['preco_fmt']
        proximo = (ass['proximo_vencimento'] or '')[:10] if ass else ''
        try:
            proximo_fmt = datetime.fromisoformat(proximo).strftime('%d/%m/%Y') if proximo else ''
        except Exception:
            proximo_fmt = proximo

        if tipo == 'pagamento_confirmado':
            assunto = f'✅ Pagamento confirmado — PUBSHOW {nome_plano}'
            corpo = f"""
              <h1 style="color:#f9fafb;font-size:22px;font-weight:800;margin:0 0 8px;">
                Pagamento confirmado! ✅
              </h1>
              <p style="color:#9ca3af;font-size:15px;margin:0 0 24px;line-height:1.6;">
                Oi {_nome_html}, seu pagamento do plano <strong style="color:#4ade80">{nome_plano}</strong>
                foi confirmado. Jukebox ativo e funcionando!
              </p>
              <table width="100%" cellpadding="0" cellspacing="0" style="background:#0d1f0d;border-radius:12px;border:1px solid #166534;margin-bottom:24px;">
                <tr><td style="padding:20px;">
                  <p style="color:#4ade80;font-size:14px;font-weight:700;margin:0 0 8px;">Detalhes da assinatura</p>
                  <p style="color:#e5e7eb;font-size:13px;margin:4px 0;">📦 Plano: <strong>{nome_plano}</strong> — {preco_plano}/mês</p>
                  {'<p style="color:#e5e7eb;font-size:13px;margin:4px 0;">📅 Próximo vencimento: <strong>' + proximo_fmt + '</strong></p>' if proximo_fmt else ''}
                </td></tr>
              </table>
              <table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
                <a href="{base_url}/pubshow/painel" style="display:inline-block;background:#4ade80;color:#08080f;font-weight:800;font-size:15px;padding:12px 32px;border-radius:8px;text-decoration:none;">
                  Ir para o Painel →
                </a>
              </td></tr></table>
            """
            wa_msg = (f'✅ *PUBSHOW — Pagamento confirmado*\n'
                      f'Bar: {bd["nome"]}\nPlano: {nome_plano}\n'
                      + (f'Próximo: {proximo_fmt}' if proximo_fmt else ''))

        elif tipo == 'inadimplente':
            assunto = f'⚠️ Pagamento pendente — PUBSHOW {nome_plano}'
            corpo = f"""
              <h1 style="color:#f9fafb;font-size:22px;font-weight:800;margin:0 0 8px;">
                Pagamento pendente ⚠️
              </h1>
              <p style="color:#9ca3af;font-size:15px;margin:0 0 24px;line-height:1.6;">
                Oi {_nome_html}, identificamos um pagamento pendente da sua assinatura PUBSHOW.
                Você tem <strong style="color:#f59e0b">{_GRACE_PERIOD_DAYS} dias de carência</strong> antes do Jukebox ser pausado.
              </p>
              <table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
                <a href="{planos_url}" style="display:inline-block;background:#f59e0b;color:#08080f;font-weight:800;font-size:15px;padding:12px 32px;border-radius:8px;text-decoration:none;">
                  Regularizar pagamento →
                </a>
              </td></tr></table>
            """
            wa_msg = (f'⚠️ *PUBSHOW — Pagamento pendente*\n'
                      f'Bar: {bd["nome"]}\nPlano: {nome_plano}\n'
                      f'Carência: {_GRACE_PERIOD_DAYS} dias')

        elif tipo == 'suspenso':
            assunto = f'🔴 Jukebox pausado — regularize seu pagamento'
            corpo = f"""
              <h1 style="color:#f9fafb;font-size:22px;font-weight:800;margin:0 0 8px;">
                Jukebox pausado 🔴
              </h1>
              <p style="color:#9ca3af;font-size:15px;margin:0 0 24px;line-height:1.6;">
                Oi {_nome_html}, o período de carência encerrou e seu Jukebox foi temporariamente pausado.
                Regularize o pagamento para reativar imediatamente.
              </p>
              <table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
                <a href="{planos_url}" style="display:inline-block;background:#ef4444;color:#fff;font-weight:800;font-size:15px;padding:12px 32px;border-radius:8px;text-decoration:none;">
                  Reativar Jukebox →
                </a>
              </td></tr></table>
            """
            wa_msg = (f'🔴 *PUBSHOW — Jukebox PAUSADO*\n'
                      f'Bar: {bd["nome"]}\nAção necessária: regularizar pagamento')
        else:
            return

        # Envia email
        try:
            _pubshow_enviar_email(bd['email'], assunto,
                                  _email_html_base('PUBSHOW — Assinatura', corpo))
        except Exception as e:
            log.error('[PUBSHOW] Email assinatura erro: %s', e)

        # Envia WA para o bar e para o admin
        try:
            _pubshow_send_wa(re.sub(r'\D', '', bd['telefone'] or ''), wa_msg)
            admin_phone = os.environ.get('PUBSHOW_ADMIN_PHONE', '')
            if admin_phone:
                _pubshow_send_wa(admin_phone,
                                 f'[ADMIN] {wa_msg}\nEmail: {bd["email"]}')
        except Exception as e:
            log.error('[PUBSHOW] WA assinatura erro: %s', e)

    except Exception as e:
        log.error('[PUBSHOW] _notify_assinatura erro: %s', e)


def _sync_assinaturas_asaas():
    """Sync proativo com Asaas — verifica status real de todas as assinaturas ativas.
    Rate-limited: 1x por hora por processo."""
    global _email_last_check
    # Reutiliza rate-limit slot separado via módulo-level var
    pass  # Implementação via _cron/sync-assinaturas (com rate limit próprio)


# ── WEBHOOK ASAAS ─────────────────────────────────────────────────────────────

def _pedido_id_de_ext_ref(ext_ref):
    """'jukebox_<id>' → id (int) ou None."""
    if not ext_ref or not ext_ref.startswith('jukebox_'):
        return None
    _parts = ext_ref.split('_', 1)
    if len(_parts) < 2 or not _parts[1].isdigit():
        log.warning('[PUBSHOW] Webhook jukebox: ext_ref inválida: %s', ext_ref)
        return None
    return int(_parts[1])


def _confirmar_jukebox_por_ext_ref(ext_ref, pay_id='', valor=None):
    """Confirma um pedido de jukebox a partir do externalReference 'jukebox_<id>'.
    Idempotente. Chamada pelos DOIS webhooks (assinatura e jukebox) — assim um
    único webhook configurado no Asaas (qualquer das duas URLs) confirma tudo.
    No-op se o ext_ref não for de jukebox.
    15/10/26: só confirma se o payment.id for o DESTE pedido e o valor for o cobrado;
    grava pago_em (a hora do dinheiro, que alimenta todas as somas).
    """
    pedido_id = _pedido_id_de_ext_ref(ext_ref)
    if pedido_id is None:
        return
    try:
        conn = get_pubshow_db()
        ped = conn.execute('SELECT status, asaas_payment_id, valor_cobrado FROM pubshow_pedidos WHERE id=?',
                           (pedido_id,)).fetchone()
        if not ped or not pay_id or ped['asaas_payment_id'] != pay_id:
            conn.close()
            log.warning('[PUBSHOW] Webhook jukebox IGNORADO: pedido #%s, payment %s não é o da cobrança (%s)',
                        pedido_id, pay_id, ped['asaas_payment_id'] if ped else 'sem pedido')
            return
        if ped['valor_cobrado'] is not None:
            try:
                _valor_ok = valor is not None and abs(float(valor) - float(ped['valor_cobrado'])) < 0.005
            except (TypeError, ValueError):
                _valor_ok = False
            if not _valor_ok:
                conn.close()
                log.warning('[PUBSHOW] Webhook jukebox IGNORADO: pedido #%s, valor %s ≠ cobrado %s',
                            pedido_id, valor, ped['valor_cobrado'])
                return
        _novo = _status_apos_pix(conn, pedido_id)
        # estornado_em: o PIX já foi devolvido — um RECEIVED atrasado (ex.: da outra URL de webhook,
        # que deduplica com outro prefixo) não pode pôr o dinheiro de volta nas somas (15/10/26)
        n = conn.execute(
            "UPDATE pubshow_pedidos SET status=?, pago_em=COALESCE(pago_em, datetime('now')) "
            "WHERE id=? AND status='aguardando_pix' AND estornado_em IS NULL",
            (_novo, pedido_id)
        ).rowcount
        if n:
            _vez_pelo_pix(conn, pedido_id)   # 🔢 23/11/26: o ⚡/👑 entra na fila na hora do PIX
        if not n:
            # PIX caiu num pedido que já saiu do aguardando_pix (ex.: recusado): registra o dinheiro
            # (pago_em) sem mexer no status — fica visível pra estorno; as somas não contam recusado.
            if conn.execute("UPDATE pubshow_pedidos SET pago_em=datetime('now') "
                            "WHERE id=? AND pago_em IS NULL AND estornado_em IS NULL",
                            (pedido_id,)).rowcount:
                log.warning('[PUBSHOW] PIX caiu no pedido #%s com status %s — conferir estorno', pedido_id, ped['status'])
        conn.commit(); conn.close()
        log.info('[PUBSHOW] Jukebox PIX confirmado — pedido #%s (Asaas %s) → %s', pedido_id, pay_id, _novo)
        if n and _novo == 'sistema':
            _avisar_donate_sistema(pedido_id)   # 27/10/26 (D6): só o Diogo fica sabendo
    except Exception as ex:
        log.error('[PUBSHOW] Confirmar jukebox erro: %s', ex, exc_info=True)


def _estornar_jukebox_por_ext_ref(ext_ref, pay_id=''):
    """PAYMENT_REFUNDED (15/10/26): o dinheiro voltou pro cliente → tira o pago_em (sai das somas)."""
    pedido_id = _pedido_id_de_ext_ref(ext_ref)
    if pedido_id is None or not pay_id:
        return
    try:
        conn = get_pubshow_db()
        n = conn.execute("UPDATE pubshow_pedidos SET pago_em=NULL, estornado_em=COALESCE(estornado_em, datetime('now')) "
                         "WHERE id=? AND asaas_payment_id=?",
                         (pedido_id, pay_id)).rowcount
        conn.commit(); conn.close()
        log.info('[PUBSHOW] Jukebox PIX ESTORNADO — pedido #%s (Asaas %s): %s', pedido_id, pay_id,
                 'fora das somas' if n else 'pedido não confere')
    except Exception as ex:
        log.error('[PUBSHOW] Estornar jukebox erro: %s', ex, exc_info=True)


def _webhook_token_ok():
    """(ok, resposta_de_erro). Fecha sem ASAAS_WEBHOOK_TOKEN; compara em tempo constante (15/10/26)."""
    token_esp = os.environ.get('ASAAS_WEBHOOK_TOKEN', '').strip().strip('"').strip("'")
    token_rec = (request.headers.get('asaas-access-token', '') or '').strip().strip('"').strip("'")
    if not token_esp:
        log.warning('[PUBSHOW] Webhook recebido mas ASAAS_WEBHOOK_TOKEN não configurado — bloqueado')
        return False, (jsonify({'error': 'not configured'}), 403)
    if not hmac.compare_digest(token_rec.encode(), token_esp.encode()):
        return False, (jsonify({'error': 'unauthorized'}), 401)
    return True, None


def _webhook_ja_processado(chave):
    """True se esta chave (id do evento, por webhook) já teve efeito — o Asaas reenvia (15/10/26)."""
    if not chave:
        return False
    try:
        conn = get_pubshow_db()
        n = conn.execute('INSERT OR IGNORE INTO pubshow_webhook_eventos (id) VALUES (?)',
                         (str(chave)[:200],)).rowcount
        conn.commit(); conn.close()
        return n == 0
    except Exception as ex:
        log.error('[PUBSHOW] Dedup webhook erro: %s', ex)
        return False


def _webhook_desmarcar(*chaves):
    """Apaga a marca de 'já processado' quando o efeito FALHOU, pro próximo evento/reenvio do Asaas
    tentar de novo (16/10/26, C3: CONFIRMED falhava com 'database is locked' e o RECEIVED era pulado)."""
    try:
        conn = get_pubshow_db()
        for ch in chaves:
            if ch:
                conn.execute('DELETE FROM pubshow_webhook_eventos WHERE id=?', (str(ch)[:200],))
        conn.commit(); conn.close()
    except Exception as ex:
        log.error('[PUBSHOW] Desmarcar webhook erro: %s', ex)


@pubshow_bp.route('/webhook/asaas', methods=['GET', 'POST'])
def webhook_asaas():
    """Recebe eventos de assinatura do Asaas.

    Configurar no painel Asaas → Configurações → Webhooks:
      URL: https://<dominio>/pubshow/webhook/asaas
      Eventos: PAYMENT_RECEIVED, PAYMENT_CONFIRMED, PAYMENT_OVERDUE,
               SUBSCRIPTION_ACTIVATED, SUBSCRIPTION_CANCELLED, SUBSCRIPTION_INACTIVATED
    """
    if request.method == 'GET':
        return jsonify({'status': 'ok'}), 200

    # A8 fix: rejeita se token não configurado OU se token não bate (compare_digest, 15/10/26)
    _ok, _resp = _webhook_token_ok()
    if not _ok:
        return _resp

    dados     = request.get_json(silent=True) or {}
    evento    = dados.get('event', '')
    pagamento = dados.get('payment') or {}
    sub_obj   = dados.get('subscription') or {}  # para eventos SUBSCRIPTION_*
    ext_ref   = pagamento.get('externalReference', '') or sub_obj.get('externalReference', '') or ''
    sub_id    = pagamento.get('subscription', '') or sub_obj.get('id', '')

    log.info('[PUBSHOW] Webhook Asaas evento=%s ext_ref=%s sub_id=%s', evento, ext_ref, sub_id)

    # O Asaas entrega "pelo menos 1 vez": o mesmo evento só tem efeito 1 vez (15/10/26)
    if _webhook_ja_processado(f'ass:{dados.get("id")}' if dados.get('id') else ''):
        return jsonify({'status': 'ok', 'duplicado': True}), 200

    # ── Pagamento confirmado / assinatura ativada ─────────────────────────────
    if evento in ('PAYMENT_RECEIVED', 'PAYMENT_CONFIRMED', 'SUBSCRIPTION_ACTIVATED'):
        # Um único webhook serve assinatura E jukebox — confirma o jukebox se for o caso
        _confirmar_jukebox_por_ext_ref(ext_ref, pagamento.get('id', ''), pagamento.get('value'))
        # CONFIRMED + RECEIVED do MESMO pagamento (cartão) ativavam e avisavam 2x (15/10/26)
        _pay_dup = bool(pagamento.get('id')) and ext_ref.startswith('pubshow_') and \
            _webhook_ja_processado(f'ass_pago:{pagamento.get("id")}')
        if ext_ref.startswith('pubshow_') and not _pay_dup:
            partes = ext_ref.split('_')
            if len(partes) >= 3:
                _ativou = False
                try:
                    bid   = int(partes[1])
                    plano = partes[2]
                    # assinatura antiga (pubshow_<id>_pro|starter|rede) ativa o plano único (15/10/26)
                    if plano in PLANOS_LEGADOS:
                        plano = 'bar'
                    if plano in PLANOS:
                        # Busca próximo vencimento na assinatura Asaas
                        proximo_venc = None
                        if sub_id:
                            try:
                                sub_data = _asaas_req('GET', f'/subscriptions/{sub_id}')
                                proximo_venc = sub_data.get('nextDueDate')
                            except Exception:
                                pass
                        _assinatura_ativar(bid, plano, sub_id, proximo_venc)
                        _ativou = True
                        # 17/10/26 (decisão 8): PAGAMENTO de verdade (não só "assinatura ativada") = vaga de fundador
                        if evento in ('PAYMENT_RECEIVED', 'PAYMENT_CONFIRMED') and float(pagamento.get('value') or 0) > 0:
                            _virar_fundador(bid)
                        _notify_assinatura(bid, 'pagamento_confirmado')
                except Exception as ex:
                    log.error('[PUBSHOW] Webhook ativar erro: %s', ex)
                    if not _ativou:
                        # não ativou: o RECEIVED/reenvio do mesmo pagamento precisa poder ativar (16/10/26, C3)
                        _webhook_desmarcar(f'ass_pago:{pagamento.get("id")}' if pagamento.get('id') else '',
                                           f'ass:{dados.get("id")}' if dados.get('id') else '')

    # ── Pagamento em atraso — carência de N dias ──────────────────────────────
    elif evento == 'PAYMENT_OVERDUE':
        if sub_id:
            try:
                conn = get_pubshow_db()
                ass = conn.execute(
                    'SELECT * FROM pubshow_assinaturas WHERE asaas_subscription_id=?', (sub_id,)
                ).fetchone()
                conn.close()
                ass = dict(ass) if ass else None   # sqlite3.Row não tem .get() (15/10/26)
                if ass:
                    bid_overdue = ass['business_id']
                    _assinatura_inadimplente(bid_overdue, ass['id'])
                    # Notifica apenas se acabou de entrar em inadimplência
                    if not ass.get('inadimplente_desde'):
                        _notify_assinatura(bid_overdue, 'inadimplente')
                elif ext_ref.startswith('pubshow_'):
                    partes = ext_ref.split('_')
                    if len(partes) >= 3:
                        bid_overdue = int(partes[1])
                        plano_overdue = partes[2]
                        conn2 = get_pubshow_db()
                        ass2 = conn2.execute(
                            'SELECT * FROM pubshow_assinaturas WHERE business_id=?', (bid_overdue,)
                        ).fetchone()
                        conn2.close()
                        if ass2:
                            _assinatura_inadimplente(bid_overdue, ass2['id'])
            except Exception as ex:
                log.error('[PUBSHOW] Webhook overdue erro: %s', ex)

    # ── PIX do jukebox devolvido ao cliente → sai das somas (15/10/26) ────────
    elif evento == 'PAYMENT_REFUNDED':
        _estornar_jukebox_por_ext_ref(ext_ref, pagamento.get('id', ''))

    # ── Assinatura cancelada / inativada ──────────────────────────────────────
    # (os eventos reais do Asaas são SUBSCRIPTION_INACTIVATED/DELETED; CANCELLED fica por compatibilidade)
    elif evento in ('SUBSCRIPTION_CANCELLED', 'SUBSCRIPTION_INACTIVATED', 'SUBSCRIPTION_DELETED'):
        target_sub = sub_id or (sub_obj.get('id') if sub_obj else '')
        if target_sub:
            try:
                conn = get_pubshow_db()
                ass = conn.execute(
                    'SELECT * FROM pubshow_assinaturas WHERE asaas_subscription_id=?', (target_sub,)
                ).fetchone()
                conn.close()
                if ass:
                    _assinatura_cancelar(ass['business_id'])
            except Exception as ex:
                log.error('[PUBSHOW] Webhook cancelar erro: %s', ex)

    return jsonify({'status': 'ok'}), 200


# ── WEBHOOK ASAAS — JUKEBOX (cobranças avulsas PIX) ──────────────────────────

@pubshow_bp.route('/webhook/asaas-jukebox', methods=['GET', 'POST'])
def webhook_asaas_jukebox():
    """Recebe confirmação de pagamento PIX do Asaas para pedidos de Jukebox.

    Configurar no painel Asaas:
      URL: https://<seu-dominio>/pubshow/webhook/asaas-jukebox
      Eventos: PAYMENT_RECEIVED, PAYMENT_CONFIRMED
    """
    if request.method == 'GET':
        return jsonify({'status': 'ok'}), 200

    # A8 fix: rejeita se token não configurado OU se token não bate (compare_digest, 15/10/26)
    _ok, _resp = _webhook_token_ok()
    if not _ok:
        return _resp

    dados     = request.get_json(silent=True) or {}
    evento    = dados.get('event', '')
    pagamento = dados.get('payment') or {}
    ext_ref   = pagamento.get('externalReference', '') or ''
    pay_id    = pagamento.get('id', '')

    log.info('[PUBSHOW] Webhook Jukebox: evento=%s ref=%s', evento, ext_ref)

    # O Asaas entrega "pelo menos 1 vez": o mesmo evento só tem efeito 1 vez (15/10/26)
    if _webhook_ja_processado(f'jk:{dados.get("id")}' if dados.get('id') else ''):
        return jsonify({'status': 'ok', 'duplicado': True}), 200

    if evento in ('PAYMENT_RECEIVED', 'PAYMENT_CONFIRMED'):
        _confirmar_jukebox_por_ext_ref(ext_ref, pay_id, pagamento.get('value'))
    elif evento == 'PAYMENT_REFUNDED':
        _estornar_jukebox_por_ext_ref(ext_ref, pay_id)

    return jsonify({'status': 'ok'}), 200
