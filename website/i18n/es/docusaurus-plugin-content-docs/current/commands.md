---
description: "Cada comando y opción de spoor: búsqueda, archivos, lectura, símbolos, grafo de código, ediciones, índice, daemon, configuración y MCP, con valores por defecto y códigos de salida."
sidebar_position: 4
---

# Comandos

Un `[path]` omitido significa la carpeta actual. `spoor --help` imprime la
lista completa de opciones para cada comando.

## Índice

```text
spoor index [build] [path] [--rebuild] [--no-daemon] [--local]
    construye o actualiza el índice y el grafo de código (vigila por defecto)
spoor index status [path] [--json]
    inspección detallada del índice y del grafo de código (spoor.index/v1)
spoor index watch [path] [--local] [--json]
    asegura que el índice exista y lo fija en el daemon para actualizaciones en vivo
spoor index unwatch [path] [--json]
    vuelca cambios, desfija y desactiva la vigilancia automática en segundo plano
spoor index drop [path] [--dry-run] [--json]
    desacopla del daemon y elimina el índice
spoor status [path] [--json]
    vista unificada de índice, grafo de código, daemon y cambios (spoor.status/v1)
```

El índice se guarda en `<repo>/.spoor/` por defecto, con su propio
`.gitignore` (`*`) para que git no lo toque. El modo de vigilancia está
**activo por defecto**: los repositorios indexados permanecen fijados en el
daemon sin expulsión por inactividad, persistiendo ediciones en
`delta.bgi`/`graph_delta.bgi` y compactando `base.bgi` en segundo plano
(ejecuta `spoor index unwatch` para desactivarlo mediante
`<idx_dir>/nowatch`, o `spoor index watch` para reactivarlo: reconcilia tras
acoplarse para no perder ediciones hechas durante la indexación). Los repos
vigilados y fijados se guardan en `watched.tsv` dentro del directorio de
ejecución del daemon y se restauran de forma asíncrona al iniciar (podando
entradas inexistentes o no vigiladas). `SPOOR_MAX_WATCHED_REPOS` (por defecto
`16`, `0` = ilimitado) limita los repos fijados expulsando el más antiguo por
LRU sin escribir `nowatch` ni borrarlo de `watched.tsv`. Un índice ya presente
en la caché de usuario se conserva y se usa sin reindexar. `SPOOR_CACHE_DIR`
cambia la ubicación a la caché de usuario, y un repositorio donde el
directorio local no se puede crear o escribir recurre ahí automáticamente.
`--local` selecciona explícitamente `<repo>/.spoor/`.

## Búsqueda y lectura

```text
spoor search <pattern> [path] [options]
    busca en el contenido de los archivos, usando el índice si existe
    (-e/--pattern para patrones que empiezan con guion; -c/--count para conteos;
     los flags globales valen antes o después del comando; acepta --flag=value)
spoor files [query] [-d PATH] [-g GLOB] [-t TYPE] [-T TYPE]
            [--hidden] [--json]
    encuentra archivos por nombre, ruta o glob
spoor read <file[#Lline|:start-end]> [symbol]
           [--symbol NAME | --enclosing | --outline] [-C N] [--json]
    una definición, algunas líneas o el esquema de un archivo, con el hash de lo leído
spoor changes [files|symbols|dangling] [path] [--base REF] [--since DURATION|ISO|MS]
              [--deleted FILE] [--removed-def NAME] [--json]
    qué cambió bajo la vigilancia del daemon (o respecto al merge base de REF y HEAD) y qué dejó roto
```

`changes dangling` no necesita nombres. Busca usos de cada archivo eliminado
y de cada definición renombrada o borrada desde que el daemon empezó a
vigilar el repositorio. La nota al final de la respuesta indica qué nombres
omitió porque siguen definidos en otro lugar o son tan comunes como `get`.
Opera por nombre y no por tipo, así que lee las líneas antes de cambiarlas.
Pasa uno con `--removed-def` para buscarlo de todos modos. Con `--deleted` o
`--removed-def`, la respuesta cubre lo que nombres.

El daemon solo conoce lo que cambió bajo su vigilancia. Las respuestas en texto
dicen desde cuándo (`complete since 2027-01-02T09:30:00Z`). Si para entonces la
rama ya tenía commits propios, también lo dicen y recomiendan `--base` con la
rama por defecto del repositorio.

`--base REF` le pregunta a git. Compara el merge base de `REF` y `HEAD` con los
archivos en disco, así que cubre los commits de la rama y todo lo preparado, sin
preparar y sin seguimiento, y nada que sea más nuevo en `REF`. La respuesta
empieza con `compared with REF (merge base <short>) and the files on disk`.

