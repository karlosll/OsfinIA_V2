# Plantillas de WhatsApp

Meta exige plantillas aprobadas para escribirle a un usuario **fuera de la ventana de 24 h** desde su último
mensaje. Dentro de la ventana, Osfin responde con mensajes normales (gratis hasta 1000 al mes).

Créalas en **WhatsApp Manager → Plantillas de mensajes**, idioma **Español** (`es`), con el **nombre exacto** de la
tabla. Categoría: **Utilidad** (más baratas que Marketing). Los `{{1}}`, `{{2}}`… son los parámetros que Osfin
envía en ese orden. Cuando Meta apruebe una, agrega su nombre a `WHATSAPP_APPROVED_TEMPLATES`.

| Nombre | Texto sugerido | Parámetros |
|---|---|---|
| `alerta_presupuesto` | ⚠️ Llevas {{2}} de tu presupuesto de {{1}}: {{3}} de {{4}}. Revisa tus gastos en Osfin. | categoría, porcentaje, gastado, presupuesto |
| `recordatorio_pago_fijo` | 📅 Recordatorio: tu pago de {{1}} por {{2}} vence el {{3}}. | nombre, monto, fecha |
| `recordatorio_deuda` | 💸 Recordatorio de deuda con {{1}} por {{2}}, vence el {{3}}. | persona, monto, fecha |
| `resumen_diario` | 📊 Hoy registramos {{1}} movimientos automáticos por {{2}} en gastos. Revísalos en Osfin. | cantidad, total |
| `pago_aprobado` | ✅ Recibimos tu pago de {{1}}. Tu plan {{2}} está activo hasta el {{3}}. ¡Gracias! | monto, plan, fecha |
| `pago_rechazado` | No pudimos validar tu pago {{1}}: {{2}}. Puedes subir otro comprobante desde la web. | referencia, motivo |
| `prueba_por_terminar` | Tu prueba Premium de Osfin termina en 3 días. Puedes activarlo desde la web. | — |
| `prueba_terminada` | Tu prueba Premium terminó. Sigues en el plan Free con todos tus datos. | — |
| `plan_vencido` | Tu plan {{1}} venció. Tienes unos días para renovarlo sin perder Premium. | plan |
| `recordatorio_pago` | Te quedan {{1}} días para renovar tu plan Premium de Osfin. | días |
| `plan_expirado` | Tu plan Premium venció y pasaste al plan Free. Tus datos siguen guardados. | — |

Consejos para que Meta las apruebe: sin promociones ni descuentos (eso es Marketing), sin enlaces acortados y con
un ejemplo para cada parámetro.

## Costos de referencia (Ecuador)

- Respuesta de servicio dentro de 24 h: gratis hasta 1000 al mes, luego `WHATSAPP_COST_PER_MESSAGE`.
- Plantilla de utilidad: `WHATSAPP_COST_PER_MESSAGE` (≈ $0.0113). Verifica la tarifa vigente en la página de precios de Meta.
Cada envío queda en el panel con su costo (Métricas → costo variable).

## Probar el bot sin WhatsApp

```bash
python manage.py consola_bot --email ana@ejemplo.com           # conversación interactiva
python manage.py consola_bot --email ana@ejemplo.com -m "gasté 12 en almuerzo"
```
