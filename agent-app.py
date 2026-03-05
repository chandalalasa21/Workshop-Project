import json
import os
import re
from html import unescape
from typing import Any, Callable, Dict, List

import requests
import streamlit as st

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "stepfun/step-3.5-flash:free"


# ---- Tool handlers ----
def weather_code_to_text(code: int) -> str:
    mapping = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        48: "Depositing rime fog",
        51: "Light drizzle",
        53: "Moderate drizzle",
        55: "Dense drizzle",
        61: "Slight rain",
        63: "Moderate rain",
        65: "Heavy rain",
        71: "Slight snow",
        73: "Moderate snow",
        75: "Heavy snow",
        80: "Rain showers",
        81: "Moderate rain showers",
        82: "Violent rain showers",
        95: "Thunderstorm",
    }
    return mapping.get(code, f"Weather code {code}")


def get_weather(location: str) -> Dict[str, Any]:
    geocode_resp = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": location, "count": 1},
        timeout=30,
    )
    geocode_resp.raise_for_status()
    geocode_data = geocode_resp.json()

    results = geocode_data.get("results", [])
    if not results:
        return {"error": f"No location found for '{location}'."}

    place = results[0]
    latitude = place["latitude"]
    longitude = place["longitude"]

    forecast_resp = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,wind_gusts_10m,weather_code",
        },
        timeout=30,
    )
    forecast_resp.raise_for_status()
    forecast_data = forecast_resp.json()

    current = forecast_data.get("current", {})
    units = forecast_data.get("current_units", {})
    code = current.get("weather_code")

    return {
        "location": {
            "name": place.get("name"),
            "country": place.get("country"),
            "admin1": place.get("admin1"),
            "latitude": latitude,
            "longitude": longitude,
            "timezone": forecast_data.get("timezone"),
        },
        "current": {
            "time": current.get("time"),
            "temperature": current.get("temperature_2m"),
            "temperature_unit": units.get("temperature_2m"),
            "apparent_temperature": current.get("apparent_temperature"),
            "humidity": current.get("relative_humidity_2m"),
            "humidity_unit": units.get("relative_humidity_2m"),
            "wind_speed": current.get("wind_speed_10m"),
            "wind_speed_unit": units.get("wind_speed_10m"),
            "wind_gusts": current.get("wind_gusts_10m"),
            "wind_gusts_unit": units.get("wind_gusts_10m"),
            "weather_code": code,
            "weather_text": weather_code_to_text(code) if isinstance(code, int) else "Unknown",
        },
    }


def handle_get_weather(args: Dict[str, Any]) -> Dict[str, Any]:
    location = str(args.get("location", "")).strip()
    if not location:
        return {"error": "Missing location in tool arguments."}

    try:
        return get_weather(location)
    except requests.RequestException as exc:
        return {"error": f"Weather API request failed: {exc}"}


def _extract_text_from_html(html: str) -> str:
    # Remove script/style blocks first, then strip tags.
    clean = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    clean = re.sub(r"(?is)<style.*?>.*?</style>", " ", clean)
    clean = re.sub(r"(?is)<[^>]+>", " ", clean)
    clean = unescape(clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def fetch_url(url: str, max_chars: int = 5000) -> Dict[str, Any]:
    resp = requests.get(
        url,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
        allow_redirects=True,
    )
    resp.raise_for_status()

    content_type = resp.headers.get("Content-Type", "")
    text = resp.text if "text" in content_type or "html" in content_type else ""
    if not text:
        return {
            "url": resp.url,
            "status_code": resp.status_code,
            "content_type": content_type,
            "content": "",
            "note": "Non-text content; nothing extracted.",
        }

    extracted = _extract_text_from_html(text)
    if max_chars < 500:
        max_chars = 500
    if max_chars > 20000:
        max_chars = 20000

    return {
        "url": resp.url,
        "status_code": resp.status_code,
        "content_type": content_type,
        "content": extracted[:max_chars],
    }


def handle_fetch_url(args: Dict[str, Any]) -> Dict[str, Any]:
    url = str(args.get("url", "")).strip()
    max_chars = int(args.get("max_chars", 5000))
    if not url:
        return {"error": "Missing url in tool arguments."}
    if not (url.startswith("http://") or url.startswith("https://")):
        return {"error": "URL must start with http:// or https://"}

    try:
        return fetch_url(url=url, max_chars=max_chars)
    except requests.RequestException as exc:
        return {"error": f"Fetch URL request failed: {exc}"}


# ---- Tool registry (add new tools here) ----
TOOL_REGISTRY: Dict[str, Dict[str, Any]] = {
    "get_weather": {
        "definition": {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Get current weather for a city or place name.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "location": {
                            "type": "string",
                            "description": "City or place, e.g. 'Bengaluru' or 'New York'",
                        }
                    },
                    "required": ["location"],
                },
            },
        },
        "handler": handle_get_weather,
    },
    "fetch_url": {
        "definition": {
            "type": "function",
            "function": {
                "name": "fetch_url",
                "description": "Fetch a URL and return extracted text content.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "HTTP/HTTPS URL"},
                        "max_chars": {
                            "type": "integer",
                            "description": "Maximum characters to return (500-20000)",
                            "default": 5000,
                        },
                    },
                    "required": ["url"],
                },
            },
        },
        "handler": handle_fetch_url,
    }
}


