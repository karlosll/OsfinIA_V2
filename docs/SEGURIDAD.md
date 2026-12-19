# Seguridad y privacidad

Qué protege a los datos de cada usuario, qué se ve desde el navegador y qué está cifrado.
Las pruebas que lo comprueban están en `tests/test_security.py` y corren en cada push.

## Lo que se ve desde el navegador

| Qué | Cómo está |
|---|---|
| Claves y secretos | Viven solo en el `.env` del servidor. Ninguna página, JS o CSS los contiene (hay una prueba que lo verifica). |
| Código JavaScript | Un solo archivo (`static/js/app.js`) para copiar textos, confirmar acciones y CSRF. No tiene URLs internas ni claves. |
| IDs en las URLs | Opacos: `/app/movimientos/4kQ9xZb2LmT/` en lugar de `/app/movimientos/9828/`. No revelan cuántos registros hay ni permiten probar números vecinos. El número viejo da 404. |
| Registro de otro usuario | Aunque alguien tenga la URL exacta, la vista responde 404 y PostgreSQL tampoco se la entrega (doble barrera, ver abajo). |
| Caché del navegador | Las páginas con sesión iniciada llevan `Cache-Control: no-store`: no quedan guardadas en disco ni se ven con "Atrás" tras cerrar sesión en un equipo compartido. |
| Terceros | La tipografía se sirve desde nuestro servidor. Google u otros no reciben la IP ni qué página visita cada usuario. La única excepción es PayPhone, y solo en la pantalla de pago. |
| Panel interno | Ruta configurable con `PANEL_PATH`; además exige contraseña y 2FA (Google Authenticator). |
| Enlace de recuperar clave | Caduca, sirve una sola vez y Django lo saca de la URL al abrirlo. `Referrer-Policy: same-origin` evita que viaje a otros sitios. |

Cabeceras en todas las respuestas: `Content-Security-Policy` (solo scripts propios), `X-Frame-Options: DENY`,
`X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `Permissions-Policy` (sin cámara, micrófono
ni ubicación) y HSTS en producción.

## Aislamiento de los datos de cada usuario

Dos barreras independientes:

1. **La aplicación**: toda consulta de un cliente filtra por su libro (`ledger`) o por su usuario.
2. **PostgreSQL con Row Level Security**: en cada petición de un cliente la base de datos queda en "modo usuario"
   y solo entrega sus filas, aunque una vista olvidara filtrar. La aplicación se conecta con un rol sin
   privilegios de superusuario ni `BYPASSRLS` (`deploy/postgres-init.sh`), así que no puede saltarse estas reglas.

Tablas protegidas por RLS: movimientos, cuentas, presupuestos y sus alertas, pagos fijos, deudas, ingresos,
categorías propias, reglas de comercios, mensajes y archivos recibidos, libros y miembros, teléfonos vinculados,
consentimientos, pagos, suscripciones, solicitudes de soporte, mensajes enviados, uso del bot y estado de la
conversación de WhatsApp.

El equipo interno no ve las finanzas de un usuario por defecto: necesita un acceso temporal, con motivo,
aprobado por otra persona con permiso para hacerlo, y cada vista queda en la auditoría.

## Cifrado

| Dato | Protección |
|---|---|
| Tráfico | HTTPS obligatorio (Caddy con Let's Encrypt), HSTS, cookies `Secure` y `HttpOnly`. |
| Contraseñas | Argon2 (no se pueden descifrar; solo comparar). |
| Comprobantes, fotos y audios | Cifrados en disco con Fernet (AES + HMAC) usando `FILE_ENCRYPTION_KEY`. |
| Token de tarjeta de PayPhone | Cifrado en la base con `FIELD_ENCRYPTION_KEY`. |
| Respaldos | `pg_dump` cifrado con AES-256 (`BACKUP_PASSPHRASE`) antes de salir del servidor. |
| Movimientos (montos, descripciones) | En claro dentro de PostgreSQL para poder sumar y filtrar; protegidos por RLS, por el rol sin privilegios y porque la base no se expone a internet. |

## Ataques de fuerza bruta

| Acción | Límite |
|---|---|
| Login de clientes | 5 fallos por correo y 30 por IP cada 15 minutos. Después, ni la clave correcta entra hasta que pase la ventana. |
| Login del panel | 5 fallos por correo y 10 por IP cada 15 minutos (y luego 2FA, que también limita intentos). |
| Registro | 5 cuentas por IP por hora. |
| Recuperar clave | 3 correos por dirección y 5 por IP por hora; la respuesta es siempre la misma, así no revela si el correo existe. |

Los contadores se guardan en PostgreSQL (tabla `osfin_cache`) con el correo/IP convertido en hash.

## Registros (logs)

Caddy no guarda completas las URLs que llevan tokens (enlace de recuperar clave y webhook de notificaciones);
las reemplaza por `[oculto]`. Cookies y cabecera `Authorization` tampoco se registran.

## Si sospechas de una filtración

1. Cambia en `.env` las claves afectadas (`SECRET_KEY`, tokens de Meta/PayPhone, etc.) y reinicia: `docker compose up -d`.
2. Cambiar `SECRET_KEY` cierra todas las sesiones y cambia los IDs opacos de las URLs (los enlaces guardados dejan de servir).
3. **No** cambies `FILE_ENCRYPTION_KEY` ni `FIELD_ENCRYPTION_KEY` sin migrar antes los datos: lo cifrado con la clave vieja no se podría leer.
4. Revisa la auditoría del panel (`/<PANEL_PATH>/auditoria/`).
