import { useMemo, useRef, useState } from "react";
import { planTrip } from "./api";
import MapView from "./components/MapView";
import PlaceField from "./components/PlaceField";
import { defaultDepartureValue, departureToIso, formatDuration, formatMiles, formatWhen } from "./format";
import { RISK_LEVELS, riskLabel } from "./risk";

const EMPTY_PLACE = { text: "", lat: null, lon: null, label: "", detail: "" };

const PRESETS = [
  { name: "Chicago → Denver", origin: "Chicago, IL", destination: "Denver, CO", load: 35000 },
  { name: "Dallas → Atlanta · heavy", origin: "Dallas, TX", destination: "Atlanta, GA", load: 42000 },
];

function placePayload(place) {
  if (place.lat != null && place.lon != null) {
    return {
      label: place.label || place.text,
      detail: place.detail || place.text,
      lat: place.lat,
      lon: place.lon,
    };
  }
  return place.text.trim();
}

export default function App() {
  const [origin, setOrigin] = useState(EMPTY_PLACE);
  const [destination, setDestination] = useState(EMPTY_PLACE);
  const [departure, setDeparture] = useState(defaultDepartureValue);
  const [load, setLoad] = useState(35000);
  const [interval, setIntervalMiles] = useState(25);
  const [plan, setPlan] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [showHeat, setShowHeat] = useState(true);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const requestRef = useRef(null);

  const selected = useMemo(
    () => plan?.routes.find((route) => route.id === selectedId) || plan?.routes[0],
    [plan, selectedId]
  );

  async function submit(event) {
    event.preventDefault();
    setError("");
    if (!origin.text.trim() || !destination.text.trim()) {
      setError("Enter an origin and a destination.");
      return;
    }
    let departureIso;
    try {
      departureIso = departureToIso(departure);
    } catch (err) {
      setError(err.message);
      return;
    }
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true);
    try {
      const result = await planTrip(
        {
          origin: placePayload(origin),
          destination: placePayload(destination),
          departure: departureIso,
          load_weight_lb: Number(load),
          sample_interval_miles: interval,
        },
        controller.signal
      );
      setPlan(result);
      setSelectedId(result.recommended_route_id);
    } catch (err) {
      if (err.name !== "AbortError") setError(err.message);
    } finally {
      if (requestRef.current === controller) setLoading(false);
    }
  }

  function applyPreset(preset) {
    setOrigin({ ...EMPTY_PLACE, text: preset.origin });
    setDestination({ ...EMPTY_PLACE, text: preset.destination });
    setLoad(preset.load);
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="brand">
          <p>Truck dispatch</p>
          <h1>Weather-aware truck routing</h1>
        </header>

        <form onSubmit={submit}>
          <PlaceField label="Origin" value={origin} onChange={setOrigin} placeholder="Chicago, IL" />
          <PlaceField
            label="Destination"
            value={destination}
            onChange={setDestination}
            placeholder="Denver, CO"
          />
          <label className="field">
            <span>Departure</span>
            <input
              type="datetime-local"
              value={departure}
              onChange={(event) => setDeparture(event.target.value)}
              required
            />
          </label>
          <label className="field">
            <span>Load weight (lb)</span>
            <input
              type="number"
              min="0"
              max="200000"
              step="1"
              value={load}
              onChange={(event) => setLoad(event.target.value)}
              required
            />
          </label>
          <p className="hint">
            Over 30,000 lb, 45–54 mph wind becomes no travel. Over 40,000 lb, 35–44 mph wind becomes severe.
            55 mph or more is no travel for every load.
          </p>

          <fieldset className="intervals">
            <legend>Weather sample interval</legend>
            {[10, 25, 50].map((miles) => (
              <label key={miles}>
                <input
                  type="radio"
                  name="interval"
                  checked={interval === miles}
                  onChange={() => setIntervalMiles(miles)}
                />
                {miles} mi
              </label>
            ))}
          </fieldset>

          <div className="presets">
            {PRESETS.map((preset) => (
              <button key={preset.name} type="button" className="ghost" onClick={() => applyPreset(preset)}>
                {preset.name}
              </button>
            ))}
          </div>

          <button className="primary" type="submit" disabled={loading}>
            {loading ? "Sampling routes and weather…" : "Compare routes"}
          </button>
          {error && <p className="error">{error}</p>}
        </form>

        <details className="rules">
          <summary>Risk rules and ranking</summary>
          <table>
            <thead>
              <tr>
                <th>Condition</th>
                <th>Low</th>
                <th>Moderate</th>
                <th>High</th>
                <th>Severe</th>
                <th>No travel</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Wind</td>
                <td>&lt;25 mph</td>
                <td>25–34</td>
                <td>35–44</td>
                <td>45–54</td>
                <td>≥55</td>
              </tr>
              <tr>
                <td>Rain</td>
                <td>&lt;0.10 in/hr</td>
                <td>0.10–0.25</td>
                <td>0.25–0.50</td>
                <td>0.50–1.00</td>
                <td>&gt;1.00</td>
              </tr>
              <tr>
                <td>Snow</td>
                <td>&lt;0.5 in/hr</td>
                <td>0.5–1.0</td>
                <td>1.0–2.0</td>
                <td>2.0–3.0</td>
                <td>&gt;3.0</td>
              </tr>
            </tbody>
          </table>
          <p>
            Wind uses sustained 10 m speed. Gusts are shown on each checkpoint and are not scored. A shared
            boundary takes the more severe class. Each segment is the worse of its two checkpoints. A
            checkpoint is the worst of wind, rain, and snow after the load rules.
          </p>
          <ol>
            <li>Fewest no-travel miles</li>
            <li>Fewest severe miles</li>
            <li>Fewest high miles</li>
            <li>Lowest mile-weighted average risk (1 = low … 5 = no travel)</li>
            <li>Shortest travel time</li>
          </ol>
        </details>

        {plan && (
          <section className="results">
            <div className="result-head">
              <h2>
                {plan.origin.label} → {plan.destination.label}
              </h2>
              <p>
                Depart {formatWhen(plan.departure)} · {Number(plan.load_weight_lb).toLocaleString()} lb · every{" "}
                {plan.sample_interval_miles} mi
              </p>
              <p className="reason">{plan.recommendation_reason}</p>
              {plan.route_note && <p className="hint">{plan.route_note}</p>}
            </div>
            <label className="heat-toggle">
              <input
                type="checkbox"
                checked={showHeat}
                onChange={(event) => setShowHeat(event.target.checked)}
              />
              Corridor heatmap
            </label>
            {plan.routes.map((route) => (
              <button
                key={route.id}
                type="button"
                className={`route-card ${route.id === selectedId ? "selected" : ""} ${route.recommended ? "recommended" : ""
                  }`}
                onClick={() => setSelectedId(route.id)}
              >
                <div className="route-title">
                  <span>
                    {route.recommended && <em>Recommended</em>}
                    {route.name}
                  </span>
                  <strong>
                    {formatDuration(route.duration_seconds)} · {formatMiles(route.distance_miles)}
                  </strong>
                </div>
                <RiskBar summary={route.summary} />
                <dl>
                  <div>
                    <dt>No travel</dt>
                    <dd>{formatMiles(route.summary.no_travel_miles)}</dd>
                  </div>
                  <div>
                    <dt>Severe</dt>
                    <dd>{formatMiles(route.summary.severe_miles)}</dd>
                  </div>
                  <div>
                    <dt>High</dt>
                    <dd>{formatMiles(route.summary.high_miles)}</dd>
                  </div>
                  <div>
                    <dt>Avg risk</dt>
                    <dd>{route.summary.average_risk.toFixed(2)}</dd>
                  </div>
                </dl>
              </button>
            ))}

            {selected && (
              <div className="checkpoints">
                <h3>
                  {selected.name} checkpoints <span>{selected.checkpoints.length}</span>
                </h3>
                <ul>
                  {selected.checkpoints.map((point) => (
                    <li key={`${selected.id}-${point.mile}`}>
                      <i style={{ background: colorOf(point.risk) }} />
                      <span className="mile">mi {point.mile.toFixed(0)}</span>
                      <span>{formatWhen(point.eta)}</span>
                      <b>{riskLabel(point.risk)}</b>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        )}

        <footer>
          Routing by OSRM · Weather by Open-Meteo · Places by OpenStreetMap. Driving routes, not a
          truck-legal network.
        </footer>
      </aside>
      <MapView plan={plan} selectedId={selectedId} showHeat={showHeat} />
    </div>
  );
}

function colorOf(id) {
  return RISK_LEVELS.find((level) => level.id === id)?.color || "#8ea0b3";
}

function RiskBar({ summary }) {
  const total = summary.distance_miles || 1;
  return (
    <div className="risk-bar" aria-hidden="true">
      {RISK_LEVELS.map((level) => {
        const miles = summary[`${level.id}_miles`] || 0;
        if (miles <= 0) return null;
        return (
          <span key={level.id} style={{ width: `${(miles / total) * 100}%`, background: level.color }} />
        );
      })}
    </div>
  );
}
