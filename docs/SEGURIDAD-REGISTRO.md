# Seguridad del registro y del ingreso (deploy-planes-21)

Tres reglas. No necesitan SQL ni variables nuevas.

## 1. Un DNI de `ADMIN_DNI` no se crea ni se activa por la puerta pública

El registro con DNI no puede comprobar que el DNI sea de quien lo escribe (RENIEC solo confirma que
existe). Por eso, quien registrara primero un DNI que está en `ADMIN_DNI` sería administrador.

- `/api/id/dni` (primer paso de la pantalla `/registro`), `/api/id/registro` y `/api/id/activar`
  rechazan esos DNI con un mensaje que no dice por qué:
  «No pudimos completar tu registro. Escríbenos al 967 317 946.»
- Si el administrador **ya tiene cuenta**, se le responde como a cualquiera («ya tienes cuenta»):
  ingresa con su DNI y su clave, como siempre.
- Cada rechazo deja una línea en los logs: `identidad: se rechazo un DNI reservado en …` (sin el DNI).

### Cómo se crea un administrador

No hay panel ni script para eso: un administrador es una cuenta común cuyo DNI está en `ADMIN_DNI`.
El orden es lo que importa:

1. La persona crea su cuenta en `/registro`, como cualquiera, **antes** de que su DNI esté en `ADMIN_DNI`.
2. Comprueba que entra con su DNI y su clave.
3. Recién entonces se agrega su DNI a `ADMIN_DNI` en Railway (servicio del Club → Variables → Deploy).

Si un DNI ya está en `ADMIN_DNI` y todavía no tiene cuenta (o la tiene «por activar»): quítalo de la
variable, crea o activa la cuenta, y vuelve a ponerlo.

Para quitar a un administrador: borra su DNI de `ADMIN_DNI`. Su cuenta queda como la de cualquier socio.

## 2. Tope de intentos (app/intentos.py)

| Puerta | Qué cuenta | Tope en 15 minutos |
|---|---|---|
| `/api/id/registro` | todos los intentos | 5 por DNI · 30 por IP |
| `/api/club/reingresar` (RUC + correo) | solo los fallidos | 5 por RUC · 10 por IP |

Al llegar al tope responde 429 con «Hiciste varios intentos seguidos. Espera 15 minutos y vuelve a
intentarlo, o escríbenos al 967 317 946.», sin procesar nada más (ni consulta a RENIEC). El reingreso
no tiene DNI: su documento es el RUC. En el registro el tope por IP es más alto porque varias personas
pueden registrarse a la vez desde una misma red (un evento, una oficina).

La cuenta vive en la memoria del servidor: se reinicia con cada despliegue y cada réplica lleva la
suya (hoy el Club corre en un solo proceso). El ingreso con DNI y clave ya tenía su tope (5 fallos
por DNI o por IP, en la tabla `login_intentos`) y sigue igual.

## 3. La IP de la persona (app/red.py)

Antes se tomaba el primer valor de `X-Forwarded-For`, que cualquiera puede inventar: cambiándolo en
cada pedido se saltaban todos los topes por IP (ingreso, activación, Verificador, API).

- Railway documenta `X-Real-IP` como la IP de quien se conecta a su borde. Esa es la que vale.
- El Club pasa por Cloudflare: cuando `X-Real-IP` es de Cloudflare (rangos publicados), la IP de la
  persona es `CF-Connecting-IP`. Si el pedido no vino de Cloudflare, esa cabecera se ignora.
- `X-Forwarded-For` no se lee nunca.
- Si no hay una IP confiable, los topes por IP no se aplican (para no frenar a todos juntos); los
  topes por DNI y por RUC siguen.

### Comprobación después de desplegar (una sola vez)

1. Entra al Club desde tu celular con datos móviles, con una clave equivocada a propósito.
2. En PGAdmin: `SELECT host(ip), creado_en FROM login_intentos ORDER BY id DESC LIMIT 3;`
3. Debe salir la IP pública de tu celular (la que muestra cualquier página «cuál es mi IP»).
   - Si sale una IP de Cloudflare (104.x, 172.64–71.x, 162.158.x…): falta un rango en `app/red.py`.
   - Si sale vacío: Railway no está entregando `X-Real-IP`; los topes por IP no están actuando.
4. Prueba de que no se puede inventar (PowerShell; debe responder 401):
   ```powershell
   try { Invoke-WebRequest -Method Post "https://club.perusistemas.pro/api/id/ingresar" -ContentType "application/json" `
     -Headers @{"X-Real-IP"="203.0.113.77"; "X-Forwarded-For"="203.0.113.77"; "CF-Connecting-IP"="203.0.113.77"} `
     -Body '{"dni":"99999999","clave":"equivocada"}' -UseBasicParsing } catch { $_.Exception.Response.StatusCode.value__ }
   ```
   Repite la consulta del paso 2: la última fila **no** debe ser `203.0.113.77`. Si lo es, alguna de
   esas cabeceras llega intacta desde fuera y hay que revisarlo antes de confiar en los topes por IP.

Los rangos de Cloudflare cambian muy rara vez (https://www.cloudflare.com/ips/). Si agregan uno,
se suma a la lista `CLOUDFLARE` de `app/red.py`.
