/* PubShow TV · 29/11/26 (leva29) e 30/11/26 (leva30): os pedidos pagos com música junto, o "de → pra" e o PARABÉNS
   POR TEMA. Carregado DEPOIS do <script> do tv.html; só EMBRULHA funções globais da página (sem ele a TV segue igual).
   Caixinha (Chrome 66): sem ?. nem ??, sem .at( / replaceAll; CSS sem clamp/min/max/inset; texto de cliente só por
   textContent. O fluxo inteiro (🎂 ANTES / DURANTE / DEPOIS e o 💌 🍻 😏) está no cabeçalho do pubshow_parabens_temas.py:
   comentário aqui pesa na TV (01/12/26: as notas de cada trecho também foram pra lá). */
(function () {
  'use strict';
  var W = window;
  if (typeof W.mostrarCena !== 'function' || typeof W.mostrarOverlay !== 'function') return;

  var VERBO = {dedicatoria: 'dedica pra', brinde: 'brinda com', cantada: 'manda pra'};
  var TEMAS = null, FRASE_BAR = '', _lendo = 0, VEM = null, S = null;
  var AV = {duas: 'Daqui a duas músicas, parabéns para {n}!',
            ultima: 'Depois desta música, parabéns para {n}. Todo mundo cantando!', s: 30, atual_s: 90};
  var _avFim = 0;

  function nome1(s) {   // conta letras com Array.from (o emoji não sai partido)
    var t = String(s || '').trim().replace(/\s+/g, ' '), L = function (x) { return Array.from(x).length; };
    if (L(t) <= 20) return t;
    var p = t.split(' ');
    while (p.length > 1 && L(p.join(' ')) > 20) p.pop();
    return Array.from(p.join(' ')).slice(0, 20).join('');
  }
  function _tamNome(n) { var l = String(n || '').length; return l <= 9 ? '20vh' : l <= 14 ? '15vh' : '12vh'; }
  function preenche(f, n) { return String(f || '').split('{n}').join(n); }
  function dePara(p) {
    var v = p && VERBO[p.tipo], para = p && String(p.para || '').trim();
    if (!v || !para) return '';
    var de = String(p.nome_cliente || '').trim();
    return de ? de + ' ' + v + ' ' + para : 'pra ' + para;
  }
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
    if (!v || !t || parseInt(v.faltam, 10) !== 2) return '';
    return '🎂 ' + preenche(AV.duas, String(v.n || '').toUpperCase());
  }
  function ultimaTxt(p) { return '🎂 ' + preenche(AV.ultima, nome1(p && p.nome_cliente).toUpperCase()); }
  function avisoMs(rest) {
    var s = Math.min(+AV.s || 30, rest - 36);
    return (s < 15 ? 15 : s) * 1000;
  }
  function _aviso(tx, cor, rest) {
    var ms = avisoMs(rest);
    if (!tx || !_esqMostrar(tx, cor, ms)) return false;
    _avFim = Date.now() + ms;
    return true;
  }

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
        .then(function (d) {
          if (d && d.temas) { TEMAS = d.temas; FRASE_BAR = String(d.frase_bar || ''); }
          if (d && d.avisos && d.avisos.duas && d.avisos.ultima) AV = d.avisos;
        })
        .catch(function () {});
    } catch (e) {}
  }
  _ler();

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
      '#ptm-b i{display:block;font-style:normal;font-size:4.4vh;margin-top:1vh;text-shadow:0 .3vh 1vh #000,0 0 1vh #000}' +
      '#ov-de.ov-vem{color:#fde68a;font-weight:800;text-shadow:0 .3vh 1vh #000}' +
      '#ptm-g{font-size:4.6vh;color:#fde68a;padding:2vh 4vw 0;text-shadow:0 .3vh 1vh #000}';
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
  function _monta(k) {
    var alvo = document.getElementById('pc-cena'), d = document.createElement('div');
    d.id = 'ptm';
    d.style.setProperty('--c', k.t.cor || '#f59e0b');
    ['ptm-e', 'ptm-t', 'ptm-n', 'ptm-f', 'ptm-g'].forEach(function (id) {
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
    iniciarStallDetector(typeof _prazoTrava === 'function' ? _prazoTrava(true) : 8000);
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
      if (k.tocou && k.n % 20 === 0 && Date.now() - PLB > 6000) _banda(k, _durante(k));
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

  function _depoisParab(p, depois) {
    return function () {
      convite(p);
      var m = _momentoPend, r = pedidoMusica && pedidoMusica.rec;
      if (m && m.id !== p.id && r && r.id === m.id && _somLigado() && !_consumidos.has(m.id))
        return _intervalo({semSlide: true});
      if (depois) depois();
    };
  }

  var _mc = W.mostrarCena;
  W.mostrarCena = function (p, depois) {
    if (p && p.tipo === 'parabens') depois = _depoisParab(p, depois);
    if (p && p.tipo === 'parabens' && p.tv && p.tv.length && p.tema) return _cena(p, depois);
    var dp = p && p.tipo !== 'brinde' ? dePara(p) : '';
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
    de.classList.add('ov-vem');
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
  W._pularVideo = function (erro, doPlayer) {
    if (S && S.f === 2) {
      clearTimeout(stallTimer);
      _pedidoYtId = null;
      if (S.tocou) _depois(); else _toca(S.i + 1);
      return;
    }
    return _pv(erro, doPlayer);
  };
  var _af = W.avancarFila;
  W.avancarFila = function (o) { _limpa(); plcSai(); PP = null; return _af(o); };
  var _cv = W.carregarVideo;
  W.carregarVideo = function (i) { _limpa(); plcSai(); PP = null; return _cv(i); };
  var _tp = W._tocarPedido;
  W._tocarPedido = function (p) {
    _limpa(); plcSai();
    PP = p;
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
    if (doPoll && data) { VEM = data.parabens_vem || null; if (VEM) _ler(); _pl(data.plateia); }
    return _fa(data, doPoll);
  };
  var _ev = W._esqVai;
  W._esqVai = function (p, i) {
    if (p && p.tipo === 'parabens' && p.tema && i !== 3) {
      _ler();
      var t = _tema(p), n = nome1(p.nome_cliente).toUpperCase(), cor = t.cor || TIPO_CONFIG.parabens.cor;
      if (i === 2) return _esqMostrar('🎂 AÍ VEM O ' + String(t.nome).toUpperCase() + ' DE ' + n + '!', cor, ESQ_LER_MS);
      return _aviso(ultimaTxt(p), cor, _resta());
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

  function _recado(p, n) {
    RW = 1;
    setTimeout(function () {
      if (CV) return _recado(p, n);
      if (_pedidoId !== p.id || n > 5) return RW = 0;
      var q = recTxt(p), cor = (TIPO_CONFIG[p.rec.t] || TIPO_CONFIG.brinde).cor;
      if (_esqT || !_esqLivre() || !_esqMostrar(q, cor, _recMs())) _recado(p, n + 1);
      else { RW = 0; clearTimeout(_esqT); _esqT = RT = setTimeout(function () { _esqT = RT = 0; PLC = 1; }, _recMs()); }   // fim: a placa herda sem piscar
    }, n ? 3000 : 4000);
  }
  function recTxt(p) {
    var r = p.rec, v = VERBO[r.t], q = (r.e || '🎵') + ' ';
    q += r.de && r.para && v ? r.de + ' ' + v + ' ' + r.para : r.para ? 'pra ' + r.para : r.de ? 'de ' + r.de : '';
    if (r.msg) q += ' · “' + r.msg + '”';
    if (p.titulo_pedido) q += ' · 🎵 ' + p.titulo_pedido;
    return q;
  }

  // 🎵 07/12/26 (leva32, Garage: "o nome e a mensagem embaixo do telão pelo menos metade da música"): a PLACA do pedido é
  // o fundo da tarja. Não usa o _esqT: qualquer faixa escreve por cima e ela volta no tick seguinte; só apaga a dela
  var PP = null, PLC = 0, RT = 0, PLW = '';
  // música nova: a placa e o recado da música anterior (RT) saem na hora
  function plcSai() { if (RT && RT === _esqT) _esqSai(); RT = 0; if (PLC && !_esqT) { PLC = 0; _esqEl.className = ''; } }
  // só o 1º nome ("Ana Piranha" → "Ana"), com o número que vem junto ("Mesa 7"); "A galera" (1ª palavra de 1 letra) e
  // "Convidado" = sem nome; 12 letras sem partir emoji. A PRÓXIMA (_chNome) e a coluna seguem com o nome delas
  function nomeCurto(s) {
    var p = String(s || '').trim().split(/\s+/), n = p[0], g = [], R = /^\ud83c[\udde6-\uddff]$/;
    Array.from(n).forEach(function (c, i, a) { var k = g.length - 1;
      if (k >= 0 && (/^(\u200d|\ufe0f|\ud83c[\udffb-\udfff]|[\u0300-\u036f])$/.test(c) || a[i - 1] === '\u200d' || R.test(c) && R.test(g[k]))) g[k] += c; else g.push(c); });
    return /^convidado$/i.test(n) || p.length > 1 && g.length < 2 ? '' : g.slice(0, 12).join('') + (/^\d{1,3}$/.test(p[1]) ? ' ' + p[1] : '');
  }
  // [texto, classe, cor da borda]; p = o pedido que toca (null = música da casa); null = nada
  function placaTxt(p, jk) {
    if (!p) return jk ? ['📱 Escolhe a próxima: aponta o celular pro QR', 'ch', '#22c55e'] : null;
    if (p.k) return null;
    if (p.rec) return [recTxt(p), '', (TIPO_CONFIG[p.rec.t] || TIPO_CONFIG.brinde).cor];
    var n = nomeCurto(p.nome_cliente), m = String(p.mensagem || '').trim(), f = p.tipo === 'flash', s = p.tipo === 'vip',
        t = f ? '⚡ ' : s ? '🚀 ' : '🎵 ';
    t += !n ? 'Pedido de alguém daqui' : f ? n + ' furou a fila' : s ? n + ' · Furar fila REI' : n + ' pediu';
    // o emoji do fim do recado fica fora das aspas: “Essa é pra cantar junto” 🎤
    return [t + (m ? '\n' + m.replace(/^(.*?)( [^\u0000-\u1FFF]+)?$/, '“$1”$2') : ''), 'ch' + (f ? ' ouro' : s ? ' super' : ''), ''];
  }

  // 🎵 04/12/26 (Garage: "tem que ficar no mínimo um minuto e meio"): o recado fica 90 s na tarja (era 15) e sai 20 s
  // antes do fim da música (o AÍ VEM do próximo pedido cabe); em música curta, nunca menos que os 15 s de antes
  var REC_MS = 90000;
  function _recMs() {
    var r = _resta();
    return r < 1e9 ? Math.max(ESQ_LER_MS, Math.min(REC_MS, Math.round((r - 20) * 1000))) : REC_MS;
  }
  function _resta() {
    var t = 0, du = 0;
    try { t = player.getCurrentTime(); du = player.getDuration(); } catch (e) {}
    return du > 0 && du <= 3600 ? du - t : 1e9;
  }
  function _contaMusica(vid) {
    if (MODO_TESTE) return;
    try { _fetchTV(BASE_URL + '/api/tv-musica/' + CODE, {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                         body: JSON.stringify({v: vid})}).catch(function () {}); } catch (e) {}
  }
  function _vez(ch, t, du) {
    var rest = du - t;
    if (!(du > 0) || du > 3600 || rest - 36 < 15 || _esqT || !_esqLivre()) return 0;
    if (!_ch[ch + '|1']) return t >= 20 ? 1 : 0;
    return !_ch[ch + '|2'] && t >= du / 2 && Date.now() > _avFim + 15000 ? 2 : 0;
  }
  var _bk = {id: 0, v: ''}, _ch = {};
  setInterval(function () {
    var v = VEM, mp = _momentoPend;
    if ((!v && !(mp && mp.tipo === 'parabens' && mp.tema)) || !player || !player.getPlayerState) return;
    var st = -1, vid = '', t = 0, du = 0, k;
    try {
      st = player.getPlayerState(); vid = (player.getVideoData() || {}).video_id || '';
      t = player.getCurrentTime(); du = player.getDuration();
    } catch (e) { return; }
    if (st !== 1 || !vid || S) return;
    if (v) {
      if (_bk.id !== v.id) {
        if (!(du > 0)) return;
        _bk = {id: v.id, v: vid};
        if (!(parseInt(v.c, 10) > 0) && du - t >= (+AV.atual_s || 90)) _contaMusica(vid);
      } else if (_bk.v !== vid && t >= 2) {
        _bk.v = vid;
        _contaMusica(vid);
      }
      var tx = TEMAS ? chamadaTxt(v, TEMAS[v.tema]) : '', ch = v.id + '|' + vid;
      if (tx && (k = _vez(ch, t, du)) && _aviso(tx, TEMAS[v.tema].cor, du - t)) _ch[ch + '|' + k] = 1;
    }
    if (mp && mp.tipo === 'parabens' && mp.tema && typeof ESQ === 'object' && ESQ.parabens) {
      var cm = 'u' + mp.id + '|' + vid;
      if (_esqJa.has('a' + mp.id)) _ch[cm + '|1'] = 1;
      if (_ch[cm + '|1'] && _vez(cm, t, du) === 2 && _aviso(ultimaTxt(mp), _tema(mp).cor || TIPO_CONFIG.parabens.cor, du - t))
        _ch[cm + '|2'] = 1;
    }
  }, 1000);

  var PL = {id: 0, q: 0, n: 0}, PLT = '', PLM = 0, CV = null, RW = 0, PLB = 0;
  function convite(p) {
    if (p.cv) CV = {t: '🎁 Quer mandar uma música pra ' + (nome1(p.nome_cliente).toUpperCase() || 'ANIVERSARIANTE') +
                       '? Aponta a câmera no QR', ate: Date.now() + 45000};
  }
  function plTxt(p, k) {
    return k === 1 && p.m ? '🎉 A mesa ' + p.m + ' mandou parabéns!'
      : '🎉 Mais um parabéns pra ' + (nome1(p.n).toUpperCase() || 'ANIVERSARIANTE') + '! (' + p.q + ')';
  }
  function _pl(p) {
    if (!p) return;
    if (PL.id !== p.id) { PL = {id: p.id, q: p.q, n: 0}; return; }
    if (!(p.q > PL.q)) return;
    PL.n += p.q - PL.q; PL.q = p.q;
    PLT = plTxt(p, PL.n);
    _plVai();
  }
  function _plVai() {
    var g = document.getElementById('ptm-g'), b = document.getElementById('ptm-b');
    if (!PLT) return;
    if (S && g) g.textContent = PLT;
    else if (S && S.f === 2 && b) { b.children[1].textContent = PLT; PLB = Date.now(); }
    else if (PLM && PLM === _esqT) { _esqEl.firstChild.textContent = PLT; _esqCabe(); }
    else if (S || CV || RW || (_momentoPend && _resta() < 26) || !_esqMostrar(PLT, '#db2777', 6000)) return;
    else PLM = _esqT;
    PLT = ''; PL.n = 0;
  }
  setInterval(function () {
    if (CV && Date.now() > CV.ate) CV = null;
    if (CV && !CV.v && !S && _esqMostrar(CV.t, '#a855f7', 20000)) { CV.v = 1; CV.ate = Date.now() + 20000; }
    _plVai();
  }, 1000);

  // a placa: depois dos ticks do 🎂 e do 🎁 (o 🎁 entra antes dela)
  setInterval(function () {
    if (_esqT) { PLC = 0; return; }
    var b = document.body.classList, e = _esqEl, d = e.firstChild, x = null, st = -1, vid = '', t = 0, du = 0, f = W._filaUlt;
    try {
      st = player.getPlayerState(); vid = (player.getVideoData() || {}).video_id || '';
      t = player.getCurrentTime(); du = player.getDuration();
    } catch (er) { st = -1; }
    var pp = !_tocandoPedido ? null : PP && PP.youtube_id === vid ? PP : 0;
    // buffering (3) conta como tocando (a placa não pisca); TV em pé: a tarja fica por cima do QR, sem placa;
    // entra só faltando > 40 s (nunca 1–2 s na tela) e sai aos 33 s: a PRÓXIMA (-34 s) escreve por cima, sem apagar e acender
    if (pp !== 0 && (st === 1 || st === 3) && !S && !CV && !RW && _esqLivre() && b.contains('fila-on') && !b.contains('modo-fundo') &&
        !(W.matchMedia && W.matchMedia('(orientation:portrait)').matches) &&
        !b.contains('com-promo') && !(typeof _kavT !== 'undefined' && _kavT) && du > 0 && du <= 3600 && t >= 8 && du - t > (PLC ? 33 : 40))
      x = placaTxt(pp, !!(f && f.jukebox_ativo));
    if (!x) { if (PLC) { PLC = 0; e.className = ''; } return; }
    var c = 'on' + (x[1] ? ' ' + x[1] : '');
    var wh = innerWidth + 'x' + innerHeight;   // a tela mudou de tamanho com a placa no ar: encaixa a letra de novo
    if (PLC && e.className === c && d.textContent === x[0] && PLW === wh) return;
    d.textContent = x[0]; d.style.borderColor = x[2]; e.className = c; PLC = 1; PLW = wh;
    _esqCabe();
  }, 1000);

  W.PTV = {nome1: nome1, preenche: preenche, dePara: dePara, escolhe: escolhe, sorteia: sorteia, chamadaTxt: chamadaTxt,
           ultimaTxt: ultimaTxt, avisoMs: avisoMs, avisos: function () { return AV; },
           estado: function () { return S; }, vem: function () { return VEM; }, placaTxt: placaTxt, nomeCurto: nomeCurto,
           placa: function () { return {pp: PP, on: _esqT ? 0 : PLC}; },
           plTxt: plTxt, convite: convite, plateia: function () { return {pl: PL, linha: PLT, cv: CV}; },
           temas: function (t, f) { if (t) { TEMAS = t; FRASE_BAR = f || ''; } return TEMAS; }};
})();
