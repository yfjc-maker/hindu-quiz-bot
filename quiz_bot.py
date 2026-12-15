
#!/usr/bin/env python3
"""Daily GK Dose: create and publish branded quiz carousels.

Each carousel contains a cover, up to 7 question slides, and one
final answers-and-explanations slide. Captions never reveal answers.
"""

import datetime as dt
import glob
import json
import os
import sys
import time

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
BORDER = (198, 211, 228)

INSTAGRAM_CAPTION_LIMIT = 2200


TELUGU_FONT = os.getenv("TELUGU_FONT") or next(iter(
    [p for pat in [
        "/usr/share/fonts/truetype/noto/NotoSansTelugu-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansTelugu*.ttf",
        "/usr/share/fonts/**/NotoSansTelugu*.ttf",
        "fonts/*Telugu*.ttf",
    ] for p in sorted(glob.glob(pat))]), None)

HINDI_FONT = next(iter(
    [p for pat in [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/**/NotoSansDevanagari*.ttf",
        "fonts/*Devanagari*.ttf",
    ] for p in sorted(glob.glob(pat))]), None)

LATIN_FONT = next(iter(
    [p for pat in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/**/DejaVuSans-Bold.ttf",
    ] for p in sorted(glob.glob(pat))]), None)


def font(path, size):
    if not path:
        return ImageFont.load_default()

    layout = (
        ImageFont.Layout.RAQM
        if features.check("raqm")
        else ImageFont.Layout.BASIC
    )

    return ImageFont.truetype(
        path,
        size,
        layout_engine=layout
    )


def te(size):
    return font(TELUGU_FONT, size)


def en(size):
    return font(LATIN_FONT, size)


def is_telugu(text):
    return any(
        "\u0c00" <= ch <= "\u0c7f"
        for ch in str(text)
    )


def text_font(text, size):
    value = str(text)
    if is_telugu(value):
        return te(size)
    if any("\u0900" <= ch <= "\u097f" for ch in value) and HINDI_FONT:
        return font(HINDI_FONT, size)
    return en(size)


def quiz_language(quiz):
    sample = []
    for q in quiz.get("questions", []):
        sample.extend([q.get("q", ""), *q.get("options", []), q.get("explanation", "")])
    text = " ".join(map(str, sample))
    te_count = sum("\u0c00" <= ch <= "\u0c7f" for ch in text)
    hi_count = sum("\u0900" <= ch <= "\u097f" for ch in text)
    en_count = sum(ch.isascii() and ch.isalpha() for ch in text)
    # Ignore short Latin fragments such as option labels, Roman numerals,
    # common abbreviations, and exam codes when deciding the main language.
    native_count = te_count + hi_count
    if te_count and hi_count:
        return "multi"
    if te_count:
        return "multi" if en_count >= max(12, te_count * 0.35) else "te"
    if hi_count:
        return "multi" if en_count >= max(12, hi_count * 0.35) else "hi"
    return "en"


def wrap_text(draw, text, fnt, max_width):
    words = str(text).split()

    lines = []
    current = ""

    for word in words:
        candidate = f"{current} {word}".strip()

        if (
            not current
            or draw.textlength(candidate, font=fnt) <= max_width
        ):
            current = candidate
        else:
            lines.append(current)
            current = word

    if current:
        lines.append(current)

    return lines or [""]


