/* ===================== MinutTreker: общая логика ===================== */
/* Данные приходят из бэкенда MinutTreker (Python-приложение в трее) по /api/v1/...
   getView() собирает из ответа /api/v1/stats тот же объект, что раньше строился из мока. */

const WD = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

// В Android-приложении MinutTreker (WebView ставит метку в User-Agent) «этот ПК» — это телефон.
// ?app=1 — посмотреть вид приложения в обычном браузере.
const IN_APP = /MinutTrekerAndroid/.test(navigator.userAgent) || new URLSearchParams(location.search).has('app');
const HERE = IN_APP
  ? { card: 'На этом телефоне', legend: 'телефон, точно', closed: 'Сейчас на телефоне музыка не играет', howto: 'На этом телефоне' }
  : { card: 'На этом ПК', legend: 'ПК, точно', closed: 'Яндекс Музыка на ПК не запущена', howto: '' };
if (IN_APP) document.documentElement.classList.add('in-app');
const NO_LINK = IN_APP
  ? 'Внутри приложения что-то сломалось. Перезапустите MinutTreker — при следующем запуске он покажет текст ошибки.'
  : 'Нет связи с MinutTreker — проверьте, что он запущен.';

const pad2 = (n) => (n < 10 ? '0' : '') + n;
const fmt = (m) => { m = Math.round(m); const h = Math.floor(m / 60); const r = m % 60; return h > 0 ? h + ' ч ' + pad2(r) + ' мин' : r + ' мин'; };
function fmtPlays(n, estimated) {
  const few = n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14);
  return (estimated ? '≈ ' : '') + n + (few ? ' раза' : ' раз');
}
const plTracks = (n) => { const a = n % 100, b = n % 10; if (a >= 11 && a <= 14) return 'треков'; if (b === 1) return 'трек'; if (b >= 2 && b <= 4) return 'трека'; return 'треков'; };
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// обложки треков и цвета
const COV_COLORS = ['#FF4F8B', '#2EE6D0', '#FF7A2F', '#6F50FF'];
const coverSvg = (i, size) => [
  `<svg width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" fill="#FF4F8B"/><circle cx="20" cy="24" r="11" fill="#FFE14D"/><rect y="24" width="40" height="16" fill="#17122B"/><rect y="29" width="40" height="2" fill="#FF4F8B"/><rect y="34" width="40" height="2" fill="#FF4F8B"/></svg>`,
  `<svg width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" fill="#2EE6D0"/><circle cx="27" cy="13" r="7" fill="#fff"/><path d="M6 14l-4 14M14 10l-4 14M22 22l-4 14M32 24l-4 14" stroke="#17122B" stroke-width="2.5" stroke-linecap="round" fill="none"/></svg>`,
  `<svg width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" fill="#FF7A2F"/><path d="M20 6l16 30H4z" fill="#17122B"/><path d="M20 20l6 16H14z" fill="#FFE14D"/></svg>`,
  `<svg width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" fill="#6F50FF"/><circle cx="16" cy="22" r="12" fill="#FFE14D"/><circle cx="26" cy="18" r="9" fill="#FF4F8B" fill-opacity="0.9"/></svg>`
][i];
const AVC = [['#6F50FF', '#FFFFFF'], ['#FF4F8B', '#17122B'], ['#FF7A2F', '#17122B'], ['#2EE6D0', '#17122B'], ['#FFE14D', '#17122B']];
const hash = (s) => { let h = 0; for (let i = 0; i < s.length; i++) h += s.charCodeAt(i); return h; };
const initials = (n) => {
  const w = n.split(/[\s-]+/).filter((x) => x && x[0] !== x[0].toLowerCase());
  if (w.length > 1) return (w[0][0] + w[1][0]).toUpperCase();
  return n.replace(/[^A-Za-zА-Яа-я]/g, '').slice(0, 2).toUpperCase();
};

