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
`<repo>/.spoor/`. Los worktrees vinculados de git guardan su índice en su
propia carpeta de git (`<gitdir>/spoor/`) en POSIX para que el worktree siga
limpio y `git worktree remove` borre el índice junto con él (recurriendo a la
caché de usuario en Windows o en carpetas de git de solo lectura, con limpieza
diaria de worktrees eliminados). Cuando el checkout principal está indexado y
vigilado, abrir un nuevo worktree vinculado inicia la construcción de su propio
índice en segundo plano (uno a la vez, anunciado en la nota de sesión; desactívalo
con `SPOOR_WORKTREE_INDEX=0`, `spoor index drop` en el worktree o
`spoor index unwatch` en el principal). Tiene dos segmentos binarios para la búsqueda:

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
`import_resolved`, `scope_resolved` o `name_match`. Para preguntas en palabras,
`graph(mode="explore")` ejecuta una búsqueda en dos etapas sobre el mismo
índice sin datos extra: los trigramas del índice y las palabras de ruta
nominan los 25 mejores archivos, y luego los bloques de inicio de archivo y
por definición se ordenan con BM25 entero determinista indicando qué palabras
no aparecieron en ninguna parte.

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

## Ayudante opcional de `git`

spoor no necesita `git`, pero puede preguntarle a uno instalado lo que solo él
sabe. Solo `src/git/` lo ejecuta (ADR-0012):

- Toma el primer `git` en un directorio absoluto de `PATH` que no esté dentro
  del repositorio por el que se pregunta ni dentro del de la carpeta actual.
- Cada llamada usa `-C <root>`, que conserva la comprobación `safe.directory`
  de git, y rechaza un `core.worktree` que apunte a otro lugar.
- No se ejecuta ningún programa elegido por el repositorio: se limpian las
  variables heredadas de git, paginador y configuración, y se desactivan
  `core.fsmonitor`, `core.hooksPath`, `core.pager`, `diff.external`,
  `textconv`, `filter.*` y `log.showSignature`. Si un filtro no se puede
  desactivar por su nombre, git no se ejecuta y la respuesta dice por qué.
- Ninguna llamada usa la red (`GIT_NO_LAZY_FETCH=1`,
  `GIT_ALLOW_PROTOCOL=none`), toma un candado ni pregunta nada.
- Cada llamada tiene un límite de tiempo (5 s en una petición, 30 s en segundo
  plano) y de salida, y ninguna corre dentro de hooks de agente.

`spoor doctor` muestra qué `git` usa y su versión.

Cuando hay historial de git disponible, el daemon construye en segundo plano
un archivo auxiliar opcional `history.bgi` en el pool de compactación (hasta
5.000 commits sin merges, omitiendo commits de más de 30 archivos, lockfiles y
changelogs, conservando los 20 vecinos principales por archivo). No está ligado
al hash del **Index** ni del **Code Graph** y los linked worktrees comparten
el de su checkout principal. `graph(mode="impact")` lo usa solo como pista de
orden para `affected_tests` y desempates dentro del mismo salto en
`impacted_files`, además de una línea final explícita
`often changed together, no code link:` (`changed_together` en JSON); nunca
crea un nivel de **Edge Confidence** ni entra en `callers`, `refs`, `dangling`
o `dead_code`. Los clones superficiales con menos de 200 commits, carpetas sin
git y archivos ausentes o dañados degradan al orden normal, y
`spoor index status` informa `history:`.

## El daemon global

Un solo daemon por usuario atiende todos los repositorios acoplados:

<DaemonLab />

<Mascot pose="resting" aside />

- **Descubrimiento y autenticación**: en Linux el directorio de ejecución se
  resuelve con `SPOOR_RUNTIME_DIR`, `$XDG_CACHE_HOME/spoor` o
  `~/.cache/spoor` (sin alternar ya con `$XDG_RUNTIME_DIR/spoor`), con
  respaldo por usuario `/tmp/spoor-runtime-<user>` en Linux y macOS (macOS usa
  `~/Library/Caches/spoor` en otro caso). El directorio tiene permisos
  `0700`; `daemon.info` es `0600` y guarda el puerto TCP loopback
  (`127.0.0.1`, efímero) y un token aleatorio de 256 bits. Cada RPC valida el
  token en tiempo constante.
