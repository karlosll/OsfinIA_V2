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
- **Seguridad:** PostgreSQL con Row Level Security, archivos cifrados, 2FA del equipo, CSP, firmas HMAC en webhooks,
  IDs opacos en las URLs y límite de intentos de login. Detalle en [docs/SEGURIDAD.md](docs/SEGURIDAD.md).

## Cómo probarlo en tu computadora

Requisitos: Python 3.12 o superior, Node 22 y Docker (solo para la base de datos). No necesitas ninguna clave
de WhatsApp, PayPhone ni IA: sin ellas todo funciona con el parser propio y los pagos se prueban por transferencia.

### 1. Instalar y arrancar

```bash
git clone https://github.com/karlosll/OsfinIA_V2.git && cd OsfinIA_V2
docker compose -f docker-compose.dev.yml up -d        # PostgreSQL 16 con el usuario 'osfin'
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
npm install && npm run vendor && npm run build:css
cat > .env <<'EOF'
DEBUG=true
SECRET_KEY=dev-local
DATABASE_URL=postgres://osfin:osfin@localhost:5432/osfin
Q_SYNC=true
EOF
python manage.py migrate                # crea tablas, seguridad por usuario y datos base
python manage.py crear_superadmin       # tu usuario del panel interno
python manage.py runserver
```

Con `Q_SYNC=true` las tareas (alertas, procesamiento) se ejecutan al instante, sin worker aparte.

### 2. Recorrido de prueba (unos 10 minutos)

| # | Qué hacer | Qué deberías ver |
|---|---|---|
| 1 | Abre http://localhost:8000 y crea una cuenta en **Crear cuenta gratis** | Entras al dashboard con prueba Premium de 14 días |
| 2 | **Configuración** → ingreso mensual `900`, día de pago `1`, ahorro `10` | El dashboard muestra "Puedes gastar hoy" |
| 3 | En **Registro rápido** escribe `gasté 12.50 en almuerzo` | Se registra en "Comida y restaurantes" y baja el monto de hoy |
| 4 | Escribe `voy a comprar zapatos de 60` | Pide confirmar antes de registrar (compra futura) |
| 5 | **Movimientos** → busca `almuerzo`, edita uno y cambia su categoría | Filtra al escribir; Osfin aprende la categoría |
| 6 | **Presupuestos** → crea uno total de `100` y registra gastos hasta pasar 80 % | La barra cambia a ámbar y luego a coral |
| 7 | **Pagos fijos** y **Quién me debe** → agrega uno de cada uno | "Reservado" del dashboard incluye el pago fijo |
| 8 | **Mi plan** → Premium mensual → sube cualquier imagen como comprobante | Pago "En revisión" y 48 h de Premium provisional |
| 9 | Abre http://localhost:8000/panel/ con tu superadmin y escanea el QR con Google Authenticator | Entras al panel con 2FA |
| 10 | Panel → **Pagos** → abre el pago → **Aprobar** | En la app, "Mi plan" queda Activa hasta dentro de un mes (más los días de prueba) |
| 11 | **Privacidad** → Descargar mis datos | Se descarga un JSON con todo lo tuyo |

### 3. Probar el bot de WhatsApp sin Meta

```bash
python manage.py consola_bot --email tu@correo.com
```

Simula un número vinculado a tu cuenta. Prueba: `hola`, `gasté 8,50 en taxi`, `me pagaron 900`,
`cuánto puedo gastar hoy`, `voy a comprar audífonos de 40` → `sí`, `resumen`, `presupuestos`, `deshacer`, `plan`.
Lo que registres aparece en la web al instante.

### 4. Pruebas automáticas

```bash
pytest       # 127 pruebas: parser, cálculos y exactitud del dinero, aislamiento entre usuarios (RLS), webhooks, bot, pagos, pantallas
ruff check .
```

Las pruebas necesitan PostgreSQL encendido: la de aislamiento comprueba que un usuario no puede ver ni escribir
datos de otro usando la seguridad real de la base de datos. GitHub las ejecuta en cada push (pestaña **Actions**).

Para ver la exactitud del dinero con tus propios ojos (float vs NUMERIC vs centavos, con un millón de montos):
`python scripts/prueba_dinero.py`

`tests/test_query_counts.py` vigila el problema N+1: cada pantalla y cada mensaje del bot deben hacer el mismo
número de consultas con 3 registros que con 30. Si un cambio agrega una consulta por fila, la prueba falla.

### Rendimiento medido

Medido con 500 usuarios y 150 000 movimientos, con la web y PostgreSQL limitados a 2 CPUs (como un Droplet de 2 vCPU).
"Usuarios" aquí son clientes que hacen clic sin pausa; personas reales que leen entre clics son muchas más.