- No se combina con `--since`, `--deleted` ni `--removed-def`.
- `symbols`, `dangling` e `impact` comparan hasta 2.000 archivos cambiados y
  64 MiB de contenido anterior. Por encima de eso se detienen y lo dicen;
  `files` sigue listando todo.
- `dangling <carpeta>` lista los usos en esa carpeta, también de lo que perdió
  otra.
- La nota nombra o cuenta lo que no se pudo comparar, por ejemplo los archivos
  cuyo contenido anterior no está en un clon parcial.

## Símbolos y grafo de código

```text
spoor def <name> [path]
    dónde se define un nombre (usa el grafo de código automáticamente)
spoor refs <name> [path]
    referencias clasificadas y agrupadas por ámbito
spoor explore <name|-> [path] [--compact] [--no-graph] [--session NAME]
    código literal en disco + grafo (3.000 tok por defecto; --compact para metadatos); pasa un stack trace (o `-` para leerlo desde stdin) para mostrar los marcos que fallaron de adentro hacia afuera, con o sin índice, y las preguntas en palabras usan BM25 en dos etapas e informan palabras ausentes o coincidencia débil
spoor graph callers|callees <name> [path]
    llamadores y llamados en el cuerpo (grafo de código automático, respaldo léxico)
spoor graph impact <target|--changed> [path] [--base REF] [--hops N]
    qué puede alcanzar un cambio en un archivo o símbolo (con `--changed --base REF`, compara el merge base con el disco e incluye referencias a definiciones/archivos eliminados); las pruebas afectadas se ordenan por evidencia de nombres de símbolo, rutas e historial opcional de cocambio en git (con el código de soporte al final), los archivos impactados desempatan dentro del mismo salto por historial y hasta 5 archivos sin vínculo de código aparecen en `often changed together, no code link:`
spoor graph path <from> <to> [path] [--max-depth N]
    la cadena más corta de llamadas entre dos símbolos
spoor graph deps [all|importers|dependencies|cycles] [file] [-d PATH]
    quién importa un archivo, qué importa y ciclos de importación
spoor graph dead [path] [--scope PREFIX]
    definiciones a las que nada hace referencia: ni una llamada ni otro texto con su nombre
spoor graph arch [path] [--top N]
    los símbolos centrales y grupos de módulos
```

Los comandos `graph` (salvo el respaldo léxico de `callers`/`callees`) y
`explore` por defecto consultan el grafo de código persistente cuando existe
un índice.

`<name>` puede ser `save`, `Type.save` o `mod::save`. Cuando varios archivos
lo definen, pide uno con su ruta: `mail/smtp.py::save`, o `mail/::save` para
una carpeta. La ruta acota las definiciones. `refs`, y `graph callers` sin
índice, buscan referencias solo por nombre, así que siguen listando todos
los usos.

## Ediciones

```text
spoor edit symbol <file> <symbol> --expected-hash H
                  [--body CODE | --body-file FILE] [--dry-run] [--json]
spoor edit insert <file> <symbol> --expected-hash H
                  [--body CODE | --body-file FILE] [--dry-run] [--json]
spoor edit rename <old> <new> [path] [-g GLOB] [-t TYPE]
                  [--include-strings] [--include-comments] [--apply]
spoor edit replace <pattern> <replacement> [path]
                   [-F] [-g GLOB] [-t TYPE] [--apply]
```

`edit rename` y `edit replace` muestran un diff y no escriben nada hasta que
pases `--apply`. `edit symbol` y `edit insert` escriben de inmediato, pero
solo si el hash que te dio `spoor read` sigue coincidiendo con el archivo. En un
lenguaje reconocido con baja confianza rechazan una definición cuyo final no se
puede determinar, como una función de Lua cerrada con `end`.

## Daemon, agentes y MCP

```text
spoor daemon start [--cache-mb N] | stop | status [--json]
spoor setup [install|remove] [path] [--agent LIST|all] [--scope user|project]
            [-d PATH] [--allow-tools] [--prompt-context]
            [--subagent-snippet] [--dry-run]
spoor doctor [path] [--agent LIST|all] [--scope user|project] [-d PATH] [--json]
spoor completions <bash|zsh|fish|powershell>
    genera autocompletado para shell desde el registro de comandos
spoor hook <pre-tool|session-start|prompt-context> [--agent NAME]
    lo que ejecuta tu agente; no necesitas correrlo
spoor mcp [--timeout 30]
    servidor MCP sobre stdio (7 herramientas)
spoor upgrade [--check] [--version X.Y.Z] [--force] [--dry-run] [-y|--yes]
    instala una versión más nueva tras verificar su checksum; --check solo consulta
spoor uninstall [--keep-integrations] [--dry-run] [-y|--yes]
```

`spoor doctor` busca la entrada propia de spoor en cada configuración que setup
modificó, y falla si ya no está. Si falta alguno de sus hooks, o un archivo
escrito por setup tiene otro contenido, lo indica junto con cómo repararlo, sin
fallar. `--json` incluye estos avisos, y los pasos que te quedan, en `notes`.

