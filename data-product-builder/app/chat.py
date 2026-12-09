"""The conversation: one user turn through the agent, streamed to the page as server-sent events, and the routes for
the KPI library and the data products.

  POST /api/requests/{id}/chat       {"message": "...", "reason": "..."}  → events, one per line:
                                     {"type": "tool", "name", "status": "start" | "done"}   the agent's steps
                                     {"type": "text", "text"}                                what it says
                                     {"type": "card", "card"}                                a card for the screen
                                     {"type": "request", "request"}                          the request afterwards
                                     {"type": "error", "message"} · {"type": "done"}
  GET  /api/requests/{id}/messages   the conversation so far (for a reload)
  GET  /api/kpi-library              the library's entries
  POST /api/kpi-library              {"entry": {...}} → a pull request changing kpi_library.yaml
  GET  /api/data-products            the data products merged on main

A tap is a message like any other: the button's words. The reason for a decline comes with the tap. The user's token
(on Databricks) is kept for this turn only.
"""

import asyncio
import re
import json
import logging
from collections import defaultdict
from uuid import uuid4

import yaml
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel, Field

from . import store
from .agent import agent as agent_module
from .agent import tools
from .api import User
from .builder import Builder
from .engine import kpi, repo

log = logging.getLogger(__name__)
APP_NAME = "data_product_builder"
MOST_AI_CALLS_PER_TURN = 16
BUSY = "I couldn't respond just now, as the service is busy. Please send that again in a few seconds."
def spoken(text: str) -> str:
    """What the model says, without its thinking: some models (through the AI Gateway) put their reasoning in the
    reply, ending it with </think>. Only what comes after is for the user."""
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    return text.split("</think>")[-1].strip()


STUCK = "I couldn't complete that in one step. Could you rephrase it, or break it into smaller steps?"


class Turn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    reason: str | None = Field(default=None, max_length=1000)


class LibraryChange(BaseModel):
    entry: dict


