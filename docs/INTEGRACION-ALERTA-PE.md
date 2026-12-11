# Integración Club de Contadores ↔ alerta.pe

El plan del Club fija cuántos RUC (clientes del buzón) puede vigilar el estudio del socio en alerta.pe.
Código: `app/alerta.py` (Club) y `cupos.py` + `webapp/routers/club_cupo.py` (alerta.pe).

- Rama del Club: `alerta-integracion` (para subir: `deploy-planes-18`).
- Ramas de alerta.pe: `feat/club-cupo` (sobre `feat/scrape-subproceso`) y `feat/club-cupo-main`
  (los mismos commits sobre `origin/main`, sin los 2 commits del worker).

## Cómo funciona, en corto

1. alerta.pe guarda el cupo y sus fechas y los aplica sola. El Club solo avisa cuando algo cambia.
2. El socio pulsa «Abrir mi buzón en alerta.pe» en `/mi-plan`. El Club crea un código de un solo uso
   (15 minutos) y lo manda a alerta.pe. Allá entra o se registra con **su mismo DNI** y confirma.
   alerta.pe canjea el código contra el Club; el Club lo acepta solo si el DNI coincide.
3. Desde ahí, cada vez que el plan se activa, renueva o anula, el Club avisa el cupo nuevo
   (cola con reintentos). Una vez al día reenvía el estado de todos.
4. Si la cartera supera el cupo, alerta.pe pausa los RUC sobrantes: no los lee, pero conserva sus
   datos y alertas. Se conservan primero los que el dueño marque «Mantener» y luego los más antiguos.
   Al subir el cupo se reactivan solos.

## Variables de entorno

| Variable | Dónde | Valor | Para qué |
|---|---|---|---|
| `CLUB_ALERTA_KEY` | Club, alerta.pe web | la misma llave en los dos | Firma de los pedidos. **Sin ella todo está apagado** (endpoints en 404, sin botón). |
| `CLUB_ALERTA_KEY_ANTERIOR` | Club, alerta.pe web | la llave vieja | Solo mientras se rota la llave. |
| `PAUSA_CUPO_ACTIVA` | alerta.pe **web y worker** | `0` (defecto) o `1` | `0` = modo sombra: registra qué pausaría, sin pausar. `1` = pausa de verdad. |
| `TRIAL_DIAS` | alerta.pe web | `15` (defecto) | Días de prueba del contador nuevo. |
| `CUPO_PRUEBA_RUCS` | alerta.pe web y worker | `50` (defecto) | RUC durante la prueba. |
| `TRIAL_AVISO_DIAS` | alerta.pe web y worker | `3` (defecto) | Aviso antes del fin de la prueba. |
| `CUPO_BORRAR_CLAVE_DIAS` | alerta.pe worker | `90` (defecto) | Días de pausa tras los que se borra la Clave SOL guardada. |
| `CUPO_AVISO_CLAVE_DIAS` | alerta.pe worker | `7` (defecto) | Aviso previo a ese borrado. |
| `CLUB_BASE_URL` | alerta.pe web | `https://club.perusistemas.pro` (defecto) | Dónde canjea el código. |
| `ALERTA_BASE_URL` | Club | `https://alerta.pe` (defecto) | A dónde avisa el Club. |

Las que dicen «defecto» no hace falta crearlas.

## Generar `CLUB_ALERTA_KEY` sin mostrarla

En PowerShell (no imprime nada: la llave va directo al portapapeles):

```powershell
$b = New-Object byte[] 48
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
Set-Clipboard -Value ([Convert]::ToBase64String($b).TrimEnd('=').Replace('+','-').Replace('/','_'))
Remove-Variable b
```

1. Corre esas cuatro líneas. No se ve nada en pantalla: es lo esperado.
2. Pega la llave (Ctrl+V) en el campo de valor de la variable, en Railway, en los dos servicios
   (pasos 4 de abajo). Railway la muestra tapada.
3. Al terminar, limpia el portapapeles: `Set-Clipboard -Value " "`. Si usas el historial del
   portapapeles de Windows (Win+V), ábrelo y borra esa entrada.

No la escribas en un archivo, en el chat, ni como argumento de un comando (quedaría en el historial).
El código nunca la escribe en logs. Debe tener 32 caracteres o más: una más corta se ignora.

## Despliegue, paso a paso

Cada paso se puede dejar ahí varios días: ninguno cambia nada para los usuarios hasta el paso 8.

### 1. Migración de alerta.pe
Agrega columnas vacías y la tabla `cupo_eventos`. No modifica ninguna fila.

