// AI chat: xabar yuborish, kutish animatsiyasi, suhbat ID'sini saqlash, javob manbasini ko'rsatish
const body = document.getElementById('chatBody'), form = document.getElementById('chatForm'), input = document.getElementById('chatText');
const token = document.querySelector('meta[name="csrf-token"]').content;
const scrollDown = () => { body.scrollTop = body.scrollHeight; };
function addMsg(text, cls, label) {
  const d = document.createElement('div'); d.className = 'msg ' + cls; d.textContent = text;   // textContent — XSS'dan himoya
  if (label) {                                    // javob manbasi: haqiqiy AI yoki DEMO ekani aniq ko'rinsin
    const s = document.createElement('small'); s.className = 'd-block mt-1 text-body-secondary'; s.textContent = label; d.appendChild(s);
  }
  body.appendChild(d); scrollDown(); return d;
}
scrollDown();
form.addEventListener('submit', async e => {
  e.preventDefault();
  const text = input.value.trim(); if (!text) return;
  addMsg(text, 'me'); input.value = ''; input.disabled = true;
  const typing = document.createElement('div'); typing.className = 'msg bot typing'; typing.innerHTML = '<span></span><span></span><span></span>';
  body.appendChild(typing); scrollDown();
  try {
    const r = await fetch('/ai/send', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token },
      body: JSON.stringify({ message: text, conversation_id: body.dataset.conv ? Number(body.dataset.conv) : null }) });
    let data = {};
    try { data = await r.json(); } catch (_) { /* JSON bo'lmagan javob (masalan, server xatosi) */ }
    typing.remove();
    if (!r.ok) { addMsg(data.error || 'Xatolik yuz berdi. Keyinroq urinib ko\'ring.', 'bot'); }
    else {
      addMsg(data.reply, 'bot', data.source_label);
      if (!body.dataset.conv) { body.dataset.conv = data.conversation_id; history.replaceState(null, '', '/ai/?c=' + data.conversation_id); }
    }
  } catch (err) { typing.remove(); addMsg('Tarmoq xatosi. Qayta urinib ko\'ring.', 'bot'); }
  input.disabled = false; input.focus();
});