/* ===================== API бэкенда ===================== */
async function api(path, body) {
  const opts = { cache: 'no-store', credentials: 'same-origin', headers: { 'X-MinutTreker': '1' } };
  if (body !== undefined) {
    opts.method = 'POST';
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const r = await fetch('/api/v1/' + path, opts);
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

/* getView: из ответа /api/v1/stats (st.data) собирает всё, что нужно для отрисовки.
   cfg: { CH — высота графика, bw — ширина столбца по периодам, sparse — редкие подписи, ml — отступ под ось Y } */
function getView(st, cfg) {
  const s = st.data, period = s.period;
  const items = s.buckets.map((b, i) => {
    let lbl;
    if (period === 'day') lbl = i % 3 === 0 ? String(i) : '';
    else if (period === 'week') lbl = WD[i];
    else { const d = i + 1; lbl = cfg.sparse ? ((d === 1 || d % 5 === 0 || b.current) ? String(d) : '') : String(d); }
    return { pc: b.pc, lbl, bold: b.current, date: period !== 'day' && (b.pc > 0 || b.other > 0) ? b.date : null,
      aria: b.title + ', ' + (b.pc > 0 ? fmt(b.pc) : 'нет замеров') };
  });
  const mx = Math.max(0, ...items.map((x) => x.pc));
  let step, yMax;
  if (period === 'day') { step = mx > 40 ? 15 : 10; yMax = Math.max(40, Math.ceil(mx / step) * step); }
  else { step = mx > 360 ? 120 : 60; yMax = Math.max(180, Math.ceil(mx / step) * step); }
  const ticks = [];
  for (let v = 0; v <= yMax; v += step) ticks.push({ v, label: v === 0 ? '0' : v % 60 === 0 ? (v / 60) + ' ч' : v + ' мин' });

  const CH = cfg.CH;
  const bars = items.map((it) => ({
    lbl: it.lbl, aria: it.aria, date: it.date, bold: it.bold,
    ph: it.pc ? Math.max(2, Math.round(it.pc / yMax * CH)) : 0,
    oh: 0  // история аккаунта во «Всего» не входит — на графике только точные минуты
  }));
  const tickItems = ticks.map((t) => ({ label: t.label, y: 24 + t.v / yMax * CH }));
  const lead = s.tracks.length ? s.tracks[0].min : 1;
  const tracks = s.tracks.map((x) => {
    const c = hash(x.name) % 4;
    return { name: x.name, artist: x.artist, minText: fmt(x.min),
      playsText: Number.isInteger(x.plays) ? fmtPlays(x.plays, x.estimated_plays) : '',
      cover: c, img: x.cover, barW: Math.round(x.min / lead * 100), color: COV_COLORS[c] };
  });
  const aLead = s.artists.length ? s.artists[0].min : 1;
  const artists = s.artists.map((x) => {
    const c = AVC[hash(x.name) % 5];
    return { name: x.name, ini: initials(x.name), img: x.cover, minText: fmt(x.min), barW: Math.round(x.min / aLead * 100), color: c[0], fg: c[1] };
  });

  // «Всего» — только точные минуты; история аккаунта (otT) — отдельная оценка: Яндекс пишет туда
  // и музыку с чужих устройств на этом аккаунте, поэтому она бывает сильно завышена.
  const pcT = s.pc, otT = s.other, total = pcT;
  let c4Label, c4Value, c4Sub, c4Col = '';
  if (period === 'day') {
    const diff = Math.round(total) - Math.round(s.prev_total);
    c4Label = 'Предыдущий день';
    c4Value = fmt(s.prev_total);
    c4Sub = (diff < 0 ? '▼ ' : diff > 0 ? '▲ ' : '') + fmt(Math.abs(diff)) + (s.is_today ? ' сегодня' : ' в этот день');
    c4Col = diff < 0 ? 'down' : diff > 0 ? 'up' : '';
  } else {
    c4Label = 'В среднем в день';
    c4Value = fmt(total / s.days_elapsed);
    c4Sub = (period === 'week' ? 'прошлая неделя: ' : 'прошлый месяц: ') + fmt(s.prev_total);
  }
  const historyNote = otT >= 0.5 ? ' По сохранённой истории Яндекса ≈ ' + fmt(otT) + '. Эта оценка показывается отдельно.' : '';
  const hint = period === 'day'
    ? 'На графике — точные минуты.' + historyNote
    : 'Нажмите на столбик, чтобы открыть этот день.' + historyNote;
  const n = s.tracks_count;
  return {
    period, navLabel: s.nav_label, chartTitle: s.chart_title, hint,
    canPrev: !!s.prev, canNext: !!s.next, showToday: s.show_today,
    totalText: fmt(total), totalSub: n > 0 ? n + ' ' + plTracks(n) : 'точный замер',
    pcText: fmt(pcT), otherText: '≈ ' + fmt(otT),
    c4Label, c4Value, c4Sub, c4Col,
    bars, ticks: tickItems, tracks, artists,
    bw: cfg.bw[period], CH
  };
}

/* ===================== Состояние и отрисовка ===================== */
// settings: false | 'settings' | 'login'; data — ответ /stats; status — /status; login — /login/status
const state = { device: '', period: 'day', anchor: '', dark: false, settings: false, data: null, status: null, login: null, error: '' };
try { state.dark = localStorage.getItem('minutki-theme') === 'dark'; } catch (e) {}

function applyTheme() {
  document.documentElement.classList.toggle('dk', state.dark);
  if (IN_APP && window.MinutAndroid) MinutAndroid.setDark(state.dark);  // цвет строки состояния Android
}

const loadingHtml = () => `<div class="th" style="min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;box-sizing:border-box;text-align:center;background:var(--bg);color:var(--tx2);font-family:'Manrope',system-ui,sans-serif;font-size:16px;font-weight:700">${esc(state.error || 'Загружаю статистику…')}</div>`;

function createApp(root, cfg, template) {
  let lastHtml = '', lastNow = '', loginStamp = 0, statsSeq = 0;

  function render() {
    if (document.activeElement && document.activeElement.id && document.activeElement.id.startsWith('cloud-')) return;
    const fid = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.fid : null;
    applyTheme();
    const html = state.data ? template(getView(state, cfg), state) : loadingHtml();
    if (html === lastHtml) return;
    lastHtml = html;
    // Прокрутку элементов с data-ks (окно настроек, лента на телефоне) сохраняем между перерисовками.
    const keep = {};
    root.querySelectorAll('[data-ks]').forEach((el) => { keep[el.dataset.ks] = el.scrollTop; });
    root.innerHTML = html;
    root.querySelectorAll('[data-ks]').forEach((el) => { if (keep[el.dataset.ks]) el.scrollTop = keep[el.dataset.ks]; });
    if (fid) { const el = root.querySelector('[data-fid="' + fid + '"]'); if (el) el.focus(); }
    updateTimer();
  }

  async function loadStats() {
    const seq = ++statsSeq;  // при быстрых кликах более старый ответ не должен перетереть новый
    try {
      const data = await api('stats?period=' + state.period + (state.anchor ? '&date=' + state.anchor : '') + (state.device ? '&device=' + encodeURIComponent(state.device) : ''));
      if (seq !== statsSeq) return;
      state.data = data;
      state.error = '';
    } catch (e) {
      if (seq !== statsSeq) return;
      state.error = NO_LINK;
    }
    render();
  }

  async function loadStatus() {
    try {
      state.status = await api('status');
      state.error = '';
    } catch (e) {
      state.error = NO_LINK;
      render();
      return;
    }
    const now = JSON.stringify([state.status.now, state.status.cloud && state.status.cloud.last_sync]);
    if (now !== lastNow) {  // трек сменился или встал на паузу — обновляем цифры
      lastNow = now;
      if (state.data) loadStats();
    }
    render();
  }

  async function pollLogin() {
    if (state.settings !== 'login') return;
    try { state.login = await api('login/status'); loginStamp = Date.now(); } catch (e) { return; }
    if (state.login.state === 'done') {
      state.settings = 'settings';
      await loadStatus();
      loadStats();
    }
    render();
  }

  async function startLogin() {
    state.settings = 'login';
    state.login = { state: 'starting' };
    render();
    try { state.login = await api('login/start', {}); loginStamp = Date.now(); }
    catch (e) { state.login = { state: 'error', error: NO_LINK }; }
    render();
  }

  function updateTimer() {
    const el = document.getElementById('login-timer');
    const L = state.login;
    if (!el || !L || L.state !== 'waiting') return;
    const left = Math.max(0, Math.round(L.seconds_left - (Date.now() - loginStamp) / 1000));
    el.textContent = 'Жду подтверждения… Код обновится через ' + Math.floor(left / 60) + ':' + pad2(left % 60);
  }

  function closeModal() {
    if (state.settings === 'login' && state.login && state.login.state !== 'done') api('login/cancel', {}).catch(() => {});
    state.settings = false;
  }

  root.addEventListener('click', (e) => {
    const t = e.target.closest('[data-act]');
    if (!t || t.disabled) return;
    const a = t.dataset.act;
    if (a === 'theme') {
      state.dark = !state.dark;
      try { localStorage.setItem('minutki-theme', state.dark ? 'dark' : 'light'); } catch (er) {}
    } else if (a === 'settings') state.settings = 'settings';
    else if (a === 'login') { startLogin(); return; }
    else if (a === 'close') closeModal();
    else if (a === 'backdrop') { if (e.target === t) closeModal(); else return; }
    else if (a.indexOf('period:') === 0) { state.period = a.slice(7); loadStats(); }
    else if (a === 'prev') { state.anchor = state.data.prev; loadStats(); }
    else if (a === 'next') { state.anchor = state.data.next; loadStats(); }
    else if (a === 'today') { state.anchor = ''; loadStats(); }
    else if (a.indexOf('bar:') === 0) { state.period = 'day'; state.anchor = a.slice(4); loadStats(); }
    else if (a === 'sync') { api('sync', {}).then(loadStatus).catch(() => {}); return; }
    else if (a === 'logout') { api('logout', {}).then(() => { loadStatus(); loadStats(); }).catch(() => {}); return; }
    else if (a === 'open-folder') { api('open-data-folder', {}).catch(() => {}); return; }
    else if (a === 'phone-access') { api('phone-access', {}).catch(() => {}); return; }
    else if (a === 'app-info') { api('app-info', {}).catch(() => {}); return; }
    else if (a === 'battery') { api('battery', {}).catch(() => {}); return; }
    else if (a === 'cloud-sync') { api('cloud/sync', {}).then(loadStatus).then(loadStats).catch(() => {}); return; }
    else if (a === 'updates-check') { api('updates/check', {}).then(loadStatus).catch(() => {}); return; }
    else if (a === 'updates-open') { api('updates/open', {}).catch(() => {}); return; }
    else if (a === 'cloud-config') {
      if (IN_APP && window.MinutAndroid) { MinutAndroid.configureCloud(); return; }
      const url = document.getElementById('cloud-url').value.trim();
      const token = document.getElementById('cloud-key').value.trim();
      document.activeElement.blur();
      api('cloud/config', {url, token}).then(loadStatus).catch(() => { state.error = 'Не удалось сохранить. Проверьте HTTPS-адрес и ключ (от 32 символов).'; render(); }); return;
    }
    else return;
    render();
  });
  root.addEventListener('change', (e) => {
    if (e.target.id === 'device-picker') { state.device = e.target.value; loadStats(); }
    if (e.target.id === 'autostart') api('autostart', { enabled: e.target.checked }).then(loadStatus).catch(() => {});
    if (e.target.id === 'lan') api('lan', { enabled: e.target.checked }).then(() => setTimeout(loadStatus, 700)).catch(() => {});
    if (e.target.id === 'phone-sound') api(e.target.checked ? 'phone-sound/on' : 'phone-sound/off', {}).then(() => setTimeout(loadStatus, 700)).catch(() => {});
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && state.settings) { closeModal(); render(); } });
  window.addEventListener('storage', (e) => {
    if (e.key === 'minutki-theme') { state.dark = e.newValue === 'dark'; render(); }
  });

  const every = (fn, ms) => setInterval(() => { if (!document.hidden) fn(); }, ms);
  every(loadStatus, 4000);
  every(loadStats, 30000);
  every(pollLogin, 1500);
  setInterval(updateTimer, 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { loadStatus(); loadStats(); } });

  render();
  loadStatus().then(loadStats);
  if (location.hash === '#login') startLogin();
  else if (location.hash === '#settings') state.settings = 'settings';
}

