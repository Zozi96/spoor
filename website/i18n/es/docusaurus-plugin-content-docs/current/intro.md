---
sidebar_position: 1
description: "spoor es búsqueda de código indexada para agentes de programación, escrita en Blood: índice de trigramas mmap, daemon global, salida con presupuesto de tokens y servidor MCP."
---

# Introducción

:::warning[Bases en pre-alfa, dichas desde el inicio]
spoor está escrito en Blood (pre-alfa) y lee el código como texto, sin
parser ni LSP. No es un reemplazo completo de ripgrep: no tiene lookaround
PCRE, ni coincidencias invertidas, ni salida de reemplazo. La lista completa
está en la página de [Estado y límites](./limits.md).
:::

<Mascot aside />

**spoor** es búsqueda de código indexada para agentes de programación, escrita
en [Blood](https://github.com/anomalyco/blood). Los agentes buscan código
constantemente y lo pagan dos veces: en tiempo real cuando cada consulta
recorre todo el árbol, y en ventana de contexto cuando los resultados llegan
sin límite. spoor ataca ambos problemas:

- **Un índice binario compacto de trigramas `mmap`** (`base.bgi` + `delta.bgi`,
  en `<repo>/.spoor/` por defecto o en la caché de usuario) nomina un conjunto
  pequeño de candidatos por consulta; las coincidencias se verifican en
  paralelo sobre el contenido actual de cada archivo con un motor regex de
  tiempo lineal. El índice guarda hechos, nunca veredictos: un índice
  desactualizado puede incluir de más, nunca oculta una coincidencia.
- **Un grafo de código por cero tokens**, construido en la misma pasada:
  llamadores, impacto, ciclos de importación y código muerto, con un nivel de
  confianza declarado en cada arista.
- **Ediciones con red de seguridad**: los renombrados y reemplazos en varios
  archivos empiezan como un diff y se revierten si alguno falla.
- **Un daemon global por usuario** mantiene los índices mapeados, vigila los
  repos acoplados y comparte una caché LRU acotada de 256 MiB de contenido de
  archivos entre repositorios.
- **Salida pensada para ventanas de contexto**: topes de coincidencias por
  archivo y un presupuesto de tokens medido sobre la salida renderizada, en
  texto, `-l` plano o JSON estable.
- **Un servidor MCP y un conjunto completo de integraciones** para Claude Code,
  Antigravity, Codex, OpenCode, Grok Build, Hermes Agent y Factory Droid, además de la
  configuración MCP para Gemini CLI, GitHub Copilot, Devin, Kiro y Qwen Code.

## Inicio rápido

```sh
# Instalar (binario precompilado, no necesitas la toolchain de Blood)
# macOS / Linux:
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh
# Windows (PowerShell):
# irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex

# Indexar un repositorio una vez
spoor index ~/code/my-repo

# Buscar (enrutado por el daemon automáticamente)
spoor search 'fn handle_request' ~/code/my-repo

# Conectar tus agentes de programación
spoor setup
spoor doctor
```

Siempre que exista un índice válido (incluso en un directorio padre),
`search` lo usa sin importar el tamaño del repositorio. Cuando no existe
índice y el repositorio es pequeño, o cuando filtros más amplios superan el
alcance del índice, spoor pasa a un escaneo y lo avisa en stderr. La
degradación siempre se declara, nunca es silenciosa.

## El nombre

Un rastreador lee el suelo en vez de recorrer todo el bosque. Un índice hace
lo mismo con un repositorio. Las huellas del logo son ese rastro, y el sabueso
que las sigue es [la mascota](./mascot.md).

<GroundPrint />

<NextPages
  pages={[
    {title: 'Instalación', sub: 'Binario precompilado o compilación desde fuente', to: '/docs/install'},
    {title: 'Comandos', sub: 'Opciones, valores por defecto y códigos de salida', to: '/docs/commands'},
    {title: 'Cómo funciona', sub: 'Índice, daemon y presupuesto', to: '/docs/how-it-works'},
  ]}
/>