- **Actores por repo y pool de compactación**: actores dinámicos por
  repositorio aíslan los repos acoplados entre sí (sin bloqueo de cabeza de
  línea entre repositorios), `OP_PING` lee el estado compartido sin bloqueo y
  un pool de compactación en segundo plano con 2 trabajadores compacta
  segmentos sin frenar las búsquedas.
- **Frescura en vivo y recuperación**: cada repo acoplado tiene un vigilante
  del sistema de archivos. Cada búsqueda drena primero de forma síncrona los
  eventos en cola sin esperar: en Linux (`inotify`) una edición es visible en
  la siguiente consulta, mientras que en macOS (`FSEvents`) el SO puede
  entregar eventos poco después de escribir. Los directorios de ruido (`obj`,
  `.pytest_cache`, `.mypy_cache`, `.ruff_cache` y `bin` fuera de `src` y los linked worktrees de git anidados) se
  filtran antes de reconciliar directorios; `OP_RELOAD` e `index watch`
  reconcilian al acoplarse (`skip_reconcile: false`) para cerrar carreras
  durante la construcción del índice. Si el flujo del vigilante muere, se
  reabre con backoff exponencial (`2 s..60 s`), reconcilia cada `2 s` y
  reporta estado degradado (`watcher_healthy`, `watch_errors`). Las capas
  sucias se persisten en `delta.bgi` tras 2 s o 100 ediciones, y al
  desacoplar o apagar, con backoff exponencial (`2 s..300 s`) ante fallos de
  persistencia o compactación.
- **Caché compartida**: una caché LRU de 16 fragmentos de contenido de
  archivos (por defecto 256 MiB, `--cache-mb` / `SPOOR_CACHE_MB`) se
  comparte entre repositorios, así que las búsquedas repetidas a menudo no
  tocan el disco. `SPOOR_CACHE_MB` limita solo el contenido en caché de los
  archivos. `spoor daemon status --json` también indica, por repositorio,
  cuánto ocupan los overlays, los segmentos mapeados y el **Code Graph** y el
  historial decodificados, y en Linux la memoria de todo el daemon
  (`rss_bytes`). Ahí el daemon devuelve la que ya no necesita tras unos
  segundos sin peticiones.
- **Ciclo de vida, persistencia y diagnóstico**: la vigilancia está **activa
  por defecto** en todo repositorio indexado. Los repos vigilados permanecen
  fijados en el daemon sin expulsión por inactividad, drenando eventos cada
  segundo y persistiendo/compactando en segundo plano incluso sin consultas, y
  se guardan en `watched.tsv` (`0600`) para que el daemon los restaure de
  forma asíncrona al iniciar (podando entradas inexistentes o no vigiladas).
  `SPOOR_MAX_WATCHED_REPOS` (por defecto `16`, `0` = ilimitado) expulsa por
  LRU el repo fijado más antiguo sin escribir `nowatch` ni quitarlo de
  `watched.tsv`. Ejecuta `spoor index unwatch` (que escribe
  `<idx_dir>/nowatch`) para desactivarlo: los repos no vigilados se desacoplan
  tras 30 minutos de inactividad, y el daemon sale tras 15 minutos sin repos
  acoplados (`SPOOR_REPO_IDLE_S` / `SPOOR_DAEMON_IDLE_S`). `spoor index watch`
  reactiva la vigilancia (y construye el índice primero si falta). Un registro
  local acotado (`daemon.log`, modo `0600`, con rotación a `daemon.log.1` al
  alcanzar `1 MiB`) expone errores recientes mediante `spoor doctor` y
  `spoor daemon status`. `initialize` de MCP dispara un calentamiento sin
  bloqueo del daemon para espacios de trabajo indexados y vigilados (sin
  autoindexar nunca). `spoor daemon stop` vuelca todo antes de salir (y
  detiene también cualquier daemon heredado en `$XDG_RUNTIME_DIR/spoor` en
  Linux), los reinicios por versión distinta esperan hasta `3 s`, `install.sh`
  detiene los daemons existentes antes de reiniciar, `spoor uninstall` elimina
  `watched.tsv` y `daemon.log*`, y el apagado solo elimina `daemon.info` si
  aún guarda el token de ese mismo daemon. Un daemon cuyo `daemon.info` se
  borra, o se reemplaza por el de otro daemon, sale en segundos, porque ningún
  cliente puede encontrarlo ya.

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
