export function formatDuration(seconds) {
  const minutes = Math.max(0, Math.round(Number(seconds) / 60));
  const hours = Math.floor(minutes / 60);
  const remain = minutes % 60;
  if (hours <= 0) return `${remain} min`;
  return `${hours} h ${String(remain).padStart(2, "0")} min`;
}

export function formatMiles(miles, digits = 0) {
  return `${Number(miles).toLocaleString(undefined, {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits,
  })} mi`;
}

export function formatWhen(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  return date.toLocaleString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export function defaultDepartureValue() {
  const date = new Date();
  date.setMinutes(0, 0, 0);
  date.setHours(date.getHours() + 2);
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:00`;
}

export function departureToIso(localValue) {
  const date = new Date(localValue);
  if (Number.isNaN(date.getTime())) {
    throw new Error("Enter a departure date and time.");
  }
  return date.toISOString();
}
