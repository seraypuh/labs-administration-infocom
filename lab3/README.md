# Отчёт ЛР3

## Цель работы

Научиться работать с репликами БД на примере сгенерированного сервиса для записи в базу данных. Я выбрал БД PostgreSQL, потому что во-первых я уже поднимал её и знаю как с ней работать, во-вторых, по моим наблюдениям, её знание гораздо больше востребовано для начинающих специалистов.

# Часть 1

В этой части нужно было поднять БД и её реплику. Для начала был создан docker compose:
```yaml
version: '3.8'

services:
  pg-primary:
    image: postgres:16-alpine
    container_name: pg-primary
    environment:
      POSTGRES_DB: ${DB_PRIMARY}
      POSTGRES_USER: ${DB_PRIMARY_USER}
      POSTGRES_PASSWORD: ${DB_PRIMARY_PASSWORD}
      REPLICATOR_PASSWORD: ${REPLICATOR_PASSWORD}
    volumes:
      - ./init-primary:/docker-entrypoint-initdb.d
      - pg-primary-data:/var/lib/postgresql/data
    ports:
      - "5432:5432"
    command: |
      postgres 
      -c wal_level=replica 
      -c max_wal_senders=10 
      -c max_replication_slots=10 
      -c hot_standby=on

  pg-replica:
    image: postgres:16-alpine
    container_name: pg-replica
    depends_on:
      - pg-primary
    environment:
      PGPASSWORD: ${REPLICATOR_PASSWORD}
      POSTGRES_PASSWORD: ${DB_PRIMARY_PASSWORD}
    volumes:
      - pg-replica-data:/var/lib/postgresql/data
    ports:
      - "5433:5432"
    # Скрипт старта: ждем primary, очищаем каталог, снимаем pg_basebackup и запускаем postgres
    entrypoint: |
      bash -c '
      until pg_isready -h pg-primary -p 5432; do
        echo "Waiting for primary to be ready..."
        sleep 2
      done

      if [ ! -s "$$PGDATA/PG_VERSION" ]; then
        echo "Initializing standby from primary..."
        rm -rf "$$PGDATA"/*
        pg_basebackup -h pg-primary -D "$$PGDATA" -U replicator -v -P -R -X stream
      fi

      exec docker-entrypoint.sh postgres -c hot_standby=on
      '
volumes:
  pg-primary-data:
  pg-replica-data:
```

Также был создан скрипт инициализации реплики `01-init-replication.sh`:

```bash
#!/bin/bash
set -e

# Создаем пользователя с ролью REPLICATION и паролем из окружения
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE USER replicator WITH REPLICATION ENCRYPTED PASSWORD '$REPLICATOR_PASSWORD';
EOSQL

# Разрешаем подключение по протоколу репликации
echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"

# Перезагружаем конфигурацию
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -c "SELECT pg_reload_conf();"
```

Не забываем сделать файл исполняемым через `chmod +x` (я сначала забыл), и запускаем docker compose.

# Часть 2

Далее был написан маленький сервис для работы на FastAPI (его код будет приведён в конце отчёта):

![а](media/1.png)

Кнопка "Создать запись" добавляет одну запись в primary, кнопка "Налить нагрузку" добавлет 2000 записей (спойлер, этого оказалось недостаточно), а кнопка "Обновить список" просто обновляет страницу. В нижнем разделе представлено чтение данных с replica.

Также чувствительные данные вынесены в `.env`:

```bash
DB_PRIMARY=app_db
DB_PRIMARY_USER=app_user
DB_PRIMARY_PASSWORD=app_password

REPLICATOR_PASSWORD=replicator_password
```

Но только сначала ничего не запустилось...

![а](media/meme1.jpg)

Забыл в docker compose добавить, и не понимал в чем проблема. Вот докерфайл приложения:

```dockerfile
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

И описание сервиса в docker compose:

```yaml
  web-app:
    build: ./app
    container_name: web-app
    depends_on:
      - pg-primary
      - pg-replica
    environment:
      PRIMARY_HOST: pg-primary
      REPLICA_HOST: pg-replica
      DB_NAME: ${DB_PRIMARY}
      DB_USER: ${DB_PRIMARY_USER}
      DB_PASSWORD: ${DB_PRIMARY_PASSWORD}
    ports:
      - "8000:8000"
