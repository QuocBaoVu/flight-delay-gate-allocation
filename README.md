# Flight Delay Forecast + Gate Allocation Under Uncertainty

Forecast arrival delays and gate occupancy with calibrated intervals, then turn those intervals into cost-aware gate allocation decisions.

Status: work in progress (data layer done, modelling next).

## Idea
- Forecast: quantile models + conformal calibration (arrival delay | turnaround duration)
- Decide: gate allocation with greedy rules vs CP-SAT optimizer, buffers from a cost ratio
- Evaluate: forecast metrics + decision metrics (conflict minutes, % of oracle gap closed)

## Data (public)
- US Bureau of Transportation Statistics (BTS), Marketing Carrier On-Time Performance, Jan 2018 to Sep 2026
- Iowa Environmental Mesonet (IEM) ASOS archive, airport weather (METAR)
- Gates are simulated; arrival and turnaround times are real

## Repo layout
```
src/        pipeline code (ingest, later: core, adapters)
notebooks/  exploration and audits
docs/       plan, progress, decision log, guides
data/       local only, not committed
```

## Reproduce
- `pip install -r requirements.txt`
- `python -m src.ingest.bts` (downloads BTS months to data/bronze)

## Acknowledgements
- Weather data: Iowa Environmental Mesonet, Iowa State University
- Flight data: US Bureau of Transportation Statistics

## License
MIT