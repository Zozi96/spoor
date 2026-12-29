---
description: "Integraciones nativas de spoor para Claude Code, Antigravity, Codex, OpenCode, Grok Build y Hermes: setup, doctor, remove y política de hooks."
sidebar_position: 7
---

# Integraciones

Un solo binario conecta spoor con seis agentes de programación, por completo
sin red:

| Agente | Qué se instala |
|---|---|
| **Claude Code** | Entrada MCP en `~/.claude.json`, hooks en `~/.claude/settings.json`, skill |
| **Antigravity** | Plugin autónomo bajo `~/.gemini/config/plugins/spoor/` (manifiesto, hooks, skill, reglas) |
| **Codex** | `[mcp_servers.spoor]` en `config.toml`, `hooks.json`, skill, bloque gestionado en `AGENTS.md` |
| **OpenCode** | Plugin + entrada MCP; detecta automáticamente esquemas V2 (`mcp.servers`) vs V1 (`mcp`) y soporta `opencode.jsonc` |
| **Grok Build** | Configuración TUI en `~/.grok/`, más la app de escritorio basada en Cursor en `~/.cursor/` cuando está presente |
| **Hermes Agent** | Plugin Python sin dependencias, `mcp_servers.spoor` + `plugins.enabled` en `config.yaml`, skill |

```sh
spoor setup                                   # cada agente detectado, ámbito de usuario
spoor setup --agent claude,opencode           # un subconjunto
spoor setup --scope project                   # en el proyecto actual en su lugar
spoor setup --dry-run                         # muestra cada archivo que cambiaría
spoor setup --agent claude --allow-tools      # también permite las herramientas de solo lectura en Claude Code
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

<HookFigure />

| Evento | Comportamiento |
|---|---|
| Antes de una búsqueda | En un repo con índice, o con 500+ archivos examinables, redirige las herramientas de búsqueda del agente y comandos independientes `rg`, `grep`, `egrep`, `fgrep`, `git grep`, `ag`, `ack`, `find` y `fd` a spoor, cuando spoor encuentra lo mismo que encontrarían |
| Antes de editar o borrar | Agrega una nota cuando la definición se usa en 15+ archivos, o cuando algo sigue haciendo referencia a lo que desaparece |
| Al iniciar sesión | Prepara el daemon y acopla repos vigilados si existe índice; sugiere `spoor index` en repos grandes sin indexar; nunca modifica el repositorio |

Los pipelines, las búsquedas en un solo archivo, los flags o patrones sin
equivalente y las búsquedas en carpetas ignoradas o generadas se ejecutan tal
cual.

## Pasos que solo puedes hacer tú

- **Claude Code** pide permiso antes de cada llamada a spoor hasta que una
  regla lo permita, y mientras tanto el hook deja las búsquedas en `Grep`.
  Para permitir las cinco herramientas que solo leen, ejecuta
  `spoor setup --agent claude --allow-tools`. Las reglas de denegación
  `Read(...)` no aplican a las herramientas MCP, así que spoor podría leer un
  archivo protegido por una de ellas. Con `--scope project`, Claude Code
  aplica `permissions.allow` del proyecto solo después de confiar en el
  workspace (para `claude -p` sin interfaz, pasa `--allowedTools` o usa
  ámbito de usuario).
- **Codex** omite hooks nuevos hasta que los apruebes en `/hooks`.
- **Hermes Agent** carga plugins desde un proyecto solo con
  `HERMES_ENABLE_PROJECT_PLUGINS=1`.

El repositorio también incluye manifiestos de plugin y marketplace para los
seis ecosistemas, si prefieres instalar desde un checkout:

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
