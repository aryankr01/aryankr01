#!/usr/bin/env python3
"""Generate light and dark SVG stat cards for the profile README (stdlib only).

Usage
  python scripts/generate_stats.py            # live data (needs GITHUB_TOKEN for GitHub cards)
  python scripts/generate_stats.py --offline  # empty placeholder cards
  python scripts/generate_stats.py --demo --out /tmp/demo   # sample data, for previewing

If a data source fails, its cards are left untouched so the workflow never breaks the README.
"""
import argparse
import html
import json
import os
import random
import re
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

GH_USER = os.environ.get("GH_USER", "aryankr01")
LC_USER = os.environ.get("LC_USER", "4ryanks")


def esc(s):
    return html.escape(str(s), quote=True)


def fmt(n):
    n = int(n)
    return f"{n/1000:.1f}k" if n >= 10000 else f"{n:,}"


def short(d):
    dt = datetime.fromisoformat(d)
    return f"{dt.strftime('%b')} {dt.day}"


def gh_graphql(token):
    q = """query($login:String!){user(login:$login){
      followers{totalCount}
      pullRequests{totalCount} issues{totalCount}
      repositories(ownerAffiliations:OWNER,isFork:false,first:100,privacy:PUBLIC){
        totalCount
        nodes{stargazerCount forkCount languages(first:8,orderBy:{field:SIZE,direction:DESC}){edges{size node{name color}}}}}
      contributionsCollection{totalCommitContributions
        contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}}}"""
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": q, "variables": {"login": GH_USER}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "profile-readme"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if data.get("errors"):
        raise RuntimeError(data["errors"])
    return data["data"]["user"]


def fetch_github(token):
    u = gh_graphql(token)
    repos = u["repositories"]["nodes"]
    langs = {}
    for r in repos:
        for e in r["languages"]["edges"]:
            n = e["node"]
            cur = langs.setdefault(n["name"], [0, n["color"] or "#8b949e"])
            cur[0] += e["size"]
    cal = u["contributionsCollection"]["contributionCalendar"]
    days = [(d["date"], d["contributionCount"]) for w in cal["weeks"] for d in w["contributionDays"]]
    return {
        "stars": sum(r["stargazerCount"] for r in repos),
        "forks": sum(r["forkCount"] for r in repos),
        "repos": u["repositories"]["totalCount"],
        "followers": u["followers"]["totalCount"],
        "prs": u["pullRequests"]["totalCount"],
        "issues": u["issues"]["totalCount"],
        "commits": u["contributionsCollection"]["totalCommitContributions"],
        "total": cal["totalContributions"],
        "days": days,
        "langs": sorted(([k, v[0], v[1]] for k, v in langs.items()), key=lambda x: -x[1]),
    }


