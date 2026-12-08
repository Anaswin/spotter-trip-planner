async function read(response) {
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    throw new Error(data?.error || "Request failed.");
  }
  return data;
}

export function searchPlaces(query, signal) {
  const params = new URLSearchParams({ q: query });
  return fetch(`/api/geocode/?${params.toString()}`, { signal }).then(read);
}

export function planTrip(body, signal) {
  return fetch("/api/plan/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  }).then(read);
}
