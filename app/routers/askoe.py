"""ASKOE DTEK workbook parse + sample download for the arbitrage emulator."""

from __future__ import annotations

import logging
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response

from app.askoe_xlsx import build_askoe_example_xlsx, parse_askoe_xlsx

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/askoe", tags=["askoe"])

_NO_STORE = {"Cache-Control": "no-store, max-age=0, must-revalidate"}
_MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@router.post("/parse")
async def post_askoe_parse(file: UploadFile = File(...)) -> JSONResponse:
    """Parse a DTEK ASKOE A+ hourly workbook into JSON days."""
    blob = await file.read()
    if len(blob) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 5 MB)")
    try:
        parsed = parse_askoe_xlsx(blob)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("ASKOE parse failed: %s", exc)
        raise HTTPException(status_code=400, detail="Could not read ASKOE workbook") from exc
    return JSONResponse(
        content={
            "ok": True,
            "fileName": (file.filename or "").strip() or "askoe.xlsx",
            **parsed,
        },
        headers=_NO_STORE,
    )


@router.get("/example.xlsx")
async def get_askoe_example() -> Response:
    """Three-tab DTEK-style sample (Nov / Feb / Jul) for the upload card."""
    blob = build_askoe_example_xlsx()
    return Response(
        content=blob,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            **_NO_STORE,
            "Content-Disposition": 'attachment; filename="askoe-example-dtek.xlsx"',
        },
    )
