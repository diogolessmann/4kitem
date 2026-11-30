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
  proxima   frases da música IMEDIATAMENTE antes (mais fortes). {n} = o nome.
  durante   >= 10 frases GRANDES por cima do trecho do clipe ({n} = o nome, a TV escreve em maiúsculas).
  depois    >= 10 frases dos 10-15 s depois do clipe ({n} = o nome).
Regras das frases (Diogo, 29/11): todas NOSSAS, tom de zoeira carinhosa de bar, cada tema com a sua voz. PROIBIDO: idade,
peso, aparência, palavrão, álcool em excesso, qualquer coisa ofensiva, letra de música, gênero chutado pelo nome ("de {n}",
"pra {n}", nunca "do"/"da"). O t_pedidos_29nov confere a lista inteira (tamanho, {n}, palavras proibidas, trecho)."""

# a frase do bar no fim de TODO parabéns (fixa, do Diogo): {bar} = o nome do bar
FRASE_BAR = 'O {bar} deseja feliz aniversário, muitos anos de vida e bora tomar uma cerveja!'

# quantas músicas começam DEPOIS do PIX antes do parabéns entrar (as chamadas correm nelas) e o teto em minutos (TV
# desligada, rotação parada: o parabéns nunca espera pra sempre)
MUSICAS_ANTES = 3
ESPERA_MAX_MIN = 15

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
            'temas': {t['id']: {'nome': t['nome'], 'emoji': t['emoji'], 'cor': t['cor'], 'antes': list(t['antes']),
                                'proxima': list(t['proxima']), 'durante': list(t['durante']),
                                'depois': list(t['depois'])} for t in TEMAS}}
