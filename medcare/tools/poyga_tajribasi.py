"""Tajriba (1-qism): SQLite'da poyga holati (race condition) va uni qulf bilan yechish. Ishlatish:  python tools/poyga_tajribasi.py"""
"""Tajriba: SQLite'da "tekshir-keyin-yoz" (check-then-insert) poygasi va uni qulf bilan yechish.
Faqat stdlib sqlite3 ishlatiladi (Flask-SQLAlchemy sandbox'da yo'q), lekin SQLAlchemy/pysqlite
ham xuddi shu "legacy" tranzaksiya rejimida ishlaydi: SELECT'dan oldin BEGIN yuborilmaydi,
birinchi DML (INSERT/UPDATE) BEGIN ochadi."""
import sqlite3, threading, tempfile, os, time

def setup(path):
    c = sqlite3.connect(path)
    c.executescript("""
    CREATE TABLE doctors(id INTEGER PRIMARY KEY, is_active INTEGER DEFAULT 1);
    CREATE TABLE appts(id INTEGER PRIMARY KEY, doctor_id INT, day TEXT, start_min INT, dur INT, status TEXT);
    CREATE TABLE meds(id INTEGER PRIMARY KEY, stock INT);
    INSERT INTO doctors(id) VALUES (1);
    INSERT INTO meds(id, stock) VALUES (1, 5);
    """)
    c.commit(); c.close()

def book(path, start_min, use_lock, barrier, results):
    conn = sqlite3.connect(path, timeout=20)   # legacy rejim (SQLAlchemy/pysqlite kabi)
    try:
        barrier.wait()
        if use_lock:
            # no-op UPDATE: SQLite'da yozuv qulfini oladi, PostgreSQL/MySQL'da qator qulfini
            conn.execute("UPDATE doctors SET is_active = is_active WHERE id = 1")
        # interval bo'yicha to'qnashuv tekshiruvi (30 daqiqalik qabul)
        row = conn.execute("""SELECT COUNT(*) FROM appts WHERE doctor_id=1 AND day='2026-12-01'
                              AND status!='cancelled' AND start_min < ? AND (start_min + dur) > ?""",
                           (start_min + 30, start_min)).fetchone()
        time.sleep(0.05)   # poygani kuchaytirish uchun kichik pauza
        if row[0] == 0:
            conn.execute("INSERT INTO appts(doctor_id,day,start_min,dur,status) VALUES (1,'2026-12-01',?,30,'pending')", (start_min,))
            conn.commit(); results.append(("ok", start_min))
        else:
            conn.rollback(); results.append(("band", start_min))
    except Exception as e:
        try: conn.rollback()
        except Exception: pass
        results.append(("xato:" + type(e).__name__, start_min))
    finally:
        conn.close()

def run_booking(use_lock, starts):
    d = tempfile.mkdtemp(); path = os.path.join(d, "t.db"); setup(path)
    barrier = threading.Barrier(len(starts)); results = []
    ts = [threading.Thread(target=book, args=(path, s, use_lock, barrier, results)) for s in starts]
    [t.start() for t in ts]; [t.join() for t in ts]
    n = sqlite3.connect(path).execute("SELECT COUNT(*) FROM appts").fetchone()[0]
    return n, sorted(results)

def buy(path, qty, atomic, barrier, results):
    conn = sqlite3.connect(path, timeout=20)
    try:
        barrier.wait()
        if atomic:
            cur = conn.execute("UPDATE meds SET stock = stock - ? WHERE id=1 AND stock >= ?", (qty, qty))
            if cur.rowcount == 1: conn.commit(); results.append("ok")
            else: conn.rollback(); results.append("yetmadi")
        else:   # eski usul: o'qi -> tekshir -> yoz
            stock = conn.execute("SELECT stock FROM meds WHERE id=1").fetchone()[0]
            time.sleep(0.05)
            if stock >= qty:
                conn.execute("UPDATE meds SET stock=? WHERE id=1", (stock - qty,)); conn.commit(); results.append("ok")
            else: conn.rollback(); results.append("yetmadi")
    except Exception as e:
        results.append("xato:" + type(e).__name__)
    finally:
        conn.close()

def run_stock(atomic, n_buyers=8, qty=2):
    d = tempfile.mkdtemp(); path = os.path.join(d, "t.db"); setup(path)
    barrier = threading.Barrier(n_buyers); results = []
    ts = [threading.Thread(target=buy, args=(path, qty, atomic, barrier, results)) for _ in range(n_buyers)]
    [t.start() for t in ts]; [t.join() for t in ts]
    stock = sqlite3.connect(path).execute("SELECT stock FROM meds WHERE id=1").fetchone()[0]
    return stock, results.count("ok"), results

print("=== QABUL: 6 ta oqim BIR XIL vaqtga (600 daq=10:00) yozilmoqchi ===")
for lock in (False, True):
    n, res = run_booking(lock, [600]*6)
    print(f"qulf={lock!s:5}  bazadagi qabullar={n}  natija={res}")
print("=== QABUL: ustma-ust tushuvchi vaqtlar 10:00, 10:15, 10:20, 10:25 (30 daqiqalik) ===")
for lock in (False, True):
    n, res = run_booking(lock, [600, 615, 620, 625])
    print(f"qulf={lock!s:5}  bazadagi qabullar={n}  (to'g'ri javob: 1)  natija={res}")
print("=== STOCK: 5 dona dori, 8 xaridor x 2 dona (faqat 2 ta xaridor ola oladi) ===")
for atomic in (False, True):
    stock, ok, res = run_stock(atomic)
    print(f"atomik={atomic!s:5}  qolgan stock={stock}  muvaffaqiyatli buyurtmalar={ok}  (to'g'ri: stock=1, ok=2)  {res}")
