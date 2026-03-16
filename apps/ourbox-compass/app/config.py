from dataclasses import dataclass
from pathlib import Path
import os


def _clean_env(name: str, default: str = '') -> str:
    return (os.environ.get(name, default).strip() or default).strip()


def _discover_repo_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in [here.parent, *here.parents]:
        if (candidate / 'prompts' / 'agent-system-template.md').exists() and (
            candidate / 'schemas' / 'conversation-tool-contract.json'
        ).exists():
            return candidate
    return here.parents[1]


@dataclass(frozen=True)
class Settings:
    data_root: Path
    guides_root: Path
    prompts_root: Path
    schemas_root: Path
    runtime_mode: str
    llm_base_url: str | None
    llm_model: str | None
    tts_provider: str
    espeak_bin: str
    voice_playback_default: bool


def get_settings() -> Settings:
    repo_root = _discover_repo_root()
    data_root = Path(os.environ.get('COMPASS_DATA_ROOT', '/tmp/compass-data')).resolve()
    guides_root = Path(os.environ.get('COMPASS_GUIDES_ROOT', '/tmp/compass-guides')).resolve()
    data_root.mkdir(parents=True, exist_ok=True)
    guides_root.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_root=data_root,
        guides_root=guides_root,
        prompts_root=(repo_root / 'prompts').resolve(),
        schemas_root=(repo_root / 'schemas').resolve(),
        runtime_mode=_clean_env('COMPASS_RUNTIME_MODE', 'heuristic').lower(),
        llm_base_url=os.environ.get('COMPASS_LLM_BASE_URL') or None,
        llm_model=os.environ.get('COMPASS_LLM_MODEL') or None,
        tts_provider=_clean_env('COMPASS_TTS_PROVIDER', 'mock').lower(),
        espeak_bin=_clean_env('COMPASS_ESPEAK_BIN', 'espeak-ng'),
        voice_playback_default=_clean_env('COMPASS_VOICE_PLAYBACK_DEFAULT', '1') not in {'0', 'false', 'no'},
    )
