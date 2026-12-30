# Project Plan: Gate Allocation Under Uncertain Arrival + Turnaround Times

Owner: Vu Hoang Quoc Bao | Started: Nov 2026 | Status: data layer done, modelling next

## 1. One-liner
- Forecast uncertain arrival time + uncertain gate occupancy (turnaround) with calibrated intervals -> turn intervals into cost-aware gate allocation decisions -> stress-test with matched controls.
- Main case: aircraft -> gates at DFW (Dallas/Fort Worth), public data only.
- Headline: "Calibrated uncertainty, turned into cost-aware decisions, stress-tested with matched controls."

## 2. Architecture
```
core/        domain-free: never imports flight-specific names
  schema     -> Entity | Resource | Compatibility
  forecast   -> quantile models (arrival offset + duration) + conformal calibration
  margins    -> newsvendor critical ratio, per-entity buffers
  allocate   -> greedy rules | CP-SAT | (RL policy later)
  simulate   -> replay engine, Gymnasium interface (reset | step)
  evaluate   -> pinball | coverage | oracle gap | shock curves
adapters/
  flights/   -> BTS + METAR -> core schema
```
- Generic schema:
  + Entity: id | scheduled_start | scheduled_end | size | features | (labels: actual_start, actual_end)
  + Resource: id | size / capacity
  + Compatibility: entity size vs resource size
- Leak test: if core needs a field like tail_number, the abstraction leaked
- Why domain-agnostic: any "uncertain arrivals -> limited resources" problem can plug in a new adapter

### 2.1 Mapping (flights)
| Core | Flights |
|---|---|
| Entity | Aircraft arrival |
| Resource | Gate |
| Compatibility | Aircraft size vs gate |
| Uncertain start | Arrival delay (ArrDelay) |
| Uncertain duration | Turnaround (block-in -> next block-out, same tail) |
| Allocation | Discrete intervals, no overlap |

## 3. Scope
- In:
  + DFW, AA (American Airlines) network incl. regional partners, arrivals, domestic, 2018+
  + Forecast horizon: 2 hours before scheduled arrival (to confirm)
  + Gates simulated | arrival + turnaround times real
- Out:
  + International flights | multi-airline gate sharing | any non-public data

## 4. Data
- (a) BTS (Bureau of Transportation Statistics) Marketing Carrier On-Time Performance, Jan 2018 to Sep 2026: in bronze (105 monthly zips)
  + Target: ArrDelay (signed) | duration: block-in -> next block-out of same tail at DFW
  + Times are local -> airport timezone lookup needed
- (b) Weather: Iowa Environmental Mesonet ASOS archive (METAR), DFW + top origin airports
- (c) Leakage-safe weather forecasts: Open-Meteo historical forecast API (check coverage + terms)
- (d) Gate realism: FlightAware AeroAPI free-tier sample (check gate fields)
- (e) Live (later): OpenSky | FAA SWIM (System Wide Information Management)

### 4.1 Lake layout (bronze -> silver -> gold)
- Bronze: raw as downloaded, never modified, Hive-style partitions (year=/month=), manifest with etag
- Silver: cleaned | typed | UTC | deduplicated Parquet
- Gold: features known at cutoff only (as-of joins) + core-schema tables
- First: plain Python functions shaped like assets | later: wrap in Dagster

## 5. Methods

### 5.1 Forecast (two targets, same machinery)
- Target A: arrival offset | Target B: occupancy duration
- Ladder: B0 schedule only -> B1 past quantiles by segment -> B2 LightGBM quantile grid -> B3 B2 + conformal calibration
- Calibration: per regime (Mondrian conformal) | online later (adaptive conformal inference, ACI) | calibration split after train in time
- DL path (later): MLP + entity embeddings + non-crossing multi-quantile head | stretch: FT-Transformer

