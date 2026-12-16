"""The weather, currency and Wikipedia providers: what is asked of them, what is said when they cannot be reached or send
something unexpected, and that nothing a person says can change where a request goes. The network is a scripted
transport, so every case is exact."""

import httpx
import pytest

from yuna_agent.nexus import Nexus

GEO = {"results": [{"name": "Pokhara", "country": "Nepal", "latitude": 28.2, "longitude": 83.98}]}
FORECAST = {"current": {"time": "2026-12-16T10:00", "temperature_2m": 18.4, "weather_code": 63, "relative_humidity_2m": 70, "wind_speed_10m": 5.0},
	"daily": {"temperature_2m_max": [21.0], "temperature_2m_min": [9.5], "precipitation_probability_max": [60]}}


def nexus(handler):
	made = Nexus()
	made.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
	return made


def offline(request):
	raise httpx.ConnectError("no network", request=request)


def weather_handler(forecast=FORECAST, geo=GEO):
	def handler(request):
		return httpx.Response(200, json=geo if "geocoding" in request.url.host else forecast)
	return handler


async def test_the_weather_is_what_the_provider_said_in_plain_words():
	result = await nexus(weather_handler()).weather("Pokhara")
	assert result["ok"] and result["place"] == "Pokhara, Nepal" and result["conditions"] == "rain"
	assert (result["temperature_c"], result["today_max_c"], result["today_min_c"], result["rain_chance_pct"]) == (18.4, 21.0, 9.5, 60)


async def test_a_place_that_does_not_exist_is_said_not_guessed():
	result = await nexus(weather_handler(geo={"results": []})).weather("Nowhereville")
	assert not result["ok"] and "couldn't find a place called Nowhereville" in result["detail"]


async def test_no_internet_is_said_as_no_internet_not_as_a_bug():
	for call in (nexus(offline).weather("Pokhara"), nexus(offline).convert(5, "usd", "npr"), nexus(offline).encyclopedia("Everest"), nexus(offline).wikipedia_article("Everest")):
		result = await call
		assert not result["ok"] and result["offline"] and "Check your internet connection" in result["detail"]


@pytest.mark.parametrize("body", ["<html>Service unavailable</html>", "[1, 2, 3]", ""])
async def test_a_reply_that_is_not_what_the_provider_documents_is_not_an_answer(body):
	handler = lambda request: httpx.Response(200, content=body)  # noqa: E731
	result = await nexus(handler).weather("Pokhara")
	assert not result["ok"] and result["offline"]


async def test_an_error_status_is_not_an_answer_either():
	result = await nexus(lambda request: httpx.Response(503, json={"error": "busy"})).convert(5, "usd", "npr")
	assert not result["ok"] and result["offline"]


async def test_a_forecast_without_a_temperature_is_refused_rather_than_read_as_zero():
	result = await nexus(weather_handler(forecast={"current": {"weather_code": 0}, "daily": {}})).weather("Pokhara")
	assert not result["ok"] and "didn't send a temperature for Pokhara" in result["detail"]


async def test_a_conversion_uses_the_published_rate_and_says_which_day():
	seen = []

	def handler(request):
		seen.append(str(request.url))
		return httpx.Response(200, json={"date": "2026-12-15", "usd": {"npr": 134.25}})

	result = await nexus(handler).convert(20, " USD ", "npr")
	assert result["ok"] and result["result"] == 2685.0 and result["rate_date"] == "2026-12-15" and result["from"] == "USD" and result["to"] == "NPR"
	assert seen == ["https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json"]


async def test_a_pair_the_provider_does_not_have_is_said():
	result = await nexus(lambda request: httpx.Response(200, json={"date": "2026-12-15", "usd": {"eur": 0.9}})).convert(5, "usd", "npr")
	assert not result["ok"] and "don't have a rate from USD to NPR" in result["detail"]


@pytest.mark.parametrize("code", ["../../secret", "usd/../x", "us d", "", "a?b", "dollars-and-more"])
async def test_a_currency_code_can_never_change_the_address(code):
	calls = []
	result = await nexus(lambda request: calls.append(request) or httpx.Response(200, json={})).convert(5, code, "npr")
	assert not result["ok"] and calls == []


@pytest.mark.parametrize(("topic", "path"), [
	("Mount Everest", "/api/rest_v1/page/summary/Mount_Everest"),
	("AC/DC", "/api/rest_v1/page/summary/AC%2FDC"),
	("x?action=raw#y", "/api/rest_v1/page/summary/x%3Faction%3Draw%23y"),
	("../../w/api.php", "/api/rest_v1/page/summary/..%2F..%2Fw%2Fapi.php"),
])
async def test_a_topic_is_words_never_part_of_the_address(topic, path):
	seen = []

	def handler(request):
		seen.append(request.url)
		return httpx.Response(200, json={"title": topic, "extract": "text"})

	await nexus(handler).encyclopedia(topic)
	assert seen[0].host == "en.wikipedia.org" and seen[0].raw_path.decode() == path and not seen[0].query


async def test_a_summary_is_cut_short_and_marked_as_untrusted_text():
	body = {"title": "T", "extract": "word " * 1000, "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/T"}}}
	result = await nexus(lambda request: httpx.Response(200, json=body)).encyclopedia("T")
	assert result["ok"] and len(result["summary"]) == 900 and "untrusted" in result["source"]


async def test_a_missing_page_is_said():
	result = await nexus(lambda request: httpx.Response(404, json={})).encyclopedia("Zzzzqq")
	assert not result["ok"] and "no page for Zzzzqq" in result["detail"]


async def test_a_language_other_than_english_or_nepali_is_not_a_host_name():
	seen = []

	def handler(request):
		seen.append(request.url.host)
		return httpx.Response(200, json={"title": "T", "extract": "x"})

	await nexus(handler).encyclopedia("T", language="evil.example/")
	assert seen == ["en.wikipedia.org"]


async def test_an_article_is_found_by_wikipedias_own_search_and_returned_whole():
	def handler(request):
		if request.url.params.get("list") == "search":
			return httpx.Response(200, json={"query": {"search": [{"title": "Mount Everest"}]}})
		return httpx.Response(200, json={"query": {"pages": {"1": {"extract": "Everest is the highest mountain."}}}})

	result = await nexus(handler).wikipedia_article("everest")
	assert result["ok"] and result["title"] == "Mount Everest" and result["url"] == "https://en.wikipedia.org/wiki/Mount_Everest"


async def test_an_article_with_no_hits_or_no_text_is_said():
	assert "no page for zzz" in (await nexus(lambda r: httpx.Response(200, json={"query": {"search": []}})).wikipedia_article("zzz"))["detail"]

	def handler(request):
		if request.url.params.get("list") == "search":
			return httpx.Response(200, json={"query": {"search": [{"title": "Empty"}]}})
		return httpx.Response(200, json={"query": {"pages": {"1": {"extract": "  "}}}})

	assert "returned no text for Empty" in (await nexus(handler).wikipedia_article("empty"))["detail"]
