# Conectar Osfin V2 a producción

Lista de lo que depende de ti, en orden. Cada paso dice qué crear afuera y qué variable poner en `.env`.
Todo lo que está aquí se puede activar después: la app funciona sin las integraciones y cada una se
enciende sola cuando su variable tiene valor. En el panel interno (`/panel/` o la ruta que pongas en `PANEL_PATH`, sección Métricas) ves cuáles
están conectadas.

---

## 1. Servidor (DigitalOcean Droplet)

1. Crea un Droplet **Ubuntu 24.04**, plan **Basic 2 GB / 1 vCPU** (≈ $12/mes) en la región **New York**
   (la más cercana a Ecuador). Con 1 GB funciona para empezar porque el script agrega 2 GB de swap.
2. Agrega tu clave SSH al crearlo. Activa **Backups** del Droplet si quieres una capa extra.
3. Entra como root y prepara el servidor:
   ```bash
   ssh root@IP_DEL_DROPLET
   curl -fsSL https://raw.githubusercontent.com/karlosll/OsfinIA_V2/main/scripts/provision_droplet.sh -o p.sh && bash p.sh
   ```
   Instala Docker, firewall (solo 22/80/443), swap, actualizaciones automáticas y el usuario `osfin`.
   *Si el repositorio es privado, copia el script con `scp` en lugar de `curl`.*
4. Como usuario `osfin`, clona el repositorio (para un repo privado crea una *deploy key* de solo lectura
   en GitHub → Settings → Deploy keys):
   ```bash
   ssh osfin@IP_DEL_DROPLET
   git clone git@github.com:karlosll/OsfinIA_V2.git ~/osfin && cd ~/osfin
   cp .env.example .env && nano .env
   ```
5. Completa como mínimo: `DOMAIN`, `ACME_EMAIL`, `SITE_URL`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`,
   `SECRET_KEY`, `FILE_ENCRYPTION_KEY`, `FIELD_ENCRYPTION_KEY`, `POSTGRES_SUPERUSER_PASSWORD`,
   `APP_DB_PASSWORD`, `BACKUP_PASSPHRASE`. Los comandos para generar las claves están en `.env.example`.
   **Guarda `FILE_ENCRYPTION_KEY`, `FIELD_ENCRYPTION_KEY` y `BACKUP_PASSPHRASE` en tu gestor de contraseñas:**
   sin ellas no se pueden leer los comprobantes ni los respaldos.
6. Levanta todo y crea tu usuario del panel:
   ```bash
   docker compose up -d --build
   docker compose exec web python manage.py crear_superadmin
   ```
   Entra a `https://tudominio.com/panel/` (o a tu `PANEL_PATH`), escanea el código QR con Google Authenticator o Authy (2FA obligatorio).
7. Respaldos diarios: `crontab -e` y agrega
   `30 3 * * * /home/osfin/osfin/scripts/backup.sh >> /home/osfin/backup.log 2>&1`.
   Para copia fuera del servidor crea un Space en DigitalOcean, instala `aws` (`sudo apt install awscli`),
   configura sus llaves con `aws configure` y llena `BACKUP_S3_URI` y `BACKUP_S3_ENDPOINT`.
8. Actualizaciones: `./scripts/deploy.sh` en el servidor, o desde GitHub → Actions → **Deploy** después de
   cargar los secretos `DROPLET_HOST`, `DROPLET_USER` (`osfin`) y `DROPLET_SSH_KEY`.

## 2. Dominio y DNS (Cloudflare recomendado)

| Tipo | Nombre | Valor | Proxy |
|------|--------|-------|-------|
| A | `@` | IP del Droplet | **DNS only** (nube gris) al inicio |
| A | `www` | IP del Droplet | DNS only |

Caddy obtiene el certificado HTTPS solo. Si luego activas el proxy naranja de Cloudflare, pon SSL/TLS en
**Full (strict)**.

## 3. Correo saliente (Resend)

1. Crea cuenta en resend.com → **Domains** → agrega `tudominio.com` y copia los registros DNS (SPF, DKIM) en Cloudflare.
2. **API Keys** → crea una con permiso *Sending*.
3. `.env`: `EMAIL_HOST_PASSWORD=<api key>`, `DEFAULT_FROM_EMAIL=Osfin <no-responder@tudominio.com>`.
4. Prueba: "¿Olvidaste tu contraseña?" en `/ingresar/`.

