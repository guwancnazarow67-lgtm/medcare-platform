# MedCare — audit hisoboti

Sana: 2026-11-30. Asos: `MedCare_shifokor_paneli_tuzatilgan.zip` (Flask, ~60 fayl, 16 jadval).

## 0. Eng muhim ogohlantirish (halol holat)

Tuzatishlar yozilgan sandbox muhitida **tarmoq o'chirilgan edi**: Flask-SQLAlchemy, Flask-Login, Flask-WTF, Flask-Limiter, SQLAlchemy va pytest
o'rnatib bo'lmadi. Shuning uchun:

* **Ilovaning o'zi (Flask + database) bu muhitda ishga tushirilmadi.**
* **119 ta pytest integratsiya testi yozildi, lekin ISHGA TUSHIRILMADI.** Ularni siz o'z kompyuteringizda ishga tushirishingiz kerak
  (`pip install -r requirements-dev.txt` → `python -m pytest`). Ba'zi testlar xato chiqarsa, bu men yashirgan narsa emas — shunchaki
  hali tekshirilmagan kod; xato matnini yuborsangiz, tuzataman.
* Haqiqatan **bajarilgan** tekshiruvlar 6-bo'limda (faqat standart kutubxona + Jinja2 + Flask bilan).

Shu sababli kodni "ishlatishga tayyor" deb **atamayman**: u ehtiyotkorlik bilan yozilgan va qisman tekshirilgan, to'liq sinovdan o'tmagan.

## 1. Loyiha arxitekturasi (o'rganilgan)

Application factory + 8 ta blueprint (`main, auth, doctors, appointments, pharmacy, ai, admin, doctor_panel`), servis qatlami
(`appointment_service`, `ai_service`, `notification_service`), SQLAlchemy (16 jadval), Flask-Login (rollar: user/doctor/admin), Flask-WTF (CSRF),
Jinja2 + Bootstrap, Leaflet, Chart.js. Arxitektura **saqlab qolindi**; faqat sof mantiq `app/core/`ga, murakkab tranzaksiyalar `app/services/`ga ajratildi.

## 2. Topilgan xatolar (jami 42) va ularning holati

Belgilar: ✅ tuzatildi · ⚠️ qisman · ❌ tuzatilmadi. "Isbot" — xatoni haqiqatan takrorlaganim.

### Critical
| # | Xato | Holat |
|---|---|---|
| C1 | Bir vaqtga bir nechta qabul yozilishi: "tekshir → yoz" poygasi, DB cheklovi yo'q. **Isbot:** 6 parallel so'rov → 6 qabul (`tools/poyga_tajribasi.py`) | ✅ shifokor qatorini qulflash + qisman UNIQUE indeks |
| C2 | Vaqt faqat bir xil *boshlanish* vaqti bo'yicha tekshirilgan, interval emas (10:00–10:30 va 10:15–10:45 ikkalasi o'tardi). **Isbot:** tajribada 4 ta ustma-ust qabul saqlandi | ✅ interval tekshiruvi (`core/intervals.py`) |
| C3 | Dorixona zaxirasi: "o'qi → kamaytir → yoz" poygasi. **Isbot:** 5 dona dori bor edi, 8 ta buyurtma (har biri 2 dona) o'tdi, zaxira 3 bo'lib qoldi (to'g'risi: 2 buyurtma, zaxira 1) | ✅ atomik `UPDATE … WHERE stock >= qty` |
| C4 | `SECRET_KEY` standart qiymati; `.env.example`dagi namunaviy kalit nusxalansa taxmin qilinadigan kalit bo'lardi (sessiya soxtalashtirish → admin kirishi) | ✅ production'da majburiy; namunaviy qiymatlar rad etiladi |
| C5 | Logout GET orqali (har qanday sayt `<img src="/logout">` bilan chiqarib yubora oladi) | ✅ faqat POST + CSRF |

