"""Flask MVP: user_id validation, Loginom, GigaChat, HTML and JSON API."""
from __future__ import annotations
import importlib.util
import os
import sqlite3
from contextlib import closing
from pathlib import Path
import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, session, url_for

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "local-dev-secret-change-before-deploy")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "0") == "1",
                  MAX_CONTENT_LENGTH=1024 * 1024)
LOGINOM_CHECK_URL = os.getenv("LOGINOM_CHECK_URL", "").strip()
LOGINOM_TIMEOUT = int(os.getenv("LOGINOM_TIMEOUT", "45"))
INSTACART_DB_PATH = os.getenv("INSTACART_DB_PATH", "").strip()

def local_instacart_rows(user_id: int, *, history: bool):
    # Use the same queries that are configured in the Loginom workflows.
    history_sql, check_sql = (BASE_DIR / "loginom" / "queries.sql").read_text(encoding="utf-8").strip().rstrip(";").split(";")
    query = history_sql if history else check_sql
    database = Path(INSTACART_DB_PATH).expanduser().resolve().as_uri()
    with closing(sqlite3.connect(f"{database}?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(query, {"user_id": user_id}).fetchmany(10)
        return [dict(row) for row in rows]

def local_recommendation(rows):
    frequent_products = ", ".join(row["product_name"] for row in rows[:3])
    return f"Чаще всего вы покупали следующие товары: {frequent_products}. Проверьте, какие из них заканчиваются, и добавьте нужное в список покупок."

def sqlite_recommendation(user_id, rows):
    if os.getenv("GIGA_KEY", "").strip():
        try:
            rules = load_business_rules()
            prompt_text, recommendation = rules.ask_gigachat(user_id, rules.build_products_text(rows))
            if recommendation:
                return prompt_text, recommendation, "gigachat"
        except Exception:
            app.logger.exception("GigaChat recommendation failed for SQLite user_id=%s", user_id)
    return None, local_recommendation(rows), "local_rules"

def load_business_rules():
    path = BASE_DIR / "business-rules.py"
    if not path.exists():
        raise FileNotFoundError("Не найден business-rules.py.")
    spec = importlib.util.spec_from_file_location("business_rules", path)
    if spec is None or spec.loader is None:
        raise ImportError("Не удалось загрузить business-rules.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def check_user_exists(user_id: int) -> bool:
    if INSTACART_DB_PATH:
        return user_id <= 2**63 - 1 and bool(local_instacart_rows(user_id, history=False)[0]["user_exists"])

    # Prefer the dedicated CheckUserId method when it has been published.
    if LOGINOM_CHECK_URL:
        try:
            response = requests.post(LOGINOM_CHECK_URL, json={"Variables": {"user_id": user_id}}, timeout=LOGINOM_TIMEOUT)
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            raise RuntimeError(f"Ошибка вызова Loginom CheckUserId: {exc}") from exc
        except ValueError as exc:
            raise RuntimeError("CheckUserId вернул некорректный JSON") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("CheckUserId: ожидался JSON-объект")
        rows = payload.get("DataSet", {}).get("Rows", [])
        value = rows[0].get("user_exists") if rows and isinstance(rows[0], dict) else None
        if value is None and isinstance(payload.get("Variables"), dict):
            value = payload["Variables"].get("user_exists")
        return str(value).strip().casefold() in {"1", "true", "yes", "да"}

    # The public teacher package currently exposes only GetUserHistory.
    # In fallback mode, a non-empty history confirms the user exists in orders.
    rules = load_business_rules()
    return bool(rules.get_user_history(user_id))

def page(*, user_id=None, products=None, prompt_text=None, recommendation=None,
         recommendation_source="gigachat", error=None, success=None):
    return render_template("index.html", user_id=user_id, products=products, prompt_text=prompt_text,
                           recommendation=recommendation, recommendation_source=recommendation_source,
                           error=error, success=success,
                           local_demo=bool(INSTACART_DB_PATH))

@app.get("/")
def index():
    error = None
    if not INSTACART_DB_PATH and not (BASE_DIR / "business-rules.py").exists():
        error = "Файл business-rules.py не найден."
    return page(user_id=session.get("user_id"), error=error)

@app.post("/login")
def login():
    raw = request.form.get("user_id", "").strip()
    try:
        user_id = int(raw) if raw.isdecimal() else 0
    except ValueError:
        user_id = 0
    if user_id <= 0:
        return page(error="user_id должен быть положительным целым числом."), 400
    try:
        if not check_user_exists(user_id):
            session.clear()
            return page(error=f"Клиент с user_id={user_id} не найден в Instacart."), 404
    except Exception as exc:
        if INSTACART_DB_PATH:
            app.logger.exception("Local customer check failed for user_id=%s", user_id)
            return page(error="Не удалось проверить клиента в базе SQLite."), 502
        return page(error=f"Не удалось проверить клиента через Loginom: {exc}"), 502
    session.clear()
    session["user_id"] = user_id
    return page(user_id=user_id, success="Клиент найден. Можно запускать анализ.")

@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.post("/history")
def history():
    user_id = session.get("user_id")
    if not user_id:
        return page(error="Сначала авторизуйтесь по user_id."), 403
    try:
        if INSTACART_DB_PATH:
            rows = local_instacart_rows(user_id, history=True)
            if not rows:
                return page(user_id=user_id, error="История покупок не найдена."), 404
            prompt_text, recommendation, source = sqlite_recommendation(user_id, rows)
            return page(user_id=user_id, products=rows, prompt_text=prompt_text,
                        recommendation=recommendation, recommendation_source=source)

        rules = load_business_rules()
        rows = rules.get_user_history(user_id)
        if not rows:
            return page(user_id=user_id, error="Loginom вернул пустой список товаров."), 404
        products_text = rules.build_products_text(rows)
    except Exception as exc:
        app.logger.exception("History analysis failed for user_id=%s", user_id)
        if INSTACART_DB_PATH:
            return page(user_id=user_id, error="Не удалось прочитать историю покупок из SQLite."), 502
        return page(user_id=user_id, error=f"Ошибка: {exc}"), 502

    try:
        prompt_text, recommendation = rules.ask_gigachat(user_id, products_text)
    except Exception:
        app.logger.exception("GigaChat recommendation failed for user_id=%s", user_id)
        return page(user_id=user_id, products=rows, error="Рекомендация GigaChat сейчас недоступна.")

    return page(user_id=user_id, products=rows, prompt_text=prompt_text, recommendation=recommendation)

@app.post("/api/history")
def api_history():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Сначала авторизуйтесь."}), 403
    try:
        if INSTACART_DB_PATH:
            rows = local_instacart_rows(user_id, history=True)
            if not rows:
                return jsonify({"error": "История покупок не найдена.", "user_id": user_id}), 404
            prompt_text, recommendation, source = sqlite_recommendation(user_id, rows)
            return jsonify({"user_id": user_id, "products": rows, "prompt_text": prompt_text,
                            "recommendation": recommendation, "recommendation_source": source})

        rules = load_business_rules()
        rows = rules.get_user_history(user_id)
        if not rows:
            return jsonify({"error": "История покупок не найдена.", "user_id": user_id}), 404
        products_text = rules.build_products_text(rows)
        prompt_text, recommendation = rules.ask_gigachat(user_id, products_text)
        return jsonify({"user_id": user_id, "products": rows, "prompt_text": prompt_text, "recommendation": recommendation})
    except Exception as exc:
        app.logger.exception("API history failed for user_id=%s", user_id)
        if INSTACART_DB_PATH:
            return jsonify({"error": "Не удалось прочитать историю покупок из SQLite."}), 502
        return jsonify({"error": str(exc)}), 502

@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": "instacart-recommendation-mvp"})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG", "0") == "1")
