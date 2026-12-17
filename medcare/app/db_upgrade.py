"""Mavjud database'ni XAVFSIZ yangilash.

db.create_all() faqat yo'q JADVALLARNI yaratadi; mavjud jadvalga yangi ustun yoki indeks qo'shmaydi. Shuning uchun bu modul
har ishga tushishda (idempotent — qayta-qayta chaqirilsa zarar yo'q):
  1) modellarda bor, lekin database'da yo'q NULL bo'lishi mumkin ustunlarni qo'shadi (ALTER TABLE ... ADD COLUMN);
  2) eski qabullarga davomiylikni (duration_minutes) yozadi;
  3) takroriy sharhlarni (bir foydalanuvchi - bir shifokor) avval ZAXIRA jadvaliga (reviews_dup_backup) ko'chiradi,
     eng oxirgisini qoldiradi;
  3b) V3: yangi ustunlarning standart qiymatlarini (masalan, pharmacies.status='approved') eski qatorlarga yozadi;
      dori nomi kalitini (medicines.name_key) to'ldiradi; PostgreSQL'da orders.status ustunini kengaytiradi;
  4) yetishmayotgan indekslarni (shu jumladan UNIQUE) yaratadi. Agar mavjud ma'lumotlarda takrorlar bo'lsa, indeks
     yaratilmaydi, ilova esa ishlashda davom etadi va logga aniq xabar yoziladi.
Hech qanday jadval yoki ma'lumot o'chirilmaydi (takroriy sharhlar bundan mustasno — ular zaxiralanadi)."""
import logging

from sqlalchemy import inspect, text, String
from sqlalchemy.exc import SQLAlchemyError

from .core.search import drug_key

log = logging.getLogger("medcare.db_upgrade")

_REVIEW_DUP_FILTER = "id NOT IN (SELECT MAX(id) FROM reviews GROUP BY user_id, doctor_id)"


def upgrade_schema(db):
    engine = db.engine
    for step in (_add_missing_columns, _widen_varchars, _backfill_durations, _backfill_name_keys,
                 _dedupe_reviews, _create_missing_indexes):
        try:
            step(engine, db.metadata)
        except SQLAlchemyError:
            log.exception("Database yangilash bosqichi bajarilmadi: %s (ilova davom etadi)", step.__name__)


def _add_missing_columns(engine, metadata):
    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    quote = engine.dialect.identifier_preparer.quote
    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            continue                                  # yangi jadvalni create_all yaratadi
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            if col.primary_key or (not col.nullable and col.server_default is None):
                log.error("%s.%s ustunini avtomatik qo'shib bo'lmaydi (NOT NULL). Qo'lda qo'shing.", table.name, col.name)
                continue
            ddl = (f"ALTER TABLE {quote(table.name)} ADD COLUMN {quote(col.name)} "
                   f"{col.type.compile(dialect=engine.dialect)}")
            for fk in col.foreign_keys:                 # bog'lanish (FOREIGN KEY) ham qo'shiladi; qiymat NULL bo'lgani uchun xavfsiz
                ddl += f" REFERENCES {quote(fk.column.table.name)} ({quote(fk.column.name)})"
                break
            with engine.begin() as conn:
                conn.execute(text(ddl))
                default = col.default
                if default is not None and getattr(default, "is_scalar", False):
                    # eski qatorlarga standart qiymat (masalan, is_urgent=False, status='approved')
                    conn.execute(text(f"UPDATE {quote(table.name)} SET {quote(col.name)} = :v WHERE {quote(col.name)} IS NULL"),
                                 {"v": default.arg})
            log.info("Database yangilandi: %s.%s ustuni qo'shildi", table.name, col.name)


