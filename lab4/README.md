# Отчёт ЛР4

## Цель работы

Поднять Elasticsearch + Kibana локально, залить логи приложения, научиться искать и агрегировать по ним, разобраться с шардами, репликами и статусом кластера и настроить минимальную ротацию (ILM + rollover). 

# Часть 1

В этой части нужно было поднять Elasticsearch и Kibana. Для этого создаем `docker-compose.yml`:

![а](media/1.png)

После запуска Kibana открывается на порту 5601. Кластер получил статус green, потому что пока что нет индексов с репликами (спойлер, реплик и не будет в этой лабе). Чтобы вернуть green при наличии реплик, нужна вторая нода, куда эта реплика сможет встать, ну или просто уменьшить `number_of_replicas` до 0 для конкретного индекса.

# Часть 2

В этой части нужно было сгенерировать логи и залить их в эластик. Нагенеренные логи я сохранил в файле `logs.json`. Затем был создан индекс:

![а](media/2.png)

А затем логи были залиты через `_bulk` -- эндпоинт для залива сразу множества логов, чтобы не отправлять запрос на каждый лог:

![а](media/3.png)

Проверяем, что логи загрузились:

![а](media/4.png)

Все в порядке, можно делать запросы:

1. Полнотекстовый запрос по `message`:

![а](media/5.png)

2. Фильтр по `level = ERROR` и временному диапазону:

![а](media/6.png)

3. Поиск по конкретному `trace_id`:

![а](media/7.png)

4. Агрегация по `level`:

![а](media/8.png)

Также была сделана гистограмма в Kibana по level:

![а](media/9.png)

# Часть 3

В этой части нужно было создать ILM-политику и продемонстрировать, как работает rollover. Ну, начнем с политики ([вставьте шутку]). Оно была настроена на максимальный размер шарда 50гб или 30 дней с момента создания:

![а](media/10.png)

Теперь создаем index template и привязываем политику:

![а](media/11.png)

Создаем новый индекс чтобы начать отсчет с него:

![а](media/12.png)

Запускаем rollover:

![а](media/13.png)

И видим что новый индекс создался!

![а](media/14.png)

# Часть 4

В этой части, как обычно, нужно было поднять мониторинг. Добавляем в docker compose экспортер, прометеус и графану:

```yaml
  prometheus:
    image: prom/prometheus:latest
    container_name: prometheus
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml
    ports:
      - "9090:9090"
    depends_on:
      - elasticsearch-exporter
  elasticsearch-exporter:
    image: quay.io/prometheuscommunity/elasticsearch-exporter:latest
    container_name: elasticsearch-exporter
    command: ["--es.uri=http://elasticsearch:9200"]
    ports:
      - "9114:9114"
    depends_on:
      elasticsearch:
        condition: service_healthy
  grafana:
    image: grafana/grafana:latest
    container_name: grafana
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=admin
    ports:
      - "3000:3000"
    depends_on:
      - elasticsearch-exporter
```

Запускаем, подключаем прометеус в графане и собираем дашборд:

![а](media/15.png)

Я добавил следующие метрики в него: статус кластера, использование JVM Heap (в байтах), объём индексов (в байтах), операции поиска в минуту. Алерты я бы поставил на следующие метрики:

1. Статус кластера red -- ловит недоступность данных, нужно бежать чинить.

2. Использование JVM Heap > 85% в течение нескольких минут -- ловит переполнение виртуальной кучи Java, на которой и стоит Elastic. Переполнение грозит не только проблемами с операциями, но и падением с OOM.

3. Появление неназначанных шардов -- ловит, когда шарды не могут разместиться на нодах, если из-за нехватки места на диске, то блокируется запись новых логов.

# Заключение

В ходе выполнения данной лабораторной работы были получены навыки работы с Elasticsearch. Лично у меня послке выполнения остался вопрос, в лекции и в названии лабы шла речь про ELK-стек, но проо Logstash в лабе не было ничего. С одной стороны, хорошо -- лаба не такая объемная, но с другой стороны, а можно ли утвеждать о полукчении навыков работы со всем стеком ELK?... Но несмотря на это, я считаю что цель лабы выполнена -- разобраться с логами в эластике.

# Файлы

### `docker-compose.yml`:

```yaml

services:
  elasticsearch:
    image: docker.elastic.co/elasticsearch/elasticsearch:8.10.2
    container_name: elasticsearch
    environment:
      - discovery.type=single-node
      - ES_JAVA_OPTS=-Xms1g -Xmx1g
      - xpack.security.enabled=false
    ports:
      - "9200:9200"
      - "9300:9300"
    volumes:
      - es-data:/usr/share/elasticsearch/data
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9200"]
      interval: 30s
      timeout: 10s
      retries: 5
  kibana:
    image: docker.elastic.co/kibana/kibana:8.10.2
    container_name: kibana
    environment:
      ELASTICSEARCH_HOSTS: http://elasticsearch:9200
    ports:  
      - "5601:5601"
    depends_on:
      elasticsearch:
        condition: service_healthy
  prometheus:
    image: prom/prometheus:latest
    container_name: prometheus
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml
    ports:
      - "9090:9090"
    depends_on:
      - elasticsearch-exporter
  elasticsearch-exporter:
    image: quay.io/prometheuscommunity/elasticsearch-exporter:latest
    container_name: elasticsearch-exporter
    command: ["--es.uri=http://elasticsearch:9200"]
    ports:
      - "9114:9114"
    depends_on:
      elasticsearch:
        condition: service_healthy
  grafana:
    image: grafana/grafana:latest
    container_name: grafana
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=admin
    ports:
      - "3000:3000"
    depends_on:
      - elasticsearch-exporter
volumes:
  es-data:
  grafana-data:

```

