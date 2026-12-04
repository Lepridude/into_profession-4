import sqlite3

import pytest

import app

class FakeRules:
    @staticmethod
    def get_user_history(user_id):
        return [{"product_name":"Bananas","aisle":"Fresh fruit","department_rus":"Фрукты","order_count":4}]
    @staticmethod
    def build_products_text(rows): return "1. Bananas"
    @staticmethod
    def ask_gigachat(user_id, products_text): return "Prompt", "Рекомендация"

class CheckResponse:
    def __init__(self, exists=1): self.exists = exists
    def raise_for_status(self): pass
    def json(self): return {"DataSet":{"Rows":[{"user_exists":self.exists}]}}

def client(monkeypatch, exists=1):
    app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
    monkeypatch.setattr(app, "load_business_rules", lambda: FakeRules)
    monkeypatch.setattr(app, "LOGINOM_CHECK_URL", "https://unit.test/CheckUserId")
    monkeypatch.setattr(app.requests, "post", lambda *args, **kwargs: CheckResponse(exists))
    return app.app.test_client()

def test_health(monkeypatch):
    response = client(monkeypatch).get("/health")
    assert response.status_code == 200 and response.json["status"] == "ok"

def test_login_and_history(monkeypatch):
    c = client(monkeypatch)
    assert c.post("/login", data={"user_id":"1"}).status_code == 200
    response = c.post("/history")
    assert response.status_code == 200
    assert "Bananas" in response.get_data(as_text=True)
    assert "Рекомендация" in response.get_data(as_text=True)

def test_history_shows_purchases_when_gigachat_fails(monkeypatch):
    def fail_recommendation(user_id, products_text):
        raise RuntimeError("GigaChat service failure details")

    c = client(monkeypatch)
    monkeypatch.setattr(FakeRules, "ask_gigachat", staticmethod(fail_recommendation))
    assert c.post("/login", data={"user_id": "1"}).status_code == 200

    response = c.post("/history")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Bananas" in html
    assert "Рекомендация GigaChat сейчас недоступна." in html
    assert "GigaChat service failure details" not in html

def test_history_requires_login(monkeypatch):
    assert client(monkeypatch).post("/history").status_code == 403

def test_login_rejects_nonexistent_user(monkeypatch):
    assert client(monkeypatch, exists=0).post("/login", data={"user_id":"2"}).status_code == 404

def test_login_rejects_non_integer_user_id(monkeypatch):
    assert client(monkeypatch).post("/login", data={"user_id":"abc"}).status_code == 400

@pytest.mark.parametrize("gigachat", ["disabled", "available", "unavailable"])
def test_local_demo_uses_sqlite_and_labels_its_recommendation(monkeypatch, tmp_path, gigachat):
    database = tmp_path / "instacart.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript("""
            CREATE TABLE orders (order_id INTEGER, user_id INTEGER);
            CREATE TABLE orders_prior (order_id INTEGER, product_id INTEGER);
            CREATE TABLE products (product_id INTEGER, product_name TEXT, department_rus TEXT, aisle TEXT);
            INSERT INTO orders VALUES (1, 11), (2, 11), (3, 12);
            INSERT INTO orders_prior VALUES (1, 1), (2, 1);
            INSERT INTO products VALUES (1, 'Bananas', 'Фрукты', 'Fresh fruit');
        """)

    def fail_external_history(user_id):
        raise AssertionError("SQLite mode must not request purchase history through Loginom")

    def fail_recommendation(user_id, products_text):
        raise RuntimeError("GigaChat is unavailable")

    c = client(monkeypatch)
    monkeypatch.setattr(app, "INSTACART_DB_PATH", str(database))
    monkeypatch.setattr(FakeRules, "get_user_history", staticmethod(fail_external_history))
    if gigachat == "disabled":
        monkeypatch.delenv("GIGA_KEY", raising=False)
    else:
        monkeypatch.setenv("GIGA_KEY", "test-key")
    if gigachat == "unavailable":
        monkeypatch.setattr(FakeRules, "ask_gigachat", staticmethod(fail_recommendation))

    assert c.post("/login", data={"user_id": "99"}).status_code == 404
    assert c.post("/login", data={"user_id": "12"}).status_code == 200
    assert c.post("/history").status_code == 404
    assert c.post("/login", data={"user_id": "11"}).status_code == 200

    history = c.post("/history")
    assert history.status_code == 200
    html = history.get_data(as_text=True)
    payload = c.post("/api/history").json
    assert payload["products"][0]["order_count"] == 2
    if gigachat == "available":
        assert "Рекомендация GigaChat" in html
        assert payload["recommendation_source"] == "gigachat"
        assert payload["prompt_text"] == "Prompt"
        assert payload["recommendation"] == "Рекомендация"
    else:
        assert "Совет по истории покупок" in html
        assert payload["recommendation_source"] == "local_rules"
        assert payload["prompt_text"] is None
        assert "Bananas" in payload["recommendation"]