### 5.2 Decision layer
- R1 greedy on schedule | R2 greedy + fixed buffer | R3 greedy + dynamic margin
- O1 CP-SAT on p50 | O2 CP-SAT with dynamic margins
- Oracle: plan on actual start + duration (upper bound)
- Dynamic margin: q* = c_conflict / (c_conflict + c_idle), per entity, applied to start and duration
- Later: PPO policy (Gymnasium env, masked actions, warm start from CP-SAT plans)

### 5.3 Matched-control stress tests
- Model: pairs differing in 1 factor -> median moves the right way, interval widens
- Decision: same schedule + shock one arrival bank (+15 | +30 | +60 min) -> conflict minutes per policy
- System (later): late data feed vs on time

## 6. Metrics
- Forecast: pinball | coverage vs nominal | width | MAE (mean absolute error) on median | by regime
- Decision: conflict minutes | reassignments | utilization | % oracle gap closed (headline)
- System: solver time | p99 latency | cost per 1,000 predictions

## 7. Tech (max 5 new)
- Core: DuckDB | OR-Tools CP-SAT | MLflow
- Data platform (later): Dagster | ClickHouse
- Stretch: Stable-Baselines3 | Grafana | Iceberg | dbt
- Existing: Python | LightGBM | PyTorch | FastAPI | Docker Compose

## 8. Milestones
| # | Focus | Exit criteria | Status |
|---|---|---|---|
| M0 | Data layer | BTS + IEM downloaders; bronze; weather audit; repo public | done |
| M1 | EDA + decisions | BTS audit numbers; horizon, years, terminal decided; core schema; 1-page design doc | in progress |
| M2 | Silver + gold | UTC timestamps; timezone lookup; turnaround link; METAR as-of join; flights -> core schema; B0, B1 scored |  |
| M3 | Forecast | LightGBM quantile grid (arrival + duration); conformal per regime; MLflow; reliability plots |  |
| M4 | Allocate + simulate (MVP) | simulator; R1-R3, O1, O2, oracle; results table; % oracle gap; trade-off + shock curves |  |
| M5 | Release v0.1 | README with architecture + results; tag v0.1 |  |
| Later | Platform + extensions | Dagster; service (FastAPI + replay); ClickHouse; failure drills; DL path; PPO; write-up + talk |  |

- Cut order if behind: O2 -> shock curves -> duration target (keep arrival only)
- Never cut: core / adapter separation | decision metrics next to accuracy

## 9. Deliverables
- Results table: forecast + decision metrics vs baselines
- Charts: trade-off curve | reliability plot | shock curves
- README: architecture diagram + "add a new domain in 1 adapter" guide
- Design doc + decision log in repo
- Later: storm-day replay demo | postmortems | write-up | talk

## 10. Decision log template
```
## D-XX: <decision>
- Date:
- Options: A | B | C
- Trade-off:
- Evidence (measured):
- Choice + why:
- Revisit if:
```
- To write: hub | horizon vs leakage | years (2018+, COVID) | Marketing vs Reporting table | ArrDelay vs ArrDelayMinutes | bronze keeps all columns | tech budget 3 -> 5 | domain-agnostic core | duration as 2nd target | Dagster later | PPO vs CP-SAT

## 11. Risks
- Abstraction too generic, slows everything -> design schema from flights first, generalize only when needed
- Turnaround link rate low -> report rate, use linked subset, log bias
- Leakage via previous leg -> cutoff enforced in gold, add test
- CP-SAT slow -> rolling horizon window

## 12. Reading
- Designing Machine Learning Systems (Chip Huyen) -> Designing Data-Intensive Applications (Martin Kleppmann)
- Papers: probabilistic delay + gate assignment (Zoutendijk & Mitici 2021) | conformalized quantile regression (Romano et al. 2019) | adaptive conformal inference (Gibbs & Candes 2021) | robust gate assignment with conflict probabilities (van Schaijk & Visser 2017) | Smart Predict-then-Optimize (Elmachtoub & Grigas 2022)