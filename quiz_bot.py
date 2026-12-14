#!/usr/bin/env python3
"""
Daily Telugu current-affairs quiz bot.

  python quiz_bot.py generate   -> news (RSS) -> Claude -> quiz.json + PNG slides
  python quiz_bot.py post       -> post the slides to Instagram (carousel) + Facebook Page
  python quiz_bot.py all        -> both (only if images are already publicly reachable)

Environment variables
  ANTHROPIC_API_KEY   (generate)
  IG_USER_ID          Instagram professional account id          (post)
  FB_PAGE_ID          Facebook Page id                            (post)
  FB_PAGE_TOKEN       Page access token                           (post)
  GITHUB_REPOSITORY   "owner/repo" (set automatically in Actions) (post)
  GITHUB_REF_NAME     branch name  (set automatically in Actions)(post)
Optional
  NUM_QUESTIONS (default 5, max 8), CLAUDE_MODEL, FORCE=1 (regenerate today's quiz)
"""
import datetime as dt
import glob
import json
import os
import re
import sys
import time

import feedparser
import requests
from anthropic import Anthropic
from PIL import Image, ImageDraw, ImageFont, features

# ----------------------------------------------------------------- config
NUM_QUESTIONS = max(3, min(8, int(os.getenv("NUM_QUESTIONS", "5"))))  # carousel max 10 slides
MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
GRAPH = "https://graph.facebook.com/v21.0"

# Only headlines + short summaries from the public RSS feeds are used.
FEEDS = {
    "National": "https://www.thehindu.com/news/national/feeder/default.rss",
    "International": "https://www.thehindu.com/news/international/feeder/default.rss",
    "Business": "https://www.thehindu.com/business/feeder/default.rss",
    "Sport": "https://www.thehindu.com/sport/feeder/default.rss",
    "Science & Tech": "https://www.thehindu.com/sci-tech/feeder/default.rss",
    "Andhra Pradesh": "https://www.thehindu.com/news/national/andhra-pradesh/feeder/default.rss",
    "Telangana": "https://www.thehindu.com/news/national/telangana/feeder/default.rss",
}
ITEMS_PER_FEED = 8

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST)
TODAY = NOW.date().isoformat()
OUT_DIR = os.path.join("public_images", TODAY)
QUIZ_JSON = os.path.join(OUT_DIR, "quiz.json")

W = H = 1080
BG = (18, 32, 64)
CARD = (34, 54, 100)
ACCENT = (255, 193, 7)
WHITE = (255, 255, 255)
GREEN = (46, 160, 90)

SYSTEM_PROMPT = """You create daily current-affairs quizzes in Telugu for Indian competitive-exam aspirants
(APPSC, TSPSC, UPSC, Groups, SSC, Banking) and general readers.
Rules:
- Use ONLY facts clearly stated in the news items provided. Never invent facts, numbers, names or dates.
- Write every question in your OWN words. Do not copy sentences from the news items.
- Each question has exactly 4 options and exactly one correct answer; distractors must be plausible.
- Mix topics (national, international, economy, sports, science, AP/Telangana) when the items allow.
- Avoid ambiguous or opinion-based questions and anything that could be outdated by tomorrow.
- Questions, options and explanations are in simple Telugu (proper nouns may stay in English).
- Keep each question under 160 characters and each option under 60 characters.
- Output ONLY valid JSON, no markdown fences, no commentary."""

USER_PROMPT = """Today's date: {date}

News items (headline - summary):
{items}

Create {n} quiz questions. Return JSON exactly in this shape:
{{
  "questions": [
    {{"q": "...", "options": ["...", "...", "...", "..."], "answer_index": 0, "explanation": "one short Telugu sentence"}}
  ],
  "caption": "Engaging Telugu Instagram/Facebook caption, 2-3 lines, ends with a call to comment the score",
  "hashtags": ["#CurrentAffairs", "#TeluguQuiz"]
}}
Use 8-12 relevant hashtags (mix of English and Telugu-audience tags)."""


