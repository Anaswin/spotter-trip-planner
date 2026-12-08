# Weather-aware truck routing

A React and Django app that compares three driving routes for a truck. It samples wind, rain, and snow at the truck's estimated arrival time and recommends the route with the least hazardous miles, then the shortest time.

## Run locally

Backend:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py runserver
```

Frontend, in a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173. The dev server proxies `/api` to Django on port 8000.

Tests:

```powershell
cd backend
.\.venv\Scripts\python -m pytest
```

To serve the built UI from Django, run `npm run build` in `frontend`, then open http://127.0.0.1:8000.

## What you enter

- Origin and destination (search suggestions, or free text resolved by Nominatim)
- Departure date and time
- Load weight in pounds
- Weather sample interval: 10, 25, or 50 miles

## What the app does

1. Resolves the places and asks OSRM for up to three driving routes. If the engine returns fewer than three distinct roads, the app adds a north and/or south via-point route.
2. Places a checkpoint at the origin, then every 10, 25, or 50 miles, and always at the destination. Arrival time uses OSRM's per-edge duration, not a straight-line average.
3. Reads the Open-Meteo hour that contains that ETA. Wind is sustained 10 m speed in mph. Rain and snow are inches per hour. Gusts are shown and are not scored.
4. Classifies each checkpoint, then colors each segment as the worse of its two ends.
5. Ranks routes by fewest no-travel miles, fewest severe miles, fewest high miles, lowest mile-weighted average risk, then shortest travel time.
6. Draws every route, checkpoint, and summary on the map. The slider plays the same risk model on a corridor grid for forecast hours 0 through 48. Route colors stay tied to checkpoint ETAs; the slider does not recolor them.

## Risk rules

A value on a shared boundary takes the more severe class. Severe includes its top endpoint. No travel starts strictly above that endpoint.

| Condition | Low | Moderate | High | Severe | No travel |
| --- | --- | --- | --- | --- | --- |
| Wind | <25 mph | 25–34 | 35–44 | 45–54 | ≥55 mph |
| Rain | <0.10 in/hr | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | >1.00 |
| Snow | <0.5 in/hr | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | >3.0 |

Load adjustments apply to wind only:

- ≥55 mph is no travel for every load
- 45–54 mph and load over 30,000 lb is no travel
- 35–44 mph and load over 40,000 lb is severe

Checkpoint risk is the worst of wind, rain, and snow. Average risk is mile-weighted: low = 1, moderate = 2, high = 3, severe = 4, no travel = 5.

No-travel miles are ranked first because that class is above severe. The other four keys are the brief's order.

## Services

No API keys. Public endpoints, so a long trip can take 10–30 seconds.

- Routing: `https://router.project-osrm.org` (car profile, not truck-legal height or weight limits)
- Places: OpenStreetMap Nominatim
- Weather: Open-Meteo

Override with `OSRM_URL`, `NOMINATIM_URL`, and `OPEN_METEO_URL` if you host your own copies.

## API

`GET /api/geocode/?q=chicago`

`POST /api/plan/`

```json
{
  "origin": "Chicago, IL",
  "destination": "Denver, CO",
  "departure": "2026-12-08T14:00:00Z",
  "load_weight_lb": 35000,
  "sample_interval_miles": 25
}
```

Origin and destination may also be `{ "label", "detail", "lat", "lon" }`.
