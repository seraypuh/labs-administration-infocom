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