/* ===================== Общие куски разметки ===================== */
const ICON = {
  logo: (s) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="#17122B" aria-hidden="true"><rect x="4" y="11" width="4" height="9" rx="1.5"></rect><rect x="10" y="4" width="4" height="16" rx="1.5"></rect><rect x="16" y="8" width="4" height="12" rx="1.5"></rect></svg>`,
  sun: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"></path></svg>`,
  moon: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"></path></svg>`,
  gear: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"></path></svg>`,
  left: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"></path></svg>`,
  right: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"></path></svg>`
};
const C4COL = { up: '#34D17B', down: '#FF7B7B', '': '#CFC8E6' };

const tabBtn = (act, label, on, h) =>
  `<button type="button" data-fid="${act}" data-act="${act}" aria-pressed="${on}" style="height:${h}px;padding:0 ${h > 44 ? 28 : 0}px;border:0;border-radius:${h / 2}px;font-size:14px;font-weight:800;cursor:pointer;${on ? 'background:#FFE14D;color:#17122B' : 'background:transparent;color:var(--tx)'}">${label}</button>`;
const navBtn = (act, label, ok, icon, sz) =>
  `<button type="button" data-fid="${act}" data-act="${act}" aria-label="${label}" ${ok ? '' : 'disabled'} style="width:${sz}px;height:${sz}px;border:0;border-radius:50%;background:var(--card);color:var(--tx);display:flex;align-items:center;justify-content:center;flex:none;cursor:${ok ? 'pointer' : 'default'};opacity:${ok ? 1 : 0.4}">${icon}</button>`;
