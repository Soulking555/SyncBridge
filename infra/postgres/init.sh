#!/bin/sh
# Runs once, when the data volume is empty. Gives each service its own user and database.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<'SQL'
\getenv inventory_password INVENTORY_DB_PASSWORD
\getenv payments_password PAYMENTS_DB_PASSWORD
\getenv integration_password INTEGRATION_DB_PASSWORD

CREATE ROLE inventory_user LOGIN PASSWORD :'inventory_password';
CREATE ROLE payments_user LOGIN PASSWORD :'payments_password';
CREATE ROLE integration_user LOGIN PASSWORD :'integration_password';

CREATE DATABASE inventory_db OWNER inventory_user;
CREATE DATABASE payments_db OWNER payments_user;
CREATE DATABASE integration_db OWNER integration_user;

-- By default every user may connect to every database.
REVOKE CONNECT ON DATABASE postgres, inventory_db, payments_db, integration_db FROM PUBLIC;
SQL