# ----------------------------------------------------------------- news + Claude
def fetch_news():
    feedparser.USER_AGENT = "Mozilla/5.0 (compatible; DailyQuizBot/1.0)"
    lines = []
    for section, url in FEEDS.items():
        try:
            feed = feedparser.parse(url)
        except Exception as exc:  # network hiccup: skip this feed
            print(f"[warn] feed {section} failed: {exc}")
            continue
        for entry in feed.entries[:ITEMS_PER_FEED]:
            title = re.sub(r"\s+", " ", entry.get("title", "")).strip()
            summary = re.sub(r"<[^>]+>", " ", entry.get("summary", ""))
            summary = re.sub(r"\s+", " ", summary).strip()[:300]
            if title:
                lines.append(f"[{section}] {title} - {summary}")
    if len(lines) < 5:
        raise RuntimeError("Could not fetch enough news items from the RSS feeds.")
    return lines


def generate_quiz(news_lines):
    client = Anthropic()  # reads ANTHROPIC_API_KEY
    msg = client.messages.create(
        model=MODEL,
        max_tokens=4000,
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": USER_PROMPT.format(
                date=NOW.strftime("%d %B %Y"), items="\n".join(news_lines), n=NUM_QUESTIONS),
        }],
    )
    text = "".join(b.text for b in msg.content if b.type == "text")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("Claude did not return JSON:\n" + text[:500])
    data = json.loads(text[start:end + 1])

    good = []
    for q in data.get("questions", []):
        opts = q.get("options", [])
        idx = q.get("answer_index")
        if len(opts) == 4 and isinstance(idx, int) and 0 <= idx < 4 and q.get("q"):
            good.append(q)
    if len(good) < 3:
        raise ValueError("Too few valid questions returned.")
    data["questions"] = good[:NUM_QUESTIONS]
    return data


# ----------------------------------------------------------------- slides
def find_font(patterns):
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[0]
    return None


TELUGU_FONT = os.getenv("TELUGU_FONT") or find_font([
    "/usr/share/fonts/truetype/noto/NotoSansTelugu-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansTelugu*.ttf",
    "/usr/share/fonts/**/NotoSansTelugu*.ttf",
    "fonts/*Telugu*.ttf",
])
LATIN_FONT = find_font([
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/**/DejaVuSans-Bold.ttf",
])


def load_font(path, size, bold=False):
    if path is None:
        return ImageFont.load_default()
    layout = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
    f = ImageFont.truetype(path, size, layout_engine=layout)
    if bold:
        try:  # works when the file is a variable font
            f.set_variation_by_name("Bold")
        except Exception:
            pass
    return f


def te(size, bold=False):
    return load_font(TELUGU_FONT, size, bold)


def la(size):
    return load_font(LATIN_FONT, size)


def wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def new_slide():
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 14], fill=ACCENT)
    return img, d


def centered(d, text, font, y, fill=WHITE):
    w = d.textlength(text, font=font)
    d.text(((W - w) / 2, y), text, font=font, fill=fill)


def slide_cover(n):
    img, d = new_slide()
    centered(d, "డైలీ కరెంట్ అఫైర్స్", te(92, True), 330, ACCENT)
    centered(d, "క్విజ్", te(120, True), 450, WHITE)
    centered(d, NOW.strftime("%d-%m-%Y"), la(56), 650, WHITE)
    centered(d, f"{n} Questions", la(44), 740, (200, 210, 235))
    return img


