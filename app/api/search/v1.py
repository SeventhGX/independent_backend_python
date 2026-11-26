import json
import logging
from contextlib import aclosing, contextmanager
from functools import partial
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from openai import APIConnectionError, APIStatusError, APITimeoutError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.models.search import Favorite, SearchBody, Selection
from app.repositories import searchRepo
from app.services.searchServ import GeneralSearch
from app.utils.auth import UserDep
from app.utils.deepseek_crawler import DeepSeekCrawlerError

router = APIRouter(prefix="/search/v1")
STREAM_RESPONSES = {200: {"content": {"text/event-stream": {}}}}


@contextmanager
def upstream_errors():
    try:
        yield
    except DeepSeekCrawlerError as exc:
        raise HTTPException(503 if exc.code == "missing_configuration" else 502, str(exc)) from exc
    except (httpx.TimeoutException, APITimeoutError) as exc:
        raise HTTPException(504, "DeepSeek 请求超时") from exc
    except (httpx.HTTPStatusError, APIStatusError) as exc:
        raise HTTPException(502, f"DeepSeek 请求失败（HTTP {exc.response.status_code}）") from exc
    except (httpx.RequestError, APIConnectionError, ValueError) as exc:
        raise HTTPException(502, "DeepSeek 连接失败或响应格式错误") from exc


def success(data):
    return {"message": "success", "code": 200, "data": data}


async def _response(events, persist, stream: bool):
    async def responses():
        async with aclosing(events):
            with upstream_errors():
                async for event in events:
                    if event["type"] == "result":
                        saved = await run_in_threadpool(persist, event["data"])
                        yield {"type": "result", "data": saved}
                        return
                    yield event
        raise HTTPException(502, "未收到完整的搜索响应")

    if not stream:
        async with aclosing(responses()) as frames:
            async for frame in frames:
                if frame["type"] == "result":
                    return success(frame["data"])

    async def sse():
        try:
            async with aclosing(responses()) as frames:
                async for frame in frames:
                    yield f"data: {json.dumps(jsonable_encoder(frame), ensure_ascii=False)}\n\n"
        except HTTPException as exc:
            yield f"data: {json.dumps({'type': 'error', 'status': exc.status_code, 'message': exc.detail}, ensure_ascii=False)}\n\n"
        except SQLAlchemyError:
            logging.getLogger(__name__).error("Failed to persist search result")
            yield 'data: {"type":"error","status":500,"message":"保存搜索记录失败"}\n\n'
        yield "data: [DONE]\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/search", responses=STREAM_RESPONSES)
async def search(body: SearchBody, current_user: UserDep, stream: bool = False):
    return await _response(GeneralSearch().search_events(body),
                           partial(searchRepo.create, current_user.id, body.question), stream)


@router.get("/history")
def history(current_user: UserDep):
    return success(searchRepo.history(current_user.id))


@router.get("/history/{record_id}")
def detail(record_id: UUID, current_user: UserDep):
    return success(searchRepo.detail(current_user.id, record_id))


@router.post("/history/{record_id}/summary", responses=STREAM_RESPONSES)
async def summarize(record_id: UUID, body: Selection, current_user: UserDep, stream: bool = False):
    record = await run_in_threadpool(searchRepo.detail, current_user.id, record_id)
    by_id = {r["id"]: r for r in record.search_data["results"]}
    if not all(i in by_id for i in body.result_ids):
        raise HTTPException(422, "所选编号不属于本次搜索")
    def save(summary):
        searchRepo.save_summary(current_user.id, record_id, summary)
        return summary

    events = GeneralSearch().summary_events(record.question, [by_id[i] for i in body.result_ids])
    return await _response(events, save, stream)


@router.patch("/history/{record_id}/favorite")
def favorite(record_id: UUID, body: Favorite, current_user: UserDep):
    searchRepo.favorite(current_user.id, record_id, body.favorite)
    return success({"favorite": body.favorite})


@router.delete("/history/{record_id}")
def delete(record_id: UUID, current_user: UserDep):
    searchRepo.delete(current_user.id, record_id)
    return success(None)