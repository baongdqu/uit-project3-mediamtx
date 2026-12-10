/* ===================================================================
   Phần 2 — player cho MediaMTX (hls.js), không dùng thư viện ngoài
   =================================================================== */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function toast(msg, kind = '') {
  const el = $('#toast');
  if (!el) return;
  el.textContent = msg;
  el.className = 'toast show ' + kind;
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.className = 'toast ' + kind), 2400);
}

async function jget(url) {
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) throw new Error(`${url} → ${r.status}`);
  return r.json();
}

/* --------------------------- tabs ---------------------------------- */
$$('.tab').forEach((t) => {
  t.onclick = () => {
    $$('.tab').forEach((x) => x.classList.remove('active'));
    $$('.panel').forEach((x) => x.classList.remove('active'));
    t.classList.add('active');
    $('#panel-' + t.dataset.tab)?.classList.add('active');
    if (t.dataset.tab === 'stats') loadStats();
  };
});

/* -------------------------- copy ----------------------------------- */
$$('[data-copy]').forEach((b) => {
  b.onclick = async () => {
    const el = document.getElementById(b.dataset.copy);
    const text = el.value ?? el.textContent;
    try {
      await navigator.clipboard.writeText(text);
      toast('📋 Đã copy', 'ok');
    } catch {
      el.select?.();
      document.execCommand('copy');
    }
  };
});

/* ----------------------- HLS player -------------------------------- */
class Player {
  constructor(video, overlay) {
    this.v = video; this.ov = overlay; this.hls = null; this.url = null; this.levels = [];
    this.v.addEventListener('playing', () => this.hide());
    this.v.addEventListener('canplay', () => this.hide());
  }
  show(t) { if (this.ov) { this.ov.textContent = t; this.ov.classList.remove('hidden'); } }
  hide() { this.ov?.classList.add('hidden'); }
  detach() {
    if (this.hls) { this.hls.destroy(); this.hls = null; }
    this.v.removeAttribute('src'); this.v.load(); this.url = null;
  }
  attach(url, { live = true } = {}) {
    if (this.url === url) return;
    this.detach();
    this.url = url;
    if (!window.Hls || !window.Hls.isSupported()) {
      this.v.src = url; this.v.play().catch(() => {}); return;
    }
    const hls = new window.Hls({ lowLatencyMode: live, backBufferLength: 30 });
    this.hls = hls;
    hls.on(window.Hls.Events.MANIFEST_PARSED, (_e, d) => {
      this.levels = d.levels || [];
      this.onLevels?.(this.levels);
      if (live) this.v.muted = true;
      this.v.play().catch(() => {});
    });
    hls.on(window.Hls.Events.FRAG_LOADED, () => this.hide());
    hls.on(window.Hls.Events.ERROR, (e, d) => {
      if (!d.fatal) return;
      if (d.type === window.Hls.ErrorTypes.MEDIA_ERROR) return hls.recoverMediaError();
      if (d.type === window.Hls.ErrorTypes.NETWORK_ERROR) return hls.startLoad();
      this.show('⚠️ ' + d.details);
    });
    hls.loadSource(url);
    hls.attachMedia(this.v);
  }
  setLevel(i) { if (this.hls) this.hls.currentLevel = Number(i); }
  get auto() { return this.hls ? this.hls.autoLevelEnabled : true; }
  get cur() { return this.hls ? this.hls.currentLevel : -1; }
}

const liveP = new Player($('#live'), $('#live-ov'));
const abrP = new Player($('#abr'), $('#abr-ov'));
const vodP = new Player($('#vod'), $('#vod-ov'));

abrP.onLevels = (levels) => {
  $('#q').innerHTML = '<option value="-1">🔄 Tự động</option>' +
    levels.map((l, i) => `<option value="${i}">${l.height}p · ${Math.round(l.bitrate / 1000)} kbps</option>`).join('');
};
$('#q').onchange = (e) => abrP.setLevel(e.target.value);

/* --------------------------- state --------------------------------- */
let paths = [];

async function refresh() {
  try {
    const d = await jget('/stats/v3/paths/list');
    paths = d.items || [];
    const online = paths.filter((p) => p.online);
    $('#pill-srv').textContent = '🟢 MediaMTX';
    $('#pill-srv').className = 'pill ok';
    $('#pill-live').textContent = `📡 ${online.length} luồng`;
    $('#pill-live').className = 'pill ' + (online.length ? 'ok' : '');

    if (online.length) {
      const p = online[0];
      const url = `/hls/${p.name}/index.m3u8`;
      $('#live-url').textContent = url;
      liveP.attach(url);
      liveP.show('⏳ Đang tải…');
    } else {
      liveP.detach();
      liveP.show('⏳ Chưa có luồng live — hãy publish vào /live');
    }
  } catch (e) {
    $('#pill-srv').textContent = '🔴 API lỗi';
    $('#pill-srv').className = 'pill bad';
  }
  checkAbr();
}