def router(builder: Builder, user_dependency, serving_endpoint: str) -> APIRouter:
    api = APIRouter(prefix="/api")
    sessions = InMemorySessionService()
    runner: dict[str, Runner] = {}
    turns = defaultdict(asyncio.Lock)   # one turn at a time per request
    tools.BUILDER["builder"] = builder

    def get_runner() -> Runner:
        if "runner" not in runner:   # built on first use, so the app starts without the model
            runner["runner"] = Runner(app_name=APP_NAME, agent=agent_module.build(serving_endpoint),
                                      session_service=sessions)
        return runner["runner"]

    def event(payload: dict) -> str:
        return f"data: {json.dumps(payload, default=str)}\n\n"

    @api.post("/requests/{request_id}/chat")
    async def chat(request_id: str, turn: Turn, who: User = Depends(user_dependency)):
        try:
            store.get(builder.engine, request_id)
        except store.NotFound:
            raise HTTPException(404, "No such request.") from None

        async def events():
            async with turns[request_id]:
                store.record_message(builder.engine, request_id, who.email, turn.message.strip())
                if not await sessions.get_session(app_name=APP_NAME, user_id=who.email, session_id=request_id):
                    await sessions.create_session(app_name=APP_NAME, user_id=who.email, session_id=request_id,
                                                  state={"request_id": request_id, "user": who.email})
                try:
                    async for happened in get_runner().run_async(
                            user_id=who.email, session_id=request_id,
                            state_delta={"temp:token": who.token, "temp:reason": turn.reason},
                            new_message=types.Content(role="user", parts=[types.Part(text=turn.message.strip())]),
                            run_config=RunConfig(max_llm_calls=MOST_AI_CALLS_PER_TURN)):
                        for call in happened.get_function_calls():
                            yield event({"type": "tool", "name": call.name, "status": "start"})
                        for response in happened.get_function_responses():
                            yield event({"type": "tool", "name": response.name, "status": "done"})
                            shown = (response.response or {}).get("user_sees")
                            if shown:   # saved at once: a page that closes mid-turn still finds it on reload
                                store.record_reply(builder.engine, request_id, shown["text"], shown.get("component"))
                                if shown["text"]:
                                    yield event({"type": "text", "text": shown["text"]})
                                if shown.get("component"):
                                    yield event({"type": "card", "card": shown["component"]})
                        if happened.is_final_response() and happened.content and not happened.get_function_responses():
                            text = spoken("".join(p.text or "" for p in happened.content.parts
                                                  if p.text and not p.thought))
                            if text.strip():
                                store.record_reply(builder.engine, request_id, text, None)
                                yield event({"type": "text", "text": text})
                except Exception as error:   # noqa: BLE001, the model or a tool failed: say so, keep the request as is
                    log.exception("Turn failed on request %s", request_id)
                    message = STUCK if "llm calls limit" in str(error).lower() else BUSY
                    store.record_reply(builder.engine, request_id, message, None)
                    yield event({"type": "error", "message": message})
                yield event({"type": "request", "request": store.get(builder.engine, request_id)})
                yield event({"type": "done"})

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @api.post("/requests/{request_id}/refresh")
    def refresh(request_id: str, who: User = Depends(user_dependency)):
        """Looks at what's happening outside the app for this request now (its pull request merged or closed?)."""
        try:
            return builder.check_review(request_id)
        except store.NotFound:
            raise HTTPException(404, "No such request.") from None

    @api.get("/requests/{request_id}/messages")
    def messages(request_id: str, who: User = Depends(user_dependency)):
        try:
            store.get(builder.engine, request_id)
        except store.NotFound:
            raise HTTPException(404, "No such request.") from None
        return store.conversation(builder.engine, request_id)

    @api.get("/kpi-library")
    def library(who: User = Depends(user_dependency)):
        return list(builder.library().values())

    @api.post("/kpi-library", status_code=201)
    def change_library(change: LibraryChange, who: User = Depends(user_dependency)):
        entry = change.entry
        problems = [f"{field} is required." for field in ("name", "title", "definition", "shape") if not entry.get(field)]
        if entry.get("shape") not in kpi.SHAPES:
            problems.append(f"shape must be one of {', '.join(kpi.SHAPES)}.")
        if entry.get("shape") == "ratio" and not (isinstance(entry.get("constant"), (int, float))
                                                   and entry["constant"] > 0):
            problems.append("constant must be a positive number.")
        if problems:
            raise HTTPException(422, " ".join(problems))
        entries = builder.library()
        changed = entry["name"] in entries
        entries[entry["name"]] = entry
        text = ("# The KPI library (see the app's KPI library screen). Changed through pull requests.\n"
                + yaml.safe_dump(list(entries.values()), sort_keys=False, allow_unicode=True))
        branch = f"kpi/{entry['name']}-{uuid4().hex[:4]}"
        try:
            repo.new_branch(branch)
            repo.commit(branch, {"kpi_library.yaml": text},
                        f"kpi_library: {'change' if changed else 'add'} {entry['name']}")
            pull = repo.raise_pull_request(
                branch, f"KPI library: {'change' if changed else 'add'} {entry['name']}",
                f"{'Changes' if changed else 'Adds'} **{entry['title']}** in the KPI library.\n\n"
                f"Definition: {entry['definition']}\n\nRequested by {who.email} in the Data Product Builder. "
                "Check the formula and constants with the KPI's owner before merging.")
        except RuntimeError as error:
            raise HTTPException(502, f"GitHub didn't take the change: {error}") from None
        return {"pull_request": pull}

    @api.get("/data-products")
    def data_products(who: User = Depends(user_dependency)):
        """The live products, each with where it is in its life (review due, retiring, ...) and in gold (live,
        building, failed: gold_sync.py)."""
        try:
            products = builder.lifecycle.catalogue()
        except RuntimeError:   # GitHub isn't set up yet (see Setup): nothing to list
            return []
        return [p | {"gold_status": builder.gold.describe(p["id"])} for p in products]

    return api
