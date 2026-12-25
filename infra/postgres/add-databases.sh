#!/bin/sh
# Runs at every start, after PostgreSQL is ready. Adds databases that came after the first
# start, which init.sh no longer reaches once the data volume exists. Safe to repeat.
set -e
export PGPASSWORD="$POSTGRES_ADMIN_PASSWORD"
psql -v ON_ERROR_STOP=1 --host postgres --username postgres --dbname postgres <<'SQL'
\getenv notifications_password NOTIFICATIONS_DB_PASSWORD
\getenv shipping_password SHIPPING_DB_PASSWORD

SELECT format('CREATE ROLE notifications_user LOGIN PASSWORD %L', :'notifications_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'notifications_user')\gexec

SELECT 'CREATE DATABASE notifications_db OWNER notifications_user'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'notifications_db')\gexec

SELECT format('CREATE ROLE shipping_user LOGIN PASSWORD %L', :'shipping_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'shipping_user')\gexec

SELECT 'CREATE DATABASE shipping_db OWNER shipping_user'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'shipping_db')\gexec

-- By default every user may connect to every database.
REVOKE CONNECT ON DATABASE notifications_db, shipping_db FROM PUBLIC;
SQL