1. Abre una terminal en `C:\alertape-repo` con la rama que vas a desplegar.
2. Mira qué haría, sin escribir: `railway run -s alertape-web python migrar_club_cupo.py --ver`
   (`railway run` usa las variables del servicio sin mostrarlas; si la carpeta no está vinculada,
   antes: `railway link` y elige el proyecto ALERTAS.PE).
3. Aplica: `railway run -s alertape-web python migrar_club_cupo.py`
4. Debe terminar con: `OK. Estudios gestionados: 0 · RUC pausados por cupo: 0`.

Va **antes** del deploy: el código nuevo lee esas columnas.

### 2. Deploy de alerta.pe, sin `CLUB_ALERTA_KEY`
1. Sube la rama: `git push origin feat/club-cupo-main` (solo la integración) o `feat/club-cupo`
   (con los 2 commits del worker).
2. En GitHub (Sirveme/alerta): **Pull requests → New pull request**, base `main`, compara tu rama,
   **Create pull request → Merge pull request → Confirm merge**.
3. En Railway, proyecto ALERTAS.PE: espera a que `alertape-web` y `alertape-worker` terminen el
   deploy (pestaña **Deployments**, estado **Success**).
4. Comprueba que está apagado: abre `https://alerta.pe/club/conectar` → debe dar **404**.
5. Comprueba que nada cambió: entra a tu cartera y a `/interno/salud`. En `/interno/cupos` debe decir
   «sin llave (endpoints en 404)» y «MODO SOMBRA».

### 3. `alter_v25` del Club
1. PGAdmin → base del Club → **Query Tool**.
2. Abre `sql/alter_v25_alerta.sql`, **Execute** (F5). Solo crea 4 tablas nuevas y una secuencia.
3. La última consulta debe mostrar `vinculos 0, codigos 0, avisos_pendientes 0`.

### 4. Variables en los dos Railway
Con la llave en el portapapeles (ver arriba):

1. Railway → proyecto ALERTAS.PE → servicio **alertape-web** → pestaña **Variables** →
   **New Variable** → nombre `CLUB_ALERTA_KEY`, valor Ctrl+V → **Add**. No despliegues todavía.
2. Mismo servicio: **New Variable** → `PAUSA_CUPO_ACTIVA` = `0` → **Add**.
3. Servicio **alertape-worker** → **Variables** → **New Variable** → `PAUSA_CUPO_ACTIVA` = `0` → **Add**.
   (El worker no necesita la llave.)
4. Railway → proyecto del Club → su servicio → **Variables** → **New Variable** →
   `CLUB_ALERTA_KEY`, valor Ctrl+V → **Add**.
5. Aplica los cambios en cada servicio (botón **Deploy** del aviso de cambios pendientes).
   El del Club puedes dejarlo para el paso 5, que igual despliega.
6. Limpia el portapapeles.

`PAUSA_CUPO_ACTIVA` debe valer lo mismo en `alertape-web` y `alertape-worker`. Si quedaran distintas
no se rompe nada (solo el worker deshace pausas), pero el comportamiento sería confuso.

### 5. Deploy del Club
Este push sube juntas las entregas 16, 17, 18 y 19 (el `main` de GitHub está en la 15). Antes de
hacerlo, en PGAdmin deben estar corridos, además del `alter_v25` del paso 3:
`sql/alter_v24_bienvenida_ideas_embudo.sql`, `sql/plan_anual.sql` y los UPDATE sueltos de las
entregas 16 y 17 (oferta hasta el 31 de diciembre, buzón de 10 / 20 / 50 clientes y titular del pago).
```
git push https://github.com/Sirveme/club-contadores.git deploy-planes-19:main
```
Espera el deploy en Railway. Comprueba: `https://alerta.pe/club/conectar` ya **no** da 404
(muestra «Este enlace se abre desde Mi plan del Club»).

### 6. Ensayo con la cuenta de prueba
1. En el Club, con una cuenta de prueba que tenga plan (S/ 5 o más), abre `/mi-plan`. Debe verse
   «Tu plan incluye el buzón SUNAT/SUNAFIL de 10 clientes» y el botón «Abrir mi buzón en alerta.pe».
2. Pulsa el botón. Llegas a alerta.pe. Crea la cuenta de contador con **el mismo DNI** de esa cuenta
   del Club (o entra, si ya existe con ese DNI).
3. Revisa la pantalla de confirmación (plan, fecha de vencimiento y cuántos RUC quedarían en
   pausa) y pulsa «Conectar mi estudio». La fecha «Vence el…» debe ser la misma que viste en
   «Mi plan» del Club.