```

Теперь всё точно работает.

# Часть 3

Нажимаем "Налить нагрузку" и ловим replication lag... Но все 2000 записей моментально появляются в списке чтения с реплики. Нажимаю несколько раз - всё тщетно, лага нет?

![а](media/meme2.png)

Как выяснилось в процессе диалога с Gemini, из-за того что реплика и праймари подняты локально и на одном устройстве, обработка очень быстрая.

Но всё-таки мне удалось запечатлить replication lag: на протяжении 30 секунд я как бешеный нажимал кнопку "Налить нагрузку", и вот что я увидел: 

![а](media/2.png)

Выглядит очень странно, но объяснимо: счётчик всех записей еще не обновился, потому что они еще не все добавились (в нашем случае до 76002-х).

Теперь про то, как измерять этот лаг. Первый способ, который приходит в голову - по времени, но этот способ имеет проблему: если БД просто простаивает, и транзакций ноль, то это будет восприниматься как отставание. Более эффективный способ - по смещению байтов в WAL-журнале.

# Часть 4

Теорема CAP подразумевает, что нам придётся делать выбор между согласованностью и доступностью. Наша конфигурация - это скорее AP (доступность), потому что primary отвечает успехом без подтверждения от реплики, и при разрыве связи с реплики всё еще возможно будет прочитать данные, а на праймари записать их.

Чтобы получить согласованность, нам придётся пожертвовать быстродействием: праймари будет отвечать успехом только после сигнала реплики об успешной записи. Соответственно, задержка возрастает и доступность пропадает: при потери связи записей происходить не будет.

Конкретно в случае этой лабораторной, по сути мы ничего не потеряем, если сместимся из доступности к согласованности, потому что обе бд хостятся на одной машине локально, данных передаётся не такое бешеное количество, я хоть какой-то replication lag еле как получил. То есть, мы можем спокойно обеспечить согласованность данных для гарантированного получения актуальной информации, но мы это делать не будем, потому что согласно лабе нужно работать с AP.

# Часть 5

Роняем контейнер primary БД:

![а](media/3.png)

Удивительно, но теперь не получается создать запись:

![а](media/4.png)

Вот что в логах происходит:

![а](media/5.png)

Самый простой способ для повышения реплики до праймари - просто в docker compose изменить переменную `PRIMARY_HOST`:

![а](media/6.png)

И записи снова можно делать!

![а](media/7.png)

В реальности при внезапном возвращении primary в строй может произойти проблема split brain - это когда реплика после сметри праймари сама стала праймари, и начала свой таймлайн, уже успела поделать записи, и при возвращении оригинального primary мы имеем две базы, которые считают себя главными, и имеют на себе разную информацию.

Эту проблему решают при помощи STONITH - Shoot The Other Node In The Head. Это значит, что старый primary гарантированно убивают, а затем в кластере реплик автоматически выбирается новый primary. Автоматизация этого failover позволяет избежать человеческого фактора.

# Часть 6

Ну и под конец настраиваем мониторинг Prometheus + Grafana. Делаем prometheus.yml:

```yaml
global:
  scrape_interval: 2s
  evaluation_interval: 2s

scrape_configs:
  - job_name: 'postgres'
    static_configs:
      - targets: ['pg-exporter:9187']
