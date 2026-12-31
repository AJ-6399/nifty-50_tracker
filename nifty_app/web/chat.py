"""The address that the chat on the options page talks to."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import db as database
from ..assistant.answers import MENU, answer, out_of_bounds
from ..assistant.question import NotUnderstood, Query, read
from ..assistant.reader import ask_service
from ..config import IST, market_calendar, settings

router = APIRouter()
MENU_QUESTIONS = {q for group in MENU for _, q in group["items"]}  # the fixed rules know these, so they need no service


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    day: date                      # what the page shows
    expiry: date | None = None     # empty means the nearest
    previous: Query | None = None  # how the last question was read, so that "and for puts?" works


@router.get("/api/options/chat")
def menu():
    return {"menu": MENU}


@router.post("/api/options/chat")
def chat(question: Question):
    today, conf, query = datetime.now(IST).date(), settings(), None
    if question.text not in MENU_QUESTIONS:
        query = ask_service(question.text, today, question.day, question.previous, conf["assistant"])
    try:
        query = query or read(question.text, today, question.previous)
    except NotUnderstood as e:
        return out_of_bounds(e.words) | {"query": None}
    if query.topic == "outside":
        return out_of_bounds([]) | {"query": None}
    with database.session() as s:
        reply = answer(s, query, question.day, question.expiry, conf, market_calendar())
    return reply | {"query": query if reply["kind"] == "answer" else None}
