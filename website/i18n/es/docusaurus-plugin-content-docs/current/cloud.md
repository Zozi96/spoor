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

- **Dónde y cuándo corre.** El script de preparación se ejecuta antes de que
  arranque Claude, en la carpeta *superior* al repositorio clonado — por eso
  lleva `cd my-repo`. Las sesiones siguientes pueden partir de una copia
  guardada de su resultado sin volver a ejecutarlo. El **Index** de esa copia es
  entonces más antiguo que el clon, y el daemon lo pone al día en la primera
  llamada.
- **No bloquees el inicio.** Un script que sale con error puede impedir que la
  sesión inicie; por eso se usan `|| echo ...` y el `if [ -d ... ]`.
- **Acceso a red.** La lista por defecto de un entorno con red restringida ya
  incluye lo que `install.sh` necesita para el script, las sumas de verificación
  y el binario. Si la tuya es más estrecha, permite estos tres dominios:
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

Crea `.github/workflows/copilot-setup-steps.yml` en la rama por defecto, con un
job llamado **exactamente** `copilot-setup-steps` (consulta
[Personalizar el entorno del agente](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/customize-the-agent-environment)):

```yaml
name: Copilot Setup Steps
on: workflow_dispatch
jobs:
  copilot-setup-steps:
    runs-on: ubuntu-latest
    permissions:
      contents: read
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
`spoor index --no-daemon` en el script que prepara el entorno (consulta
[entornos en la nube de Codex](https://developers.openai.com/codex/environments/cloud-environments)).
Si ahí el acceso público a internet está restringido, permite los tres dominios
de arriba: el preset **Package managers** cubre algunos sitios de descarga, y el
resto va en **Additional allowed domains**.

### Agentes en la nube de Cursor

Configura `.cursor/environment.json` con un comando `install` que instale
`spoor` y ejecute `spoor index --no-daemon`. Cursor lo ejecuta desde la raíz del
proyecto cada vez que construye el entorno (consulta
[Cloud environment setup](https://cursor.com/docs/cloud-agent/setup)):

```json
{
  "install": "curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --dir /usr/local/bin --no-setup --no-daemon && spoor index --no-daemon || true"
}
```

### Dev Containers

Agrega una cadena `postCreateCommand` en `.devcontainer/devcontainer.json`. Una
cadena pasa por un shell, en la carpeta del proyecto (consulta la
[referencia de Dev Containers](https://containers.dev/implementors/json_reference/)):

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