## 4. WhatsApp (Meta Cloud API)

1. developers.facebook.com → **Crear app** → tipo *Business* → agrega el producto **WhatsApp**.
2. En **Business Manager** verifica tu empresa (necesario para salir del modo prueba y subir el límite de mensajes).
3. WhatsApp → **Configuración de la API**: agrega y verifica el número del bot (no puede estar usado en la app de
   WhatsApp normal). Copia el **Phone number ID** → `WHATSAPP_PHONE_NUMBER_ID`.
4. Token permanente: Business Settings → **Usuarios del sistema** → crea uno *Admin* → asígnale la app y la cuenta
   de WhatsApp → **Generar token** con permisos `whatsapp_business_messaging` y `whatsapp_business_management`
   → `WHATSAPP_ACCESS_TOKEN`.
5. App → Configuración → Básica → **Clave secreta de la app** → `WHATSAPP_APP_SECRET`.
6. Inventa un texto largo → `WHATSAPP_VERIFY_TOKEN`. Pon `WHATSAPP_BOT_NUMBER=5939XXXXXXXX` y `WHATSAPP_ENABLED=true`.
   Reinicia: `docker compose up -d`.
7. WhatsApp → **Configuración** → Webhook:
   - URL de devolución de llamada: `https://tudominio.com/webhooks/whatsapp/`
   - Token de verificación: el mismo `WHATSAPP_VERIFY_TOKEN`
   - Suscríbete al campo **messages**.
8. Plantillas: crea en WhatsApp Manager las de `docs/WHATSAPP.md`. Cuando Meta las apruebe, agrega sus nombres a
   `WHATSAPP_APPROVED_TEMPLATES` (separadas por coma). Mientras no estén aprobadas, los avisos fuera de la ventana de
   24 h salen por correo.
9. Prueba: en `/app/whatsapp/` genera el código y envíalo al bot.

## 5. PayPhone

1. Regístrate como comercio en payphone.app → **PayPhone Developer** → crea una aplicación tipo **WEB**.
2. Copia el **Token** → `PAYPHONE_TOKEN` y el **StoreId** → `PAYPHONE_STORE_ID`.
3. En la configuración de la aplicación registra:
   - Dominio web: `https://tudominio.com`
   - URL de respuesta: `https://tudominio.com/pagos/payphone/retorno/`
   - URL de cancelación: `https://tudominio.com/pagos/payphone/cancelado/`
4. `.env`: `PAYPHONE_ENABLED=true`. Reinicia.
5. **Verifica con una compra real de $1** (crea un plan de prueba de $1 en `/panel/planes/` o baja el precio un rato):
   - Se redirige a PayPhone y, al pagar, vuelve a `/app/plan/` con "Pago aprobado".
   - En `/panel/pagos/?status=approved` aparece el pago con su ID de PayPhone.
   - Revisa en los logs (`docker compose logs web | grep -i payphone`) que no haya errores.
   Lo que se debe confirmar contra la documentación privada de PayPhone (el servidor de desarrollo no tenía acceso):
   el endpoint `POST /api/button/V2/Confirm` con `{id, clientTxId}`, que `statusCode = 3` es aprobado y que
   `amount` llega en centavos. Si algo difiere, se ajusta en `osfin/billing/payphone.py` (un solo archivo).
6. **Renovación automática (opcional, después):** pide a PayPhone habilitar *tokenización*. Te entregan la
   especificación del cobro con token; se implementa en `PayPhoneClient.charge_token` y se activa con
   `PAYPHONE_TOKENIZATION_ENABLED=true`. Mientras tanto, los usuarios renuevan con un clic o por transferencia.

## 6. Transferencia bancaria

Llena `TRANSFER_*` en `.env` con la cuenta donde recibirás los pagos. Los comprobantes llegan a `/panel/pagos/`,
cifrados. El usuario recibe 48 h de Premium provisional mientras alguien del equipo aprueba.

## 7. Inteligencia artificial

- **Groq** (texto y notas de voz): console.groq.com → API Keys → `GROQ_API_KEY`.
- **Gemini** (fotos de comprobantes y respaldo): aistudio.google.com → Get API key → `GEMINI_API_KEY`.
  Activa la facturación en Google Cloud para no tener límites del nivel gratuito y para que Google no use los datos.
