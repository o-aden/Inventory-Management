"""Flask application setup."""

import os
import secrets
from datetime import date
from pathlib import Path

from flask import Flask

from . import db, demo
from .routes import main


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    instance = Path(app.instance_path)
    app.config.from_mapping(
        DATABASE=Path(os.environ.get("INVENTORY_DB") or instance / "inventory.sqlite").resolve(),
        DEMO_DATABASE=instance / "demo.sqlite",
        SECRET_KEY=secrets.token_hex(32),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Lax",
        TODAY=date.today,
    )
    if test_config is not None:
        app.config.update(test_config)

    db.init_app(app)
    app.cli.add_command(demo.seed_demo_command)
    app.register_blueprint(main)
    return app
