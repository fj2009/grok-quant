# DESIGN.md · Sistema visual de GROK QUANT

Panel de una **mesa de trading autónoma** con estética editorial oscura: papel cálido sobre tinta, acentos cobre y verde menta, tipografía de revista (serif de alto contraste) combinada con Sora para interfaz y JetBrains Mono para datos. Parece una publicación financiera seria, no un «dashboard SaaS» genérico.

Todo el diseño vive en `ui/assets/app.css` (≈49 KB) y se sirve sin build ni CDN. Los tests estáticos verifican que `app.css`, `app.js` y las fuentes responden desde `/assets/`.

## Principios

1. **Datos primero, cromo mínimo.** Cada sección responde a una pregunta operativa: ¿cuánto llevamos?, ¿qué hace el mercado?, ¿quién trabaja?, ¿qué riesgos hay?, ¿qué se investigó y por qué se rechazó?, ¿qué cartera y operaciones hay?, ¿qué informes y eventos existen?
2. **Honestidad visual.** Si no hay estrategias aprobadas, se muestra un estado **NO TRADE** legible y explicado; nunca se simula actividad ni se maquilla un 0.
3. **Editorial + terminal.** Cabeceras numeradas (01–08) con serif grande; tablas densas, cifras tabulares y etiquetas monoespaciadas en versalitas espaciadas.
4. **Movimiento sobrio.** Transiciones cortas (≤ 220 ms) y respeto por `prefers-reduced-motion`.
5. **Offline total.** Cero peticiones a terceros; fuentes vendorizadas en `ui/assets/fonts/`.

## Tokens de color

Definidos como custom properties en `:root`:

| Token | Valor | Uso |
|---|---|---|
| `--ink` | `#0b0c0e` | Fondo global |
| `--panel` | `#131519` | Superficies de tarjetas y paneles |
| `--paper` | `#ede9e0` | Texto principal (papel cálido) |
| `--copper` | `#d98e5a` | Acento de marca, numeración, CTA, foco |
| `--mint` | `#7fd6b2` | Positivo, subidas, estados OK |
| `--coral` | `#ef7b6a` | Peligro, KILL, pérdidas, rechazos |
| `--gold` | `#e3c16f` | Advertencia, pausa, énfasis medio |
| `--blue` | `#8fb6de` | Información, enlaces y datos secundarios |

Superficies derivadas: bordes `rgba(237,233,224,.08–.14)`, divisores tenues, velos para modales y tooltips. El fondo lleva una textura sutil de rejilla/ruido generada por CSS (sin imágenes externas).

## Tipografía

| Familia | Archivos | Papel |
|---|---|---|
| **Instrument Serif** | `instrumentserif-400-normal.woff2`, `instrumentserif-400-italic.woff2` | Titulares de sección, hero, marca; números de sección en itálica |
| **Sora** | `sora-300/400/500/600/700-normal.woff2` | Interfaz, párrafos, botones, tablas |
| **JetBrains Mono** | `jetbrainsmono-400/500/600-normal.woff2` | Cifras, ticks, etiquetas, código, fechas |

- `font-display: swap`; se precargan las dos woff2 principales en `index.html`.
- Cifras monetarias y precios usan `font-variant-numeric: tabular-nums` para evitar saltos con el polling (cada 3 s).
- Escala fluida con `clamp()` en titulares; cuerpo 13–15 px; etiquetas 10–11 px con `letter-spacing: .14em` y mayúsculas.
- Las cuatro familias se distribuyen bajo **SIL Open Font License 1.1**: Instrument Serif (Instrument), Sora (Jonathan Barnbrook / Florian Karsten), JetBrains Mono (JetBrains). Los `.woff2` están vendorizados; no sustituir por CDN.

## Rejilla y secciones (`ui/index.html`)

- Barra superior sticky: marca GQ + monograma, navegación por anclas, píldora de fuente de datos (`EN VIVO`/`SINTÉTICO`), reloj UTC y botón **KILL SWITCH** con confirmación.
- Franja `kill-banner` cuando `control.kill` o `paused` están activos (tono coral/ámbar, texto imperativo).
- Pantalla de arranque (`#boot-screen`) mientras `booted=false`: pasos de sincronización/investigación con barra/progreso y mensaje tranquilizador (~1 min).
- **Hero (01):** equity grande en serif, variación, gráfico de equity en Canvas con tooltip al pasar el ratón, tarjetas de control (PAUSE/RESUME/KILL) y exposición.
- **KPIs:** fila de tarjetas con cifras clave (equity, drawdown, ops, win rate, PF, Sharpe, etc.).
- **02 Mercado:** tarjetas de activos (clic → modal de velas 15m con EMA9/EMA20, volumen, régimen, RSI, ADX, ATR, Hurst, funding, open interest, spread, fuente), matriz de correlaciones en Canvas y familias favorecidas.
- **03 Agentes:** siete tarjetas (00–06) con código, nombre, estado (`idle`, `working`, `error`, `halted` → «Veto activo»), resumen y última actualización.
- **04 Riesgo:** gauges de consumo de límites (pérdida diaria, drawdown, exposición, operaciones, posiciones) y tabla de límites duros desde `settings.yaml`, con sello AUTORIZADO/VETO.
- **05 Laboratorio:** contadores (25 variantes, 6 familias, candidatas, aprobadas, descartadas, validadas OOS), tarjetas por familia, filtros (Todas/Aprobadas/Candidatas/Rechazadas) y tabla de variantes con fila expandible: **Siete pruebas de investigación** (check/cruz + detalle), **Dictamen**, **Parámetros de la variante** y checks de validación cuando existen. Un panel explica el estado NO TRADE.
- **06 Cartera:** asignaciones, pesos, correlación, notas del gestor y estado vacío honesto.
- **07 Operaciones:** posiciones abiertas, operaciones cerradas y feed de señales.
- **08 Informes:** lista de informes (mañana/noche), visor modal con Markdown renderizado de forma segura, consola **ask** con chips de preguntas sugeridas, y línea temporal de eventos.

