from datetime import datetime, timezone
import sqlite3
from fastapi import FastAPI, HTTPException, Query
import httpx

app = FastAPI(title="Weather & Search Log API")
DB_PATH = "weather.db"


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS search_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                city_query TEXT NOT NULL,
                resolved_name TEXT NOT NULL,
                country TEXT NOT NULL,
                temperature_c REAL NOT NULL,
                humidity_pct REAL NOT NULL,
                wind_speed_kmh REAL NOT NULL,
                searched_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/api/weather")
async def get_weather(city: str = Query(..., min_length=1)):
    cleaned_city = city.strip()

    async with httpx.AsyncClient(timeout=10.0) as client:
        geo_resp = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": cleaned_city, "count": 1},
        )
        geo_resp.raise_for_status()
        geo_data = geo_resp.json()

        results = geo_data.get("results") or []
        if not results:
            raise HTTPException(status_code=404, detail=f"City '{cleaned_city}' not found")

        place = results[0]
        lat = place["latitude"]
        lon = place["longitude"]
        resolved_name = place["name"]
        country = place.get("country", "Unknown")

        weather_resp = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
            },
        )
        weather_resp.raise_for_status()
        weather_data = weather_resp.json()

    current = weather_data.get("current") or {}
    temp_c = current.get("temperature_2m")
    humidity = current.get("relative_humidity_2m")
    wind_kmh = current.get("wind_speed_10m")
    searched_at = datetime.now(timezone.utc).isoformat()

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO search_logs (
                city_query, resolved_name, country,
                temperature_c, humidity_pct, wind_speed_kmh, searched_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (cleaned_city, resolved_name, country, temp_c, humidity, wind_kmh, searched_at),
        )
        conn.commit()

    return {
        "query": cleaned_city,
        "location": f"{resolved_name}, {country}",
        "temperature_c": temp_c,
        "humidity_pct": humidity,
        "wind_speed_kmh": wind_kmh,
        "logged_at": searched_at,
    }


@app.get("/api/history")
def get_history(limit: int = Query(10, ge=1, le=50)):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, city_query, resolved_name, country,
                   temperature_c, humidity_pct, wind_speed_kmh, searched_at
            FROM search_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return {"count": len(rows), "items": [dict(row) for row in rows]}
