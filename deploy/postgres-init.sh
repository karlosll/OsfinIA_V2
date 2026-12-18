#!/bin/sh
# Crea el usuario de la aplicación SIN superusuario ni BYPASSRLS:
# así PostgreSQL aplica Row Level Security a todas las consultas de Django.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
CREATE ROLE "$APP_DB_USER" LOGIN PASSWORD '$APP_DB_PASSWORD' NOSUPERUSER NOBYPASSRLS NOCREATEROLE CREATEDB;
CREATE DATABASE "$APP_DB_NAME" OWNER "$APP_DB_USER";
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$APP_DB_NAME" <<SQL
ALTER SCHEMA public OWNER TO "$APP_DB_USER";
SQL
