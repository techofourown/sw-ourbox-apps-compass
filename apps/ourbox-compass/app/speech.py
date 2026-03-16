from __future__ import annotations

from pathlib import Path
from typing import Any
import math
import subprocess
import wave

from .artifact_store import ArtifactStore
from .config import Settings

class SpeechService:
    def __init__(self, store: ArtifactStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings

    def _artifact_slug(self, prefix: str) -> str:
        return f"{prefix}-{self.store.now().replace(':', '').replace('-', '').replace('.', '').lower()}"

    def _write_mock_wav(self, target: Path, seconds: float = 1.0) -> None:
        sample_rate = 16000
        amplitude = 12000
        frame_count = int(sample_rate * seconds)
        with wave.open(str(target), 'wb') as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            for idx in range(frame_count):
                phase = 2.0 * math.pi * 330.0 * (idx / sample_rate)
                sample = int(amplitude * math.sin(phase))
                handle.writeframesraw(sample.to_bytes(2, byteorder='little', signed=True))

    def synthesize(
        self,
        workspace_id: str,
        text: str,
        *,
        assistant_turn_id: str | None = None,
        stem_hint: str | None = None,
    ) -> dict[str, Any]:
        provider = self.settings.tts_provider
        media_dir = self.store.media_dir(workspace_id)
        stem = self.store.slugify(stem_hint or assistant_turn_id or self._artifact_slug('reply'), 72)
        output = media_dir / f'{stem}.wav'

        if provider == 'mock':
            self._write_mock_wav(output)
        else:
            if provider not in {'espeak-ng', 'espeak_ng', 'espeak'}:
                raise RuntimeError(f'unsupported TTS provider: {provider}')
            subprocess.run(
                [self.settings.espeak_bin, '-w', str(output), text],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

        artifact = self.store.write_artifact(
            workspace_id,
            'speech-output',
            stem,
            {
                'id': 'speech-output:' + stem,
                'provider': provider,
                'assistant_turn_id': assistant_turn_id,
                'blob_path': str(output.relative_to(self.store.workspace_dir(workspace_id))),
                'summary': text[:240],
            },
            body=f"# Speech output\n\nAssistant turn: `{assistant_turn_id or 'n/a'}`\n\n{text}\n",
        )
        return {
            'filename': output.name,
            'url': f'/api/compass/workspaces/{workspace_id}/media/{output.name}',
            'artifact_id': artifact.id,
            'provider': provider,
        }
