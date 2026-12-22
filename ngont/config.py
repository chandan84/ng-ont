"""All settings come from the environment (.env in dev, a secrets store in prod)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    base: str = field(default_factory=lambda: _env("NGONT_BASE_IRI", "https://payer.example/"))
    store: str = field(default_factory=lambda: _env("NGONT_STORE") or str(ROOT / "data"))      # folder or s3://bucket/prefix
    schema: Path = field(default_factory=lambda: ROOT / "schema" / "sop.yaml")
    prompt_file: Path = field(default_factory=lambda: ROOT / "prompts" / "extract.json")
    docling_serve_url: str = field(default_factory=lambda: _env("DOCLING_SERVE_URL"))
    docling_serve_key: str = field(default_factory=lambda: _env("DOCLING_SERVE_API_KEY"))
    extract_model: str = field(default_factory=lambda: _env("EXTRACT_MODEL", "claude-sonnet-5-6"))
    link_model: str = field(default_factory=lambda: _env("LINK_MODEL", "claude-haiku-5-5"))
    chat_model: str = field(default_factory=lambda: _env("CHAT_MODEL", "claude-sonnet-5-6"))
    agg_url: str = field(default_factory=lambda: _env("AGG_URL"))
    agg_key: str = field(default_factory=lambda: _env("AGG_KEY"))
    openlineage_url: str = field(default_factory=lambda: _env("OPENLINEAGE_URL"))
    fuseki_url: str = field(default_factory=lambda: _env("FUSEKI_URL", "http://localhost:3030/sop"))

    @property
    def is_dev(self) -> bool:
        return not os.environ.get("NGONT_STORE")

    @property
    def sop(self) -> str:
        return self.base + "sop/"

    @property
    def graph_base(self) -> str:
        return self.base + "graph/"

    @property
    def registry(self) -> str:
        return self.base + "graph/registry"


settings = Settings()
