"""Static HTML for the daily paper newspaper."""

from __future__ import annotations

import datetime as dt
import html
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
WEEKDAYS = "월화수목금토일"


def e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def safe_url(url: str) -> str:
    url = str(url or "")
    return e(url) if url.startswith(("https://", "http://")) else "#"


def authors_html(authors: list[dict], limit: int = 8) -> str:
    parts = []
    for a in authors[:limit]:
        name = e(a["name"])
        parts.append(f"<b>{name}</b>" if a.get("tracked") else name)
    more = len(authors) - limit
    if more > 0:
        parts.append(f"외 {more}명")
    return ", ".join(parts)


def article(item: dict, lead: bool = False) -> str:
    cls = "article lead" if lead else "article"
    chips = "".join(f'<span class="chip">{e(h)}</span>' for h in item.get("hits", [])[:6])
    meta = " · ".join(x for x in [e(item.get("journal")), e(item.get("date"))] if x)
    via = f'<div class="via">{e(item["via"])}</div>' if item.get("via") else ""
    abstract = ""
    if item.get("abstract"):
        text = item["abstract"]
        if lead:
            abstract = f'<p class="abstract">{e(text[:900])}{"…" if len(text) > 900 else ""}</p>'
        else:
            abstract = f'<details><summary>초록</summary><p class="abstract">{e(text)}</p></details>'
    return f"""
<article class="{cls}">
  <h3><a href="{safe_url(item.get('link'))}" target="_blank" rel="noopener">{e(item['title'])}</a></h3>
  <div class="meta">{meta}</div>
  <div class="authors">{authors_html(item.get('authors', []))}</div>
  {via}
  <div class="chips">{chips}</div>
  {abstract}
</article>"""


SECTION_LABEL = {"headline": "헤드라인", "tracked": "관심 저자", "hop": "한두 다리", "radar": "주제 레이더"}


def recent_card(item: dict) -> str:
    meta = " · ".join(x for x in [e(item.get("journal")), e(item.get("date"))] if x)
    label = SECTION_LABEL.get(item.get("section"), "")
    tag = f'<span class="tag">{e(label)}</span>' if label else ""
    text = item.get("abstract") or ""
    if text:
        teaser = text if len(text) <= 360 else text[:360].rsplit(" ", 1)[0] + "…"
        abstract = f'<p class="teaser">{e(teaser)}</p>'
        if len(text) > 360:
            abstract += f'<details><summary>초록 전체</summary><p class="abstract">{e(text)}</p></details>'
    else:
        chips = "".join(f'<span class="chip">{e(h)}</span>' for h in item.get("hits", [])[:6])
        abstract = (f'<p class="teaser none">OpenAlex에 초록이 없는 논문입니다. 제목을 눌러 원문에서 확인하세요.</p>'
                    f'<div class="chips">{chips}</div>')
    via = f'<div class="via">{e(item["via"])}</div>' if item.get("via") else ""
    return f"""
<article class="rcard">
  <div class="rtop"><span class="d">{e(item["first_seen"][5:].replace("-", "/"))} 게재</span>{tag}</div>
  <h3><a href="{safe_url(item.get('link'))}" target="_blank" rel="noopener">{e(item['title'])}</a></h3>
  <div class="meta">{meta}</div>
  <div class="authors">{authors_html(item.get('authors', []), limit=5)}</div>
  {via}
  {abstract}
</article>"""


def archive_links(limit: int = 14) -> str:
    folder = DOCS / "archive"
    if not folder.exists():
        return ""
    names = sorted((p.stem for p in folder.glob("*.html")), reverse=True)[:limit]
    return " · ".join(f'<a href="archive/{e(n)}.html">{e(n[5:])}</a>' for n in names)


def render_page(today: dt.date, sections, todays: list[dict], recent: list[dict],
                classic: dict | None, authors: list[dict]) -> str:
    date_str = f"{today.year}년 {today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    by_sec = {key: [] for key, *_ in sections}
    for it in todays:
        by_sec.setdefault(it["section"], []).append(it)
    for lst in by_sec.values():
        lst.sort(key=lambda x: x.get("date", ""), reverse=True)
        lst.sort(key=lambda x: -x.get("score", 0))

    lead_item = None
    for keys in (("headline", "tracked"), ("hop", "radar")):
        pool = [it for k in keys for it in by_sec.get(k, [])]
        if pool:
            lead_item = max(pool, key=lambda x: x.get("score", 0))
            by_sec[lead_item["section"]].remove(lead_item)
            break

    body = []
    if lead_item:
        body.append(f'<section class="front">{article(lead_item, lead=True)}</section>')
    else:
        body.append('<section class="front empty"><p>오늘은 새로 잡힌 논문이 없습니다. '
                    '아래 최근 30일 목록과 오늘의 고전을 확인하세요.</p></section>')

    cols = []
    radar = ""
    for key, title, desc in sections:
        lst = by_sec.get(key, [])
        if not lst:
            continue
        head = f'<h2>{e(title)} <small>{len(lst)}</small></h2><p class="desc">{e(desc)}</p>'
        arts = "".join(article(it) for it in lst)
        if key == "radar":
            radar = f'<section class="sec wide">{head}<div class="flow">{arts}</div></section>'
        else:
            cols.append(f'<section class="sec">{head}{arts}</section>')
    if cols:
        body.append('<div class="columns">' + "".join(cols) + "</div>")
    if radar:
        body.append(radar)

    if classic:
        body.append(f"""
<section class="classic">
  <h2>오늘의 고전 <small>인용 {e(classic.get('cited_by', 0))}회 · {e(classic.get('seed'))}</small></h2>
  {article(classic, lead=True)}
</section>""")

    if recent:
        recent.sort(key=lambda x: (x["first_seen"], x.get("score", 0)), reverse=True)
        cards = "".join(recent_card(it) for it in recent)
        body.append(f'<section class="recent"><h2>최근 30일 <small>{len(recent)}</small></h2>'
                    f'<p class="desc">지난 30일 동안 실린 논문. 초록 앞부분을 보여주고, 눌러서 전체를 펼칠 수 있습니다.</p>'
                    f'<div class="rgrid">{cards}</div></section>')

    tracked = ", ".join(e(a["name"]) for a in authors)
    total = len(todays)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>데일리 논문 뉴스페이퍼 · {e(today.isoformat())}</title>