`spoor daemon status` y `spoor doctor` exponen el estado del vigilante,
desajustes de entorno (`cache_root`, `SPOOR_CACHE_MB`) y advertencias o errores
recientes del registro local acotado (`daemon.log`, modo `0600`, con rotación a
`daemon.log.1` al alcanzar `1 MiB`): `watcher_healthy`, `watch_errors`,
`degraded_repos`, `env_warnings`, `recent_errors`, `cache_root` y `log_path`.
En `initialize` de MCP, el servidor dispara un calentamiento sin bloqueo del
daemon para espacios de trabajo indexados y vigilados (`rootPath`, `rootUri`,
`workspaceFolders`, `cwd`) sin autoindexar nunca. `spoor uninstall` también
elimina `watched.tsv`, `daemon.log` y `daemon.log.1` del directorio de
ejecución.

## Opciones de búsqueda

| Flag | Significado |
|---|---|
| `-i`, `--ignore-case` | Insensible a mayúsculas (con soporte Unicode, también con `-F`) |
| `-F`, `--fixed-strings` | Cadena literal en vez de regex |
| `-w`, `--word-regexp` | Coincidencias de palabra completa |
| `-U`, `--multiline` | Una coincidencia puede abarcar varias líneas |
| `-e`, `--pattern PATTERN` | Patrón explícito (admite patrones que empiezan con guion; repetible) |
| `-g`, `--glob GLOB` | Solo rutas que coincidan, o excluir con `!` inicial; repetible |
| `-t`, `--type TYPE` / `-T`, `--type-not TYPE` | Solo archivos de un lenguaje, o todos menos esos; repetible |
| `-A N`, `-B N`, `-C N` | Líneas de contexto después, antes o a ambos lados, dentro del presupuesto |
| `--and TERM`, `--not TERM`, `--near N` | Términos que también deben aparecer, que no deben aparecer o a menos de N líneas |
| `--expr EXPR` | Lo mismo como una expresión, como `A AND B NOT C` o `A NEAR/3 B` |
| `--budget N` | Presupuesto de tokens sobre la salida renderizada (alias `--max-tokens`) |
| `--max-per-file N` | Tope de coincidencias mostradas por archivo |
| `--max-files N` | Tope de archivos mostrados |
| `--max-line-chars N` | Trunca líneas largas |
| `--json` | Salida JSON versionada, mejores coincidencias primero |
| `--schema v1\|v2` | Formato JSON: `v2` compacto (por defecto en CLI y MCP) o `v1` heredado |
| `--order ranked\|walk\|recent` | Mejores primero, por ruta o archivos más recientes primero (por defecto: `ranked`, salvo `-l` que transmite rápido) |
| `--cursor TOKEN` | Continúa un resultado ordenado o abre un grupo de su resumen; repite el mismo patrón, ruta y opciones |
| `--overview`, `--no-overview` | Agrega siempre o nunca conteos por carpeta, extensión y archivos principales |
| `--also PATTERN` | Otra búsqueda en la misma llamada y presupuesto, hasta 10 en total |
| `--timeout S` | Límite de tiempo para una llamada con `--also` |
| `--modified-since AGE\|TIME` | Solo archivos cambiados desde entonces, como `2h` |
| `--changed-this-session` | Solo archivos cambiados desde que el daemon empezó a vigilar el repo |
| `--session NAME` | Con `--json`: no repite líneas que `NAME` ya recibió y que se prueben sin cambios |
| `--seen refs\|delta\|full` | Nombra esas líneas, solo las cuenta o las reenvía (por defecto: `refs`) |
| `--stats` | Qué costó la respuesta, en stderr |
| `-c`, `--count` | Rutas de archivo con conteos y aviso de coincidencias omitidas |
| `-l`, `--files-with-matches` | Una ruta plana por línea, salida temprana |
| `--scan` | Fuerza un escaneo paralelo simple |
| `--index` | Exige un índice: sin uno, el aviso pide `spoor index` incluso en repos pequeños |
| `--no-daemon` | Lee `base.bgi` + `delta.bgi` directamente, sin daemon |
| `--fresh` | Fuerza una comprobación de frescura walk+stat en paralelo |
| `--hidden` | También busca en archivos y carpetas ocultas (el índice los cubre) |
| `--no-ignore`, `--include-noise` | Amplía el alcance más allá del índice (declara un escaneo) |
| `--` | Fin de opciones: el siguiente argumento es el patrón, incluso si empieza con `-` |

Flags globales aceptados antes o después de los comandos (donde aplique):
`-d`/`--dir PATH`, `--json`, `--color auto|always|never`, `-q`/`--quiet`,
`--no-daemon`.