```

И добавляем экспортер метрик, прометеус и графану в docker compose:

```yaml
pg-exporter:
    image: prometheuscommunity/postgres-exporter:latest
    container_name: pg-exporter
    environment:
      # Подключаемся пользователем базы к активному узлу
      DATA_SOURCE_NAME: "postgresql://${DB_PRIMARY_USER}:${DB_PRIMARY_PASSWORD}@pg-primary:5432/${DB_PRIMARY}?sslmode=disable"
    ports:
      - "9187:9187"

  prometheus:
    image: prom/prometheus:latest
    container_name: prometheus
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml
    ports:
      - "9090:9090"

  grafana:
    image: grafana/grafana:latest
    container_name: grafana
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_PASSWORD=admin
```

Подключаем экспортер в прометеусе, в графане подключаем прометеус и идём создавать дашборд. Выбранные метрики:
- статус узла: `pg_up`
- количество активных подключений: `pg_stat_database_numbackends`
- объём записанного WAL / транзакции: `rate(pg_stat_database_xact_commit[1m])`
- байтовый лаг репликации: `pg_replication_lag_seconds`

И вот как выглядит итоговый дашборд:

![а](media/8.png)

Метрики, на которые стоит поставить алерты:
- `pg_up == 0` -- если всё упало, то это действительно важно, поэтому алерт очень важен.
- `pg_replication_lag_seconds > 30s` -- большой replication lag грозит неактуальными данными, получаемыми клиентами.
- `pg_stat_activity_max_tx_duration > 300s` -- зависшая транзакция нарушает штатную работу БД, поэтому их тоже нужно ловить.

# Заключение

В ходе выполнения данной лабораторной работы были получены навыки работы с репликациями баз данных -- механизмом для распределения наргузки на БД. Лично для меня лабораторная показалась достаточно понятной, и проблем с выполнением не возникало, за исключением описанного в отчёте, хотя и они несущественные.

# Файлы

## app

### index.html

```html
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <title>Postgres Replication Demo</title>
    <style>
        body { font-family: monospace; max-width: 800px; margin: 40px auto; padding: 0 20px; }
        .card { border: 1px solid #ccc; padding: 15px; margin-bottom: 20px; border-radius: 4px; }
        button { padding: 10px 15px; font-weight: bold; cursor: pointer; margin-right: 10px; }
        .danger { background-color: #ffdddd; }
        table { width: 100%; border-collapse: collapse; margin-top: 10px; }
        th, td { border: 1px solid #ddd; padding: 8px; text-align: left; }
    </style>
</head>
<body>
    <h2>Демонстрация репликации PostgreSQL</h2>
    
    <div class="card">
        <h3>Управление (Запись -> Primary)</h3>
        <form action="/create" method="post" style="display:inline;">
            <button type="submit">Создать 1 запись</button>
        </form>
        <form action="/load" method="post" style="display:inline;">
            <button type="submit" class="danger">Налить нагрузку (2000 записей)</button>
        </form>
        <a href="/"><button type="button">Обновить список (F5)</button></a>
    </div>

    <div class="card">
        <h3>Данные (Чтение -> Реплика)</h3>
        <p><b>Всего записей на реплике:</b> {{ total_count }}</p>
        <table>
            <thead>
                <tr>
                    <th>ID</th>
                    <th>Содержимое</th>
                    <th>Время создания (Primary)</th>
                </tr>
            </thead>
            <tbody>
                {% for row in rows %}
                <tr>
                    <td>{{ row[0] }}</td>
                    <td>{{ row[1] }}</td>
                    <td>{{ row[2] }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</body>
</html>
```

### Dockerfile

```dockerfile
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

### main.py

```python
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
```

### requirements.txt

```txt
fastapi==0.110.0
uvicorn==0.28.0
psycopg2-binary==2.9.9
jinja2==3.1.3
```

## 01-init-replication.sh

```bash
#!/bin/bash
set -e

# Создаем пользователя с ролью REPLICATION и паролем из окружения
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE USER replicator WITH REPLICATION ENCRYPTED PASSWORD '$REPLICATOR_PASSWORD';
EOSQL

# Разрешаем подключение по протоколу репликации
echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"

# Перезагружаем конфигурацию
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -c "SELECT pg_reload_conf();"
```

## .env

```env
DB_PRIMARY=app_db
DB_PRIMARY_USER=app_user
DB_PRIMARY_PASSWORD=app_password

REPLICATOR_PASSWORD=replicator_password
```

## docker-compose.yml

```yaml
version: '3.8'

services:
  pg-primary:
    image: postgres:16-alpine
    container_name: pg-primary
    environment:
      POSTGRES_DB: ${DB_PRIMARY}
      POSTGRES_USER: ${DB_PRIMARY_USER}
      POSTGRES_PASSWORD: ${DB_PRIMARY_PASSWORD}
      REPLICATOR_PASSWORD: ${REPLICATOR_PASSWORD}
    volumes:
      - ./init-primary:/docker-entrypoint-initdb.d
      - pg-primary-data:/var/lib/postgresql/data
    ports:
      - "5432:5432"
    command: |
      postgres 
      -c wal_level=replica 
      -c max_wal_senders=10 
      -c max_replication_slots=10 
      -c hot_standby=on

  pg-replica:
    image: postgres:16-alpine
    container_name: pg-replica
    depends_on:
      - pg-primary
    environment:
      PGPASSWORD: ${REPLICATOR_PASSWORD}
      POSTGRES_PASSWORD: ${DB_PRIMARY_PASSWORD}
    volumes:
      - pg-replica-data:/var/lib/postgresql/data
    ports:
      - "5433:5432"
    # Скрипт старта: ждем primary, очищаем каталог, снимаем pg_basebackup и запускаем postgres
    entrypoint: |
      bash -c '
      until pg_isready -h pg-primary -p 5432; do
        echo "Waiting for primary to be ready..."
        sleep 2
      done

      if [ ! -s "$$PGDATA/PG_VERSION" ]; then
        echo "Initializing standby from primary..."
        rm -rf "$$PGDATA"/*
        pg_basebackup -h pg-primary -D "$$PGDATA" -U replicator -v -P -R -X stream
      fi

      exec docker-entrypoint.sh postgres -c hot_standby=on
      '
  web-app:
    build: ./app
    container_name: web-app
    depends_on:
      - pg-primary
      - pg-replica
    environment:
      PRIMARY_HOST: pg-primary
      REPLICA_HOST: pg-replica
      DB_NAME: ${DB_PRIMARY}
      DB_USER: ${DB_PRIMARY_USER}
      DB_PASSWORD: ${DB_PRIMARY_PASSWORD}
    ports:
      - "8000:8000"

  pg-exporter:
    image: prometheuscommunity/postgres-exporter:latest
    container_name: pg-exporter
    environment:
      # Подключаемся пользователем базы к активному узлу
      DATA_SOURCE_NAME: "postgresql://${DB_PRIMARY_USER}:${DB_PRIMARY_PASSWORD}@pg-primary:5432/${DB_PRIMARY}?sslmode=disable"
    ports:
      - "9187:9187"

  prometheus:
    image: prom/prometheus:latest
    container_name: prometheus
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml
    ports:
      - "9090:9090"

  grafana:
    image: grafana/grafana:latest
    container_name: grafana
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_PASSWORD=admin
volumes:
  pg-primary-data:
  pg-replica-data:
```

## prometheus.yml

```yaml
global:
  scrape_interval: 2s
  evaluation_interval: 2s

scrape_configs:
  - job_name: 'postgres'
    static_configs:
      - targets: ['pg-exporter:9187']
```
