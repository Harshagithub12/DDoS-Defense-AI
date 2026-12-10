function fmtTime(iso) {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }) +
      '.' + String(d.getMilliseconds()).padStart(3, '0');
  } catch { return iso; }
}

function fmtDateTime(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    return d.toLocaleString('en-US', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  } catch { return iso; }
}

function fmtBytes(n) {
  if (n < 1024) return n.toFixed(0) + ' B';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1048576).toFixed(1) + ' MB';
}

function badge(status) {
  const cls = { safe: 'badge-safe', suspicious: 'badge-suspicious', attack: 'badge-attack',
                low: 'badge-low', medium: 'badge-medium', high: 'badge-high', critical: 'badge-critical' };
  return `<span class="badge ${cls[status] || 'badge-outline'}">${status}</span>`;
}

async function api(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(r.statusText);
  return r.json();
}

async function apiPost(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(r.statusText);
  return r.json();
}

async function apiDelete(path) {
  const r = await fetch(path, { method: 'DELETE' });
  if (!r.ok) throw new Error(r.statusText);
  return r.json();
}

function showToast(title, desc, color) {
  const wrap = document.getElementById('toast');
  if (!wrap) return;
  const t = document.createElement('div');
  t.className = 'toast';
  if (color) t.style.borderLeftColor = color;
  t.innerHTML = `<div class="toast-title">${title}</div><div class="toast-desc">${desc || ''}</div>`;
  wrap.appendChild(t);
  setTimeout(() => t.remove(), 4000);
}

function setActive() {
  const path = window.location.pathname;
  document.querySelectorAll('.nav-link').forEach(a => {
    const href = a.getAttribute('href');
    const active = href === '/' ? path === '/' : path.startsWith(href);
    a.classList.toggle('active', active);
  });
}

document.addEventListener('DOMContentLoaded', setActive);