Sin claves, el bot funciona igual con el parser propio (texto) y avisa que audio/foto no están disponibles.

## 8. Captura automática por correo (Premium)

1. En Cloudflare: **Email** → **Email Routing** → activa para `tudominio.com` y agrega el subdominio, ej.
   `in.tudominio.com` (Cloudflare crea los registros MX).
2. **Workers & Pages** → Create Worker → pega `deploy/cloudflare-email-worker.js`.
   Variables: `OSFIN_URL=https://tudominio.com/webhooks/correo/` y `OSFIN_SECRET` (tipo *Secret*) con un texto largo.
3. Email Routing → **Routing rules** → *Catch-all* del subdominio → **Send to a Worker** → el Worker.
4. `.env`: `INBOUND_EMAIL_DOMAIN=in.tudominio.com`, `INBOUND_EMAIL_SECRET=` el mismo `OSFIN_SECRET`. Reinicia.
5. Cada usuario ve su dirección en `/app/integraciones/` con las instrucciones para Gmail.
6. **Pendiente:** reenvía a tu dirección correos reales de consumos de Pichincha, Guayaquil, Produbanco y Pacífico y
   compártelos (sin datos sensibles) para ajustar `osfin/ingestion/bank_parsers.py`. Ver `docs/BANCOS.md`.

## 9. Monitoreo

- **Sentry** (errores): sentry.io → proyecto Django → `SENTRY_DSN`.
- **UptimeRobot** (caídas): monitor HTTP a `https://tudominio.com/salud/` cada 5 min.

## 10. Buscadores (Google y Bing)

La web ya trae lo técnico: título y descripción con "Osfin IA" y "asistente financiero", datos estructurados
(organización, aplicación, precios y preguntas frecuentes), imagen para compartir, `robots.txt` y `sitemap.xml`.
Las áreas privadas (`/app/`, panel, pagos) llevan `noindex`. Lo que falta depende de ti:

1. Entra a [Google Search Console](https://search.google.com/search-console), agrega la propiedad
   `https://tudominio.com` y elige verificación por **etiqueta HTML**. Copia solo el valor de `content="..."`
   en `GOOGLE_SITE_VERIFICATION` del `.env` y reinicia (`docker compose up -d`). Pulsa **Verificar**.
2. En Search Console → **Sitemaps**, envía `sitemap.xml`.
3. Haz lo mismo en [Bing Webmaster Tools](https://www.bing.com/webmasters) con `BING_SITE_VERIFICATION`
   (o impórtalo desde Search Console). Bing también alimenta a ChatGPT y Copilot.
4. Comprueba los datos estructurados con la [prueba de resultados enriquecidos](https://search.google.com/test/rich-results).
5. Opcional: crea un perfil en Google Business y redes (Instagram, TikTok, LinkedIn) con el mismo nombre
   "Osfin IA" y enlace a la web; ayuda a que Google reconozca la marca.

Medición (opcional): pon tu ID de Google Analytics 4 en `ANALYTICS_GA4_ID`. Solo se carga en páginas públicas y
solo si el visitante acepta las cookies de medición en el aviso.

## 11. Legal (antes de abrir al público)

- `templates/public/terminos.html` y `templates/public/privacidad.html` son borradores: deben revisarse con un
  abogado (LOPDP Ecuador). Completa razón social, RUC, dirección y correo del responsable de datos.
- Al publicar una versión nueva, cambia `LEGAL_VERSION` en `osfin/accounts/services.py` para registrar el consentimiento.
- Facturación electrónica SRI: no está incluida. Usa un emisor externo (ej. Datil, Contífico) con los pagos aprobados
  del panel, o pídelo como siguiente fase.

## Checklist final

- [ ] `https://tudominio.com` carga con candado y `/salud/` responde `{"ok": true}`
- [ ] Registro, ingreso y recuperación de contraseña funcionan (llega el correo)
- [ ] Panel con 2FA, superadmin creado
- [ ] WhatsApp vinculado y registra "gasté 5 en café"
- [ ] Pago de prueba con PayPhone aprobado y Premium activo
- [ ] Transferencia: comprobante subido y aprobado en el panel
- [ ] Respaldo manual `./scripts/backup.sh` creado y restaurado una vez en otra máquina
- [ ] Search Console verificado y `sitemap.xml` enviado
- [ ] Textos legales revisados por el abogado (incluida la política de cookies)
