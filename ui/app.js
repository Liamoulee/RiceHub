'use strict';

/* ==========================================================================
   RiceHub — front-end controller (vanilla JS, no build step)
   The UI runs inside WebKitGTK and talks to the Python backend through a
   small JSON bridge. All catalogue content comes from the external GitHub
   repository configured in settings.
   ========================================================================== */

const APP_FALLBACK_VERSION = '0.4';
const REFRESH_AGE_MS = 15 * 60 * 1000;
const CAROUSEL_INTERVAL_MS = 7500;
const emptyState = () => ({ favorites: [], downloads: {}, applied: {}, backups: [] });

const S = {
  bridgeReady: false,
  appVisible: false,
  bootstrap: null,
  settings: { source: 'Liamoulee/RiceHub-Data', hasToken: false, targetHome: '', appVersion: APP_FALLBACK_VERSION },
  state: emptyState(),
  catalog: null,
  theme: 'sombre',
  route: { name: 'home' },
  catalogFilter: { query: '', sort: 'recent', wms: [] },
  carouselIndex: 0,
  modal: null,
  busy: new Set(),
  refreshing: false,
  settingsBusy: false,
  lastFocus: null,
  lastAutoCheck: 0,
  fatalError: null,
  toastTimers: new Map(),
};

const els = {};

/* --------------------------------------------------------------------------
   Small utilities
   -------------------------------------------------------------------------- */
function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function t(key) {
  if (window.__ricehubI18n && window.__ricehubI18n.t) return window.__ricehubI18n.t(key);
  return key;
}

function currentLang() {
  if (window.__ricehubI18n && window.__ricehubI18n.getLang) return window.__ricehubI18n.getLang();
  return 'fr';
}

function currentLocale() {
  const lang = currentLang();
  return {
    fr: 'fr-FR', en: 'en-US', es: 'es-ES', ru: 'ru-RU', de: 'de-DE',
    pt: 'pt-BR', it: 'it-IT', zh: 'zh-CN', ja: 'ja-JP',
  }[lang] || 'fr-FR';
}

function tf(key, vars) {
  let out = t(key);
  for (const name of Object.keys(vars || {})) {
    out = out.split(`{${name}}`).join(String(vars[name] == null ? '' : vars[name]));
  }
  return out;
}

function icon(name, extraClass = '') {
  return `<svg class="icon ${extraClass}" aria-hidden="true" focusable="false"><use href="#i-${name}"></use></svg>`;
}

function plural(count, singular, pluralForm) {
  const usePlural = currentLang() === 'fr' ? count > 1 : count !== 1;
  return `${count} ${usePlural ? pluralForm : singular}`;
}

function normalizeText(value) {
  return String(value || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
}

function hashStr(value) {
  let hash = 2166136261 >>> 0;
  const text = String(value);
  for (let i = 0; i < text.length; i += 1) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 16777619) >>> 0;
  }
  return hash >>> 0;
}

function fmtDateTime(iso) {
  if (!iso) return t('—');
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return t('—');
  try {
    const formatted = new Intl.DateTimeFormat(currentLocale(), {
      day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
    }).format(date);
    return currentLang() === 'fr' ? formatted.replace(',', ' à') : formatted;
  } catch (err) {
    return date.toLocaleString();
  }
}

function fmtShortDate(iso) {
  if (!iso) return t('—');
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return t('—');
  try {
    return new Intl.DateTimeFormat(currentLocale(), { day: 'numeric', month: 'short', year: 'numeric' }).format(date);
  } catch (err) {
    return date.toLocaleDateString();
  }
}

function fmtBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} ${t('o')}`;
  const units = [t('Ko'), t('Mo'), t('Go')];
  let amount = value / 1024;
  let index = 0;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index += 1;
  }
  const formatted = new Intl.NumberFormat(currentLocale(), { maximumFractionDigits: amount >= 100 ? 0 : 1 }).format(amount);
  return `${formatted} ${units[index]}`;
}

function fmtStars(stars) {
  const value = Number(stars);
  if (!Number.isFinite(value)) return '';
  const locale = currentLocale();
  if (value >= 1000) {
    const thousands = value / 1000;
    const digits = value >= 10000 ? 0 : 1;
    const formatted = new Intl.NumberFormat(locale, { minimumFractionDigits: 0, maximumFractionDigits: digits }).format(thousands);
    return `${formatted} k`;
  }
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(value);
}

function monthLabel() {
  try {
    return new Intl.DateTimeFormat(currentLocale(), { month: 'long', year: 'numeric' }).format(new Date());
  } catch (err) {
    return '';
  }
}

function monthSeed() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

function ageMs(iso) {
  if (!iso) return Infinity;
  const time = new Date(iso).getTime();
  return Number.isNaN(time) ? Infinity : Date.now() - time;
}

function shortPath(path) {
  const home = S.settings && S.settings.targetHome;
  if (!path) return '';
  if (home && (path === home || path.startsWith(home + '/'))) return '~' + path.slice(home.length);
  return path;
}

function prettyRepo(url) {
  if (!url) return '';
  return String(url)
    .replace(/^https?:\/\//i, '')
    .replace(/^www\./i, '')
    .replace(/\.git$/i, '')
    .replace(/\/+$/, '');
}

function initialsFor(rice) {
  const raw = String((rice && rice.wm) || 'R').replace(/[^A-Za-z0-9]/g, '');
  return (raw.slice(0, 2) || 'RH').toUpperCase();
}

/* --------------------------------------------------------------------------
   Derived data
   -------------------------------------------------------------------------- */
function rices() {
  return (S.catalog && Array.isArray(S.catalog.rices)) ? S.catalog.rices : [];
}

function normalizeRice(rice) {
  const r = Object.assign({}, rice || {});
  r.id = r.id || '';
  r.wm = r.wm || 'Rice';
  r.author = r.author || t('Anonyme');
  r.title = r.title || r.displayTitle || t('Sans titre');
  if (!r.displayTitle) r.displayTitle = `[${r.wm}] ${r.title}`;
  r.description = r.description || '';
  r.stars = (typeof r.stars === 'number') ? r.stars : null;
  r.pushedAt = r.pushedAt || null;
  return r;
}

function wmGroups() {
  const map = new Map();
  for (const rice of rices()) {
    if (!map.has(rice.wm)) map.set(rice.wm, []);
    map.get(rice.wm).push(rice);
  }
  const groups = Array.from(map.entries()).map(([wm, items]) => ({ wm, rices: items, count: items.length }));
  groups.sort((a, b) => {
    if (a.wm === 'Other' && b.wm !== 'Other') return 1;
    if (b.wm === 'Other' && a.wm !== 'Other') return -1;
    return a.wm.localeCompare(b.wm, currentLocale(), { sensitivity: 'base' });
  });
  return groups;
}

function findRice(id) {
  if (!id) return null;
  const fromCatalog = rices().find((r) => r.id === id);
  if (fromCatalog) return fromCatalog;
  const download = (S.state.downloads || {})[id];
  if (download && download.rice) return normalizeRice(download.rice);
  return null;
}

function riceState(id) {
  const state = S.state || emptyState();
  return {
    downloaded: !!(state.downloads && state.downloads[id]),
    download: (state.downloads && state.downloads[id]) || null,
    applied: !!(state.applied && state.applied[id]),
    appliedInfo: (state.applied && state.applied[id]) || null,
    favorite: Array.isArray(state.favorites) && state.favorites.includes(id),
  };
}

function catalogListSortedRecent() {
  const order = new Map(rices().map((r, i) => [r.id, i]));
  return rices().slice().sort((a, b) => {
    if (a.pushedAt && b.pushedAt) {
      return b.pushedAt.localeCompare(a.pushedAt) || (order.get(a.id) - order.get(b.id));
    }
    if (a.pushedAt) return -1;
    if (b.pushedAt) return 1;
    return order.get(a.id) - order.get(b.id);
  });
}

function monthlyPicks(seed, count, excludedIds, excludedRepos) {
  const picks = [];
  const skipIds = new Set(excludedIds || []);
  const skipRepos = new Set(excludedRepos || []);
  const groups = wmGroups();
  const shuffledWms = groups
    .map((group) => ({ wm: group.wm, rank: hashStr(`${seed}|wm|${group.wm}`) }))
    .sort((a, b) => a.rank - b.rank || a.wm.localeCompare(b.wm, currentLocale()));

  for (const { wm } of shuffledWms) {
    if (picks.length >= count) break;
    const group = groups.find((g) => g.wm === wm);
    if (!group) continue;
    const sorted = group.rices.slice().sort((a, b) => (
      hashStr(`${seed}|rice|${a.id}`) - hashStr(`${seed}|rice|${b.id}`)
    ));
    for (const rice of sorted) {
      if (skipIds.has(rice.id)) continue;
      if (rice.repoUrl && skipRepos.has(rice.repoUrl)) continue;
      picks.push(rice);
      skipIds.add(rice.id);
      if (rice.repoUrl) skipRepos.add(rice.repoUrl);
      break;
    }
  }

  if (picks.length < count) {
    const rest = rices()
      .filter((r) => !skipIds.has(r.id))
      .sort((a, b) => hashStr(`${seed}|extra|${a.id}`) - hashStr(`${seed}|extra|${b.id}`));
    for (const rice of rest) {
      if (picks.length >= count) break;
      picks.push(rice);
      skipIds.add(rice.id);
    }
  }
  return picks;
}

function featuredList() {
  const list = rices();
  if (!list.length) return [];
  const wanted = Math.min(5, list.length);
  const picks = [];
  const seenIds = new Set();
  const seenRepos = new Set();

  // 1) Real GitHub stars when available: the most starred setups, one per repo.
  const starred = list.filter((r) => typeof r.stars === 'number');
  if (starred.length >= 3) {
    starred.slice().sort((a, b) => (
      (b.stars - a.stars) || a.displayTitle.localeCompare(b.displayTitle, currentLocale())
    )).forEach((rice) => {
      if (picks.length >= wanted) return;
      if (seenIds.has(rice.id)) return;
      if (rice.repoUrl && seenRepos.has(rice.repoUrl)) return;
      picks.push(rice);
      seenIds.add(rice.id);
      if (rice.repoUrl) seenRepos.add(rice.repoUrl);
    });
  }

  // 2) Fallback / completion: a monthly curated rotation across window managers.
  if (picks.length < wanted) {
    const extras = monthlyPicks(
      `featured|${monthSeed()}`, wanted - picks.length,
      Array.from(seenIds), Array.from(seenRepos),
    );
    for (const rice of extras) {
      if (picks.length >= wanted) break;
      picks.push(rice);
      seenIds.add(rice.id);
      if (rice.repoUrl) seenRepos.add(rice.repoUrl);
    }
  }
  return picks;
}

function recentList(count) {
  const list = rices();
  if (!list.length) return [];
  const wanted = Math.min(count, list.length);
  const picks = [];
  const seenIds = new Set();
  const seenRepos = new Set();
  if (list.some((r) => r.pushedAt)) {
    for (const rice of catalogListSortedRecent()) {
      if (picks.length >= wanted) break;
      if (!rice.pushedAt) continue;
      if (seenIds.has(rice.id)) continue;
      if (rice.repoUrl && seenRepos.has(rice.repoUrl)) continue;
      picks.push(rice);
      seenIds.add(rice.id);
      if (rice.repoUrl) seenRepos.add(rice.repoUrl);
    }
  }
  if (picks.length < wanted) {
    const extras = monthlyPicks(
      `recent|${monthSeed()}`, wanted - picks.length,
      Array.from(seenIds), Array.from(seenRepos),
    );
    for (const rice of extras) {
      if (picks.length >= wanted) break;
      picks.push(rice);
      seenIds.add(rice.id);
      if (rice.repoUrl) seenRepos.add(rice.repoUrl);
    }
  }
  return picks;
}

function sortRices(list, sortKey) {
  const order = new Map(rices().map((r, i) => [r.id, i]));
  const copy = list.slice();
  if (sortKey === 'az') {
    return copy.sort((a, b) => a.displayTitle.localeCompare(b.displayTitle, currentLocale(), { numeric: true }));
  }
  if (sortKey === 'stars') {
    return copy.sort((a, b) => {
      const sa = typeof a.stars === 'number' ? a.stars : -1;
      const sb = typeof b.stars === 'number' ? b.stars : -1;
      return (sb - sa) || a.displayTitle.localeCompare(b.displayTitle, currentLocale());
    });
  }
  if (sortKey === 'wm') {
    const wmOrder = new Map(wmGroups().map((g, i) => [g.wm, i]));
    return copy.sort((a, b) => (
      (wmOrder.get(a.wm) - wmOrder.get(b.wm)) || ((order.get(a.id) || 0) - (order.get(b.id) || 0))
    ));
  }
  // "recent": most recently updated on GitHub, catalogue order as fallback.
  return copy.sort((a, b) => {
    if (a.pushedAt && b.pushedAt) {
      return b.pushedAt.localeCompare(a.pushedAt) || ((order.get(a.id) || 0) - (order.get(b.id) || 0));
    }
    if (a.pushedAt) return -1;
    if (b.pushedAt) return 1;
    return (order.get(a.id) || 0) - (order.get(b.id) || 0);
  });
}

function activeWm() {
  return S.route.name === 'wm' ? S.route.wm : 'all';
}

function selectedWms() {
  if (S.route.name === 'wm') return S.route.wm ? [S.route.wm] : [];
  const list = S.catalogFilter && Array.isArray(S.catalogFilter.wms) ? S.catalogFilter.wms : [];
  return list.filter(Boolean);
}

function filteredCatalog() {
  const wms = selectedWms();
  const wmSet = new Set(wms);
  const query = normalizeText((S.catalogFilter.query || '').trim());
  let list = rices().filter((rice) => {
    if (wmSet.size > 0 && !wmSet.has(rice.wm)) return false;
    if (!query) return true;
    const haystack = normalizeText([
      rice.displayTitle, rice.title, rice.author, rice.wm, rice.description, rice.repoFullName,
    ].join(' '));
    return haystack.includes(query);
  });
  list = sortRices(list, S.catalogFilter.sort);
  return list;
}

/* --------------------------------------------------------------------------
   Native bridge
   -------------------------------------------------------------------------- */
const bridge = {
  seq: 0,
  pending: new Map(),
  available() {
    return !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.ricehub);
  },
  call(method, params = {}) {
    if (!this.available()) return Promise.reject(new Error(t('Passerelle native indisponible.')));
    return new Promise((resolve, reject) => {
      const id = ++this.seq;
      this.pending.set(id, { resolve, reject });
      try {
        window.webkit.messageHandlers.ricehub.postMessage(JSON.stringify({ id, method, params }));
      } catch (err) {
        this.pending.delete(id);
        reject(new Error(t('Impossible de contacter le service local.')));
      }
    });
  },
};

window.__ricehubResolve = function resolveFromNative(payload) {
  if (!payload || typeof payload.id === 'undefined') return;
  const entry = bridge.pending.get(payload.id);
  if (!entry) return;
  bridge.pending.delete(payload.id);
  if (payload.ok) entry.resolve(payload.result);
  else entry.reject(new Error(payload.error || t('Une erreur est survenue.')));
};

window.__ricehubEvent = function eventFromNative(name, payload) {
  handleNativeEvent(name, payload || {});
};

function handleNativeEvent(name, payload) {
  if (name === 'download.progress') {
    onDownloadProgress(payload);
  } else if (name === 'state.updated' && payload.state) {
    S.state = payload.state;
  }
}

function onDownloadProgress(progress) {
  if (!progress || !progress.id) return;
  const modal = S.modal;
  if (modal && modal.type === 'apply-loading' && modal.id === progress.id) {
    const status = document.getElementById('apply-loading-status');
    if (status) status.textContent = progressLabel(progress);
  }
  if (modal && modal.type === 'apply-loading' && modal.id === progress.id) {
    const phase = document.getElementById('apply-loading-phase');
    if (phase) {
      const text = progress.phase === 'download' ? t('Téléchargement') : progress.phase === 'extract' ? t('Extraction') : progress.phase === 'clone' ? t('Clonage Git') : t('Préparation');
      phase.textContent = text;
    }
  }
}

function progressLabel(progress) {
  if (!progress) return t('Préparation…');
  if (progress.phase === 'download') {
    const received = Number(progress.received) || 0;
    const total = Number(progress.total) || 0;
    if (total > 0) return tf('Téléchargement depuis GitHub… {received} / {total}', { received: fmtBytes(received), total: fmtBytes(total) });
    return received > 0 ? tf('Téléchargement depuis GitHub… {received}', { received: fmtBytes(received) }) : t('Connexion à GitHub…');
  }
  if (progress.phase === 'clone') return t('Récupération des fichiers avec Git…');
  if (progress.phase === 'extract') return t('Extraction de l’archive…');
  if (progress.phase === 'done') return t('Finalisation…');
  return t('Préparation du téléchargement…');
}

/* --------------------------------------------------------------------------
   Toasts
   -------------------------------------------------------------------------- */
function toast(message, type = 'info', duration) {
  if (!els.toastRoot) return;
  const id = `t${Date.now()}${Math.random().toString(16).slice(2, 6)}`;
  const iconName = type === 'success' ? 'check-circle' : type === 'error' ? 'alert' : type === 'warning' ? 'alert' : 'info';
  const node = document.createElement('div');
  node.className = `toast toast--${type}`;
  node.dataset.toastId = id;
  node.setAttribute('role', type === 'error' ? 'alert' : 'status');
  node.innerHTML = `<span class="toast-icon">${icon(iconName)}</span><span class="toast-msg">${esc(message)}</span><button class="toast-close" data-action="toast-close" data-toast="${id}" aria-label="${esc(t('Fermer la notification'))}">${icon('x')}</button>`;
  els.toastRoot.appendChild(node);
  const ms = duration || (type === 'error' ? 6500 : 4200);
  const timer = window.setTimeout(() => removeToast(id), ms);
  S.toastTimers.set(id, timer);
  while (els.toastRoot.children.length > 4) {
    const first = els.toastRoot.firstElementChild;
    if (first) removeToast(first.dataset.toastId);
    else break;
  }
  requestAnimationFrame(() => node.classList.add('is-in'));
}

function removeToast(id) {
  const timer = S.toastTimers.get(id);
  if (timer) window.clearTimeout(timer);
  S.toastTimers.delete(id);
  const node = els.toastRoot ? els.toastRoot.querySelector(`[data-toast-id="${id}"]`) : null;
  if (!node) return;
  node.classList.remove('is-in');
  node.classList.add('is-out');
  window.setTimeout(() => node.remove(), 220);
}

/* --------------------------------------------------------------------------
   Splash and app visibility
   -------------------------------------------------------------------------- */
function splashMarkup(subtitle, source, variant = 'loading') {
  const src = source || (S.settings && S.settings.source) || 'Liamoulee/RiceHub-Data';
  return `
    <div class="splash-inner">
      <div class="splash-glow" aria-hidden="true"></div>
      <img class="splash-logo" src="../assets/icon.png" alt="" draggable="false">
      <div class="splash-word">RiceHub</div>
      <p class="splash-sub">${esc(subtitle)}</p>
      ${variant === 'loading' ? '<div class="splash-bar" aria-hidden="true"><span></span></div>' : ''}
      <div class="splash-foot">${icon('monitor')} <span>${esc(src)}</span> <span class="splash-dot">·</span> <span>GitHub</span></div>
    </div>`;
}

function renderSplashLoading(subtitle) {
  S.appVisible = false;
  els.app.classList.add('is-hidden');
  els.splash.classList.remove('is-hidden');
  els.splash.classList.add('is-visible');
  els.splash.innerHTML = splashMarkup(subtitle || t('Récupération des rices sur GitHub…'), null, 'loading');
}

function showSplashError(message) {
  S.appVisible = false;
  els.app.classList.add('is-hidden');
  els.splash.classList.remove('is-hidden');
  els.splash.classList.add('is-visible');
  const source = (S.settings && S.settings.source) || (S.bootstrap && S.bootstrap.settings && S.bootstrap.settings.source) || 'Liamoulee/RiceHub-Data';
  els.splash.innerHTML = `
    <div class="splash-inner splash-error">
      <img class="splash-logo splash-logo--small" src="../assets/icon.png" alt="" draggable="false">
      <div class="splash-word splash-word--small">RiceHub</div>
      <div class="error-badge">${icon('cloud-off')} ${t('Catalogue indisponible')}</div>
      <h1>${t('Impossible de charger les rices')}</h1>
      <p class="splash-error-msg">${esc(message)}</p>
      <form class="splash-form" data-form="splash-source" autocomplete="off">
        <label class="field field--compact">
          <span class="field-label">${t('Dépôt GitHub source')}</span>
          <div class="input-row">
            <input type="text" name="source" value="${esc(source)}" placeholder="Liamoulee/RiceHub-Data" spellcheck="false" autocapitalize="off" aria-label="${esc(t('Dépôt GitHub source'))}">
            <button type="submit" class="btn btn-primary">${icon('refresh')} ${t('Réessayer')}</button>
          </div>
        </label>
      </form>
      <button class="text-link splash-retry" data-action="retry">${t('Réessayer avec la source actuelle')}</button>
      <p class="splash-hint">${tf('Vérifie ta connexion Internet et le nom du dépôt (format <code>{format}</code>).', { format: esc(t('propriétaire/dépôt')) })}</p>
    </div>`;
}

function showApp() {
  S.appVisible = true;
  els.splash.classList.remove('is-visible');
  els.splash.classList.add('is-hidden');
  els.app.classList.remove('is-hidden');
}

function renderAll() {
  renderSidebar();
  renderBanner();
  renderView();
  renderModal();
}

/* --------------------------------------------------------------------------
   Catalog refresh
   -------------------------------------------------------------------------- */
function setCatalog(catalog) {
  S.catalog = catalog || null;
  if (!S.catalog) return;
  S.catalog.rices = Array.isArray(S.catalog.rices) ? S.catalog.rices : [];
  const featured = featuredList();
  if (S.carouselIndex >= featured.length) S.carouselIndex = 0;
  if (S.carouselIndex < 0) S.carouselIndex = 0;
}

async function bootstrap() {
  renderSplashLoading(t('Connexion à GitHub…'));
  try {
    const data = await bridge.call('app.bootstrap');
    S.bootstrap = data;
    S.settings = Object.assign({}, S.settings, data.settings || {});
    S.state = data.state || emptyState();
    if (data.catalog) {
      setCatalog(data.catalog);
      showApp();
      renderAll();
      const stale = ageMs(data.catalog.checkedAt || data.catalog.fetchedAt) > REFRESH_AGE_MS;
      if (stale) refreshCatalog({ force: false, background: true });
    } else {
      await refreshCatalog({ force: false });
    }
  } catch (err) {
    S.fatalError = err.message;
    showSplashError(err.message);
  }
}

async function refreshCatalog({ force = false, userInitiated = false, background = false } = {}) {
  if (S.refreshing) return;
  S.refreshing = true;
  S.lastAutoCheck = Date.now();
  if (!S.appVisible) {
    renderSplashLoading(S.catalog ? t('Actualisation du catalogue…') : t('Récupération des rices sur GitHub…'));
  } else {
    renderSidebar();
    if (!background) renderRefreshButtons();
  }
  try {
    const catalog = await bridge.call('catalog.refresh', { force: !!force });
    const wasOffline = !!(S.catalog && S.catalog.offline);
    setCatalog(catalog);
    S.fatalError = null;
    S.refreshing = false;
    renderRefreshButtons();
    if (!S.appVisible) {
      showApp();
      renderAll();
    } else {
      renderSidebar();
      renderBanner();
      const active = document.activeElement;
      const editing = active && ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName);
      if (background && editing && S.route.name !== 'settings') {
        if (document.getElementById('catalog-grid')) updateCatalogGrid();
      } else if (S.modal && S.modal.type === 'apply-confirm') {
        renderModal();
      } else {
        renderView({ preserveScroll: true });
        if (S.modal && S.modal.type === 'detail') renderModal();
      }
    }
    if (catalog.offline) {
      if (!wasOffline || userInitiated) toast(catalog.error || t('Mode hors ligne : le catalogue en cache est utilisé.'), 'warning');
    } else if (userInitiated) {
      toast(catalog.notModified ? t('Le catalogue est déjà à jour.') : t('Catalogue actualisé depuis GitHub.'), 'success');
    }
  } catch (err) {
    S.refreshing = false;
    S.lastAutoCheck = Date.now();
    if (!S.catalog) {
      S.fatalError = err.message;
      showSplashError(err.message);
    } else {
      renderRefreshButtons();
      renderSidebar();
      renderBanner();
      if (userInitiated) toast(err.message, 'error');
    }
  }
}

function renderRefreshButtons() {
  document.querySelectorAll('[data-action="refresh"]').forEach((btn) => {
    btn.classList.toggle('is-busy', S.refreshing);
    btn.disabled = S.refreshing;
    const ic = btn.querySelector('.icon');
    if (ic) ic.classList.toggle('icon--spin', S.refreshing);
  });
}

const THEMES = ['sombre', 'clair', 'noir-profond', 'violet', 'ocean', 'foret', 'ambre', 'nord'];
const THEME_LABELS = {
  sombre: 'Sombre',
  clair: 'Clair',
  'noir-profond': 'Noir profond',
  violet: 'Violet',
  ocean: 'Océan',
  foret: 'Forêt',
  ambre: 'Ambre',
  nord: 'Nord',
};
const LANGUAGES = [
  { code: 'fr', label: 'Français' },
  { code: 'en', label: 'English' },
  { code: 'es', label: 'Español' },
  { code: 'ru', label: 'Русский' },
  { code: 'de', label: 'Deutsch' },
  { code: 'pt', label: 'Português' },
  { code: 'it', label: 'Italiano' },
  { code: 'zh', label: '中文' },
  { code: 'ja', label: '日本語' },
];

function applyTheme(theme) {
  if (!THEMES.includes(theme)) theme = 'sombre';
  S.theme = theme;
  document.documentElement.classList.remove(...THEMES.map((name) => `theme--${name}`));
  document.documentElement.classList.add(`theme--${theme}`);
  try {
    localStorage.setItem('ricehub-theme', theme);
  } catch (err) {
    /* stockage indisponible : le thème reste en mémoire */
  }
}

/* --------------------------------------------------------------------------
   Sidebar
   -------------------------------------------------------------------------- */
function syncInfo() {
  if (S.refreshing) return { cls: 'is-syncing', label: t('Synchronisation…'), title: t('Synchronisation avec GitHub en cours') };
  if (S.catalog && S.catalog.offline) return { cls: 'is-offline', label: t('Hors ligne'), title: (S.catalog.error || t('Mode hors ligne')) + t(' — clique pour réessayer') };
  if (S.catalog) return { cls: 'is-ok', label: t('À jour'), title: tf('Dernière synchronisation : {date}', { date: fmtDateTime(S.catalog.checkedAt || S.catalog.fetchedAt) }) };
  return { cls: '', label: t('—'), title: t('Aucune donnée') };
}

function renderSidebar() {
  if (!els.sidebar) return;
  const groups = wmGroups();
  const total = rices().length;
  const state = S.state || emptyState();
  const dlCount = Object.keys(state.downloads || {}).length;
  const favCount = (state.favorites || []).length;
  const route = S.route;
  const sync = syncInfo();
  const version = (S.settings && S.settings.appVersion) || APP_FALLBACK_VERSION;

  const wmHtml = groups.length
    ? groups.map((group) => {
      const active = (route.name === 'wm' && route.wm === group.wm)
        || (route.name === 'all' && selectedWms().includes(group.wm));
      return `<button class="wm-item ${active ? 'is-active' : ''}" data-action="nav-wm" data-wm="${esc(group.wm)}" title="${esc(tf('Rices {wm}', { wm: group.wm }))}" ${active ? 'aria-current="page"' : ''}>
          <span class="wm-marker" aria-hidden="true"></span>
          <span class="wm-name">${esc(group.wm)}</span>
          <span class="wm-count">${group.count}</span>
        </button>`;
    }).join('')
    : `<div class="wm-empty">${S.catalog ? t('Aucun window manager') : t('Chargement…')}</div>`;

  els.sidebar.innerHTML = `
    <button class="brand" data-action="nav" data-route="home" aria-label="${esc(t('RiceHub — accueil'))}">
      <img class="brand-mark" src="../assets/icon.png" alt="" draggable="false">
      <span class="brand-name">RiceHub</span>
    </button>
    <nav class="side-scroll" aria-label="${esc(t('Catalogue'))}">
      <button class="nav-item ${route.name === 'all' ? 'is-active' : ''}" data-action="nav" data-route="all" ${route.name === 'all' ? 'aria-current="page"' : ''}>
        <span class="nav-ico">${icon('grid')}</span>
        <span class="nav-label">${t('Voir tout')}</span>
        <span class="nav-count">${total}</span>
      </button>
      <div class="side-group">
        <div class="side-eyebrow">${t('Window managers')}</div>
        <div class="wm-list">${wmHtml}</div>
      </div>
    </nav>
    <div class="side-bottom">
      <button class="nav-item ${route.name === 'downloads' ? 'is-active' : ''}" data-action="nav" data-route="downloads" ${route.name === 'downloads' ? 'aria-current="page"' : ''}>
        <span class="nav-ico">${icon('download')}</span>
        <span class="nav-label">${t('Téléchargés')}</span>
        ${dlCount > 0 ? `<span class="nav-badge">${dlCount}</span>` : ''}
      </button>
      <button class="nav-item ${route.name === 'favorites' ? 'is-active' : ''}" data-action="nav" data-route="favorites" ${route.name === 'favorites' ? 'aria-current="page"' : ''}>
        <span class="nav-ico">${icon('heart')}</span>
        <span class="nav-label">${t('Favoris')}</span>
        ${favCount > 0 ? `<span class="nav-badge nav-badge--pink">${favCount}</span>` : ''}
      </button>
      <button class="nav-item ${route.name === 'settings' ? 'is-active' : ''}" data-action="nav" data-route="settings" ${route.name === 'settings' ? 'aria-current="page"' : ''}>
        <span class="nav-ico">${icon('sliders')}</span>
        <span class="nav-label">${t('Paramètres')}</span>
      </button>
      <div class="side-foot">
        <button class="sync-chip ${sync.cls}" data-action="refresh" title="${esc(sync.title)}" aria-label="${esc(sync.label)}" ${S.refreshing ? 'disabled' : ''}>
          <span class="sync-dot" aria-hidden="true"></span>
          <span class="sync-label">${esc(sync.label)}</span>
        </button>
        <span class="version">v${esc(version)}</span>
      </div>
    </div>`;
}

/* --------------------------------------------------------------------------
   Shared fragments: images, buttons, cards
   -------------------------------------------------------------------------- */
function riceImage(rice, extraClass = '', eager = false) {
  const hasImage = !!rice.imageUrl;
  return `<span class="rice-img ${extraClass} ${hasImage ? '' : 'img-error'}">
      <span class="img-fallback" aria-hidden="true"><span>${esc(initialsFor(rice))}</span></span>
      ${hasImage ? `<img src="${esc(rice.imageUrl)}" alt="${esc(tf('Capture de {title}', { title: rice.title || rice.displayTitle || 'rice' }))}" loading="${eager ? 'eager' : 'lazy'}" decoding="async" draggable="false">` : ''}
    </span>`;
}

function downloadButton(rice, context) {
  const st = riceState(rice.id);
  const busyKey = `download:${rice.id}`;
  const applyBusy = S.busy.has(`apply:${rice.id}`);
  const busy = S.busy.has(busyKey);
  const compact = context === 'card' || context === 'row';
  const done = st.downloaded && context === 'card';
  let label = t('Télécharger');
  if (busy) label = t('Téléchargement…');
  else if (done) label = t('Téléchargé');
  else if (st.downloaded) label = t('Télécharger à nouveau');
  const leading = busy ? '<span class="spinner" aria-hidden="true"></span>' : icon(done ? 'check' : 'download');
  const classes = ['btn', 'btn-secondary', compact ? 'btn--sm' : '', done ? 'is-done' : ''].filter(Boolean).join(' ');
  return `<button class="${classes}" data-action="download" data-id="${esc(rice.id)}" ${(busy || applyBusy || done) ? 'disabled' : ''} title="${esc(done ? t('Rice déjà téléchargé') : label)}">
      ${leading}<span class="btn-label">${esc(label)}</span>
    </button>`;
}

function applyButton(rice, context) {
  const st = riceState(rice.id);
  const busyKey = `apply:${rice.id}`;
  const busy = S.busy.has(busyKey);
  const downloadBusy = S.busy.has(`download:${rice.id}`);
  const compact = context === 'card' || context === 'row';
  const label = busy ? t('Préparation…') : (st.applied ? t('Réappliquer') : t('Appliquer'));
  const leading = busy ? '<span class="spinner" aria-hidden="true"></span>' : icon(st.applied ? 'rotate' : 'zap');
  const classes = ['btn', 'btn-primary', compact ? 'btn--sm' : '', context === 'modal' ? 'btn--lg' : ''].filter(Boolean).join(' ');
  return `<button class="${classes}" data-action="apply" data-id="${esc(rice.id)}" ${(busy || downloadBusy) ? 'disabled' : ''} title="${esc(st.applied ? t('Réappliquer cette configuration') : t('Appliquer cette configuration'))}">
      ${leading}<span class="btn-label">${esc(label)}</span>
    </button>`;
}

function stateChip(rice) {
  const st = riceState(rice.id);
  if (st.applied) return `<span class="state-chip state-chip--applied">${icon('check')} ${esc(t('Appliqué'))}</span>`;
  if (st.downloaded) return `<span class="state-chip">${icon('download')} ${esc(t('Téléchargé'))}</span>`;
  return '';
}

function starMarkup(rice) {
  if (typeof rice.stars !== 'number') return '';
  return `<span class="stars-inline" title="${esc(tf('{count} étoiles GitHub', { count: rice.stars }))}">${icon('star', 'icon--fill')} ${esc(fmtStars(rice.stars))}</span>`;
}

function riceCard(rice, { variant = 'grid' } = {}) {
  const st = riceState(rice.id);
  const favLabel = st.favorite ? t('Retirer des favoris') : t('Ajouter aux favoris');
  const metaExtra = [
    typeof rice.stars === 'number' ? `<span class="meta-sep">·</span>${starMarkup(rice)}` : '',
    variant === 'grid' && rice.pushedAt ? `<span class="meta-sep">·</span><span class="meta-date" title="${esc(t('Dernière mise à jour du dépôt'))}">${icon('clock')} ${esc(fmtShortDate(rice.pushedAt))}</span>` : '',
  ].join('');
  return `
    <article class="rice-card rice-card--${variant}" data-card-id="${esc(rice.id)}">
      <div class="card-media-wrap">
        <button class="card-media" data-action="open-rice" data-id="${esc(rice.id)}" aria-label="${esc(tf('Ouvrir la fiche de {title}', { title: rice.displayTitle }))}">
          ${riceImage(rice, 'card-img')}
          <span class="wm-badge">${esc(rice.wm)}</span>
          ${stateChip(rice)}
          <span class="card-hover">${esc(t('Voir le rice'))} ${icon('arrow-up-right')}</span>
        </button>
        <button class="fav-btn card-fav ${st.favorite ? 'is-fav' : ''}" data-action="favorite" data-id="${esc(rice.id)}" aria-label="${esc(favLabel)}" aria-pressed="${st.favorite ? 'true' : 'false'}" title="${esc(favLabel)}">${icon('heart')}</button>
      </div>
      <div class="card-body">
        <button class="card-title" data-action="open-rice" data-id="${esc(rice.id)}">${esc(rice.displayTitle)}</button>
        <div class="card-meta">
          <span class="card-author">${esc(tf('par {author}', { author: rice.author }))}</span>${metaExtra}
        </div>
        <div class="card-actions">
          ${downloadButton(rice, 'card')}
          ${applyButton(rice, 'card')}
        </div>
      </div>
    </article>`;
}

function emptyBlock({ iconName = 'sparkles', title, text, actionLabel, actionAttrs = '' }) {
  return `<div class="empty-state">
      <div class="empty-ico">${icon(iconName)}</div>
      <h3>${esc(title)}</h3>
      <p>${esc(text)}</p>
      ${actionLabel ? `<button class="btn btn-primary" ${actionAttrs}>${esc(actionLabel)}</button>` : ''}
    </div>`;
}

/* --------------------------------------------------------------------------
   Home view
   -------------------------------------------------------------------------- */
function renderBanner() {
  if (!els.banner) return;
  if (S.catalog && S.catalog.offline) {
    els.banner.innerHTML = `<div class="offline-banner" role="status">
        ${icon('cloud-off')}
        <span><strong>${t('Mode hors ligne.')}</strong> ${esc(tf('Catalogue en cache du {date}', { date: fmtDateTime(S.catalog.fetchedAt || S.catalog.checkedAt) }))}${S.catalog.error ? ' — ' + esc(S.catalog.error) : ''}</span>
        <button class="btn btn-secondary btn--sm" data-action="refresh" ${S.refreshing ? 'disabled' : ''}>${icon('refresh')} ${t('Réessayer')}</button>
      </div>`;
  } else {
    els.banner.innerHTML = '';
  }
}

function heroStageMarkup(featured) {
  if (!featured.length) return '';
  const index = Math.max(0, Math.min(S.carouselIndex, featured.length - 1));
  const rice = featured[index];
  const st = riceState(rice.id);
  const favLabel = st.favorite ? t('Retirer des favoris') : t('Ajouter aux favoris');
  return `
    <div class="hero-slide" data-slide-index="${index}">
      <button class="hero-media" data-action="open-rice" data-id="${esc(rice.id)}" aria-label="${esc(tf('Ouvrir la fiche de {title}', { title: rice.displayTitle }))}">
        ${riceImage(rice, 'hero-img', true)}
        <span class="wm-badge wm-badge--hero">${esc(rice.wm)}</span>
        ${typeof rice.stars === 'number' ? `<span class="star-pill" title="${esc(tf('{count} étoiles GitHub', { count: rice.stars }))}">${icon('star', 'icon--fill')} ${esc(fmtStars(rice.stars))}</span>` : ''}
        <span class="hero-view">${esc(t('Voir le rice'))} ${icon('arrow-up-right')}</span>
      </button>
      <div class="hero-caption">
        <button class="hero-name" data-action="open-rice" data-id="${esc(rice.id)}">${esc(rice.displayTitle)}</button>
        <span class="hero-by">${esc(tf('par {author}', { author: rice.author }))}</span>
        <button class="fav-btn fav-btn--plain ${st.favorite ? 'is-fav' : ''}" data-action="favorite" data-id="${esc(rice.id)}" aria-label="${esc(favLabel)}" aria-pressed="${st.favorite ? 'true' : 'false'}" title="${esc(favLabel)}">${icon('heart')}</button>
      </div>
      <div class="hero-actions">
        ${downloadButton(rice, 'hero')}
        ${applyButton(rice, 'hero')}
        ${st.applied ? `<span class="applied-note">${icon('check')} ${esc(tf('Appliqué le {date}', { date: fmtShortDate(st.appliedInfo && st.appliedInfo.appliedAt) }))}</span>` : ''}
      </div>
    </div>`;
}

function heroDotsMarkup(featured) {
  return featured.map((rice, index) => `<button class="dot ${index === S.carouselIndex ? 'is-active' : ''}" data-action="slide-to" data-index="${index}" aria-label="${esc(tf('Afficher le rice {index} sur {total}', { index: index + 1, total: featured.length }))}" aria-current="${index === S.carouselIndex ? 'true' : 'false'}"></button>`).join('');
}

function heroSectionMarkup() {
  const featured = featuredList();
  if (!featured.length) {
    return `<section class="hero hero--empty"><div class="hero-head"><div></div><h1 class="hero-title">${t('Top du mois')}</h1><div></div></div>
        ${emptyBlock({ iconName: 'cloud-off', title: t('Aucun rice à afficher'), text: t('Actualise la source GitHub dans les paramètres pour charger le catalogue.'), actionLabel: t('Ouvrir les paramètres'), actionAttrs: 'data-action="nav" data-route="settings"' })}
      </section>`;
  }
  const sourceLabel = S.catalog && S.catalog.source ? S.catalog.source.repo : 'GitHub';
  return `
    <section class="hero" aria-label="${esc(t('Sélection du mois'))}">
      <div class="hero-head">
        <div class="hero-kicker"><span class="kicker-dot" aria-hidden="true"></span>${esc(t('Sélection'))} <span class="kicker-sep">·</span> ${esc(monthLabel())}</div>
        <h1 class="hero-title">${t('Top du mois')}</h1>
        <div class="hero-tools">
          <span class="hero-source" title="${esc(t('Index chargé depuis GitHub'))}">${icon('code')} <span>${esc(sourceLabel)}</span></span>
          <button class="icon-btn js-refresh-btn" data-action="refresh" aria-label="${esc(t('Actualiser depuis GitHub'))}" title="${esc(t('Actualiser depuis GitHub'))}" ${S.refreshing ? 'disabled' : ''}>${icon('refresh', S.refreshing ? 'icon--spin' : '')}</button>
        </div>
      </div>
      <div class="carousel-wrap" id="carousel-wrap">
        <button class="carousel-arrow carousel-arrow--prev" data-action="slide" data-dir="-1" aria-label="${esc(t('Rice précédent'))}">${icon('chev-left')}</button>
        <div class="carousel-stage" id="carousel-stage">${heroStageMarkup(featured)}</div>
        <button class="carousel-arrow carousel-arrow--next" data-action="slide" data-dir="1" aria-label="${esc(t('Rice suivant'))}">${icon('chev-right')}</button>
      </div>
      <div class="carousel-dots" id="carousel-dots">${heroDotsMarkup(featured)}</div>
    </section>`;
}

function updateHero() {
  const stage = document.getElementById('carousel-stage');
  const dots = document.getElementById('carousel-dots');
  if (!stage) return;
  const featured = featuredList();
  if (!featured.length) return;
  S.carouselIndex = ((S.carouselIndex % featured.length) + featured.length) % featured.length;
  stage.innerHTML = heroStageMarkup(featured);
  if (dots) dots.innerHTML = heroDotsMarkup(featured);
}

function slideBy(direction) {
  const featured = featuredList();
  if (featured.length < 2) return;
  S.carouselIndex = (S.carouselIndex + direction + featured.length) % featured.length;
  updateHero();
}

function slideTo(index) {
  const featured = featuredList();
  if (!featured.length) return;
  S.carouselIndex = Math.max(0, Math.min(index, featured.length - 1));
  updateHero();
}

function homeView() {
  const recent = recentList(2);
  return `
    ${heroSectionMarkup()}
    <section class="recent-section" aria-label="${esc(t('Rices les plus récents'))}">
      <div class="section-head section-head--center">
        <div class="section-kicker">${t('Dernières mises à jour')}</div>
        <h2 class="section-title">${t('Les plus récents')}</h2>
        <button class="text-link section-link" data-action="nav" data-route="all">${esc(t('Voir tout'))} ${icon('arrow-right')}</button>
      </div>
      ${recent.length
        ? `<div class="recent-grid">${recent.map((rice) => riceCard(rice, { variant: 'home' })).join('')}</div>`
        : emptyBlock({ iconName: 'sparkles', title: t('Rien pour le moment'), text: t('Le catalogue GitHub ne contient aucun rice.'), actionLabel: t('Voir les paramètres'), actionAttrs: 'data-action="nav" data-route="settings"' })}
    </section>`;
}

/* --------------------------------------------------------------------------
   Catalogue, favorites, downloads, settings
   -------------------------------------------------------------------------- */
function pageHeaderMarkup({ kicker, titleHtml, subtitle, tools = '' }) {
  return `<header class="page-head">
      <div class="page-head-text">
        <div class="page-kicker">${esc(kicker)}</div>
        <h1 class="page-title">${titleHtml}</h1>
        <p class="page-sub">${esc(subtitle)}</p>
      </div>
      ${tools ? `<div class="page-tools">${tools}</div>` : ''}
    </header>`;
}

function catalogToolsMarkup() {
  return `
    <label class="search-box" for="catalog-search">
      ${icon('search')}
      <input id="catalog-search" type="search" placeholder="${esc(t('Rechercher un rice, un auteur…'))}" value="${esc(S.catalogFilter.query)}" autocomplete="off" spellcheck="false" aria-label="${esc(t('Rechercher dans le catalogue'))}">
    </label>
    <label class="select-box" for="catalog-sort">
      <span class="sr-only">${t('Trier par')}</span>
      <select id="catalog-sort" aria-label="${esc(t('Trier les rices'))}">
        <option value="recent" ${S.catalogFilter.sort === 'recent' ? 'selected' : ''}>${t('Plus récents')}</option>
        <option value="stars" ${S.catalogFilter.sort === 'stars' ? 'selected' : ''}>${t('Plus étoilés')}</option>
        <option value="az" ${S.catalogFilter.sort === 'az' ? 'selected' : ''}>${t('A → Z')}</option>
        <option value="wm" ${S.catalogFilter.sort === 'wm' ? 'selected' : ''}>${t('Par window manager')}</option>
      </select>
      ${icon('chev-down')}
    </label>
    <button class="btn btn-secondary btn--icon-label js-refresh-btn" data-action="refresh" title="${esc(t('Actualiser depuis GitHub'))}" ${S.refreshing ? 'disabled' : ''}>
      ${icon('refresh', S.refreshing ? 'icon--spin' : '')} <span class="btn-label">${t('Actualiser')}</span>
    </button>`;
}

function catalogView() {
  const groups = wmGroups();
  const visible = filteredCatalog();
  const total = rices().length;
  const isWm = S.route.name === 'wm';
  const activeWms = selectedWms();
  const activeSet = new Set(activeWms);
  const titleWm = isWm ? activeWms[0] : '';
  const sourceRepo = (S.catalog && S.catalog.source && S.catalog.source.repo) || (S.settings && S.settings.source) || '';
  const titleHtml = titleWm
    ? `${esc(titleWm)} <span class="title-count" data-catalog-count>${visible.length}</span>`
    : `${esc(t('Tous les'))} <em>${esc(t('rices'))}</em> <span class="title-count" data-catalog-count>${visible.length}</span>`;
  const subtitle = titleWm
    ? tf('Configurations pour {wm}, téléchargeables et applicables en un clic.', { wm: titleWm })
    : `${t('Tout l’index GitHub')}${sourceRepo ? ' · ' + sourceRepo : ''} — ${plural(total, t('rice'), t('rices'))}, ${groups.length ? plural(groups.length, t('window manager'), t('window managers')) : t('aucun window manager')}.`;

  const chips = [
    { key: 'all', label: t('Tous'), count: total },
    ...groups.map((g) => ({ key: g.wm, label: g.wm, count: g.count })),
  ].map((chip) => {
    const active = chip.key === 'all' ? activeSet.size === 0 : activeSet.has(chip.key);
    return `<button class="chip ${active ? 'is-active' : ''}" data-action="set-wm" data-wm="${esc(chip.key)}" aria-pressed="${active ? 'true' : 'false'}">
        <span>${esc(chip.label)}</span><span class="chip-count">${chip.count}</span>
      </button>`;
  }).join('');

  return `
    <section class="page catalog-page">
      ${pageHeaderMarkup({ kicker: t('Catalogue GitHub'), titleHtml, subtitle, tools: catalogToolsMarkup() })}
      <div class="chip-row" role="group" aria-label="${esc(t('Filtrer par window manager'))}">${chips}</div>
      <div id="catalog-grid" class="rice-grid">${visible.length ? visible.map((rice) => riceCard(rice, { variant: 'grid' })).join('') : catalogNoResultsMarkup()}</div>
    </section>`;
}

function catalogNoResultsMarkup() {
  const query = (S.catalogFilter.query || '').trim();
  const wms = selectedWms();
  const where = wms.length ? tf(' dans {wm}', { wm: wms.join(', ') }) : '';
  return `<div class="empty-state empty-state--inline">
      <div class="empty-ico">${icon('search')}</div>
      <h3>${t('Aucun rice trouvé')}</h3>
      <p>${query ? esc(tf('Rien ne correspond à « {query} »{where}.', { query, where })) : esc(tf('Aucun rice{where} pour le moment.', { where }))}</p>
      ${query ? `<button class="btn btn-secondary" data-action="clear-search">${esc(t('Effacer la recherche'))}</button>` : ''}
    </div>`;
}

function updateCatalogGrid() {
  const grid = document.getElementById('catalog-grid');
  if (!grid) return;
  const visible = filteredCatalog();
  grid.innerHTML = visible.length
    ? visible.map((rice) => riceCard(rice, { variant: 'grid' })).join('')
    : catalogNoResultsMarkup();
  document.querySelectorAll('[data-catalog-count]').forEach((node) => { node.textContent = String(visible.length); });
}

function setCatalogWm(wm) {
  if (wm === 'all') {
    S.catalogFilter.wms = [];
    S.route = { name: 'all' };
  } else {
    const selected = selectedWms().slice();
    const index = selected.indexOf(wm);
    if (index >= 0) selected.splice(index, 1);
    else selected.push(wm);
    S.catalogFilter.wms = selected;
    S.route = { name: 'all' };
  }
  renderSidebar();
  renderView({ preserveScroll: true });
}

function favoritesView() {
  const favIds = new Set((S.state.favorites || []));
  const list = rices().filter((rice) => favIds.has(rice.id));
  return `
    <section class="page collection-page">
      ${pageHeaderMarkup({
        kicker: t('Ta collection'),
        titleHtml: `${esc(t('Favoris'))} <span class="title-count">${list.length}</span>`,
        subtitle: t('Retrouve ici les rices que tu as marqués d’un cœur.'),
      })}
      ${list.length
        ? `<div class="rice-grid">${list.map((rice) => riceCard(rice, { variant: 'grid' })).join('')}</div>`
        : emptyBlock({ iconName: 'heart', title: t('Aucun favori pour l’instant'), text: t('Clique sur le cœur d’un rice pour le retrouver ici, même après avoir fermé RiceHub.'), actionLabel: t('Explorer le catalogue'), actionAttrs: 'data-action="nav" data-route="all"' })}
    </section>`;
}

function downloadRows() {
  const downloads = S.state.downloads || {};
  return Object.keys(downloads)
    .map((id) => {
      const entry = downloads[id] || {};
      const rice = findRice(id) || normalizeRice(entry.rice || { id });
      return { id, entry, rice };
    })
    .sort((a, b) => String(b.entry.downloadedAt || '').localeCompare(String(a.entry.downloadedAt || '')));
}

function downloadRowMarkup({ id, entry, rice }) {
  const st = riceState(id);
  const applied = st.applied && st.appliedInfo;
  const backupId = applied ? applied.backupId : null;
  const backups = S.state.backups || [];
  const backup = backupId ? backups.find((b) => b.id === backupId) : null;
  return `
    <article class="download-row" data-download-id="${esc(id)}">
      <button class="download-thumb" data-action="open-rice" data-id="${esc(id)}" aria-label="${esc(tf('Ouvrir la fiche de {title}', { title: rice.displayTitle }))}">
        ${riceImage(rice, 'row-img')}
      </button>
      <div class="download-info">
        <div class="download-top">
          <span class="wm-pill">${esc(rice.wm)}</span>
          ${st.applied ? `<span class="status-pill status-pill--ok">${icon('check')} ${esc(t('Appliqué'))}</span>` : `<span class="status-pill">${icon('download')} ${esc(t('Téléchargé'))}</span>`}
          ${backup ? `<span class="status-pill ${backup.status === 'restored' ? 'status-pill--muted' : 'status-pill--soft'}">${icon('shield')} ${esc(backup.status === 'restored' ? t('Sauvegarde restaurée') : t('Sauvegarde active'))}</span>` : ''}
        </div>
        <button class="download-title" data-action="open-rice" data-id="${esc(id)}">${esc(rice.displayTitle)}</button>
        <div class="download-meta">
          <span>${esc(tf('par {author}', { author: rice.author }))}</span><span class="meta-sep">·</span>
          <span>${esc(tf('Téléchargé le {date}', { date: fmtDateTime(entry.downloadedAt) }))}</span><span class="meta-sep">·</span>
          <span>${esc(fmtBytes(entry.sizeBytes))}</span>
          ${st.applied && applied ? `<span class="meta-sep">·</span><span class="download-applied-at">${esc(tf('Appliqué le {date}', { date: fmtDateTime(applied.appliedAt) }))}</span>` : ''}
        </div>
        <div class="download-path" title="${esc(entry.path)}">${icon('folder')} <code>${esc(shortPath(entry.path))}</code></div>
      </div>
      <div class="download-actions">
        ${applyButton(rice, 'row')}
        <button class="btn btn-secondary btn--sm" data-action="open-folder" data-id="${esc(id)}">${icon('folder-open')} <span>${t('Ouvrir le dossier')}</span></button>
        ${backup && backup.status === 'active' ? `<button class="btn btn-ghost btn--sm" data-action="ask-restore" data-backup="${esc(backup.id)}" data-from="downloads">${icon('rotate')} <span>${t('Restaurer')}</span></button>` : ''}
        <button class="btn btn-ghost btn--sm btn-remove" data-action="ask-remove" data-id="${esc(id)}" data-from="downloads">${icon('trash')} <span>${t('Supprimer')}</span></button>
        <button class="btn btn-ghost btn--sm" data-action="open-rice" data-id="${esc(id)}">${icon('info')} <span>${t('Détails')}</span></button>
      </div>
    </article>`;
}

function downloadsView() {
  const rows = downloadRows();
  return `
    <section class="page downloads-page">
      ${pageHeaderMarkup({
        kicker: t('Bibliothèque locale'),
        titleHtml: `${esc(t('Téléchargés'))} <span class="title-count">${rows.length}</span>`,
        subtitle: t('Les dépôts sont enregistrés dans ton dossier de données. Applique-les quand tu veux, puis restaure l’état précédent en un clic.'),
        tools: `<button class="btn btn-secondary" data-action="nav" data-route="all">${icon('grid')} ${esc(t('Explorer le catalogue'))}</button>`,
      })}
      ${rows.length
        ? `<div class="download-list">${rows.map(downloadRowMarkup).join('')}</div>`
        : emptyBlock({ iconName: 'download', title: t('Aucun rice téléchargé'), text: t('Parcours le catalogue et clique sur « Télécharger » : le dépôt GitHub sera copié localement, sans rien modifier dans ton système.'), actionLabel: t('Explorer le catalogue'), actionAttrs: 'data-action="nav" data-route="all"' })}
    </section>`;
}

function backupListMarkup() {
  const backups = (S.state.backups || []).slice().sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')));
  if (!backups.length) {
    return `<div class="mini-empty">${icon('shield')}<p>${t('Aucune sauvegarde pour le moment. Une sauvegarde est créée automatiquement avant chaque application.')}</p></div>`;
  }
  const shown = backups.slice(0, 8);
  return `<div class="backup-list">
      ${shown.map((backup) => {
        const active = backup.status === 'active';
        return `<div class="backup-row">
            <span class="backup-ico">${icon(active ? 'shield' : 'rotate')}</span>
            <div class="backup-info">
              <div class="backup-title">${esc(backup.riceTitle || t('Sauvegarde'))}</div>
              <div class="backup-meta">${esc(fmtDateTime(backup.createdAt))} · ${plural(Number(backup.fileCount) || 0, t('fichier'), t('fichiers'))}${backup.restoredAt ? t(' · restaurée le ') + esc(fmtDateTime(backup.restoredAt)) : ''}</div>
            </div>
            <span class="status-pill ${active ? 'status-pill--ok' : 'status-pill--muted'}">${active ? esc(t('Active')) : esc(t('Restaurée'))}</span>
            ${active ? `<button class="btn btn-secondary btn--sm" data-action="ask-restore" data-backup="${esc(backup.id)}" data-from="settings">${icon('rotate')} ${esc(t('Restaurer'))}</button>` : ''}
          </div>`;
      }).join('')}
    </div>
    ${backups.length > shown.length ? `<p class="panel-note">${backups.length - shown.length} ${esc(t(backups.length - shown.length > 1 ? 'sauvegardes plus anciennes conservées dans le dossier de sauvegardes.' : 'sauvegarde plus ancienne conservée dans le dossier de sauvegardes.'))}</p>` : ''}`;
}

function settingsView() {
  const settings = S.settings || {};
  const catalog = S.catalog;
  const source = (catalog && catalog.source) || {};
  const rate = catalog && catalog.rateLimit;
  const warnings = (catalog && catalog.warnings) || [];
  let rateLine = '';
  if (rate && typeof rate.remaining === 'number') {
    rateLine = `<div class="data-row"><span>${esc(t('Limite API GitHub'))}</span><span>${rate.remaining}${rate.limit ? ' / ' + rate.limit : ''} ${esc(t('requêtes restantes'))}${rate.authenticated ? ' · ' + esc(t('jeton actif')) : ''}</span></div>`;
  }
  const sourceStats = [
    source.count != null ? plural(source.count, t('rice'), t('rices')) : null,
    source.wmCount != null ? plural(source.wmCount, t('window manager'), t('window managers')) : null,
    source.stars != null ? tf('{count} étoiles', { count: fmtStars(source.stars) }) : null,
    source.pushedAt ? tf('dépôt mis à jour le {date}', { date: fmtShortDate(source.pushedAt) }) : null,
  ].filter(Boolean).join(' · ');

  return `
    <section class="page settings-page">
      ${pageHeaderMarkup({
        kicker: t('Configuration'),
        titleHtml: t('Paramètres'),
        subtitle: t('Choisis le dépôt GitHub qui alimente RiceHub, gère tes données locales et restaure tes sauvegardes.'),
        tools: `<button class="btn btn-secondary js-refresh-btn" data-action="refresh" ${S.refreshing ? 'disabled' : ''}>${icon('refresh', S.refreshing ? 'icon--spin' : '')} <span class="btn-label">${esc(t('Actualiser l’index'))}</span></button>`,
      })}
      <div class="settings-grid">
        <div class="settings-col">
          <section class="panel panel--source">
            <div class="panel-head">
              <span class="panel-ico">${icon('monitor')}</span>
              <div>
                <h2>${t('Source GitHub')}</h2>
                <p>${tf('RiceHub lit l’index léger <code>rices.json</code> du dépôt (nom, description et URL des captures) et ne télécharge les configurations qu’au moment où tu cliques sur <em>{download}</em> ou <em>{apply}</em>. Le catalogue est mis en cache pour fonctionner hors ligne.', { download: esc(t('Télécharger')), apply: esc(t('Appliquer')) })}</p>
              </div>
            </div>
            <div class="source-card">
              <span class="source-mark">${icon('code')}</span>
              <div class="source-info">
                <div class="source-name-row">
                  <span class="source-name">${esc(source.repo || settings.source || t('—'))}</span>
                  ${source.stars != null ? `<span class="stars-inline">${icon('star', 'icon--fill')} ${esc(fmtStars(source.stars))}</span>` : ''}
                </div>
                <div class="source-stats">${esc(sourceStats || t('Index GitHub externe'))}</div>
              </div>
              <button class="btn btn-secondary btn--sm" data-action="open-external" data-url="${esc(source.url || settings.sourceUrl || 'https://github.com/Liamoulee/RiceHub-Data')}">${icon('arrow-up-right')} <span>${t('Ouvrir')}</span></button>
            </div>
            ${source.description ? `<p class="source-desc">${esc(source.description)}</p>` : ''}
            <form class="form" data-form="settings" autocomplete="off">
              <label class="field">
                <span class="field-label">${esc(t('Dépôt GitHub'))}</span>
                <input type="text" name="source" value="${esc(settings.source || 'Liamoulee/RiceHub-Data')}" placeholder="Liamoulee/RiceHub-Data" spellcheck="false" autocapitalize="off" autocomplete="off">
                <span class="field-hint">${tf('Format <code>{format}</code> ou URL GitHub. Le dépôt doit contenir un index <code>rices.json</code> au format RiceHub-Data (ou, au choix, des dossiers <code>&lt;window-manager&gt;/&lt;rice&gt;/rice.json</code> ou un README au format historique).', { format: esc(t('propriétaire/dépôt')) })}</span>
              </label>
              <label class="field">
                <span class="field-label">${t('Jeton GitHub')}<span class="field-optional">${t('Optionnel')}</span></span>
                <div class="input-affix">
                  <input type="password" name="token" placeholder="${esc(settings.hasToken ? t('Jeton enregistré — laisse vide pour le conserver') : t('ghp_… ou github_pat_…'))}" autocomplete="new-password" spellcheck="false" aria-label="${esc(t('Jeton GitHub'))}">
                  ${settings.hasToken ? `<span class="token-saved">${icon('check')} ${t('Enregistré')}</span>` : ''}
                </div>
                <span class="field-hint">${t('Utile pour les dépôts privés et pour éviter la limite de 60 requêtes/heure de l’API GitHub. Stocké uniquement dans <code>~/.config/ricehub/settings.json</code>, lisible par toi seul.')}</span>
              </label>
              ${settings.hasToken ? `<label class="checkline"><input type="checkbox" name="clearToken"><span>${t('Supprimer le jeton enregistré')}</span></label>` : ''}
              <div class="form-actions">
                <button type="submit" class="btn btn-primary" id="settings-submit" ${S.settingsBusy ? 'disabled' : ''}>${S.settingsBusy ? `<span class="spinner" aria-hidden="true"></span> ${esc(t('Synchronisation…'))}` : t('Enregistrer et synchroniser')}</button>
              </div>
              <div id="settings-error" class="form-error" role="alert" hidden></div>
            </form>
          </section>
          <section class="panel">
            <div class="panel-head">
              <span class="panel-ico">${icon('shield')}</span>
              <div>
                <h2>${t('Comment l’application fonctionne')}</h2>
                <p>${t('Une application locale, transparente et réversible.')}</p>
              </div>
            </div>
            <ul class="info-list">
              <li>${icon('download')}<span>${tf('<strong>{label}</strong> copie l’archive du dépôt GitHub dans <code>~/.local/share/ricehub/downloads/</code> sans toucher à ta configuration.', { label: esc(t('Télécharger')) })}</span></li>
              <li>${icon('zap')}<span>${tf('<strong>{label}</strong> détecte les dossiers <code>.config</code>, les dotfiles et les configs de window manager, puis les copie dans ton dossier personnel.', { label: esc(t('Appliquer')) })}</span></li>
              <li>${icon('rotate')}<span>${tf('<strong>{label}</strong> remet en place les fichiers sauvegardés automatiquement avant chaque application.', { label: esc(t('Restaurer')) })}</span></li>
              <li>${icon('terminal')}<span>${tf('Les scripts d’installation des dépôts (<code>install.sh</code>, etc.) ne sont <strong>jamais exécutés</strong> automatiquement.', {})}</span></li>
            </ul>
          </section>
        </div>
        <div class="settings-col">
          <section class="panel">
            <div class="panel-head">
              <span class="panel-ico">${icon('sliders')}</span>
              <div>
                <h2>${t('Thème')}</h2>
                <p>${t('Choisis l’apparence de l’interface. Enregistré localement.')}</p>
              </div>
            </div>
            <div class="theme-options">
              ${THEMES.map((name) => `<button class="btn btn--sm ${name === S.theme ? 'is-active' : ''}" data-action="set-theme" data-theme="${name}">${esc(t(THEME_LABELS[name] || name))}</button>`).join('')}
            </div>
          </section>
          <section class="panel">
            <div class="panel-head">
              <span class="panel-ico">${icon('code')}</span>
              <div>
                <h2>${t('Langue')}</h2>
                <p>${t('Choisis la langue de l’interface. Détectée automatiquement au premier lancement.')}</p>
              </div>
            </div>
            <div class="theme-options">
              ${LANGUAGES.map((lang) => {
                const current = currentLang();
                return `<button class="btn btn--sm ${lang.code === current ? 'is-active' : ''}" data-action="set-lang" data-lang="${lang.code}" lang="${lang.code}">${esc(lang.label)}</button>`;
              }).join('')}
            </div>
          </section>
          <section class="panel">
            <div class="panel-head">
              <span class="panel-ico">${icon('folder')}</span>
              <div>
                <h2>${t('Données locales')}</h2>
                <p>${t('Emplacements utilisés par RiceHub sur cette machine.')}</p>
              </div>
            </div>
            <div class="data-list">
              <div class="data-row"><span>${t('Cibles d’application')}</span><code title="${esc(settings.targetHome || '')}">${esc(shortPath(settings.targetHome || t('—')))}</code></div>
              <div class="data-row"><span>${t('Données & téléchargements')}</span><code title="${esc(settings.dataDir || '')}">${esc(shortPath(settings.dataDir || t('—')))}</code></div>
              <div class="data-row"><span>${t('Dernière synchronisation')}</span><span>${catalog ? esc(fmtDateTime(catalog.checkedAt || catalog.fetchedAt)) : t('—')}</span></div>
              ${catalog && catalog.fetchedAt ? `<div class="data-row"><span>${t('Index GitHub daté du')}</span><span>${esc(fmtDateTime(catalog.fetchedAt))}</span></div>` : ''}
              ${rateLine}
            </div>
            <div class="panel-actions">
              <button class="btn btn-secondary btn--sm" data-action="open-data">${icon('folder-open')} ${esc(t('Dossier de données'))}</button>
              <button class="btn btn-ghost btn--sm" data-action="open-backups">${icon('shield')} ${esc(t('Dossier des sauvegardes'))}</button>
            </div>
            ${warnings.length ? `<div class="inline-note inline-note--warning">${icon('info')}<div>${warnings.map((w) => `<p>${esc(w)}</p>`).join('')}</div></div>` : ''}
          </section>
          <section class="panel">
            <div class="panel-head">
              <span class="panel-ico">${icon('rotate')}</span>
              <div>
                <h2>${t('Sauvegardes')}</h2>
                <p>${t('Chaque « Appliquer » crée un point de restauration.')}</p>
              </div>
            </div>
            ${backupListMarkup()}
          </section>
          <section class="panel panel--about">
            <img src="../assets/icon.png" alt="" class="about-logo" draggable="false">
            <div>
              <div class="about-name">RiceHub <span>v${esc(settings.appVersion || APP_FALLBACK_VERSION)}</span></div>
              <p>${t('Gestionnaire de rices pour Linux. Catalogue, étoiles et dépôts sont récupérés depuis GitHub ; aucune donnée ne quitte ta machine.')}</p>
            </div>
          </section>
        </div>
      </div>
    </section>`;
}

/* --------------------------------------------------------------------------
   View dispatcher
   -------------------------------------------------------------------------- */
function renderView({ preserveScroll = false } = {}) {
  if (!els.view) return;
  const scroller = els.main;
  const previousScroll = scroller ? scroller.scrollTop : 0;
  let html = '';
  switch (S.route.name) {
    case 'all':
    case 'wm':
      html = catalogView();
      break;
    case 'favorites':
      html = favoritesView();
      break;
    case 'downloads':
      html = downloadsView();
      break;
    case 'settings':
      html = settingsView();
      break;
    case 'home':
    default:
      html = homeView();
      break;
  }
  els.view.innerHTML = html;
  if (scroller) scroller.scrollTop = preserveScroll ? previousScroll : 0;
  if (!preserveScroll) window.scrollTo(0, 0);
}

function navigate(name, options = {}) {
  if (!['home', 'all', 'wm', 'downloads', 'favorites', 'settings'].includes(name)) return;
  if (S.modal && S.modal.busy) return;
  S.modal = null;
  renderModal();
  if (name === 'wm') {
    S.catalogFilter.wms = [];
    S.route = { name: 'wm', wm: options.wm };
  } else S.route = { name };
  renderSidebar();
  renderBanner();
  renderView();
  if (els.main) els.main.scrollTop = 0;
}

/* --------------------------------------------------------------------------
   Modal rendering
   -------------------------------------------------------------------------- */
function prettySource(itemSource, root) {
  if (!root || root === '.') return itemSource;
  return `${root}/${itemSource}`;
}

function statusBannerMarkup(rice) {
  const st = riceState(rice.id);
  if (st.applied && st.appliedInfo) {
    return `<div class="status-banner status-banner--ok">
        <span class="status-banner-ico">${icon('check-circle')}</span>
        <div><strong>${esc(tf('Appliqué le {date}', { date: fmtDateTime(st.appliedInfo.appliedAt) }))}</strong><span>${plural(Number(st.appliedInfo.fileCount) || 0, t('fichier copié'), t('fichiers copiés'))} · ${t('sauvegarde')} <code>${esc(st.appliedInfo.backupId || t('—'))}</code></span></div>
      </div>`;
  }
  if (st.downloaded && st.download) {
    return `<div class="status-banner">
        <span class="status-banner-ico">${icon('download')}</span>
        <div><strong>${esc(tf('Téléchargé le {date}', { date: fmtDateTime(st.download.downloadedAt) }))}</strong><span>${esc(fmtBytes(st.download.sizeBytes))} · ${esc(t('prêt à être appliqué'))}</span></div>
      </div>`;
  }
  return '';
}

function detailModalMarkup(rice) {
  const st = riceState(rice.id);
  const favLabel = st.favorite ? t('Retirer des favoris') : t('Ajouter aux favoris');
  const hasRepo = !!rice.repoUrl;
  const pageUrl = rice.pageUrl || null;
  const desc = rice.description || '';
  return `
    <div class="modal modal--detail" role="dialog" aria-modal="true" aria-labelledby="detail-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Fermer (Échap)'))}">${icon('x')}</button>
      <div class="detail-media">
        <div class="detail-image-wrap">
          ${riceImage(rice, 'detail-img', true)}
          <span class="wm-badge wm-badge--hero">${esc(rice.wm)}</span>
          ${typeof rice.stars === 'number' ? `<span class="star-pill star-pill--detail">${icon('star', 'icon--fill')} ${esc(fmtStars(rice.stars))}</span>` : ''}
        </div>
        <div class="detail-media-foot">
          <span class="detail-foot-left">${icon('monitor')} ${esc(rice.wm)}</span>
          <span class="detail-foot-right">${rice.pushedAt ? esc(tf('Dépôt mis à jour le {date}', { date: fmtShortDate(rice.pushedAt) })) : 'RiceHub · GitHub index'}</span>
        </div>
      </div>
      <div class="detail-body">
        <div class="detail-topline">
          <span class="wm-pill">${esc(rice.wm)}</span>
          <button class="fav-btn fav-btn--plain detail-fav ${st.favorite ? 'is-fav' : ''}" data-action="favorite" data-id="${esc(rice.id)}" aria-label="${esc(favLabel)}" aria-pressed="${st.favorite ? 'true' : 'false'}" title="${esc(favLabel)}">${icon('heart')} <span>${esc(st.favorite ? t('En favori') : t('Favori'))}</span></button>
        </div>
        <h2 class="detail-title" id="detail-title">${esc(rice.title || rice.displayTitle)}</h2>
        <div class="detail-author">${t('par')} <strong>${esc(rice.author)}</strong></div>
        <p class="detail-desc ${rice.fallbackDescription ? 'detail-desc--fallback' : ''}">${desc ? esc(desc) : esc(t('Aucune description fournie pour ce rice.'))}</p>
        ${hasRepo
          ? `<button class="repo-link" data-action="open-external" data-url="${esc(rice.repoUrl)}" title="${esc(t('Ouvrir le dépôt dans le navigateur'))}">
              <span class="repo-ico">${icon('code')}</span>
              <span class="repo-text"><span class="repo-label">${t('Dépôt source')}</span><span class="repo-url">${esc(prettyRepo(rice.repoUrl))}</span></span>
              ${icon('arrow-up-right')}
            </button>`
          : (!rice.configUrl
            ? `<div class="inline-note">${icon('info')}<div><p>${t('Ce rice n’a pas de configurations téléchargeables dans RiceHub-Data. Consulte sa fiche ou sa galerie pour l’installer manuellement.')}</p></div></div>`
            : '')}
        ${rice.configUrl
          ? `<button class="repo-link" data-action="open-external" data-url="${esc(rice.configUrl)}" title="${esc(t('Ouvrir le dossier de la rice dans RiceHub-Data'))}">
              <span class="repo-ico">${icon('folder-open')}</span>
              <span class="repo-text"><span class="repo-label">${t('Fichiers hébergés')}</span><span class="repo-url">${esc(prettyRepo(rice.configUrl))}</span></span>
              ${icon('arrow-up-right')}
            </button>`
          : ''}
        ${statusBannerMarkup(rice)}
        <div class="detail-actions">
          ${downloadButton(rice, 'modal')}
          ${applyButton(rice, 'modal')}
        </div>
        ${st.applied && st.appliedInfo && st.appliedInfo.backupId ? `<button class="btn btn-ghost btn--sm detail-restore" data-action="ask-restore" data-backup="${esc(st.appliedInfo.backupId)}" data-from="detail">${icon('rotate')} ${esc(t('Restaurer l’état précédent'))}</button>` : ''}
        ${(st.downloaded || st.applied) ? `<button class="btn btn-ghost btn--sm detail-restore detail-remove" data-action="ask-remove" data-id="${esc(rice.id)}" data-from="detail">${icon('trash')} ${esc(t('Supprimer le rice'))}</button>` : ''}
        ${(st.downloaded || pageUrl) ? `<div class="detail-secondary">
            ${st.downloaded ? `<button class="text-link" data-action="open-folder" data-id="${esc(rice.id)}">${icon('folder-open')} ${esc(t('Ouvrir le dossier téléchargé'))}</button>` : ''}
            ${pageUrl ? `<button class="text-link" data-action="open-external" data-url="${esc(pageUrl)}">${icon('arrow-up-right')} ${esc(t('Voir sur RiceHub'))}</button>` : ''}
          </div>` : ''}
        <div class="safety-note">
          ${icon('shield')}
          <p>${tf('<strong>Locale et réversible.</strong> RiceHub copie les fichiers de config dans <code>~/.config</code> et ton dossier personnel, après avoir sauvegardé ceux qui existent. Les scripts du dépôt ne sont jamais exécutés.', {})}</p>
        </div>
      </div>
    </div>`;
}

function applyLoadingMarkup(modal) {
  const rice = findRice(modal.id);
  const title = rice ? rice.displayTitle : t('ce rice');
  return `
    <div class="modal modal--flow modal--loading" role="dialog" aria-modal="true" aria-label="${esc(t('Préparation de l’application'))}">
      <div class="loading-orbit" aria-hidden="true">
        <span class="loading-ring"></span>
        <img src="../assets/icon.png" alt="" draggable="false">
      </div>
      <div class="flow-kicker" id="apply-loading-phase">${modal.downloadRequired ? t('Téléchargement depuis GitHub') : t('Analyse du dépôt')}</div>
      <h2 class="flow-title">${esc(t('Préparation de'))} <span class="serif-accent">${esc(title)}</span></h2>
      <p class="flow-sub" id="apply-loading-status">${esc(modal.status || t('Analyse des fichiers de configuration…'))}</p>
      <div class="progress-track progress-track--indeterminate" aria-hidden="true"><span></span></div>
      <p class="flow-foot">${icon('shield')} ${esc(t('Rien n’est modifié tant que tu n’as pas confirmé.'))}</p>
    </div>`;
}

function planItemMarkup(plan, item) {
  const src = prettySource(item.source, plan.root);
  const iconName = item.kind === 'dir' ? 'folder' : 'file';
  return `<div class="plan-row">
      <span class="plan-file-ico">${icon(iconName)}</span>
      <div class="plan-paths">
        <div class="plan-source" title="${esc(src)}"><span class="plan-from">${esc(src)}</span><span class="plan-arrow" aria-hidden="true">→</span><span class="plan-to">${esc(item.target)}</span></div>
        <div class="plan-sub">${plural(Number(item.files) || 0, t('fichier'), t('fichiers'))} · ${esc(fmtBytes(item.bytes))}</div>
      </div>
      <span class="plan-pill ${item.conflict ? 'plan-pill--replace' : 'plan-pill--new'}">${item.conflict ? `${icon('rotate')} ${esc(`${item.conflicts} ${item.conflicts > 1 ? t('remplacés') : t('remplacé')}`)}` : esc(t('nouveau'))}</span>
    </div>`;
}

function applyConfirmMarkup(modal) {
  const rice = findRice(modal.id);
  const plan = modal.plan;
  const title = rice ? rice.displayTitle : t('ce rice');
  const conflicts = Number(plan.conflicts) || 0;
  const files = Number(plan.fileCount) || 0;
  const warnings = (plan.warnings || []).filter(Boolean);
  const replaceText = conflicts > 0
    ? `${plural(conflicts, t('fichier existant sera sauvegardé'), t('fichiers existants seront sauvegardés'))} ${t(conflicts > 1 ? 'puis remplacés.' : 'puis remplacé.')}`
    : t('Aucun fichier existant ne sera écrasé.');
  return `
    <div class="modal modal--flow" role="dialog" aria-modal="true" aria-labelledby="apply-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Annuler'))}" ${modal.busy ? 'disabled' : ''}>${icon('x')}</button>
      <div class="flow-icon flow-icon--apply">${icon('zap')}</div>
      <div class="flow-kicker">${esc(t('Application'))}</div>
      <h2 class="flow-title" id="apply-title">${t('Appliquer')}<span class="serif-accent">${esc(title)}</span> ?</h2>
      <p class="flow-sub">${plural(files, t('fichier sera copié'), t('fichiers seront copiés'))} dans <code>${esc(shortPath(S.settings.targetHome || '~'))}</code>. ${esc(replaceText)}</p>
      <div class="plan-summary">
        <div><strong>${files}</strong><span>${esc(t('fichiers'))}</span></div>
        <div><strong>${conflicts}</strong><span>${esc(t('remplacés'))}</span></div>
        <div><strong>${esc(fmtBytes(plan.totalBytes))}</strong><span>${esc(t('taille'))}</span></div>
      </div>
      <div class="plan-list" tabindex="0" aria-label="${esc(t('Fichiers qui seront copiés'))}">
        ${plan.items.map((item) => planItemMarkup(plan, item)).join('')}
      </div>
      ${warnings.length ? `<div class="plan-warnings">${warnings.map((w) => `<div class="plan-warning">${icon('alert')}<span>${esc(w)}</span></div>`).join('')}</div>` : ''}
      <div class="flow-actions">
        <button class="btn btn-secondary btn--lg" data-action="modal-close" ${modal.busy ? 'disabled' : ''}>${t('Annuler')}</button>
        <button class="btn btn-primary btn--lg" data-action="apply-confirm" ${modal.busy ? 'disabled' : ''}>
          ${modal.busy ? `<span class="spinner" aria-hidden="true"></span> ${esc(t('Application en cours…'))}` : `${icon('check')} ${esc(t('Appliquer maintenant'))}`}
        </button>
      </div>
      <p class="flow-foot">${icon('shield')} ${esc(t('Sauvegarde automatique avant toute modification. Les scripts d’installation du dépôt ne sont pas exécutés.'))}</p>
    </div>`;
}

function applyEmptyMarkup(modal) {
  const rice = findRice(modal.id);
  const plan = modal.plan || { warnings: [], scripts: [] };
  const warnings = Array.isArray(plan.warnings) ? plan.warnings.filter(Boolean) : [];
  const title = rice ? rice.displayTitle : t('ce rice');
  const hasRepo = rice && rice.repoUrl;
  return `
    <div class="modal modal--flow modal--compact" role="dialog" aria-modal="true" aria-labelledby="empty-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Fermer'))}">${icon('x')}</button>
      <div class="flow-icon flow-icon--neutral">${icon('package')}</div>
      <div class="flow-kicker">${esc(t('Analyse terminée'))}</div>
      <h2 class="flow-title" id="empty-title">${t('Aucune config reconnue')}</h2>
      <p class="flow-sub">${tf('{title} a bien été téléchargé, mais RiceHub n’a pas trouvé de dossier <code>.config</code>, de dotfiles ou de configuration de window manager à la racine du dépôt.', { title: esc(title) })}</p>
      ${warnings.length ? `<div class="plan-warnings plan-warnings--single">${warnings.map((w) => `<div class="plan-warning">${icon('info')}<span>${esc(w)}</span></div>`).join('')}</div>` : ''}
      <p class="flow-foot flow-foot--left">${icon('folder')} ${t('Le dépôt complet reste disponible dans')} <code>${esc(shortPath((riceState(modal.id).download || {}).path || ''))}</code>.</p>
      <div class="flow-actions">
        <button class="btn btn-secondary btn--lg" data-action="modal-close">${t('Fermer')}</button>
        <button class="btn btn-secondary btn--lg" data-action="open-folder" data-id="${esc(modal.id)}">${icon('folder-open')} ${esc(t('Ouvrir le dossier'))}</button>
        ${hasRepo ? `<button class="btn btn-primary btn--lg" data-action="open-external" data-url="${esc(rice.repoUrl)}">${icon('arrow-up-right')} ${esc(t('Voir le dépôt'))}</button>` : ''}
      </div>
    </div>`;
}

function errorModalMarkup(modal) {
  return `
    <div class="modal modal--flow modal--compact" role="dialog" aria-modal="true" aria-labelledby="error-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Fermer'))}">${icon('x')}</button>
      <div class="flow-icon flow-icon--error">${icon('alert')}</div>
      <div class="flow-kicker">${esc(modal.kicker || t('Une erreur est survenue'))}</div>
      <h2 class="flow-title" id="error-title">${esc(modal.title || t('L’opération n’a pas abouti'))}</h2>
      <p class="flow-sub">${esc(modal.error || t('Erreur inconnue.'))}</p>
      <div class="flow-actions">
        <button class="btn btn-secondary btn--lg" data-action="modal-close">${t('Fermer')}</button>
        ${modal.id ? `<button class="btn btn-primary btn--lg" data-action="apply" data-id="${esc(modal.id)}">${icon('refresh')} ${t('Réessayer')}</button>` : ''}
      </div>
    </div>`;
}

function applySuccessMarkup(modal) {
  const rice = findRice(modal.id);
  const result = modal.result || {};
  const title = rice ? rice.displayTitle : (result.riceTitle || 'Rice');
  const items = Array.isArray(result.items) ? result.items : [];
  const shownItems = items.slice(0, 5);
  const hiddenItems = Math.max(0, items.length - shownItems.length);
  const backupId = result.backupId || modal.backupId || '';
  const backups = S.state.backups || [];
  const backup = backups.find((b) => b.id === backupId);
  const canRestore = backup && backup.status === 'active';
  return `
    <div class="modal modal--flow modal--success" role="dialog" aria-modal="true" aria-labelledby="success-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Fermer'))}">${icon('x')}</button>
      <div class="success-mark" aria-hidden="true">${icon('check')}</div>
      <div class="flow-kicker flow-kicker--success">${t('Terminé')}</div>
      <h2 class="flow-title" id="success-title"><span class="serif-accent">${esc(title)}</span> ${esc(t('est appliqué'))}</h2>
      <p class="flow-sub">${esc(plural(Number(result.fileCount) || 0, t('fichier copié'), t('fichiers copiés')))} · ${esc(plural(Number(result.replacedCount) || 0, t('fichier sauvegardé'), t('fichiers sauvegardés')))} · ${esc(plural(Number(result.createdCount) || 0, t('nouveau fichier'), t('nouveaux fichiers')))}.</p>
      <div class="result-card">
        <div class="result-block">
          <div class="result-label">${icon('folder')} ${esc(t('Fichiers appliqués'))}</div>
          <div class="result-targets">
            ${shownItems.map((item) => `<div class="result-target"><span>${esc(item.target)}</span><small>${esc(plural(Number(item.files) || 0, t('fichier'), t('fichiers')))}${item.conflict ? esc(t(' · remplacé')) : ''}</small></div>`).join('')}
            ${hiddenItems > 0 ? `<div class="result-more">+ ${esc(plural(hiddenItems, t('autre dossier'), t('autres dossiers')))}</div>` : ''}
          </div>
        </div>
        <div class="result-block">
          <div class="result-label">${icon('shield')} ${esc(t('Sauvegarde'))}</div>
          <div class="result-backup"><code>${esc(backupId)}</code><small>${esc(tf('Créée le {date}', { date: fmtDateTime(result.appliedAt) }))}${Number(result.replacedCount) > 0 ? esc(t(' — restauration possible à tout moment')) : esc(t(' — aucun fichier existant remplacé'))}.</small></div>
        </div>
      </div>
      <div class="next-step">${icon('info')}<p><strong>${t('Dernière étape :')}</strong> ${esc(t('redémarre ton gestionnaire de fenêtres ou ta session pour charger la configuration. Les polices, paquets et scripts du dépôt restent à installer manuellement si besoin.'))}</p></div>
      <div class="flow-actions">
        ${canRestore ? `<button class="btn btn-secondary btn--lg" data-action="ask-restore" data-backup="${esc(backupId)}" data-from="success" ${modal.busy ? 'disabled' : ''}>${icon('rotate')} ${esc(t('Restaurer l’état précédent'))}</button>` : ''}
        <button class="btn btn-ghost btn--lg btn-remove" data-action="ask-remove" data-id="${esc(modal.id)}" data-from="success" ${modal.busy ? 'disabled' : ''}>${icon('trash')} ${esc(t('Supprimer le rice'))}</button>
        <button class="btn btn-primary btn--lg" data-action="modal-close">${t('Terminer')}</button>
      </div>
    </div>`;
}

function restoreConfirmMarkup(modal) {
  const backup = (S.state.backups || []).find((b) => b.id === modal.backupId) || {};
  const title = backup.riceTitle || t('ce rice');
  return `
    <div class="modal modal--flow modal--compact" role="dialog" aria-modal="true" aria-labelledby="restore-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Annuler'))}" ${modal.busy ? 'disabled' : ''}>${icon('x')}</button>
      <div class="flow-icon flow-icon--neutral">${icon('rotate')}</div>
      <div class="flow-kicker">${t('Restauration')}</div>
      <h2 class="flow-title" id="restore-title">${t('Restaurer l’état précédent ?')}</h2>
      <p class="flow-sub">${t('Les fichiers appliqués par')} <strong>${esc(title)}</strong> ${esc(t('seront retirés et ceux qui existaient avant seront remis à leur place. Les modifications que tu as faites depuis seront écrasées.'))}</p>
      <div class="plan-summary plan-summary--two">
        <div><strong>${esc(fmtShortDate(backup.createdAt))}</strong><span>${t('sauvegarde du')}</span></div>
        <div><strong>${plural(Number(backup.fileCount) || 0, t('fichier'), t('fichiers'))}</strong><span>${t('à restaurer')}</span></div>
      </div>
      <div class="flow-actions">
        <button class="btn btn-secondary btn--lg" data-action="modal-close" ${modal.busy ? 'disabled' : ''}>${t('Annuler')}</button>
        <button class="btn btn-primary btn--lg" data-action="restore-confirm" ${modal.busy ? 'disabled' : ''}>${modal.busy ? `<span class="spinner" aria-hidden="true"></span> ${esc(t('Restauration…'))}` : `${icon('rotate')} ${esc(t('Oui, restaurer'))}`}</button>
      </div>
      <p class="flow-foot">${icon('shield')} ${esc(t('La sauvegarde reste conservée dans le dossier des sauvegardes.'))}</p>
    </div>`;
}

function restoreSuccessMarkup(modal) {
  const result = modal.result || {};
  const removed = Number(result.removedCount) || 0;
  const restored = Number(result.restoredCount) || 0;
  const parts = [];
  if (removed > 0) parts.push(plural(removed, t('fichier ajouté retiré'), t('fichiers ajoutés retirés')));
  if (restored > 0) parts.push(plural(restored, t('fichier d’origine remis en place'), t('fichiers d’origine remis en place')));
  const summary = parts.length ? parts.join(', ') : plural(Number(result.fileCount) || 0, t('fichier pris en compte'), t('fichiers pris en compte'));
  return `
    <div class="modal modal--flow modal--compact modal--success" role="dialog" aria-modal="true" aria-labelledby="restore-success-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Fermer'))}">${icon('x')}</button>
      <div class="success-mark" aria-hidden="true">${icon('rotate')}</div>
      <div class="flow-kicker flow-kicker--success">${t('Restauration terminée')}</div>
      <h2 class="flow-title" id="restore-success-title">${t('L’état précédent est restauré')}</h2>
      <p class="flow-sub">${esc(summary)}. ${esc(t('Redémarre ton gestionnaire de fenêtres ou ta session pour que les changements soient pris en compte.'))}</p>
      <div class="flow-actions">
        <button class="btn btn-primary btn--lg" data-action="modal-close">${t('Fermer')}</button>
      </div>
    </div>`;
}

function removeConfirmMarkup(modal) {
  const rice = findRice(modal.id) || normalizeRice(((S.state.downloads || {})[modal.id] || {}).rice || { id: modal.id });
  const st = riceState(modal.id);
  const title = rice.displayTitle || modal.id;
  return `
    <div class="modal modal--flow modal--compact" role="dialog" aria-modal="true" aria-labelledby="remove-title">
      <button class="modal-close" data-action="modal-close" aria-label="${esc(t('Fermer'))}" title="${esc(t('Annuler'))}" ${modal.busy ? 'disabled' : ''}>${icon('x')}</button>
      <div class="flow-icon flow-icon--error">${icon('trash')}</div>
      <div class="flow-kicker">${t('Suppression')}</div>
      <h2 class="flow-title" id="remove-title">${t('Supprimer ce rice ?')}</h2>
      <p class="flow-sub">${tf('{title} et son dossier téléchargé seront supprimés de RiceHub. Cette action est irréversible.', { title: esc(title) })}</p>
      ${st.applied ? `<div class="inline-note inline-note--warning">${icon('alert')}<div><p>${t('Ce rice est actuellement appliqué. Ses fichiers de configuration dans ton dossier personnel ne seront pas retirés ; restaure la sauvegarde active d’abord si tu veux revenir en arrière.')}</p></div></div>` : ''}
      <div class="flow-actions">
        <button class="btn btn-secondary btn--lg" data-action="modal-close" ${modal.busy ? 'disabled' : ''}>${t('Annuler')}</button>
        <button class="btn btn-danger btn--lg" data-action="remove-confirm" ${modal.busy ? 'disabled' : ''}>${modal.busy ? `<span class="spinner" aria-hidden="true"></span> ${esc(t('Suppression…'))}` : `${icon('trash')} ${esc(t('Supprimer définitivement'))}`}</button>
      </div>
    </div>`;
}

function renderModal() {
  if (!els.modalRoot) return;
  const modal = S.modal;
  if (!modal) {
    els.modalRoot.innerHTML = '';
    document.body.classList.remove('modal-open');
    return;
  }
  let content = '';
  let sizeClass = '';
  switch (modal.type) {
    case 'detail': {
      const rice = findRice(modal.id);
      if (!rice) { S.modal = null; els.modalRoot.innerHTML = ''; document.body.classList.remove('modal-open'); return; }
      content = detailModalMarkup(rice);
      sizeClass = 'modal-backdrop--detail';
      break;
    }
    case 'apply-loading':
      content = applyLoadingMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    case 'apply-confirm':
      content = applyConfirmMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    case 'apply-empty':
      content = applyEmptyMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    case 'apply-success':
      content = applySuccessMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    case 'error':
      content = errorModalMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    case 'restore-confirm':
      content = restoreConfirmMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    case 'restore-success':
      content = restoreSuccessMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    case 'remove-confirm':
      content = removeConfirmMarkup(modal);
      sizeClass = 'modal-backdrop--flow';
      break;
    default:
      S.modal = null;
      els.modalRoot.innerHTML = '';
      document.body.classList.remove('modal-open');
      return;
  }
  document.body.classList.add('modal-open');
  els.modalRoot.innerHTML = `<div class="modal-backdrop ${sizeClass}" data-action="modal-backdrop">${content}</div>`;
  const focusTarget = els.modalRoot.querySelector('[data-autofocus]') || els.modalRoot.querySelector('.modal-close') || els.modalRoot.querySelector('button');
  if (focusTarget) {
    try { focusTarget.focus({ preventScroll: true }); } catch (err) { focusTarget.focus(); }
  }
}

function openModal(modal) {
  if (!S.modal) S.lastFocus = document.activeElement;
  S.modal = modal;
  renderModal();
}

function closeModal(force = false) {
  const modal = S.modal;
  if (!modal) return;
  if (!force && (modal.busy || modal.type === 'apply-loading')) return;
  if ((modal.type === 'restore-confirm' || modal.type === 'remove-confirm') && modal.returnModal && !force) {
    S.modal = modal.returnModal;
    renderModal();
    return;
  }
  S.modal = null;
  renderModal();
  if (S.lastFocus && document.contains(S.lastFocus)) {
    try { S.lastFocus.focus({ preventScroll: true }); } catch (err) { /* ignore */ }
  }
  S.lastFocus = null;
}

/* --------------------------------------------------------------------------
   Operations
   -------------------------------------------------------------------------- */
function openDetail(id) {
  if (!findRice(id)) { toast(t('Ce rice est introuvable.'), 'error'); return; }
  openModal({ type: 'detail', id });
}

function slideFromDataset(el) {
  return parseInt(el && el.dataset ? el.dataset.index : '0', 10) || 0;
}

async function toggleFavorite(id) {
  const rice = findRice(id);
  if (!rice) return;
  const current = riceState(id).favorite;
  try {
    const res = await bridge.call('rice.favorite', { id, favorite: !current });
    S.state = res.state || S.state;
    renderSidebar();
    if (S.modal && S.modal.type === 'detail') renderModal();
    else renderView({ preserveScroll: true });
    toast(!current ? t('Ajouté aux favoris.') : t('Retiré des favoris.'), 'success', 2200);
  } catch (err) {
    toast(err.message, 'error');
  }
}

async function downloadRice(id) {
  const rice = findRice(id);
  if (!rice || S.busy.has(`download:${id}`) || S.busy.has(`apply:${id}`)) return;
  S.busy.add(`download:${id}`);
  renderSidebar();
  renderView({ preserveScroll: true });
  if (S.modal && S.modal.type === 'detail') renderModal();
  try {
    const res = await bridge.call('rice.download', { id });
    S.state = res.state || S.state;
    S.busy.delete(`download:${id}`);
    renderSidebar();
    renderView({ preserveScroll: true });
    if (S.modal && S.modal.type === 'detail') renderModal();
    toast(tf('{title} téléchargé.', { title: rice.displayTitle }), 'success');
  } catch (err) {
    S.busy.delete(`download:${id}`);
    renderSidebar();
    renderView({ preserveScroll: true });
    if (S.modal && S.modal.type === 'detail') renderModal();
    toast(err.message, 'error');
  }
}

async function startApply(id) {
  const rice = findRice(id);
  if (!rice) return;
  if (S.busy.has(`apply:${id}`) || S.busy.has(`download:${id}`)) return;
  const alreadyDownloaded = riceState(id).downloaded;
  S.busy.add(`apply:${id}`);
  openModal({
    type: 'apply-loading',
    id,
    downloadRequired: !alreadyDownloaded,
    status: alreadyDownloaded ? t('Analyse des fichiers de configuration…') : t('Connexion à GitHub…'),
  });
  renderSidebar();
  renderView({ preserveScroll: true });
  try {
    const res = await bridge.call('rice.plan', { id });
    S.state = res.state || S.state;
    S.busy.delete(`apply:${id}`);
    const plan = res.plan;
    if (!plan || !Array.isArray(plan.items) || plan.items.length === 0) {
      S.modal = { type: 'apply-empty', id, plan: plan || { warnings: [], items: [] } };
    } else {
      S.modal = { type: 'apply-confirm', id, plan, busy: false };
    }
  } catch (err) {
    S.busy.delete(`apply:${id}`);
    S.modal = { type: 'error', kicker: t('Préparation impossible'), title: t('Impossible de préparer l’application'), error: err.message, id };
  }
  renderSidebar();
  renderView({ preserveScroll: true });
  renderModal();
}

async function confirmApply() {
  const modal = S.modal;
  if (!modal || modal.type !== 'apply-confirm' || modal.busy) return;
  const id = modal.id;
  const rice = findRice(id);
  modal.busy = true;
  S.busy.add(`apply:${id}`);
  renderModal();
  renderSidebar();
  renderView({ preserveScroll: true });
  try {
    const res = await bridge.call('rice.apply', { id });
    S.state = res.state || S.state;
    S.busy.delete(`apply:${id}`);
    S.modal = { type: 'apply-success', id, result: res.result || {}, busy: false };
  } catch (err) {
    S.busy.delete(`apply:${id}`);
    S.modal = {
      type: 'error',
      kicker: t('Application interrompue'),
      title: t('L’application n’a pas abouti'),
      error: err.message,
      id,
    };
  }
  renderSidebar();
  renderView({ preserveScroll: true });
  renderModal();
  if (S.modal && S.modal.type === 'apply-success' && rice) {
    toast(tf('{title} appliqué.', { title: rice.displayTitle }), 'success');
  }
}

function askRestore(backupId, from) {
  if (!backupId) return;
  const backup = (S.state.backups || []).find((b) => b.id === backupId);
  if (!backup) { toast(t('Sauvegarde introuvable.'), 'error'); return; }
  if (backup.status !== 'active') { toast(t('Cette sauvegarde a déjà été restaurée.'), 'info'); return; }
  const current = S.modal;
  const returnModal = current && current.type !== 'restore-confirm' ? Object.assign({}, current, { busy: false }) : null;
  S.modal = { type: 'restore-confirm', backupId, from: from || null, returnModal, busy: false };
  renderModal();
}

async function confirmRestore() {
  const modal = S.modal;
  if (!modal || modal.type !== 'restore-confirm' || modal.busy) return;
  modal.busy = true;
  renderModal();
  try {
    const res = await bridge.call('rice.restore', { backupId: modal.backupId });
    S.state = res.state || S.state;
    S.modal = { type: 'restore-success', result: res.result || {}, backupId: modal.backupId };
    renderSidebar();
    renderView({ preserveScroll: true });
    renderModal();
    toast(t('Sauvegarde restaurée.'), 'success');
  } catch (err) {
    S.modal = {
      type: 'error',
      kicker: t('Restauration interrompue'),
      title: t('Impossible de restaurer la sauvegarde'),
      error: err.message,
    };
    renderSidebar();
    renderView({ preserveScroll: true });
    renderModal();
  }
}

function askRemove(id, from) {
  if (!id) return;
  const rice = findRice(id);
  if (!rice && !riceState(id).downloaded && !riceState(id).applied) {
    toast(t('Ce rice est introuvable.'), 'error');
    return;
  }
  const current = S.modal;
  const returnModal = current && current.type !== 'remove-confirm' ? Object.assign({}, current, { busy: false }) : null;
  S.modal = { type: 'remove-confirm', id, from: from || null, returnModal, busy: false };
  renderModal();
}

async function confirmRemove() {
  const modal = S.modal;
  if (!modal || modal.type !== 'remove-confirm' || modal.busy) return;
  const id = modal.id;
  const rice = findRice(id);
  modal.busy = true;
  S.busy.add(`remove:${id}`);
  renderModal();
  try {
    const res = await bridge.call('rice.remove', { id });
    S.state = res.state || S.state;
    S.busy.delete(`remove:${id}`);
    S.modal = null;
    renderSidebar();
    renderBanner();
    renderView({ preserveScroll: true });
    renderModal();
    toast(tf('{title} supprimé.', { title: rice ? rice.displayTitle : id }), 'success');
  } catch (err) {
    S.busy.delete(`remove:${id}`);
    S.modal = {
      type: 'error',
      kicker: t('Suppression interrompue'),
      title: t('Impossible de supprimer le rice'),
      error: err.message,
      id,
    };
    renderSidebar();
    renderView({ preserveScroll: true });
    renderModal();
  }
}

async function openExternal(url) {
  if (!url) return;
  try {
    await bridge.call('external.open', { url });
  } catch (err) {
    toast(err.message, 'error');
  }
}

async function openFolderTarget(params) {
  try {
    await bridge.call('folder.open', params);
  } catch (err) {
    toast(err.message, 'error');
  }
}

async function submitSettings(form) {
  if (S.settingsBusy) return;
  const sourceInput = form.querySelector('[name="source"]');
  const tokenInput = form.querySelector('[name="token"]');
  const clearInput = form.querySelector('[name="clearToken"]');
  const errorEl = document.getElementById('settings-error');
  const button = document.getElementById('settings-submit');
  const source = sourceInput ? sourceInput.value.trim() : '';
  const token = tokenInput ? tokenInput.value.trim() : '';
  const clearToken = !!(clearInput && clearInput.checked);
  if (!source) {
    if (errorEl) {
      errorEl.hidden = false;
      errorEl.innerHTML = `${icon('alert')}<span>${tf('Indique un dépôt GitHub, par exemple <code>{example}</code>.', { example: t('Liamoulee/RiceHub-Data') })}</span>`;
    }
    if (sourceInput) sourceInput.focus();
    return;
  }
  S.settingsBusy = true;
  if (button) {
    button.disabled = true;
    button.innerHTML = `<span class="spinner" aria-hidden="true"></span> ${esc(t('Synchronisation…'))}`;
  }
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  try {
    const res = await bridge.call('settings.update', { source, token: token || null, clearToken });
    S.settings = Object.assign({}, S.settings, res.settings || {});
    S.state = res.state || S.state;
    if (res.catalog) setCatalog(res.catalog);
    S.settingsBusy = false;
    renderSidebar();
    renderBanner();
    renderView({ preserveScroll: true });
    if (res.changed) {
      toast(t('Source enregistrée et synchronisée depuis GitHub.'), 'success');
    } else if (!S.catalog) {
      await refreshCatalog({ force: false });
    } else {
      toast(t('Aucune modification à enregistrer.'), 'info');
    }
  } catch (err) {
    S.settingsBusy = false;
    if (button) {
      button.disabled = false;
      button.textContent = t('Enregistrer et synchroniser');
    }
    if (errorEl) {
      errorEl.hidden = false;
      errorEl.innerHTML = `${icon('alert')}<span>${esc(err.message)}</span>`;
    }
  }
}

async function submitSplashSource(form) {
  const input = form.querySelector('[name="source"]');
  const button = form.querySelector('button[type="submit"]');
  const source = input ? input.value.trim() : '';
  if (!source) { if (input) input.focus(); return; }
  if (button) { button.disabled = true; button.innerHTML = `<span class="spinner" aria-hidden="true"></span> ${esc(t('Connexion…'))}`; }
  try {
    const res = await bridge.call('settings.update', { source });
    S.settings = Object.assign({}, S.settings, res.settings || {});
    S.state = res.state || S.state;
    if (res.catalog) {
      setCatalog(res.catalog);
      showApp();
      renderAll();
      toast(t('Source GitHub mise à jour.'), 'success');
    } else {
      await refreshCatalog({ force: false });
    }
  } catch (err) {
    showSplashError(err.message);
  }
}

/* --------------------------------------------------------------------------
   Event handling
   -------------------------------------------------------------------------- */
function handleAction(action, el, event) {
  switch (action) {
    case 'nav':
      if (el.dataset.route === 'all') S.catalogFilter.wms = [];
      navigate(el.dataset.route || 'home', { wm: el.dataset.wm });
      break;
    case 'nav-wm':
      navigate('wm', { wm: el.dataset.wm });
      break;
    case 'refresh':
      refreshCatalog({ force: true, userInitiated: true });
      break;
    case 'retry':
      refreshCatalog({ force: false, userInitiated: true });
      break;
    case 'open-rice':
      openDetail(el.dataset.id);
      break;
    case 'modal-close':
      closeModal();
      break;
    case 'modal-backdrop':
      if (event.target === el) closeModal();
      break;
    case 'slide':
      slideBy(parseInt(el.dataset.dir || '1', 10) || 1);
      break;
    case 'slide-to':
      slideTo(slideFromDataset(el));
      break;
    case 'favorite':
      toggleFavorite(el.dataset.id);
      break;
    case 'download':
      downloadRice(el.dataset.id);
      break;
    case 'apply':
      startApply(el.dataset.id);
      break;
    case 'apply-confirm':
      confirmApply();
      break;
    case 'ask-restore':
      askRestore(el.dataset.backup, el.dataset.from);
      break;
    case 'restore-confirm':
      confirmRestore();
      break;
    case 'ask-remove':
      askRemove(el.dataset.id, el.dataset.from);
      break;
    case 'remove-confirm':
      confirmRemove();
      break;
    case 'open-external':
      openExternal(el.dataset.url);
      break;
    case 'open-folder':
      openFolderTarget({ target: 'download', id: el.dataset.id });
      break;
    case 'open-data':
      openFolderTarget({ target: 'data' });
      break;
    case 'open-backups':
      openFolderTarget({ target: 'backups' });
      break;
    case 'clear-search':
      S.catalogFilter.query = '';
      renderView({ preserveScroll: true });
      requestAnimationFrame(() => {
        const input = document.getElementById('catalog-search');
        if (input) input.focus();
      });
      break;
    case 'set-wm':
      setCatalogWm(el.dataset.wm || 'all');
      break;
    case 'set-theme':
      applyTheme(el.dataset.theme || 'sombre');
      renderSidebar();
      renderBanner();
      renderView({ preserveScroll: true });
      break;
    case 'set-lang':
      if (window.__ricehubI18n && window.__ricehubI18n.setLang) {
        window.__ricehubI18n.setLang(el.dataset.lang);
        try { localStorage.setItem('ricehub-lang', el.dataset.lang); } catch (err) {}
      }
      syncDocumentLanguage();
      renderSidebar();
      renderBanner();
      renderView({ preserveScroll: true });
      renderModal();
      break;
    case 'toast-close':
      removeToast(el.dataset.toast);
      break;
    default:
      break;
  }
}

function onClick(event) {
  const target = event.target && event.target.closest ? event.target.closest('[data-action]') : null;
  if (!target) return;
  const action = target.dataset.action;
  if (action === 'modal-backdrop' && event.target !== target) return;
  if (target.disabled) return;
  event.preventDefault();
  handleAction(action, target, event);
}

function onSubmit(event) {
  const form = event.target;
  if (!form || !form.matches) return;
  if (form.matches('[data-form="settings"]')) {
    event.preventDefault();
    submitSettings(form);
  } else if (form.matches('[data-form="splash-source"]')) {
    event.preventDefault();
    submitSplashSource(form);
  }
}

function onInput(event) {
  const target = event.target;
  if (target && target.id === 'catalog-search') {
    S.catalogFilter.query = target.value;
    updateCatalogGrid();
  }
}

function onChange(event) {
  const target = event.target;
  if (target && target.id === 'catalog-sort') {
    S.catalogFilter.sort = target.value;
    updateCatalogGrid();
  }
}

function trapFocus(event) {
  const modal = els.modalRoot ? els.modalRoot.querySelector('.modal') : null;
  if (!modal) return;
  const focusable = Array.from(modal.querySelectorAll('button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'))
    .filter((node) => node.offsetParent !== null || node === document.activeElement);
  if (!focusable.length) { event.preventDefault(); return; }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && (document.activeElement === first || !modal.contains(document.activeElement))) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function onKeyDown(event) {
  if (event.key === 'Escape') {
    if (S.modal) {
      event.preventDefault();
      closeModal();
    }
    return;
  }
  if (event.key === 'Tab' && S.modal) {
    trapFocus(event);
    return;
  }
  const active = document.activeElement;
  const typing = active && ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName);
  if (typing) return;
  if (!S.modal && S.route.name === 'home' && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
    event.preventDefault();
    slideBy(event.key === 'ArrowRight' ? 1 : -1);
  }
  if (!S.modal && event.key === '/') {
    event.preventDefault();
    if (S.route.name !== 'all' && S.route.name !== 'wm') navigate('all');
    requestAnimationFrame(() => {
      const input = document.getElementById('catalog-search');
      if (input) input.focus();
    });
  }
}

function onImageLoad(event) {
  const img = event.target;
  if (!img || img.tagName !== 'IMG') return;
  const wrap = img.closest('.rice-img');
  if (!wrap) return;
  wrap.classList.remove('img-error');
  wrap.classList.add('img-loaded');
}

function onImageError(event) {
  const img = event.target;
  if (!img || img.tagName !== 'IMG') return;
  const wrap = img.closest('.rice-img');
  if (!wrap) return;
  if (!img.dataset.retry && img.getAttribute('src')) {
    img.dataset.retry = '1';
    const original = img.getAttribute('src');
    const sep = original.includes('?') ? '&' : '?';
    window.setTimeout(() => {
      if (!document.contains(img)) return;
      img.src = `${original}${sep}ricehub_retry=1`;
    }, 900);
    return;
  }
  wrap.classList.remove('img-loaded');
  wrap.classList.add('img-error');
}

/* --------------------------------------------------------------------------
   Timers and startup
   -------------------------------------------------------------------------- */
function carouselTick() {
  if (!S.appVisible || S.modal || S.route.name !== 'home') return;
  if (S.busy.size > 0) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const wrap = document.getElementById('carousel-wrap');
  if (wrap && wrap.matches(':hover')) return;
  const active = document.activeElement;
  if (active && active.closest && active.closest('#carousel-wrap')) return;
  if (featuredList().length > 1) slideBy(1);
}

function autoRefreshTick() {
  if (!S.appVisible || S.refreshing || S.modal || S.busy.size > 0 || S.settingsBusy) return;
  if (Date.now() - S.lastAutoCheck < REFRESH_AGE_MS) return;
  const active = document.activeElement;
  if (active && ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName)) return;
  if (S.route.name === 'settings') return;
  if (ageMs(S.catalog && (S.catalog.checkedAt || S.catalog.fetchedAt)) > REFRESH_AGE_MS) {
    refreshCatalog({ force: false, background: true });
  }
}

function syncDocumentLanguage() {
  const lang = currentLang();
  document.documentElement.lang = lang;
  document.title = t('RiceHub — accueil');
  if (els.sidebar) els.sidebar.setAttribute('aria-label', t('Navigation principale'));
}

function init() {
  try {
    const savedTheme = localStorage.getItem('ricehub-theme');
    if (savedTheme && THEMES.includes(savedTheme)) applyTheme(savedTheme);
  } catch (err) { /* stockage indisponible */ }
  try {
    const savedLang = localStorage.getItem('ricehub-lang');
    if (savedLang && window.__ricehubI18n && window.__ricehubI18n.setLang) {
      window.__ricehubI18n.setLang(savedLang);
    } else {
      const nav = (navigator.language || 'fr-FR').toLowerCase();
      const base = nav.split(/[-_]/)[0];
      if (LANGUAGES.some((lang) => lang.code === base)) window.__ricehubI18n.setLang(base);
    }
  } catch (err) { /* i18n indisponible */ }
  els.splash = document.getElementById('splash');
  els.app = document.getElementById('app');
  els.sidebar = document.getElementById('sidebar');
  els.view = document.getElementById('view');
  els.main = document.getElementById('main');
  els.banner = document.getElementById('offline-banner');
  els.modalRoot = document.getElementById('modal-root');
  els.toastRoot = document.getElementById('toast-root');
  syncDocumentLanguage();

  document.addEventListener('click', onClick);
  document.addEventListener('submit', onSubmit);
  document.addEventListener('input', onInput);
  document.addEventListener('change', onChange);
  document.addEventListener('keydown', onKeyDown);
  document.addEventListener('load', onImageLoad, true);
  document.addEventListener('error', onImageError, true);

  S.lastAutoCheck = Date.now();
  window.setInterval(carouselTick, CAROUSEL_INTERVAL_MS);
  window.setInterval(autoRefreshTick, 60 * 1000);

  if (!bridge.available()) {
    showSplashError(t('La passerelle native RiceHub est indisponible. Lance l’application avec « ricehub » plutôt que d’ouvrir ce fichier dans un navigateur.'));
    return;
  }
  bootstrap();
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
else init();