def fetch_leetcode(user):
    q = """query u($u:String!){allQuestionsCount{difficulty count}
      matchedUser(username:$u){profile{ranking} submitStatsGlobal{acSubmissionNum{difficulty count}}}}"""
    req = urllib.request.Request(
        "https://leetcode.com/graphql",
        data=json.dumps({"query": q, "variables": {"u": user}}).encode(),
        headers={"Content-Type": "application/json", "Referer": "https://leetcode.com", "User-Agent": "Mozilla/5.0 (profile-readme)"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)["data"]
    mu = data["matchedUser"]
    if not mu:
        raise RuntimeError("LeetCode user not found")
    solved = {x["difficulty"]: x["count"] for x in mu["submitStatsGlobal"]["acSubmissionNum"]}
    total = {x["difficulty"]: x["count"] for x in data["allQuestionsCount"]}
    return {"solved": solved, "total": total, "rank": mu["profile"]["ranking"]}


def empty_days():
    today = date.today()
    return [((today - timedelta(days=364 - i)).isoformat(), 0) for i in range(365)]


def empty_gh():
    return {"stars": 0, "forks": 0, "repos": 0, "followers": 0, "prs": 0, "issues": 0, "commits": 0,
            "total": 0, "days": empty_days(), "langs": []}


def empty_lc():
    return {"solved": {"All": 0, "Easy": 0, "Medium": 0, "Hard": 0},
            "total": {"All": 0, "Easy": 0, "Medium": 0, "Hard": 0}, "rank": 0}


def demo_gh():
    random.seed(7)
    days = [(d, max(0, int(random.gauss(2.2, 2.8))) if random.random() > .35 else 0) for d, _ in empty_days()]
    return {"stars": 42, "forks": 9, "repos": 18, "followers": 31, "prs": 27, "issues": 6, "commits": 612,
            "total": sum(c for _, c in days), "days": days,
            "langs": [["C++", 52000, "#f34b7d"], ["Python", 31000, "#3572A5"], ["Java", 18000, "#b07219"],
                      ["C", 9000, "#555555"], ["Jupyter Notebook", 6000, "#DA5B0B"], ["Kotlin", 3000, "#A97BFF"]]}


def demo_lc():
    return {"solved": {"All": 214, "Easy": 110, "Medium": 88, "Hard": 16},
            "total": {"All": 3500, "Easy": 880, "Medium": 1840, "Hard": 780}, "rank": 184532}


# ───────────────────────── streaks ─────────────────────────
def streaks(days):
    best, run, rs = (0, None, None), 0, None
    for d, c in days:
        if c > 0:
            if run == 0:
                rs = d
            run += 1
            if run > best[0]:
                best = (run, rs, d)
        else:
            run = 0
    i = len(days) - 1
    if i >= 0 and days[i][1] == 0:
        i -= 1  # today may not have contributions yet
    end = days[i][0] if i >= 0 else None
    cur, start = 0, None
    while i >= 0 and days[i][1] > 0:
        cur, start, i = cur + 1, days[i][0], i - 1
    return cur, (start, end), best


# ───────────────────────── cards ─────────────────────────
# One palette for the two widths used by the README.
INK = "#F6F1E6"
PAPER = "#191A1E"
MUTED = "#BDBDB8"
LINE = "#434448"
BLUE, RED, GOLD = "#557AFF", "#FF5B39", "#FFC539"
PALETTE = [BLUE, RED, GOLD, "#64BA9E", "#AE86DE", "#EF8CB0"]


def text(x, y, value, size=16, color=INK, anchor="start", weight=500):
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}" fill="{color}">{esc(value)}</text>')


MOTION = """<style>
@media (prefers-reduced-motion: no-preference) {
  .rise, .grow {transform-box:fill-box;animation:.85s cubic-bezier(.2,.8,.2,1) both}
  .rise {transform-origin:bottom;animation-name:rise}
  .grow {transform-origin:left;animation-name:grow}
}
@keyframes rise {from {transform:scaleY(0)} to {transform:scaleY(1)}}
@keyframes grow {from {transform:scaleX(0)} to {transform:scaleX(1)}}
</style>"""


def chart_bar(x, y, w, h, color, motion, delay):
    return (f'<g class="{motion}" style="animation-delay:{delay}ms">'
            + rect(x, y, w, h, color) + '</g>')


def rect(x, y, w, h, color):
    return f'<rect x="{x:.2f}" y="{y}" width="{w:.2f}" height="{h}" fill="{color}"/>'


def panel(w, h, title, accent, items):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}" role="img"><title>{esc(title)}</title>\n'
            + MOTION + rect(0, 0, w, h, PAPER)
            + '<g font-family="DejaVu Sans, Arial, sans-serif">\n'
            + rect(22, 21, 14, 14, accent)
            + text(48, 35, title, 19, weight=700)
            + rect(22, 53, w-44, 1, LINE)
            + '\n'.join(items) + '</g></svg>\n')


