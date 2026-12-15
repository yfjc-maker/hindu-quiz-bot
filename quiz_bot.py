#!/usr/bin/env python3
"""Daily GK Dose: user-supplied questions in their original language -> Instagram quiz carousels + answer comments.

Commands:
  python quiz_bot.py generate   # reads quizzes/YYYY-MM-DD.json and renders slides
  python quiz_bot.py post       # publishes each carousel and its answer-key comment
  python quiz_bot.py all        # generate then post

Instagram carousel limit: 10 media items. Each batch therefore contains at most
9 question slides plus one CTA slide. Larger quizzes are split into multiple posts.
"""
import datetime as dt
import glob
import json
import os
import sys
import time
import textwrap

import requests
from PIL import Image, ImageDraw, ImageFont, features

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST)
TODAY = os.getenv("QUIZ_DATE", NOW.date().isoformat())
OUT_DIR = os.path.join("public_images", TODAY)
QUIZ_JSON = os.path.join(OUT_DIR, "quiz.json")

GRAPH = "https://graph.facebook.com/v26.0"
W, H = 1080, 1350
NAVY = (8, 35, 82)
NAVY2 = (15, 57, 116)
YELLOW = (255, 205, 35)
WHITE = (255, 255, 255)
INK = (13, 32, 65)
PAPER = (255, 251, 239)
PALE_BLUE = (225, 240, 255)
BORDER = (198, 211, 228)

TELUGU_FONT = os.getenv("TELUGU_FONT") or next(iter(
    [p for pat in [
        "/usr/share/fonts/truetype/noto/NotoSansTelugu-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansTelugu*.ttf",
        "/usr/share/fonts/**/NotoSansTelugu*.ttf",
        "fonts/*Telugu*.ttf",
    ] for p in sorted(glob.glob(pat))]), None)
LATIN_FONT = next(iter(
    [p for pat in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/**/DejaVuSans-Bold.ttf",
    ] for p in sorted(glob.glob(pat))]), None)


def font(path, size):
    if not path:
        return ImageFont.load_default()
    layout = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
    return ImageFont.truetype(path, size, layout_engine=layout)


def te(size):
    return font(TELUGU_FONT, size)


def en(size):
    return font(LATIN_FONT, size)


def is_telugu(text):
    """Return True when the supplied text contains Telugu-script characters."""
    return any("\u0c00" <= ch <= "\u0c7f" for ch in str(text))


def text_font(text, size):
    """Choose a font for the text as supplied; never translate or rewrite it."""
    return te(size) if is_telugu(text) else en(size)


def quiz_language(quiz):
    """Choose UI labels from the predominant script in the supplied quiz."""
    sample = []
    for q in quiz.get("questions", []):
        sample.append(q.get("q", ""))
        sample.extend(q.get("options", []))
        sample.append(q.get("explanation", ""))
    telugu_chars = sum(1 for item in sample for ch in str(item) if "\u0c00" <= ch <= "\u0c7f")
    latin_chars = sum(1 for item in sample for ch in str(item) if ch.isascii() and ch.isalpha())
    return "te" if telugu_chars > latin_chars else "en"


