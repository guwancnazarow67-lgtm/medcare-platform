// Qabulga yozilish: tanlangan shifokor va sanaga qarab bo'sh vaqtlarni serverdan olish
async function loadSlots(doctorId, date, select, exclude) {
  select.innerHTML = '<option value="">Yuklanmoqda…</option>';
  if (!doctorId || !date) { select.innerHTML = '<option value="">Shifokor va sanani tanlang</option>'; return; }
  let url = `/appointments/slots?doctor_id=${encodeURIComponent(doctorId)}&date=${encodeURIComponent(date)}`;
  if (exclude) url += `&exclude=${encodeURIComponent(exclude)}`;
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const slots = await r.json();
    select.innerHTML = Array.isArray(slots) && slots.length
      ? slots.map(t => `<option value="${t}">${t}</option>`).join('')
      : '<option value="">Bo\'sh vaqt yo\'q</option>';
  } catch (e) {
    select.innerHTML = '<option value="">Vaqtlarni yuklab bo\'lmadi. Qayta urinib ko\'ring</option>';
  }
}

const bDoc = document.getElementById('bDoctor'), bDate = document.getElementById('bDate'), bTime = document.getElementById('bTime');
if (bDoc) {
  const refresh = () => loadSlots(bDoc.value, bDate.value, bTime);
  bDoc.addEventListener('change', refresh); bDate.addEventListener('change', refresh);
}
// Vaqtni o'zgartirish formalari (har bir qabul uchun)
document.querySelectorAll('.resched').forEach(f => {
  const d = f.querySelector('.r-date'), t = f.querySelector('.r-time');
  d.addEventListener('change', () => loadSlots(f.dataset.doctor, d.value, t, f.dataset.exclude));
});
