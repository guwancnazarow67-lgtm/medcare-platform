# MedCare — tibbiy xizmatlar veb-platformasi

Flask asosidagi platforma: shifokorga onlayn qabulga yozilish, shifokor paneli, admin paneli, dorixona (savatcha va buyurtma),
sharhlar, bildirishnomalar va AI yordamchi (Claude API yoki DEMO rejim). Sayt tili — o'zbekcha.

> **Muhim:** bu versiya xavfsizlik va barqarorlik bo'yicha chuqur tuzatilgan. Nima o'zgargani va nima hali qilinmagani
> `docs/HISOBOT.md` faylida. Loyihani ishga tushirgach **albatta testlarni ishga tushiring** (pastda 9-bo'lim).

## 1. Loyiha tuzilishi

```
medcare/
├── run.py                  # ishga tushirish (development)
├── wsgi.py                 # production kirish nuqtasi (waitress/gunicorn)
├── config.py               # development / production / testing sozlamalari
├── requirements.txt        # asosiy kutubxonalar
├── requirements-dev.txt    # + pytest (testlar uchun)
├── .env.example            # .env namunasi (.env ni ZIP/git ga qo'shmang!)
├── pytest.ini
├── app/
│   ├── __init__.py         # create_app(): barcha qismlarni yig'adi, xato sahifalari, xavfsizlik sarlavhalari
│   ├── extensions.py       # db, login, csrf, limiter, migrate
│   ├── models.py           # database modellari
│   ├── forms.py            # Flask-WTF formalar (parol siyosati bilan)
│   ├── db_upgrade.py       # mavjud database'ni xavfsiz yangilash (ma'lumot o'chirilmaydi)
│   ├── cli.py              # flask buyruqlari: create-admin, reset-admin-password, purge-ai, upgrade-db
│   ├── logging_config.py   # logging (instance/logs/medcare.log)
│   ├── seed.py             # birinchi ishga tushishda admin va DEMO ma'lumotlar
│   ├── core/               # SOF mantiq (Flask'siz, tez test qilinadi)
│   │   ├── intervals.py        # qabul slotlari va vaqt oralig'ining ustma-ust tushishi
│   │   ├── status_rules.py     # qabul/buyurtma holat o'tish qoidalari
│   │   ├── safety.py           # shoshilinch holat, shaxsiy ma'lumotni yashirish, doza cheklovi
│   │   ├── security_utils.py   # xavfsiz redirect, parol siyosati, CSV/LIKE himoyasi
│   │   └── chat.py             # AI suhbat tarixini API talablariga moslash
│   ├── services/           # biznes-mantiq (tranzaksiyalar va qulflar shu yerda)
│   │   ├── appointment_service.py   # band qilish / ko'chirish / holat
│   │   ├── schedule_service.py      # shifokor ish jadvali
│   │   ├── pharmacy_service.py      # checkout, bekor qilish, zaxira
│   │   ├── ai_service.py            # Claude API / DEMO
│   │   ├── audit_service.py, notification_service.py
│   ├── auth/ main/ doctors/ appointments/ pharmacy/ ai/ admin/   # route'lar (blueprintlar)
│   ├── doctor_panel.py     # shifokor paneli
│   ├── templates/, static/
├── tests/
│   ├── unit/               # database'siz tezkor testlar (unittest)
│   └── integration/        # Flask + database bilan testlar (pytest)
├── tools/                  # tekshiruv skriptlari (poyga tajribasi, statik tekshiruv va h.k.)
└── docs/HISOBOT.md         # xatolar ro'yxati, tuzatilganlar, tuzatilmaganlar, test natijalari
```

## 2. Talablar

* **Python 3.10 – 3.13** (Windows uchun https://www.python.org/downloads/ — o'rnatishda *"Add python.exe to PATH"* ni belgilang)
* Internet (kutubxonalarni o'rnatish uchun)

## 3. O'rnatish (Windows)

Loyiha papkasida terminal oching (PyCharm: pastdagi **Terminal**).

**CMD:**
```bat
py -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

**PowerShell:**
```powershell
py -m venv venv
venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```
> PowerShell "skriptlarni ishga tushirish taqiqlangan" desa: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` ni bajarib, qayta urinib ko'ring.

**macOS / Linux:** `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt && cp .env.example .env`

> **PyCharm:** *Settings → Project → Python Interpreter* da `venv` ni tanlang. Ishga tushirish uchun `run.py` ni oching va ▶ bosing.

## 4. `.env` sozlash

`.env` faylini oching va to'ldiring:

| O'zgaruvchi | Izoh |
|---|---|
| `APP_ENV` | `development` (standart) yoki `production` |
| `SECRET_KEY` | **Production'da majburiy** (kamida 32 belgi). Yaratish: `py -c "import secrets; print(secrets.token_hex(32))"`. Development'da bo'sh qolsa, `instance/.dev_secret_key` faylida avtomatik yaratiladi. |
| `ANTHROPIC_API_KEY` | Claude API kaliti (ixtiyoriy). Bo'sh bo'lsa AI **DEMO rejimida** ishlaydi |
| `AI_MODEL` | Standart `claude-sonnet-5-5` |
| `DATABASE_URL` | Ixtiyoriy (PostgreSQL). Bo'sh bo'lsa SQLite: `instance/medcare.db` |

Boshqa ixtiyoriy sozlamalar `.env.example` ichida izohlangan. **`.env` faylini hech kimga yubormang, ZIP/git ichiga qo'shmang.**

## 5. Database va yangilash

* Birinchi ishga tushishda jadvallar avtomatik yaratiladi va **admin hisobi** hamda DEMO ma'lumotlar (shifokorlar, dorilar) qo'shiladi.
* **Mavjud database'ingiz bo'lsa** (`instance/medcare.db`): uni o'chirmang! Ilova ishga tushganda `app/db_upgrade.py` yangi
  ustun va indekslarni **ma'lumotni o'chirmasdan** qo'shadi (idempotent). Takroriy sharhlar topilsa, ular o'chirilmaydi —
  `reviews_dup_backup` jadvaliga ko'chiriladi. Natijani `instance/logs/medcare.log` da ko'rasiz.
  Qo'lda ishga tushirish: `flask --app run.py upgrade-db`.
* **Muhim:** yangilashdan oldin `instance/medcare.db` faylidan **zaxira nusxa** oling (oddiy nusxalash kifoya).
* Agar mavjud ma'lumotlarda bir shifokorning bir vaqtiga bir nechta faol qabul bo'lsa, `uq_appt_active_slot` indeksi yaratilmaydi
  (logda aniq xabar bo'ladi). Takroriy qabullarni admin panelda bekor qiling va ilovani qayta ishga tushiring.
* **Flask-Migrate (Alembic)** ulangan — kelajakdagi yirik sxema o'zgarishlari uchun (PostgreSQL'da tavsiya etiladi):
  ```bat
  flask --app run.py db init
  flask --app run.py db migrate -m "izoh"
  flask --app run.py db upgrade
  ```
  Mavjud database bilan Alembic'ni boshlashda avval bo'sh vaqtinchalik database'da boshlang'ich migratsiya yarating, so'ng haqiqiy
  database'da `flask db stamp head` bajaring. (Bu loyihada hozircha tayyor migratsiya fayllari yo'q — `docs/HISOBOT.md` ga qarang.)

## 6. Ishga tushirish

```bat
python run.py
```
Brauzerda: http://127.0.0.1:5000

## 7. Admin va shifokor hisoblari

* **Admin:** birinchi ishga tushishda terminalda `ADMIN LOGIN` va `ADMIN PAROL` **bir marta** chiqariladi. Admin paneli: http://127.0.0.1:5000/admin/login
* Parol yo'qolsa — **database'ni o'chirish shart emas**:
  ```bat
  flask --app run.py reset-admin-password
  ```
* Yangi admin yaratish: `flask --app run.py create-admin`
* **Shifokor hisobi:** Admin panel → *Shifokorlar* → yangi shifokor qo'shing — shifokor uchun kabinet (login/parol) avtomatik yaratiladi
  va admin'ga **bir marta** ko'rsatiladi (bazada faqat hash saqlanadi). Mavjud shifokorga kabinet yo'q bo'lsa, ro'yxatdagi tugma orqali yaratiladi.
  Shifokor `/login` orqali kiradi va **Shifokor paneli**ga o'tadi.

**Qabulga yozilish faqat bemor (oddiy foydalanuvchi) hisobi bilan mumkin** — admin yoki shifokor hisobi bilan emas. Bemor hisobi uchun saytda *Ro'yxatdan o'tish* (`/register`) dan foydalaning.

Parol talabi (foydalanuvchilar uchun): kamida 8 belgi, harf va raqam bo'lsin.

## 8. Muhim biznes qoidalari (nima o'zgargani)

* **Chiqish** endi faqat tugma orqali (POST). Eski `/logout` havolasi ishlamaydi.
* **Qabul:** bir shifokorning bir vaqt oralig'iga bitta faol qabul (boshlanish **va tugash** vaqti hisobga olinadi). Bekor qilingan qabul vaqti bo'shaydi.
  Statuslar: `pending → confirmed → done`, `pending/confirmed → cancelled`. Yakuniy holatdan (`done`, `cancelled`) qaytib bo'lmaydi.
  "Yakunlash" faqat qabul vaqti boshlangach mumkin. Bemor faqat o'z qabulini bekor qila/ko'chira oladi.
* **Shifokor jadvali:** bir kunga bir nechta oraliq qo'shish mumkin (ustma-ust tushmasligi kerak). Faol qabuli bor oraliqni o'chirib bo'lmaydi.
  Qabul davomiyligini shifokor o'zi tanlaydi (mavjud qabullar eski davomiyligini saqlaydi).
* **Sharh:** faqat bemor, va (standart) shu shifokor qabulini **yakunlagan** bo'lsa; bitta bemor — bitta shifokor — bitta sharh.
  Talabni o'chirish: `.env` da `REVIEW_REQUIRES_COMPLETED_VISIT=false`.
* **Dorixona:** zaxira atomik kamayadi (parallel buyurtmalarda manfiy bo'lmaydi). Buyurtmani bekor qilsangiz zaxira bir marta qaytadi.
  Bemor faqat "Yangi" buyurtmani bekor qila oladi.
* **Shifokorni o'chirish:** qabullari bor shifokorni o'chirib bo'lmaydi (tarix saqlanadi) — uni *Nofaol* qiling.
* **Himoya:** login (5 ta xato urinish / 15 daqiqa), ro'yxatdan o'tish, aloqa, AI va band qilish uchun rate limit; CSRF; xavfsiz redirect;
  bloklangan foydalanuvchi darhol tizimdan chiqariladi; admin amallari **Audit jurnali**da (admin panel → *Audit jurnali*).

## 9. Testlar

```bat
pip install -r requirements-dev.txt
python -m pytest
```
Testlar **alohida vaqtinchalik database**da ishlaydi — haqiqiy `instance/medcare.db` ga tegmaydi.
Faqat tezkor (Flask/database'siz) testlar: `python -m unittest discover -s tests/unit -t .`

PyCharm: *Settings → Tools → Python Integrated Tools → Default test runner → pytest*, so'ng `tests` papkasini o'ng tugma → *Run pytest*.

Parallel yozilish xatosini (poyga holati) o'zingiz ko'rish: `python tools/poyga_tajribasi.py`

## 10. AI yordamchi

* `ANTHROPIC_API_KEY` bor → javoblar Claude'dan (interfeysda **Claude AI** belgisi). Yo'q → **DEMO rejim** (tayyor andozalar; interfeysda sariq **DEMO rejim** belgisi va har bir javob ostida "DEMO javob — haqiqiy AI emas" yozuvi).
* API ishlamasa sayt to'xtamaydi: DEMO javob beriladi va u "AI xizmati vaqtincha ishlamadi" deb belgilanadi. Xatolar `instance/logs/medcare.log` ga yoziladi (kalit va foydalanuvchi matni yozilmaydi).
* **Shoshilinch belgilar** (ko'krak og'rig'i, nafas qisilishi, hushdan ketish va h.k., shuningdek o'ziga zarar yetkazish) AI'ga murojaatsiz, darhol 103 haqida ogohlantirish bilan javob beradi.
  Bu kalit so'z/ibora asosidagi tekshiruv — **barcha xavfli holatlarni ushlay olmaydi**, shuning uchun u shifokor o'rnini bosmaydi.
* API'ga yuboriladigan matndan telefon, email, karta/hujjat raqamlari yashiriladi.
* Foydalanuvchi o'z suhbatlarini o'chira oladi (shu jumladan hammasini). Avtomatik tozalash: `.env` da `AI_RETENTION_DAYS=90` yoki `flask --app run.py purge-ai --days 90`.

## 11. Xatolarni tuzatish

| Muammo | Yechim |
|---|---|
| `RuntimeError: Production rejimida SECRET_KEY majburiy` | `.env` da `SECRET_KEY` ni to'ldiring (4-bo'lim) |
| `ModuleNotFoundError: flask_limiter` va shunga o'xshash | `pip install -r requirements.txt` (venv faol ekanini tekshiring) |
| Brauzerda "Xavfsizlik tokeni eskirgan" | Sahifani yangilang (F5) va qayta urinib ko'ring |
| "So'rovlar juda ko'p" (429) | Biroz kuting (login uchun 15 daqiqagacha). Testda: rate limit o'chirilgan |
| `database is locked` | Boshqa dastur (masalan, DB Browser) `medcare.db` ni ochib turgan bo'lishi mumkin — yoping |
| Admin parolini unutdim | `flask --app run.py reset-admin-password` |
| Port 5000 band | `set PORT=5001` (CMD) / `$env:PORT="5001"` (PowerShell), so'ng `python run.py` |
| Flask-Limiter "in-memory storage" ogohlantirishi | Development'da normal. Production'da Redis tavsiya etiladi (`RATELIMIT_STORAGE_URI`) |
| Qabul vaqtlari ko'rinmayapti | Shifokorning ish jadvali kiritilganini (Shifokor paneli → Ish jadvali) va sana kelajakda ekanini tekshiring |

## 12. Production uchun OGOHLANTIRISH

`python run.py` — faqat **development** uchun. Haqiqiy serverga qo'yishdan oldin:

1. `APP_ENV=production` va kuchli `SECRET_KEY` bering (aks holda ilova ishga tushmaydi — bu ataylab).
2. **HTTPS** ishlating (cookie'lar production'da faqat HTTPS orqali ketadi). nginx/proxy orqasida `TRUST_PROXY=true`.
3. WSGI server: Windows — `pip install waitress` va `waitress-serve --listen=0.0.0.0:8000 wsgi:app`; Linux — gunicorn.
4. SQLite o'rniga **PostgreSQL** (`DATABASE_URL`) tavsiya etiladi; **muntazam zaxira** oling.
5. Rate limit uchun **Redis** (`RATELIMIT_STORAGE_URI=redis://...`) — aks holda har bir jarayon alohida hisoblaydi.
6. Admin parolini o'zgartiring, DEMO ma'lumotlarni (DEMO shifokor/dorilar) o'chiring yoki almashtiring.
7. Bu platforma **tibbiy maslahat bermaydi**; AI yordamchi shifokor o'rnini bosmaydi. Tibbiy ma'lumotlar maxfiyligi bo'yicha
   mahalliy qonunchilikka (shaxsiy ma'lumotlar) mosligini alohida tekshiring.
8. Bu loyiha professional xavfsizlik auditidan (penetration test) o'tmagan.