const themeBtn = (dark, sz) =>
  `<button type="button" data-fid="theme" data-act="theme" aria-label="Тёмная тема" aria-pressed="${dark}" style="width:${sz}px;height:${sz}px;border:0;border-radius:50%;background:var(--panel);color:#fff;display:flex;align-items:center;justify-content:center;cursor:pointer">${dark ? ICON.sun : ICON.moon}</button>`;

const statCard = (bg, fg, label, value, sub, o) =>
  `<div style="background:${bg};color:${fg};border-radius:${o.r}px;padding:${o.p}px;min-height:${o.h}px;box-sizing:border-box;display:flex;flex-direction:column;justify-content:space-between;gap:${o.g}px">
    <span style="font-size:${o.f1}px;font-weight:700">${label}</span>
    <span style="font-family:'Unbounded',sans-serif;font-weight:800;font-size:${o.fv}px;line-height:1.15;letter-spacing:-0.03em">${value}</span>
    <span style="font-size:${o.f2}px;font-weight:700;${sub.style || ''}">${sub.text}</span>
  </div>`;
const statCards = (v, o) =>
  statCard('#FF4F8B', '#17122B', 'Всего', v.totalText, { text: v.totalSub }, o) +
  statCard('#FFE14D', '#17122B', state.device ? deviceLabel(state.device) : HERE.card, v.pcText, { text: 'замер времени воспроизведения' }, o) +
  statCard('#6F50FF', '#fff', 'История аккаунта', v.otherText, { text: 'оценка, во «Всего» не входит' }, o) +
  statCard('var(--panel)', '#fff', esc(v.c4Label), esc(v.c4Value), { text: esc(v.c4Sub), style: 'color:' + C4COL[v.c4Col] }, o);

const chartHtml = (v, cfg, o) => {
  const CH = v.CH, bw = v.bw, rad = Math.min(6, bw / 2);
  const ticks = v.ticks.map((k) =>
    `<div aria-hidden="true" style="position:absolute;left:0;right:0;bottom:${k.y}px;height:1px;background:rgba(255,255,255,0.14)"></div>` +
    `<span aria-hidden="true" style="position:absolute;left:-${cfg.ml}px;width:${cfg.ml - 10}px;text-align:right;bottom:${k.y - 8}px;font-size:12px;line-height:16px;color:#CFC8E6">${k.label}</span>`).join('');
  const bars = v.bars.map((b) => {
    const act = b.date ? `data-act="bar:${b.date}"` : 'disabled';
    return `<button type="button" ${act} aria-label="${esc(b.aria)}" title="${esc(b.aria)}" style="min-width:0;height:${CH + 24}px;padding:0;border:0;background:transparent;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;gap:4px;cursor:${b.date ? 'pointer' : 'default'};color:#CFC8E6">
      <div style="width:${bw}px;max-width:80%;display:flex;flex-direction:column;justify-content:flex-end;border-radius:${rad}px ${rad}px 0 0;overflow:hidden"><div style="height:${b.oh}px;background:#6F50FF"></div><div style="height:${b.ph}px;background:#FFE14D"></div></div>
      <span style="height:20px;line-height:20px;font-size:${cfg.lblPx}px;font-weight:${b.bold ? 800 : 700};color:${b.bold ? '#FFFFFF' : '#CFC8E6'};white-space:nowrap">${b.lbl}</span>
    </button>`;
  }).join('');
  return `<div style="position:relative;margin-left:${cfg.ml}px;height:${CH + 24}px">${ticks}
    <div style="position:relative;display:grid;grid-template-columns:repeat(${v.bars.length},minmax(0,1fr));height:100%">${bars}</div></div>`;
};
const legendHtml = (d, fs, wrapStyle) =>
  `<div style="${wrapStyle}font-size:${fs}px;font-weight:700;color:#CFC8E6">
    <span style="display:flex;align-items:center;gap:${d / 2}px"><span aria-hidden="true" style="width:${d}px;height:${d}px;border-radius:50%;background:#FFE14D"></span>${HERE.legend}</span></div>`;