def wrap_text(draw, text, fnt, max_width):
    # Wrap by whitespace while measuring actual rendered width.
    words = str(text).split()
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if not current or draw.textlength(candidate, font=fnt) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def rounded(draw, xy, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def header(draw, slide_no, total_slides, section="CURRENT AFFAIRS QUIZ"):
    # White/blue masthead with the approved navy + yellow + white brand palette.
    rounded(draw, (28, 22, W - 28, 190), 42, NAVY)
    rounded(draw, (48, 40, 215, 170), 24, WHITE)
    draw.text((65, 60), "THE", font=en(30), fill=INK)
    draw.text((61, 94), "HINDU", font=en(34), fill=INK)
    draw.text((250, 48), "Daily", font=en(62), fill=WHITE)
    draw.text((420, 48), "GK Dose", font=en(62), fill=YELLOW)
    draw.text((255, 123), "Learn  •  Quiz  •  Grow", font=en(27), fill=WHITE)
    rounded(draw, (W - 160, 32, W - 55, 91), 28, (2, 18, 48))
    draw.text((W - 139, 43), f"{slide_no}/{total_slides}", font=en(27), fill=WHITE)
    rounded(draw, (75, 215, W - 75, 300), 34, YELLOW)
    sf = en(36)
    sw = draw.textlength(section, font=sf)
    draw.text(((W - sw) / 2, 235), section, font=sf, fill=INK)


def question_slide(q, question_no, total_questions, slide_no, total_slides):
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    # Soft blue edge and footer accent.
    rounded(d, (12, 12, W - 12, H - 12), 38, PAPER, outline=(117, 177, 225), width=8)
    header(d, slide_no, total_slides)

    # Question marker and question text.
    d.ellipse((58, 345, 205, 492), fill=NAVY)
    d.text((82, 379), f"Q{question_no}", font=en(43), fill=YELLOW)

    qfont = text_font(q["q"], 52)
    q_lines = wrap_text(d, q["q"], qfont, 790)
    while len(q_lines) > 5 and qfont.size > 34:
        qfont = text_font(q["q"], qfont.size - 3)
        q_lines = wrap_text(d, q["q"], qfont, 790)

    y = 350
    line_h = int(qfont.size * 1.48)
    for line in q_lines:
        d.text((235, y), line, font=qfont, fill=INK)
        y += line_h

    # Four answer choices. Scale text to fit vertically.
    options = q["options"]
    opt_size = 43
    while opt_size > 30:
        wrapped = [wrap_text(d, opt, text_font(opt, opt_size), 760) for opt in options]
        heights = [max(88, len(lines) * int(opt_size * 1.42) + 34) for lines in wrapped]
        if y + 35 + sum(heights) + 24 * 3 <= 1210:
            break
        opt_size -= 3

    y += 38
    for letter, option, lines, box_h in zip("ABCD", options, wrapped, heights):
        ofont = text_font(option, opt_size)
        rounded(d, (65, y, W - 65, y + box_h), 32, WHITE, outline=BORDER, width=4)
        d.ellipse((88, y + box_h // 2 - 31, 150, y + box_h // 2 + 31), fill=NAVY)
        lf = en(34)
        lw = d.textlength(letter, font=lf)
        d.text((119 - lw / 2, y + box_h // 2 - 22), letter, font=lf, fill=WHITE)
        ty = y + max(14, (box_h - len(lines) * int(opt_size * 1.42)) // 2)
        for line in lines:
            d.text((180, ty), line, font=ofont, fill=INK)
            ty += int(opt_size * 1.42)
        y += box_h + 24

    # Footer strip, no correct answer shown.
    rounded(d, (250, 1240, 830, 1310), 30, YELLOW)
    footer = "Think & Answer!"
    fw = d.textlength(footer, font=en(34))
    d.text(((W - fw) / 2, 1255), footer, font=en(34), fill=INK)
    return img


def cta_slide(part_no, total_parts, slide_no, total_slides, language="en"):
    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    header(d, slide_no, total_slides, section="DAILY GK DOSE")
    if language == "te":
        title, title2 = "మీ సమాధానాలు", "కామెంట్ చేయండి!"
        lines = ["ANSWER KEY", "First Pinned Comment", "చూడండి"]
    else:
        title, title2 = "Share Your Answers", "in the Comments!"
        lines = ["ANSWER KEY", "Check the First Pinned Comment"]
    f1 = text_font(title, 76)
    w1 = d.textlength(title, font=f1)
    d.text(((W - w1) / 2, 480), title, font=f1, fill=WHITE)
    f2 = text_font(title2, 76)
    w2 = d.textlength(title2, font=f2)
    d.text(((W - w2) / 2, 585), title2, font=f2, fill=YELLOW)

    rounded(d, (90, 790, W - 90, 1035), 44, YELLOW)
    yy = 845 if language == "en" else 825
    for line in lines:
        ff = text_font(line, 43)
        ww = d.textlength(line, font=ff)
        d.text(((W - ww) / 2, yy), line, font=ff, fill=NAVY)
        yy += 65
    rounded(d, (170, 1135, W - 170, 1260), 40, NAVY2, outline=YELLOW, width=5)
    brand = "Daily GK Dose"
    bw = d.textlength(brand, font=en(48))
    d.text(((W - bw) / 2, 1150), brand, font=en(48), fill=WHITE)
    sub = "Learn  •  Quiz  •  Grow"
    sw = d.textlength(sub, font=en(25))
    d.text(((W - sw) / 2, 1210), sub, font=en(25), fill=YELLOW)
    if total_parts > 1:
        part = f"Part {part_no}/{total_parts}"
        pw = d.textlength(part, font=en(28))
        d.text(((W - pw) / 2, 700), part, font=en(28), fill=WHITE)
    return img


def validate_quiz(quiz):
    questions = quiz.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("JSONలో కనీసం ఒక question ఉండాలి.")
    for i, q in enumerate(questions, 1):
        if not isinstance(q, dict) or not str(q.get("q", "")).strip():
            raise ValueError(f"Q{i}: question text missing.")
        opts = q.get("options")
        if not isinstance(opts, list) or len(opts) != 4 or not all(str(x).strip() for x in opts):
            raise ValueError(f"Q{i}: exactly 4 non-empty options are required.")
        idx = q.get("answer_index")
        if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < 4:
            raise ValueError(f"Q{i}: answer_index must be 0, 1, 2, or 3.")
        if not str(q.get("explanation", "")).strip():
            raise ValueError(f"Q{i}: explanation is required.")
    default_caption = ("🧠 Daily GK Dose – ఈరోజు క్విజ్! మీ సమాధానాలను కామెంట్ చేయండి."
                       if quiz_language(quiz) == "te"
                       else "🧠 Daily GK Dose – Today's Quiz! Share your answers in the comments.")
    quiz.setdefault("caption", default_caption)
    quiz.setdefault("hashtags", ["#DailyGK", "#TeluguQuiz", "#CurrentAffairs", "#GK"])
    return quiz


def batches(items, size=9):
    groups = []
    start = 0
    while start < len(items):
        end = min(start + size, len(items))
        # Keep the answer + explanation comment within Instagram's practical text limit.
        while end > start + 1 and len(build_answer_comment(items[start:end], start + 1)) > 2100:
            end -= 1
        if len(build_answer_comment(items[start:end], start + 1)) > 2100:
            raise ValueError(
                f"Q{start + 1}: answer/explanation is too long for an Instagram comment. "
                "Please shorten that explanation."
            )
        groups.append(items[start:end])
        start = end
    return groups


def render_slides(quiz):
    os.makedirs(OUT_DIR, exist_ok=True)
    qs = quiz["questions"]
    groups = batches(qs, 9)  # 9 question slides + 1 CTA = Instagram's 10-item limit
    all_batches = []
    total_parts = len(groups)
    for part_index, group in enumerate(groups, 1):
        names = []
        total_slides = len(group) + 1
        for local_index, q in enumerate(group, 1):
            global_index = (part_index - 1) * 9 + local_index
            name = f"part{part_index:02d}_q{global_index:03d}.jpg"
            img = question_slide(q, global_index, len(qs), local_index, total_slides)
            img.save(os.path.join(OUT_DIR, name), "JPEG", quality=94, optimize=True)
            names.append(name)
        cta_name = f"part{part_index:02d}_cta.jpg"
        cta_slide(part_index, total_parts, total_slides, total_slides, quiz_language(quiz)).save(
            os.path.join(OUT_DIR, cta_name), "JPEG", quality=94, optimize=True)
        names.append(cta_name)
        all_batches.append({
            "part": part_index,
            "question_start": (part_index - 1) * 9 + 1,
            "question_end": (part_index - 1) * 9 + len(group),
            "slides": names,
        })
    return all_batches


def cmd_generate():
    manual = os.path.join("quizzes", f"{TODAY}.json")
    if not os.path.isfile(manual):
        sys.exit(f"ఈరోజు quiz JSON దొరకలేదు: {manual}\nమీరు ఇచ్చిన ప్రశ్నలతో ఈ తేదీ పేరుతో JSON upload చేయండి.")
    with open(manual, encoding="utf-8") as fh:
        quiz = validate_quiz(json.load(fh))
    quiz["batches"] = render_slides(quiz)
    quiz["date"] = TODAY
    with open(QUIZ_JSON, "w", encoding="utf-8") as fh:
        json.dump(quiz, fh, ensure_ascii=False, indent=2)
    print(f"Generated {len(quiz['questions'])} question(s) in {len(quiz['batches'])} Instagram carousel(s).")


def graph_post(path, token, **params):
    params["access_token"] = token
    response = requests.post(f"{GRAPH}/{path}", data=params, timeout=90)
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError(f"Graph API returned non-JSON response ({response.status_code}).")
    if response.status_code >= 400 or "error" in data:
        raise RuntimeError(f"Graph API error on {path}: {data}")
    return data


def graph_get(path, token, **params):
    params["access_token"] = token
    response = requests.get(f"{GRAPH}/{path}", params=params, timeout=60)
    data = response.json()
    if response.status_code >= 400 or "error" in data:
        raise RuntimeError(f"Graph API error on {path}: {data}")
    return data


def wait_ready(container_id, token, tries=20, wait=6):
    for _ in range(tries):
        status = graph_get(container_id, token, fields="status_code").get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container {container_id} status: {status}")
        time.sleep(wait)
    raise TimeoutError(f"Instagram container {container_id} not ready in time.")


def public_urls(batch):
    repo = os.environ["GITHUB_REPOSITORY"]
    branch = os.getenv("GITHUB_REF_NAME", "main")
    base = f"https://raw.githubusercontent.com/{repo}/{branch}/public_images/{TODAY}"
    return [f"{base}/{name}" for name in batch["slides"]]


def build_caption(quiz, batch, total_parts):
    caption = quiz["caption"].strip()
    if total_parts > 1:
        caption += f"\n\n📚 Part {batch['part']}/{total_parts}"
    if quiz_language(quiz) == "te":
        caption += "\n\n🔒 సమాధానాలు & వివరణల కోసం మొదటి కామెంట్ చూడండి!"
    else:
        caption += "\n\n🔒 Answers & explanations: Check the first comment!"
    tags = " ".join(quiz.get("hashtags", [])[:20])
    return f"{caption}\n\n{tags}".strip()[:2100]


def build_answer_comment(questions, start_number):
    language = "te" if sum(1 for q in questions for value in [q.get("q", ""), q.get("explanation", "")] for ch in str(value) if "\u0c00" <= ch <= "\u0c7f") else "en"
    lines = (["🔐 ANSWER KEY – Daily GK Dose", "సమాధానాలు మరియు వివరణలు:"]
             if language == "te" else ["🔐 ANSWER KEY – Daily GK Dose", "Answers and Explanations:"])
    for offset, q in enumerate(questions):
        n = start_number + offset
        answer_letter = "ABCD"[q["answer_index"]]
        answer_text = q["options"][q["answer_index"]]
        lines.append(f"\nQ{n}. {answer_letter}) {answer_text}")
        label = "వివరణ" if is_telugu(q.get("explanation", "")) else "Explanation"
        lines.append(f"{label}: {q['explanation']}")
    comment = "\n".join(lines)
    if len(comment) > 2100:
        raise ValueError(
            f"Answer comment {len(comment)} characters ఉంది. Instagram comment limit దాటకుండా "
            "ప్రశ్నల explanations చిన్నగా చేయండి లేదా ప్రశ్నల సంఖ్యను చిన్న batchesగా విభజించండి."
        )
    return comment


def post_instagram_batch(quiz, batch, total_parts, token):
    ig = os.environ["IG_USER_ID"]
    urls = public_urls(batch)
    if not 2 <= len(urls) <= 10:
        raise ValueError(f"Carousel must contain 2–10 slides; got {len(urls)}.")
    children = []
    for url in urls:
        result = graph_post(f"{ig}/media", token, image_url=url, is_carousel_item="true")
        children.append(result["id"])
    for child_id in children:
        wait_ready(child_id, token)
    carousel = graph_post(
        f"{ig}/media", token,
        media_type="CAROUSEL",
        children=",".join(children),
        caption=build_caption(quiz, batch, total_parts),
    )
    wait_ready(carousel["id"], token)
    published = graph_post(f"{ig}/media_publish", token, creation_id=carousel["id"])
    media_id = published["id"]
    print(f"Instagram Part {batch['part']} published: {media_id}")

    answer_comment = build_answer_comment(
        quiz["questions"][batch["question_start"] - 1:batch["question_end"]],
        batch["question_start"],
    )
    comment_result = graph_post(f"{media_id}/comments", token, message=answer_comment)
    print(f"Answer-key comment posted for Part {batch['part']}: {comment_result.get('id')}")
    print("NOTE: Pin the answer-key comment manually in Instagram if the API/account does not expose comment pinning.")


def cmd_post():
    with open(QUIZ_JSON, encoding="utf-8") as fh:
        quiz = validate_quiz(json.load(fh))
    token = os.environ.get("FB_PAGE_TOKEN")
    if not token:
        sys.exit("FB_PAGE_TOKEN Secret is required as the Graph API access token for Instagram publishing.")
    all_batches = quiz.get("batches") or render_slides(quiz)
    total_parts = len(all_batches)
    for batch in all_batches:
        post_instagram_batch(quiz, batch, total_parts, token)


# Facebook publishing is intentionally retained but disabled for future use.
# def post_facebook(urls, caption):
#     page = os.environ["FB_PAGE_ID"]
#     # Original Facebook Page photo-upload / feed-publish implementation can be restored here.
#     pass


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "all"
    if action in ("generate", "all"):
        cmd_generate()
    if action in ("post", "all"):
        cmd_post()