def tool_definitions() -> List[Dict[str, Any]]:
    return [entry["definition"] for entry in TOOL_REGISTRY.values()]


def execute_tool(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    entry = TOOL_REGISTRY.get(tool_name)
    if not entry:
        return {"error": f"Unknown tool: {tool_name}"}

    handler = entry["handler"]
    if not callable(handler):
        return {"error": f"Tool handler is not callable: {tool_name}"}

    return handler(args)


def call_openrouter(
    api_key: str,
    model: str,
    messages: List[Dict[str, Any]],
    tools: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    response = requests.post(OPENROUTER_API_URL, headers=headers, json=payload, timeout=90)
    response.raise_for_status()
    return response.json()


def run_agent(
    api_key: str,
    model: str,
    chat_history: List[Dict[str, str]],
    max_steps: int = 6,
) -> Dict[str, Any]:
    system_prompt = (
        "You are a helpful AI agent. Use tools when needed. "
        "Only call tools that exist. If a tool returns an error, explain it clearly and ask for missing info."
    )

    messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    messages.extend(chat_history)

    trace: List[Dict[str, Any]] = []

    for _ in range(max_steps):
        data = call_openrouter(api_key=api_key, model=model, messages=messages, tools=tool_definitions())
        assistant_message = data["choices"][0]["message"]
        tool_calls = assistant_message.get("tool_calls") or []

        if not tool_calls:
            return {
                "answer": assistant_message.get("content", "No response."),
                "tool_trace": trace,
            }

        messages.append(assistant_message)

        for call in tool_calls:
            tool_name = call.get("function", {}).get("name", "")
            raw_args = call.get("function", {}).get("arguments", "{}")

            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {}

            result = execute_tool(tool_name, args)

            trace.append(
                {
                    "tool": tool_name,
                    "arguments": args,
                    "result": result,
                }
            )

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "name": tool_name,
                    "content": json.dumps(result),
                }
            )

    return {
        "answer": "I could not complete the request within the step limit.",
        "tool_trace": trace,
    }


def main() -> None:
    st.set_page_config(page_title="General AI Agent", layout="wide")
    st.title("General AI Agent (Streamlit + OpenRouter + Tools)")
    st.write("This is a generic tool-calling agent. Enabled tools include get_weather and fetch_url.")

    with st.sidebar:
        st.subheader("Settings")
        api_key = st.text_input("OpenRouter API Key", value=os.getenv("OPENROUTER_API_KEY", ""), type="password")
        model = st.text_input("OpenRouter Model", value=os.getenv("OPENROUTER_MODEL", DEFAULT_MODEL))
        max_steps = st.slider("Max agent steps", min_value=2, max_value=10, value=6)
        show_trace = st.checkbox("Show tool trace", value=True)

        st.divider()
        st.subheader("Enabled Tools")
        st.code("\n".join(TOOL_REGISTRY.keys()) or "(none)")

    if "messages" not in st.session_state:
        st.session_state.messages = []

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])

    prompt = st.chat_input("Try: What's the weather in Mumbai? or fetch this url ")
    if not prompt:
        return

    if not api_key.strip():
        st.warning("Please enter OPENROUTER_API_KEY in the sidebar.")
        return

    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.write(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Running agent..."):
            try:
                result = run_agent(
                    api_key=api_key,
                    model=model,
                    chat_history=st.session_state.messages,
                    max_steps=max_steps,
                )
            except requests.RequestException as exc:
                st.error(f"OpenRouter request failed: {exc}")
                return

        answer = result["answer"]
        st.write(answer)

        if show_trace and result["tool_trace"]:
            with st.expander("Tool Trace"):
                st.json(result["tool_trace"])

    st.session_state.messages.append({"role": "assistant", "content": answer})


if __name__ == "__main__":
    main()