/* proxy-tracker - small helpers, no framework. */

function routeSearch(event) {
  event.preventDefault();
  const chain = document.getElementById('chain').value;
  const address = document.getElementById('address').value.trim();
  if (!address) return false;
  window.location.href = `/proxy/${chain}/${address}`;
  return false;
}

function toast(message, isError) {
  let el = document.getElementById('toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'toast';
    el.style.cssText = [
      'position:fixed', 'bottom:24px', 'right:24px', 'z-index:50',
      'padding:11px 16px', 'border-radius:9px', 'font-size:14px',
      'background:#141924', 'border:1px solid #232a3a', 'color:#dde3f0',
      'box-shadow:0 8px 28px rgba(0,0,0,.45)', 'transition:opacity .25s',
      'max-width:340px',
    ].join(';');
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.style.borderColor = isError ? '#f87171' : '#5eead4';
  el.style.opacity = '1';
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => { el.style.opacity = '0'; }, 3200);
}

async function rescan() {
  const path = window.location.pathname.split('/');
  const chain = path[2];
  const address = path[3];
  toast('Rescanning…');
  try {
    const res = await fetch(`/api/proxy/${chain}/${address}/scan`, { method: 'POST' });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    toast('Scan complete — reloading');
    setTimeout(() => window.location.reload(), 600);
  } catch (err) {
    toast('Scan failed: ' + err.message, true);
  }
}

async function watch(chain, address) {
  try {
    const res = await fetch(`/api/watchlist?chain=${chain}&address=${address}`, { method: 'POST' });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const data = await res.json();
    toast(data.created ? 'Added to watchlist' : 'Already on the watchlist');
  } catch (err) {
    toast('Could not watch: ' + err.message, true);
  }
}

async function unwatch(chain, address) {
  try {
    const res = await fetch(`/api/watchlist/${chain}/${address}`, { method: 'DELETE' });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    toast('Removed from watchlist');
    setTimeout(() => window.location.reload(), 500);
  } catch (err) {
    toast('Could not remove: ' + err.message, true);
  }
}
