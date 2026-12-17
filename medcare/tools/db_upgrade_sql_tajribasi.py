"""db_upgrade.py ishlatadigan SQL'larni eski sxemali SQLite'da tekshirish (SQLAlchemy'siz, faqat sqlite3)."""
import sqlite3, re
c = sqlite3.connect(":memory:")
c.executescript("""
CREATE TABLE doctors(id INTEGER PRIMARY KEY, slot_minutes INTEGER DEFAULT 30);
CREATE TABLE appointments(id INTEGER PRIMARY KEY, user_id INT NOT NULL, doctor_id INT NOT NULL, date DATE NOT NULL, time TIME NOT NULL, status VARCHAR(12));
CREATE TABLE reviews(id INTEGER PRIMARY KEY, user_id INT NOT NULL, doctor_id INT NOT NULL, rating INT NOT NULL, text VARCHAR(600));
INSERT INTO doctors VALUES (1, 45), (2, NULL);
INSERT INTO appointments(user_id,doctor_id,date,time,status) VALUES
  (1,1,'2030-01-07','10:00:00','pending'), (2,1,'2030-01-07','10:00:00','cancelled'), (3,2,'2030-01-07','11:00:00','confirmed');
INSERT INTO reviews(user_id,doctor_id,rating,text) VALUES (1,1,5,'eski'), (1,1,4,'yangi'), (2,1,3,'boshqa'), (1,2,5,'x'), (1,2,2,'x2'), (1,2,1,'x3');
""")
# 1) ustun qo'shish
c.execute("ALTER TABLE appointments ADD COLUMN duration_minutes INTEGER")
# 2) backfill
n = c.execute("""UPDATE appointments SET duration_minutes = COALESCE((SELECT d.slot_minutes FROM doctors d WHERE d.id = appointments.doctor_id), 30) WHERE duration_minutes IS NULL""").rowcount
print("backfill:", n, c.execute("SELECT id, doctor_id, duration_minutes FROM appointments").fetchall())
# 3) takroriy sharhlar
F = "id NOT IN (SELECT MAX(id) FROM reviews GROUP BY user_id, doctor_id)"
cnt = c.execute(f"SELECT COUNT(*) FROM reviews WHERE {F}").scalar if False else c.execute(f"SELECT COUNT(*) FROM reviews WHERE {F}").fetchone()[0]
c.execute("CREATE TABLE IF NOT EXISTS reviews_dup_backup AS SELECT * FROM reviews WHERE 1 = 0")
c.execute(f"INSERT INTO reviews_dup_backup SELECT * FROM reviews WHERE {F}")
c.execute(f"DELETE FROM reviews WHERE {F}")
print("takrorlar:", cnt, "| qolgan:", c.execute("SELECT id,user_id,doctor_id,text FROM reviews ORDER BY id").fetchall())
print("zaxira  :", c.execute("SELECT id,user_id,doctor_id,text FROM reviews_dup_backup ORDER BY id").fetchall())
# idempotent: qayta ishga tushirilsa hech narsa o'zgarmasligi kerak
print("2-marta takror:", c.execute(f"SELECT COUNT(*) FROM reviews WHERE {F}").fetchone()[0])
# 4) indekslar (SQLAlchemy shu DDL'ni chiqaradi)
c.execute("CREATE UNIQUE INDEX uq_review_user_doctor ON reviews (user_id, doctor_id)")
c.execute("CREATE UNIQUE INDEX uq_appt_active_slot ON appointments (doctor_id, date, time) WHERE status <> 'cancelled'")
print("indekslar yaratildi")
# himoya ishlaydimi?
for label, sql in [
  ("bir xil faol vaqt", "INSERT INTO appointments(user_id,doctor_id,date,time,status,duration_minutes) VALUES (9,1,'2030-01-07','10:00:00','pending',30)"),
  ("bekor qilingan o'rniga yangi (ruxsat)", "INSERT INTO appointments(user_id,doctor_id,date,time,status,duration_minutes) VALUES (9,1,'2030-01-07','10:00:00','cancelled',30)"),
  ("takroriy sharh", "INSERT INTO reviews(user_id,doctor_id,rating) VALUES (1,1,5)"),
]:
    try: c.execute(sql); print(f"  {label}: ruxsat etildi")
    except sqlite3.IntegrityError as e: print(f"  {label}: RAD ETILDI ({e})")
# 5) mavjud ma'lumotda takror bo'lsa indeks yaratilmasligi (ilova yiqilmasligi uchun)
c2 = sqlite3.connect(":memory:")
c2.executescript("CREATE TABLE appointments(id INTEGER PRIMARY KEY, doctor_id INT, date DATE, time TIME, status TEXT);"
                 "INSERT INTO appointments(doctor_id,date,time,status) VALUES (1,'2030-01-07','10:00','pending'),(1,'2030-01-07','10:00','confirmed');")
try: c2.execute("CREATE UNIQUE INDEX uq_appt_active_slot ON appointments (doctor_id, date, time) WHERE status <> 'cancelled'")
except sqlite3.IntegrityError as e: print("takrorli ma'lumotda indeks yaratilmadi (kutilgan):", e)
