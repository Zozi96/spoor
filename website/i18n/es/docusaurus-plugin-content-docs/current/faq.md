---
sidebar_position: 10
description: "Preguntas frecuentes sobre spoor: alcance frente a ripgrep, índices desactualizados, el daemon, plataformas, Blood pre-alfa fijado y desinstalación completa."
---

# Preguntas frecuentes

## ¿Es spoor un reemplazo de ripgrep?

<Mascot pose="lost" aside />

<BloodStamp cut={1}>No por completo</BloodStamp> Para búsquedas hechas por agentes en repositorios indexados o grandes, ese es el propósito. No es un reemplazo total de `rg`: no tiene `--replace`, ni coincidencias invertidas, ni lookaround PCRE. Consulta [Estado y límites](./limits.md). Para búsquedas puntuales en directorios pequeños sin indexar se aparta a propósito y escanea (o deja trabajar a tus herramientas habituales: el hook solo redirige cuando existe un índice o el repo tiene 500+ archivos).

## ¿Puede un índice desactualizado ocultar una coincidencia?
<BloodStamp cut={2}>No</BloodStamp> El índice solo nomina candidatos a partir de hechos almacenados (rutas, mtimes, tamaños, trigramas); cada coincidencia reportada se verifica contra el contenido actual del archivo, y en modo daemon los eventos de vigilancia se drenan antes de cada consulta. La única excepción real es una edición que conserve tanto mtime como tamaño; `spoor index --rebuild` la cubre.

## ¿Qué pasa con un índice en un formato anterior?
<BloodStamp cut={3}>Se reconstruye</BloodStamp> Cuando cambia el formato del índice, spoor detecta el índice antiguo, escanea en su lugar avisándolo y el siguiente `spoor index` lo reconstruye.

## ¿Es seguro dejar el daemon corriendo?
<BloodStamp cut={4}>Sí</BloodStamp> Solo se enlaza a `127.0.0.1` en un puerto efímero y exige un token de 256 bits en cada RPC (guardado en un archivo `0600` dentro de un directorio de ejecución `0700`). Los repositorios indexados se mantienen vigilados en segundo plano por defecto para que sus índices no queden desactualizados; ejecuta `spoor index unwatch <repo>` para excluir uno (los repos sin vigilar se desacoplan tras 30 minutos inactivos y el daemon sale tras 15 minutos inactivo sin nada acoplado). `spoor daemon stop` vuelca todos los cambios pendientes antes de salir.

## ¿Qué plataformas están soportadas?
<BloodStamp cut={1}>macOS, Linux y Windows</BloodStamp> Binarios precompilados: macOS arm64, Linux x86-64, Linux arm64 y Windows x64, todos compilados y probados en CI. La versión de Windows usa el target experimental de Windows de Blood. No hay versión para macOS Intel ni Windows arm64.

## Blood está en pre-alfa. ¿Hace eso riesgoso a spoor?
<BloodStamp cut={2}>La versión está fijada</BloodStamp> spoor fija Blood 0.0.30 exactamente, se distribuye como un único binario precompilado (nada que compilar para el usuario final) y todo su comportamiento está cubierto por suites unitarias, CLI, MCP, instalador, integración y paridad que corren en tres targets de SO en cada versión.

## ¿Funciona en sesiones en la nube?
<BloodStamp cut={4}>Sí</BloodStamp> Instala el binario y construye el **Index** en el script de preparación del entorno; el daemon arranca en la primera llamada y no requiere red tras instalar. Consulta [Entornos en la nube y desechables](./cloud.md).

## ¿Cómo elimino todo lo que instaló spoor?
<BloodStamp cut={3}>Dos comandos</BloodStamp> `spoor setup remove` deshace las integraciones con agentes; `spoor uninstall` además detiene el daemon y elimina el binario. `spoor index drop <repo>` elimina el índice de un solo repositorio.
