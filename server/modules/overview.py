from core import Module, route
import calendar, datetime, json, os, re, stat, traceback


class Overview(Module):
    title, order, access = "Home", 10, "user"

    @route("GET", "/system/history", access="user")
    def history(self, req):
        """Up to an hour of [time, cpu %, memory %, bytes in/s, bytes out/s]."""
        return {"samples": self.box.history()}

    @route("GET", "/overview/start")
    def first_steps(self, req):
        """Which of the first steps are done."""
        extras, apps = self.cloud.module("extras"), self.cloud.module("apps"); full = lambda p: p.is_dir() and any(not x.name.startswith((".", "USB-")) for x in p.iterdir())
        return {"account": bool(self.accounts.users), "files": full(self.data / "files") or bool(req.user.name and full(self.data / "homes" / req.user.name)), "drive": bool(extras and extras.part("netdrive").get("on")), "app": bool(apps and apps.names()), "people": len(self.accounts.users) > 1}
    @route("GET", "/overview/today", access="user")
    def today(self, req):
        """?day=2026-12-31, the day where you are. What the apps have for today and tomorrow. Sleeping apps are not woken."""
        try: day = datetime.date.fromisoformat(req.get("day"))
        except ValueError: day = datetime.date.today()
        apps, out = self.cloud.module("apps"), []
        for a in apps.launcher(req)["apps"] if apps else ():  # only the apps this person may open
            for x in self.lines(apps.root / a["name"] / "data/glance.json"):
                if (who := x.get("for")) is not None and who != req.user.name: continue  # a line for one person only
                if when := self.when(x, day): out.append({"app": a["name"], "text": x["text"][:200], "when": when, "day": x.get("day", ""), "time": x["time"] if re.fullmatch(r"\d\d:\d\d", str(x.get("time", ""))) else "", "bad": x.get("bad") is True})
        order = ("now", "late", "today", "tomorrow"); out.sort(key=lambda x: (not x["bad"], order.index(x["when"]), x["time"])); return {"items": out[:40], "more": max(0, len(out) - 40)}
    @staticmethod
    def lines(p):
        """An app wrote this, so it could be anything. Links and pipes are not followed."""
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with open(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(fd).st_mode): return []
                d = json.loads(f.read(300_000))
        except (OSError, ValueError, RecursionError): return []
        items = d.get("items") if isinstance(d, dict) else None; return [x for x in items[:500] if isinstance(x, dict) and isinstance(x.get("text"), str) and x["text"].strip()] if isinstance(items, list) else []
    @staticmethod
    def when(x, day):
        if not x.get("day"): return "now"
        try: d = datetime.date.fromisoformat(x["day"])
        except (TypeError, ValueError): return None
        for name, t in (("today", day), ("tomorrow", day + datetime.timedelta(1))):
            same = t.day == min(d.day, calendar.monthrange(t.year, t.month)[1])  # the 31st is the 30th in a short month, as in the calendar itself
            if d == t or d < t and {"week": d.weekday() == t.weekday(), "month": same, "year": same and d.month == t.month}.get(str(x.get("repeat"))): return name
        return "late" if x.get("late") is True and d < day else None

    @route("GET", "/overview/alerts", access="user")
    def all_alerts(self, req):
        out = []
        for m in self.cloud.modules:
            if not (req.user.admin or m.access == "user"): continue
            try: out += m.alerts(req.user)
            except Exception: traceback.print_exc()
        return {"alerts": sorted(out, key=lambda a: a["level"] != "bad")}