async function checkAbr() {
  try {
    const a = await jget('/control/abr');
    const ready = Object.values(a.renditions || {}).some(Boolean);
    $('#abr-badge').textContent = ready ? '🟢 Sẵn sàng' : '🔴 Chưa có';
    $('#abr-badge').className = 'badge ' + (ready ? 'ok' : 'warn');

    $('#abr-table').innerHTML = Object.entries(a.renditions || {}).map(([h, ok]) => `
      <tr><td><b>${h}p</b></td>
        <td>${({ 1080: '3000 kbps', 720: '1500 kbps', 360: '600 kbps' })[h] || '—'}</td>
        <td>${ok ? '<span class="badge ok">✅ có</span>' : '<span class="badge">⏳ chờ</span>'}</td>
      </tr>`).join('') || '<tr><td colspan="3" class="muted center">—</td></tr>';

    if (ready) {
      abrP.attach('/abr/master.m3u8');
      $('#abr-url').textContent = '/abr/master.m3u8';
      abrP.hide();
    } else {
      abrP.detach();
      abrP.show('⏳ Cần luồng live để tạo ABR');
    }
    const lv = abrP.levels?.[abrP.cur];
    $('#abr-info').innerHTML = `
      <div class="chip">Chế độ<b>${abrP.auto ? '🔄 Tự động' : '🔒 Thủ công'}</b></div>
      <div class="chip">Đang phát<b>${lv?.height ? lv.height + 'p' : '—'}</b></div>
      <div class="chip">Bitrate<b>${lv ? Math.round(lv.bitrate / 1000) + ' kbps' : '—'}</b></div>`;
  } catch (e) {
    $('#abr-badge').textContent = '🔴 worker lỗi';
    $('#abr-badge').className = 'badge warn';
  }
}

async function loadVod() {
  try {
    const { items } = await jget('/control/vod');
    $('#vod-list').innerHTML = items.length
      ? items.map((v) => `<div class="item"><b>📼 ${esc(v.name)}</b>
          <a href="#" data-vod="${esc(v.url)}">▶️ Xem</a></div>`).join('')
      : '<div class="empty">Chưa convert video nào.</div>';
    $$('#vod-list [data-vod]').forEach((a) => {
      a.onclick = (e) => {
        e.preventDefault();
        vodP.attach(a.dataset.vod, { live: false });
        vodP.show('⏳ Đang tải…');
        $('#vod-url').textContent = a.dataset.vod;
      };
    });
    if (items.length && !vodP.url) {
      vodP.attach(items[0].url, { live: false });
      $('#vod-url').textContent = items[0].url;
    }
  } catch { /* worker chưa lên */ }
}

async function loadSources() {
  try {
    const { items } = await jget('/control/sources');
    $('#vod-src').innerHTML = items.length
      ? items.map((i) => `<option value="${esc(i.name)}">${esc(i.name)}</option>`).join('')
      : '<option value="">— chưa có file trong /media/vod —</option>';
  } catch { /* ignore */ }
}

$('#btn-convert').onclick = async () => {
  const f = $('#vod-src').value;
  if (!f) return toast('⚠️ Chưa có file nguồn', 'err');
  $('#vod-log').textContent = '⏳ Đang convert (vài chục giây)…';
  try {
    const r = await fetch(`/control/vod/convert?file=${encodeURIComponent(f)}`, { method: 'POST' });
    const d = await r.json();
    $('#vod-log').textContent = d.ok ? '✅ ' + d.output : '❌ ' + d.error;
    if (d.ok) { setTimeout(loadVod, 20000); toast('✅ Đang convert', 'ok'); }
  } catch (e) {
    $('#vod-log').textContent = '❌ ' + e.message;
  }
};

async function loadStats() {
  try {
    const d = await jget('/stats/v3/paths/list');
    const items = d.items || [];
    $('#stats-table').innerHTML = items.length
      ? items.map((p) => {
          const t = (p.tracks || []).map((x) => x.codec).join(', ');
          return `<tr><td><b>${esc(p.name)}</b></td>
            <td>${p.online ? '<span class="badge ok">🟢 online</span>' : '<span class="badge">⚪ off</span>'}</td>
            <td>${esc(t) || '—'}</td><td>${p.readers?.length ?? 0}</td>
            <td>${p.recording ? '⏺️' : '—'}</td></tr>`;
        }).join('')
      : '<tr><td colspan="5" class="muted center">Chưa có path nào</td></tr>';
  } catch { /* ignore */ }
}

/* --------------------------- init ---------------------------------- */
$('#btn-refresh').onclick = async () => {
  await refresh(); await loadVod(); await loadSources(); await loadStats();
  toast('🔄 Đã làm mới', 'ok');
};

(async function init() {
  await refresh();
  await loadVod();
  await loadSources();
  setInterval(refresh, 4000);
  setInterval(loadVod, 20000);
})();