### `logs.json`:

```json
{"timestamp":"2026-11-30T14:01:05Z","level":"INFO","service":"auth-api","message":"User login succeeded for account 4821","trace_id":"tr-9001a"}
{"timestamp":"2026-11-30T14:01:18Z","level":"INFO","service":"orders-api","message":"Order draft created with 2 items","trace_id":"tr-9001a"}
{"timestamp":"2026-11-30T14:02:02Z","level":"WARN","service":"billing","message":"Payment gateway response time exceeded 1500ms","trace_id":"tr-9002b"}
{"timestamp":"2026-11-30T14:02:44Z","level":"ERROR","service":"billing","message":"Connection timeout while contacting Stripe upstream","trace_id":"tr-9002b"}
{"timestamp":"2026-11-30T14:03:10Z","level":"INFO","service":"worker","message":"Background queue batch processed: 120 jobs","trace_id":"tr-9003c"}
{"timestamp":"2026-11-30T14:04:00Z","level":"INFO","service":"auth-api","message":"Refresh token rotated for session 7710","trace_id":"tr-9004d"}
{"timestamp":"2026-11-30T14:04:35Z","level":"WARN","service":"worker","message":"Redis cache miss rate reached 38 percent","trace_id":"tr-9005e"}
{"timestamp":"2026-11-30T14:05:12Z","level":"ERROR","service":"orders-api","message":"Database deadlock detected on table order_items","trace_id":"tr-9006f"}
{"timestamp":"2026-11-30T14:05:50Z","level":"INFO","service":"billing","message":"Invoice INV-2026-884 marked as paid","trace_id":"tr-9007g"}
{"timestamp":"2026-11-30T14:06:21Z","level":"WARN","service":"auth-api","message":"Rate limit threshold approaching for client IP 10.24.0.19","trace_id":"tr-9008h"}
{"timestamp":"2026-11-30T14:07:03Z","level":"ERROR","service":"auth-api","message":"Invalid JWT signature on incoming bearer token","trace_id":"tr-9008h"}
{"timestamp":"2026-11-30T14:07:49Z","level":"INFO","service":"worker","message":"Email notification dispatched to user 1094","trace_id":"tr-9009i"}
{"timestamp":"2026-11-30T14:08:15Z","level":"INFO","service":"orders-api","message":"Shipment tracking number assigned: TRK-55412","trace_id":"tr-9010j"}
{"timestamp":"2026-11-30T14:09:01Z","level":"ERROR","service":"worker","message":"Out of memory error while parsing large CSV export","trace_id":"tr-9011k"}
{"timestamp":"2026-11-30T14:09:30Z","level":"INFO","service":"auth-api","message":"User logout completed for account 4821","trace_id":"tr-9012l"}
{"timestamp":"2026-11-30T14:10:11Z","level":"WARN","service":"billing","message":"Retry attempt 2 of 3 scheduled for charge 3319","trace_id":"tr-9013m"}
{"timestamp":"2026-11-30T14:10:54Z","level":"ERROR","service":"billing","message":"Insufficient funds declined transaction 3319","trace_id":"tr-9013m"}
{"timestamp":"2026-11-30T14:11:27Z","level":"INFO","service":"orders-api","message":"Promo code WINTER2026 applied to cart","trace_id":"tr-9014n"}
{"timestamp":"2026-11-30T14:12:04Z","level":"INFO","service":"worker","message":"Nightly cleanup finished: 0 orphaned temp files","trace_id":"tr-9015o"}
{"timestamp":"2026-11-30T14:12:40Z","level":"WARN","service":"orders-api","message":"Inventory stock low for SKU-9921 (2 units left)","trace_id":"tr-9016p"}
{"timestamp":"2026-11-30T14:13:19Z","level":"ERROR","service":"orders-api","message":"Failed to reserve stock for SKU-9921 due to concurrent update","trace_id":"tr-9016p"}
{"timestamp":"2026-11-30T14:14:02Z","level":"INFO","service":"auth-api","message":"Password reset email sent to account 3019","trace_id":"tr-9017q"}
{"timestamp":"2026-11-30T14:14:48Z","level":"INFO","service":"billing","message":"Currency exchange rate synced from ECB feed","trace_id":"tr-9018r"}
{"timestamp":"2026-11-30T14:15:15Z","level":"WARN","service":"worker","message":"Slow consumer lag detected on partition 1: 420 messages","trace_id":"tr-9019s"}
{"timestamp":"2026-11-30T14:15:59Z","level":"ERROR","service":"worker","message":"Unhandled exception while encoding PDF report","trace_id":"tr-9020t"}
```

### `prometheus.yml`:

```yaml
global:
  scrape_interval: 15s

scrape_configs:
  - job_name: "elasticsearch"
    static_configs:
      - targets: ["elasticsearch-exporter:9114"]
```