4. Vuelve al Club: `/mi-plan` debe decir «Tu buzón en alerta.pe: vigilas N de M clientes».
5. En `/panel/suscripciones` debe aparecer en «Buzón en alerta.pe (automático)», con aviso «al día».
6. Prueba negativa: genera otro código con otra cuenta del Club y ábrelo en alerta.pe con una
   cuenta de **otro DNI**: debe rechazarlo.

### 7. Modo sombra
Déjalo así unos días. En `https://alerta.pe/interno/cupos`:

- arriba debe decir «MODO SOMBRA: solo registra, no pausa»;
- la tabla lista los estudios gestionados con «Vigilados», «Pausaría (sombra)» y su cupo;
- el registro muestra cada «pausaria» con su RUC.

Revisa que lo que «pausaría» sea lo que esperas. En sombra no se pausa nada, no se manda ningún
push y no se borra ninguna clave. Lo único que ya rige es el tope para **agregar** RUC nuevos.

### 8. Activación
1. Railway → **alertape-worker** → **Variables** → `PAUSA_CUPO_ACTIVA` → cambia a `1` → **Deploy**.
2. Railway → **alertape-web** → **Variables** → `PAUSA_CUPO_ACTIVA` → cambia a `1` → **Deploy**.
3. En el siguiente ciclo del worker (minutos), `/interno/cupos` dice «ACTIVA» y los «pausaría» pasan a
   «pausado». Los dueños reciben un push y ven el banner en su cartera.

## Reversa

De lo más suave a lo más fuerte. Cada nivel incluye los anteriores.

| Qué quieres deshacer | Qué hacer | Efecto |
|---|---|---|
| Las pausas | `PAUSA_CUPO_ACTIVA` = `0` en **alertape-worker** (y en web) → Deploy | En el siguiente ciclo el worker reactiva todo lo pausado y vuelve al modo sombra. |
| La integración | Quita `CLUB_ALERTA_KEY` del Club y de alertape-web → Deploy | Endpoints en 404, el botón desaparece, el panel vuelve a la anotación a mano. Los estudios ya vinculados conservan su último cupo. |
| La conexión de un estudio (desconectarlo; no hay pantalla, es por SQL) | En la base de alerta.pe, para ese estudio: `UPDATE estudios_contables SET max_contribuyentes = COALESCE(max_previo_cupo, 50), cupo_origen = NULL, club_persona_id = NULL WHERE id = '…';` y en el Club `DELETE FROM club_alerta_vinculo WHERE persona_id = '…';` | Vuelve a ser un estudio de siempre. Hazlo con la pausa apagada, para que no quede nada pausado. |
| El código del Club | `git push … deploy-planes-17:main --force-with-lease` (o revertir el commit) | Vuelve la versión anterior. Las tablas de `alter_v25` no molestan. |
| Las tablas del Club | PGAdmin: `sql/alter_v25_alerta_reversa.sql` (después de quitar la llave) | Borra vínculos, códigos y cola. |
| El código de alerta.pe | Revertir el merge en GitHub (**Revert** en el PR) y esperar el deploy | Vuelve el código anterior. **Hazlo antes de revertir la migración.** |
| La migración de alerta.pe | Con la pausa apagada y el código ya revertido: `railway run -s alertape-web python migrar_club_cupo.py --revertir` (pide escribir `REVERTIR`) | Devuelve su tope anterior a los estudios gestionados y quita columnas, índices y `cupo_eventos`. |

Lo único que no se puede deshacer: una Clave SOL ya borrada tras 90 días de pausa. El contador la
vuelve a ingresar.

## Qué cambia para los estudios existentes

Nada, mientras no se vinculen. Tienen `cupo_origen` vacío: su tope (`max_contribuyentes`) no cambia,
el worker lee los mismos RUC y no ven ningún banner ni pantalla nueva. Esto incluye al buzón del CCPL,
que además no tiene dueño por DNI y por eso no se puede vincular. Lo comprueba el ensayo de punta a
punta: compara las filas de esos estudios antes de migrar, después de todo el recorrido y tras la reversa.

Cambia solo para:
- contadores que se registren después del deploy (nacen con 50 RUC por 15 días);
- estudios que el socio vincule desde el Club (ve antes cuántos RUC quedarían en pausa).

Un cambio que sí alcanza a todos: `/registro` ya no ofrece planes de estudio. Quien elige «Soy Contador /
Estudio» va a `/contadores`. La oferta al empresario no cambió.

## Pantallas y conteos de alerta.pe que ahora distinguen los pausados