## Componentes

- **Tarjetas/paneles** `--panel` con borde de 1 px, radio pequeño (≈10–14 px) y cabecera con etiqueta mono + título serif.
- **Tablas:** cabecera mono en versalitas, filas con hover sutil, alineación numérica a la derecha, primera columna con nombre + subtítulo; filas de detalle desplegables.
- **Checks:** icono ✓ menta / ✕ coral + etiqueta + detalle mono; agrupados en rejilla de 2–3 columnas.
- **Etiquetas de estado:** píldoras con borde y fondo translúcido (EN VIVO, SINTÉTICO, APROBADA, CANDIDATA, RECHAZADA, AUTORIZADO, VETO, KILL, PAUSA).
- **Gauges:** barra fina con relleno proporcional (cobre → coral al acercarse al límite) y cifra `consumido / límite`.
- **Modales:** velo oscuro con desenfoque ligero, panel centrado, cierre por botón ✕, clic en velo o `Esc`; foco atrapado al abrir; scroll interno.
- **Toasts:** confirmación breve abajo a la derecha para acciones (comando enviado, informe generado, pregunta respondida, errores de red).
- **Formularios:** inputs oscuros con borde tenue y foco cobre; botón primario cobre; chips de preguntas sugeridas que rellenan y envían.
- **Estados vacíos:** texto editorial breve, nunca tablas vacías sin explicación.

## Gráficos (Canvas puro)

- **Equity:** línea cobre con relleno degradado muy sutil, eje temporal discreto, tooltip al hover con fecha, equity y variación. Soporta `devicePixelRatio` y redibuja en resize.
- **Velas (modal de mercado):** velas alcista menta / bajista coral, mechas, EMA9 (cobre) y EMA20 (azul), volumen inferior translúcido, última cotización destacada, leyenda y nota sobre niveles ATR.
- **Correlaciones:** heatmap simétrico con celdas coloreadas (menta/azul/coral según signo e intensidad) y etiquetas de activo; leyenda comprensible sin depender solo del color.
- Todos los canvas declaran `aria-label` y ofrecen la misma información en texto/tablas adyacentes.

## Movimiento y feedback

- Polling de `/api/state` cada 3 s; al recibir datos se actualiza el DOM sin parpadeo (mismas claves, `tabular-nums`).
- Animaciones: fade/slide corto en modales y toasts, transiciones de color/borde en hover/foco, pulso muy leve en el punto «EN VIVO». Nada de animaciones infinitas llamativas; `prefers-reduced-motion: reduce` las desactiva.
- Primera carga: si la URL lleva `#hash`, scroll a la sección tras el primer render completo.

## Responsive y accesibilidad

- Breakpoints en `1240px`, `1080px`, `820px` y `560px`: las rejillas de 3–4 columnas pasan a 2 y luego a 1; tablas con scroll horizontal contenido; cabecera compacta; el botón KILL siempre visible.
- Contraste: texto principal papel sobre tinta (> 12:1); los acentos se usan con intención y los estados combinan color + icono/etiqueta (no solo color).
- HTML semántico (`header`, `main`, `section`, `nav`, `footer`), titulares jerárquicos, `aria-label` en botones-icono, foco visible cobre, modales con `role="dialog"`/`aria-modal`, cierre con `Esc`.
- El renderer Markdown de informes escapa HTML antes de aplicar formato: nunca se inyecta HTML crudo proveniente de la API o de Grok.
- Formato español (`es-ES`): coma decimal, punto de millares; precios con decimales adaptados a magnitud (≥1000 → 1; ≥10 → 2; ≥1 → 3; <1 → 5) y tickers mostrados como `BTC / USDT`.

## Microcopy

- Castellano sobrio, sin jerga innecesaria ni signos de exclamación. Ejemplos: «Sin estrategias aprobadas: el sistema permanece en NO TRADE.», «Veto activo», «Pregunta al Jefe de Gabinete…», «Detener la mesa y cerrar todo» (confirmación KILL).
- Los textos explican el porqué operativo (p. ej. la nota del modal de velas aclara que stop y objetivo se calculan con ATR en el momento de la señal).

## Archivos

```
ui/index.html          Estructura semántica y plantillas de secciones/modales
ui/favicon.svg         Monograma GQ sobre cuadrado redondeado oscuro
ui/assets/app.css      Tokens, @font-face, componentes, responsive, reduced-motion
ui/assets/app.js       Estado, polling, render, canvas (equity/velas/heatmap), modales, Markdown seguro
ui/assets/fonts/       10 woff2 (Instrument Serif, Sora, JetBrains Mono)
```

Al modificar `app.css` o `app.js`, incrementar `?v=N` en `ui/index.html` para invalidar la caché del navegador.
