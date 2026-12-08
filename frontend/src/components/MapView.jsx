import { Fragment, memo, useEffect, useMemo, useRef, useState } from "react";
import { CircleMarker, MapContainer, Pane, Polyline, Popup, TileLayer, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import { formatMiles, formatWhen } from "../format";
import { RISK_LEVELS, riskColor, riskLabel } from "../risk";

const HEAT_MILES = 16;

function toLatLngs(coordinates) {
  return coordinates.map(([lon, lat]) => [lat, lon]);
}

function pixelsForMiles(map, lat, miles) {
  const delta = miles / 69;
  const start = map.latLngToContainerPoint([lat, 0]);
  const end = map.latLngToContainerPoint([lat + delta, 0]);
  return Math.abs(end.y - start.y);
}

function FitBounds({ routes }) {
  const map = useMap();
  useEffect(() => {
    const bounds = L.latLngBounds([]);
    routes.forEach((route) => {
      route.segments.forEach((segment) => {
        segment.coordinates.forEach(([lon, lat]) => bounds.extend([lat, lon]));
      });
    });
    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [36, 36] });
    }
  }, [map, routes]);
  return null;
}

function HeatCanvas({ points, hour, active }) {
  const map = useMap();
  const layerRef = useRef(null);
  const frameRef = useRef({ points, hour, active });
  frameRef.current = { points, hour, active };

  useEffect(() => {
    if (!map.getPane("heat")) {
      const pane = map.createPane("heat");
      pane.style.zIndex = "350";
      pane.style.pointerEvents = "none";
    }

    const Layer = L.Layer.extend({
      onAdd(target) {
        this._canvas = document.createElement("canvas");
        this._canvas.className = "risk-heat-canvas";
        target.getPane("heat").appendChild(this._canvas);
        this._redraw = () => this.draw();
        target.on("move zoom resize moveend zoomend", this._redraw);
        this.draw();
      },
      onRemove(target) {
        target.off("move zoom resize moveend zoomend", this._redraw);
        this._canvas?.remove();
      },
      draw() {
        paintHeat(this._map, this._canvas, frameRef.current);
      },
    });

    const layer = new Layer();
    layer.addTo(map);
    layerRef.current = layer;
    return () => {
      map.removeLayer(layer);
    };
  }, [map]);

  useEffect(() => {
    layerRef.current?.draw?.();
  }, [points, hour, active]);

  return null;
}

function paintHeat(map, canvas, frame) {
  if (!map || !canvas) return;
  const size = map.getSize();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.max(1, size.x * dpr);
  canvas.height = Math.max(1, size.y * dpr);
  canvas.style.width = `${size.x}px`;
  canvas.style.height = `${size.y}px`;
  L.DomUtil.setPosition(canvas, map.containerPointToLayerPoint([0, 0]));
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, size.x, size.y);
  if (!frame.active || !frame.points?.length) return;

  const ordered = [...frame.points].sort((a, b) => {
    const left = RISK_LEVELS.findIndex((level) => level.id === a.risks[frame.hour]);
    const right = RISK_LEVELS.findIndex((level) => level.id === b.risks[frame.hour]);
    return left - right;
  });

  for (const point of ordered) {
    const risk = point.risks[Math.min(frame.hour, point.risks.length - 1)];
    const color = riskColor(risk);
    const at = map.latLngToContainerPoint([point.lat, point.lon]);
    const radius = Math.max(10, Math.min(150, pixelsForMiles(map, point.lat, HEAT_MILES)));
    const gradient = ctx.createRadialGradient(at.x, at.y, 0, at.x, at.y, radius);
    gradient.addColorStop(0, hexAlpha(color, 0.5));
    gradient.addColorStop(0.55, hexAlpha(color, 0.22));
    gradient.addColorStop(1, hexAlpha(color, 0));
    ctx.fillStyle = gradient;
    ctx.beginPath();
    ctx.arc(at.x, at.y, radius, 0, Math.PI * 2);
    ctx.fill();
  }
}

