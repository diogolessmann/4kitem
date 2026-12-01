# -*- coding: utf-8 -*-
"""🎂 29/11/26 (Diogo, missão leva29 item 3): os TEMAS do parabéns que o cliente escolhe no celular. UM lugar só: pra
crescer, é só pôr mais uma ficha na lista TEMAS (nada de código novo). O pubshow.py lê daqui; a TV pega as frases pelo
/pubshow/api/parabens-temas/<code> (fora da página, pra não pesar a TV) e o celular mostra nome, emoji e descrição.

Ficha:
  id        chave curta (vai no banco: pubshow_pedidos.parab_tema). NUNCA mude o id de uma ficha que já está no ar.
  nome      o nome que o cliente e a TV leem ("ROCKversário").
  emoji     o emoji do tema (celular, chamadas e nome grande na TV).
  cor       a cor do tema (borda da faixa e do nome grande).
  desc      1 linha pro celular (sem preço, sem a palavra do site de vídeos).
  videos    [(id do clipe, começo, fim), ...] em segundos: o 1º é o principal, o 2º a reserva (a TV tenta na ordem).
            O trecho (fim - começo) tem de ter de 30 a 40 s e o clipe tem de TOCAR EMBUTIDO (conferido em
            leva29/ped/embed: oEmbed + player de verdade). Trocou o clipe = conferir de novo.
  antes     >= 10 frases das chamadas nas músicas de antes (tarja). {n} = o 1º nome do aniversariante.
            🎂 30/11/26: a TV não usa mais (os avisos agora são os 2 do dono, AVISO_DUAS/AVISO_ULTIMA, iguais em todo
            tema); a lista fica na ficha (o teste confere e um tema novo pode voltar a usar).
  proxima   frases da música IMEDIATAMENTE antes (mais fortes). {n} = o nome. 🎂 30/11/26: idem (AVISO_ULTIMA).
  durante   >= 10 frases GRANDES por cima do trecho do clipe ({n} = o nome, a TV escreve em maiúsculas).
  depois    >= 10 frases dos 10-15 s depois do clipe ({n} = o nome).
Regras das frases (Diogo, 29/11): todas NOSSAS, tom de zoeira carinhosa de bar, cada tema com a sua voz. PROIBIDO: idade,
peso, aparência, palavrão, álcool em excesso, qualquer coisa ofensiva, letra de música, gênero chutado pelo nome ("de {n}",
"pra {n}", nunca "do"/"da"). O t_pedidos_29nov confere a lista inteira (tamanho, {n}, palavras proibidas, trecho).

Na TV (static/pubshow/tv_pedidos.js; o texto mora aqui porque comentário no .js pesa na caixinha, 30/11/26):
🎂 O parabéns com tema (o pedido traz tema, tv = [[clipe, começo, fim], reserva], tn = nome do tema, te, tc):
  ANTES   🎂 30/11/26 (Garage, leva30): o servidor segura o 🎂 até 2 músicas (qualquer tipo; teto 15 min). Enquanto
          isso o /api/status manda parabens_vem {id, n, tema, c, faltam}; faltam = músicas até o 🎂 contando a que
          toca. A TV avisa o servidor a cada música nova (/api/tv-musica); a que JÁ tocava quando o 🎂 apareceu
          (c = 0) conta como a 1ª se ainda tem avisos.atual_s (90 s) pela frente. Os 2 avisos do dono, iguais em
          todo tema, na tarja, 30 s cada (eram 15) e de novo no meio da música (nunca nos 36 s finais: PRÓXIMA e
          AÍ VEM): faltam 2 = "Daqui a duas músicas, parabéns para LUCAS!"; na música logo antes (o 🎂 já é o
          momento pendente) = "Depois desta música, parabéns para LUCAS. Todo mundo cantando!" e o "AÍ VEM".
  DURANTE abertura nossa de 7,2 s (tema, nome grande, 3 · 2 · 1 · CANTA!), o trecho do clipe do tema pelo player de
          sempre (começo:fim) com "PARABÉNS, NOME!" grande em cima do clipe e 1 frase do tema embaixo, mais nada;
          clipe que não abre = a reserva; nenhum abriu = direto pro DEPOIS.
  DEPOIS  14 s: 3 frases do tema + a frase do bar ("O {bar} deseja feliz aniversário..."). Nenhuma frase repete na
          mesma noite nesta TV (guardadas no aparelho; acabou o banco, ele recomeça).
  A música que o cliente escolheu nasce no servidor quando o 🎂 vira "exibido" (fura a fila) e toca logo depois.
  FIM (revisão B1, 30/11/26): o 🎂 ganha o intervalo mesmo quando a próxima música é a de um 💌 😏 📣. Se no fim
          da cena o momento pendente é o dono da música que vem (pedido_musica.rec.id), o cartão dele passa antes
          dela (🎂 → cartão → música); sem isso o cartão pago nunca aparecia (_depoisParab).
💌 🍻 😏 (de → pra): a cena/cartão diz "DIOGO dedica pra THAIS" e o texto; o cartão avisa a música que vem junto; a
música do momento toca com o recado na tarja (pedido_musica.rec).

Notas do tv_pedidos.js (saíram de lá em 01/12/26 pra caber a plateia no peso da caixinha; cada uma com a
linha de código que ela explica):
  - 🎂 30/11/26 (Garage): os 2 avisos (o servidor manda em avisos, do pubshow_parabens_temas; estes são a reserva)  →  var AV = {duas: 'Daqui a duas músicas, parabéns para {n}!',
  - ── funções puras (o t_pedidos_29nov roda no node) ──  →  function nome1(s) {
  - 30/11/26 (pente fino C1): o nome como o cliente escreveu, até 20 letras cortando por PALAVRA (igual ao _pcCorta da TV e ao _nomeTV do celular): "Seu Antônio", nunca "SEU". O nome antigo da função fica (o teste usa)  →  function nome1(s) {
  - a letra do nome grande encolhe com o tamanho (20vh cabe ~9 letras numa linha)  →  function _tamNome(n) { var l = String(n || '').length; return l <= 9 ? '20vh' : l <= 14 ? 
  - k índices de 0..total-1 que ainda não saíram (usados); sem sobra, recomeça (e não repete o último que saiu)  →  function escolhe(total, usados, k, rnd) {
  - 🎂 30/11/26: o aviso da música em que faltam 2 (a que toca + 1); fora disso, nada ('')  →  function chamadaTxt(v, t) {
  - AV.s (30 s), fora dos 36 s finais (PRÓXIMA e AÍ VEM); no mínimo 15 s  →  function avisoMs(rest) {
  - ── as frases sem repetir na noite (aparelho; sem localStorage = só na memória) ──  →  var _mem = {};
  - ── o estilo (fora do tv.html) ──  →  try {
  - a tela nossa (abertura e depois) dentro do palco: emoji, linha do tema, linha grande, frase  →  function _monta(k) {
  - ── 🎂 a cena com tema ──  →  function _cena(p, depois) {
  - a faixa de cima do clipe: "PARABÉNS, NOME!" + 1 frase do tema (por cima do clipe, nunca da coluna)  →  function _banda(k, frase) {
  - modo leve: 15 s  →  iniciarStallDetector(typeof _prazoTrava === 'function' ? _prazoTrava(true) : 8000);
  - 🎂 30/11 (revisão B1): no fim do 🎂, se o momento pendente é o dono da música que vem (rec.id), o cartão dele passa antes dela (🎂 → cartão → música)  →  function _depoisParab(p, depois) {
  - ── os embrulhos ──  →  var _mc = W.mostrarCena;
  - 30/11 (B1): o 🍻 mostra o "brinda com" na linha dele  →  var dp = p && p.tipo !== 'brinde' ? dePara(p) : '';
  - 30/11 (pente fino C2): cinza sobre preto não se lia a 4 m  →  de.classList.add('ov-vem');
  - 29/11 junta: o 2º argumento (o player respondeu) é da frente TV  →  W._pularVideo = function (erro, doPlayer) {
  - 🎂 30/11/26 (Garage): na música logo antes, o aviso do dono (30 s; repete no meio, embaixo)  →  return _aviso(ultimaTxt(p), cor, _resta());
  - 💌 o recado na tarja enquanto a música do momento toca (até 5 tentativas, 3 s cada: a tarja pode estar ocupada)  →  function _recado(p, n) {
  - 1 aviso por vez: o 1º aos 20 s (o da última música sai pelo esquenta) e o do meio (da metade em diante)  →  function _vez(ch, t, du) {
  - 🎂 enquanto o parabéns com tema espera: avisa a música nova e põe os avisos; na música logo antes, o do meio  →  var _bk = {id: 0, v: ''}, _ch = {};
  - o player ainda não sabe a duração: decide no próximo segundo  →  if (!(du > 0)) return;
  - 🎂 30/11/26 (Garage): a que JÁ tocava quando o 🎂 chegou conta como a 1ª se ainda tem atual_s pela frente  →  if (!(parseInt(v.c, 10) > 0) && du - t >= (+AV.atual_s || 90)) _contaMusica(vid);
  - o 1º saiu pelo esquenta (aos 8 s)  →  if (_esqJa.has('a' + mp.id)) _ch[cm + '|1'] = 1;
  - 🎉 01/12/26 (etapa 2): a plateia (1 linha que junta) e o 🎁 convite de ~20 s depois do 🎂  →  var PL = {id: 0, q: 0, n: 0}, PLT = '', PLM = 0, CV = null;"""

