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
    release_dir: Path = field(default_factory=lambda: Path(_env("NGONT_RELEASE_DIR", str(ROOT / "release"))))
    draft_dir: Path = field(default_factory=lambda: Path(_env("NGONT_DRAFT_DIR", str(ROOT / "drafts"))))
    cache_dir: Path = field(default_factory=lambda: Path(_env("NGONT_CACHE_DIR", str(ROOT / ".cache"))))
    schema: Path = field(default_factory=lambda: ROOT / "schema" / "sop.yaml")
    prompt_file: Path = field(default_factory=lambda: ROOT / "prompts" / "extract.json")
    docling_serve_url: str = field(default_factory=lambda: _env("DOCLING_SERVE_URL"))
    docling_serve_key: str = field(default_factory=lambda: _env("DOCLING_SERVE_API_KEY"))
    extract_model: str = field(default_factory=lambda: _env("EXTRACT_MODEL", "gemini-2.5-flash"))
    link_model: str = field(default_factory=lambda: _env("LINK_MODEL", "anthropic/<model-name>"))
    agg_url: str = field(default_factory=lambda: _env("AGG_URL"))
    agg_key: str = field(default_factory=lambda: _env("AGG_KEY"))
    openlineage_url: str = field(default_factory=lambda: _env("OPENLINEAGE_URL"))
    fuseki_url: str = field(default_factory=lambda: _env("FUSEKI_URL", "http://localhost:3030/sop"))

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
