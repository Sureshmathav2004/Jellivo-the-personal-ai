"""Today's weather from open-meteo.com: free, without an account or a key. It is only told the town."""

from __future__ import annotations

import aiohttp

from .trust import trusted

FIND, FORECAST = "https://geocoding-api.open-meteo.com/v1/search", "https://api.open-meteo.com/v1/forecast"
SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy", 51: "drizzly", 53: "drizzly", 55: "drizzly",
       56: "icy with drizzle", 57: "icy with drizzle", 61: "rainy", 63: "rainy", 65: "very rainy", 66: "icy with rain", 67: "icy with rain",
       71: "snowy", 73: "snowy", 75: "very snowy", 77: "snowy", 80: "showery", 81: "showery", 82: "very showery", 85: "showery with snow",
       86: "showery with snow", 95: "stormy", 96: "stormy with hail", 99: "stormy with hail"}


async def today(town: str) -> dict:
    """The name of the place as it was found, and one sentence to read out."""
    safe = aiohttp.TCPConnector(ssl=trusted())
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6), trust_env=True, raise_for_status=True, connector=safe) as http:
        async with http.get(FIND, params={"name": town, "count": 1, "language": "en"}) as answer:
            found = (await answer.json()).get("results")
        if not found:
            raise LookupError(f"there is no town called {town} on the weather service")
        place = found[0]
        async with http.get(FORECAST, params={
                "latitude": round(place["latitude"], 1), "longitude": round(place["longitude"], 1), "timezone": "auto", "forecast_days": 1,
                "current": "temperature_2m,weather_code", "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}) as answer:
            data = await answer.json()
    now, day = data["current"], {k: v[0] for k, v in data["daily"].items()}
    degrees, sky, later = round(now["temperature_2m"]), SKY.get(now["weather_code"], "mixed"), SKY.get(day["weather_code"], "mixed")
    text = f"It’s {degrees} degree{'s' * (abs(degrees) != 1)} and {sky} in {place['name']}, between {round(day['temperature_2m_min'])} and {round(day['temperature_2m_max'])} today"
    if later != sky:
        text += f", and it gets {later}" if day["weather_code"] > 3 else f", mostly {later.removeprefix('mostly ')}"
    rain = day.get("precipitation_probability_max")
    text += f". The chance of rain is {rain} percent." if rain and rain >= 20 else ". No rain expected." if rain is not None else "."
    return {"town": place["name"], "country": place.get("country", ""), "text": text}
