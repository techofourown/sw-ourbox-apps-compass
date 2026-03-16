from pathlib import Path
import tempfile

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .analysis import CompassService
from .artifact_store import ArtifactStore
from .config import get_settings

settings = get_settings()
store = ArtifactStore(settings.data_root)
service = CompassService(store, settings)
app = FastAPI(title='Compass', version='0.4.0')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_credentials=True, allow_methods=['*'], allow_headers=['*'])
UI_DIR = Path(__file__).resolve().parent.parent / 'ui'
app.mount('/assets', StaticFiles(directory=str(UI_DIR)), name='assets')


@app.get('/health')
def health() -> dict:
    return {
        'status': 'ok',
        'app': 'ourbox-compass',
        'runtime_mode': settings.runtime_mode,
        'tts_provider': settings.tts_provider,
    }


@app.get('/')
def index() -> HTMLResponse:
    return HTMLResponse((UI_DIR / 'index.html').read_text(encoding='utf-8'))


@app.get('/service-worker.js')
def service_worker() -> FileResponse:
    return FileResponse(UI_DIR / 'service-worker.js', media_type='application/javascript')


@app.get('/api/compass/bootstrap')
def bootstrap() -> JSONResponse:
    return JSONResponse(service.bootstrap())


@app.post('/api/compass/active-workspace')
def set_active_workspace(payload: dict[str, str]) -> JSONResponse:
    workspace_id = (payload.get('workspace_id') or '').strip()
    if not workspace_id:
        raise HTTPException(400, 'workspace_id required')
    if not store.workspace_dir(workspace_id).exists():
        raise HTTPException(404, 'workspace not found')
    service.set_active_workspace(workspace_id)
    return JSONResponse(service.bootstrap())


@app.delete('/api/compass/active-workspace')
def clear_active_workspace() -> JSONResponse:
    service.clear_active_workspace()
    return JSONResponse(service.bootstrap())


@app.post('/api/compass/workspaces/upload')
async def upload(file: UploadFile = File(...), workspace_name: str | None = Form(None)) -> JSONResponse:
    if not file.filename:
        raise HTTPException(400, 'filename required')
    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as handle:
        while True:
            chunk = await file.read(65536)
            if not chunk:
                break
            handle.write(chunk)
        temp = Path(handle.name)
    try:
        if temp.stat().st_size == 0:
            raise HTTPException(400, 'uploaded PDF was empty or unavailable on this device')
        return JSONResponse(service.create_from_pdf(temp, workspace_name or Path(file.filename).stem))
    finally:
        temp.unlink(missing_ok=True)


@app.post('/api/compass/workspaces/{workspace_id}/conversation/start')
def start_conversation(workspace_id: str) -> JSONResponse:
    if not store.workspace_dir(workspace_id).exists():
        raise HTTPException(404, 'workspace not found')
    return JSONResponse(service.start_conversation(workspace_id))


@app.get('/api/compass/workspaces/{workspace_id}/conversation')
def conversation_state(workspace_id: str) -> JSONResponse:
    if not store.workspace_dir(workspace_id).exists():
        raise HTTPException(404, 'workspace not found')
    return JSONResponse(service.conversation_state(workspace_id))


@app.post('/api/compass/workspaces/{workspace_id}/conversation/turns')
def submit_turn(workspace_id: str, payload: dict[str, str]) -> JSONResponse:
    if not store.workspace_dir(workspace_id).exists():
        raise HTTPException(404, 'workspace not found')
    text = (payload.get('text') or '').strip()
    if not text:
        raise HTTPException(400, 'text required')
    return JSONResponse(service.submit_turn(workspace_id, text))


@app.get('/api/compass/workspaces/{workspace_id}/summary')
def summary(workspace_id: str) -> JSONResponse:
    if not store.workspace_dir(workspace_id).exists():
        raise HTTPException(404, 'workspace not found')
    return JSONResponse(service.snapshot(workspace_id))


@app.post('/api/compass/workspaces/{workspace_id}/speech/synthesize')
def speech_synthesize(workspace_id: str, payload: dict[str, str]) -> JSONResponse:
    if not store.workspace_dir(workspace_id).exists():
        raise HTTPException(404, 'workspace not found')
    text = (payload.get('text') or '').strip()
    if not text:
        raise HTTPException(400, 'text required')
    return JSONResponse(
        service.synthesize_speech(
            workspace_id,
            text,
            assistant_turn_id=payload.get('assistant_turn_id'),
            stem_hint=payload.get('stem_hint'),
        )
    )


@app.get('/api/compass/workspaces/{workspace_id}/exports/{filename}')
def export_file(workspace_id: str, filename: str) -> FileResponse:
    path = store.exports_dir(workspace_id) / filename
    if not path.exists():
        raise HTTPException(404, 'export not found')
    media = 'application/pdf' if path.suffix.lower() == '.pdf' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    return FileResponse(path, media_type=media, filename=filename)


@app.get('/api/compass/workspaces/{workspace_id}/media/{filename}')
def media_file(workspace_id: str, filename: str) -> FileResponse:
    path = store.media_dir(workspace_id) / filename
    if not path.exists():
        raise HTTPException(404, 'media not found')
    media_type = 'audio/wav' if path.suffix.lower() == '.wav' else ('video/mp4' if path.suffix.lower() == '.mp4' else 'application/octet-stream')
    return FileResponse(path, media_type=media_type, filename=filename)
