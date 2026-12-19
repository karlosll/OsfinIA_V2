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

## Sesiones

- **Sesiones en el servidor, no JWT.** La cookie solo lleva un identificador aleatorio de 32 caracteres; los
  datos de la sesión viven en PostgreSQL. Cerrar sesión, bloquear a un usuario o cambiar su clave la invalida
  al instante (un JWT seguiría siendo válido hasta que caduque). La cookie es `HttpOnly` (JavaScript no la puede
  leer), `Secure` (solo HTTPS) y `SameSite=Lax`, y todo formulario lleva token CSRF.
- **Cierre por inactividad:** 30 minutos para clientes y 1 hora para el equipo (`SESSION_IDLE_MINUTES`,
  `STAFF_SESSION_IDLE_MINUTES`). Si la página queda abierta sin uso, se recarga sola y muestra el login, así los
  datos no quedan en una pantalla abandonada. Las consultas automáticas no cuentan como actividad.
- **Máximo absoluto:** 12 horas aunque haya actividad (`SESSION_MAX_HOURS`), y la sesión termina al cerrar el navegador.

## Inyección SQL

Todas las consultas pasan por el ORM de Django, que envía los valores como parámetros separados del SQL.
No hay SQL armado con texto del usuario; el único SQL manual (activar RLS) recibe el id como parámetro.
`tests/test_security.py` intenta entrar con cargas típicas (`' OR '1'='1`, `'; DROP TABLE ...`).

## IDs de la base de datos

Enteros autoincrementales de 64 bits (`BigAutoField`) como clave interna: los índices más compactos y rápidos
para PostgreSQL. Hacia afuera nunca se muestran: las URLs usan IDs opacos (ver arriba). Por eso no hace falta UUID:
UUIDv4 fragmenta los índices por ser aleatorio, y UUIDv7 revela en la URL la fecha de creación de cada registro.

## Ataques de fuerza bruta

| Acción | Límite |
|---|---|
| Login de clientes | 5 fallos por correo y 30 por IP cada 15 minutos. Después, ni la clave correcta entra hasta que pase la ventana. |
| Login del panel | 5 fallos por correo y 10 por IP cada 15 minutos (y luego 2FA, que también limita intentos). |
| Registro | 5 cuentas por IP por hora. |
| Recuperar clave | 3 correos por dirección y 5 por IP por hora; la respuesta es siempre la misma, así no revela si el correo existe. |

Los contadores se guardan en PostgreSQL (tabla `osfin_cache`) con el correo/IP convertido en hash.

## Operaciones atómicas (todo o nada)

PostgreSQL guarda juntos, en una sola transacción, los pasos que no pueden quedar a medias:

| Operación | Qué se protege |
|---|---|
| Registro de cuenta | Usuario, libro, consentimientos y prueba Premium se crean juntos. |
| Vincular WhatsApp | El código se bloquea (`SELECT ... FOR UPDATE`) y se usa una sola vez. |
| Mensaje de WhatsApp | Movimiento, estado de la conversación, uso del plan y respuesta en cola: todo o nada. Si algo falla, el usuario recibe "intenta de nuevo" y no queda un gasto a medias. |
| Registrar un movimiento | Movimiento, aprendizaje de la categoría y alertas de presupuesto (las alertas, después de confirmar). |
| Pago fijo y deuda saldada | Fila bloqueada: un doble clic no registra el pago dos veces. |
| Aprobar o rechazar transferencia | Pago bloqueado, plan activado y auditoría juntos. |
| Confirmación de PayPhone | Pago bloqueado mientras se confirma: recargar la página de retorno no activa el plan dos veces. |
| Renovación automática | Se reserva la suscripción (`FOR UPDATE SKIP LOCKED`) y se deja constancia del intento **antes** de cobrar. Si el proceso muere a mitad del cobro, el pago queda pendiente y bloquea otro cobro durante 3 días hasta revisarlo: nunca se cobra dos veces. |
| Avisos (correo, WhatsApp) | Se envían solo después de confirmar la transacción (`on_commit`). |

Pruebas en `tests/test_atomic.py`.

## Registros (logs)

Caddy no guarda completas las URLs que llevan tokens (enlace de recuperar clave y webhook de notificaciones);
las reemplaza por `[oculto]`. Cookies y cabecera `Authorization` tampoco se registran.

## Si sospechas de una filtración

1. Cambia en `.env` las claves afectadas (`SECRET_KEY`, tokens de Meta/PayPhone, etc.) y reinicia: `docker compose up -d`.
2. Cambiar `SECRET_KEY` cierra todas las sesiones y cambia los IDs opacos de las URLs (los enlaces guardados dejan de servir).
3. **No** cambies `FILE_ENCRYPTION_KEY` ni `FIELD_ENCRYPTION_KEY` sin migrar antes los datos: lo cifrado con la clave vieja no se podría leer.
4. Revisa la auditoría del panel (`/<PANEL_PATH>/auditoria/`).
