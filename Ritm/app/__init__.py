import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import click
from flask import Flask, g, render_template
from flask_wtf.csrf import CSRFError, CSRFProtect

from . import db
from .billing import money
from .demo import load_demo
from .operations import Conflict


def moscow_today():
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


def create_app(config=None):
    app = Flask(__name__)
    demo = os.getenv("APP_DEMO") == "1"
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY"),
        DEMO=demo,
        DATABASE=Path(app.instance_path) / ("demo.sqlite3" if demo else "payments.sqlite3"),
        TODAY=moscow_today,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config:
        app.config.update(config)
    if not (app.config["SECRET_KEY"] or "").strip():
        raise click.ClickException(
            "Задайте SECRET_KEY в PowerShell по инструкции в README.md и повторите запуск."
        )
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(db.close_db)
    with app.app_context():
        db.init_db()

    @app.before_request
    def analysis_date():
        g.today = app.config["TODAY"]()

    CSRFProtect(app)
    from .routes import web

    app.register_blueprint(web)
    app.add_template_filter(money)

    @app.cli.command("init-db")
    def init_command():
        db.init_db()
        click.echo("База готова. Существующие записи сохранены.")

    @app.cli.command("seed-demo")
    def seed_command():
        if not app.config["DEMO"]:
            raise click.ClickException('Для учебной базы задайте $env:APP_DEMO = "1".')
        if load_demo(db.get_db(), app.config["TODAY"]()):
            click.echo("Загружено 8 учебных подписок и история за три месяца.")
        else:
            click.echo("Учебная база уже заполнена. Изменений нет.")

    @app.errorhandler(CSRFError)
    def invalid_csrf(error):
        return render_template("error.html", message="Срок действия формы истёк. Откройте её заново."), 400

    @app.errorhandler(Conflict)
    def conflict(error):
        return render_template("error.html", message=str(error)), 409

    messages = {
        400: "Проверьте данные запроса.",
        404: "Страница или запись не найдена.",
        405: "Для этого действия откройте соответствующую форму.",
        413: "Форма слишком велика. Сократите текст.",
        500: "Не удалось выполнить операцию. Попробуйте ещё раз.",
    }

    def show_error(error):
        return render_template("error.html", message=messages[error.code]), error.code

    for code in messages:
        app.register_error_handler(code, show_error)
    return app
