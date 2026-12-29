---
description: "Cómo funciona spoor: índice binario mmap de trigramas (base.bgi + delta.bgi), grafo de código, nominación y verificación exacta, daemon global, frescura y presupuesto de tokens."
sidebar_position: 5
---

# Cómo funciona

<ol className="archFlow">
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">01</span>
    <div className="archStepBody">
      <div className="archStepTitle">Agente / tú</div>
      <p>Claude Code, OpenCode, Codex, Antigravity, Grok Build, Hermes o una terminal.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">02</span>
    <div className="archStepBody">
      <div className="archStepTitle">CLI o servidor MCP</div>
      <p><code>spoor search</code>, hooks o la herramienta MCP <code>search_code</code>. El mismo motor debajo.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">03</span>
    <div className="archStepBody">
      <div className="archStepTitle">Daemon global</div>
      <p>Servidor loopback autenticado con token. Caché LRU de contenido, vigilante en vivo y persistencia en segundo plano.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">04</span>
    <div className="archStepBody">
      <div className="archStepTitle">Índice de trigramas mmap</div>
      <p><code>base.bgi</code> + <code>delta.bgi</code> por repo, con el grafo de código al lado. Solo archivos candidatos; las coincidencias se verifican exactamente.</p>
    </div>
  </li>
  <li className="archStep">
    <span className="archBadge" aria-hidden="true">05</span>
    <div className="archStepBody">
      <div className="archStepTitle">Tus archivos</div>
      <p>Leídos al indexar y al verificar. Nunca se suben y solo cambian con una edición que tú pidas.</p>
    </div>
  </li>
</ol>

## El índice guarda hechos, nunca veredictos

Por defecto el índice de un repositorio vive en `<repo>/.spoor/`, con su
propio `.gitignore` (`*`), de modo que el repositorio se mantiene limpio. Un
índice ya existente en tu caché de usuario
(`~/.cache/spoor/indexes/<hash>/` en Linux,
`~/Library/Caches/spoor/indexes/<hash>/` en macOS) se conserva y se usa sin
reindexar. `SPOOR_CACHE_DIR` redirige la ubicación a la caché de usuario, un
repositorio donde el directorio local no puede crearse o escribirse recurre
allí automáticamente, y `spoor index --local` selecciona explícitamente
`<repo>/.spoor/`. Tiene dos segmentos binarios para la búsqueda:

- **`base.bgi`**: el segmento base inmutable. Cabecera (magic `BGIDX002`,
  versión de formato, hash FNV-1a de cabecera), registros de archivo (ruta,
  mtime, tamaño, indicador binario), un fanout de 257 entradas para el primer
  byte, un directorio de trigramas y postings codificados como bitsets densos
  o listas delta-varint.
- **`delta.bgi`**: una capa incremental ligada al hash de cabecera del
  segmento base, con archivos nuevos/modificados y lápidas para los
  eliminados. Se compacta de vuelta en una nueva base cuando los IDs
  obsoletos superan el 15% o los archivos de la capa superan 2.000.

La misma pasada escribe el **grafo de código**, `graph.bgi` y su capa
`graph_delta.bgi`: definiciones, importaciones y llamadas, leídas del texto
sin modelo, parser ni LSP. Cada arista indica qué tan segura es:
`import_resolved`, `scope_resolved` o `name_match`.

Para una consulta, spoor extrae el *texto requerido* del patrón: secuencias
literales de 3+ bytes que deben aparecer en toda coincidencia. Cada secuencia
se corta en piezas de tres bytes (trigramas), y sus listas de archivos se
intersecan en el índice para **nominar** un pequeño conjunto de candidatos.
Luego cada candidato se verifica exactamente, en paralelo (con rutas rápidas
SIMD), contra el contenido actual del archivo usando un motor regex de tiempo
lineal. Como la verificación es exacta y el índice solo puede incluir de más,
los resultados indexados, por daemon y con `--scan` son idénticos; la suite
de paridad lo prueba en cada versión.

<QueryLab />

Un índice solo sirve a la carpeta y formato para los que fue construido. Con
un índice de un formato anterior, o en un árbol movido o copiado, la
búsqueda pasa a un escaneo declarado hasta que el siguiente `spoor index` lo
reconstruya.

