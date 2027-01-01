---
description: "Integraciones nativas de spoor para Claude Code, Antigravity, Codex, OpenCode, Grok Build, Hermes, Factory Droid, Gemini CLI, GitHub Copilot, Devin, Kiro y Qwen Code: setup, doctor, remove y política de hooks."
sidebar_position: 7
---

# Integraciones

Un solo binario conecta spoor con doce agentes de programación, por completo
sin red:

| Agente | Qué se instala |
|---|---|
| **Claude Code** | Entrada MCP en `~/.claude.json`, hooks en `~/.claude/settings.json`, skill |
| **Antigravity** | Plugin autónomo bajo `~/.gemini/config/plugins/spoor/` (manifiesto, hooks, skill, reglas) |
| **Codex** | `[mcp_servers.spoor]` en `config.toml`, `hooks.json`, skill, bloque gestionado en `AGENTS.md` |
| **OpenCode** | Plugin + entrada MCP; detecta automáticamente esquemas V2 (`mcp.servers`) vs V1 (`mcp`) y soporta `opencode.jsonc` |
| **Grok Build** | Configuración TUI en `~/.grok/`, más la app de escritorio basada en Cursor en `~/.cursor/` cuando está presente |
| **Hermes Agent** | Plugin Python sin dependencias, `mcp_servers.spoor` + `plugins.enabled` en `config.yaml`, skill |
| **Factory Droid** | Entrada MCP en `~/.factory/mcp.json`, hooks en `~/.factory/settings.local.json`, skill, bloque gestionado en `AGENTS.md` |
| **Gemini CLI** | Entrada MCP en `~/.gemini/settings.json` |
| **GitHub Copilot** (VS Code, CLI, JetBrains) | Entrada MCP en `~/.copilot/mcp-config.json`, `.vscode/mcp.json` en un proyecto y el `mcp.json` de JetBrains cuando está presente |
| **Devin** (Desktop, antes Windsurf, y CLI) | Entrada MCP en `~/.config/devin/mcp_config.json`, también en `~/.codeium/windsurf/mcp_config.json` cuando esa carpeta existe, más `.devin/mcp_config.json` y una regla en un proyecto |
| **Kiro** | Entrada MCP en `~/.kiro/settings/mcp.json`, más un archivo de steering en un proyecto |
| **Qwen Code** | Entrada MCP en `~/.qwen/settings.json` |

```sh
spoor setup                                   # cada agente detectado, ámbito de usuario
spoor setup --agent claude,opencode           # un subconjunto
spoor setup --scope project                   # en el proyecto actual en su lugar
spoor setup --dry-run                         # muestra cada archivo que cambiaría
spoor setup --agent claude --allow-tools      # también permite las herramientas de solo lectura en Claude Code
spoor setup --agent claude --subagent-snippet # indicación breve de la CLI para subagentes sin MCP
spoor doctor                                  # audita todas las integraciones instaladas
spoor setup remove                            # deshace exactamente lo que registró setup
```

## Propiedades de seguridad

- **Ediciones no destructivas**: las configuraciones JSON/JSONC, TOML, YAML y
  Markdown se fusionan, no se reemplazan. Una configuración que no puede
  leerse ni decodificarse nunca se sobrescribe: setup falla para ese agente y
  deja el archivo intacto.
- **Idempotente**: ejecutar setup dos veces produce los mismos archivos.
- **Rastreado**: cada archivo creado y cada configuración modificada se
  registra en `integrations.json`, así que `spoor setup remove` y
  `spoor uninstall` deshacen solo los cambios propios de spoor.
- **Los hooks fallan en abierto**: cualquier cosa que el hook no reconozca o
  no pueda reemplazar por una búsqueda equivalente se ejecuta sin cambios.
- **Los hooks no deciden**: una nota sobre una edición o un borrado nunca lo
  aprueba. Tu agente pide permiso igual que lo haría sin spoor.

## Qué hacen los hooks

Los primeros siete agentes de la tabla tienen hooks o un plugin; los otros cinco
usan spoor solo a través de MCP.

<HookFigure />

