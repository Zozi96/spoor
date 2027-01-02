---
sidebar_position: 2
description: "Límites actuales de spoor, dichos desde el inicio: Blood pre-alfa fijado, cobertura de plataformas, sin AST ni PCRE, topes de regex y cuándo el índice no puede ayudar."
---

# Estado y límites actuales

Lee esto antes de adoptarlo. Estos límites también están declarados al
principio del README del repositorio, a propósito.

- **Blood 0.0.30 está en pre-alfa.** spoor está escrito 100% en
  [Blood](https://github.com/anomalyco/blood), un lenguaje joven en pre-alfa
  cuyo compilador y biblioteca estándar evolucionan rápidamente. spoor fija
  Blood **0.0.30** de forma estricta; versiones más nuevas de Blood pueden
  romper la compilación desde fuente hasta que se actualice. Usa el
  instalador de binarios precompilados si no planeas compilar desde fuente.
- **Cobertura de plataformas y CI.** Los binarios precompilados y el CI cubren
  Linux x86-64 / arm64, macOS arm64 y Windows x64, que usa el target
  experimental de Windows de Blood. Blood no tiene target para macOS Intel ni
  Windows arm64, así que spoor no tiene lanzamiento para ellos.
- **Léxico, no AST, y no es un reemplazo completo de `rg`.** Las definiciones
  y el grafo de código se leen desde el texto, sin parser ni LSP, y cada
  arista del grafo declara su nivel de confianza. 20 lenguajes tienen patrones
  propios, además de los componentes de Vue, Svelte y Astro; los demás usan uno
  genérico, marcado como de baja confianza. El grafo no ve las llamadas simples
  a comandos en Shell y PowerShell. En las búsquedas no hay
  salida de reemplazo (`--replace`), coincidencias invertidas (`-v`) ni
  lookaround/backreferences PCRE. El tope de regex es de 4.096 bytes y el
  tope literal `-F` es de 1 MiB. Los hooks de agente dejan pasar sin cambios
  los comandos `grep`/`rg` que no tienen equivalente.
- **Límites del índice, frescura y caché.** Sin índice, cada búsqueda
  escanea; los hooks de agente permanecen inactivos en repositorios sin
  indexar con menos de 500 archivos examinables. Una vez indexado, el índice
  se usa sin importar el tamaño. La frescura depende de mtime + tamaño, así
  que una edición que preserve ambos requiere `spoor index --rebuild`. El
  índice cubre archivos ocultos, pero `--no-ignore`, `--include-noise` y las
  consultas sin texto requerido caen en un escaneo y lo avisan en stderr.
  Nombrar una carpeta que el Índice padre deja fuera (reglas de exclusión
  o ruido) la lee directamente y explica por qué en lugar de devolver
  resultados vacíos; los modos exclusivos del Grafo de Código informan
  que la carpeta no está en el grafo. Los linked worktrees de git
  anidados se omiten como ruido (salvo con `--include-noise`), y la
  búsqueda hacia arriba del Índice se detiene en un linked worktree para
  no reutilizar el Índice del checkout principal; los submódulos y clones
  anidados conservan su comportamiento. La caché LRU del daemon omite
  archivos individuales mayores de 4 MiB.
- **Ayudante opcional de `git`.** spoor sigue siendo un único binario que
  no necesita nada instalado. Cuando `git` está presente en un directorio
  absoluto de `PATH`, spoor puede ejecutarlo en modo de solo lectura y
  aislado (`src/git/`) para comparaciones explícitas contra ramas y señales
  de historial en segundo plano: nunca en hooks, nunca ejecutando programas
  elegidos por el repositorio (`core.fsmonitor`, hooks, paginadores,
  filtros, `textconv`, `diff.external`, `gpg.program`), nunca accediendo a
  la red (`GIT_NO_LAZY_FETCH=1`, `GIT_ALLOW_PROTOCOL=none`), nunca el `git`
  que traiga el propio repositorio, y rechazando redirecciones de
  `core.worktree`. Sin `git`, en clones superficiales o si se agota el
  tiempo, spoor explica qué falta.
- **Esquemas de agentes en rápido movimiento.** Los formatos de hooks y plugins
  de los agentes de programación externos cambian con frecuencia; ejecuta
  `spoor doctor` en cualquier momento para verificar las integraciones
  instaladas.