# a frase do bar no fim de TODO parabéns (fixa, do Diogo): {bar} = o nome do bar
FRASE_BAR = 'O {bar} deseja feliz aniversário, muitos anos de vida e bora tomar uma cerveja!'

# quantas músicas tocam antes do parabéns entrar (as chamadas correm nelas) e o teto em minutos (TV desligada, rotação
# parada: o parabéns nunca espera pra sempre). 🎂 30/11/26 (Garage, leva30): 2 (eram 3 que COMEÇAVAM depois do PIX, na
# prática 4 com a que já tocava). Conta qualquer música (grátis, ⚡, 🚀, da casa). A que JÁ tocava na hora do PIX conta
# como a 1ª se ainda tem ATUAL_MIN_S segundos pela frente (a TV olha o player quando o 🎂 aparece e avisa o servidor);
# com menos que isso, o 🎂 sai depois das 2 seguintes. O público lê "Daqui a duas músicas" numa e "Depois desta" na outra.
MUSICAS_ANTES = 2
ESPERA_MAX_MIN = 15
ATUAL_MIN_S = 90

# 🎂 30/11/26 (Garage, texto do dono): os 2 avisos na TV, IGUAIS em todos os temas ({n} = o nome do aniversariante).
# DUAS: na música em que faltam 2 (a que toca + 1). ULTIMA: na música logo antes. Cada um fica AVISO_S segundos na tarja
# (eram 15) e repete no meio da música
AVISO_DUAS = 'Daqui a duas músicas, parabéns para {n}!'
AVISO_ULTIMA = 'Depois desta música, parabéns para {n}. Todo mundo cantando!'
AVISO_S = 30