def _widen_varchars(engine, metadata):
    """PostgreSQL: modelda uzunroq bo'lgan VARCHAR ustunlarni kengaytiradi (masalan, orders.status 12 -> 20, chunki
    'courier_assigned' 16 belgi). SQLite uzunlikni tekshirmaydi, shuning uchun u yerda hech narsa qilinmaydi."""
    if engine.dialect.name != "postgresql":
        return
    insp = inspect(engine)
    quote = engine.dialect.identifier_preparer.quote
    for table in metadata.sorted_tables:
        if table.name not in insp.get_table_names():
            continue
        have = {c["name"]: c for c in insp.get_columns(table.name)}
        for col in table.columns:
            if not isinstance(col.type, String) or not col.type.length or col.name not in have:
                continue
            current = getattr(have[col.name]["type"], "length", None)
            if current and current < col.type.length:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {quote(table.name)} ALTER COLUMN {quote(col.name)} TYPE VARCHAR({col.type.length})"))
                log.info("%s.%s ustuni VARCHAR(%s) ga kengaytirildi", table.name, col.name, col.type.length)


def _backfill_name_keys(engine, _metadata):
    """Dori nomi kaliti (name_key) bo'sh bo'lgan eski dorilar uchun to'ldiriladi (turli dorixonalardagi bir xil dorini topish uchun)."""
    insp = inspect(engine)
    if "medicines" not in insp.get_table_names():
        return
    if "name_key" not in {c["name"] for c in insp.get_columns("medicines")}:
        return
    with engine.begin() as conn:
        rows = conn.execute(text("SELECT id, name FROM medicines WHERE name_key IS NULL")).all()
        for med_id, name in rows:
            conn.execute(text("UPDATE medicines SET name_key = :k WHERE id = :i"), {"k": drug_key(name), "i": med_id})
    if rows:
        log.info("%s ta dori uchun name_key to'ldirildi", len(rows))


def _backfill_durations(engine, _metadata):
    insp = inspect(engine)
    if "appointments" not in insp.get_table_names():
        return
    if "duration_minutes" not in {c["name"] for c in insp.get_columns("appointments")}:
        return
    with engine.begin() as conn:
        res = conn.execute(text(
            "UPDATE appointments SET duration_minutes = COALESCE("
            "(SELECT d.slot_minutes FROM doctors d WHERE d.id = appointments.doctor_id), 30) "
            "WHERE duration_minutes IS NULL"))
        if res.rowcount:
            log.info("%s ta eski qabulga davomiylik yozildi", res.rowcount)


def _dedupe_reviews(engine, _metadata):
    if "reviews" not in inspect(engine).get_table_names():
        return
    with engine.begin() as conn:
        n = conn.execute(text(f"SELECT COUNT(*) FROM reviews WHERE {_REVIEW_DUP_FILTER}")).scalar()
        if not n:
            return
        conn.execute(text("CREATE TABLE IF NOT EXISTS reviews_dup_backup AS SELECT * FROM reviews WHERE 1 = 0"))
        conn.execute(text(f"INSERT INTO reviews_dup_backup SELECT * FROM reviews WHERE {_REVIEW_DUP_FILTER}"))
        conn.execute(text(f"DELETE FROM reviews WHERE {_REVIEW_DUP_FILTER}"))
    log.warning("%s ta takroriy sharh reviews_dup_backup jadvaliga ko'chirildi (har bir foydalanuvchi-shifokor "
                "juftligi uchun eng oxirgi sharh qoldirildi)", n)


def _create_missing_indexes(engine, metadata):
    for table in metadata.sorted_tables:
        insp = inspect(engine)
        if table.name not in insp.get_table_names():
            continue
        have = {ix["name"] for ix in insp.get_indexes(table.name)}
        for index in table.indexes:
            if index.name in have:
                continue
            try:
                index.create(bind=engine)
                log.info("Indeks yaratildi: %s", index.name)
            except SQLAlchemyError:
                log.error("Indeks yaratilmadi: %s. Ehtimol, mavjud ma'lumotlarda takrorlar bor (masalan, bir shifokorning "
                          "bir vaqtiga bir nechta faol qabul). Ma'lumotni tekshirib, ilovani qayta ishga tushiring.",
                          index.name, exc_info=True)