def slide_question(i, total, q):
    d_probe = ImageDraw.Draw(Image.new("RGB", (W, H)))
    margin, gap = 70, 22
    for q_size, o_size in [(54, 44), (48, 40), (44, 36), (40, 34), (36, 30)]:
        qf, of = te(q_size, True), te(o_size)
        q_lines = wrap(d_probe, q["q"], qf, W - 2 * margin)
        opt_lines = [wrap(d_probe, o, of, W - 2 * margin - 130) for o in q["options"]]
        q_h = len(q_lines) * int(q_size * 1.55)
        o_h = sum(max(1, len(l)) * int(o_size * 1.5) + 36 for l in opt_lines) + gap * 3
        if 150 + q_h + 40 + o_h <= H - 60:
            break

    img, d = new_slide()
    d.text((margin, 60), "ప్రశ్న", font=te(40, True), fill=ACCENT)
    d.text((margin + d.textlength("ప్రశ్న", font=te(40, True)) + 16, 60), f"{i}/{total}", font=la(40), fill=ACCENT)

    y = 150
    for line in q_lines:
        d.text((margin, y), line, font=qf, fill=WHITE)
        y += int(q_size * 1.55)
    y += 40
    for letter, lines in zip("ABCD", opt_lines):
        h = len(lines) * int(o_size * 1.5) + 36
        d.rounded_rectangle([margin, y, W - margin, y + h], radius=22, fill=CARD)
        d.ellipse([margin + 22, y + h / 2 - 32, margin + 86, y + h / 2 + 32], fill=ACCENT)
        lf = la(36)
        lw = d.textlength(letter, font=lf)
        d.text((margin + 54 - lw / 2, y + h / 2 - 22), letter, font=lf, fill=BG)
        ty = y + 18
        for line in lines:
            d.text((margin + 112, ty), line, font=of, fill=WHITE)
            ty += int(o_size * 1.5)
        y += h + gap
    return img


def slide_answers(questions):
    d_probe = ImageDraw.Draw(Image.new("RGB", (W, H)))
    margin = 70
    for size in (44, 40, 36, 32, 28):
        f = te(size)
        rows = []
        for q in questions:
            rows.append(wrap(d_probe, q["options"][q["answer_index"]], f, W - 2 * margin - 170))
        total_h = sum(len(r) * int(size * 1.5) + 34 for r in rows)
        if 200 + total_h <= H - 60:
            break

    img, d = new_slide()
    centered(d, "జవాబులు", te(70, True), 70, ACCENT)
    y = 200
    for n, (q, lines) in enumerate(zip(questions, rows), start=1):
        h = len(lines) * int(size * 1.5) + 22
        d.rounded_rectangle([margin, y, W - margin, y + h], radius=18, fill=CARD)
        d.text((margin + 22, y + h / 2 - 24), f"{n}.", font=la(40), fill=ACCENT)
        d.text((margin + 100, y + h / 2 - 24), "ABCD"[q["answer_index"]], font=la(40), fill=GREEN)
        ty = y + 10
        for line in lines:
            d.text((margin + 170, ty), line, font=f, fill=WHITE)
            ty += int(size * 1.5)
        y += h + 12
    return img


def render_slides(quiz):
    os.makedirs(OUT_DIR, exist_ok=True)
    qs = quiz["questions"]
    slides = [("cover.png", slide_cover(len(qs)))]
    slides += [(f"q{i}.png", slide_question(i, len(qs), q)) for i, q in enumerate(qs, 1)]
    slides.append(("answers.png", slide_answers(qs)))
    names = []
    for name, img in slides:
        img.save(os.path.join(OUT_DIR, name), "PNG")
        names.append(name)
    return names


# ----------------------------------------------------------------- generate
def cmd_generate():
    if TELUGU_FONT is None:
        print("[warn] Telugu font not found. Install fonts-noto-core or set TELUGU_FONT.")
    if not features.check("raqm"):
        print("[warn] Pillow has no RAQM support: Telugu conjuncts may render incorrectly. "
              "Install libraqm0 and libfribidi0.")
    if os.path.exists(QUIZ_JSON) and os.getenv("FORCE") != "1":
        print(f"Quiz for {TODAY} already exists, reusing it (set FORCE=1 to regenerate).")
        return
    manual = os.path.join("quizzes", f"{TODAY}.json")
    if os.path.exists(manual):  # quiz written by hand / in chat: no API key needed
        with open(manual, encoding="utf-8") as fh:
            quiz = json.load(fh)
        quiz["questions"] = quiz["questions"][:NUM_QUESTIONS if NUM_QUESTIONS > 8 else 8]
        print(f"Using manual quiz file {manual}")
    elif os.getenv("ANTHROPIC_API_KEY"):
        news = fetch_news()
        print(f"Fetched {len(news)} news items.")
        quiz = generate_quiz(news)
    else:
        sys.exit(f"No quizzes/{TODAY}.json found and no ANTHROPIC_API_KEY set. "
                 "Add today's quiz file or an API key.")
    quiz["slides"] = render_slides(quiz)
    quiz["date"] = TODAY
    with open(QUIZ_JSON, "w", encoding="utf-8") as fh:
        json.dump(quiz, fh, ensure_ascii=False, indent=2)
    print(f"Generated {len(quiz['questions'])} questions and {len(quiz['slides'])} slides in {OUT_DIR}")


