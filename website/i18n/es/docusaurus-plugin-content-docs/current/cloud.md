---
description: "Ejecuta spoor en sesiones en la nube y entornos desechables: Claude Code en la web, Copilot cloud agent, Codex Cloud, Cursor, Dev Containers y GitHub Actions."
sidebar_position: 8
---

# Entornos en la nube y desechables

Las sesiones en la nube y los entornos desechables parten de un clon limpio,
sin el binario `spoor`, sin **Index** y sin daemon en ejecución.

## La idea en tres líneas

1. Instala `spoor` y construye el **Index** en el script de preparación del entorno.
2. Guarda la configuración del agente en el repositorio (o ejecuta `spoor setup` durante la preparación).
3. No hace falta nada más: el daemon arranca solo en la primera llamada.

## Claude Code en la web

Pega esto en el **Setup script** del entorno (consulta
[Claude Code en la web](https://code.claude.com/docs/en/claude-code-on-the-web)
y [entornos en la nube](https://code.claude.com/docs/en/cloud-environments)):

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh \
  | sh -s -- --dir /usr/local/bin --no-setup --no-daemon \
  || echo "spoor could not be installed; the session goes on without it"
if [ -d my-repo ] && command -v spoor >/dev/null; then (cd my-repo && spoor index --no-daemon); fi
```

Detalles fáciles de pasar por alto:

- **Dónde y cuándo corre.** El script de preparación se ejecuta en cada nueva
  sesión antes de que arranque Claude, en la carpeta *superior* al repositorio
  clonado — por eso lleva `cd my-repo`.
- **No bloquees el inicio.** Un script que sale con error impide iniciar la
  sesión; por eso se usan `|| echo ...` y el `if [ -d ... ]`.
- **Acceso a red.** Si el entorno restringe la red, permite estos tres dominios
  para que `install.sh` descargue el script, las sumas de verificación y el
  binario:
  - `raw.githubusercontent.com`
  - `github.com`
  - `release-assets.githubusercontent.com` (donde GitHub redirige la descarga)

  Una vez instalado, `spoor` no realiza conexiones de red.

## Configuración en el repositorio

Para que el agente use `spoor` automáticamente en cada clon nuevo, versiona
`.mcp.json` para el servidor MCP y (opcionalmente) ejecuta
`spoor setup --scope project` para escribir hooks con alcance de proyecto.

Si alguien abre el repositorio **sin** `spoor` en `PATH`:

- En una sesión en la nube de Claude Code, `.mcp.json` falla al iniciar con:

  ```text
  Executable not found in $PATH: spoor
  ```

- Cuando `/bin/sh` intenta ejecutar un hook o comando MCP sin `spoor`
  instalado:

  ```text
  /bin/sh: 1: spoor: not found
  ```

El agente continúa con sus herramientas integradas. Si los hooks versionados
molestan a quienes no instalan `spoor`, deja solo `.mcp.json` en el repo o
ejecuta `spoor setup --no-daemon` en el script de preparación para configurar
únicamente al usuario de esa máquina efímera.

## Otros entornos

### Agente en la nube de GitHub Copilot

Crea `.github/workflows/copilot-setup-steps.yml` con un job llamado
**exactamente** `copilot-setup-steps` (consulta
[Personalizar el entorno del agente](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/customize-the-agent-environment)):

```yaml
name: Copilot Setup Steps
on: workflow_dispatch
jobs:
  copilot-setup-steps:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Install spoor and build Index
        run: |
          curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh \
            | sh -s -- --dir /usr/local/bin --no-setup --no-daemon \
            || echo "spoor could not be installed; the session goes on without it"
          if command -v spoor >/dev/null; then spoor index --no-daemon; fi
```

### OpenAI Codex Cloud

Abre **Settings > Codex Cloud > Environments** y añade la instalación y
`spoor index --no-daemon` en el **Install script** del entorno (consulta
[entornos en la nube de Codex](https://developers.openai.com/codex/environments/cloud-environments)).
Con el preset **Package managers**, `github.com` y
`release-assets.githubusercontent.com` están permitidos; agrega
`raw.githubusercontent.com` en **Additional allowed domains**.

### Agentes en la nube de Cursor

Configura `.cursor/environment.json` con `install` (o `baseInstall`) para
instalar `spoor` y ejecutar `spoor index --no-daemon` (consulta el
[ejemplo de agent-readiness en cursor/cookbook](https://github.com/cursor/cookbook/blob/main/software-factory/agent-readiness/README.md),
que documenta `name`, `install` y `start`, y la
[documentación de setup de agentes en la nube](https://cursor.com/docs/cloud-agent/setup),
que documenta `baseInstall`, `install` y `start` — ten en cuenta que esa URL
actualmente muestra documentación de Grok Build / SpaceXSI).

```json
{
  "install": "curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --dir /usr/local/bin --no-setup --no-daemon && spoor index --no-daemon || true"
}
```

### Dev Containers

Agrega una cadena `postCreateCommand` en `.devcontainer/devcontainer.json`
(según la [referencia de Dev Containers](https://containers.dev/implementors/json_reference/),
los comandos en cadena se ejecutan con `/bin/sh` desde `workspaceFolder`):

```json
{
  "postCreateCommand": "curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --dir /usr/local/bin --no-setup --no-daemon && spoor index --no-daemon || true"
}
```

### GitHub Actions

En cualquier job de `.github/workflows/*.yml` (consulta la
[guía rápida de GitHub Actions](https://docs.github.com/en/actions/get-started/quickstart)),
instala `spoor` con `--no-setup --no-daemon` en `/usr/local/bin` y ejecuta
`spoor index --no-daemon` después de `actions/checkout`.

## Fijar una versión

Para descargar exactamente el mismo binario en cada sesión desechable, pasa
`--version X.Y.Z` a `install.sh` (o define `SPOOR_VERSION=X.Y.Z`):

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh \
  | sh -s -- --version X.Y.Z --dir /usr/local/bin --no-setup --no-daemon
```

## Qué esperar

- **Tiempo de indexación.** En `BENCHMARKS.md`, 11 de los 13 repositorios se
  indexan en unos 5 s o menos; el mayor (LLVM, 196.154 archivos) tardó 33,1 s.
- **Estado efímero.** El **Index**, el **Journal** y la memoria de **Session**
  viven en el disco del contenedor y desaparecen al terminar la sesión.
- **Clones superficiales.** Muchos entornos en la nube usan clones superficiales.
  La búsqueda y el **Code Graph** funcionan con normalidad; solo el historial
  opcional de cocambio en git se omite con menos de 200 commits y muestra
  `history: none (shallow clone, N commits)` en `spoor index status`.

## Comprobar que funciona

Dentro del repositorio, ejecuta `spoor doctor` y una consulta del
**Code Graph** (como `spoor graph impact <archivo>`):

```text
$ spoor doctor
binary: /usr/local/bin/spoor
git: /usr/bin/git (2.56.1)
daemon: running (pid 536134, repos 1)
daemon log: /home/user/.cache/spoor/daemon.log
index: active at /workspace/my-repo (/workspace/my-repo/.spoor)
claude: not installed
...
```

(Si ejecutaste `spoor setup`, la línea del agente configurado muestra `ok` en
lugar de `not installed`.)