// Настоящая обложка/фото из Яндекс Музыки поверх рисованной заглушки: если картинка не загрузится — видна заглушка.
const IMG = (src) => src ? `<img src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block">` : '';
const EMPTY_LIST = (o) => `<li style="font-size:${o.f2}px;font-weight:700;color:var(--tx2)">Пока пусто — включите музыку или войдите в аккаунт Яндекса.</li>`;
const tracksHtml = (v, o) => v.tracks.map((t) =>
  `<li style="display:flex;align-items:center;gap:${o.gap}px">
    <div aria-hidden="true" style="position:relative;width:${o.cov}px;height:${o.cov}px;border-radius:${o.covR}px;overflow:hidden;flex:none">${coverSvg(t.cover, o.cov)}${IMG(t.img)}</div>
    <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:6px">
      <div style="display:flex;justify-content:space-between;align-items:baseline;gap:10px">
        <div style="display:flex;flex-direction:column;min-width:0"><span style="font-size:${o.f1}px;font-weight:800">${esc(t.name)}</span><span style="font-size:13px;font-weight:500;color:var(--tx2)">${esc(t.artist)}</span></div>
        <div style="display:flex;flex-direction:column;text-align:right;white-space:nowrap">
          <span style="font-size:${o.f2}px;font-weight:800">${t.minText}</span>
          ${t.playsText ? `<span style="font-size:13px;font-weight:500;color:var(--tx2)">${t.playsText}</span>` : ''}
        </div>
      </div>
      <div style="height:8px;border-radius:4px;background:var(--track)"><div style="height:100%;border-radius:4px;width:${t.barW}%;background:${t.color}"></div></div>
    </div></li>`).join('') || EMPTY_LIST(o);
const artistsHtml = (v, o) => v.artists.map((a) =>
  `<li style="display:flex;align-items:center;gap:${o.gap}px">
    <div aria-hidden="true" style="position:relative;width:${o.cov}px;height:${o.cov}px;border-radius:50%;overflow:hidden;background:${a.color};color:${a.fg};font-family:'Unbounded',sans-serif;font-weight:800;font-size:13px;display:flex;align-items:center;justify-content:center;flex:none">${esc(a.ini)}${IMG(a.img)}</div>
    <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:6px">
      <div style="display:flex;justify-content:space-between;align-items:baseline;gap:10px"><span style="font-size:${o.f1}px;font-weight:800">${esc(a.name)}</span><span style="font-size:${o.f2}px;font-weight:800;white-space:nowrap">${a.minText}</span></div>
      <div style="height:8px;border-radius:4px;background:var(--track)"><div style="height:100%;border-radius:4px;width:${a.barW}%;background:${a.color}"></div></div>
    </div></li>`).join('') || EMPTY_LIST(o);

const PCOLOR = '<span aria-hidden="true" style="color:#E0B800">●</span>';
const HOWTO_HERE = IN_APP
  ? 'точно, по секундам: время, пока на телефоне играет музыка (видео и подкасты не считаются). Если дать доступ к уведомлениям — ещё точнее, по трекам Яндекс Музыки.'
  : 'точно, по секундам: MinutTreker следит за приложением Яндекс Музыки и за music.yandex.ru в браузере через Windows и учитывает паузы и перемотку. Музыку в браузере он сверяет с историей аккаунта, чтобы не засчитать фильм или видео, поэтому эти минуты появляются через несколько минут.';
const HOWTO = (fs, pcLabel) =>
  `<p style="margin:0;font-size:${fs}px;font-weight:500;line-height:1.5;color:var(--tx2)">${PCOLOR} <strong style="color:var(--tx)">${HERE.howto || pcLabel}</strong> — ${HOWTO_HERE}</p>
   <p style="margin:0;font-size:${fs}px;font-weight:500;line-height:1.5;color:var(--tx2)"><span aria-hidden="true" style="color:#6F50FF">●</span> <strong style="color:var(--tx)">История аккаунта</strong> — что Яндекс записал в историю вашего аккаунта со всех устройств, по длине треков. Это оценка, и во «Всего» она не входит: Яндекс пишет туда и музыку, которая играла на других устройствах с этим аккаунтом, поэтому история бывает сильно больше, чем вы слушали.</p>`;
const H2 = (fs, text) => `<h2 style="margin:0;font-family:'Unbounded',sans-serif;font-weight:600;font-size:${fs}px">${text}</h2>`;

