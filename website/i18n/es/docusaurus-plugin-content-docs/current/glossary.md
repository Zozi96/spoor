---
sidebar_position: 9
description: "Vocabulario de dominio de spoor: Query, Required Text, Index, Nomination, Scan, Budget, Code Graph y Session."
---

# Glosario

<Terms>
<Term name="Query">

Un patrón compilado (regex o literal `-F`) más sus reglas (sensibilidad a
mayúsculas y palabra completa).

</Term>
<Term name="Required Text">

Las secuencias literales de 3+ bytes que deben aparecer en toda coincidencia
de una Query. Sus trigramas son lo que el Index puede buscar.

</Term>
<Term name="Index">

El par de segmentos binarios (`base.bgi` + `delta.bgi`), normalmente en
`<repo>/.spoor/` (o en la caché de usuario con `SPOOR_CACHE_DIR` o un índice
en caché existente), que guarda rutas, mtimes, tamaños y listas de trigramas.
Guarda hechos, nunca veredictos.

</Term>
<Term name="Nomination">

El conjunto candidato que el Index produce para una Query. La nominación solo
descarta archivos; cada archivo nominado se verifica contra su contenido en
vivo antes de reportar una coincidencia.

</Term>
<Term name="Scan">

Un recorrido y búsqueda paralelos completos sin usar el Index. Se utiliza en
repositorios sin indexar y en alcances que el Index no cubre; siempre se
declara en stderr.

</Term>
<Term name="Budget">

El tope de tokens sobre la salida renderizada (por defecto 2.000 tokens a
4 bytes por token), junto con los topes por archivo (5), archivos por búsqueda
(30) y longitud de línea (180 caracteres). `0` significa ilimitado para cada
uno.

</Term>
<Term name="Code Graph">

Definiciones, importaciones y llamadas (`graph.bgi` + `graph_delta.bgi`),
construidas junto con el Index y leídas desde el texto, sin ningún modelo
involucrado.

</Term>
<Term name="Edge Confidence">

Qué tan segura es una arista del Code Graph: `import_resolved`,
`scope_resolved`, o `name_match` cuando solo coincide el nombre.

</Term>
<Term name="Session">

La conversación de un agente, según la conoce el daemon. Las líneas que ya le
fueron enviadas y que no han cambiado vuelven como referencias cortas.

</Term>
<Term name="Dangling Reference">

Algo que todavía apunta a un archivo eliminado o a una definición que fue
borrada o renombrada.

</Term>
</Terms>

Las decisiones de arquitectura están registradas en los ADRs del repositorio:
[ADR-0001 estructura modular](https://github.com/Zozi96/spoor/blob/main/docs/adr/0001-modular-layout.md),
[ADR-0002 índice binario y daemon](https://github.com/Zozi96/spoor/blob/main/docs/adr/0002-binary-index-and-global-daemon.md),
[ADR-0003 integraciones de agentes](https://github.com/Zozi96/spoor/blob/main/docs/adr/0003-agent-integrations.md),
[ADR-0005 contrato de salida, ranking y sesiones](https://github.com/Zozi96/spoor/blob/main/docs/adr/0005-agent-output-contract-and-ranking.md),
[ADR-0006 grafo de código y ediciones](https://github.com/Zozi96/spoor/blob/main/docs/adr/0006-v03-architecture-and-roadmap.md),
[ADR-0007 hooks](https://github.com/Zozi96/spoor/blob/main/docs/adr/0007-hooks-that-do-not-decide.md).
El vocabulario completo está en
[GLOSSARY.md](https://github.com/Zozi96/spoor/blob/main/GLOSSARY.md).
