/* PubShow TV · 29/11/26 (Diogo, leva29 itens 1, 2 e 3): os pedidos pagos com música junto, o "de → pra" e o PARABÉNS
   POR TEMA. Arquivo à parte, carregado DEPOIS do <script> principal do tv.html (a TV tem teto de peso). Ele só EMBRULHA
   funções globais da página (mostrarCena, mostrarOverlay, onPlayerStateChange, _pularVideo, avancarFila, _tocarPedido,
   carregarVideo, _garcomTentar, _filaAtualizar, _esqVai) e lê as variáveis dela; sem este arquivo a TV segue igual.
   Caixinha (Chrome 66): sem ?. nem ??, sem .at( / replaceAll; CSS sem clamp/min/max/inset. Texto de cliente só por
   textContent.

   🎂 O parabéns com tema (o pedido traz tema, tv = [[clipe, começo, fim], reserva], tn = nome do tema, te, tc):
     ANTES   o servidor segura o 🎂 até 3 músicas começarem depois do PIX (teto 15 min). Enquanto isso o /api/status
             manda parabens_vem {id, n, tema, faltam}: 1 chamada por música na tarja ("⏳ Faltam 3 músicas pro
             ROCKversário de LUCAS!" + 1 frase do tema), depois de 20 s de clipe e com mais de 34 s pela frente (nunca
             nos 17 s finais, que são do AÍ VEM). A TV avisa o servidor a cada música nova (/api/tv-musica). Na música
             logo antes (o 🎂 já é o momento pendente) a frase "É A PRÓXIMA!" do tema e o "AÍ VEM".
     DURANTE abertura nossa de 7,2 s (tema, nome grande, 3 · 2 · 1 · CANTA!), o trecho do clipe do tema pelo player de
             sempre (começo:fim) com "PARABÉNS, NOME!" grande em cima do clipe e 1 frase do tema embaixo, mais nada;
             clipe que não abre = a reserva; nenhum abriu = direto pro DEPOIS.
     DEPOIS  14 s: 3 frases do tema + a frase do bar ("O {bar} deseja feliz aniversário..."). Nenhuma frase repete na
             mesma noite nesta TV (guardadas no aparelho; acabou o banco, ele recomeça).
     A música que o cliente escolheu nasce no servidor quando o 🎂 vira "exibido" (fura a fila) e toca logo depois.
   💌 🍻 😏 (de → pra): a cena/cartão diz "DIOGO dedica pra THAIS" e o texto; o cartão avisa a música que vem junto; a
   música do momento toca com o recado na tarja (pedido_musica.rec). */