function hexAlpha(hex, alpha) {
  const value = hex.replace("#", "");
  const r = parseInt(value.slice(0, 2), 16);
  const g = parseInt(value.slice(2, 4), 16);
  const b = parseInt(value.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

const RouteLayer = memo(function RouteLayer({ routes, selectedId, origin, destination }) {
  const ordered = useMemo(() => {
    const others = routes.filter((route) => route.id !== selectedId);
    const selected = routes.find((route) => route.id === selectedId);
    return selected ? [...others, selected] : routes;
  }, [routes, selectedId]);

  return (
    <>
      <Pane name="route-casing" style={{ zIndex: 450 }} />
      <Pane name="route-line" style={{ zIndex: 460 }} />
      {ordered.map((route) => {
        const selected = route.id === selectedId;
        return route.segments.map((segment, index) => {
          const positions = toLatLngs(segment.coordinates);
          return (
            <Fragment key={`${route.id}-${index}`}>
              <Polyline
                pane="route-casing"
                positions={positions}
                pathOptions={{
                  color: "#0c1116",
                  weight: selected ? 8 : 5,
                  opacity: selected ? 0.9 : 0.45,
                }}
              />
              <Polyline
                pane="route-line"
                positions={positions}
                pathOptions={{
                  color: riskColor(segment.risk),
                  weight: selected ? 4.5 : 3,
                  opacity: selected ? 0.95 : 0.5,
                }}
              />
            </Fragment>
          );
        });
      })}
      {ordered.map((route) =>
        route.checkpoints.map((point) => {
          const selected = route.id === selectedId;
          return (
            <CircleMarker
              key={`${route.id}-${point.mile}`}
              center={[point.lat, point.lon]}
              radius={selected ? 5.5 : 3.5}
              pathOptions={{
                color: "#0c1116",
                weight: 1,
                fillColor: riskColor(point.risk),
                fillOpacity: selected ? 0.95 : 0.55,
              }}
            >
              <Popup>
                <div className="popup">
                  <div className="popup-kicker">{route.name}</div>
                  <strong>
                    Mile {point.mile.toFixed(0)} · {riskLabel(point.risk)}
                  </strong>
                  <div>ETA {formatWhen(point.eta)}</div>
                  <div>
                    Wind {point.wind_mph} mph (gust {point.gust_mph}) · {riskLabel(point.wind_risk)}
                  </div>
                  <div>
                    Rain {point.rain_in_hr.toFixed(2)} in/hr · {riskLabel(point.rain_risk)}
                  </div>
                  <div>
                    Snow {point.snow_in_hr.toFixed(1)} in/hr · {riskLabel(point.snow_risk)}
                  </div>
                  {point.load_note && <div className="popup-note">{point.load_note}</div>}
                  <div className="popup-meta">Forecast hour {formatWhen(point.weather_time)}</div>
                  {point.forecast_clamped && (
                    <div className="popup-note">ETA is outside the forecast window, so the nearest hour was used.</div>
                  )}
                </div>
              </Popup>
            </CircleMarker>
          );
        })
      )}
      <CircleMarker
        center={[origin.lat, origin.lon]}
        radius={7}
        pathOptions={{ color: "#f0b429", fillColor: "#f0b429", fillOpacity: 1, weight: 2 }}
      >
        <Tooltip direction="top" offset={[0, -6]}>
          {origin.label}
        </Tooltip>
      </CircleMarker>
      <CircleMarker
        center={[destination.lat, destination.lon]}
        radius={7}
        pathOptions={{ color: "#7eb6ff", fillColor: "#7eb6ff", fillOpacity: 1, weight: 2 }}
      >
        <Tooltip direction="top" offset={[0, -6]}>
          {destination.label}
        </Tooltip>
      </CircleMarker>
    </>
  );
});

export default function MapView({ plan, selectedId, showHeat }) {
  const [hour, setHour] = useState(0);
  const times = plan?.forecast?.times ?? [];
  const maxHour = Math.max(0, times.length - 1);

  useEffect(() => {
    if (!plan?.forecast?.times?.length) return;
    const start = new Date(plan.forecast.times[0]).getTime();
    const departure = new Date(plan.departure).getTime();
    if (!Number.isFinite(start) || !Number.isFinite(departure)) {
      setHour(0);
      return;
    }
    const offset = Math.round((departure - start) / 3600000);
    const limit = plan.forecast.times.length - 1;
    setHour(Math.min(limit, Math.max(0, offset)));
  }, [plan]);

  return (
    <div className="map-stage">
      <MapContainer
        center={[39.5, -98.35]}
        zoom={4}
        minZoom={3}
        zoomControl
        style={{ height: "100%", width: "100%" }}
      >
        <TileLayer
          attribution='&copy; OpenStreetMap contributors'
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {plan && (
          <>
            <FitBounds routes={plan.routes} />
            <HeatCanvas points={plan.forecast.points} hour={Math.min(hour, maxHour)} active={showHeat} />
            <RouteLayer
              routes={plan.routes}
              selectedId={selectedId}
              origin={plan.origin}
              destination={plan.destination}
            />
          </>
        )}
      </MapContainer>

      <div className="map-legend">
        {RISK_LEVELS.map((level) => (
          <span key={level.id}>
            <i style={{ background: level.color }} />
            {level.label}
          </span>
        ))}
      </div>

      {plan && (
        <div className="forecast-bar">
          <div className="forecast-top">
            <strong>Corridor forecast</strong>
            <span>
              Hour {Math.min(hour, maxHour)} of {maxHour} · {formatWhen(times[Math.min(hour, maxHour)])}
            </span>
          </div>
          <input
            type="range"
            min={0}
            max={maxHour}
            value={Math.min(hour, maxHour)}
            aria-label="Forecast hour from now, 0 to 48"
            onChange={(event) => setHour(Number(event.target.value))}
          />
          <div className="forecast-scale">
            <span>0h</span>
            <span>{formatMilesNote(plan)}</span>
            <span>{maxHour}h</span>
          </div>
        </div>
      )}
    </div>
  );
}

function formatMilesNote(plan) {
  const depart = new Date(plan.departure).getTime();
  const start = new Date(plan.forecast.times[0]).getTime();
  if (!Number.isFinite(depart) || !Number.isFinite(start)) return "Route colors use each checkpoint ETA";
  const hour = Math.round((depart - start) / 3600000);
  return `Departure is hour ${hour}. Route colors use checkpoint ETAs, not this slider.`;
}