### High
| # | Xato | Holat |
|---|---|---|
| H1 | Statuslar cheklanmagan: `cancelled → confirmed` bo'shagan vaqtni ikki marta band qilardi; `pending → done` | ✅ o'tish jadvali + rollar + atomik yangilash |
| H2 | Bloklangan foydalanuvchi mavjud sessiyasi bilan ishlashda davom etardi | ✅ `user_loader` bloklanganni chiqaradi |
| H3 | Login/admin login/ro'yxat/aloqa/AI/band qilish uchun rate limit yo'q | ✅ Flask-Limiter (login: akkaunt+IP bo'yicha 5/15 daq.) |
| H4 | Ochiq redirect: `next=/\evil.com` tekshiruvni chetlab o'tardi | ✅ `is_safe_redirect_path` (unit testlar) |
| H5 | AI: tarixning oxirgi 10 xabari `assistant` bilan boshlanib, API 400 → **jimgina** DEMO'ga o'tish. | ✅ `prepare_history` (unit test) |
| H6 | AI: xatolar yutilardi (log yo'q); DEMO javob haqiqiy AI kabi ko'rinardi | ✅ log, `source` ustuni, interfeysda belgilar |
| H7 | AI chat: tashqi API'ni kutayotganda (30 s gacha) DB yozuv qulfi ushlanardi → SQLite'da boshqa foydalanuvchilar band qila olmasdi | ✅ xabar oldin commit, API qulfsiz |
| H8 | Shoshilinch holat: `ʻ` (o‘zbek apostrofi) va qo'shimchalar ("ko'kragim") ushlanmasdi; kirill/rus yo'q; o'ziga zarar uchun alohida javob yo'q | ⚠️ regex + normalizatsiya + 3 til; baribir kalit so'zga asoslangan |
| H9 | Admin shifokorni tahrirlasa, shifokor o'zi kiritgan kunma-kun jadval **o'chib ketardi** | ✅ vaqt o'zgarmasa mavjud jadval saqlanadi |
| H10 | Shifokorni o'chirish bemorlarning barcha qabullarini kaskad bilan o'chirardi | ✅ qabuli bor shifokor o'chirilmaydi (Nofaol qilinadi) |
| H11 | Retseptli dori `cart/update` orqali savatga qo'shilardi (faqat checkout ushlardi) | ✅ |
| H12 | Buyurtmani bekor qilish yo'q; admin holatni istalgan tarzda o'zgartirardi, zaxira qaytmasdi | ✅ `cancel_order` (zaxira aynan bir marta qaytadi) |
| H13 | `debug=True` qattiq yozilgan; development/production ajratilmagan | ✅ `config.py` sinflari |
| H14 | Sharh: shifokor/admin/o'z-o'ziga, hech qachon qabulga kelmagan odam yoza olardi; unique cheklov yo'q | ✅ ruxsatlar + UNIQUE indeks |
| H15 | Eski README: "admin parolini unutsangiz database'ni o'chiring" (ma'lumot yo'qolishi) | ✅ `reset-admin-password` buyrug'i |
| H16 | Noto'g'ri ID bilan admin saqlash → 500 (`None.first_name`) | ✅ `get_or_404` + validatsiya |

### Medium
| # | Xato | Holat |
|---|---|---|
| M1 | Bemor bekor qilsa, bildirishnoma o'ziga ketardi, shifokorga emas | ✅ |
| M2 | Bemor bir vaqtda ikki shifokorga yozila olardi; faol qabullar soni cheksiz; cheksiz oldinga yozilish | ✅ to'qnashuv tekshiruvi, 10 ta chegara, 90 kun |
| M3 | Reklama havolasiga `javascript:` kiritish mumkin edi | ✅ saqlashda va ko'rsatishda (`safe_url`) |
| M4 | CSV eksportda formula in'ektsiyasi | ✅ (telefon raqamlari buzilmaydi) |
| M5 | `LIKE` qidiruvda `%`/`_` belgilari | ✅ |
| M6 | Xavfsizlik sarlavhalari, `Cache-Control` (tibbiy sahifalar), cookie bayroqlari | ✅ (CSP — ❌, 3-bo'lim) |
| M7 | 400 (CSRF), 405, 429 uchun xato sahifalari; JSON endpointlar HTML qaytarardi | ✅ |
| M8 | Logging sozlanmagan; audit jurnali yo'q | ✅ fayl logi + `audit_logs` jadvali va sahifa |
| M9 | Parol siyosati zaif (6 belgi) | ✅ 8+, harf+raqam, oddiy parollar rad |
| M10 | Shifokor paneli "bugungi qabullar" bekor qilinganlarni sanardi; "bugungi/kelgusi" filtrlari yo'q | ✅ |
| M11 | Admin panelda Mutaxassisliklar va Sharhlar boshqaruvi yo'q edi | ✅ yangi sahifalar |
| M12 | Dori buyurtmalarda ishlatilgan bo'lsa ham o'chirilardi (yetim `order_items`) | ✅ |
| M13 | Profilda telefon takrorlanishi tekshirilmasdi | ✅ |
| M14 | SQLite'da foreign key'lar majburiy emas edi | ✅ `PRAGMA foreign_keys=ON` |
| M15 | `datetime.utcnow()` (Python 3.12'da eskirgan) | ✅ |
| M16 | Frontend: bo'sh vaqtlar so'rovi xatosi ushlanmasdi | ✅ |
| M17 | `requirements.txt`: yuqori chegara yo'q, Limiter/Migrate/pytest yo'q | ✅ |
| M18 | Jadval o'zgarganda jadvalga mos kelmay qoladigan qabullar tekshirilmasdi | ✅ |

### Low
| # | Xato | Holat |
|---|---|---|
| L1 | `slot_minutes` noto'g'ri qiymatida cheksiz sikl xavfi | ✅ `clamp_step` |
| L2 | `work_hours` faqat birinchi jadvalni ko'rsatardi | ✅ |
| L3 | Redirect `request.referrer` ga ishonardi | ✅ `redirect_back` |

## 3. Tuzatilmagan yoki qisman qolgan masalalar

1. **Integratsiya testlari ishga tushirilmadi** (0-bo'lim). Eng katta xavf shu.
2. **Alembic migratsiya fayllari yaratilmadi.** Flask-Migrate ulangan, lekin tayyor `migrations/` papkasi yo'q (generatsiya uchun
   kutubxonalar kerak edi). O'rniga `app/db_upgrade.py` mavjud database'ni xavfsiz yangilaydi. Bu qo'lbola yechim — katta o'zgarishlar uchun Alembic'ga o'ting.
3. **MFA qo'shilmadi** (talabda ixtiyoriy edi; yangi ustun va kutubxona kerak, murakkablikni oshiradi). Tavsiya: TOTP (pyotp).
4. **Content-Security-Policy yo'q:** sahifalarda inline skript/uslublar va CDN ko'p; CSP'ni to'g'ri sozlash alohida ish.
5. **Shoshilinch holat aniqlash — kalit so'zga asoslangan:** imlo xatolari, boshqa tillar, kontekstli gaplarni (masalan, "otam ko'kragini ushlab yiqildi")
   ushlamasligi mumkin; ba'zan yolg'on signal ham beradi ("insult haqida ma'lumot bering"). Faqat oxirgi xabar tekshiriladi.
   Bu tibbiy xavfsizlik uchun yetarli kafolat emas.
6. **Shifokorga berilgan vaqtinchalik parol** birinchi kirishda majburiy almashtirilmaydi (yangi ustun kerak).
7. **Parolni tiklash (email/SMS)** — original loyihada yo'q, qo'shilmadi.
8. **Vaqt zonasi:** qabul vaqtlari server mahalliy vaqti bo'yicha. Server boshqa zonada bo'lsa, "o'tib ketgan vaqt" noto'g'ri hisoblanadi.
9. **Rate limiter xotirada** (`memory://`) — ko'p jarayonli production'da Redis kerak.
10. **Telefon raqami uchun DB darajasidagi UNIQUE** yo'q (faqat dastur tekshiradi; bo'sh telefonli shifokor/admin hisoblari tufayli).
11. **Xavfsizlik auditi emas:** bu kod-ko'rik va tuzatish; penetratsion test o'tkazilmadi.
12. Tuzatish davomida **yangi xulq qoidalari** kiritildi (siz o'zgartirishingiz mumkin): sharh faqat yakunlangan qabuldan keyin; "yakunlash" faqat qabul boshlangach;
    Chiqish POST. Ular README 8-bo'limida.

## 4. Mavjud ma'lumotlar xavfsizligi

* Database o'chirilmaydi/qayta yaratilmaydi. Yangilash faqat **qo'shadi** (ustun, indeks, yangi jadval `audit_logs`).
* Yagona o'chirish — takroriy sharhlar: avval `reviews_dup_backup` jadvaliga ko'chiriladi.
* Mavjud takroriy faol qabullar bo'lsa, UNIQUE indeks yaratilmaydi va ilova ishlashda davom etadi (log'da ogohlantirish).
* **Yangilashdan oldin `instance/medcare.db` nusxasini oling.** SQL ketma-ketligi eski sxemali SQLite'da sinab ko'rilgan (6-bo'lim), lekin
  SQLAlchemy orqali to'liq yugurish tekshirilmagan.

## 5. O'zgargan va yangi fayllar

Yangi: `app/core/*`, `app/services/{schedule,pharmacy,audit}_service.py`, `app/db_upgrade.py`, `app/cli.py`, `app/logging_config.py`, `wsgi.py`,
`requirements-dev.txt`, `pytest.ini`, `tests/*`, `tools/*`, `docs/*`, `templates/admin/{reviews,specialties,audit}.html`.
Qayta yozilgan: `config.py`, `run.py`, `app/__init__.py`, `app/extensions.py`, `app/forms.py`, `app/utils.py`, barcha `routes.py`, `doctor_panel.py`,
`appointment_service.py`, `ai_service.py`, `static/js/{ai_chat,appointments}.js`, README.
Mavjud sahifalar, dizayn, CSS va navigatsiya saqlandi; template'larda faqat kerakli tahrirlar (logout formasi, buyurtmani bekor qilish tugmasi, sharh formasi sharti,
jadval formasi, filtrlar, AI belgilari).

## 6. Test va tekshiruv natijalari (haqiqatan bajarilganlari)

Batafsil chiqish: `docs/TEKSHIRUV_NATIJALARI.txt`.

| Tekshiruv | Natija |
|---|---|
| Unit testlar (`unittest`, 43 ta: intervallar, holat qoidalari, xavfsizlik, shoshilinch holat, PII, AI tarixi) | **43/43 o'tdi** |
| Poyga tajribasi (stdlib `sqlite3`, parallel oqimlar) — eski usul | 6 oqim → **6 qabul**, ustma-ust 4 → **4**, stock: 8 ta buyurtma o'tdi, zaxira 3 (nuqson isbotlandi) |
| Poyga tajribasi — yangi usul (qulf + atomik UPDATE) | 6 oqim → **1 qabul**, ustma-ust 4 → **1**, stock=1 va 2 ta buyurtma (**to'g'ri**) |
| `db_upgrade` SQL'lari eski sxemali SQLite'da | ustun qo'shish, davomiylikni to'ldirish, takrorlarni zaxiralash, indekslar, qayta ishga tushirish xavfsizligi — **to'g'ri** |
| Jinja sintaksisi, 39 ta template | **xato yo'q** |
| `url_for` va navigatsiya havolalari (77 endpoint, 72 havola) | **mavjud bo'lmagan endpoint yo'q** |
| Paket ichidagi import nomlari (224 ta) | **xato yo'q** |
| Aniqlanmagan nomlar (symtable), `compileall` | **0**, **OK** |
| `render_template` kontekst o'zgaruvchilari asl bilan solishtirildi | yo'qolgan o'zgaruvchi yo'q |
| **pytest integratsiya testlari (119 ta)** | **ISHGA TUSHIRILMADI** (muhitda kutubxonalar yo'q) |
| Ilovani ishga tushirib qo'lda sinash | **bajarilmadi** (xuddi shu sabab) |

Cheklov: poyga tajribasi `sqlite3` bilan o'tkazildi (SQLAlchemy'siz). Ilova ishlatadigan qulflash usuli (tranzaksiyadagi birinchi yozuv sifatida
ma'nosiz `UPDATE`) shu tajribada tasdiqlandi, lekin SQLAlchemy orqali ishlashi `tests/integration/test_appointments.py::test_concurrent_booking_only_one_wins` va
`test_pharmacy.py::test_concurrent_checkout_never_oversells` testlarida sizning kompyuteringizda tekshirilishi kerak.