| Evento | Comportamiento |
|---|---|
| Antes de una búsqueda | En un repo con índice, o con 500+ archivos examinables, redirige las herramientas de búsqueda del agente y comandos independientes `rg`, `grep`, `egrep`, `fgrep`, `git grep`, `ag`, `ack`, `find` y `fd` a spoor, cuando spoor encuentra lo mismo que encontrarían |
| Antes de editar o borrar | Agrega una nota cuando la definición se usa en 15+ archivos, o cuando algo sigue haciendo referencia a lo que desaparece |
| Al iniciar sesión | Prepara el daemon y acopla repos vigilados si existe índice; inicia la indexación en segundo plano para un nuevo worktree vinculado de un checkout principal indexado y vigilado (anunciado; desactívalo con `SPOOR_WORKTREE_INDEX=0` o `spoor index drop`); sugiere `spoor index` en repos grandes sin indexar |
| Al iniciar subagente (Claude Code) | En un repo indexado, indica al subagente pasar `session="agent-<id>"` en llamadas a `search_code`, `read_code` y `graph` sobre la conexión MCP compartida; silencioso sin índice o sin `agent_id` seguro |

Factory Droid redirige solo comandos de terminal, y solo cuando la sesión usa el
nivel de autonomía High. No recibe notas, porque no tiene dónde mostrarlas al
modelo.

Los pipelines, las búsquedas en un solo archivo, los flags o patrones sin
equivalente y las búsquedas en carpetas ignoradas o generadas se ejecutan tal
cual.

`spoor setup --agent claude,codex --prompt-context` agrega un hook más,
desactivado por defecto y experimental: cuando un prompt nombra un símbolo o una
ruta, agrega un extracto breve del grafo de código. En nuestras pruebas no redujo
el costo, así que no se recomienda por defecto.

## Pasos que solo puedes hacer tú

- **Claude Code** pide permiso antes de cada llamada a spoor hasta que una
  regla lo permita, y mientras tanto el hook deja las búsquedas en `Grep`.
  En una terminal, `spoor setup` pregunta si quieres permitir las cinco
  herramientas que solo leen, y la respuesta por defecto es no. Sin terminal
  no pregunta: ejecuta `spoor setup --agent claude --allow-tools`. Las reglas de denegación
  `Read(...)` no aplican a las herramientas MCP, así que spoor podría leer un
  archivo protegido por una de ellas. Con `--scope project`, Claude Code
  aplica `permissions.allow` del proyecto solo después de confiar en el
  workspace (para `claude -p` sin interfaz, pasa `--allowedTools` o usa
  ámbito de usuario).
- **Codex** omite hooks nuevos hasta que los apruebes en `/hooks`.
- **Devin** pide permiso antes de cada llamada MCP hasta que permitas la
  herramienta o el servidor.
- **Factory Droid** puede pedir permiso antes de cada llamada a spoor, según el
  nivel de autonomía de la sesión.
- **Hermes Agent** carga plugins desde un proyecto solo con
  `HERMES_ENABLE_PROJECT_PLUGINS=1`.

El repositorio también incluye manifiestos de plugin y marketplace para los
primeros seis agentes, si prefieres instalar desde un checkout:

```sh
claude plugin marketplace add Zozi96/spoor && claude plugin install spoor@spoor
codex plugin marketplace add Zozi96/spoor && codex plugin add spoor@spoor
npx skills add Zozi96/spoor
```

En Claude Code y Codex, usa el plugin o `spoor setup`, no ambos.

Lectura adicional en el repositorio:
[matriz de capacidades](https://github.com/Zozi96/spoor/blob/main/docs/integrations/README.md),
[configuración delegada al agente](https://github.com/Zozi96/spoor/blob/main/docs/integrations/agent-setup.md),
[configuración manual](https://github.com/Zozi96/spoor/blob/main/docs/integrations/manual-setup.md),
[ADR-0003](https://github.com/Zozi96/spoor/blob/main/docs/adr/0003-agent-integrations.md),
[ADR-0007](https://github.com/Zozi96/spoor/blob/main/docs/adr/0007-hooks-that-do-not-decide.md).
