import { useEffect, useId, useRef, useState } from "react";
import { searchPlaces } from "../api";

export default function PlaceField({ label, value, onChange, placeholder }) {
  const inputId = useId();
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState([]);
  const boxRef = useRef(null);

  useEffect(() => {
    if (value.lat != null || value.text.trim().length < 2) {
      setResults([]);
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      searchPlaces(value.text.trim(), controller.signal)
        .then((data) => setResults(data.results || []))
        .catch((error) => {
          if (error.name !== "AbortError") setResults([]);
        });
    }, 280);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [value.text, value.lat]);

  useEffect(() => {
    function onDoc(event) {
      if (!boxRef.current?.contains(event.target)) setOpen(false);
    }
    document.addEventListener("pointerdown", onDoc);
    return () => document.removeEventListener("pointerdown", onDoc);
  }, []);

  return (
    <label className="field" htmlFor={inputId} ref={boxRef}>
      <span>{label}</span>
      <input
        id={inputId}
        value={value.text}
        placeholder={placeholder}
        autoComplete="off"
        onFocus={() => setOpen(true)}
        onChange={(event) => {
          onChange({ text: event.target.value, lat: null, lon: null, label: "", detail: "" });
          setOpen(true);
        }}
      />
      {open && results.length > 0 && (
        <ul className="suggestions" role="listbox">
          {results.map((place) => (
            <li key={`${place.lat},${place.lon},${place.detail}`}>
              <button
                type="button"
                onClick={() => {
                  onChange({
                    text: place.detail || place.label,
                    lat: place.lat,
                    lon: place.lon,
                    label: place.label,
                    detail: place.detail,
                  });
                  setOpen(false);
                }}
              >
                <strong>{place.label}</strong>
                <small>{place.detail}</small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </label>
  );
}
