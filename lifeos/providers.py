"""AI providers. Exactly one is active at a time (LIFEOS_PROVIDER, or switched live via POST /provider).

Each provider runs the same conversation: a system prompt, the same tool list, a user prompt, and a
callback that executes a tool call (through the shared safety policy) and returns (content, is_error).
"""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable

ToolCallback = Callable[[str, dict], "tuple[str, bool]"]
MAX_STEPS = 15
GEMINI_RETRY_WAITS = (3,)  # seconds before trying the same model again when Gemini answers with a server error (5xx)
# When the chosen model stays busy ("this model is currently experiencing high demand"), these are tried next: each
# Gemini model has its own capacity. GEMINI_FALLBACK_MODELS in .env changes them (comma-separated, or "none").
GEMINI_FALLBACKS = ("gemini-3.7-flash", "gemini-3.5-flash-lite")
log = logging.getLogger("lifeos.providers")
STOPPED = "Stopped after too many steps; check the event log."


class ToolDone(Exception):
    """Raised by a tool callback once it has what it asked for (a forced tool such as save_triage): the provider stops
    there instead of sending the result back and waiting for the AI to say "saved", which doubled the wait."""


class ClaudeProvider:
    name = "claude"

    def __init__(self, api_key: str = "", model: str = "", model_deep: str = "", client=None):
        if client is None:
            import anthropic

            # never hang: a request that hasn't answered in 2 minutes fails (the SDK's own default is 10)
            client = anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=2)
        self.client, self.model, self.model_deep = client, model, model_deep

    @staticmethod
    def _block(b) -> dict:
        t = getattr(b, "type", None)
        if t == "text":
            return {"type": "text", "text": b.text}
        if t == "tool_use":
            return {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
        return b.model_dump() if hasattr(b, "model_dump") else dict(b.__dict__)

    supports_web_search = True
    supports_quick = True  # chat(..., quick=True): one forced tool, answered straight away

    def chat(self, system: str, tools: list[dict], prompt: str, on_tool: ToolCallback, deep: bool = False,
             history: list[dict] | None = None, web_search: bool = False,
             image: tuple[bytes, str] | None = None, quick: bool = False) -> str:
        messages: list[dict] = [{"role": "user" if h["role"] == "user" else "assistant", "content": h["text"]}
                                for h in (history or [])]
        if image:  # (bytes, mime type): only the fridge photo, only when someone taps
            import base64
            messages.append({"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": image[1],
                                             "data": base64.b64encode(image[0]).decode()}},
                {"type": "text", "text": prompt}]})
        else:
            messages.append({"role": "user", "content": prompt})
        all_tools = list(tools)
        if web_search:  # Claude searches the web itself (server-side); results come back with real links
            all_tools.append({"type": "web_search_20250305", "name": "web_search", "max_uses": 5,
                              "user_location": {"type": "approximate", "country": "GB",
                                                "timezone": "Europe/London"}})
        extra = {}
        if quick and len(tools) == 1 and not web_search:  # sorting calls: answer with the tool, no preamble
            extra["tool_choice"] = {"type": "tool", "name": tools[0]["name"]}
        for _ in range(MAX_STEPS):
            resp = self.client.messages.create(
                model=self.model_deep if deep else self.model, max_tokens=4096,
                system=system, tools=all_tools, messages=messages, **extra,
            )
            content = [self._block(b) for b in resp.content]
            # The API needs its own blocks back exactly as sent (search results carry encrypted content).
            messages.append({"role": "assistant", "content": list(resp.content) if web_search else content})
            if resp.stop_reason == "pause_turn":  # a long web search paused; send it back to carry on
                continue
            if resp.stop_reason != "tool_use":
                return "\n".join(b["text"] for b in content if b["type"] == "text").strip()
            results = []
            for b in content:
                if b["type"] == "tool_use":
                    try:
                        out, err = on_tool(b["name"], b["input"] or {})
                    except ToolDone:
                        return ""
                    results.append({"type": "tool_result", "tool_use_id": b["id"], "content": out, "is_error": err})
            messages.append({"role": "user", "content": results})
        return STOPPED


