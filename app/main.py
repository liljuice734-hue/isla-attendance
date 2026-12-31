"""The web pages and their API."""

import os
import time
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.db import Database
from app.service import Attendance, Problem

WEB = Path(__file__).parent / "web"


def words(most: int, least: int = 1):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=least, max_length=most, pattern=r"^[^\x00-\x1f]*$")]


Time = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Days = Annotated[str, StringConstraints(pattern=r"^1?2?3?4?5?6?7?$")]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignIn(Body):
    name: words(80)
    password: Annotated[str, Field(max_length=200)]


class Punch(Body):
    id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
    person: int
    kind: Literal["in", "out"]
    at: Annotated[int, Field(ge=1_600_000_000, le=9_999_999_999)]
    pin: Annotated[str, Field(max_length=400)]
    waited: bool


class Punches(Body):
    sent_at: Annotated[int, Field(ge=0, le=9_999_999_999)]
    punches: Annotated[list[Punch], Field(min_length=1, max_length=20)]


class NewPerson(Body):
    name: words(80)
    job: words(80, 0) = ""
    starts: Time = "08:00"
    days: Days = "12345"


class EditPerson(Body):
    name: words(80) = None
    job: words(80, 0) = None
    starts: Time = None
    days: Days = None
    active: bool = None


class NewTime(Body):
    person: int
    kind: Literal["in", "out"]
    day: date
    time: Time
    reason: words(300, 3)


class Decision(Body):
    count: bool
    reason: words(300, 3)


class NewPhone(Body):
    name: words(60)


def create_app(database: str, zone: str = "Africa/Lusaka", clock=time.time, https: bool = False) -> FastAPI:
    app = FastAPI(title="Isla Attendance", docs_url=None, redoc_url=None, openapi_url=None)
    a = app.state.attendance = Attendance(Database(database), zone, clock)
    cookie = "__Host-session" if https else "session"

    @app.middleware("http")
    async def guard(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and origin.partition("//")[2] != request.headers.get("host"):
            return JSONResponse({"detail": "This came from another website."}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
        return response

    @app.exception_handler(Problem)
    def problem(_r, e: Problem):
        return JSONResponse({"detail": e.text}, e.status)

    @app.exception_handler(RequestValidationError)
    def not_valid(_r, e: RequestValidationError):
        return JSONResponse({"detail": f"Please check the {str(e.errors()[0]['loc'][-1]).replace('_', ' ')}"}, 422)

    def supervisor(request: Request) -> str:
        return a.supervisor(request.cookies.get(cookie))

    def phone(authorization: Annotated[str, Header()] = "") -> int:
        return a.phone(authorization.removeprefix("Phone "))

    Who, Phone = Annotated[str, Depends(supervisor)], Annotated[int, Depends(phone)]

    @app.get("/api/board")
    def board(_: Phone):
        return a.board()

    @app.post("/api/punches")
    def punches(body: Punches, by: Phone):
        return {"results": a.take(by, body.sent_at, body.punches), "board": a.board()}

    @app.post("/api/sign-in")
    def sign_in(body: SignIn, response: Response):
        response.set_cookie(cookie, a.sign_in(body.name, body.password), httponly=True, samesite="strict", secure=https, path="/", max_age=10 * 3600)
        return {"ok": True}

    @app.post("/api/sign-out")
    def sign_out(request: Request, response: Response):
        a.sign_out(request.cookies.get(cookie))
        response.delete_cookie(cookie, path="/", secure=https)
        return {"ok": True}

    @app.get("/api/me")
    def me(who: Who):
        return {"name": who, "today": a.local(a.now()).date(), "zone": a.zone.key, "check": len(a.to_check())}

    @app.get("/api/day")
    def day(_: Who, day: date):
        return a.day(day)

    @app.get("/api/week")
    def week(_: Who, day: date):
        return a.week(day)

    @app.get("/api/week.csv")
    def week_file(_: Who, day: date):
        name = f"hours-{a.week(day)['days'][0]}.csv"
        return Response(a.week_file(day), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/check")
    def check(_: Who):
        return a.to_check()

    @app.get("/api/history")
    def history(_: Who, person: int, day: date):
        return a.history(person, day)

    @app.post("/api/times", status_code=201)
    def add_time(body: NewTime, who: Who):
        a.add_time(who, body.person, body.kind, a.moment(body.day.isoformat(), body.time), body.reason)
        return {"ok": True}

    @app.post("/api/times/{punch}")
    def decide(punch: str, body: Decision, who: Who):
        a.decide(who, punch, body.count, body.reason)
        return {"ok": True}

    @app.get("/api/people")
    def people(_: Who):
        return a.people()

    @app.post("/api/people", status_code=201)
    def add_person(body: NewPerson, _: Who):
        return a.add_person(**body.model_dump())

    @app.patch("/api/people/{person}")
    def edit_person(person: int, body: EditPerson, _: Who):
        values = body.model_dump(exclude_unset=True)
        if not values or None in values.values():
            raise Problem(422, "Nothing to change")
        a.edit_person(person, values)
        return {"ok": True}

    @app.post("/api/people/{person}/pin")
    def reset_pin(person: int, _: Who):
        return a.reset_pin(person)

    @app.get("/api/phones")
    def phones(_: Who):
        return a.phones()

    @app.post("/api/phones", status_code=201)
    def add_phone(body: NewPhone, _: Who):
        return a.add_phone(body.name)

    @app.delete("/api/phones/{phone_id}")
    def remove_phone(phone_id: int, _: Who):
        a.remove_phone(phone_id)
        return {"ok": True}

    @app.get("/")
    def clock_page():
        return FileResponse(WEB / "index.html")

    @app.get("/supervisor")
    def supervisor_page():
        return FileResponse(WEB / "supervisor.html")

    app.mount("/", StaticFiles(directory=WEB), name="web")
    return app


def from_environment() -> FastAPI:
    return create_app(os.environ.get("ATTENDANCE_DB", "attendance.db"), os.environ.get("ATTENDANCE_ZONE", "Africa/Lusaka"), https=os.environ.get("ATTENDANCE_HTTPS") == "1")
