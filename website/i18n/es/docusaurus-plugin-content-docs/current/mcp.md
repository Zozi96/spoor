---
description: "El servidor MCP de spoor: search_code, find_files, read_code, graph, workspace_changes, edit_code, index_manage, configuración del host y protección de timeout."
sidebar_position: 6
---

# Servidor MCP

`spoor mcp` ejecuta un servidor Model Context Protocol sobre stdio con siete
herramientas anotadas:

| Herramienta | Anotaciones | Propósito |
|---|---|---|
| `search_code` | solo lectura, idempotente | Búsqueda por regex, literal, booleana y de proximidad, con todos los flags de búsqueda de la CLI |
| `find_files` | solo lectura, idempotente | Nombres de archivo, rutas, globs y tipos, directo desde la memoria del daemon (`spoor.files/v1` con `json: true`) |
| `read_code` | solo lectura, idempotente | Una definición, un rango de líneas o el esquema de un archivo, con hashes de contenido (`spoor.read/v1`) |
| `graph` | solo lectura, idempotente | Símbolos y grafo de código, por `mode`: `explore`, `def`, `refs`, `callers`, `callees`, `impact`, `call_path`, `file_deps`, `dead_code`, `arch_map` |
| `workspace_changes` | solo lectura, idempotente | Qué cambió, por `mode`: `files`, `symbols`, o referencias `dangling` hacia lo borrado, renombrado o eliminado; pasa `base` (p. ej. `"main"`) para comparar el merge base con el disco, en lugar de `since_ms`, `deleted` y `removed_defs` (`spoor.changes/v1`) |
| `edit_code` | destructiva | Renombra, reemplaza, edita o inserta (`op`); las ediciones de varios archivos empiezan como un diff en seco |
| `index_manage` | destructiva, idempotente | El índice, por `action`: `status`, `build`, `watch`, `unwatch` o `drop` (timeout mínimo de 60 s) |

La respuesta `initialize` incluye `instructions` que indican a los hosts
preferir `graph` y `search_code` en repositorios indexados o grandes, y
ampliar los filtros antes de declarar ausente un símbolo. Cuando una búsqueda
no puede usar el índice, la respuesta añade un segundo bloque de texto
explicando por qué, para que el agente no confunda un resultado acotado con
una ausencia global.

`graph` con `mode: "callers"` imprime cada llamador con el texto de su
llamada cuando todos caben en el presupuesto, y una línea por archivo en caso
contrario. Una lista completa termina con un `text check`: cuántos archivos
indexados contienen el nombre y cada lugar que ningún llamador listado cubre.

`def`, `refs`, `callers`, `callees`, `explore` e `impact` aceptan un `target`
en un solo archivo como `path/file.py::name`, cuando varios archivos definen
ese nombre. En `impact`, `affected_tests` ordena los archivos de prueba reales
antes de `test support` usando aristas del grafo, nombres de símbolo
verificados en vivo, coincidencia de rutas y (cuando existe `history.bgi`) el
historial de cocambio en git como tercera lista RRF que solo reordena pruebas
ya descubiertas; cada entrada incluye `reasons`
(`caller`, `importer`, `subclass`, `names_symbol`, `path_match`), con `hop: 0`,
`via` vacío y `confidence: "name_match"` o `"none"` cuando no hay arista en el
grafo. El historial también desempata dentro del mismo salto en
`impacted_files` y añade hasta 5 archivos sin vínculo (`>= 3` commits
compartidos) como `often changed together, no code link:`
(`changed_together: [{path, commits, of}]` en JSON). Para preguntas en palabras, `explore` ordena bloques de inicio de
archivo y por definición con BM25 en dos etapas, informa palabras ausentes y
`weak match` en texto, y añade `concept: {words, missing, weak}` en JSON.
Tras un fallo, pasa el stack trace completo como `target` a `explore`:
reconoce 10 formatos de lenguaje, empareja rutas de otra máquina por sufijo,
muestra primero la definición donde se lanzó el error (de adentro hacia
afuera y causa raíz primero en errores encadenados), conserva la deduplicación
de **Session** y devuelve `query_kind: "stack_trace"` con `frames` (`found`,
`moved`, `gone`, `ambiguous`, `outside`) en JSON. Un marco `ambiguous` nombra
hasta 4 `candidates` y cuenta el resto en `omitted_candidates`.

