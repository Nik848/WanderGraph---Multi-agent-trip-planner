import os
import certifi
import requests
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

load_dotenv()

mcp = FastMCP("Weather MCP Server")

OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")
REQUEST_TIMEOUT = 15


def _fetch_openweather(url: str, city: str) -> tuple[dict | None, dict | None]:
    if not OPENWEATHER_API_KEY:
        return None, {
            "error": "OPENWEATHER_API_KEY is missing. Please add it to your .env file."
        }

    city_clean = (city or "").strip()
    if not city_clean:
        return None, {"error": "City name cannot be empty."}

    try:
        response = requests.get(
            url,
            params={
                "q": city_clean,
                "appid": OPENWEATHER_API_KEY,
                "units": "metric",
            },
            timeout=REQUEST_TIMEOUT,
        )
        data = response.json()
    except requests.exceptions.RequestException as e:
        return None, {"error": f"Weather API request failed: {e}"}
    except ValueError:
        return None, {"error": "Weather API returned invalid JSON."}

    if response.status_code != 200:
        return None, data if isinstance(data, dict) else {"error": f"HTTP {response.status_code}"}

    return data, None


@mcp.tool()
def get_current_weather(city: str):
    data, error = _fetch_openweather(
        "https://api.openweathermap.org/data/2.5/weather",
        city,
    )
    if error is not None:
        return error

    weather_list = data.get("weather") or [{}]
    main = data.get("main") or {}
    wind = data.get("wind") or {}

    return {
        "city": data.get("name", city),
        "temperature_c": main.get("temp"),
        "feels_like_c": main.get("feels_like"),
        "humidity": main.get("humidity"),
        "condition": weather_list[0].get("description"),
        "wind_speed": wind.get("speed"),
    }


@mcp.tool()
def get_forecast(city: str):
    data, error = _fetch_openweather(
        "https://api.openweathermap.org/data/2.5/forecast",
        city,
    )
    if error is not None:
        return error

    items = data.get("list")
    if not isinstance(items, list):
        return {"error": f"No forecast list returned for '{city}'."}

    forecast = []
    # Return first 5 forecast entries
    for item in items[:5]:
        weather_list = item.get("weather") or [{}]
        main = item.get("main") or {}
        forecast.append(
            {
                "datetime": item.get("dt_txt"),
                "temperature": main.get("temp"),
                "weather": weather_list[0].get("description"),
            }
        )

    return {
        "city": (data.get("city") or {}).get("name", city),
        "forecast": forecast,
    }


if __name__ == "__main__":
    mcp.run()