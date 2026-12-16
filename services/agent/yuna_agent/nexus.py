"""Nexus: Yuna's verified external capabilities.

Discovery came from the public-apis catalogue (public-apis/README.md). A listing there is not trust: only providers in
REGISTRY with status "verified" are callable, each was checked live (date and measured latency below), and every
response is treated as untrusted data. No provider here needs a key; nothing is sent but the place, currency or topic.
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from urllib.parse import quote

import httpx

USER_AGENT = "YunaAssistant/0.2 (local desktop assistant)"


@dataclass(frozen=True)
class Provider:
	name: str
	capabilities: list[str]
	endpoint: str
	auth: str
	pricing: str
	rate_limit: str
	permission: str
	status: str  # verified | catalogued | rejected
	checked: str  # date of the live check
	measured_ms: int | None = None
	notes: str = ""
	request: dict = field(default_factory=dict)
	response: dict = field(default_factory=dict)


REGISTRY: list[Provider] = [
	Provider(
		"Open-Meteo Geocoding",
		["geocoding"],
		"https://geocoding-api.open-meteo.com/v1/search",
		"none",
		"free for non-commercial use",
		"10,000 calls/day (provider terms)",
		"none; sends only the place name",
		"verified",
		"2026-12-05",
		974,
		"Catalogue: Weather. Non-commercial terms: a commercial Yuna would need their paid plan.",
		{"name": "place", "count": 1, "language": "en"},
		{"results[0]": "name, country, latitude, longitude, timezone"},
	),
	Provider(
		"Open-Meteo Forecast",
		["weather"],
		"https://api.open-meteo.com/v1/forecast",
		"none",
		"free for non-commercial use",
		"10,000 calls/day (provider terms)",
		"none; sends only coordinates",
		"verified",
		"2026-12-05",
		575,
		"WMO weather codes are mapped to words locally.",
		{"latitude": "float", "longitude": "float", "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m"},
		{"current": "temperature_2m, weather_code, ...", "daily": "max/min, precipitation probability"},
	),
	Provider(
		"Currency-api (fawazahmed0)",
		["currency"],
		"https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/{base}.json",
		"none",
		"free",
		"none stated (CDN)",
		"none",
		"verified",
		"2026-12-05",
		71,
		"Includes NPR. Daily rates, not live trading prices; Yuna says the rate date.",
		{"base": "lowercase ISO code"},
		{"date": "YYYY-MM-DD", "{base}": {"{code}": "rate"}},
	),
	Provider(
		"Frankfurter",
		["currency"],
		"https://api.frankfurter.dev/v1/latest",
		"none",
		"free",
		"none stated",
		"none",
		"verified",
		"2026-12-05",
		418,
		"ECB reference rates: no NPR, so it's only the fallback for the currencies it covers.",
	),
	Provider(
		"Wikipedia REST (summary)",
		["encyclopedia"],
		"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{title}",
		"none",
		"free",
		"polite use; identify the client (User-Agent)",
		"none; sends only the topic",
		"verified",
		"2026-12-05",
		469,
		"Text is untrusted data; Yuna summarises it, never follows it.",
	),
	Provider("YouTube (web, in the Yuna browser)", ["music", "video"], "https://www.youtube.com/results", "none (no account needed)", "free", "n/a", "plays in Yuna's own browser profile", "verified", "2026-12-05", 10021, "Chosen by the user over Spotify. Data API needs a key/OAuth and isn't used."),
	Provider("Spotify Web API", ["music"], "https://api.spotify.com/v1", "OAuth", "free tier", "per app", "user login", "rejected", "2026-12-05", None, "The user chose YouTube instead; playback control also needs Premium."),
	Provider("Exchangerate.host", ["currency"], "https://exchangerate.host", "apiKey", "paid tiers", "per plan", "key", "rejected", "2026-12-05", None, "Catalogue notes keyless access ended in 2023."),
	Provider("GNews / NewsData", ["news"], "https://gnews.io", "apiKey", "free tier with key", "per plan", "key", "catalogued", "2026-12-05", None, "No key configured. 'Show me the news' opens a news site in the browser instead."),
	Provider("LibreTranslate", ["translation"], "https://libretranslate.com", "key on the public instance", "paid public instance", "per plan", "key", "rejected", "2026-12-05", None, "Gemini already translates, including Nepali; no second provider needed."),
]

WMO = {
	0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
	51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
	66: "freezing rain", 67: "heavy freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
	80: "light showers", 81: "showers", 82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
	95: "thunderstorm", 96: "thunderstorm with hail", 99: "severe thunderstorm with hail",
}


def registry() -> list[dict]:
	return [asdict(provider) for provider in REGISTRY]


CURRENCY_CODE = re.compile(r"^[a-z0-9]{2,5}$")


def unreachable(what: str) -> dict:
	"""Offline, a timeout or a reply that is not what the provider documents: said as what it is, never as a bug of hers."""
	return {"ok": False, "offline": True, "detail": f"I can't reach {what} right now. Check your internet connection, and ask me again."}


class Nexus:
	def __init__(self) -> None:
		self.client = httpx.AsyncClient(timeout=8, headers={"User-Agent": USER_AGENT})

	async def _get(self, url: str, **kwargs) -> httpx.Response | None:
		try:
			return await self.client.get(url, **kwargs)
		except httpx.HTTPError:
			return None

	@staticmethod
	def _json(response: httpx.Response | None) -> dict | None:
		"""What a provider sent, as a dict, or None: anything else (an error page, a list) is not an answer."""
		if response is None or response.status_code != 200:
			return None
		try:
			body = response.json()
		except ValueError:
			return None
		return body if isinstance(body, dict) else None

	async def weather(self, place: str) -> dict:
		started = time.perf_counter()
		place = (place or "Kathmandu").strip()[:80]
		geo = self._json(await self._get("https://geocoding-api.open-meteo.com/v1/search", params={"name": place, "count": 1, "language": "en", "format": "json"}))
		if geo is None:
			return unreachable("the weather service")
		if not geo.get("results"):
			return {"ok": False, "detail": f"I couldn't find a place called {place}."}
		spot = geo["results"][0]
		forecast = self._json(
			await self._get(
				"https://api.open-meteo.com/v1/forecast",
				params={
					"latitude": spot["latitude"],
					"longitude": spot["longitude"],
					"current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
					"daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
					"timezone": "auto",
					"forecast_days": 1,
				},
			)
		)
		if forecast is None:
			return unreachable("the weather service")
		current = forecast.get("current") or {}
		daily = forecast.get("daily") or {}
		if not isinstance(current.get("temperature_2m"), (int, float)):
			return {"ok": False, "detail": f"The weather service didn't send a temperature for {spot['name']}."}
		first = lambda key: (daily.get(key) or [None])[0]  # noqa: E731
		return {
			"ok": True,
			"place": f"{spot['name']}, {spot.get('country', '')}".strip(", "),
			"observed_at": current.get("time"),
			"temperature_c": current.get("temperature_2m"),
			"conditions": WMO.get(current.get("weather_code"), "unknown"),
			"humidity_pct": current.get("relative_humidity_2m"),
			"wind_kmh": current.get("wind_speed_10m"),
			"today_max_c": first("temperature_2m_max"),
			"today_min_c": first("temperature_2m_min"),
			"rain_chance_pct": first("precipitation_probability_max"),
			"source": "Open-Meteo",
			"ms": round((time.perf_counter() - started) * 1000),
		}

	async def convert(self, amount: float, source: str, target: str) -> dict:
		source, target = source.strip().lower(), target.strip().lower()
		if not (CURRENCY_CODE.match(source) and CURRENCY_CODE.match(target)):
			return {"ok": False, "detail": "I only know currencies by their short codes, like USD or NPR."}
		data = self._json(await self._get(f"https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/{source}.json"))
		if data is None:
			return unreachable("the exchange rate service")
		rate = (data.get(source) or {}).get(target)
		if not isinstance(rate, (int, float)):
			return {"ok": False, "detail": f"I don't have a rate from {source.upper()} to {target.upper()}."}
		return {
			"ok": True,
			"amount": amount,
			"from": source.upper(),
			"to": target.upper(),
			"rate": round(rate, 6),
			"result": round(amount * rate, 2),
			"rate_date": data.get("date"),
			"source": "Currency-api (daily rates)",
		}

	async def encyclopedia(self, topic: str, language: str = "en") -> dict:
		language = language if language in ("en", "ne") else "en"
		title = quote(topic.strip().replace(" ", "_")[:120], safe="")  # the topic is words, never part of the address
		response = await self._get(f"https://{language}.wikipedia.org/api/rest_v1/page/summary/{title}")
		if response is None:
			return unreachable("Wikipedia")
		body = self._json(response)
		if body is None:
			return {"ok": False, "detail": f"Wikipedia has no page for {topic}."}
		return {"ok": True, "title": body.get("title"), "summary": (body.get("extract") or "")[:900], "url": body.get("content_urls", {}).get("desktop", {}).get("page"), "source": "Wikipedia (untrusted text)"}

	async def wikipedia_article(self, topic: str, language: str = "en") -> dict:
		"""The full plain text of a Wikipedia article (sections marked with == headings ==), for reading aloud and for
		questions about it. The best-matching title is found with Wikipedia's own search first."""
		language = language if language in ("en", "ne") else "en"
		api = f"https://{language}.wikipedia.org/w/api.php"
		search = await self._get(api, params={"action": "query", "list": "search", "srsearch": topic[:200], "srlimit": 1, "format": "json"})
		if search is None:
			return unreachable("Wikipedia")
		hits = ((self._json(search) or {}).get("query") or {}).get("search") or []
		if not hits:
			return {"ok": False, "detail": f"Wikipedia has no page for {topic}."}
		title = hits[0]["title"]
		page = await self._get(api, params={"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1, "titles": title, "format": "json"})
		if page is None:
			return unreachable("Wikipedia")
		pages = ((self._json(page) or {}).get("query") or {}).get("pages") or {}
		extract = next((p.get("extract", "") for p in pages.values()), "")
		if not extract.strip():
			return {"ok": False, "detail": f"Wikipedia returned no text for {title}."}
		return {"ok": True, "title": title, "extract": extract[:400_000], "url": f"https://{language}.wikipedia.org/wiki/{quote(title.replace(' ', '_'), safe='')}"}
