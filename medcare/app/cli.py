"""Buyruq qatori: admin yaratish / parolni tiklash / AI suhbatlarni tozalash.

Ishlatish (loyiha papkasida):  flask --app run.py create-admin"""
import click

from .core.security_utils import password_error


def register_cli(app):
    from .extensions import db
    from .models import User

    @app.cli.command("create-admin")
    @click.option("--login", default="admin", show_default=True, help="Admin logini")
    @click.option("--first-name", default="Bosh", show_default=True)
    @click.option("--last-name", default="Admin", show_default=True)
    @click.password_option(help="Parol (kamida 8 belgi, harf va raqam)")
    def create_admin(login, first_name, last_name, password):
        """Yangi admin hisobini yaratadi."""
        login = login.strip().lower()
        err = password_error(password)
        if err:
            raise click.ClickException(err)
        if User.query.filter_by(login=login).first():
            raise click.ClickException(f"'{login}' logini band. Parolni tiklash uchun: reset-admin-password")
        u = User(login=login, first_name=first_name, last_name=last_name, phone="", role="admin")
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        click.echo(f"Admin yaratildi: {login}")

    @app.cli.command("reset-admin-password")
    @click.option("--login", default="admin", show_default=True)
    @click.password_option(help="Yangi parol (kamida 8 belgi, harf va raqam)")
    def reset_admin_password(login, password):
        """Admin parolini tiklaydi (database o'chirilmaydi, ma'lumotlar saqlanadi)."""
        err = password_error(password)
        if err:
            raise click.ClickException(err)
        u = User.query.filter_by(login=login.strip().lower(), role="admin").first()
        if not u:
            raise click.ClickException(f"'{login}' nomli admin topilmadi.")
        u.set_password(password)
        u.is_blocked = False
        db.session.commit()
        click.echo("Parol yangilandi.")

    @app.cli.command("purge-ai")
    @click.option("--days", type=int, default=None, help="Shuncha kundan eski suhbatlar o'chiriladi (standart: AI_RETENTION_DAYS)")
    def purge_ai(days):
        """Eski AI suhbatlarni o'chiradi (saqlash muddati siyosati)."""
        from .services.ai_service import purge_old_conversations
        days = days or app.config["AI_RETENTION_DAYS"]
        if not days or days < 1:
            raise click.ClickException("Kunlar soni berilmadi: --days 90 yoki .env da AI_RETENTION_DAYS=90")
        click.echo(f"{purge_old_conversations(days)} ta suhbat o'chirildi.")

    @app.cli.command("upgrade-db")
    def upgrade_db():
        """Mavjud database'ga yangi ustun/indekslarni xavfsiz qo'shadi (ilova ishga tushganda ham avtomatik bajariladi)."""
        from .db_upgrade import upgrade_schema
        upgrade_schema(db)
        click.echo("Tayyor. Batafsil: instance/logs/medcare.log")
