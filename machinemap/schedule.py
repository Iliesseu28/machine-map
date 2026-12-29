"""Turns the schedule of a task (cron, launchd, Windows, systemd) into a sentence a person reads: 'every day at 3:05'."""
import re

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def clock(h, m, t):
    return (f"{h} h" + (f" {m:02d}" if m else "")) if t.lang == "fr" else f"{h}:{m:02d}"


def every(seconds, t):
    s = int(seconds)
    if s < 60:
        return t("every {0} s", s)
    if s < 3600:
        return t("every minute") if s == 60 else t("every {0} min", round(s / 60))
    if s < 86400:
        return t("every hour") if s == 3600 else t("every {0} hours", round(s / 3600))
    return t("every day") if s == 86400 else t("every {0} days", round(s / 86400))


def sentence(expr, t, shift=0):
    """expr: five cron fields, '@reboot', '@login', '@every 900' or ''. shift: hours to add (some schedulers count in UTC)."""
    expr = (expr or "").strip()
    if expr in ("@reboot", "@login"):
        return t("when the machine starts") if expr == "@reboot" else t("when you log in")
    if expr.startswith("@every "):
        return every(float(expr[7:]), t)
    short = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *"}
    c = short.get(expr, expr).split()
    if len(c) != 5:
        return ""
    m, h, dom, month, dow = c
    if month != "*":
        return t("some months")
    if h == "*" and dom == dow == "*":
        p = re.fullmatch(r"(?:\*|\d+-59)(?:/(\d+))?", m)
        if p:
            return every(60 * int(p.group(1) or 1), t)
        return t("every hour") if m.isdigit() else t("several times an hour")
    if re.fullmatch(r"\*/\d+", h) and dom == dow == "*":
        return every(3600 * int(h[2:]), t)
    if not m.isdigit() or not re.fullmatch(r"\d+(,\d+)*", h):
        return t("several times a day")
    hours = t(" and ").join(clock((int(x) + shift) % 24, int(m), t) for x in h.split(","))
    if dow != "*":
        jump = (int(h.split(",")[0]) + shift) // 24     # 23:30 UTC may already be the next day here
        if re.fullmatch(r"[0-7](,[0-7])*", dow):
            return t("every {0} at {1}", t(" and ").join(t(DAYS[(int(x) + jump) % 7]) for x in dow.split(",")), hours)
        return t("some days at {0}", hours)
    return t("on day {0} of the month at {1}", dom, hours) if dom != "*" else t("every day at {0}", hours)


def from_calendar(text):
    """systemd OnCalendar -> cron fields when it is simple, else ''."""
    text = text.strip()
    if text in ("minutely", "hourly", "daily", "weekly", "monthly"):
        return {"minutely": "* * * * *", "hourly": "0 * * * *", "daily": "0 0 * * *", "weekly": "0 0 * * 1", "monthly": "0 0 1 * *"}[text]
    m = re.fullmatch(r"(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w* )?(?:\*-\*-(\*|\d+) )?(\*|\d+(?:,\d+)*|\d+/\d+|\*/\d+):(\*|\d+|\d+/\d+|\*/\d+)(?::[\d.]+)?(?: [\w/]+)?", text)
    if not m:
        return ""
    day, dom, h, mi = m.groups()
    h, mi = re.sub(r"^\d+/", "*/", h), re.sub(r"^\d+/", "*/", mi)
    n = lambda x: str(int(x)) if x.isdigit() else x
    dow = str(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].index(day)) if day else "*"
    return f"{n(mi)} {','.join(n(x) for x in h.split(','))} {n(dom or '*')} * {dow}"
