# workforce-capacity-planner

**Del pronóstico de actividades al plan de personal: FTE por centro, rol y mes en tres
escenarios, con calendarios de días hábiles de cada país.**

[![CI](https://github.com/josuebernalr49-source/workforce-capacity-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/josuebernalr49-source/workforce-capacity-planner/actions/workflows/ci.yml)
![Python 3.11-3.14](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)
[![Licencia: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

[English](README.md) | **Español**

> **Contexto.** Este repositorio es una re-implementación desde cero de trabajo que hice en el equipo de planeación de negocio de una red de centros de investigación clínica (2026). El sistema original usa datos confidenciales, así que todo lo que hay aquí —centros, estudios, participantes y volúmenes— es sintético, lo genera el código del repositorio, y todos los nombres son ficticios. No se reutilizó código ni datos propietarios.

El código, las gráficas y los libros de Excel están en inglés; esta página explica todo en
español.

## El problema de negocio

Una red de centros de investigación en cinco países lleva un portafolio de estudios.
Operaciones tiene un pronóstico mensual de actividades (visitas, contactos telefónicos,
seguimiento de eventos adversos, consultas de datos...) en tres escenarios y cada mes tiene
que responder una pregunta:

> *¿El personal que tenemos alcanza para el plan? Y si no, ¿dónde, cuándo y en qué rol falta gente?*

Responderla a mano obligaba a cruzar una hoja de pronóstico, los tiempos estándar de cada
centro, una hoja de días hábiles mantenida a mano y la dotación actual. Cada fuente tenía sus
problemas: feriados que cambian de fecha cada año, nombres de actividades que no coinciden,
tiempos estándar duplicados o en cero, estudios cancelados que seguían en el escenario
optimista y reportes de real contra plan que contaban la historia una vez por escenario.

## Qué hace

| Comando | Responde |
|---|---|
| `capacity-planner calendar --compare` | ¿Cuántos días hábiles tiene cada centro por mes y en qué meses se equivoca la hoja manual? |
| `capacity-planner plan --scenario all` | ¿Cuántos FTE necesita cada centro, por rol y mes, en cada escenario? |
| `capacity-planner gap` | ¿Dónde supera el escenario base a la dotación actual, y conviene contratar, cubrir con horas extra o con medio tiempo? |
| `capacity-planner actual-vs-plan --cutoff 2026-11-30` | ¿Cómo continúa el plan a lo ejecutado, sin contar nada dos veces? |
| `capacity-planner demo` | Todo lo anterior, de punta a punta, con datos sintéticos nuevos. |

En el camino valida cada insumo y escribe una sola tabla de **pendientes** (qué está mal,
dónde, cuántas filas, qué archivo corregir y una corrección sugerida), y exporta libros de
Excel con la fecha al inicio del nombre, listos para tablas dinámicas.

## Arquitectura

```mermaid
flowchart LR
    P[plan.csv<br/>3 escenarios] --> PP[prepare_plan]
    S[time_standards.csv] --> RS[resolve_standards]
    M[datos maestros] --> PP & RS
    CFG[(configuración TOML)] --> BD[business_days_table]
    PP & RS & BD --> FTE[compute_fte<br/>detalle]
    FTE --> SUM[resúmenes]
    SUM --> GAP[brecha + recomendación<br/>de contratación]
    H[headcount.csv] --> GAP
    A[actuals.csv] --> AVP[real vs plan]
    PP --> AVP
    PP & RS & GAP & AVP -.-> ISS[[Pendientes]]
    SUM & GAP & AVP & ISS --> XL[(Excel<br/>DuckDB + xlsxwriter)]
```

Más diagramas y el mapa de módulos: [docs/architecture.md](docs/architecture.md) (en inglés).

## Resultados

Todas las cifras salen de la red sintética (semilla 42) de [`data/sample/`](data/sample) y se
reproducen con `python scripts/make_figures.py`.

### FTE requeridos por rol contra la dotación

![FTE requeridos por rol contra la dotación actual](docs/img/01_fte_by_role.png)

A nivel de red, enfermería y digitación superan su dotación de octubre de 2027 a junio de
2028, y subinvestigadores y coordinadores la superan en el pico de abril de 2028, cuando los
estudios en *pipeline* arrancan encima de los que ya están en curso.

| Rol | Dotación | Dic 2026 | Dic 2027 | FTE pico | Mes pico |
|---|---:|---:|---:|---:|---:|
| Principal Investigator | 3.5 | 0.59 | 0.85 | 1.17 | 2028-04 |
| Sub-Investigator | 4.5 | 2.55 | 3.54 | 4.79 | 2028-04 |
| Study Nurse | 6.0 | 3.66 | 5.21 | 7.01 | 2028-04 |
| Study Coordinator | 6.5 | 3.56 | 4.87 | 6.65 | 2028-04 |
| Pharmacist | 1.5 | 0.48 | 0.77 | 1.01 | 2028-04 |
| Lab Technician | 3.0 | 1.48 | 2.03 | 2.77 | 2028-04 |
| Data Entry Specialist | 6.0 | 4.14 | 5.41 | 7.27 | 2028-04 |
| Call Center Agent | 1.5 | 0.57 | 0.60 | 0.83 | 2028-04 |

### Dónde y cuándo falta personal

![FTE faltantes por centro y mes](docs/img/02_gap_heatmap.png)

El total de la red lo esconde, por eso la brecha se calcula por centro y rol, sin compensar
un rol con otro: a BRS le falta personal desde el primer mes y llega al máximo en 2028; el
centro pequeño que solo tiene plan (EVA) necesita cobertura de medio tiempo, no
contrataciones.

FTE faltantes en el peor mes de cada año (suma por rol de las brechas positivas), escenario
Conservative:

| Centro | 2027 | 2028 | 2029 | 2030 | 2031 |
|---|---:|---:|---:|---:|---:|
| ALB | 1.45 | 2.15 | 0.00 | 0.00 | 0.00 |
| BRS | 1.65 | 3.70 | 0.20 | 0.03 | 0.00 |
| CMB | 0.46 | 0.84 | 0.06 | 0.00 | 0.00 |
| DUN | 0.03 | 0.06 | 0.06 | 0.06 | 0.06 |
| EVA | 0.21 | 0.29 | 0.30 | 0.31 | 0.17 |

### Tres escenarios contra la dotación de hoy

![FTE de la red por escenario](docs/img/03_fte_by_scenario.png)

Solo el escenario Optimistic supera la dotación total, pero el Conservative ya deja cortos a
centros y roles concretos (arriba). El plan solo incluye el portafolio actual, sin estudios
nuevos, así que la caída después de 2029 es un piso, no un pronóstico.

| Año (FTE promedio) | Pessimistic | Conservative | Optimistic |
|---|---:|---:|---:|
| 2027 | 16.7 | 23.0 | 28.2 |
| 2028 | 14.4 | 23.8 | 31.9 |
| 2029 | 9.6 | 14.0 | 18.2 |
| 2030 | 7.7 | 9.2 | 11.0 |
| 2031 | 3.1 | 3.2 | 3.8 |
| Mes pico | 20.3 (2028-02) | 31.5 (2028-04) | 38.0 (2028-04) |

### Real contra plan, una serie por escenario

![Real contra plan](docs/img/04_actual_vs_plan.png)

Lo ejecutado aparece una sola vez, hasta la fecha de corte; cada escenario sigue desde ahí.

| Año | Real | Plan Pessimistic | Plan Conservative | Plan Optimistic |
|---|---:|---:|---:|---:|
| 2025 | 21,119 |  |  |  |
| 2026 | 23,549 | 1,915 | 2,027 | 2,097 |
| 2027 |  | 21,976 | 28,168 | 33,248 |
| 2028 |  | 18,333 | 29,204 | 38,433 |
| 2029 |  | 11,891 | 17,262 | 22,981 |
| 2030 |  | 10,200 | 13,051 | 15,578 |
| 2031 |  | 4,233 | 5,691 | 7,848 |

(En 2026 el plan es solo diciembre; lo real va de enero a noviembre.)

## Inicio rápido

```bash
git clone https://github.com/josuebernalr49-source/workforce-capacity-planner.git
cd workforce-capacity-planner
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

capacity-planner generate-data --out data/sample      # insumos sintéticos (semilla 42)
capacity-planner calendar --year 2027 --compare       # días hábiles contra la hoja manual
capacity-planner plan --scenario all                  # FTE por centro, rol y mes
capacity-planner gap                                  # brecha contra dotación y recomendación
capacity-planner actual-vs-plan --cutoff 2026-11-30   # real + plan, sin doble conteo
capacity-planner demo --out output                    # todo, de punta a punta (~4 s)
```

También funciona `python -m capacity_planner ...`, y `--config mi_config.toml` reemplaza la
configuración incluida (centros, cierres, horas por jornada, umbrales).

Un extracto de `capacity-planner demo --out output --run-date 2026-12-15`:

```text
[3/5] Capacity plan, all scenarios
Plan rows used: 10,511 of 10,559  |  detail rows: 50,688  |  computed in 0.2 s
Planned activities with a time standard: 98.5% (4,399 activities cannot be staffed yet)

Network FTE by scenario:
      scenario  avg_fte_2027  peak_fte peak_month
   Pessimistic          16.7      20.3    2028-02
  Conservative          23.0      31.5    2028-04
    Optimistic          28.2      38.0    2028-04

Pending issues (fix them at the source; details in the workbook):
  severity                       issue_type  issues  rows
     error            Missing time standard       5   442
   warning               Duplicate standard       1     2
   warning            Excluded study status       1    48
   warning              Invalid input value       1     1
   warning Standard name not in master data       2    10
   warning   Unknown role in time standards       1     1
   warning                     Zero minutes       2     2

Detail written with duckdb in 0.6 s
Written: output/2026-12-15 Capacity Plan - All scenarios - Detail.xlsx
Written: output/2026-12-15 Capacity Plan - All scenarios - Summary.xlsx

[4/5] Staffing gap
Site-roles that need cover (7 hire(s) recommended):
  site                  role  headcount_fte  peak_required_fte peak_month  months_in_deficit                    action
   BRS           Study Nurse            0.5              1.689    2028-04                 33                      Hire
   BRS Data Entry Specialist            1.0              1.951    2028-04                 24                      Hire
   ALB           Study Nurse            3.0              3.811    2028-04                 16                      Hire
   BRS     Study Coordinator            1.0              1.708    2028-04                 14                      Hire
   BRS      Sub-Investigator            0.5              1.185    2028-04                 24                      Hire
   ALB     Study Coordinator            3.0              3.603    2028-04                 15                      Hire
   ALB Data Entry Specialist            3.5              3.971    2028-04                 11 Part-time or shared cover
  ...

Sensitivity, +/-10% productivity - FTE short at each site-role's peak: 4.9 (better) / 7.1 (base) / 10.0 (worse)
```

(Se recortaron columnas por ancho.) Los libros quedan en `output/`; el notebook
[`notebooks/01_walkthrough.ipynb`](notebooks/01_walkthrough.ipynb) cuenta la misma historia
con la API del paquete (`pip install jupyterlab` para ejecutarlo).

## Estructura del proyecto

```text
workforce-capacity-planner/
├── src/capacity_planner/
│   ├── cli.py, __main__.py       # capacity-planner <comando> / python -m capacity_planner
│   ├── pipeline.py               # run_plan, run_gap, run_actual_vs_plan, run_calendar
│   ├── config.py                 # configuración TOML + validación
│   ├── default_config.toml       # centros, países, cierres, umbrales
│   ├── inputs.py, keys.py        # lectura y conversión de CSV, una sola regla de nombres
│   ├── business_days.py          # calendarios de feriados + comparación con la hoja manual
│   ├── standards.py              # validación de tiempos estándar con sugerencias (difflib)
│   ├── capacity.py               # limpieza del plan, detalle de FTE, resúmenes
│   ├── gap.py                    # brecha contra dotación, recomendación, sensibilidad
│   ├── actual_vs_plan.py         # serie unificada real + plan, control de empalme
│   ├── issues.py                 # registro de pendientes
│   ├── export.py, reports.py     # Excel con fecha en el nombre (DuckDB + xlsxwriter)
│   ├── synthetic.py              # red sintética con semilla y problemas de datos realistas
│   └── figures.py, viz.py        # gráficas del README y del notebook
├── tests/                        # pruebas con pytest (unitarias + CLI de punta a punta)
├── data/sample/                  # insumos sintéticos (CSV)
├── docs/                         # arquitectura, metodología, diccionario de datos, ADR, img/
├── notebooks/01_walkthrough.ipynb
├── scripts/make_figures.py       # regenera docs/img e imprime las tablas
├── .github/workflows/ci.yml      # lint, pruebas (3.11-3.14, Ubuntu + Windows), demo
└── pyproject.toml, Makefile, CHANGELOG.md, LICENSE
```

## Cómo funciona

Para cada escenario, mes, centro, actividad y rol:

```
FTE = cantidad x minutos / 60 / horas_por_jornada(país) / días_hábiles(centro, mes)
```

*20 visitas x 45 min = 15 h = 1.875 jornadas de 8 h; repartidas en 20 días hábiles son
0.094 FTE.*

1. **Calendario**: días de lunes a viernes menos los feriados del país (paquete `holidays`)
   menos los cierres del centro; los feriados que un centro trabaja cuentan como días hábiles.
2. **Plan**: se quitan y se cuentan los escenarios y centros desconocidos, las cantidades no
   positivas, los meses fuera del horizonte y los estudios con estado excluido (*Cancelled*).
3. **Tiempos estándar**: se validan como datos maestros; los roles y nombres desconocidos
   reciben el nombre válido más parecido (difflib), los duplicados siguen una política y las
   actividades planeadas sin tiempo estándar quedan como errores con la cantidad que bloquean.
4. **FTE**: se calcula una vez al nivel más fino y se suma (nunca se promedia) en cada resumen.
5. **Brecha**: por centro, rol y mes; `ceil` de la brecha más una recomendación (*Hire*,
   *Overtime or temporary staff*, *Part-time or shared cover*) y una sensibilidad de ±10 % de
   productividad.
6. **Real contra plan**: lo ejecutado hasta el corte una sola vez y después cada escenario; los
   meses sin datos se listan.

Detalle (en inglés): [metodología](docs/methodology.md) ·
[diccionario de datos](docs/data-dictionary.md) · [arquitectura](docs/architecture.md).

## Pruebas y calidad

* `pytest`: 113 pruebas, ~98 % de cobertura de líneas y ramas (la compilación falla por
  debajo de 90 %). Cubren feriados conocidos y excepciones por centro, FTE calculados a mano,
  sumas en cada agregación, cada validación de tiempos estándar, la aritmética de
  contratación, la ausencia de doble conteo en la serie unificada, las hojas de Excel escritas
  y la CLI de punta a punta.
* Las mismas reglas en SQL: [clinical-planning-database](https://github.com/josuebernalr49-source/clinical-planning-database/blob/main/README.es.md)
  calcula el FTE en DuckDB y obtiene los mismos 6.288 valores, por escenario, centro, cargo y mes
  ([script](https://github.com/josuebernalr49-source/clinical-planning-database/blob/main/scripts/cross_check.py)).
* `ruff check` y `ruff format --check` (pyflakes, pycodestyle, isort, bugbear, pyupgrade...).
* CI en cada push: lint, pruebas en Python 3.11, 3.12, 3.13 y 3.14 (Ubuntu) más Windows, y la
  demo como prueba de humo.
* Funciones públicas tipadas y documentadas; `logging` en la biblioteca y `print` solo en la
  CLI; corre con pandas 2.2 y 3.x.

```bash
make lint      # ruff check + verificación de formato
make cov       # pytest con cobertura
make demo      # corrida completa hacia output/
make figures   # regenera las gráficas del README
```

## Decisiones de diseño

* [ADR 0001 - Los días hábiles se calculan en código, no en una hoja](docs/adr/0001-business-days-in-code.md)
* [ADR 0002 - Una sola fórmula de FTE, calculada al nivel más fino](docs/adr/0002-fte-formula.md)
* [ADR 0003 - Escenarios como planes separados y una sola serie real](docs/adr/0003-scenario-handling.md)
* [ADR 0004 - Los tiempos estándar son datos maestros validados](docs/adr/0004-time-standards-as-master-data.md)

## Impacto en el sistema original

* Reemplacé una hoja manual de días hábiles por calendarios de feriados en código para cuatro países; la comparación reveló 231 centro-meses en los que la hoja manual no coincidía.
* Tiempo de ejecución: ~65 s -> ~13 s; el detalle de ~360 mil filas se escribe en segundos con DuckDB.
* Serie unificada de real + plan por fecha de corte para todos los escenarios, usada en las revisiones mensuales de operaciones.

## Habilidades demostradas

| Competencia de Business Planning Partner | Dónde se ve |
|---|---|
| Planeación de capacidad y de personal | Pronóstico de demanda -> FTE por centro, rol y mes -> brecha y recomendación de contratación ([gap.py](src/capacity_planner/gap.py)) |
| Planeación por escenarios y sensibilidad | Tres escenarios calculados en paralelo, sensibilidad de ±10 % de productividad, dotación según el escenario base |
| Calidad de datos y gobierno de datos maestros | Tiempos estándar validados como datos maestros, una tabla de pendientes con el archivo responsable y la corrección sugerida |
| Manejo de calendarios y supuestos | Calendarios de feriados por país con excepciones por centro, auditados contra la hoja manual |
| Reportes ejecutivos y operativos | Tablas de Excel con fecha listas para tablas dinámicas, gráficas con su tabla, real contra plan para las revisiones mensuales |
| Automatización de procesos | Un proceso manual mensual convertido en un comando con pruebas y CI |
| Ingeniería analítica | pandas, NumPy, DuckDB, Python tipado, pytest, GitHub Actions |

## Hoja de ruta

* Factor de disponibilidad por rol (vacaciones, capacitación, reuniones) y altas y bajas
  planeadas en la dotación.
* Vista de costos: FTE x costo cargado por rol y país para el ciclo de presupuesto.
* Granularidad semanal para centros con picos fuertes dentro del mes.
* Detalle guardado en Parquet y servido a un tablero de BI sencillo.

## Licencia y autor

Licencia MIT; ver [LICENSE](LICENSE). Hecho por **Josue Bernal**
([GitHub](https://github.com/josuebernalr49-source)).