| Dónde | Antes | Ahora |
|---|---|---|
| Estado del buzón (`webapp/estados.py`: mi cuenta, resumen, panel del empresario, landing) | «Vigilado» | «En pausa»: «Este buzón está en pausa por ahora. Lo que ya llegó se conserva y se retoma apenas tu contador lo reactive.» Lo lee también el empresario: no menciona plan ni límite |
| Cartera, encabezado | «N cliente(s) en tu cartera» | añade «· K en pausa por el límite de tu plan» |
| Cartera, tarjetas | sin marca | etiqueta «En pausa» y banner con enlace a `/limite` |
| Excel de la cartera | estado «Activo»; total de clientes | estado «En pausa por límite del plan»; «(K en pausa por límite del plan)» y fila en el Resumen |
| Grupos (`/`), encabezado | «N cliente(s)» | añade «· K en pausa por el límite de tu plan» |
| Grupo, tarjetas | sin marca | etiqueta «En pausa» |
| Vista masiva (`/contribuyentes`), columna Estado | «activo» | «en pausa por límite del plan» |
| Salud del worker (`/interno/salud`, interna) | contaría como «no se pudo leer» con el tiempo | «en pausa por cupo»; no cuenta como fallo |
| «Actualizar ahora» | marcaba el pedido | responde 409 «está en pausa por el límite del plan» y no lo marca |
| Alta de clientes y conectar RUC (topes) | «límite de tu plan… sube de plan» | en estudios gestionados: «Tu plan permite vigilar N RUC · te quedan K»; el tope vale aunque sea 0 |
| Mi cuenta (acción principal) y `/pagar` | «Activar mi plan · S/35» | en estudios gestionados: «Ver el límite de mi plan»; `/pagar` lleva a `/limite` |
| Worker: ciclo de fondo, pedidos manuales y `run_scraper.py` | leían todo lo ACTIVO | no leen los pausados; el latido cuenta solo lo que se lee |

## Palabras y fechas

- **Palabras.** En el código y en la base se dice «cupo» y «vinculado». En todo lo que lee el contador
  se dice «límite de tu plan» y «conectado» (por eso las rutas son `/limite` y `/club/conectar`).
  «Sombra» y «worker» solo aparecen en las pantallas internas de alerta.pe (`/interno/cupos`,
  `/interno/salud`). El ensayo de punta a punta revisa el texto visible de cada pantalla.
- **Fechas.** Los dos sistemas deciden por DÍAS de Lima y cada fecha vale completa: el plan que
  «vence el 10 de enero» sigue vigente hasta las 23:59 de Lima del 10 y pasa a gracia a las 00:00
  del 11; la gracia y la prueba de alerta.pe se acaban igual, a las 00:00 de Lima del día siguiente.
  alerta.pe escribe la fecha igual que el Club («10 de enero de 2027»). El mismo borde (23:59 y
  00:00, con los instantes en UTC) está en `tests/test_alerta.py` y en `test_cupos.py` de alerta.pe.

## Ensayos

- Club: `python -m unittest discover -s tests` (incluye `tests/test_alerta.py`).
- alerta.pe: `python test_cupos.py` (lógica pura; mismo vector de firma que el Club).
- De punta a punta (los dos sistemas en local, cada uno con su base de prueba): migración sobre el
  esquema actual, firma, vinculación (DNI ajeno, código vencido, usado, 5 intentos), sombra, pausa,
  «Mantener», subir y bajar de plan, reintentos con alerta.pe caída, gracia y vencimiento, fin de la
  prueba (con su borde de 23:59 y 00:00 de Lima), las variantes de la pantalla de conectar, la misma
  fecha de vencimiento en los dos lados, palabras prohibidas en el texto visible, borrado de claves a
  los 90 días, rotación de llave, secretos en respuestas y logs, y reversa.

## Decisiones tomadas (2026-12-11)

- Desconectar un estudio: por SQL (ver Reversa). Sin pantalla por ahora.
- Las pantallas internas de alerta.pe (`/interno/cupos`, `/interno/salud`) conservan el vocabulario
  técnico («cupo», «sombra», «worker»).
- Borrado de claves SOL a los 90 días de pausa: el texto aprobado es «Si un RUC queda en pausa por el
  límite de tu plan, conservamos sus datos cifrados. Si pasan 90 días sin reactivarlo, borramos la
  clave SOL guardada, y te avisamos 7 días antes.» Se muestra en `/limite` cuando hay RUC en pausa
  (los días salen de `CUPO_BORRAR_CLAVE_DIAS` y `CUPO_AVISO_CLAVE_DIAS`).

## Pendiente

- alerta.pe no tiene página de política de privacidad en su repositorio: falta decidir dónde vive
  para llevar ahí ese mismo texto.
- Avisar por WhatsApp o correo además del push (el aviso de pausa hoy es push + banner).