def stats_card(g):
    body = []
    for i, (key, label) in enumerate([
        ("repos", "Public repos"), ("commits", "Commits · 1y"),
        ("stars", "Stars"), ("followers", "Followers"),
        ("prs", "Pull requests"), ("issues", "Issues")
    ]):
        x, y = 22 + (i % 2)*221, 90 + (i//2)*65
        body.extend([text(x, y, fmt(g[key]), 29, weight=700),
                     text(x, y+20, label, 15, MUTED)])
    return panel(452, 264, "GitHub", RED, body)


def lang_card(g):
    langs = g["langs"][:6]
    total = sum(n for _, n, _ in langs) or 1
    body, left = [], 22
    if not langs:
        body.append(text(22, 113, "No language data yet", 16, MUTED))
    for i, (name, count, _) in enumerate(langs):
        color = PALETTE[i]
        width = 408 * count / total
        x, y = 22 + (i % 2)*215, 146 + (i//2)*43
        size = min(15, 207 / max(len(name), 1))
        body.extend([chart_bar(left, 77, width, 26, color, "grow", i*90), rect(x, y-11, 11, 11, color),
                     text(x+18, y, name, size),
                     text(x+193, y, f"{100*count/total:.1f}%", 14, MUTED, "end")])
        left += width
    return panel(452, 264, "Top languages", BLUE, body)


def streak_card(g):
    cur, (cs, ce), (best, bs, be) = streaks(g["days"])

    def span(a, b):
        if not a:
            return "—"
        return short(a) if a == b else f"{short(a)} – {short(b)}"

    body = []
    for i, (number, label, dates) in enumerate([
        (g["total"], "Contributions", "Past 12 months"),
        (cur, "Current streak", span(cs, ce)),
        (best, "Longest streak", span(bs, be))
    ]):
        x = 24 + i*304
        if i:
            body.append(rect(x-20, 76, 1, 103, LINE))
        unit = "" if i == 0 else (" day" if number == 1 else " days")
        body.extend([text(x, 94, label, 19), text(x, 141, fmt(number)+unit, 37, weight=700),
                     text(x, 174, dates, 17, MUTED)])
    return panel(920, 202, "GitHub achievements", GOLD, body)


def graph_card(g):
    days = g["days"]
    weeks = [days[i:i+7] for i in range(0, len(days), 7)]
    counts = [sum(n for _, n in week) for week in weeks]
    peak = max(counts, default=0)
    step = 876 / max(len(weeks), 1)
    body = [text(898, 35, f"Peak week · {fmt(peak)}", 17, MUTED, "end")]
    previous = None
    for i, week in enumerate(weeks):
        month = datetime.fromisoformat(week[0][0]).strftime("%b")
        x = 22 + step*i
        height = max(3, round(98*counts[i]/max(peak, 1)))
        color = LINE if not counts[i] else RED if counts[i] == peak else BLUE
        body.append(chart_bar(x, 172-height, step-4, height, color, "rise", i*15))
        if month != previous and i > 1 and x < 875:
            body.append(text(round(x), 199, month, 15, MUTED))
        previous = month
    return panel(920, 222, "Weekly contributions · past year", BLUE, body)


def leetcode_card(lc):
    solved = lc["solved"]
    body = [text(22, 124, fmt(solved["All"]), 57, weight=700),
            text(22, 158, "Problems solved", 19),
            text(898, 35, f'Global rank #{lc["rank"]:,}', 17, MUTED, "end")]
    for i, label in enumerate(["Easy", "Medium", "Hard"]):
        y = 91 + i*38
        width = 360 * solved[label]/max(solved["All"], 1)
        body.extend([text(280, y, label, 17), rect(370, y-13, 360, 13, LINE),
                     chart_bar(370, y-13, width, 13, [BLUE, GOLD, RED][i], "grow", i*110),
                     text(898, y, f'{solved[label]:,} / {lc["total"][label]:,}', 17, INK, "end")])
    body.append(text(280, 203, "Bar length shows the share of solved problems.", 15, MUTED))
    return panel(920, 226, f"LeetCode  /  @{LC_USER}", RED, body)


def light_variant(svg):
    colors = {INK: PAPER, PAPER: INK, LINE: "#D9D4C9", MUTED: "#54524E",
              RED: "#F04A2E", BLUE: "#244ADB", GOLD: "#FFBE23"}
    return re.sub(r'#[0-9A-F]{6}', lambda m: colors.get(m[0], m[0]), svg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "assets"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    gh = lc = None
    if a.demo:
        gh, lc = demo_gh(), demo_lc()
    elif a.offline:
        gh, lc = empty_gh(), empty_lc()
    else:
        try:
            gh = fetch_github(os.environ["GITHUB_TOKEN"])
        except Exception as e:  # keep old cards on failure
            print("GitHub fetch failed:", e)
        try:
            lc = fetch_leetcode(LC_USER)
        except Exception as e:
            print("LeetCode fetch failed:", e)
    if gh:
        for name, fn in [("github-stats", stats_card), ("streak", streak_card),
                         ("languages", lang_card), ("contributions", graph_card)]:
            svg = fn(gh)
            (out / f"{name}-dark.svg").write_text(svg, encoding="utf-8")
            (out / f"{name}-light.svg").write_text(light_variant(svg), encoding="utf-8")
    if lc:
        svg = leetcode_card(lc)
        (out / "leetcode-dark.svg").write_text(svg, encoding="utf-8")
        (out / "leetcode-light.svg").write_text(light_variant(svg), encoding="utf-8")
    print("wrote cards to", out)


if __name__ == "__main__":
    main()
