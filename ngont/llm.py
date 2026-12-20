"""One client for the company LLM aggregator (OpenAI Responses, Gemini and Anthropic Messages routes)."""
from ngont.config import settings

# Route paths depend on how your aggregator exposes each vendor API.
ROUTES = {"openai": "/openai", "gemini": "/gemini", "anthropic": "/anthropic"}


def ask(prompt: str, model: str | None = None, json_mode: bool = False) -> str:
    from litellm import completion

    model = model or settings.link_model                  # e.g. "anthropic/<model-name>"
    vendor = model.split("/", 1)[0]
    extra = {"response_format": {"type": "json_object"}} if json_mode else {}
    r = completion(
        model=model,
        api_base=settings.agg_url + ROUTES.get(vendor, ""),
        api_key=settings.agg_key,
        messages=[{"role": "user", "content": prompt}],
        **extra,
    )
    return r.choices[0].message.content
