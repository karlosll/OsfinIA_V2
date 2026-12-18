# Lectura de correos y notificaciones de bancos

`osfin/ingestion/bank_parsers.py` tiene perfiles para **Pichincha, Guayaquil, Produbanco y Pacífico**:
cómo reconocer al remitente y patrones para monto, comercio, últimos 4 dígitos, fecha y referencia.
Están escritos con formatos genéricos porque **todavía no tenemos correos reales**.

## Qué se necesita

Por cada banco, 3 a 5 correos reales de: consumo con tarjeta de crédito, consumo con débito, transferencia enviada
y transferencia recibida. Para cada uno:

1. Reenvíalo a tu dirección de captura (`/app/integraciones/`) o copia el texto.
2. Borra o cambia nombres, números de cuenta y saldos (deja el formato igual).
3. Guárdalo como `tests/fixtures/bancos/<banco>_<tipo>.txt` y agrega un caso en `tests/test_inbound.py`.

## Cómo se procesa

1. El correo llega (Cloudflare Worker o MacroDroid) y se guarda como entrada cruda (se borra a los 30 días).
2. El perfil del banco extrae los datos. Si falta el monto o algo no cuadra, la IA lee el texto como respaldo.
3. Se busca un duplicado (misma referencia, o mismo monto en minutos cercanos) para no registrar dos veces lo que el
   usuario ya anotó por WhatsApp.
4. Se registra y, al final del día, el usuario recibe un resumen para corregir lo que haga falta.
