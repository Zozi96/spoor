---
description: "Instala spoor: instalador de una línea con verificación de sumas, compilación desde fuente con Blood 0.0.30 fijado, doctor y desinstalación."
sidebar_position: 3
---

# Instalación

## Binario precompilado (recomendado)

No requiere Blood ni Clang:

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh
```

<Trail
  stops={[
    {title: 'Descargar', body: 'La última versión para macOS arm64, Linux x86-64 o Linux arm64'},
    {title: 'Verificar', body: <>Su suma SHA-256 contra <code>SHA256SUMS.txt</code></>},
    {title: 'Instalar', body: <>En <code>~/.local/bin/spoor</code></>},
    {title: 'Configurar', body: <>Ejecuta <code>spoor setup</code> para los agentes detectados e inicia el daemon</>},
  ]}
/>

Pasa `--no-setup` (`SPOOR_NO_SETUP=1`) para omitir la autoconfiguración de
agentes, o `--no-daemon` (`SPOOR_NO_DAEMON=1`) para omitir el arranque del
daemon en segundo plano.

Personaliza la versión, el destino, la configuración o el comportamiento del
daemon:

```sh
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh -s -- --version X.Y.Z --dir /usr/local/bin --no-setup --no-daemon
# o: SPOOR_VERSION=X.Y.Z SPOOR_INSTALL_DIR=/usr/local/bin SPOOR_NO_SETUP=1 SPOOR_NO_DAEMON=1
```

## Windows x64 (PowerShell)

Windows x64 se publica como `spoor-X.Y.Z-windows-x86_64.zip`, compilado con
el target experimental de Windows de Blood `0.0.30`. Instálalo con el
instalador de PowerShell de una línea (PowerShell 5.1+ o `pwsh`):

```powershell
irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
```

`install.ps1` descarga la última versión `windows-x86_64.zip` sobre TLS 1.2+,
verifica su SHA-256 contra `SHA256SUMS.txt`, inspecciona el ZIP antes de
extraer `spoor.exe` en `%LOCALAPPDATA%\Programs\spoor`, agrega esa carpeta a
tu `PATH` de usuario, ejecuta `spoor setup` e inicia el daemon en segundo
plano (`spoor daemon start`).

Personaliza la versión, el destino u omite la configuración, el inicio del
daemon o los cambios en `PATH`:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1))) -Version X.Y.Z -Dir C:\tools\spoor -NoSetup -NoDaemon -NoPath
# o: $env:SPOOR_VERSION="X.Y.Z"; $env:SPOOR_INSTALL_DIR="C:\tools\spoor"; $env:SPOOR_NO_SETUP="1"; $env:SPOOR_NO_DAEMON="1"; $env:SPOOR_NO_PATH="1"; irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex
```

Blood `0.0.30` solo publica `linux-x86_64`, `linux-arm64`, `macos-arm64` y
`windows-x86_64`, por lo que `macos-x86_64` y `windows-arm64` aún no tienen
artefacto.

**Límites en Windows:**
- La compilación Windows x64 de Blood `0.0.30` es experimental.
- `install.sh` y `tests/test_install.sh` son solo POSIX; Windows usa `install.ps1` y `tests/test_install.ps1`.
- Crear enlaces simbólicos sin Modo Desarrollador / privilegios elevados no está disponible; las pruebas unitarias específicas de symlinks se detectan y omiten cuando Windows deniega su creación, y las pruebas POSIX de `chmod` / saltos de línea en nombres de archivo no aplican en NTFS.
- Los archivos de ejecución van por defecto a `%LOCALAPPDATA%\spoor`; los índices nuevos viven en `<repo>/.spoor/` por defecto (los linked worktrees de git usan `<gitdir>/spoor/` en POSIX y la caché de usuario en Windows o en carpetas git de solo lectura), conservando los índices existentes en caché bajo `%LOCALAPPDATA%\spoor\indexes`, y `SPOOR_CACHE_DIR` permite forzar esa caché.

## Desde fuente

Requiere Blood **0.0.30** (fijado) y Clang 16+:

```sh
git clone https://github.com/Zozi96/spoor.git && cd spoor
blood pkg fetch
./build.sh            # produce ./spoor
```

En Windows x64, carga el entorno de Visual Studio C++ Build Tools
(`vcvars64.bat`), agrega LLVM (`clang.exe`) y el archivo Windows x64 de Blood
**0.0.30** fijado al `PATH`, y luego ejecuta:

```sh
blood pkg fetch
blood check
blood build spoor.main --release -o ./spoor.exe
```

No hay archivos propios en C ni en Rust: el motor de regex, el recorredor de
directorios y el vigilante del sistema de archivos son paquetes de Blood
fijados en `package.lock`.

## Verificar

```sh
spoor --version   # confirma que el binario funciona
spoor doctor      # audita el binario, el daemon y las integraciones de agentes
```

¿Usas una sesión en la nube o un entorno desechable (Claude Code en la web,
Copilot, Codex Cloud, Cursor, Dev Containers o GitHub Actions)? Consulta
[Entornos en la nube y desechables](./cloud.md).

## Actualizar

`spoor upgrade --check` informa si existe una versión más nueva y
`spoor upgrade` reemplaza el binario en ejecución tras verificación SHA-256 y
reemplazo atómico, luego reinicia el daemon y vuelve a acoplar los
repositorios previamente vigilados (usa `SPOOR_NO_DAEMON=1` para omitir el
reinicio del daemon). El acceso a red ocurre solo cuando lo invocas
explícitamente; no hay comprobaciones en segundo plano.

```sh
spoor upgrade --check
spoor upgrade
```

## Desinstalar

```sh
spoor uninstall            # quita integraciones (salvo --keep-integrations), detiene el daemon y elimina el binario
spoor uninstall --dry-run  # vista previa de todo antes de borrar
```
