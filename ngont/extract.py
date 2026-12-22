"""Grounded extraction with Claude (Messages API) or, for other models, LangExtract, behind a content-addressed cache.

Every fact keeps the character range it came from; facts that can't be located are dropped.
The prompt lives in prompts/extract.json and is versioned by hash, so a GEPA-optimized
prompt invalidates exactly the cache entries it affects.
"""
import json
import os

from ngont import cache
from ngont.config import settings


def load_prompt() -> dict:
    p = json.loads(settings.prompt_file.read_text())
    p["hash"] = cache.file_hash(settings.prompt_file)
    return p


def _examples(prompt: dict):
    import langextract as lx

    return [
        lx.data.ExampleData(
            text=ex["text"],
            extractions=[
                lx.data.Extraction(
                    extraction_class=e["class"], extraction_text=e["text"], attributes=e.get("attributes")
                )
                for e in ex["extractions"]
            ],
        )
        for ex in prompt["examples"]
    ]


def _extract_section(text: str, prompt: dict) -> list[dict]:
    if settings.extract_model.startswith("claude-"):
        from ngont import claude

        return claude.extract(text, prompt, settings.extract_model)
    import langextract as lx

    # Extra provider settings (base_url, batch mode for backfills, ...) as JSON in LX_MODEL_PARAMS.
    params = json.loads(os.environ.get("LX_MODEL_PARAMS", "{}"))
    res = lx.extract(
        text_or_documents=text,
        prompt_description=prompt["instructions"],
        examples=_examples(prompt),
        model_id=settings.extract_model,
        extraction_passes=2,
        **({"language_model_params": params} if params else {}),
    )
    return [
        {
            "class": e.extraction_class,
            "text": e.extraction_text,
            "attrs": e.attributes or {},
            "span": [e.char_interval.start_pos, e.char_interval.end_pos],
        }
        for e in res.extractions
        if e.char_interval                     # not found in the source -> drop it
    ]


def facts(sections: list[dict], doc_id: str, version: str) -> list[dict]:
    prompt = load_prompt()
    schema_hash = cache.file_hash(settings.schema)
    out = []
    for s in sections:
        k = cache.key(text=s["text"], prompt=prompt["hash"], model=settings.extract_model, schema=schema_hash)
        for f in cache.cached("extract", k, lambda s=s: _extract_section(s["text"], prompt)):
            out.append({**f, "doc": doc_id, "version": version, "section": s["heading"],
                        "prompt": prompt["version"], "model": settings.extract_model})
    return out
