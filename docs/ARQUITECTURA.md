# Arquitectura

```
WhatsApp ──► /webhooks/whatsapp/ ─┐
Correo (Cloudflare) ─► /webhooks/correo/ ─┤──► cola (django-q en PostgreSQL) ──► worker
MacroDroid ─► /webhooks/notificacion/<token>/ ─┘                                │
                                                                                 ▼
Web (Django + HTMX) ◄────────────── PostgreSQL (RLS por ledger) ◄── pipeline: parser → IA de respaldo → duplicados → movimiento
Panel interno (2FA)                                                        │
                                                                           └► alertas, recordatorios y resúmenes (WhatsApp/correo)
```

## Principios

- **La IA nunca calcula dinero.** Solo extrae datos (monto, comercio, fecha) de texto, audio o imagen. Todas las
  cuentas usan `Decimal` en `osfin/ledger/services.py` y están probadas en `tests/test_ledger.py`.
- **Parser propio primero.** La mayoría de mensajes ("gasté 12 en almuerzo") se resuelven sin IA: más rápido y sin costo.
- **Aislamiento con Row Level Security.** Cada tabla con datos financieros tiene política por `ledger`. Las
  peticiones web de clientes corren en modo usuario; los workers en modo sistema. El usuario de la base de datos no es
  superusuario, así que la política se aplica siempre (probado en `tests/test_security.py`).
- **El equipo no ve finanzas por defecto.** El panel muestra estado de cuenta, pagos y uso. Ver movimientos requiere
  un acceso temporal aprobado por otro superadmin y queda en la auditoría.
- **Archivos cifrados.** Comprobantes e imágenes se guardan cifrados (Fernet) y en WebP. Los audios no se guardan.
- **Todo tiene costo medido.** Cada llamada a IA y cada mensaje de WhatsApp registra su costo (`UsageEvent`).

## Apps de Django (`osfin/`)

| App | Qué hace |
|---|---|
| `core` | RLS, cifrado, dinero, middleware de seguridad, datos base (categorías, comercios, planes, roles) |
| `accounts` | Usuarios, vinculación de WhatsApp, consentimientos LOPDP, equipo interno y permisos |
| `ledger` | Cuentas, categorías, movimientos, presupuestos, pagos fijos, deudas, cálculos del ciclo |
| `ingestion` | Parser en español, categorizador, lectores de bancos, duplicados, pipeline, webhooks de correo |
| `ai` | Proveedores Groq/Gemini con respaldo, prompts y esquemas de extracción |
| `whatsapp` | Webhook, cliente de Meta, bot conversacional, mensajes salientes |
| `billing` | Planes, suscripción, prueba de 14 días, transferencia con comprobante, PayPhone |
| `ops` | Auditoría, costos, mensajes salientes, tareas programadas |
| `web` | Sitio público y app del usuario |
| `panel` | Panel interno con 2FA |

## Tareas programadas (django-q)

Se crean con `python manage.py setup_schedules` (lo hace el contenedor al arrancar):
alertas de presupuesto, recordatorios de pagos fijos y deudas, resumen diario de capturas automáticas,
ciclo de facturación (prueba, vencimientos, gracia) y purga por retención.