def rounded(draw, xy, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(
        xy,
        radius=radius,
        fill=fill,
        outline=outline,
        width=width
    )


def header(draw, slide_no, total_slides, section="DAILY GK DOSE QUIZ"):
    rounded(
        draw,
        (28, 22, W - 28, 190),
        42,
        NAVY
    )

    rounded(draw, (48, 40, 215, 170), 24, YELLOW)
    draw.text((65, 62), "GK", font=en(58), fill=NAVY)
    draw.text((67, 119), "DOSE", font=en(25), fill=NAVY)

    draw.text(
        (250, 48),
        "Daily",
        font=en(62),
        fill=WHITE
    )

    draw.text(
        (420, 48),
        "GK Dose",
        font=en(62),
        fill=YELLOW
    )

    draw.text(
        (255, 123),
        "Learn  •  Quiz  •  Grow",
        font=en(27),
        fill=WHITE
    )

    rounded(
        draw,
        (W - 160, 32, W - 55, 91),
        28,
        (2, 18, 48)
    )

    draw.text(
        (W - 139, 43),
        f"{slide_no}/{total_slides}",
        font=en(27),
        fill=WHITE
    )

    rounded(
        draw,
        (75, 215, W - 75, 300),
        34,
        YELLOW
    )

    sf = en(36)
    sw = draw.textlength(section, font=sf)

    draw.text(
        ((W - sw) / 2, 235),
        section,
        font=sf,
        fill=INK
    )


def draw_question_text(draw, text, fnt, x, y, max_width, line_height, keywords=None):
    """Draw question text with subtle yellow keyword highlights, preserving wording."""
    import re

    words = str(text).split()
    if not keywords:
        # Conservative fallback: highlight a small number of meaningful-looking
        # terms without altering the supplied question text.
        stop = {"which", "what", "when", "where", "who", "whom", "whose", "why", "how",
                "the", "and", "for", "from", "with", "into", "that", "this", "these",
                "those", "does", "did", "was", "were", "are", "is", "has", "have",
                "had", "part", "under", "about", "according", "following"}
        candidates = []
        for token in str(text).split():
            clean = token.strip(".,?!:;()[]{}\"'")
            if len(clean) >= 5 and clean.casefold() not in stop:
                candidates.append(clean)
        # Keep up to two distinctive terms; explicit highlight_keywords always wins.
        keywords = sorted(dict.fromkeys(candidates), key=len, reverse=True)[:2]
    keywords = {str(k).casefold() for k in keywords if str(k).strip()}
    lines = []
    current = []
    current_width = 0
    space_width = draw.textlength(" ", font=fnt)
    for word in words:
        ww = draw.textlength(word, font=fnt)
        extra = ww if not current else space_width + ww
        if current and current_width + extra > max_width:
            lines.append(current)
            current = [word]
            current_width = ww
        else:
            current.append(word)
            current_width += extra
    if current:
        lines.append(current)

    for line in lines:
        xx = x
        for word in line:
            ww = draw.textlength(word, font=fnt)
            if word.strip('.,?!:;()[]{}"\'').casefold() in keywords:
                rounded(draw, (xx - 4, y + 5, xx + ww + 4, y + line_height - 7), 9, YELLOW)
            draw.text((xx, y), word, font=fnt, fill=INK)
            xx += ww + space_width
        y += line_height
    return y


def question_slide(q, question_no, total_questions, slide_no, total_slides, topic="General Knowledge"):
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)

    rounded(
        d,
        (12, 12, W - 12, H - 12),
        38,
        PAPER,
        outline=(117, 177, 225),
        width=8
    )

    header(d, slide_no, total_slides)

    d.ellipse(
        (58, 345, 205, 492),
        fill=NAVY
    )

    d.text(
        (82, 379),
        f"Q{question_no}",
        font=en(43),
        fill=YELLOW
    )

    # Optional realistic topic image: provide q["visual"] or add a matching
    # image under visuals/<topic>.jpg (also supports .png and .webp).
    visual_path = q.get("visual")
    if not visual_path:
        topic_key = "".join(ch.lower() if ch.isalnum() else "_" for ch in str(topic)).strip("_")
        for ext in ("jpg", "jpeg", "png", "webp"):
            candidate = os.path.join("visuals", f"{topic_key}.{ext}")
            if os.path.isfile(candidate):
                visual_path = candidate
                break
    has_visual = bool(visual_path and os.path.isfile(str(visual_path)))
    question_width = 550 if has_visual else 790
    qfont = text_font(q["q"], 52)
    q_lines = wrap_text(d, q["q"], qfont, question_width)

    while len(q_lines) > 5 and qfont.size > 34:
        qfont = text_font(q["q"], qfont.size - 3)
        q_lines = wrap_text(d, q["q"], qfont, question_width)

    y = 350
    line_h = int(qfont.size * 1.48)
    y = draw_question_text(
        d, q["q"], qfont, 235, y, question_width, line_h,
        q.get("highlight_keywords", [])
    )
    if has_visual:
        try:
            visual = Image.open(visual_path).convert("RGB")
            visual.thumbnail((190, 175), Image.Resampling.LANCZOS)
            vx, vy = 825, 350
            d.rounded_rectangle((vx - 5, vy - 5, vx + 195, vy + 180), radius=18, fill=WHITE, outline=BORDER, width=3)
            img.paste(visual, (vx + (190 - visual.width) // 2, vy + (175 - visual.height) // 2))
        except (OSError, ValueError):
            print(f"Warning: could not load question visual: {visual_path}")

    options = q["options"]
    opt_size = 43

    while opt_size > 30:
        wrapped = [
            wrap_text(d, opt, text_font(opt, opt_size), 760)
            for opt in options
        ]

        heights = [
            max(
                88,
                len(lines) * int(opt_size * 1.42) + 34
            )
            for lines in wrapped
        ]

        if y + 35 + sum(heights) + 24 * 3 <= 1210:
            break

        opt_size -= 3

    y += 38

    for letter, option, lines, box_h in zip(
        "ABCD",
        options,
        wrapped,
        heights
    ):
        ofont = text_font(option, opt_size)

        rounded(
            d,
            (65, y, W - 65, y + box_h),
            32,
            WHITE,
            outline=BORDER,
            width=4
        )

        d.ellipse(
            (
                88,
                y + box_h // 2 - 31,
                150,
                y + box_h // 2 + 31
            ),
            fill=NAVY
        )

        lf = en(34)
        lw = d.textlength(letter, font=lf)

        d.text(
            (119 - lw / 2, y + box_h // 2 - 22),
            letter,
            font=lf,
            fill=WHITE
        )

        ty = y + max(
            14,
            (box_h - len(lines) * int(opt_size * 1.42)) // 2
        )

        for line in lines:
            d.text(
                (180, ty),
                line,
                font=ofont,
                fill=INK
            )
            ty += int(opt_size * 1.42)

        y += box_h + 24

    rounded(
        d,
        (250, 1240, 830, 1310),
        30,
        YELLOW
    )

    footer = (
        "ఆలోచించి సమాధానం చెప్పండి!" if is_telugu(q.get("q", ""))
        else "सोचें और जवाब दें!" if any("\u0900" <= ch <= "\u097f" for ch in str(q.get("q", "")))
        else "Think & Answer!"
    )
    ff = text_font(footer, 34)
    fw = d.textlength(footer, font=ff)
    d.text(((W - fw) / 2, 1255), footer, font=ff, fill=INK)

    return img


def cta_slide(part_no, total_parts, slide_no, total_slides, language="en"):
    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)

    header(
        d,
        slide_no,
        total_slides,
        section="DAILY GK DOSE"
    )

    if language == "te":
        title = "సమాధానాలు & వివరణలు"
        title2 = "చివరి స్లైడ్‌లో ఉన్నాయి"
        lines = ["ANSWER KEY", "వివరణల కోసం ఈ చివరి స్లైడ్ చూడండి"]
    elif language == "hi":
        title = "उत्तर और व्याख्या"
        title2 = "आखिरी स्लाइड पर देखें"
        lines = ["ANSWER KEY", "व्याख्या इसी स्लाइड पर है"]
    else:
        title = "Answers & Explanations"
        title2 = "On This Final Slide"
        lines = ["ANSWER KEY", "Read the explanations below"]

    f1 = text_font(title, 76)
    w1 = d.textlength(title, font=f1)

    d.text(
        ((W - w1) / 2, 480),
        title,
        font=f1,
        fill=WHITE
    )

    f2 = text_font(title2, 76)
    w2 = d.textlength(title2, font=f2)

    d.text(
        ((W - w2) / 2, 585),
        title2,
        font=f2,
        fill=YELLOW
    )

    rounded(
        d,
        (90, 790, W - 90, 1035),
        44,
        YELLOW
    )

    yy = 845 if language == "en" else 825

    for line in lines:
        ff = text_font(line, 43)
        ww = d.textlength(line, font=ff)

        d.text(
            ((W - ww) / 2, yy),
            line,
            font=ff,
            fill=NAVY
        )

        yy += 65

    rounded(
        d,
        (170, 1135, W - 170, 1260),
        40,
        NAVY2,
        outline=YELLOW,
        width=5
    )

    brand = "Daily GK Dose"
    bw = d.textlength(brand, font=en(48))

    d.text(
        ((W - bw) / 2, 1150),
        brand,
        font=en(48),
        fill=WHITE
    )

    sub = "Learn  •  Quiz  •  Grow"
    sw = d.textlength(sub, font=en(25))

    d.text(
        ((W - sw) / 2, 1210),
        sub,
        font=en(25),
        fill=YELLOW
    )

    if total_parts > 1:
        part = f"Part {part_no}/{total_parts}"
        pw = d.textlength(part, font=en(28))

        d.text(
            ((W - pw) / 2, 700),
            part,
            font=en(28),
            fill=WHITE
        )

    return img



def cover_slide(quiz, part_no, total_parts, slide_no, total_slides):
    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    rounded(d, (18, 18, W - 18, H - 18), 38, NAVY, outline=YELLOW, width=8)
    header(d, slide_no, total_slides, section="DAILY GK DOSE QUIZ")
    title = str(quiz.get("title") or quiz.get("topic") or "DAILY GK QUIZ")
    lang = quiz_language(quiz)
    if lang == "te" and not is_telugu(title):
        title = "ఈరోజు జనరల్ నాలెడ్జ్ క్విజ్"
    elif lang == "hi" and not any("\u0900" <= c <= "\u097f" for c in title):
        title = "आज का सामान्य ज्ञान क्विज़"
    f = text_font(title, 72)
    lines = wrap_text(d, title, f, 880)
    while len(lines) > 3 and f.size > 42:
        f = text_font(title, f.size - 4)
        lines = wrap_text(d, title, f, 880)
    y = 475
    for line in lines:
        width = d.textlength(line, font=f)
        d.text(((W-width)/2, y), line, font=f, fill=YELLOW)
        y += int(f.size * 1.35)
    subtitle = {
        "te": "మీ GK పరిజ్ఞానాన్ని పరీక్షించుకోండి!",
        "hi": "अपनी सामान्य ज्ञान की तैयारी परखें!",
        "multi": "Test Your GK Knowledge! | మీ GK పరిజ్ఞానాన్ని పరీక్షించుకోండి!",
        "en": "Test Your General Knowledge!"
    }.get(lang, "Test Your General Knowledge!")
    sf = text_font(subtitle, 36)
    sw = d.textlength(subtitle, font=sf)
    d.text(((W-sw)/2, y+55), subtitle, font=sf, fill=WHITE)
    if total_parts > 1:
        part = f"Part {part_no}/{total_parts}"
        pw = d.textlength(part, font=en(34))
        d.text(((W-pw)/2, 1030), part, font=en(34), fill=YELLOW)
    handle = "@dailygkjunction"
    hw = d.textlength(handle, font=en(32))
    d.text(((W-hw)/2, 1190), handle, font=en(32), fill=WHITE)
    return img


def answers_slide(questions, start_number, part_no, total_parts, slide_no, total_slides):
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    rounded(d, (12, 12, W-12, H-12), 38, PAPER, outline=(117,177,225), width=8)
    header(d, slide_no, total_slides, section="ANSWER KEY & EXPLANATIONS")
    all_text = " ".join(str(q.get("q", "")) + " " + " ".join(map(str, q.get("options", []))) + " " + str(q.get("explanation", "")) for q in questions)
    if is_telugu(all_text):
        lang = "te"
    elif any("\u0900" <= ch <= "\u097f" for ch in all_text):
        lang = "hi"
    else:
        lang = "en"
    title = {"te": "సమాధానాలు & వివరణలు", "hi": "उत्तर और व्याख्या"}.get(lang, "Answers & Explanations")
    tf = text_font(title, 46)
    d.text((65, 325), title, font=tf, fill=NAVY)
    # Fit all seven answer/explanation entries into the final slide.
    body = []
    for i, q in enumerate(questions):
        n = start_number + i
        letter = "ABCD"[q["answer_index"]]
        answer = str(q["options"][q["answer_index"]])
        explanation = str(q["explanation"])
        body.append((f"Q{n}. {letter}) {answer}", explanation))
    font_size = 25
    while font_size >= 15:
        sample_font_text = "తెలుగు" if lang == "te" else ("व्याख्या" if lang == "hi" else "Explanation")
        f = text_font(sample_font_text, font_size)
        lines = []
        for heading, explanation in body:
            lines.append((heading, wrap_text(d, heading, f, 930)))
            lines.append((explanation, wrap_text(d, explanation, f, 930)))
        needed = sum(max(1, len(v)) * int(font_size * 1.23) + (7 if j % 2 == 0 else 2)
                     for j, (_, v) in enumerate(lines))
        if needed <= 820:
            break
        font_size -= 2
    if needed > 820:
        raise ValueError(
            "The answers and explanations are too long to fit on one final slide. "
            "Please shorten the explanations while keeping them clear."
        )
    y = 390
    for idx, (raw, wrapped_lines) in enumerate(lines):
        is_heading = idx % 2 == 0
        color = NAVY if is_heading else INK
        fnt = text_font(raw, font_size + (1 if is_heading else 0))
        for line in wrapped_lines:
            d.text((70, y), line, font=fnt, fill=color)
            y += int(font_size * 1.23)
        y += 7 if is_heading else 10
    if total_parts > 1:
        part = f"Part {part_no}/{total_parts}"
        d.text((W-230, 1270), part, font=en(24), fill=NAVY2)
    return img

def validate_quiz(quiz):
    questions = quiz.get("questions")

    if not isinstance(questions, list) or not questions:
        raise ValueError(
            "JSONలో కనీసం ఒక question ఉండాలి."
        )

    for i, q in enumerate(questions, 1):
        if not isinstance(q, dict) or not str(q.get("q", "")).strip():
            raise ValueError(
                f"Q{i}: question text missing."
            )

        opts = q.get("options")

        if (
            not isinstance(opts, list)
            or len(opts) != 4
            or not all(str(x).strip() for x in opts)
        ):
            raise ValueError(
                f"Q{i}: exactly 4 non-empty options are required."
            )

        idx = q.get("answer_index")

        if (
            not isinstance(idx, int)
            or isinstance(idx, bool)
            or not 0 <= idx < 4
        ):
            raise ValueError(
                f"Q{i}: answer_index must be 0, 1, 2, or 3."
            )

        if not str(q.get("explanation", "")).strip():
            raise ValueError(
                f"Q{i}: explanation is required."
            )

    quiz.setdefault("content_type", "Daily Quiz")
    quiz.setdefault("topic", "General Knowledge")
    quiz.setdefault("exams", [])
    return quiz


def build_caption(quiz, batch, total_parts):
    """Create a concise, answer-free caption matching the quiz language/topic."""
    lang = quiz_language(quiz)
    topic = str(quiz.get("topic") or quiz.get("category") or "General Knowledge").strip()
    content_type = str(quiz.get("content_type") or "Daily Quiz").strip()
    exams = quiz.get("exams") or []
    part_line = f"\n\n📚 Part {batch['part']}/{total_parts}" if total_parts > 1 else ""

    topic_map = {
        "polity": ["#IndianPolity", "#Constitution"],
        "constitution": ["#IndianPolity", "#Constitution"],
        "history": ["#IndianHistory", "#HistoryGK"],
        "geography": ["#Geography", "#GeographyGK"],
        "economy": ["#IndianEconomy", "#EconomyGK"],
        "environment": ["#Environment", "#EnvironmentGK"],
        "science": ["#ScienceGK", "#GeneralScience"],
        "sports": ["#SportsGK", "#SportsCurrentAffairs"],
        "current affairs": ["#CurrentAffairs", "#DailyCurrentAffairs"],
        "banking": ["#BankingAwareness", "#BankingExams"],
    }
    topic_tags = []
    for key, values in topic_map.items():
        if key in topic.casefold():
            topic_tags.extend(values)

    # Mention exams only when explicitly supplied and relevant by the quiz author.
    exam_label = {"te": "🎯 ఉపయోగకరమైన పరీక్షలు", "hi": "🎯 उपयोगी परीक्षाएँ"}.get(lang, "🎯 Relevant exams")
    exam_line = ("\n\n" + exam_label + ": " + ", ".join(map(str, exams[:5]))) if exams else ""
    kind = content_type.casefold()

    if lang == "te":
        hooks = {
            "current": f"📰 ఈ అంశంపై మీ అవగాహన ఎంత? క్విజ్‌తో పరీక్షించుకోండి!",
            "static": f"🧠 {topic}పై మీ పట్టు ఎంత బలంగా ఉంది?",
            "polity": f"📜 భారత రాజ్యాంగ అంశాలపై మీ జ్ఞానాన్ని పరీక్షించుకోండి!",
            "history": f"🏛️ చరిత్రపై మీకు ఎంత తెలుసో చూద్దాం!",
            "geography": f"🌍 భౌగోళిక అంశాలపై మీ GKను పరీక్షించుకోండి!",
            "economy": f"💹 ఆర్థిక అంశాలపై మీ అవగాహనను పరీక్షించుకోండి!",
        }
        hook = next((v for k, v in hooks.items() if k in kind or k in topic.casefold()), "🧠 ఈరోజు క్విజ్‌లో మీరు పూర్తి స్కోర్ సాధించగలరా?")
        intro = f"{topic}కు సంబంధించిన ప్రశ్నలతో మీ జ్ఞానాన్ని పునశ్చరణ చేసుకోండి."
        swipe = "👉 అన్ని slides swipe చేయండి. సమాధానాలు, వివరణలు చివరి slide‌లో మాత్రమే ఉన్నాయి."
        ctas = "💬 మీ స్కోర్‌ను కామెంట్ చేయండి.\n📌 రివిజన్ కోసం సేవ్ చేసుకోండి.\n📤 మీ study partners‌తో షేర్ చేయండి.\n➕ మరిన్ని quizzes కోసం @dailygkjunction ను Follow చేయండి."
        tags = ["#DailyGK", "#TeluguGK", "#TeluguQuiz", "#CompetitiveExams", "#APPSC", "#TSPSC", "#GKQuiz"]
    elif lang == "hi":
        hook = f"🧠 {topic} पर आपकी तैयारी कितनी मजबूत है? क्विज़ में आज़माएँ!"
        intro = f"इस क्विज़ के साथ अपनी सामान्य ज्ञान की तैयारी दोहराएँ।"
        swipe = "👉 सभी स्लाइड्स स्वाइप करें। उत्तर और व्याख्या केवल आखिरी स्लाइड पर हैं।"
        ctas = "💬 अपना स्कोर कमेंट करें।\n📌 रिविज़न के लिए सेव करें।\n📤 अपने स्टडी पार्टनर्स के साथ शेयर करें।\n➕ ऐसे क्विज़ के लिए @dailygkjunction को फॉलो करें।"
        tags = ["#DailyGK", "#HindiGK", "#GKQuiz", "#CompetitiveExams", "#UPSC", "#SSC", "#SamanyaGyan"]
    elif lang == "multi":
        hook = f"🧠 TEST YOUR KNOWLEDGE | మీ జ్ఞానాన్ని పరీక్షించుకోండి!"
        intro = f"{topic}పై మీ అవగాహనను ఈ quiz ద్వారా పరీక్షించుకోండి."
        swipe = "👉 Swipe through all slides. Answers & explanations are ONLY on the LAST SLIDE."
        ctas = "💬 Comment your score / మీ స్కోర్ కామెంట్ చేయండి.\n📌 Save for revision • 📤 Share with study partners\n➕ Follow @dailygkjunction"
        tags = ["#DailyGK", "#GKQuiz", "#TeluguGK", "#CompetitiveExams", "#CurrentAffairs", "#StudyGram"]
    else:
        if "current" in kind:
            hook = f"📰 HOW WELL DO YOU KNOW {topic.upper()}?"
            intro = f"Catch up on {topic} and test your understanding with this quiz."
        elif "static" in kind:
            hook = f"🧠 CAN YOU MASTER THESE {topic.upper()} QUESTIONS?"
            intro = f"Strengthen your {topic} basics with this quick revision quiz."
        elif "reel" in kind:
            hook = f"⚡ QUICK GK CHALLENGE: CAN YOU GET THEM ALL RIGHT?"
            intro = f"Take a quick knowledge check on {topic}."
        else:
            hook = f"🧠 CAN YOU SCORE FULL MARKS?"
            intro = f"Test your knowledge of {topic} with this {content_type.lower()}."
        swipe = "👉 Swipe through all slides. Answers and explanations are ONLY on the LAST SLIDE."
        ctas = "💬 Comment your score.\n📌 Save this quiz for revision.\n📤 Share it with your study partners.\n➕ Follow @dailygkjunction for more quizzes."
        tags = ["#DailyGK", "#GKQuiz", "#GeneralKnowledge", "#CompetitiveExams", "#UPSC", "#SSC", "#CurrentAffairs"]

    caption = f"{hook}\n\n{intro}\n{swipe}{exam_line}{part_line}\n\n{ctas}"
    custom_tags = quiz.get("hashtags") or []
    tags = list(dict.fromkeys([*custom_tags, *topic_tags, *tags]))[:8]
    caption += "\n\n" + " ".join(tags)
    if len(caption) > INSTAGRAM_CAPTION_LIMIT:
        raise ValueError(f"Generated caption is {len(caption)} characters; Instagram limit is {INSTAGRAM_CAPTION_LIMIT}.")
    return caption


def batches(items, quiz=None, size=7):
    return [items[i:i + size] for i in range(0, len(items), size)]



def render_slides(quiz):
    os.makedirs(OUT_DIR, exist_ok=True)
    qs = quiz["questions"]
    groups = batches(qs, quiz, 7)
    all_batches = []
    total_parts = len(groups)
    global_question_number = 1
    for part_index, group in enumerate(groups, 1):
        total_slides = len(group) + 2  # cover + questions + answers
        names = []
        cover_name = f"part{part_index:02d}_cover.jpg"
        cover_slide(quiz, part_index, total_parts, 1, total_slides).save(
            os.path.join(OUT_DIR, cover_name), "JPEG", quality=94, optimize=True)
        names.append(cover_name)
        for local_index, q in enumerate(group, 1):
            name = f"part{part_index:02d}_q{global_question_number:03d}.jpg"
            question_slide(q, global_question_number, len(qs), local_index + 1, total_slides, quiz.get("topic", "General Knowledge")).save(
                os.path.join(OUT_DIR, name), "JPEG", quality=94, optimize=True)
            names.append(name)
            global_question_number += 1
        question_start = sum(len(g) for g in groups[:part_index - 1]) + 1
        answer_name = f"part{part_index:02d}_answers.jpg"
        answers_slide(group, question_start, part_index, total_parts, total_slides, total_slides).save(
            os.path.join(OUT_DIR, answer_name), "JPEG", quality=94, optimize=True)
        names.append(answer_name)
        all_batches.append({"part": part_index, "question_start": question_start,
                            "question_end": question_start + len(group) - 1, "slides": names})
    return all_batches


def cmd_generate():
    manual = os.path.join(
        "quizzes",
        f"{TODAY}.json"
    )

    if not os.path.isfile(manual):
        sys.exit(
            f"ఈరోజు quiz JSON దొరకలేదు: {manual}\n"
            "మీరు ఇచ్చిన ప్రశ్నలతో ఈ తేదీ పేరుతో JSON upload చేయండి."
        )

    with open(manual, encoding="utf-8") as fh:
        quiz = validate_quiz(json.load(fh))

    quiz["batches"] = render_slides(quiz)
    quiz["date"] = TODAY

    with open(QUIZ_JSON, "w", encoding="utf-8") as fh:
        json.dump(
            quiz,
            fh,
            ensure_ascii=False,
            indent=2
        )

    print(
        f"Generated {len(quiz['questions'])} question(s) "
        f"in {len(quiz['batches'])} Instagram/Facebook batch(es)."
    )


def graph_post(path, token, **params):
    params["access_token"] = token

    response = requests.post(
        f"{GRAPH}/{path}",
        data=params,
        timeout=90
    )

    try:
        data = response.json()
    except ValueError:
        raise RuntimeError(
            f"Graph API returned non-JSON response "
            f"({response.status_code})."
        )

    if response.status_code >= 400 or "error" in data:
        raise RuntimeError(
            f"Graph API error on {path}: {data}"
        )

    return data


def graph_get(path, token, **params):
    params["access_token"] = token

    response = requests.get(
        f"{GRAPH}/{path}",
        params=params,
        timeout=60
    )

    data = response.json()

    if response.status_code >= 400 or "error" in data:
        raise RuntimeError(
            f"Graph API error on {path}: {data}"
        )

    return data


def wait_ready(container_id, token, tries=20, wait=6):
    for _ in range(tries):
        status = graph_get(
            container_id,
            token,
            fields="status_code"
        ).get("status_code")

        if status == "FINISHED":
            return

        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(
                f"Instagram container {container_id} status: {status}"
            )

        time.sleep(wait)

    raise TimeoutError(
        f"Instagram container {container_id} not ready in time."
    )


def public_urls(batch):
    repo = os.environ["GITHUB_REPOSITORY"]
    branch = os.getenv("GITHUB_REF_NAME", "main")

    base = (
        f"https://raw.githubusercontent.com/"
        f"{repo}/{branch}/public_images/{TODAY}"
    )

    return [
        f"{base}/{name}"
        for name in batch["slides"]
    ]


def post_instagram_batch(quiz, batch, total_parts, token):
    ig = os.environ["IG_USER_ID"]

    urls = public_urls(batch)

    if not 2 <= len(urls) <= 10:
        raise ValueError(
            f"Carousel must contain 2–10 slides; got {len(urls)}."
        )

    # Prepare the complete caption before creating/publishing media.
    caption = build_caption(
        quiz,
        batch,
        total_parts
    )

    children = []

    for url in urls:
        result = graph_post(
            f"{ig}/media",
            token,
            image_url=url,
            is_carousel_item="true"
        )

        children.append(result["id"])

    for child_id in children:
        wait_ready(child_id, token)

    carousel = graph_post(
        f"{ig}/media",
        token,
        media_type="CAROUSEL",
        children=",".join(children),
        caption=caption
    )

    wait_ready(carousel["id"], token)

    published = graph_post(
        f"{ig}/media_publish",
        token,
        creation_id=carousel["id"]
    )

    media_id = published["id"]

    print(
        f"Instagram Part {batch['part']} published: {media_id}"
    )



def cmd_post():
    if not os.path.isfile(QUIZ_JSON):
        sys.exit(
            f"Generated quiz file not found: {QUIZ_JSON}. "
            "Run generate first."
        )

    with open(QUIZ_JSON, encoding="utf-8") as fh:
        quiz = validate_quiz(json.load(fh))

    token = os.environ.get("FB_PAGE_TOKEN")

    if not token:
        sys.exit(
            "FB_PAGE_TOKEN Secret is required as the Graph API Page token "
            "for Instagram and Facebook publishing."
        )

    # Recalculate batches to ensure captions fit the limit.
    groups = batches(quiz["questions"], quiz, 7)

    all_batches = []
    question_start = 1

    for part_index, group in enumerate(groups, 1):
        question_end = question_start + len(group) - 1

        all_batches.append({
            "part": part_index,
            "question_start": question_start,
            "question_end": question_end,
            "slides": [f"part{part_index:02d}_cover.jpg"] +
                      [f"part{part_index:02d}_q{i:03d}.jpg" for i in range(question_start, question_end + 1)] +
                      [f"part{part_index:02d}_answers.jpg"]
        })

        question_start = question_end + 1

    # Confirm all generated slide files exist before posting.
    for batch in all_batches:
        for name in batch["slides"]:
            path = os.path.join(OUT_DIR, name)

            if not os.path.isfile(path):
                sys.exit(
                    f"Slide file missing: {path}. "
                    "Run generate first."
                )

    total_parts = len(all_batches)

    for batch in all_batches:
        post_instagram_batch(
            quiz,
            batch,
            total_parts,
            token
        )

        post_facebook_batch(
            quiz,
            batch,
            total_parts,
            token
        )



def post_facebook_batch(quiz, batch, total_parts, token):
    """Publish one Facebook Page multi-photo post for this quiz batch."""
    page_id = os.environ.get("FB_PAGE_ID")
    if not page_id:
        raise RuntimeError(
            "FB_PAGE_ID Secret is required for Facebook Page publishing."
        )

    urls = public_urls(batch)
    if not 2 <= len(urls) <= 10:
        raise ValueError(
            f"Facebook multi-photo post must contain 2–10 photos; got {len(urls)}."
        )

    # Same answer-free caption for Instagram and Facebook.
    caption = build_caption(quiz, batch, total_parts)

    # Upload each image as an unpublished Page photo, then attach all
    # returned photo IDs to one Page feed post.
    photo_ids = []
    for url in urls:
        photo = graph_post(
            f"{page_id}/photos",
            token,
            url=url,
            published="false"
        )
        photo_id = photo.get("id")
        if not photo_id:
            raise RuntimeError(
                f"Facebook did not return a photo ID for {url}: {photo}"
            )
        photo_ids.append(photo_id)

    feed_params = {"message": caption}
    for index, photo_id in enumerate(photo_ids):
        feed_params[f"attached_media[{index}]"] = json.dumps(
            {"media_fbid": photo_id}
        )

    published = graph_post(
        f"{page_id}/feed",
        token,
        **feed_params
    )
    post_id = published.get("id")
    if not post_id:
        raise RuntimeError(
            f"Facebook did not return a post ID: {published}"
        )

    print(
        f"Facebook Page Part {batch['part']} published as one "
        f"multi-photo post: {post_id}"
    )


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "all"

    if action in ("generate", "all"):
        cmd_generate()

    if action in ("post", "all"):
        cmd_post()

    if action not in ("generate", "post", "all"):
        sys.exit(
            "Invalid command. Use: generate, post, or all."
        )
