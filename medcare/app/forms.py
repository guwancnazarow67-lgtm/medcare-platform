"""Flask-WTF formalar (tekshiruv + CSRF)."""
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField
from wtforms.validators import DataRequired, Length, EqualTo, Regexp, ValidationError

from .core.security_utils import PHONE_PATTERN, password_error

PHONE = Regexp(PHONE_PATTERN, message="Telefon raqamini to'g'ri kiriting. Masalan: +998 90 123 45 67")


def password_policy(form, field):
    """Parol siyosati: kamida 8 belgi, harf va raqam, oddiy parollar rad etiladi."""
    err = password_error(field.data)
    if err:
        raise ValidationError(err)


class LoginForm(FlaskForm):
    login = StringField("Login", validators=[DataRequired("Loginni kiriting"), Length(max=60)])
    password = PasswordField("Parol", validators=[DataRequired("Parolni kiriting"), Length(max=128)])


class RegisterForm(FlaskForm):
    first_name = StringField("Ism", validators=[DataRequired("Ismni kiriting"), Length(max=60)])
    last_name = StringField("Familiya", validators=[DataRequired("Familiyani kiriting"), Length(max=60)])
    phone = StringField("Telefon raqami", validators=[DataRequired("Telefonni kiriting"), PHONE])
    password = PasswordField("Parol", validators=[DataRequired("Parolni kiriting"), password_policy])
    confirm = PasswordField("Parolni takrorlang", validators=[EqualTo("password", "Parollar mos emas")])


class ProfileForm(FlaskForm):
    first_name = StringField("Ism", validators=[DataRequired(), Length(max=60)])
    last_name = StringField("Familiya", validators=[DataRequired(), Length(max=60)])
    phone = StringField("Telefon", validators=[DataRequired(), PHONE])


class ChangePasswordForm(FlaskForm):
    old = PasswordField("Joriy parol", validators=[DataRequired(), Length(max=128)])
    new = PasswordField("Yangi parol", validators=[DataRequired(), password_policy])
    confirm = PasswordField("Yangi parolni takrorlang", validators=[EqualTo("new", "Parollar mos emas")])