`search_code`, `find_files` y `graph` le piden a Claude Code cargarlas en
cada sesión. Las otras cuatro piden no hacerlo, de modo que sus esquemas no
cuestan contexto hasta que el agente las necesite.

Apunta cualquier host MCP al binario:

```json
{ "mcpServers": { "spoor": { "command": "spoor", "args": ["mcp"] } } }
```

`search_code` acepta el conjunto completo de parámetros: `pattern`, `path`,
`fixed`, `ignore_case`, `word`, `budget`, `max_per_file`, `max_files`,
`max_line_chars`, `files_only`, `files_with_matches`, `globs`, `types`,
`types_not`, `before_context`, `after_context`, `context`, `multiline`,
`must`, `must_not`, `near_lines`, `expr`, `hidden`, `no_ignore`,
`include_noise`, `scan`, `index`, `no_daemon`, `fresh`, `json`, `schema`
(`v2` por defecto), `cursor`, `order`, `overview`, `also`, `modified_since`,
`changed_this_session`, `seen`, `session`.

Los resultados se ordenan por relevancia: definiciones primero, luego otro
código, documentación, pruebas y archivos vendoreados. Cuando una página
termina antes que el resultado, su última línea trae el cursor hacia la
siguiente; repite la llamada pasándolo como `cursor`. Cuando la mayoría de
muchos archivos quedan fuera, un resumen agrupa los conteos por carpeta,
extensión y archivos principales, cada uno con su propio cursor.

Una búsqueda sin resultados dice cuántos archivos omitió y por qué (reglas de
ignore, ocultos, ruido, binarios, fuera de la ruta), si el índice está
atrasado respecto a los archivos y qué nombres similares sí coinciden y con
qué frecuencia. Con `json`, estos campos son `diagnostics` y `suggestions`.

## Memoria de sesión

El daemon recuerda qué líneas se enviaron a cada sesión. Las líneas probadas
como sin cambios vuelven como referencias, por ejemplo
`[in context: src/auth.rs:40-41, unchanged]`, dejando espacio para las
nuevas. Los archivos que cambiaron desde entonces se marcan y sus líneas se
reenvían. Sin prueba —por ejemplo tras reiniciar el daemon— se envía todo.

<SessionMemoryFigure />

- `seen`: `refs` (por defecto), `delta` (las líneas conocidas solo se
  cuentan) o `full` (reenvía todo). `SPOOR_SEEN` en el entorno del servidor
  define el valor por defecto; `full` desactiva esta función.
- `session`: por defecto, cada proceso servidor es una sesión. Los subagentes
  que compartan servidor deberían pasar un nombre propio, o `seen: "full"`.
  En Claude Code, el hook `SubagentStart` indica `session="agent-<id>"`
  automáticamente en repositorios indexados.

Cuando un host compacta o limpia una conversación, el hook `SessionStart` de
spoor olvida ese `session_id` coincidente (mediante `SPOOR_SESSION` si está
definido), o recurre a los asientos de ese repositorio si es anónimo, o a
todas las sesiones si no está indexado. Los plugins de OpenCode y Hermes avisan
de una compactación del mismo modo. En repositorios indexados,
`SessionStart` prepara el daemon, acopla los repos vigilados (incluyendo
workspaces multi-raíz) y en repos de 20+ archivos emite un `hot map` compacto
(&lt; 250 tokens); editar una definición de Nivel 1 referenciada en 15+ otros
archivos agrega una nota que apunta a `graph`. Ni bloquea ni aprueba la
edición. Un agente que pierda su contexto sin avisar debe pasar
`seen: "full"`.

## Protección de timeout

El servidor supervisa un subproceso `mcp-worker` terminable. Las consultas
lineales baratas se delegan al daemon para ejecutarse a velocidad de RAM; los
patrones PikeVM costosos son nominados por el daemon y verificados localmente
en el worker, de modo que el timeout puede abortarlos limpiamente sin tirar
el servidor. Una búsqueda que supera los **10 segundos** (por defecto) se
detiene y devuelve un error de herramienta sin resultados; súbelo para
repositorios muy grandes. `spoor search` en la CLI no tiene timeout.

```sh
spoor mcp --timeout 30
# o en la configuración del host: "args": ["mcp", "--timeout", "30"]
```

La mayoría de los usuarios nunca ejecutan esto directamente: `spoor setup`
registra el servidor en cada agente detectado. Consulta
[Integraciones](./integrations.md).
