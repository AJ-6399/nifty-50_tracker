"""A stand-in for Angel One that answers in the same format."""
import json
from datetime import date, datetime, timedelta

import httpx

from nifty_app.config import IST


class FakeAngel:
    def __init__(self, cal, skip_hours=(), skip_days=(), limit=500):
        self.cal, self.skip_hours, self.skip_days, self.limit = cal, set(skip_hours), set(skip_days), limit
        self.requests, self.logins, self.queue, self.bump = [], 0, [], 0.0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path.endswith("loginByPassword"):
            self.logins += 1
            if body["password"] != "1234":
                return httpx.Response(200, json={"status": False, "message": "Invalid totp", "errorcode": "AB1050", "data": None})
            return httpx.Response(200, json={"status": True, "data": {"jwtToken": f"jwt{self.logins}"}})
        assert request.headers["authorization"] == f"Bearer jwt{self.logins}"
        if self.queue:
            return self.queue.pop(0)
        if request.url.path.endswith("searchScrip"):
            return httpx.Response(200, json={"status": True, "data": [
                {"tradingsymbol": "NIFTYBEES-BL", "symboltoken": "1"},
                {"tradingsymbol": "NIFTYBEES-EQ", "symboltoken": "10576"}]})
        self.requests.append(body)
        rows = self.rows(body)
        return httpx.Response(200, json={"status": True, "data": rows[-self.limit:] or None})

    def rows(self, body):
        start, end = (datetime.strptime(body[k], "%Y-%m-%d %H:%M").replace(tzinfo=IST) for k in ("fromdate", "todate"))
        volume, out, day = 0 if body["symboltoken"] == "99926000" else 1000, [], start.date()
        while day <= end.date():
            if self.cal.session_kind(day) and day not in self.skip_days:
                base = 20000 + (day - date(2020, 1, 1)).days + self.bump
                times = ["00:00"] if body["interval"] == "ONE_DAY" else [f"{h:02}:15" for h in range(9, 16)]
                for t in times:
                    ts = datetime.combine(day, datetime.strptime(t, "%H:%M").time(), IST)
                    if start <= ts <= end and (day, t) not in self.skip_hours:
                        out.append([ts.isoformat(), base, base + 10, base - 10, base + 5, volume])
            day += timedelta(days=1)
        return out