/* ===================== Живые данные: что играет, аккаунт ===================== */
const isLoggedIn = (st) => !!(st.status && st.status.account.logged_in);
const nowPlaying = (st) => {
  if (st.device) return { text: 'Статистика: ' + deviceLabel(st.device), dot: 'var(--tx2)' };
  if (st.error) return { text: st.error, dot: '#FF7B7B' };
  const n = st.status && st.status.now;
  const sound = IN_APP && st.status && st.status.phone_sound;
  if (IN_APP && st.status && !st.status.phone_access && !(sound && sound.enabled)) {
    return { text: 'Учёт на телефоне выключен — включите в настройках', dot: 'var(--tx2)' };
  }
  if (!n || n.state === 'closed') return { text: HERE.closed, dot: 'var(--tx2)' };
  if (n.source === 'sound') return { text: 'На телефоне играет музыка — считаю', dot: '#1FB86B' };
  const track = [n.artist, n.title].filter(Boolean).join(' — ') || 'без названия';
  // Браузер засчитывается, только если трек найдётся в истории аккаунта — поэтому отдельная подпись.
  if (n.source === 'browser') return { text: 'Играет в браузере: ' + track, dot: '#6F50FF' };
  return n.state === 'playing' ? { text: 'Сейчас играет: ' + track, dot: '#1FB86B' } : { text: 'Пауза: ' + track, dot: '#E0B800' };
};
const ago = (ts) => {
  if (!ts) return 'ещё не загружалась';
  const m = Math.floor((Date.now() / 1000 - ts) / 60);
  if (m < 1) return 'только что';
  if (m < 60) return m + ' мин назад';
  return new Date(ts * 1000).toLocaleString('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
};

/* ===================== Окна настроек и входа ===================== */
/* o: { r, p, g — секция; h2, fs — шрифты; btnH, btnF — кнопки; desktop — есть ли ПК-настройки и QR } */
const SEC = (o, inner) => `<section style="background:var(--card);border-radius:${o.r}px;padding:${o.p}px;display:flex;flex-direction:column;gap:${o.g}px">${inner}</section>`;
const P = (o, html) => `<p style="margin:0;font-size:${o.fs}px;font-weight:500;line-height:1.5;color:var(--tx2)">${html}</p>`;
const BTN_KIND = { yellow: 'background:#FFE14D;color:#17122B', track: 'background:var(--track);color:var(--tx)', panel: 'background:var(--panel);color:#fff' };
const BTN = (o, act, label, kind) =>
  `<button type="button" data-fid="${act}" data-act="${act}" style="height:${o.btnH}px;padding:0 ${o.btnH / 2}px;border:0;border-radius:${o.btnH / 2}px;${BTN_KIND[kind || 'yellow']};font-size:${o.btnF}px;font-weight:800;cursor:pointer">${label}</button>`;
const LINK_BTN = (o, href, label) =>
  `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer" style="display:inline-flex;align-items:center;height:${o.btnH}px;padding:0 ${o.btnH / 2}px;border-radius:${o.btnH / 2}px;${BTN_KIND.yellow};font-size:${o.btnF}px;font-weight:800;text-decoration:none">${label}</a>`;
const CHIP = (bg, fg, text) => `<span style="display:inline-flex;align-items:center;height:32px;padding:0 14px;border-radius:16px;background:${bg};color:${fg};font-size:13px;font-weight:800">${text}</span>`;
const CHECK = (id, on, label) =>
  `<div style="display:flex;align-items:center;gap:12px;min-height:44px"><input type="checkbox" id="${id}" data-fid="${id}" ${on ? 'checked' : ''} style="width:24px;height:24px;margin:0;accent-color:#6F50FF;cursor:pointer;flex:none"><label for="${id}" style="font-size:16px;font-weight:700;cursor:pointer">${label}</label></div>`;

function accountSection(st, o) {
  const acc = st.status ? st.status.account : null;
  if (!acc || !acc.logged_in) {
    return SEC(o, H2(o.h2, 'Аккаунт Яндекса') +
      P(o, 'Войдите, чтобы считать музыку с телефона и других устройств. Понадобится только отсканировать QR-код телефоном и подтвердить вход — доступ будет только к Яндекс Музыке.') +
      `<div>${BTN(o, 'login', 'Войти через Яндекс')}</div>`);
  }
  const sync = acc.syncing ? 'Загружаю историю из аккаунта…'
    : acc.sync_error ? `<span style="color:#FF7B7B;font-weight:700">${esc(acc.sync_error)}</span>`
    : 'История обновлена ' + ago(acc.last_sync) + (IN_APP
      ? ', дальше — сама: при открытии приложения и в фоне раз в 6 часов.'
      : ', дальше — автоматически каждые 20 минут.');
  return SEC(o, H2(o.h2, 'Аккаунт Яндекса') +
    P(o, `Вы вошли как <strong style="color:var(--tx)">${esc(acc.login)}</strong>. У MinutTreker есть доступ только к Яндекс Музыке.`) +
    P(o, sync) +
    `<div style="display:flex;gap:10px;flex-wrap:wrap">${BTN(o, 'sync', 'Обновить историю')}${BTN(o, 'logout', 'Выйти из аккаунта', 'track')}</div>`);
}

function autostartSection(st, o) {
  return SEC(o, H2(o.h2, 'Запуск') +
    CHECK('autostart', st.status && st.status.autostart, 'Запускать вместе с Windows (сразу в трей)') +
    P(o, 'Минуты на ПК считаются, только пока MinutTreker запущен, поэтому автозапуск лучше включить.'));
}

const deviceLabel = (id) => (id.startsWith('phone-') ? 'Телефон' : 'Компьютер') + ' · ' + id.slice(-6);
function deviceBar(st) {
  const c = st.status && st.status.cloud;
  if (!c) return '';
  const ids = (c.devices || []).filter(id => id !== c.device_id);
  return `<label style="color:var(--tx);font-family:inherit">Устройство: <select id="device-picker" data-fid="device-picker" style="font:inherit;background:var(--card);color:var(--tx);max-width:100%"><option value="">Это устройство</option>${ids.map(id => `<option value="${esc(id)}" ${st.device === id ? 'selected' : ''}>${esc(deviceLabel(id))}</option>`).join('')}</select>${st.device ? ' — сохранённые данные после последнего обмена' : ''}</label>`;
}
function cloudSection(st, o) {
  const c = (st.status && st.status.cloud) || {};
  const setup = IN_APP ? BTN(o, 'cloud-config', 'Подключить хранилище', 'track')
    : `<label>Адрес сервера <input id="cloud-url" type="url" autocomplete="off" placeholder="https://…" value="${esc(c.url || '')}"></label><label>Ключ <input id="cloud-key" type="password" autocomplete="new-password" placeholder="Ключ синхронизации"></label>${BTN(o, 'cloud-config', 'Сохранить', 'track')}`;
  return SEC(o, H2(o.h2, 'Статистика устройств') +
    P(o, 'Замеры сохраняются без интернета. Укажите одинаковые адрес и ключ хранилища на телефоне и ПК. Автоматический обмен — примерно раз в минуту, пока приложение работает; в фоне Android может откладывать отправку.') +
    P(o, c.syncing ? 'Идёт обмен…' : c.error ? esc(c.error) : c.last_sync ? 'Последний обмен: ' + ago(c.last_sync) : 'Обмен ещё не выполнялся.') +
    setup + `<div>${BTN(o, 'cloud-sync', 'Обновить устройства')}</div>` + (st.error ? P(o, esc(st.error)) : ''));
}

function updatesSection(st, o) {
  const u = (st.status && st.status.updates) || {};
  const busy = u.state === 'checking' || u.state === 'downloading';
  const button = busy ? P(o, u.state === 'downloading' ? 'Скачивание: ' + (u.percent || 0) + '%' : 'Проверяю…')
    : BTN(o, 'updates-check', 'Проверить обновления');
  return SEC(o, H2(o.h2, 'Обновление приложения') + P(o, 'Версия ' + esc(u.current || '—') + '. Новая версия скачивается автоматически после проверки. Предварительные выпуски тоже учитываются.') +
    (u.message ? P(o, esc(u.message)) : '') + button +
    (u.ready ? `<div>${BTN(o, 'updates-open', IN_APP ? 'Установить обновление' : 'Открыть папку с обновлением', 'track')}</div>` : ''));
}

function phoneAccessSection(st, o) {
  const s = (st.status && st.status.phone_sound) || {};
  const tracksOn = !!(st.status && st.status.phone_access);
  // 1) По звуку — работает без особых разрешений.
  let sound = CHECK('phone-sound', s.enabled, 'Считать, пока на телефоне играет музыка') +
    P(o, 'MinutTreker проверяет воспроизведение музыки. Запасной режим может учитывать другие приложения и видео с неизвестным типом звука. В шторке будет уведомление «MinutTreker считает минуты».');
  if (s.enabled && s.recording_track) sound += P(o, 'Сейчас считаю трек Яндекс Музыки.');
  else if (s.enabled) sound += P(o, s.running ? (s.playing ? 'Работает: сейчас играет музыка.' : 'Работает: воспроизведение музыки не обнаружено.') : 'Служба не запущена. Выключите и снова включите подсчёт.');
  if (s.error) sound += P(o, esc(s.error));
  if (s.last_check) sound += P(o, 'Последняя проверка воспроизведения: ' + ago(s.last_check) + '.');
  if (s.last_save) sound += P(o, 'Последнее сохранение замера по звуку: ' + ago(s.last_save) + '.');
  if (s.startup_report) sound += `<details><summary>Журнал запуска счётчика</summary>${P(o, esc(s.startup_report).replace(/\n/g, '<br>'))}</details>`;
  if (s.enabled && !s.battery_ok) {
    sound += P(o, 'Чтобы Xiaomi не останавливал подсчёт в фоне: разрешите работу без ограничений и включите ' +
      '«Автозапуск» (Настройки → Приложения → MinutTreker).') + `<div>${BTN(o, 'battery', 'Разрешить работу в фоне')}</div>`;
  }
  // 2) По трекам Яндекс Музыки — нужен доступ к уведомлениям (на телефонах из файла часто закрыт).
  let tracks;
  if (tracksOn) {
    tracks = P(o, '<strong style="color:var(--tx)">По трекам:</strong> доступ к уведомлениям есть. ' + (s.listener_connected ? 'Служба подключена.' : 'Служба пока не подключена к Android.') + ' Названия доступны, когда Яндекс Музыка передаёт данные трека.');
  } else {
    const step = (n, html) => P(o, `<strong style="color:var(--tx)">${n}.</strong> ${html}`);
    tracks = P(o, '<strong style="color:var(--tx)">Ещё точнее — по трекам Яндекс Музыки</strong> (необязательно): нужен доступ к уведомлениям, сами уведомления не читаются.') +
      step(1, 'Нажмите «Включить доступ» и выберите MinutTreker. Если телефон скажет «Ограниченная настройка» — нажмите ОК и вернитесь сюда.') +
      `<div>${BTN(o, 'phone-access', 'Включить доступ', 'track')}</div>` +
      step(2, 'Нажмите «О приложении», затем <strong style="color:var(--tx)">⋮</strong> в правом верхнем углу → «Разрешить ограниченные настройки» и подтвердите.') +
      `<div>${BTN(o, 'app-info', 'О приложении', 'track')}</div>` +
      step(3, 'Снова «Включить доступ» — теперь переключатель MinutTreker включится.');
  }
  return SEC(o, H2(o.h2, 'Учёт на этом телефоне') + sound + tracks);
}

function lanSection(st, o) {
  const lan = st.status ? st.status.lan : { enabled: false, url: '' };
  let body = CHECK('lan', lan.enabled, 'Открывать статистику с телефона по Wi-Fi');
  if (lan.enabled && lan.url) {
    body += `<div style="display:flex;gap:16px;align-items:center;flex-wrap:wrap">
      <div style="padding:10px;background:#fff;border-radius:20px;flex:none"><img src="/api/v1/lan/qr.svg?u=${encodeURIComponent(lan.url)}" width="128" height="128" alt="QR-код ссылки для телефона" style="display:block"></div>
      <div style="flex:1;min-width:200px">${P(o, 'Наведите камеру телефона на код. Телефон должен быть в той же сети Wi-Fi, что и компьютер. Если Windows спросит про доступ к сети — разрешите для частных сетей.')}</div></div>`;
  } else if (lan.enabled) {
    body += P(o, 'Включаю доступ…');
  } else {
    body += P(o, 'Телефон в той же сети Wi-Fi откроет мобильную версию по секретной ссылке из QR-кода. Остальные в сети статистику не увидят.');
  }
  return SEC(o, H2(o.h2, 'Статистика на телефоне') + body);
}

function loginSections(st, o) {
  const L = st.login || { state: 'starting' };
  const rights = SEC(o, H2(o.h2, 'Только Яндекс Музыка') +
    `<div style="display:flex;flex-wrap:wrap;gap:8px">${CHIP('#FFE14D', '#17122B', 'Каталог музыки')}${CHIP('#2EE6D0', '#17122B', 'Ваши плейлисты и история')}</div>` +
    P(o, 'Почта, Диск, платежи, Алиса и умный дом для MinutTreker закрыты. Пароль вводится только на сайте Яндекса.'));
  const title = o.desktop ? 'Вход по QR-коду' : 'Вход через Яндекс';
  if (L.state === 'error') {
    return SEC(o, H2(o.h2, 'Не получилось войти') + P(o, esc(L.error)) + `<div>${BTN(o, 'login', 'Попробовать ещё раз')}</div>`) + rights;
  }
  if (L.state !== 'waiting') return SEC(o, H2(o.h2, title) + P(o, 'Получаю код у Яндекса…')) + rights;

  const code = `<span style="display:inline-block;padding:4px 12px;border-radius:12px;background:var(--track);color:var(--tx);font-family:'Unbounded',sans-serif;font-weight:800;font-size:${o.desktop ? 18 : 17}px;letter-spacing:0.06em">${esc(L.user_code)}</span>`;
  const timer = P(o, '<span id="login-timer"></span>');
  if (!o.desktop) {
    return SEC(o, H2(o.h2, title) +
      P(o, 'Откройте страницу Яндекса и подтвердите вход. Если попросят код, введите:') + `<div>${code}</div>` +
      `<div>${LINK_BTN(o, L.url, 'Открыть страницу Яндекса')}</div>` + timer) + rights;
  }
  const step = (n, bg, fg, html) =>
    `<li style="display:flex;gap:12px;align-items:center;font-size:15px;font-weight:700;line-height:1.5"><span aria-hidden="true" style="width:32px;height:32px;border-radius:50%;background:${bg};color:${fg};font-family:'Unbounded',sans-serif;font-weight:800;font-size:13px;display:flex;align-items:center;justify-content:center;flex:none">${n}</span><span>${html}</span></li>`;
  return SEC(o, H2(o.h2, title) +
    `<div style="display:flex;gap:20px;align-items:center;flex-wrap:wrap">
      <div style="padding:14px;background:#fff;border-radius:24px;flex:none"><img src="/api/v1/login/qr.svg?c=${encodeURIComponent(L.user_code)}" width="176" height="176" alt="QR-код для входа в Яндекс" style="display:block"></div>
      <ol style="margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:14px;flex:1;min-width:220px">
        ${step(1, '#FFE14D', '#17122B', 'Наведите камеру телефона на QR-код')}
        ${step(2, '#FF4F8B', '#17122B', 'Подтвердите вход на странице Яндекса')}
        ${step(3, '#6F50FF', '#fff', 'Если попросят код, введите ' + code)}
      </ol></div>` + timer) + rights;
}
