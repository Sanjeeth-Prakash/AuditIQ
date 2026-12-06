"""
WebSocket endpoint for live pipeline progress.

Client connects to /ws/{job_id} right after upload.
Receives JSON events:
  {"type": "progress", "step": "transcribing", "progress": 40, "detail": "..."}
  {"type": "error",    "message": "..."}
  {"type": "complete", "call_id": 123}
"""

import asyncio
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..services.pipeline import get_events_since

router = APIRouter(tags=["websocket"])
logger = logging.getLogger(__name__)

POLL_INTERVAL = 0.3    # seconds between polls
MAX_IDLE_TICKS = 2000  # 10 minutes — covers slow CPU inference on large models


@router.websocket("/ws/{job_id}")
async def ws_progress(websocket: WebSocket, job_id: str):
    await websocket.accept()
    idx = 0
    idle = 0

    try:
        while True:
            new_events, done = get_events_since(job_id, idx)

            for event in new_events:
                await websocket.send_json(event)
                idx += 1
                idle = 0

            # Job finished and we've sent everything
            if done and not new_events:
                break

            idle += 1
            if idle > MAX_IDLE_TICKS:
                logger.warning("WS %s idle timeout", job_id)
                break

            await asyncio.sleep(POLL_INTERVAL)

    except WebSocketDisconnect:
        logger.info("WS %s client disconnected", job_id)
    except Exception as e:
        logger.error("WS %s error: %s", job_id, e)
        try:
            await websocket.send_json({"type": "error", "message": str(e)})
        except Exception:
            pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