def gemini_schema(schema: dict) -> tuple[dict | None, tuple[str, ...]]:
    """A tool's input schema in the shape Gemini copes with best: a tool with no inputs gets no parameters at all,
    an open-ended object input (no properties of its own) becomes JSON text, and empty "required" lists go. Gemini
    has answered such schemas with errors (400s, and 500 "internal error"s) where Claude takes them as they are.
    Returns the schema (or None) and the names of the inputs to read back from JSON."""
    props = dict(schema.get("properties") or {})
    if not props:
        return None, ()
    as_json = []
    for k, v in props.items():
        if isinstance(v, dict) and v.get("type") == "object" and not v.get("properties"):
            props[k] = {"type": "string", "description": (v.get("description", "") + " Write it as JSON text.").strip()}
            as_json.append(k)
    out = {"type": "object", "properties": props}
    if schema.get("required"):
        out["required"] = list(schema["required"])
    return out, tuple(as_json)


def from_gemini_args(args: dict, as_json: tuple[str, ...]) -> dict:
    for k in as_json:
        if isinstance(args.get(k), str):
            try:
                v = json.loads(args[k] or "{}")
            except ValueError:
                v = {}
            args[k] = v if isinstance(v, dict) else {}
    return args


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str = "", model: str = "", model_deep: str = "", client=None,
                 fallbacks: tuple[str, ...] | None = None):
        if client is None:
            from google import genai

            try:
                from google.genai import types as gtypes
                client = genai.Client(api_key=api_key, http_options=gtypes.HttpOptions(timeout=120_000))
            except (ImportError, TypeError, AttributeError):  # an older google-genai without timeouts
                client = genai.Client(api_key=api_key)
        self.client, self.model, self.model_deep = client, model, model_deep
        self.fallbacks = tuple(GEMINI_FALLBACKS if fallbacks is None else fallbacks)
        self.used = ""  # the model that answered last (it can be a fallback)

    supports_web_search = False  # Gemini: product suggestions link to an Amazon search instead of a page
    supports_quick = True

    def chat(self, system: str, tools: list[dict], prompt: str, on_tool: ToolCallback, deep: bool = False,
             history: list[dict] | None = None, web_search: bool = False,
             image: tuple[bytes, str] | None = None, quick: bool = False) -> str:
        from google.genai import types

        decls, as_json = [], {}
        for t in tools:
            params, as_json[t["name"]] = gemini_schema(t["input_schema"])
            decls.append(types.FunctionDeclaration(name=t["name"], description=t["description"],
                                                   **({"parameters_json_schema": params} if params else {})))
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        if quick and len(decls) == 1:
            config = self._quick(config, decls[0].name)
        contents = [types.Content(role="user" if h["role"] == "user" else "model", parts=[types.Part(text=h["text"])])
                    for h in (history or [])]
        parts = [types.Part.from_bytes(data=image[0], mime_type=image[1])] if image else []
        contents.append(types.Content(role="user", parts=parts + [types.Part(text=prompt)]))
        model = self.model_deep if deep else self.model
        for _ in range(MAX_STEPS):
            resp, model = self._generate(model, contents=contents, config=config)  # stays on a fallback once used
            if not resp.candidates or resp.candidates[0].content is None:
                return "The AI returned no answer (possibly blocked by a safety filter)."
            reply = resp.candidates[0].content
            contents.append(reply)  # keep it whole: Gemini needs its thought signatures back
            parts = reply.parts or []
            calls = [p.function_call for p in parts if p.function_call]
            if not calls:
                return "\n".join(p.text for p in parts if p.text and not p.thought).strip()
            responses = []
            for fc in calls:
                try:
                    out, err = on_tool(fc.name, from_gemini_args(dict(fc.args or {}), as_json.get(fc.name, ())))
                except ToolDone:
                    return ""
                try:
                    payload = json.loads(out)
                except (TypeError, ValueError):
                    payload = out
                part = types.Part.from_function_response(
                    name=fc.name, response={"error": payload} if err else {"result": payload})
                if fc.id:
                    part.function_response.id = fc.id
                responses.append(part)
            contents.append(types.Content(role="user", parts=responses))
        return STOPPED

    QUICK_THINKING = "low"  # sorting doesn't need long thought; GEMINI_QUICK_THINKING changes it ("default" = model's own)

    def _quick(self, config, name: str):
        """A small sorting call: Gemini must answer with the one tool, and thinks briefly (flash models otherwise decide
        for themselves how long to think, which slows a simple job down). Only for callers that stop at the tool
        (ToolDone). Older google-genai packages without these options, or a model that refuses the thinking level,
        simply get the normal request."""
        import os

        from google.genai import types
        try:
            config = config.model_copy(update={"tool_config": types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="ANY", allowed_function_names=[name]))})
        except Exception:  # noqa: BLE001 - an older package: keep the plain request
            pass
        level = os.environ.get("GEMINI_QUICK_THINKING", self.QUICK_THINKING).strip().lower()
        if level and level != "default":
            try:
                config = config.model_copy(update={"thinking_config": types.ThinkingConfig(thinking_level=level.upper())})
            except Exception:  # noqa: BLE001
                pass
        return config

    @staticmethod
    def _status(e) -> int:
        return next((v for v in (getattr(e, a, None) for a in ("code", "status_code")) if isinstance(v, int)), 0)

    def _ask(self, m: str, kw: dict):
        """One request. A model that refuses the quick thinking level (a 400 about thinking) is asked again without it,
        and so are its retries and fallbacks."""
        try:
            return self.client.models.generate_content(model=m, **kw)
        except Exception as e:
            cfg = kw.get("config")
            if self._status(e) != 400 or getattr(cfg, "thinking_config", None) is None or "think" not in str(e).lower():
                raise
            log.info("Gemini %s doesn't take that thinking level; asking without it", m)
            kw["config"] = cfg.model_copy(update={"thinking_config": None})
            return self.client.models.generate_content(model=m, **kw)

    def _generate(self, model: str, **kw):
        """generate_content, tried again after a pause when Gemini has a passing problem on its side (a 5xx, such as
        "this model is currently experiencing high demand"), then on the fallback models, which have their own
        capacity. The Claude client retries by itself. Tools are never run twice: only the request to Gemini is
        repeated. Returns the answer and the model that gave it."""
        models = [model] + [m for m in self.fallbacks if m and m != model]
        last = None
        for i, m in enumerate(models):
            for wait in (*GEMINI_RETRY_WAITS, None):
                try:
                    resp = self._ask(m, kw)
                    self.used = m
                    return resp, m
                except Exception as e:
                    code = self._status(e)
                    if code < 500:
                        raise
                    last = e
                    if wait is None:
                        break
                    log.warning("Gemini %s server error %s, trying again in %ss: %s", m, code, wait, str(e)[:200])
                    time.sleep(wait)
            if i + 1 < len(models):
                log.warning("Gemini %s still busy, trying %s", m, models[i + 1])
        last.models_tried = models  # for the message: which models were tried
        raise last


PROVIDERS = {"claude": ClaudeProvider, "gemini": GeminiProvider}


def make_provider(name: str, settings) -> ClaudeProvider | GeminiProvider:
    if name == "gemini":
        import os
        fb = os.environ.get("GEMINI_FALLBACK_MODELS")
        fallbacks = None if fb is None else tuple(m.strip() for m in fb.split(",") if m.strip() and m.strip() != "none")
        return GeminiProvider(settings.gemini_api_key, settings.gemini_model, settings.gemini_model_deep,
                              fallbacks=fallbacks)
    if name == "claude":
        return ClaudeProvider(settings.anthropic_api_key, settings.model, settings.model_deep)
    raise ValueError(f"unknown provider {name!r}; use 'claude' or 'gemini'")