## El daemon global

Un solo daemon por usuario atiende todos los repositorios acoplados:

<DaemonLab />

- **Descubrimiento y autenticación**: el directorio de ejecución (de
  `SPOOR_RUNTIME_DIR` o el dir de caché/runtime del SO) tiene permisos
  `0700`; `daemon.info` es `0600` y guarda el puerto TCP loopback
  (`127.0.0.1`, efímero) y un token aleatorio de 256 bits. Cada RPC valida el
  token en tiempo constante.
- **Frescura en vivo**: cada repo acoplado tiene un vigilante del sistema de
  archivos. Cada búsqueda drena primero de forma síncrona los eventos en
  cola sin esperar: en Linux (`inotify`) una edición es visible en la
  siguiente consulta, mientras que en macOS (`FSEvents`) el SO puede entregar
  eventos poco después de escribir. Los renombrados y movimientos de
  directorios disparan una reconciliación. Las capas sucias se persisten en
  `delta.bgi` tras 2 s o 100 ediciones, y al desacoplar o apagar.
- **Caché compartida**: una caché LRU de 16 fragmentos de contenido de
  archivos (por defecto 256 MiB, `--cache-mb` / `SPOOR_CACHE_MB`) se
  comparte entre repositorios, así que las búsquedas repetidas a menudo no
  tocan el disco.
- **Ciclo de vida y modo vigilancia por defecto**: la vigilancia está **activa
  por defecto** en todo repositorio indexado. Los repos vigilados permanecen
  fijados en el daemon sin expulsión por inactividad, drenando eventos cada
  segundo y persistiendo/compactando en segundo plano incluso sin consultas.
  Ejecuta `spoor index unwatch` (que escribe `<idx_dir>/nowatch`) para
  desactivarlo: los repos no vigilados se desacoplan tras 30 minutos de
  inactividad, y el daemon sale tras 15 minutos sin repos acoplados
  (`SPOOR_REPO_IDLE_S` / `SPOOR_DAEMON_IDLE_S`). `spoor index watch` reactiva
  la vigilancia (y construye el índice primero si falta). `spoor daemon stop`
  vuelca todo antes de salir, y el apagado solo elimina `daemon.info` si
  sigue nombrando el PID de ese mismo daemon.

## Cuándo escanea en su lugar

spoor se degrada de forma transparente, y siempre lo avisa en stderr, cuando:

- el repositorio no tiene índice, sea cual sea su tamaño,
- filtros más amplios (`--no-ignore`, `--include-noise`) superan el alcance
  del índice; `--hidden` no lo hace, ya que el índice cubre archivos ocultos,
- el patrón no tiene ninguna secuencia literal de 3+ bytes (por ejemplo
  `[0-9]{4}`); incluso estos evitan el recorrido del sistema de archivos
  cuando existe índice: el daemon escanea archivos indexados en vivo desde su
  caché, y `--no-daemon` los enumera desde los segmentos mapeados.

## El presupuesto

Los resultados se recortan antes de llegar al agente: topes de coincidencias
por archivo, tope de archivos, truncado de líneas y un presupuesto de tokens
medido sobre la salida renderizada a 4 bytes por token. Todo lo omitido se
cuenta en la última línea.

<BudgetLab />

## Hecho en Blood

spoor está escrito 100% en [Blood](https://github.com/anomalyco/blood), sin
archivos propios en C ni en Rust. Structs por valor, derives en compilación,
efectos tipados (`needs` / `provide`) y paquetes de Blood fijados (`regex`,
`walk`, `watch`) mantienen el binario pequeño y explícito.

```blood
namespace spoor.index

priv const BASE_MAGIC: [u8] = b"BGIDX002"
priv const FORMAT_VERSION: u32 = 2u32

@derive(Copy)
pub struct PostingRef {
    pub doc_freq: u32,
    pub is_bitset: bool,
    pub off: u64,
    pub byte_len: u64,
}
```

Cada comando en `src/main.blood` declara `needs { std.sys.Host }` y conecta
servicios reales del sistema (`std.os.Libc`, `daemon.SockTimeoutSys`,
`std.tasks.PoolTasks`) mediante `provide`, siguiendo el modelo explícito de
capacidades de Blood.