(function () {
  'use strict';
  var W = window;
  if (typeof W.mostrarCena !== 'function' || typeof W.mostrarOverlay !== 'function') return;

  var VERBO = {dedicatoria: 'dedica pra', brinde: 'brinda com', cantada: 'manda pra'};
  var TEMAS = null, FRASE_BAR = '', _lendo = 0, VEM = null, S = null;

  /* ── funções puras (o t_pedidos_29nov roda no node) ── */
  /* 30/11/26 (pente fino C1): o nome como o cliente escreveu, até 20 letras cortando por PALAVRA (igual ao _pcCorta da
     TV e ao _nomeTV do celular): "Seu Antônio", nunca "SEU". O nome antigo da função fica (o teste usa) */
  function nome1(s) {
    var t = String(s || '').trim().replace(/\s+/g, ' ');
    if (t.length <= 20) return t;
    var p = t.split(' ');
    while (p.length > 1 && p.join(' ').length > 20) p.pop();
    return p.join(' ').slice(0, 20);
  }
  /* a letra do nome grande encolhe com o tamanho (20vh cabe ~9 letras numa linha) */
  function _tamNome(n) { var l = String(n || '').length; return l <= 9 ? '20vh' : l <= 14 ? '15vh' : '12vh'; }
  function preenche(f, n) { return String(f || '').split('{n}').join(n); }
  function dePara(p) {
    var v = p && VERBO[p.tipo], para = p && String(p.para || '').trim();
    if (!v || !para) return '';
    var de = String(p.nome_cliente || '').trim();
    return de ? de + ' ' + v + ' ' + para : 'pra ' + para;
  }
  /* k índices de 0..total-1 que ainda não saíram (usados); sem sobra, recomeça (e não repete o último que saiu) */
  function escolhe(total, usados, k, rnd) {
    var livres = [], i, out = [];
    rnd = rnd || Math.random;
    for (i = 0; i < total; i++) if (usados.indexOf(i) < 0) livres.push(i);
    if (livres.length < k) {
      var ult = usados.length ? usados[usados.length - 1] : -1;
      usados.length = 0;
      livres = [];
      for (i = 0; i < total; i++) if (i !== ult || total <= k) livres.push(i);
    }
    while (out.length < k && livres.length) out.push(livres.splice(Math.floor(rnd() * livres.length), 1)[0]);
    for (i = 0; i < out.length; i++) usados.push(out[i]);
    return out;
  }
  function chamadaTxt(v, t) {
    if (!v || !t) return '';
    var n = String(v.n || '').toUpperCase(), f = (parseInt(v.faltam, 10) || 1) + 1;
    var fr = sorteia(v.tema, 'antes', 1)[0];
    return '⏳ Faltam ' + f + ' músicas pro ' + t.nome + ' de ' + n + '!' + (fr ? ' · ' + preenche(fr, n) : '');
  }

  /* ── as frases sem repetir na noite (aparelho; sem localStorage = só na memória) ── */
  var _mem = {};
  function _noite() {
    var f = W._filaUlt, no = f && f.noite;
    if (no && no.k) return String(no.k);
    return new Date(Date.now() - 12 * 36e5).toISOString().slice(0, 10);
  }
  function sorteia(tema, banco, k) {
    var t = TEMAS && TEMAS[tema], lista = t && t[banco];
    if (!lista || !lista.length) return [];
    var ch = 'ps_ptm_' + (typeof CODE === 'string' ? CODE : ''), g = null;
    try { g = JSON.parse(localStorage.getItem(ch) || 'null'); } catch (e) { g = null; }
    if (!g || g.k !== _noite()) g = _mem.k === _noite() ? _mem : {k: _noite(), u: {}};
    var u = g.u[tema + '|' + banco] = g.u[tema + '|' + banco] || [];
    var idx = escolhe(lista.length, u, k);
    _mem = g;
    try { localStorage.setItem(ch, JSON.stringify(g)); } catch (e) {}
    return idx.map(function (i) { return lista[i]; });
  }

  function _ler() {
    if (TEMAS || Date.now() - _lendo < 30000) return;
    _lendo = Date.now();
    try {
      _fetchTV(BASE_URL + '/api/parabens-temas/' + CODE, {cache: 'no-store'})
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (d && d.temas) { TEMAS = d.temas; FRASE_BAR = String(d.frase_bar || ''); } })
        .catch(function () {});
    } catch (e) {}
  }
  _ler();

  /* ── o estilo (fora do tv.html) ── */
  try {
    var st = document.createElement('style');
    st.textContent =
      '#ptm{position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:5;display:flex;flex-direction:column;' +
      'align-items:center;justify-content:center;text-align:center;color:#fff;font-weight:900;' +
      'background:radial-gradient(circle,rgba(0,0,0,.5),rgba(0,0,0,.92))}' +
      '#ptm-e{font-size:13vh;line-height:1.1}' +
      '#ptm-t{font-size:6.4vh;color:var(--c);text-shadow:0 0 3vh var(--c);padding:0 4vw}' +
      '#ptm-n{font-size:20vh;line-height:1.15;padding:0 3vw;text-shadow:0 0 5vh var(--c),0 1vh 0 #000;word-break:break-word}' +
      '#ptm-f{font-size:5vh;padding:1vh 5vw 0;text-shadow:0 .4vh 1vh #000}' +
      '.ptm-p{animation:ptmP .9s ease-out}' +
      '@keyframes ptmP{0%{transform:scale(2.4);opacity:0}35%{opacity:1}100%{transform:scale(1);opacity:1}}' +
      '#ptm-f.ptm-p{animation:ptmQ .6s ease-out}' +
      '@keyframes ptmQ{0%{transform:translateY(3vh);opacity:0}100%{transform:none;opacity:1}}' +
      '#ptm-b{position:fixed;z-index:93;text-align:center;pointer-events:none;color:#fff;font-weight:900}' +
      '#ptm-b b{display:inline-block;font-size:8.5vh;line-height:1.15;padding:.6vh 3vw;border-radius:2vh;' +
      'background:rgba(0,0,0,.66);border:.5vh solid var(--c);text-shadow:0 0 2.4vh var(--c)}' +
      '#ptm-b i{display:block;font-style:normal;font-size:4vh;margin-top:1vh;text-shadow:0 .3vh 1vh #000,0 0 1vh #000}' +
      '#ov-de.ov-vem{color:#fde68a;font-weight:800;text-shadow:0 .3vh 1vh #000}';
    document.head.appendChild(st);
  } catch (e) {}

  function _tema(p) {
    var t = TEMAS && TEMAS[p.tema];
    return t || {nome: p.tn || 'Parabéns', emoji: p.te || '🎂', cor: p.tc || '#f59e0b', durante: ['PARABÉNS, {n}!'],
                 depois: [], proxima: [], antes: []};
  }
  function _confete(c, x, y, n) {
    try { _fxEstoura(_fx.W * x, _fx.H * y, _fxN(n), {tipo: 'confete', cores: [c, '#fff', '#facc15'], vmin: 6, vmax: 22,
                                                         tam: 12, g: .3, dv: .007}); } catch (e) {}
  }
  /* a tela nossa (abertura e depois) dentro do palco: emoji, linha do tema, linha grande, frase */
  function _monta(k) {
    var alvo = document.getElementById('pc-cena'), d = document.createElement('div');
    d.id = 'ptm';
    d.style.setProperty('--c', k.t.cor || '#f59e0b');
    ['ptm-e', 'ptm-t', 'ptm-n', 'ptm-f'].forEach(function (id) {
      var x = document.createElement('div'); x.id = id; d.appendChild(x);
    });
    if (alvo) alvo.appendChild(d);
    d.children[0].textContent = k.t.emoji || '🎂';
    try { _fxLigar(); } catch (e) {}
    return d;
  }
  function _pulsa(el, txt) {
    el.textContent = txt;
    el.classList.remove('ptm-p');
    void el.offsetWidth;
    el.classList.add('ptm-p');
  }

  /* ── 🎂 a cena com tema ── */
  function _cena(p, depois) {
    pedidoAtual = p;
    if (_momentoPend && _momentoPend.id === p.id) _momentoPend = null;
    var k = S = {p: p, depois: depois, t: _tema(p), nn: nome1(p.nome_cliente).toUpperCase(), i: 0, f: 1, tocou: 0,
                 iv: 0, n: 0};
    _palcoAbrir('', '');
    _marcarExibido(p.id);
    var d = _monta(k);
    d.children[1].textContent = k.t.nome + ' de';
    d.children[2].style.fontSize = _tamNome(k.nn || 'ANIVERSARIANTE');
    _pulsa(d.children[2], k.nn || 'ANIVERSARIANTE');
    d.children[3].textContent = '🎤 Todo mundo canta junto!';
    try { if (!_somArquivo('intro')) _somCena('fanfarra'); } catch (e) {}
    _palcoPasso(700, function () { _confete(k.t.cor, .5, .45, 160); });
    ['3', '2', '1', 'CANTA!'].forEach(function (c, i) {
      _palcoPasso(3200 + i * 1000, function () {
        if (!i) { d.children[1].textContent = k.t.nome + ' de ' + (k.nn || 'ANIVERSARIANTE'); d.children[3].textContent = '';
                  d.children[2].style.fontSize = '20vh'; }
        _pulsa(d.children[2], c);
        if (i === 3) _confete(k.t.cor, .5, .5, 120);
      });
    });
    _palcoPasso(7200, function () { _palcoFechar(); if (S === k) _toca(0); });
  }
  /* a faixa de cima do clipe: "PARABÉNS, NOME!" + 1 frase do tema (por cima do clipe, nunca da coluna) */
  function _banda(k, frase) {
    var b = document.getElementById('ptm-b');
    if (!k) { if (b) b.parentNode.removeChild(b); return; }
    if (!b) {
      b = document.createElement('div'); b.id = 'ptm-b';
      b.appendChild(document.createElement('b')); b.appendChild(document.createElement('i'));
      document.body.appendChild(b);
    }
    b.style.setProperty('--c', k.t.cor || '#f59e0b');
    var pl = document.getElementById('yt-player'), r = pl && pl.getBoundingClientRect ? pl.getBoundingClientRect() : null;
    if (r && r.width > 50) {
      b.style.left = r.left + 'px'; b.style.width = r.width + 'px'; b.style.top = (r.top + r.height * .04) + 'px';
    } else { b.style.left = '0'; b.style.width = '100%'; b.style.top = '3vh'; }
    b.children[0].textContent = 'PARABÉNS, ' + (k.nn || 'ANIVERSARIANTE') + '!';
    b.children[1].textContent = frase || '';
  }
  function _durante(k) {
    var f = TEMAS ? sorteia(k.p.tema, 'durante', 1)[0] : '';
    return f ? preenche(f, k.nn) : '';
  }
  function _toca(i) {
    var k = S, v = k && k.p.tv && k.p.tv[i];
    if (!k) return;
    if (!v || i > 1 || !player || !player.loadVideoById) return _depois();
    _tocandoPago = _tocandoPedido = overlayAtivo = true; _pedidoDesde = Date.now();
    if (_pausaBar) { _pausaPend = function () { if (S === k) _toca(i); }; return; }
    k.f = 2; k.i = i; k.n = 0; k.tocou = 0;
    _pedidoYtId = v[0]; _pedidoId = 0;
    player.loadVideoById({videoId: v[0], startSeconds: v[1], endSeconds: v[2]});
    _aplicarSomDoVideo();
    atualizarNowPlaying({titulo: '🎂 Parabéns, ' + (k.nn || 'aniversariante') + '!', artista: k.t.nome});
    esconderNowPlayingComDelay();
    iniciarStallDetector(typeof _prazoTrava === 'function' ? _prazoTrava(true) : 8000);/* modo leve: 15 s */
    if (typeof W._kPalcoSai === 'function') W._kPalcoSai();
    _banda(k, _durante(k));
    clearInterval(k.iv);
    var teto = 2 * ((v[2] - v[1]) + 30);
    k.iv = setInterval(function () {
      if (S !== k || _pausaBar) return;
      var t = 0;
      try { t = player.getCurrentTime(); } catch (e) {}
      if (++k.n > teto) { if (k.tocou) _depois(); else { _pedidoYtId = null; _toca(k.i + 1); } return; }
      if (k.tocou && t >= v[2] - .3) { _depois(); return; }
      if (k.tocou && k.n % 20 === 0) _banda(k, _durante(k));
    }, 500);
  }
  function _depois() {
    var k = S;
    if (!k || k.f === 3) return;
    k.f = 3;
    clearInterval(k.iv);
    _banda(null);
    _pedidoYtId = null; _tocandoPago = _tocandoPedido = false;
    clearTimeout(stallTimer); clearTimeout(proximoTimer);
    var pc = document.getElementById('proximo-card'); if (pc) pc.classList.remove('show');
    (function abre() {
      if (_pausaBar) { _pausaPend = abre; return; }
      _pausarEDepois(function () { _garcomEspera(function () {
        if (S !== k) return;
        _palcoAbrir('', '');
        var d = _monta(k), fr = TEMAS ? sorteia(k.p.tema, 'depois', 3).map(function (f) { return preenche(f, k.nn); }) : [];
        d.children[1].textContent = k.t.nome;
        d.children[2].style.fontSize = '13vh';
        _pulsa(d.children[2], 'PARABÉNS, ' + (k.nn || 'ANIVERSARIANTE') + '!');
        try { _somArquivo('parabens_fim', 0, 3300); } catch (e) {}
        _confete(k.t.cor, .2, .6, 120); _confete(k.t.cor, .8, .6, 120);
        var t = 0;
        fr.forEach(function (f) { _palcoPasso(t, function () { _pulsa(d.children[3], f); }); t += 3200; });
        if (FRASE_BAR) {
          _palcoPasso(t, function () { _pulsa(d.children[3], '🍺 ' + FRASE_BAR); _confete(k.t.cor, .5, .4, 140); });
          t += 4400;
        }
        _palcoPasso(Math.max(t, 4000), function () {
          _palcoFechar();
          if (S === k) S = null;
          _esqDepois(k.p);
          if (k.depois) k.depois();
        });
      }); });
    })();
  }
  function _limpa() {
    if (!S || S.f !== 2) return;
    clearInterval(S.iv);
    S = null;
    _banda(null);
    _pedidoYtId = null; _tocandoPago = _tocandoPedido = overlayAtivo = false;
  }

  /* ── os embrulhos ── */
  var _mc = W.mostrarCena;
  W.mostrarCena = function (p, depois) {
    if (p && p.tipo === 'parabens' && p.tv && p.tv.length && p.tema) return _cena(p, depois);
    var dp = p && p.tipo !== 'brinde' ? dePara(p) : '';   /* 30/11 (B1): o 🍻 mostra o "brinda com" na linha dele */
    return _mc(dp ? Object.assign({}, p, {nome_cliente: dp}) : p, depois);
  };
  var _mo = W.mostrarOverlay;
  W.mostrarOverlay = function (p, depois) {
    _mo(p, depois);
    var de = document.getElementById('ov-de');
    if (de) de.classList.remove('ov-vem');
    if (!p || !p.mt) return;
    var box = document.getElementById('overlay-box'), ov = document.getElementById('overlay');
    if (!de || !box || !ov) return;
    de.textContent = '🎵 Já vem: ' + p.mt;
    de.classList.add('ov-vem');   /* 30/11 (pente fino C2): cinza sobre preto não se lia a 4 m */
    box.style.setProperty('--ovk', 1);
    for (var k = .95, h = ov.clientHeight * .74; box.offsetHeight > h && k > .57; k -= .05) box.style.setProperty('--ovk', k);
  };
  var _ps = W.onPlayerStateChange;
  W.onPlayerStateChange = function (e) {
    if (S && S.f === 2 && e) {
      if (e.data === 0) { _depois(); return; }
      if (e.data === 1) { S.tocou = 1; _ps(e); clearTimeout(proximoTimer); return; }
    }
    return _ps(e);
  };
  var _pv = W._pularVideo;
  W._pularVideo = function (erro, doPlayer) {/* 29/11 junta: o 2º argumento (o player respondeu) é da frente TV */
    if (S && S.f === 2) {
      clearTimeout(stallTimer);
      _pedidoYtId = null;
      if (S.tocou) _depois(); else _toca(S.i + 1);
      return;
    }
    return _pv(erro, doPlayer);
  };
  var _af = W.avancarFila;
  W.avancarFila = function (o) { _limpa(); return _af(o); };
  var _cv = W.carregarVideo;
  W.carregarVideo = function (i) { _limpa(); return _cv(i); };
  var _tp = W._tocarPedido;
  W._tocarPedido = function (p) {
    _limpa();
    var r = _tp(p);
    if (p && p.rec) _recado(p, 0);
    return r;
  };
  if (typeof W._garcomTentar === 'function') {
    var _gt = W._garcomTentar;
    W._garcomTentar = function () { if (S && S.f === 2) return; return _gt.apply(this, arguments); };
  }
  var _fa = W._filaAtualizar;
  W._filaAtualizar = function (data, doPoll) {
    if (doPoll && data) { VEM = data.parabens_vem || null; if (VEM) _ler(); }
    return _fa(data, doPoll);
  };
  var _ev = W._esqVai;
  W._esqVai = function (p, i) {
    if (p && p.tipo === 'parabens' && p.tema && i !== 3) {
      _ler();
      var t = _tema(p), n = nome1(p.nome_cliente).toUpperCase();
      var tx = i === 2 ? '🎂 AÍ VEM O ' + String(t.nome).toUpperCase() + ' DE ' + n + '!'
                       : preenche(sorteia(p.tema, 'proxima', 1)[0] || '', n);
      if (tx) return _esqMostrar(tx, t.cor || TIPO_CONFIG.parabens.cor, ESQ_LER_MS);
    }
    return _ev(p, i);
  };
  if (typeof DEPOIS_DESTA === 'object' && DEPOIS_DESTA && DEPOIS_DESTA.parabens) {
    var _dd = DEPOIS_DESTA.parabens;
    DEPOIS_DESTA.parabens = function (n) {
      var p = _momentoPend;
      return p && p.tipo === 'parabens' && p.tn ? '🎂 Depois desta: ' + p.tn + '! 🎉' : _dd(n);
    };
  }

  /* 💌 o recado na tarja enquanto a música do momento toca (até 5 tentativas, 3 s cada: a tarja pode estar ocupada) */
  function _recado(p, n) {
    setTimeout(function () {
      if (_pedidoId !== p.id || n > 5) return;
      var r = p.rec, v = VERBO[r.t], q = (r.e || '🎵') + ' ';
      q += r.de && r.para && v ? r.de + ' ' + v + ' ' + r.para : r.para ? 'pra ' + r.para : r.de ? 'de ' + r.de : '';
      if (r.msg) q += ' · “' + r.msg + '”';
      if (p.titulo_pedido) q += ' · 🎵 ' + p.titulo_pedido;
      var cor = (TIPO_CONFIG[r.t] || TIPO_CONFIG.brinde).cor;
      if (_esqT || !_esqLivre() || !_esqMostrar(q, cor, ESQ_LER_MS)) _recado(p, n + 1);
    }, n ? 3000 : 4000);
  }

  /* 🎂 enquanto o parabéns com tema espera: avisa a música nova e põe 1 chamada por música */
  var _bk = {id: 0, v: ''}, _ch = {};
  setInterval(function () {
    var v = VEM;
    if (!v || !player || !player.getPlayerState) return;
    var st = -1, vid = '', t = 0, du = 0;
    try {
      st = player.getPlayerState(); vid = (player.getVideoData() || {}).video_id || '';
      t = player.getCurrentTime(); du = player.getDuration();
    } catch (e) { return; }
    if (st !== 1 || !vid || S) return;
    if (_bk.id !== v.id) _bk = {id: v.id, v: vid};   /* a música que já tocava quando o 🎂 chegou não conta */
    else if (_bk.v !== vid && t >= 2) {
      _bk.v = vid;
      if (!MODO_TESTE) {
        try { _fetchTV(BASE_URL + '/api/tv-musica/' + CODE, {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                             body: JSON.stringify({v: vid})}).catch(function () {}); } catch (e) {}
      }
    }
    var ch = v.id + '|' + vid;
    if (_ch[ch] || !TEMAS || t < 20 || !(du > 0) || du - t < 34 || _esqT || !_esqLivre()) return;
    var tx = chamadaTxt(v, TEMAS[v.tema]);
    if (tx && _esqMostrar(tx, TEMAS[v.tema].cor, ESQ_LER_MS)) _ch[ch] = 1;
  }, 1000);

  W.PTV = {nome1: nome1, preenche: preenche, dePara: dePara, escolhe: escolhe, sorteia: sorteia, chamadaTxt: chamadaTxt,
           estado: function () { return S; }, vem: function () { return VEM; },
           temas: function (t, f) { if (t) { TEMAS = t; FRASE_BAR = f || ''; } return TEMAS; }};
})();
