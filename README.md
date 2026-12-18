# Osfin IA — V2

Finanzas personales por WhatsApp para Ecuador. Registra gastos e ingresos con un mensaje, una nota de voz o la foto
de un comprobante, y Osfin te dice cuánto puedes gastar hoy. Incluye app web, captura automática de correos y
notificaciones del banco, planes Free/Premium con PayPhone y transferencia, y un panel interno con 2FA.

**La IA nunca calcula dinero:** solo extrae datos; todas las cuentas se hacen con `Decimal` y están probadas.

## Qué incluye

- **WhatsApp:** registro por texto, audio y foto; "¿cuánto puedo gastar hoy?", resumen, presupuestos, deshacer,
  confirmación de registros dudosos, límite de 30 registros/mes en Free.
- **Web (PWA):** dashboard con gasto diario seguro, movimientos con filtros y CSV, presupuestos con alertas, pagos
  fijos, deudas, cuentas y tarjetas, reportes mensuales, vinculación de WhatsApp, captura automática, plan y pagos,
  soporte, descarga y eliminación de datos (LOPDP).
- **Pagos:** prueba Premium de 14 días, $3.99/mes o $39.99/año (IVA incluido), PayPhone y transferencia con
  comprobante (48 h de Premium provisional), gracia de 5 días, recordatorios.
- **Panel interno:** métricas (MRR, costo por usuario), usuarios, revisión de pagos con comprobantes cifrados,
  soporte, planes, equipo con roles, accesos temporales auditados a finanzas, bitácora de auditoría.
- **Seguridad:** PostgreSQL con Row Level Security, archivos cifrados, 2FA del equipo, CSP, firmas HMAC en webhooks.

## Desarrollo local

Requisitos: Python 3.12+, Node 22, PostgreSQL 16 (o Docker).

```bash
docker compose -f docker-compose.dev.yml up -d        # PostgreSQL con el usuario 'osfin'
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
npm install && npm run vendor && npm run build:css    # o npm run watch:css mientras diseñas
echo -e "DEBUG=true\nSECRET_KEY=dev-local\nDATABASE_URL=postgres://osfin:osfin@localhost:5432/osfin\nQ_SYNC=true" > .env
python manage.py migrate
python manage.py crear_superadmin
python manage.py runserver
```

- App: http://localhost:8000 — Panel: http://localhost:8000/panel/
- Probar el bot sin WhatsApp: `python manage.py consola_bot --email tu@correo.com`
- Con `Q_SYNC=true` las tareas se ejecutan al instante; sin él, corre el worker con `python manage.py qcluster`.
- Sin claves de IA, el bot usa solo el parser propio.

## Pruebas

```bash
pytest            # requiere PostgreSQL: las pruebas de aislamiento usan RLS real
ruff check .
```

## Producción

Todo está listo para un Droplet de DigitalOcean con Docker Compose (Caddy con HTTPS automático, Django + gunicorn,
worker y PostgreSQL). La guía paso a paso de lo que tienes que conectar (servidor, dominio, WhatsApp, PayPhone, IA,
correo, respaldos) está en **[docs/CONECTAR.md](docs/CONECTAR.md)**.

```bash
cp .env.example .env    # completar
docker compose up -d --build
docker compose exec web python manage.py crear_superadmin
```

## Documentación

- [docs/CONECTAR.md](docs/CONECTAR.md) — lista de conexión a producción
- [docs/WHATSAPP.md](docs/WHATSAPP.md) — plantillas para Meta y costos
- [docs/BANCOS.md](docs/BANCOS.md) — lectura de correos de bancos (necesita muestras reales)
- [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) — cómo está construido

## Estructura

```
config/        ajustes, URLs, WSGI
osfin/         apps de Django (core, accounts, ledger, ingestion, ai, whatsapp, billing, ops, web, panel)
templates/     HTML (diseño de la V1: fondo oscuro, azul #0087F6, verde #2BA24C, Plus Jakarta Sans)
assets/css/    Tailwind v4 (se compila a static/css/app.css)
deploy/        Caddyfile, inicio de PostgreSQL, Worker de correo de Cloudflare
scripts/       entrypoint, aprovisionar Droplet, desplegar, respaldar y restaurar
tests/         pruebas con pytest
```