# ----------------------------------------------------------------- posting
def graph_post(path, **params):
    params["access_token"] = os.environ["FB_PAGE_TOKEN"]
    r = requests.post(f"{GRAPH}/{path}", data=params, timeout=60)
    data = r.json()
    if r.status_code >= 400 or "error" in data:
        raise RuntimeError(f"Graph API error on {path}: {data}")
    return data


def graph_get(path, **params):
    params["access_token"] = os.environ["FB_PAGE_TOKEN"]
    r = requests.get(f"{GRAPH}/{path}", params=params, timeout=60)
    return r.json()


def retry(fn, tries=4, wait=20):
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt == tries:
                raise
            print(f"[retry {attempt}/{tries}] {exc}")
            time.sleep(wait)


def wait_ready(container_id, tries=15, wait=6):
    for _ in range(tries):
        status = graph_get(container_id, fields="status_code").get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Container {container_id} status {status}")
        time.sleep(wait)
    raise TimeoutError(f"Container {container_id} not ready in time")


def build_caption(quiz):
    tags = " ".join(quiz.get("hashtags", [])[:15])
    return f"{quiz['caption']}\n\n{tags}".strip()[:2100]


def public_urls(quiz):
    repo = os.environ["GITHUB_REPOSITORY"]
    branch = os.getenv("GITHUB_REF_NAME", "main")
    base = f"https://raw.githubusercontent.com/{repo}/{branch}/public_images/{TODAY}"
    return [f"{base}/{name}" for name in quiz["slides"]]


def post_instagram(urls, caption):
    ig = os.environ["IG_USER_ID"]
    children = []
    for url in urls:
        res = retry(lambda u=url: graph_post(f"{ig}/media", image_url=u, is_carousel_item="true"))
        children.append(res["id"])
    for cid in children:
        wait_ready(cid)
    carousel = graph_post(f"{ig}/media", media_type="CAROUSEL",
                          children=",".join(children), caption=caption)
    wait_ready(carousel["id"])
    published = graph_post(f"{ig}/media_publish", creation_id=carousel["id"])
    print("Instagram published:", published)


def post_facebook(urls, caption):
    page = os.environ["FB_PAGE_ID"]
    ids = []
    for url in urls:
        res = retry(lambda u=url: graph_post(f"{page}/photos", url=u, published="false"))
        ids.append(res["id"])
    params = {"message": caption}
    for i, pid in enumerate(ids):
        params[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
    published = graph_post(f"{page}/feed", **params)
    print("Facebook published:", published)


def cmd_post():
    with open(QUIZ_JSON, encoding="utf-8") as fh:
        quiz = json.load(fh)
    urls, caption = public_urls(quiz), build_caption(quiz)
    errors = []
    for name, fn in (("Instagram", post_instagram), ("Facebook", post_facebook)):
        try:
            fn(urls, caption)
        except Exception as exc:  # one platform failing should not block the other
            print(f"[error] {name}: {exc}")
            errors.append(name)
    if errors:
        sys.exit(f"Failed: {', '.join(errors)}")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "all"
    if action in ("generate", "all"):
        cmd_generate()
    if action in ("post", "all"):
        cmd_post()
