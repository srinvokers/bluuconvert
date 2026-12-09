/* BluuConvert static fallback — no build step.
   Talks to the FastAPI backend at same-origin /api/v1/... when served by
   FastAPI at /, and falls back to http://localhost:8000 when opened separately.
   Every button calls a real backend endpoint; unsupported pairs surface the
   backend's own error (including 501) verbatim instead of faking success. */
(function () {
  'use strict';
  var API_BASE = (window.location.origin && window.location.pathname.indexOf('/api/') === 0)
    ? window.location.origin
    : (window.location.port === '8000' ? window.location.origin : 'http://localhost:8000');
  // Same-origin when served by FastAPI: relative /api works and avoids CORS.
  // Detect by trying same-origin first at runtime (health check below); the
  // fetch wrapper below uses API_BASE, which is localhost:8000 unless the
  // page itself was served from :8000.
  var sameOrigin = window.location.port === '8000';
  function base() { return sameOrigin ? '' : API_BASE; }

  // Hardcoded fallback pairs matching the backend registry
  // (packages/conversion-types/registry.py), used when /formats is
  // unreachable. Only pairs the backend actually supports.
  var FALLBACK = {
    jpg: ['png', 'webp', 'pdf', 'txt'], jpeg: ['png', 'webp', 'pdf', 'txt'],
    png: ['jpg', 'webp', 'pdf', 'txt'], webp: ['png', 'jpg', 'pdf'],
    gif: ['png'], bmp: ['png'],
    pdf: ['txt', 'png', 'jpg', 'docx', 'xlsx', 'pptx', 'csv', 'txt-ocr'],
    csv: ['xlsx'], xlsx: ['csv', 'pdf'],
    docx: ['txt', 'pdf'], pptx: ['pdf']
  };
  var POPULAR = [['jpg','png'],['png','jpg'],['jpg','webp'],['webp','png'],['jpg','pdf'],['pdf','txt'],['csv','xlsx'],['xlsx','csv']];

  var DICT = {
    en: { navConvert:'Convert', navDashboard:'History', navFeatures:'Features', navPrivacy:'Privacy',
      heroTitle:'Convert files fast, free, and private', heroSub:'Images, documents and spreadsheets — converted in your browser, processed by the BluuConvert API. No sign-up, no watermarks.',
      dropTitle:'Drag & drop your file here', dropSub:'or click to browse — JPG, PNG, WEBP, PDF, CSV, XLSX, TXT · max 25 MB per file', browse:'Browse files',
      searchPlaceholder:'Search conversions, e.g. JPG to PNG…', popular:'Popular conversions', categories:'Format categories',
      catImages:'Images', catDocuments:'Documents', catSpreadsheets:'Spreadsheets',
      sourceFormat:'Source format', targetFormat:'Output format', chooseTarget:'Choose output format',
      quality:'Quality', width:'Width (px)', height:'Height (px)', convert:'Convert', converting:'Converting…',
      retry:'Retry', download:'Download result', status:'Status', done:'Done', failed:'Failed', processing:'Processing',
      history:'Recent conversions', historyEmpty:'No conversions yet — your recent jobs will appear here.',
      featuresTitle:'Why BluuConvert', f1t:'Fast', f1d:'Direct conversion via a focused API — no queues, no accounts.',
      f2t:'Private', f2d:'Files are used only for the conversion you request. Nothing is kept longer than needed.',
      f3t:'Free & open', f3d:'Open-source converter. No watermarks, no file-size paywall in this build.',
      privacyTitle:'Privacy', privacyBody:'Uploads are sent to the conversion API only to perform the conversion you asked for. Recent jobs are also listed from the server (job metadata only; files expire after 1 hour). Your own browser history is stored only in your browser (localStorage) — clear it any time.',
      footer:'BluuConvert — open-source file conversion.', noFile:'Choose a file first', noTarget:'Choose an output format first',
      fileTooLarge:'File is too large — the limit is 25 MB per file',
      apiOffline:'API is offline — showing supported formats from the built-in list. Conversions will fail until the API is back.',
      clearHistory:'Clear history', refreshHistory:'Refresh', createdAt:'Created', theme:'Toggle theme', language:'Language', removeFile:'Remove file' },
    id: { navConvert:'Konversi', navDashboard:'Riwayat', navFeatures:'Fitur', navPrivacy:'Privasi',
      heroTitle:'Konversi file cepat, gratis, dan privat', heroSub:'Gambar, dokumen, dan spreadsheet — dikonversi lewat API BluuConvert. Tanpa daftar, tanpa watermark.',
      dropTitle:'Seret & letakkan file Anda di sini', dropSub:'atau klik untuk memilih — JPG, PNG, WEBP, PDF, CSV, XLSX, TXT · maks 25 MB per file', browse:'Pilih file',
      searchPlaceholder:'Cari konversi, mis. JPG ke PNG…', popular:'Konversi populer', categories:'Kategori format',
      catImages:'Gambar', catDocuments:'Dokumen', catSpreadsheets:'Spreadsheet',
      sourceFormat:'Format sumber', targetFormat:'Format output', chooseTarget:'Pilih format output',
      quality:'Kualitas', width:'Lebar (px)', height:'Tinggi (px)', convert:'Konversi', converting:'Mengonversi…',
      retry:'Coba lagi', download:'Unduh hasil', status:'Status', done:'Selesai', failed:'Gagal', processing:'Memproses',
      history:'Konversi terakhir', historyEmpty:'Belum ada konversi — pekerjaan terakhir Anda akan muncul di sini.',
      featuresTitle:'Mengapa BluuConvert', f1t:'Cepat', f1d:'Konversi langsung lewat API yang fokus — tanpa antre, tanpa akun.',
      f2t:'Privat', f2d:'File hanya dipakai untuk konversi yang Anda minta. Tidak disimpan lebih lama dari yang diperlukan.',
      f3t:'Gratis & terbuka', f3d:'Konverter open-source. Tanpa watermark, tanpa batas ukuran berbayar di build ini.',
      privacyTitle:'Privasi', privacyBody:'Unggahan hanya dikirim ke API konversi untuk melakukan konversi yang Anda minta. Pekerjaan terakhir juga ditampilkan dari server (hanya metadata pekerjaan; file kedaluwarsa setelah 1 jam). Riwayat di browser Anda sendiri hanya tersimpan di browser Anda (localStorage) — hapus kapan saja.',
      footer:'BluuConvert — konversi file open-source.', noFile:'Pilih file terlebih dahulu', noTarget:'Pilih format output terlebih dahulu',
      fileTooLarge:'File terlalu besar — batasnya 25 MB per file',
      apiOffline:'API sedang offline — menampilkan format dari daftar bawaan. Konversi akan gagal sampai API kembali.',
      clearHistory:'Hapus riwayat', refreshHistory:'Muat ulang', createdAt:'Dibuat', theme:'Ganti tema', language:'Bahasa', removeFile:'Hapus file' }
  };

  var lang = 'id', theme = 'light', file = null, target = '', busy = false;
  // Server upload limit (MAX_FILE_MB, default 25 MB): files over this
  // are rejected client-side, before any upload, with a clear message.
  var MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
  var backendPairs = {}; // source -> targets, from GET /api/v1/formats
  var history = [];
  var serverJobs = null; // null = API list not loaded / failed -> use localStorage history
  try {
    var l = localStorage.getItem('oc-lang'); if (l === 'id' || l === 'en') lang = l;
    var th = localStorage.getItem('oc-theme'); if (th === 'dark' || th === 'light') theme = th;
    else if (window.matchMedia('(prefers-color-scheme: dark)').matches) theme = 'dark';
    history = JSON.parse(localStorage.getItem('oc-history') || '[]');
  } catch (e) { /* storage unavailable */ }

  function $(id) { return document.getElementById(id); }
  function t(key) { return DICT[lang][key] || DICT.en[key] || key; }
  function extOf(name) { var p = name.split('.'); return p.length > 1 ? p.pop().toLowerCase() : ''; }
  function fmtBytes(n) { if (n < 1024) return n + ' B'; if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB'; return (n / 1048576).toFixed(1) + ' MB'; }
  function saveHistory() { try { localStorage.setItem('oc-history', JSON.stringify(history.slice(0, 20))); } catch (e) {} }
  function jobDownloadUrl(job) {
    if (job.download_url) return job.download_url.indexOf('http') === 0 ? job.download_url : base() + job.download_url;
    return base() + '/api/v1/files/' + encodeURIComponent(job.id) + '/download';
  }
  async function apiReq(path, init) {
    var res = await fetch(base() + path, init);
    var text = await res.text(), data = text;
    try { data = text ? JSON.parse(text) : null; } catch (e) {}
    if (!res.ok) throw new Error((data && (data.detail || data.message)) || (typeof data === 'string' ? data : '') || ('HTTP ' + res.status));
    return data;
  }
  function showError(msg) { var el = $('error'); el.textContent = msg; el.hidden = !msg; }
  function setProgress(p) {
    $('progress-wrap').hidden = p == null;
    if (p == null) return;
    $('progress-bar').style.width = p + '%';
    document.querySelector('.progress').setAttribute('aria-valuenow', String(p));
    $('progress-text').textContent = t('processing') + ' ' + p + '%';
  }

  function applyLang() {
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-i18n]').forEach(function (el) { el.textContent = t(el.getAttribute('data-i18n')); });
    document.querySelectorAll('[data-i18n-ph]').forEach(function (el) { el.placeholder = t(el.getAttribute('data-i18n-ph')); });
    $('lang-select').value = lang;
    renderPopular(); renderHistory(); updateTargetOptions();
    $('convert-btn').textContent = busy ? t('converting') : t('convert');
  }
  function applyTheme() {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    $('theme-toggle').textContent = theme === 'dark' ? '☀️' : '🌙';
    $('theme-toggle').setAttribute('aria-pressed', String(theme === 'dark'));
    try { localStorage.setItem('oc-theme', theme); } catch (e) {}
  }

  function renderPopular() {
    var q = ($('conv-search').value || '').toLowerCase();
    var list = $('popular-list'); list.innerHTML = '';
    POPULAR.filter(function (p) { return !q || (p[0] + ' ' + p[1] + ' to ke').indexOf(q) !== -1 || (p[0] + ' to ' + p[1]).indexOf(q) !== -1; })
      .forEach(function (p) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'chip'; b.textContent = p[0].toUpperCase() + ' → ' + p[1].toUpperCase();
        b.addEventListener('click', function () {
          target = p[1]; updateTargetOptions();
          document.getElementById('convert').scrollIntoView({ behavior: 'smooth' });
        });
        list.appendChild(b);
      });
    if (!list.children.length) list.textContent = '—';
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fmtCreated(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    try { return d.toLocaleString(lang === 'id' ? 'id-ID' : 'en-GB'); } catch (e) { return d.toLocaleString(); }
  }
  // API job_view uses original_filename/error_message/created_at; local
  // history entries use filename/error. Accept both shapes.
  function jobName(job) { return job.original_filename || job.filename || job.id; }
  function jobError(job) { return job.error_message || job.error || ''; }

  function jobCard(job) {
    var done = job.status === 'completed' || job.status === 'done' || job.status === 'success';
    var failed = job.status === 'failed' || job.status === 'error';
    var div = document.createElement('article'); div.className = 'job-card';
    var status = done ? t('done') : failed ? t('failed') : t('processing');
    var err = jobError(job);
    var created = fmtCreated(job.created_at);
    div.innerHTML = '<div class="job-head"><strong>' + (job.source_format || '?').toUpperCase() + ' → ' + (job.target_format || '?').toUpperCase() +
      '</strong><span class="badge ' + (done ? 'ok' : failed ? 'bad' : 'wait') + '">' + status + '</span></div>' +
      '<p class="muted">' + escapeHtml(jobName(job)) + '</p>' +
      (created ? '<p class="muted">' + t('createdAt') + ': ' + escapeHtml(created) + '</p>' : '') +
      (err ? '<p class="error-text" role="alert"></p>' : '') +
      (done ? '<a class="btn btn-primary" href="' + jobDownloadUrl(job) + '" download>' + t('download') + '</a>' : '');
    if (err) div.querySelector('.error-text').textContent = err;
    if (failed && job.id && String(job.id).indexOf('local-') !== 0) {
      var retry = document.createElement('button');
      retry.type = 'button'; retry.className = 'btn'; retry.textContent = t('retry');
      retry.addEventListener('click', function () { retryJob(job.id, retry); });
      div.appendChild(retry);
    }
    return div;
  }

  function renderHistory() {
    var list = $('history-list'); list.innerHTML = '';
    // Prefer the server job list when it loaded; fall back to the
    // localStorage history when the API list request failed.
    var items = serverJobs !== null ? serverJobs : history;
    $('history-empty').hidden = items.length > 0;
    $('clear-history').style.display = history.length ? '' : 'none';
    items.forEach(function (j) { list.appendChild(jobCard(j)); });
  }

  // Fetch the server job list (newest first); on failure keep the
  // localStorage history as fallback instead of breaking the UI.
  async function fetchServerHistory() {
    try {
      var data = await apiReq('/api/v1/conversions?limit=20');
      serverJobs = Array.isArray(data.jobs) ? data.jobs : [];
    } catch (e) {
      serverJobs = null;
    }
    renderHistory();
  }

  async function retryJob(jobId, btn) {
    if (btn) btn.disabled = true;
    try {
      await apiReq('/api/v1/conversions/' + encodeURIComponent(jobId) + '/retry', { method: 'POST' });
    } catch (e) {
      // Retry re-runs the conversion and may fail again (e.g. unsupported
      // pair); the refreshed list below shows the real outcome.
    }
    await fetchServerHistory();
  }

  function updateTargetOptions() {
    var sel = $('target-format');
    var src = file ? extOf(file.name) : '';
    // Prefer the backend's own pair list for this source; fall back
    // to the hardcoded pairs (same shape, from the registry) when
    // /formats is unreachable.
    var opts = src ? ((backendPairs[src] && backendPairs[src].length ? backendPairs[src] : FALLBACK[src]) || []) : [];
    sel.innerHTML = '';
    var def = document.createElement('option'); def.value = ''; def.textContent = t('chooseTarget'); sel.appendChild(def);
    opts.forEach(function (f) { var o = document.createElement('option'); o.value = f; o.textContent = f.toUpperCase(); sel.appendChild(o); });
    if (target && opts.indexOf(target) !== -1) sel.value = target;
    else if (target && !opts.length) { var o2 = document.createElement('option'); o2.value = target; o2.textContent = target.toUpperCase(); sel.appendChild(o2); sel.value = target; }
    else target = sel.value;
    $('convert-btn').disabled = busy || !file || !target;
    var isImg = file && /^(jpg|jpeg|png|webp|gif|bmp|tiff)$/.test(src);
    $('image-settings').hidden = !isImg;
  }

  function setFile(f) {
    // Client-side size gate, same as the Next.js app: reject files
    // over the 25 MB server limit before any upload.
    if (f && f.size > MAX_UPLOAD_BYTES) {
      file = null; target = ''; showError(t('fileTooLarge')); $('result').hidden = true; setProgress(null);
      $('workspace').hidden = true; updateTargetOptions(); return;
    }
    file = f; target = ''; showError(''); $('result').hidden = true; setProgress(null);
    $('workspace').hidden = !f;
    if (!f) { updateTargetOptions(); return; }
    $('file-name').textContent = f.name;
    $('file-meta').textContent = fmtBytes(f.size) + ' · ' + (f.type || extOf(f.name).toUpperCase());
    $('source-format').value = extOf(f.name).toUpperCase();
    updateTargetOptions();
  }

  async function doConvert() {
    if (!file) { showError(t('noFile')); return; }
    if (!target) { showError(t('noTarget')); return; }
    busy = true; showError(''); $('result').hidden = true; setProgress(10);
    $('convert-btn').disabled = true; $('convert-btn').textContent = t('converting');
    try {
      var fd = new FormData();
      fd.append('file', file); fd.append('target_format', target);
      var q = $('quality').value; if (q) fd.append('quality', q);
      var w = $('width').value; if (w) fd.append('width', w);
      var h = $('height').value; if (h) fd.append('height', h);
      var job = await apiReq('/api/v1/conversions', { method: 'POST', body: fd });
      setProgress(70);
      for (var i = 0; i < 15; i++) {
        if (['completed', 'done', 'success', 'failed', 'error'].indexOf(job.status) !== -1) break;
        await new Promise(function (r) { setTimeout(r, 2000); });
        try { job = await apiReq('/api/v1/conversions/' + encodeURIComponent(job.id)); } catch (e) { break; }
        setProgress(Math.min(95, 70 + i * 2));
      }
      setProgress(100);
      job = Object.assign({}, job, { filename: file.name, source_format: extOf(file.name), target_format: target });
      history = [job].concat(history.filter(function (x) { return x.id !== job.id; })).slice(0, 20);
      saveHistory(); renderHistory(); fetchServerHistory();
      var res = $('result'); res.innerHTML = ''; res.appendChild(jobCard(job));
      var retry = document.createElement('button'); retry.type = 'button'; retry.className = 'btn'; retry.textContent = t('retry');
      retry.addEventListener('click', doConvert); res.appendChild(retry);
      res.hidden = false;
    } catch (e) {
      var msg = e && e.message ? e.message : String(e);
      showError(msg);
      var failed = { id: 'local-' + Date.now(), status: 'failed', error: msg, filename: file.name, source_format: extOf(file.name), target_format: target };
      history = [failed].concat(history).slice(0, 20); saveHistory(); renderHistory(); fetchServerHistory();
      var res2 = $('result'); res2.innerHTML = ''; res2.appendChild(jobCard(failed));
      var retry2 = document.createElement('button'); retry2.type = 'button'; retry2.className = 'btn'; retry2.textContent = t('retry');
      retry2.addEventListener('click', doConvert); res2.appendChild(retry2); res2.hidden = false;
    } finally {
      busy = false; setProgress(null);
      $('convert-btn').disabled = !file || !target; $('convert-btn').textContent = t('convert');
    }
  }

  // Wire up
  var dz = $('dropzone'), fi = $('file-input');
  dz.addEventListener('click', function () { fi.click(); });
  dz.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fi.click(); } });
  dz.addEventListener('dragover', function (e) { e.preventDefault(); dz.classList.add('drag'); });
  dz.addEventListener('dragleave', function () { dz.classList.remove('drag'); });
  dz.addEventListener('drop', function (e) { e.preventDefault(); dz.classList.remove('drag'); if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]); });
  fi.addEventListener('change', function () { if (fi.files[0]) setFile(fi.files[0]); fi.value = ''; });
  $('remove-file').addEventListener('click', function () { setFile(null); });
  $('target-format').addEventListener('change', function (e) { target = e.target.value; $('convert-btn').disabled = busy || !target; });
  $('convert-btn').addEventListener('click', doConvert);
  $('quality').addEventListener('input', function (e) { $('quality-val').textContent = e.target.value; });
  $('conv-search').addEventListener('input', renderPopular);
  $('clear-history').addEventListener('click', function () { history = []; saveHistory(); renderHistory(); });
  $('refresh-history').addEventListener('click', fetchServerHistory);
  $('theme-toggle').addEventListener('click', function () { theme = theme === 'dark' ? 'light' : 'dark'; applyTheme(); });
  $('lang-select').addEventListener('change', function (e) { lang = e.target.value; try { localStorage.setItem('oc-lang', lang); } catch (err) {} applyLang(); });

  // Backend probe: same-origin first if served from :8000, else localhost:8000.
  apiReq('/api/v1/health').then(function () {
    $('api-status').hidden = true;
    return apiReq('/api/v1/formats');
  }).then(function (r) {
    // /formats returns {formats: [{source, target, engine, status}]}.
    // Build a source -> targets map (supported pairs only); on a
    // bad/empty response the FALLBACK pairs are used instead.
    if (r && Array.isArray(r.formats)) {
      var pairs = {};
      r.formats.forEach(function (f) {
        if (f && typeof f.source === 'string' && typeof f.target === 'string' && f.status === 'supported') {
          (pairs[f.source] = pairs[f.source] || []).push(f.target);
        }
      });
      if (Object.keys(pairs).length) backendPairs = pairs;
      updateTargetOptions();
    }
    fetchServerHistory();
  }).catch(function () {
    var el = $('api-status'); el.textContent = t('apiOffline'); el.hidden = false;
  });

  applyTheme(); applyLang();
})();