TEMAS = [
    {
        'id': 'rock',
        'nome': 'ROCKversário',
        'emoji': '🎸',
        'cor': '#ef4444',
        'desc': 'Parabéns no heavy metal, com guitarra e gritaria',
        'videos': [('BUEOOacagfA', 0, 36), ('FgxpbkkRTbU', 0, 36)],
        'antes': [
            '🎸 Afina a guitarra que vem aí um ROCKversário!',
            '🤘 Prepara o chifrinho: tem parabéns no volume máximo!',
            '🥁 A bateria já tá aquecendo pro ROCKversário de {n}!',
            '🎸 Hoje o solo de guitarra é em homenagem a {n}!',
            '🤘 Rock na veia: o parabéns de {n} tá chegando!',
            '🔊 Segura o grave que o ROCKversário tá vindo!',
            '🎤 Ensaia o grito, galera: vem aí parabéns pra {n}!',
            '🤘 Quem curte rock levanta a mão: o ROCKversário vem aí!',
            '🎸 Palco montado pro ROCKversário de {n}!',
            '⚡ Energia lá em cima: parabéns de {n} no estilo rock!',
            '🥁 Bate o pé no ritmo: ROCKversário a caminho!',
        ],
        'proxima': [
            '🤘 É A PRÓXIMA! Copo na mão pro ROCKversário de {n}!',
            '🎸 É A PRÓXIMA! Todo mundo pronto pra gritar por {n}!',
            '🔥 Depois desta, ROCKversário de {n}! Aquece a voz!',
            '⚡ Na próxima o bar inteiro canta pra {n}!',
            '🤘 Última música antes do ROCKversário de {n}!',
        ],
        'durante': [
            'PARABÉNS, {n}! 🤘',
            '{n}, O ROCK É TEU HOJE! 🎸',
            'FELIZ ROCKVERSÁRIO, {n}! 🤘',
            '{n} NO VOLUME MÁXIMO! 🔊',
            'SOLO DE GUITARRA PRA {n}! 🎸',
            '{n}, LENDA DO ROCK! 🤘',
            'TODO MUNDO GRITA: PARABÉNS, {n}! 🤘',
            '{n}, HOJE O PALCO É TEU! 🎤',
            'HEAVY METAL PRA {n}! 🤘',
            '{n}, ROCK AND ROLL NA VEIA! ⚡',
        ],
        'depois': [
            '🤘 Valeu, galera! {n} merece esse barulho todo!',
            '🎸 Que o ano de {n} seja um solo sem errar nota!',
            '🔊 Mais um ano de rock pra {n}!',
            '🤘 {n}, que venham muitos shows pela frente!',
            '⚡ Esse ROCKversário entrou pra história do bar!',
            '🎸 Que a vida de {n} tenha sempre um refrão bom!',
            '🥁 Muita saúde e muito rock pra {n}!',
            '🤘 Palmas pra {n}, a estrela da noite!',
            '🎤 {n}, o bar inteiro tocou na tua banda hoje!',
            '🔥 Que o ano de {n} seja só sucesso, sem desafinar!',
        ],
    },
    {
        'id': 'xuxa',
        'nome': 'Parabéns da Xuxa',
        'emoji': '🎈',
        'cor': '#ec4899',
        'desc': 'A festa de criança de volta, pra adulto cantar junto',
        # áudio oficial (Som Livre e Xuxa): de "bate palma" até o fim do refrão. Reserva: a mesma gravação no canal da
        # Xuxa (2 s mais curta no começo)
        'videos': [('P52crWWUnOw', 26, 58), ('8mfPhIxQpr0', 25, 57)],
        'antes': [
            '🎈 Separa o chapeuzinho de festa: parabéns da Xuxa a caminho!',
            '🍰 Bolo e guaraná na memória: vem aí parabéns pra {n}!',
            '💋 Os baixinhos de ontem vão cantar pra {n} hoje!',
            '🎉 Quem lembra da festa de criança? Ela volta pra {n}!',
            '🎈 Enche os balões que tem parabéns da Xuxa chegando!',
            '⭐ Hora de voltar no tempo: parabéns pra {n} vem aí!',
            '🍬 Brigadeiro na mão: a festa de {n} tá chegando!',
            '🎶 Aquece a voz que a festa de criança vem aí!',
            '🎈 Prepara a palma: festa de criança pra {n}!',
            '💖 Tem parabéns com cara de matinê chegando!',
        ],
        'proxima': [
            '🎈 É A PRÓXIMA! Chapeuzinho na cabeça pra {n}!',
            '🍰 É A PRÓXIMA! Bate palma pra {n}, baixinhos!',
            '🎉 Depois desta, a festa de {n}! Aquece a palma!',
            '⭐ Na próxima o bar vira festa de criança pra {n}!',
            '💋 Última música antes do parabéns da Xuxa pra {n}!',
        ],
        'durante': [
            'PARABÉNS, {n}! 🎈',
            'HOJE É O DIA DE {n}! 🍰',
            'DIA DE FESTA PRA {n}! 💖',
            'BATE PALMA PRA {n}! 👏',
            '{n}, MAIS UM ANO DE FESTA! 🎉',
            'A FESTA É DE {n}! 🎈',
            'TODO MUNDO CANTA PRA {n}! 🎶',
            '{n}, A ESTRELA DA FESTA! ⭐',
            'MUITO AMOR PRA {n}! 💖',
            'BALÕES PRA {n}! 🎈',
        ],
        'depois': [
            '🎈 Que o ano de {n} seja doce igual brigadeiro!',
            '🍰 Muita festa e muito bolo pra {n} esse ano!',
            '💖 {n}, que a alegria de criança nunca acabe!',
            '⭐ Os baixinhos do bar mandaram beijo pra {n}!',
            '🎉 Festa boa é assim: todo mundo cantando junto!',
            '🎈 Que venham muitos balões na vida de {n}!',
            '💋 Um beijo carinhoso do bar inteiro pra {n}!',
            '🍬 Que sobre docinho de festa no ano de {n}!',
            '⭐ {n}, brilha mais que estrelinha de bolo!',
            '👏 Palmas pra {n}, a estrela da festa!',
        ],
    },
    {
        'id': 'tradicional',
        'nome': 'Parabéns tradicional',
        'emoji': '🎂',
        'cor': '#f59e0b',
        'desc': 'O parabéns de sempre, com a letra na tela pra todo mundo cantar',
        # karaokê aprovado pelo Diogo em 18/11 (parab/karaoke): principal (desde o "4...3...2...1" da letra, 4 s, até
        # antes da tela final, 34 s) e reserva
        'videos': [('gph3wve7pb4', 4, 34), ('yZ5Kjv_f8Jg', 0, 40)],
        'antes': [
            '🎂 Tem aniversário na casa: vem aí parabéns pra {n}!',
            '🕯️ Acende a vela que o parabéns de {n} tá chegando!',
            '🎂 Separa a voz que logo mais todo mundo canta pra {n}!',
            '💛 Um dia especial pra {n}: o parabéns vem aí!',
            '🎉 Família e amigos, preparem as palmas pra {n}!',
            '🎂 Já já o bar inteiro canta junto pra {n}!',
            '🥳 Tem festa chegando: parabéns pra {n}!',
            '💛 Quem gosta de {n} já pode ir aquecendo a voz!',
            '🎈 Bolo imaginário na mesa: o parabéns de {n} a caminho!',
            '👏 Prepara as palmas: logo mais tem parabéns!',
        ],
        'proxima': [
            '🎂 É A PRÓXIMA! Todo mundo pronto pra cantar pra {n}!',
            '🕯️ É A PRÓXIMA! Velinha acesa pra {n}!',
            '🥳 Depois desta, parabéns pra {n}! Aquece a voz!',
            '👏 Na próxima o bar inteiro canta pra {n}!',
            '💛 Última música antes do parabéns de {n}!',
        ],
        'durante': [
            'PARABÉNS, {n}! 🎂',
            'FELIZ ANIVERSÁRIO, {n}! 🥳',
            'O BAR INTEIRO CANTA PRA {n}! 🎶',
            '{n}, HOJE O DIA É TEU! 💛',
            'MUITAS FELICIDADES, {n}! 🎉',
            'PALMAS PRA {n}! 👏',
            '{n}, O BAR TODO TE ABRAÇA! 💛',
            'UM VIVA PRA {n}! 🎉',
            '{n}, FAZ UM PEDIDO! 🕯️',
            'SAÚDE E ALEGRIA, {n}! 🎂',
        ],
        'depois': [
            '💛 Muita saúde, paz e alegria pra {n}!',
            '🎂 Que o novo ano de {n} seja cheio de coisa boa!',
            '🥳 {n}, que nunca falte gente querida por perto!',
            '🕯️ Que o pedido de {n} se realize!',
            '👏 Mais um ano de histórias boas pra {n}!',
            '💛 Família e amigos desejam tudo de bom pra {n}!',
            '🎉 Que venham muitos aniversários juntos!',
            '🎂 {n}, que esse ano seja leve e feliz!',
            '🌟 Sucesso, saúde e muito amor pra {n}!',
            '🥳 Que a vida de {n} seja sempre motivo de festa!',
        ],
    },
]

