// Umumiy skript: loader, tungi rejim, jonli statistika, eng yaqin klinika, xarita, animatsiyalar
const csrfToken = () => document.querySelector('meta[name="csrf-token"]').content;

window.addEventListener('load', () => document.getElementById('loader')?.classList.add('hide'));

// --- Tungi rejim (Dark Mode)
function setTheme(t) { document.documentElement.setAttribute('data-bs-theme', t); localStorage.setItem('theme', t); }
document.getElementById('themeBtn')?.addEventListener('click', () => {
  setTheme(document.documentElement.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark');
});
const sw = document.getElementById('darkSwitch');
if (sw) { sw.checked = localStorage.getItem('theme') === 'dark'; sw.addEventListener('change', () => setTheme(sw.checked ? 'dark' : 'light')); }

// --- Bosh sahifa statistikasi: har 30 soniyada bazadan yangilanadi
const statEls = document.querySelectorAll('[data-stat]');
if (statEls.length) {
  setInterval(async () => {
    try {
      const data = await (await fetch('/api/stats')).json();
      statEls.forEach(el => { if (data[el.dataset.stat] !== undefined) el.textContent = data[el.dataset.stat]; });
    } catch (e) { /* tarmoq xatosi — keyingi urinishda yangilanadi */ }
  }, 30000);
}

// --- Eng yaqin klinikani topish (brauzer geolokatsiyasi)
const near = document.getElementById('nearBtn');
if (near) near.addEventListener('click', () => {
  if (!navigator.geolocation) return alert('Brauzeringiz geolokatsiyani qo\'llamaydi.');
  navigator.geolocation.getCurrentPosition(pos => {
    const { latitude: la, longitude: lo } = pos.coords, rad = x => x * Math.PI / 180;
    const list = document.getElementById('clinicList');
    const items = [...list.querySelectorAll('.clinic-item')].map(el => {
      const a = parseFloat(el.dataset.lat), b = parseFloat(el.dataset.lng);
      const d = isNaN(a) ? Infinity : 6371 * 2 * Math.asin(Math.sqrt(Math.sin(rad(a - la) / 2) ** 2 + Math.cos(rad(la)) * Math.cos(rad(a)) * Math.sin(rad(b - lo) / 2) ** 2));
      el.querySelector('.dist').textContent = isFinite(d) ? `≈ ${d.toFixed(1)} km` : '';
      return [d, el];
    }).sort((x, y) => x[0] - y[0]);
    items.forEach(([, el]) => list.appendChild(el));
  }, () => alert('Joylashuvga ruxsat berilmadi.'));
});

// --- Klinikalar xaritasi (Leaflet)
if (document.getElementById('map') && window.L && window.MAP_POINTS) {
  const pts = window.MAP_POINTS, map = L.map('map').setView(pts.length ? [pts[0].lat, pts[0].lng] : [41.31, 69.28], 11);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap' }).addTo(map);
  pts.forEach(p => {
    const box = document.createElement('div');   // XSS xavfsizligi uchun textContent ishlatamiz
    const b = document.createElement('b'); b.textContent = p.name;
    const s = document.createElement('div'); s.textContent = `${p.address} · ${p.doctors} shifokor`;
    box.append(b, s); L.marker([p.lat, p.lng]).addTo(map).bindPopup(box);
  });
  if (pts.length > 1) map.fitBounds(pts.map(p => [p.lat, p.lng]), { padding: [30, 30] });
}

// --- Bloklar silliq paydo bo'lishi
const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('show'); io.unobserve(e.target); } }), { threshold: .1 });
document.querySelectorAll('.mc-card, .spec-card, .stat-card').forEach(el => { el.classList.add('reveal'); io.observe(el); });
