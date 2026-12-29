"""Collect Threads insights (views, likes, replies, reposts, quotes, shares) for posted seoul threads
and write insights/seoul.csv + insights/summary.md. Runs in GitHub Actions (SEOUL_THREADS_TOKEN).
Needs the threads_manage_insights permission on the token. Never writes token values.
Posts younger than 14 days are refreshed every run; older ones only if never collected."""
import csv, glob, json, os, statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
API = "https://graph.threads.net/v1.0"
METRICS = ["views", "likes", "replies", "reposts", "quotes", "shares"]
CSV = ROOT / "insights" / "seoul.csv"
FIELDS = ["date", "weekday", "slot", "theme", "format", "post_id", "first_line", "publish_at"] + METRICS + ["collected_at"]
WD = "월화수목금토일"


def fetch(pid, token):
    r = requests.get(f"{API}/{pid}/insights", params={"metric": ",".join(METRICS), "access_token": token}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code}: {r.text[:300]}")
    out = {}
    for m in r.json().get("data", []):
        v = m.get("values") or [{}]
        out[m["name"]] = (m.get("total_value") or {}).get("value", v[0].get("value", 0))
    return out


def main():
    token = (os.environ.get("SEOUL_THREADS_TOKEN") or "").strip()
    rows = {}
    if CSV.exists():
        for r in csv.DictReader(open(CSV, encoding="utf-8")):
            rows[r["post_id"]] = r
    now = datetime.now(KST)
    errors = []
    for f in sorted(glob.glob(str(ROOT / "posts/*/seoul_*/post.json"))):
        p = json.load(open(f, encoding="utf-8"))
        pid = (p.get("result") or {}).get("threads")
        if p.get("status") != "posted" or not pid or not p.get("threads"):
            continue
        if p["date"] < "2026-11-03":  # 도아도령으로 바뀌기 전 글(지워졌거나 접근 불가)은 건너뜀
            continue
        pub = datetime.fromisoformat(p.get("publish_at") or p["date"] + "T00:00:00+09:00")
        old = now - pub > timedelta(days=14)
        if old and pid in rows:
            continue
        s = p.get("series") or {}
        d = datetime.fromisoformat(p["date"])
        row = {"date": p["date"], "weekday": WD[d.weekday()], "slot": p.get("slot", ""),
               "theme": s.get("theme", p.get("slot", "")), "format": s.get("format", "daily_rank"),
               "post_id": pid, "first_line": p["threads"]["text"].split("\n")[0][:60],
               "publish_at": p.get("publish_at", "")}
        if not token:
            errors.append("SEOUL_THREADS_TOKEN 없음"); break
        try:
            row.update(fetch(pid, token)); row["collected_at"] = now.strftime("%Y-%m-%d %H:%M")
            rows[pid] = row
        except Exception as e:
            errors.append(f"{p['date']} {p.get('slot')}: {e}")
            if '"code":190' in str(e) or '"code":10,' in str(e) or "OAuthException" in str(e):
                break  # 토큰 만료·권한 없음: 나머지도 실패하므로 중단
    CSV.parent.mkdir(exist_ok=True)
    data = sorted(rows.values(), key=lambda r: (r["date"], r["slot"]))
    with open(CSV, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore"); w.writeheader(); w.writerows(data)
    write_summary(data, errors, now)
    print(f"rows={len(data)} errors={len(errors)}"); [print(" -", e) for e in errors[:5]]


def avg(rs, k="views"):
    v = [int(r.get(k) or 0) for r in rs]
    return round(statistics.mean(v)) if v else 0


def write_summary(data, errors, now):
    L = [f"# 도아도령 스레드 조회수 요약", f"갱신: {now:%Y-%m-%d %H:%M} KST · 글 {len(data)}개 · 게시 14일 이내 글은 매일 다시 집계", ""]
    if errors:
        L += ["## ⚠️ 수집 오류", *[f"- {e}" for e in errors[:5]], ""]
    if not data:
        (ROOT / "insights/summary.md").write_text("\n".join(L) + "\n아직 데이터 없음\n", encoding="utf-8"); return
    weeks = defaultdict(list)
    for r in data:
        d = datetime.fromisoformat(r["date"]); weeks[(d - timedelta(days=d.weekday())).strftime("%m-%d")].append(r)
    L += ["## 주별 평균 (주 시작일)", "| 주 | 글 수 | 평균 조회 | 평균 좋아요 | 평균 댓글 |", "|---|---|---|---|---|"]
    L += [f"| {k} | {len(v)} | {avg(v)} | {avg(v,'likes')} | {avg(v,'replies')} |" for k, v in sorted(weeks.items())[-8:]]
    for title, key in (("슬롯별", "slot"), ("주제별", "theme"), ("형식별", "format"), ("요일별", "weekday")):
        g = defaultdict(list); [g[r[key]].append(r) for r in data[-60:]]
        L += ["", f"## {title} 평균 (최근 60개)", "| 구분 | 글 수 | 평균 조회 | 평균 댓글 |", "|---|---|---|---|"]
        L += [f"| {k} | {len(v)} | {avg(v)} | {avg(v,'replies')} |" for k, v in sorted(g.items(), key=lambda x: -avg(x[1]))]
    recent = data[-60:]
    top = sorted(recent, key=lambda r: -int(r.get("views") or 0))
    L += ["", "## 조회 상위 5 (최근 60개)", *[f"- {r['views']}회 · {r['date']} {r['slot']} · {r['first_line']}" for r in top[:5]]]
    L += ["", "## 조회 하위 5 (최근 60개)", *[f"- {r['views']}회 · {r['date']} {r['slot']} · {r['first_line']}" for r in top[-5:]]]
    (ROOT / "insights/summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