# o tema que vem marcado no celular
TEMA_PADRAO = 'tradicional'
TRECHO_MIN_S, TRECHO_MAX_S = 30, 40


def por_id():
    """{id: ficha}, na ordem da lista (a ordem do celular)."""
    return {t['id']: t for t in TEMAS}


def ficha(tid):
    """A ficha do tema, ou None (id torto, tema que saiu da lista)."""
    return por_id().get(str(tid or '').strip())


def videos_ok(t):
    """Os clipes da ficha com trecho válido ([id, começo, fim], no máx. 2): o que a TV recebe."""
    out = []
    for v in t.get('videos') or ():
        try:
            vid, ini, fim = str(v[0]), int(v[1]), int(v[2])
        except (TypeError, ValueError, IndexError):
            continue
        if len(vid) == 11 and TRECHO_MIN_S <= fim - ini <= TRECHO_MAX_S:
            out.append([vid, ini, fim])
    return out[:2]


def para_celular():
    """[{id, nome, emoji, desc}] dos temas com clipe válido (o que o cliente escolhe)."""
    return [{'id': t['id'], 'nome': t['nome'], 'emoji': t['emoji'], 'desc': t['desc']} for t in TEMAS if videos_ok(t)]


def para_tv(bar_nome):
    """O JSON das frases que a TV busca 1 vez (fora da página): {bar, frase_bar, temas: {id: {...}}}."""
    return {'frase_bar': FRASE_BAR.replace('{bar}', str(bar_nome or 'bar').strip() or 'bar'),
            'avisos': {'duas': AVISO_DUAS, 'ultima': AVISO_ULTIMA, 's': AVISO_S, 'atual_s': ATUAL_MIN_S},
            'temas': {t['id']: {'nome': t['nome'], 'emoji': t['emoji'], 'cor': t['cor'], 'antes': list(t['antes']),
                                'proxima': list(t['proxima']), 'durante': list(t['durante']),
                                'depois': list(t['depois'])} for t in TEMAS}}
