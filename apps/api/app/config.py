"""Runtime configuration loaded from environment via pydantic-settings.

Environment variables follow the names in the project's ``.env.example``. Tests
override values by passing ``Settings(...)`` directly or by setting env vars
before the FastAPI app is constructed.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py lives at <root>/apps/api/app/config.py
REPO_ROOT = Path(__file__).resolve().parents[3]

# Bumping ``PIPELINE_VERSION`` invalidates all cached docking results — treat it
# as a versioning capstone for ligand prep + docking + rescoring (any change to
# any of those means previous (smiles, pdb_id) cache entries are stale).
PIPELINE_VERSION = "v1.0"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Database ---
    database_url: str = Field(
        default="postgresql+asyncpg://dockbench:dockbench@localhost:5432/dockbench",
        alias="DATABASE_URL",
    )

    # --- Redis (Arq queue) ---
    redis_url: str = Field(default="redis://localhost:6379", alias="REDIS_URL")

    # --- S3 / object storage ---
    s3_endpoint: str | None = Field(default=None, alias="S3_ENDPOINT")
    s3_access_key: str = Field(default="minioadmin", alias="S3_ACCESS_KEY")
    s3_secret_key: str = Field(default="minioadmin", alias="S3_SECRET_KEY")
    s3_bucket: str = Field(default="dockbench", alias="S3_BUCKET")
    s3_region: str = Field(default="us-east-1", alias="S3_REGION")

    # --- External APIs (override only for tests / private mirrors) ---
    chembl_api_base: str = Field(
        default="https://www.ebi.ac.uk/chembl/api/data", alias="CHEMBL_API_BASE"
    )
    uniprot_api_base: str = Field(
        default="https://rest.uniprot.org", alias="UNIPROT_API_BASE"
    )
    pdb_api_base: str = Field(
        default="https://data.rcsb.org", alias="PDB_API_BASE"
    )
    alphafold_api_base: str = Field(
        default="https://alphafold.ebi.ac.uk/api", alias="ALPHAFOLD_API_BASE"
    )

    # --- Modal worker ---
    modal_app_name: str = Field(default="dockbench-docking", alias="MODAL_APP_NAME")
    modal_function_name: str = Field(default="dock_batch", alias="MODAL_FUNCTION_NAME")

    # --- ALFA DISCOVERY v1 demo ---
    # Where the curated dossiers, targets and Task-5 matrices live. Absolute by
    # default so the API does not depend on which directory it was started from.
    demo_data_dir: Path = Field(
        default=REPO_ROOT / "data" / "demo", alias="DEMO_DATA_DIR"
    )
    # The single switch between the hosted prototyping tier and self-hosted
    # inference. Nothing outside app/services/demo/providers/ reads it.
    structural_provider: str = Field(default="nim_cloud", alias="STRUCTURAL_PROVIDER")
    # Read by the NIM adapter straight from the environment. Declared here only
    # so a misconfiguration is visible at startup; never logged, never returned
    # by an endpoint, never passed to the frontend.
    ngc_api_key: str = Field(default="", alias="NGC_API_KEY", repr=False)
    # Whether `force_live=true` is honoured at all. OFF by default.
    #
    # Live inference is the one operation in this read-only demo that costs
    # something: it spends the project's free NIM quota and writes a new file
    # into the cache. The demo itself has no login, so without this flag the
    # "Re-Run Live Inference" button is an unauthenticated spend button for
    # anyone who can reach the port - and the quota it drains is the same one
    # the demo needs an hour later. Cache-first is the design; this makes
    # cache-only the default and live a decision the operator makes on the
    # server, not a field the client can set.
    demo_allow_live_inference: bool = Field(
        default=False, alias="DEMO_ALLOW_LIVE_INFERENCE"
    )

    # --- Behavior toggles ---
    pipeline_version: str = Field(default=PIPELINE_VERSION, alias="PIPELINE_VERSION")
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"], alias="CORS_ORIGINS"
    )
    # When True, the screens worker dispatches Modal calls. When False (tests,
    # offline dev), the worker reads from a local fixture instead.
    enable_modal_dispatch: bool = Field(default=True, alias="ENABLE_MODAL_DISPATCH")
    # When True, the screens worker runs ToolUniverse / ADMET-AI validation
    # on every compound after rescoring. Costs a few seconds per compound
    # the first time it's seen (cached on compounds.validation_json after).
    enable_validation: bool = Field(default=True, alias="ENABLE_VALIDATION")

    # --- Docking backend (see services/docking.py) ---
    # "gnina_http" — lab GPU services (GNINA + DiffDock pocket probe).
    # "modal"      — hosted DiffDock-L + GNINA worker, needs MODAL_TOKEN_*.
    # "fake"       — synthetic scores for offline dev; the UI flags these.
    # Unset keeps the legacy switch: ENABLE_MODAL_DISPATCH → modal, else fake.
    docking_backend: str | None = Field(default=None, alias="DOCKING_BACKEND")
    gnina_url: str | None = Field(default=None, alias="GNINA_URL")
    diffdock_url: str | None = Field(default=None, alias="DIFFDOCK_URL")
    # 32 recovers the 1M17 crystal pose (erlotinib) within the top 2 poses at
    # the same ~19 s wall time as 8/16 on the lab A10, which do not.
    gnina_exhaustiveness: int = Field(default=32, alias="GNINA_EXHAUSTIVENESS")
    gnina_num_modes: int = Field(default=9, alias="GNINA_NUM_MODES")
    # Parallel GNINA requests per screen. The GPU is shared with other lab
    # services, so keep this low; worker max_jobs multiplies it.
    gnina_concurrency: int = Field(default=3, alias="GNINA_CONCURRENCY")
    gnina_timeout_s: float = Field(default=420.0, alias="GNINA_TIMEOUT_S")

    # --- Guard rails for the public instance ---
    screens_per_client_per_hour: int = Field(
        default=6, alias="SCREENS_PER_CLIENT_PER_HOUR"
    )
    max_active_screens: int = Field(default=6, alias="MAX_ACTIVE_SCREENS")

    @property
    def resolved_docking_backend(self) -> str:
        if self.docking_backend:
            return self.docking_backend
        return "modal" if self.enable_modal_dispatch else "fake"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
