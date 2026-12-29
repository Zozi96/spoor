---
description: "Cada benchmark publicado de spoor: búsqueda, indexación, proyectos reales en múltiples lenguajes, grafo de código y tareas de agentes, contra ripgrep, grep, git grep, ag, ugrep, tgrep, bgrep, CodeGraph y Graphify."
sidebar_position: 8
---

# Benchmarks

Elige un corpus y un rival. La carrera abre contra el rival más rápido.
Debajo está cada medición actual, incluidas las que spoor pierde.

<BenchmarkRace />

## Velocidad de búsqueda

<BenchmarkResults topic="search" />

## Construcción y tamaño del índice

<BenchmarkResults topic="index" />

## Lenguajes y proyectos reales

spoor solo, en el proyecto open source más grande de cada lenguaje.

<BenchmarkResults topic="languages" />

## Grafo de código y símbolos

<BenchmarkResults topic="graph" />

## Tareas de agentes y tokens

<BenchmarkResults topic="agents" />

## Cómo leer esto

- **Los tiempos absolutos no se comparan entre ejecuciones.** Distintas
  ejecuciones pueden venir de máquinas distintas. Compara herramientas dentro
  de una misma tabla.
- **Todos los modos de spoor devuelven las mismas coincidencias.** Con el
  daemon, sin él y sin índice, los resultados fueron idénticos en cada
  prueba de paridad.
- **Los conteos de archivos coinciden con ripgrep, con excepciones conocidas.**
  Por defecto spoor omite ruido como archivos `*.min.*`; `--include-noise` los
  vuelve a incluir.
- **Las columnas propias de spoor van en rojo**, y el mejor valor de cada
  comparación va en negrita.

El método, las ejecuciones históricas y la discusión completa están en
[BENCHMARKS.md](https://github.com/Zozi96/spoor/blob/main/BENCHMARKS.md).
Para publicar una nueva ejecución, consulta el
[formato de datos](https://github.com/Zozi96/spoor/blob/main/website/data/benchmarks/README.md).
