import os
import psycopg2
import time
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

app = FastAPI()
templates = Jinja2Templates(directory="templates")

# Раздельные подключения: запись -> primary, чтение -> replica
PRIMARY_HOST = os.getenv("PRIMARY_HOST", "pg-primary")
REPLICA_HOST = os.getenv("REPLICA_HOST", "pg-replica")
DB_NAME = os.getenv("DB_NAME", "app_db")
DB_USER = os.getenv("DB_USER", "app_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "app_password")

def get_primary_conn():
    return psycopg2.connect(
        host=PRIMARY_HOST, dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD, connect_timeout=3
    )

def get_replica_conn():
    return psycopg2.connect(
        host=REPLICA_HOST, dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD, connect_timeout=3
    )

@app.on_event("startup")
def init_db():
    retries = 10
    while retries > 0:
        try:
            with get_primary_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS notes (
                            id SERIAL PRIMARY KEY,
                            content TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        );
                    """)
                    conn.commit()
            print("Database initialized successfully.")
            break
        except Exception as e:
            retries -= 1
            print(f"Waiting for primary DB... ({retries} retries left). Error: {e}")
            time.sleep(2)

@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    rows = []
    total_count = 0
    try:
        # ЧТЕНИЕ С РЕПЛИКИ
        with get_replica_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM notes;")
                total_count = cur.fetchone()[0]
                cur.execute("SELECT id, content, created_at FROM notes ORDER BY id DESC LIMIT 15;")
                rows = cur.fetchall()
    except Exception as e:
        rows = [(-1, f"Ошибка чтения с реплики: {e}", "")]

    return templates.TemplateResponse(
        "index.html", {"request": request, "rows": rows, "total_count": total_count}
    )

@app.post("/create")
def create_note():
    # ЗАПИСЬ НА PRIMARY
    with get_primary_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO notes (content) VALUES ('Single manual note');")
            conn.commit()
    return RedirectResponse(url="/", status_code=303)

@app.post("/load")
def load_data():
    # НАГРУЗКА НА PRIMARY
    with get_primary_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO notes (content)
                SELECT 'Heavy load payload #' || g || ' - ' || repeat('x', 500)
                FROM generate_series(1, 2000) g;
            """)
            conn.commit()
    return RedirectResponse(url="/", status_code=303)