| Usuarios a la vez | Web: tiempo típico (p50) | Web: 95 % por debajo de | Bot sin la red de Meta (p50) |
|---|---|---|---|
| 1  | 11–22 ms   | —          | 24 ms  |
| 10 | 29–67 ms   | ~170 ms    | 169 ms |
| 25 | 83–254 ms  | ~330 ms    | 321 ms |
| 50 | 244–311 ms | ~820 ms    | 747 ms |

Sin errores en ningún nivel. El límite es la CPU (~140 páginas por segundo), no consultas lentas.

Ráfagas de WhatsApp por la cola real, con Meta simulado tardando 300 ms por envío (`Q_WORKERS=6`):
50 mensajes a la vez → todos respondidos en 3.9 s; 100 a la vez → 6.8 s (con 2 trabajadores eran 8.9 s y 17.8 s).
En producción se suma la latencia real de Meta y, si se usa, la de la IA (0.5–2 s por mensaje).

### 5. Probar con el servidor completo (opcional)

`docker compose up -d --build` con un `.env` copiado de `.env.example` levanta lo mismo que en producción
(Caddy, web, worker y PostgreSQL). En local usa `DOMAIN=localhost`.

## Pendiente

### Depende de ti (cuentas y datos externos)

Paso a paso en [docs/CONECTAR.md](docs/CONECTAR.md). Cada integración se activa sola al poner su valor en `.env`.

- [ ] **Droplet de DigitalOcean** (Ubuntu 24.04, 2 GB) y ejecutar `scripts/provision_droplet.sh`
- [ ] **Dominio** apuntado a la IP del Droplet (el HTTPS lo saca Caddy solo)
- [ ] **Correo saliente**: cuenta en Resend y verificar el dominio
- [ ] **WhatsApp**: app en Meta, número del bot, token permanente, webhook y aprobar las 11 plantillas de
      [docs/WHATSAPP.md](docs/WHATSAPP.md); verificar el negocio en Business Manager
- [ ] **PayPhone**: Token y StoreId, registrar las URL de retorno y cancelación, y hacer un pago real de $1
- [ ] **Cuenta bancaria** para transferencias (`TRANSFER_*`)
- [ ] **Claves de IA**: Groq (texto y audio) y Gemini (fotos de comprobantes)
- [ ] **Respaldos**: programar `scripts/backup.sh` en cron y, si quieres, un Space para copia externa
- [ ] **Guardar** `FILE_ENCRYPTION_KEY`, `FIELD_ENCRYPTION_KEY` y `BACKUP_PASSPHRASE` en un gestor de contraseñas
- [ ] Opcional: Cloudflare Email Worker para captura de correos del banco, Sentry y UptimeRobot

### Por verificar o completar en el código

- [ ] **Confirmación de PayPhone**: implementada según su API conocida pero sin acceso a su documentación desde el
      entorno de desarrollo. Confirmar con el pago de $1 que `statusCode = 3` es aprobado y que `amount` llega en
      centavos. Si difiere, se ajusta solo `osfin/billing/payphone.py`.
- [ ] **Renovación automática con tarjeta**: espera que PayPhone apruebe la tokenización y entregue la especificación
      (`PayPhoneClient.charge_token`). Mientras tanto se renueva con un clic o por transferencia.
- [ ] **Lectura de correos de bancos**: los perfiles de Pichincha, Guayaquil, Produbanco y Pacífico usan formatos
      genéricos. Hacen falta 3 a 5 correos reales por banco (sin datos sensibles) para ajustarlos — ver
      [docs/BANCOS.md](docs/BANCOS.md).
- [ ] **Imagen de Docker**: no se pudo construir en el entorno de desarrollo; la valida el flujo de CI en GitHub.
- [ ] **Textos legales**: términos y privacidad son borradores; revisión de abogado (LOPDP) y completar razón social,
      RUC y contacto del responsable de datos.
- [ ] **Facturación electrónica SRI**: no incluida (emisor externo o siguiente fase).

### Limitaciones conocidas

- Montos dichos como en Ecuador funcionan en cifras o palabras ("un dólar con cinco centavos", "veinte con cincuenta",
  "dos dólares y cincuenta", "cincuenta centavos"). Con "con" seguido de una sola cifra se asume decena de centavos:
  "3 con 5" = $3.50 (como 3,5); si se quiere $3.05, decir "3 con 5 centavos" o "3.05".
- Audio y fotos de comprobantes requieren las claves de IA; sin ellas el bot lo avisa al usuario.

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
- [docs/SEGURIDAD.md](docs/SEGURIDAD.md) — qué se ve desde el navegador, aislamiento entre usuarios y cifrado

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