Los patrones que empiezan con un guion funcionan de tres maneras:
`spoor search -e '-foo' <repo>`, `spoor search -- '-foo' <repo>`, o
`spoor search '[-]foo' <repo>`.

## Valores por defecto

<Numbers
  items={[
    {value: '2,000', label: 'tokens', note: <code>--budget</code>},
    {value: '5', label: 'coincidencias por archivo', note: <code>--max-per-file</code>},
    {value: '30', label: 'archivos', note: <code>--max-files</code>},
    {value: '180', label: 'caracteres por línea', note: <code>--max-line-chars</code>},
  ]}
/>

`0` significa ilimitado para cada uno. Pasar `--scan` junto con `--index` es
un error de uso (salida 2), igual que una ruta de búsqueda inexistente: una
raíz que no existe nunca se trata en silencio como un resultado vacío.

Cuando nada coincide, las notas en stderr (con `--json`, las claves
`diagnostics` y `suggestions`) indican cuántos archivos se omitieron y por
qué, y qué nombres similares sí coinciden.

## Códigos de salida

| Comando | `0` | `1` |
|---|---|---|
| `search`, `files`, `read`, `def`, `refs`, `graph callers`, `graph callees`, `explore` | Encontrado | Nada encontrado |
| `graph impact`, `graph path`, `graph deps`, `graph dead`, `graph arch`, `changes symbols` | Respondido, aunque esté vacío | No se pudo consultar el grafo de código |
| `changes dangling` | Limpio y completo | Referencia huérfana encontrada o registro incompleto |
| `changes files` | Listado | Nada cambió y el registro está incompleto |
| `edit rename`, `edit replace`, `edit symbol`, `edit insert` | Hecho, o mostrado como diff | Rechazado o fallido |
| `status`, `daemon status` | Índice utilizable, daemon en ejecución | Sin índice, sin daemon |
| Todo lo demás | Correcto | Fallido o cancelado |

`2` siempre significa un error en cómo se invocó el comando, un patrón
rechazado o una carpeta inexistente.

## Variables de entorno

| Variable | Significado | Por defecto |
|---|---|---|
| `SPOOR_CACHE_DIR` | Cambia la ubicación del índice a esta raíz de caché de usuario | sin definir (los nuevos índices viven en `<repo>/.spoor/`; la caché es `~/.cache/spoor/indexes` en Linux, `~/Library/Caches/spoor/indexes` en macOS y `%LOCALAPPDATA%\spoor\indexes` en Windows) |
| `SPOOR_RUNTIME_DIR` | Anula el directorio de ejecución del daemon (`watched.tsv`, `daemon.log`) | `$XDG_CACHE_HOME/spoor` o `~/.cache/spoor` en Linux; `~/Library/Caches/spoor` en macOS; respaldo `/tmp/spoor-runtime-<user>` |
| `SPOOR_MAX_WATCHED_REPOS` | Máximo de repos vigilados fijados (expulsa el más antiguo por LRU sin escribir `nowatch` ni quitarlo de `watched.tsv`; `0` = ilimitado) | `16` |
| `SPOOR_CACHE_MB` | Tope del daemon para contenido en caché de archivos (MiB) | `256` |
| `SPOOR_REPO_IDLE_S` | Desacopla un repo no vigilado tras este tiempo inactivo (s) | `1800` |
| `SPOOR_DAEMON_IDLE_S` | El daemon sale tras este tiempo inactivo (s) sin repos acoplados | `900` |
| `SPOOR_SESSION` | Nombre de la sesión del servidor MCP; en la CLI solo se usa con `--seen` | aleatorio por servidor MCP |
| `SPOOR_SEEN` | MCP: valor por defecto para `seen` (`refs`, `delta` o `full`) | `refs` |
| `SPOOR_STATE_DIR` | Directorio de estado de las integraciones | dir de estado del SO |
| `SPOOR_NO_SETUP` | Instalador: omite la autoconfiguración de agentes si es `1` | sin definir |
| `SPOOR_NO_DAEMON` | Instalador y actualización: omite iniciar/reiniciar el daemon si es `1` | sin definir |
| `SPOOR_NO_PATH` | Windows `install.ps1`: omite modificar el `PATH` de usuario si es `1` | sin definir |

## Reglas de salida útiles

<Mascot pose="found" aside />

- La salida de texto que omite resultados indica cuántos en su última línea.
- En modo texto, los caracteres de control distintos del tabulador se
  muestran como `\u{a}`, y un nombre de archivo que parece una línea de
  salida recibe el prefijo `./`, para que ni nombres ni líneas puedan
  falsificar la salida. `--json` conserva ambos exactos.
- Regex y `-F` comparten un solo motor, así que `-i` y `-w` siguen Unicode
  en ambos (`-F -i año` encuentra `AÑO`).