<style>
:root {{ --ink:#1a1a1a; --muted:#666; --rule:#1a1a1a; --paper:#fbf9f4; --accent:#8a1c1c; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink);
  font-family:"Noto Serif KR","Nanum Myeongjo",Georgia,"Times New Roman",serif; line-height:1.55; }}
.wrap {{ max-width:1180px; margin:0 auto; padding:24px 20px 60px; }}
header {{ text-align:center; border-bottom:4px double var(--rule); padding-bottom:10px; }}
header h1 {{ font-size:clamp(30px,6vw,58px); margin:4px 0; letter-spacing:-1px; font-weight:900; }}
.dateline {{ display:flex; justify-content:space-between; border-top:1px solid var(--rule);
  border-bottom:1px solid var(--rule); padding:4px 2px; font-size:14px; margin-top:8px; }}
a {{ color:inherit; text-decoration:none; }}
a:hover {{ text-decoration:underline; }}
h2 {{ font-size:15px; text-transform:uppercase; letter-spacing:2px; border-bottom:2px solid var(--rule);
  padding-bottom:4px; margin:28px 0 6px; font-family:system-ui,sans-serif; }}
h2 small {{ color:var(--accent); font-weight:600; letter-spacing:0; margin-left:6px; }}
.desc {{ color:var(--muted); font-size:13px; margin:0 0 8px; font-family:system-ui,sans-serif; }}
.front {{ border-bottom:1px solid var(--rule); padding:18px 0 14px; }}
.front.empty p {{ text-align:center; color:var(--muted); font-size:18px; }}
.article {{ padding:10px 0 12px; border-bottom:1px solid #d8d3c7; break-inside:avoid; }}
.article h3 {{ font-size:18px; margin:0 0 4px; line-height:1.3; }}
.article.lead h3 {{ font-size:clamp(24px,3.4vw,36px); line-height:1.2; }}
.meta {{ font-size:13px; color:var(--accent); font-family:system-ui,sans-serif; font-style:italic; }}
.authors {{ font-size:13px; color:#333; margin-top:2px; }}
.via {{ font-size:12px; color:var(--muted); font-family:system-ui,sans-serif; }}
.chips {{ margin-top:4px; }}
.chip {{ display:inline-block; font-size:11px; font-family:system-ui,sans-serif; border:1px solid #bbb;
  border-radius:10px; padding:0 7px; margin:2px 4px 0 0; color:#444; }}
.abstract {{ font-size:14px; color:#2b2b2b; text-align:justify; }}
.lead .abstract {{ font-size:16px; columns:2 320px; column-gap:28px; }}
details summary {{ cursor:pointer; font-size:12px; color:var(--muted); font-family:system-ui,sans-serif; }}
.columns {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:0 28px; }}
.flow {{ columns:3 320px; column-gap:28px; }}
.classic {{ background:#f1ece0; padding:4px 18px 10px; margin-top:28px; border:1px solid #d8d3c7; }}
.rgrid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(340px,1fr)); gap:18px 28px; margin-top:10px; }}
.rcard {{ border-top:1px solid #cfc8b8; padding-top:10px; }}
.rcard h3 {{ font-size:16px; margin:2px 0 4px; line-height:1.3; }}
.rtop {{ display:flex; gap:8px; align-items:center; font-family:system-ui,sans-serif; font-size:12px; }}
.rtop .d {{ color:var(--accent); font-weight:600; }}
.tag {{ border:1px solid #bbb; border-radius:3px; padding:0 5px; color:#555; font-size:11px; }}
.teaser {{ font-size:14px; color:#2b2b2b; margin:6px 0 2px; }}
.teaser.none {{ color:var(--muted); font-style:italic; font-size:13px; }}
footer {{ margin-top:36px; border-top:4px double var(--rule); padding-top:10px; font-size:12px;
  color:var(--muted); font-family:system-ui,sans-serif; }}
</style>
</head>
<body>
<div class="wrap">
<header>
  <div style="font-size:13px;font-family:system-ui,sans-serif;color:var(--muted)">Metal halide · Glass · Display · Scintillator</div>
  <h1>데일리 논문 뉴스페이퍼</h1>
  <div class="dateline"><span>{e(date_str)}</span><span>오늘의 새 논문 {total}편</span></div>
</header>
{"".join(body)}
<footer>
  <p>추적 저자: {tracked}</p>
  <p>지난 호: {archive_links()}</p>
  <p>데이터: OpenAlex · 매일 오전 7시(KST) 자동 발행</p>
</footer>
</div>
</body>
</html>
"""
