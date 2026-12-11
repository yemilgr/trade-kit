# trade-kit

Aplicación de terminal (TUI) para operar acciones y opciones en Interactive Brokers desde el teclado. Construida con [Textual](https://textual.textualize.io/) y [ib_async](https://ib-async.readthedocs.io/).

![Pantalla principal: cuenta, posiciones, órdenes abiertas y registro de actividad](docs/screenshots/main.svg)

> **Aviso:** esta aplicación envía órdenes reales cuando se conecta a una cuenta live. Pruébala primero en paper. El trading implica riesgo y el uso es bajo tu responsabilidad.

*Las capturas usan datos de demostración.*

## Requisitos

- Python 3.12 o superior
- [uv](https://docs.astral.sh/uv/)
- TWS o IB Gateway abierto, con una cuenta de Interactive Brokers (paper o live)

## Primeros pasos

### 1. Instalar

```bash
git clone git@github.com:yemilgr/trade-kit.git
cd trade-kit
uv sync
cp .env.example .env
```

Edita `.env` a tu gusto (ver [Configuración](#configuración)). Los valores del ejemplo son solo un punto de partida: **revisa los porcentajes y `ORDER_TYPE` antes de operar**.

### 2. Activar la API en TWS o IB Gateway

En **File → Global Configuration → API → Settings**:

1. Activa **Enable ActiveX and Socket Clients**.
2. Añade `127.0.0.1` a **Trusted IPs**.
3. Desmarca **Read-Only API** (si no, no podrás enviar órdenes).
4. Deja el puerto por defecto.

### 3. Abrir la aplicación

```bash
uv run app.py
```

La aplicación se conecta sola al arrancar. No hay que configurar el puerto: prueba los estándar y usa el que esté abierto.

| Puerto | Programa | Modo |
| ------ | -------- | ---- |
| 7497 | TWS | Paper |
| 7496 | TWS | Live |
| 4002 | IB Gateway | Paper |
| 4001 | IB Gateway | Live |

Si hay un puerto paper y uno live abiertos a la vez, **no se conecta**: cierra uno y pulsa `r`. El modo activo (PAPER o LIVE) se ve siempre en la barra superior.

### Instalar como comando (opcional)

```bash
./build.sh        # genera el binario y lo instala en ~/.local/bin
trade-kit
```

El binario lee `~/.config/trade-kit/.env`, que el script crea como enlace al `.env` del proyecto. Para instalarlo en otra carpeta: `INSTALL_DIR=/usr/local/bin ./build.sh`.

## Funciones principales

### La pantalla

- **Barra de cuenta:** efectivo, valor neto, poder de compra, límite de pérdida, P&L del día, modo y estado de la conexión.
- **Positions:** coste, valor de mercado, P&L no realizado y realizado, y los precios de Stop Loss (SL) y Take Profit (TP) activos. El símbolo va en azul claro si la posición gana cuando el precio sube (largo o call comprada) y en lila si gana cuando baja (short o put comprada).
- **Open orders:** las órdenes pendientes, que puedes cancelar. Las de un mismo bracket aparecen juntas, marcadas con `├` / `└` y `◂` en rojo (SL) o verde (TP).
- **Activity log:** todo lo que hace la aplicación, incluidos los motivos por los que rechaza una orden.

### Abrir acciones (`l` long, `s` short)

<img src="docs/screenshots/open-stock.svg" alt="Diálogo para abrir una posición long en acciones" width="800">

- Indica el símbolo y, si quieres, la cantidad y el precio de stop.
- Con la cantidad en blanco, el tamaño se calcula según el **riesgo** (`ORDER_RISK_PERCENT`: cuánto pierdes si salta el stop) o, si no está activo, según el **presupuesto** (`ORDER_BUDGET_PERCENT`).
- La entrada se envía con su SL y TP (bracket) según la configuración.
- **Extended Hours** permite entrar en pre/post-market con una orden limitada. El SL **no actúa fuera del horario regular**: solo protege a partir de la siguiente apertura.

### Comprar opciones (`c` call, `p` put)

Escribe el símbolo y se abre el **selector de contratos**: la aplicación descarta los strikes OTM sin liquidez (volumen, spread, delta, precio), puntúa el resto por griegas, volumen, spread y volatilidad implícita, y te los lista con el mejor preseleccionado.

- Cada fila muestra bid / ask / mid, delta, gamma, IV, volumen y puntuación, **actualizados en vivo**. El orden se fija al abrir: los números cambian, las filas no se mueven. Un contrato que deja de cumplir los filtros se marca en amarillo, pero sigue siendo seleccionable.
- `↑` / `↓` cambian de contrato, `Enter` entra en la posición y `Escape` cancela. Abajo se ve el número de contratos y el costo estimado del contrato seleccionado.
- `Enter` entra al **mid en vivo** de ese momento. Se rechaza si el contrato no tiene bid/ask. Si IB se desconecta con el selector abierto, se cierra sin enviar nada.
- El número de contratos sale del presupuesto (sin `ORDER_BUDGET_PERCENT`, compra 1).
- Si tu cuenta no tiene datos de opciones en tiempo real, IB entrega datos con retraso y el selector no lo distingue.

### Gestionar el SL y el TP

<img src="docs/screenshots/set-bracket.svg" alt="Diálogo para fijar Stop Loss y Take Profit" width="800">

- `t` fija o mueve el SL y el TP de la posición seleccionada.
- `b` mueve el stop a **break even** (el precio de entrada). Solo si la posición está en ganancia.
- `T` cambia el SL por un **trailing stop**, en % o en dólares, y conserva el TP.

### Cerrar posiciones

<img src="docs/screenshots/close-half.svg" alt="Confirmación para cerrar la mitad de una posición" width="800">

- `x` cierra todo (cancela antes su SL/TP).
- `h` cierra la mitad y `Shift+1`…`Shift+9` del 10 % al 90 % (reducen el SL/TP a lo que queda).
- Fuera del horario regular, las acciones se cierran con una orden limitada al bid/ask. Las opciones solo se negocian en horario regular.

### Protecciones

- Las aperturas y cierres piden confirmación.
- **Límite de pérdida diaria** (`DAILY_LOSS_PERCENT`): al alcanzarlo se bloquean las aperturas nuevas. Los cierres nunca se bloquean.
- No abre una posición en acciones en sentido contrario a la que ya tienes en ese símbolo.
- Comprueba que el tipo de cuenta coincide con el puerto (paper o live).

## Atajos de teclado

| Tecla | Acción |
| ----- | ------ |
| `l` | Abrir long en acciones |
| `s` | Abrir short en acciones |
| `c` | Comprar call |
| `p` | Comprar put |
| `x` / `Enter` | Cerrar la posición seleccionada |
| `h` / `Espacio` | Cerrar la mitad |
| `Shift+1` … `Shift+9` | Cerrar del 10 % al 90 % (requiere distribución de teclado de EE. UU.) |
| `b` | Stop a break even |
| `t` | Fijar SL / TP |
| `T` | Trailing stop |
| `x` / `Espacio` (en órdenes abiertas) | Cancelar la orden seleccionada |
| `Tab` | Alternar entre posiciones y órdenes |
| `m` | Maximizar la tabla de posiciones (`m` o `Esc` para volver) |
| `r` | Reconectar |
| `Ctrl+C` | Limpiar el registro de actividad |
| `q` | Salir |

En los diálogos, `Enter` confirma y `Esc` cancela.

## Configuración

Todo se ajusta en `.env`; [`.env.example`](.env.example) tiene todas las opciones comentadas. Las variables de entorno tienen prioridad sobre el archivo. Reinicia la aplicación después de cambiarlo.

| Variable | Qué hace |
| -------- | -------- |
| `IB_HOST` | Dirección de TWS/Gateway (`127.0.0.1`) |
| `IB_CLIENT_ID` | ID de cliente de la API (`1`) |
| `ORDER_TYPE` | `LMT` o `MKT` para las aperturas (por defecto `LMT`) |
| `ORDER_SL_PERCENT` | Stop Loss, en % desde la entrada |
| `ORDER_TP_PERCENT` | Take Profit, en % desde la entrada |
| `ORDER_TP_R` | Acciones: TP a N veces la distancia del stop (p. ej. `2`) |
| `ORDER_BUDGET_PERCENT` | % del efectivo asignado a cada apertura |
| `ORDER_RISK_PERCENT` | Acciones: % del valor neto que arriesgas por operación |
| `DAILY_LOSS_PERCENT` | Pérdida diaria máxima, en % del valor neto |
| `OPT_NUM_STRIKES` | Strikes a analizar al elegir una opción |
| `OPT_ALLOW_0DTE` | Permitir opciones que vencen hoy |
| `OPT_MIN_VOLUME`, `OPT_MIN_DELTA`, `OPT_TARGET_DELTA` | Criterios de selección de opciones |

### Si también pones órdenes a mano en TWS

Con `IB_CLIENT_ID=1`, la aplicación no puede modificar los SL/TP que pongas a mano en TWS, así que `x`, `h`, `Shift+1`…`9`, `b`, `t` y `T` **se niegan a actuar** mientras existan en esa posición. Para que pueda gestionarlos, usa `IB_CLIENT_ID=0` y activa en TWS **Use negative numbers to bind automatic orders** (solo una conexión puede usar el 0).

## Problemas frecuentes

| Síntoma | Qué revisar |
| ------- | ----------- |
| No conecta | Que TWS/Gateway esté abierto con la API activada y en un puerto estándar. El registro indica los puertos probados. |
| No conecta y hay paper y live abiertos | Cierra uno de los dos y pulsa `r`. |
| No envía órdenes | **Read-Only API** desmarcado. El registro explica cada rechazo. |
| Valores en `--` | IB no ha enviado ese dato. Algunas aperturas se bloquean hasta tenerlo. |
| Sin precios | Suscripciones de datos de mercado de tu cuenta de IB. |

## Desarrollo

```bash
uv run pytest                                  # tests contra un IB simulado
uv run python docs/screenshots/generate.py     # regenerar las capturas
```

La arquitectura está descrita en [`CLAUDE.md`](CLAUDE.md) y el vocabulario del dominio en [`GLOSSARY.md`](GLOSSARY.md). La lectura de señales desde Telegram existe en el código, pero está desactivada.

## Licencia

MIT. El software se ofrece sin garantías; el autor no se hace responsable de pérdidas económicas.
