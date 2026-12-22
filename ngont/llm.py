"""claude-* models go straight to the Anthropic Messages API; "vendor/model" names go to the company aggregator."""
from ngont import claude
from ngont.config import settings

# Route paths depend on how your aggregator exposes each vendor API.
ROUTES = {"openai": "/openai", "gemini": "/gemini", "anthropic": "/anthropic"}


def ask(prompt: str, model: str | None = None, json_mode: bool = False) -> str:
    model = model or settings.link_model
    if model.startswith("claude-"):
        return claude.text(prompt, model, purpose="align")
    from litellm import completion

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
