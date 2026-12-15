
#!/usr/bin/env python3
"""Daily GK Dose: create and publish branded quiz carousels.

Each carousel contains up to 7 question slides and one final
answers-and-explanations slide. Relevant question visuals are sourced automatically.
"""

import datetime as dt
import glob
import hashlib
import html
import json
import os
import re
import sys
import time
from urllib.parse import quote_plus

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
WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
WIKIMEDIA_USER_AGENT = "DailyGKJunctionQuizBot/1.0 (educational quiz image fetcher)"
VISUAL_DIR = os.path.join(OUT_DIR, "visuals")
USED_VISUAL_TITLES = set()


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
                "had", "part", "under", "about", "according", "following", "between",
                "signed", "known", "called", "named"}
        raw_words = str(text).split()
        # Prefer a meaningful proper-name phrase (e.g. “Ganga Water Treaty”)
        # over arbitrary long words such as “between”.
        proper_run = []
        best_run = []
        for index, token in enumerate(raw_words):
            clean = token.strip(".,?!:;()[]{}\"'")
            is_title_word = bool(clean) and clean[0].isupper() and clean.casefold() not in stop
            if index > 0 and is_title_word:
                proper_run.append(clean)
            else:
                if len(proper_run) > len(best_run):
                    best_run = proper_run
                proper_run = []
        if len(proper_run) > len(best_run):
            best_run = proper_run
        if len(best_run) >= 2:
            keywords = best_run
        else:
            candidates = []
            for token in raw_words:
                clean = token.strip(".,?!:;()[]{}\"'")
                if len(clean) >= 5 and clean.casefold() not in stop:
                    candidates.append(clean)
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


def _draw_daily_gk_brand(draw):
    """Draw the Daily GK Dose masthead from the supplied visual reference."""
    # Full-width navy masthead.
    draw.rectangle((0, 0, W, 198), fill=NAVY)

    # Circular logo badge and simple open-book emblem.
    draw.ellipse((28, 17, 205, 190), outline=YELLOW, width=7)
    draw.ellipse((39, 28, 194, 179), outline=(255, 229, 110), width=2)
    draw.polygon([(116, 39), (121, 50), (133, 51), (124, 59),
                  (127, 71), (116, 64), (105, 71), (108, 59),
                  (99, 51), (111, 50)], fill=YELLOW)
    # Open book icon.
    draw.arc((76, 61, 116, 111), 185, 355, fill=WHITE, width=5)
    draw.arc((116, 61, 156, 111), 185, 355, fill=WHITE, width=5)
    draw.line((116, 69, 116, 111), fill=WHITE, width=4)
    for yy in (83, 94, 104):
        draw.line((84, yy, 108, yy + 3), fill=WHITE, width=2)
        draw.line((124, yy + 3, 148, yy), fill=WHITE, width=2)
    draw.text((82, 119), "Daily", font=en(22), fill=WHITE)
    draw.text((67, 147), "GK Dose", font=en(21), fill=YELLOW)

    # Main brand name.
    draw.text((230, 39), "Daily", font=en(62), fill=WHITE)
    draw.text((420, 39), "GK Dose", font=en(62), fill=YELLOW)
    draw.text((286, 125), "LEARN", font=en(29), fill=WHITE)
    draw.ellipse((438, 137, 453, 152), fill=YELLOW)
    draw.text((480, 125), "QUIZ", font=en(29), fill=WHITE)
    draw.ellipse((590, 137, 605, 152), fill=YELLOW)
    draw.text((633, 125), "GROW", font=en(29), fill=WHITE)

    # Yellow slogan panel on the top-right, as in the reference.
    draw.polygon([(850, 0), (W, 0), (W, 198), (790, 198),
                  (824, 155), (846, 91)], fill=YELLOW)
    slogan = ["Your Daily Dose", "of Knowledge,", "Your Step Towards", "Success!"]
    sy = 38
    for line in slogan:
        f = en(16)
        tw = draw.textlength(line, font=f)
        draw.text((965 - tw / 2, sy), line, font=f, fill=INK)
        sy += 32
    draw.line((870, 174, 1035, 163), fill=INK, width=4)



VISUAL_STOPWORDS = {
    "which", "what", "when", "where", "who", "whom", "whose", "why", "how",
    "the", "and", "for", "from", "with", "into", "that", "this", "these",
    "those", "does", "did", "was", "were", "are", "is", "has", "have", "had",
    "between", "year", "years", "signed", "known", "called", "name", "under",
    "according", "following", "select", "correct", "option", "options", "institution",
    "decides", "decide", "located", "authority", "change", "procedure", "deals",
}

VISUAL_SYNONYMS = {
    "ganga": {"ganga", "ganges"},
    "ganges": {"ganga", "ganges"},
    "rbi": {"rbi", "reserve", "bank"},
    "farakka": {"farakka"},
}


def _plain_metadata(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return re.sub(r"\s+", " ", value).strip()


def _visual_terms(q):
    """Build focused Wikimedia search phrases from the question only."""
    supplied = q.get("visual_search_terms")
    if isinstance(supplied, str) and supplied.strip():
        source = supplied.strip()
    elif isinstance(supplied, list) and supplied:
        source = " ".join(map(str, supplied))
    else:
        source = str(q.get("q", ""))
    low = source.casefold()

    # Specific entity phrases outperform a long bag of generic words.
    topic_queries = [
        (("ganga water treaty", "ganges water treaty"), [
            "Farakka Barrage", "Ganges River India", "Ganga River barrage", "India Bangladesh Ganges river"]),
        (("farakka barrage",), ["Farakka Barrage", "Farakka Dam Ganges", "Farakka Barrage river"]),
        (("article 368", "constitutional amendment"), [
            "Parliament of India building", "Constitution of India book", "Indian Parliament Lok Sabha"]),
        (("reserve bank", "rbi"), ["Reserve Bank of India building", "RBI Mumbai headquarters"]),
        (("repo rate", "monetary policy committee"), [
            "Reserve Bank of India building", "Reserve Bank monetary policy India"]),
        (("india bangladesh",), ["India Bangladesh flags", "India Bangladesh border river"]),
    ]
    for needles, queries in topic_queries:
        if any(needle in low for needle in needles):
            return queries

    tokens = []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", source):
        low_token = token.casefold()
        if low_token not in VISUAL_STOPWORDS and low_token not in {x.casefold() for x in tokens}:
            tokens.append(token)
    if not tokens:
        return []
    # Search both the complete entity phrase and a shorter fallback phrase.
    return [" ".join(tokens[:5]), " ".join(tokens[:3])]



def _google_images_links(queries):
    """Create 3–5 direct Google Images searches from focused English phrases.

    These links support source review. Automated image downloads remain limited
    to license-labelled Wikimedia Commons files; Google Images is not scraped.
    """
    clean_queries = []
    for query in queries:
        query = re.sub(r"\\s+", " ", str(query)).strip()
        if query and query.casefold() not in {x.casefold() for x in clean_queries}:
            clean_queries.append(query)
    return [
        {"query": query,
         "url": "https://www.google.com/search?tbm=isch&q=" + quote_plus(query)}
        for query in clean_queries[:5]
    ]

def _visual_relevance(terms, title, description):
    title_tokens = set(re.findall(r"[a-z0-9]+", title.casefold()))
    desc_tokens = set(re.findall(r"[a-z0-9]+", description.casefold()))
    expanded = set()
    for term in terms:
        low = term.casefold()
        expanded.update(VISUAL_SYNONYMS.get(low, {low}))
    title_hits = expanded & title_tokens
    desc_hits = expanded & desc_tokens
    # A title match is more reliable than a description-only match.
    score = (2.0 * len(title_hits) + 0.45 * len(desc_hits)) / max(1, 2 * len(expanded))
    return score, title_hits


def _manual_visual_path(value):
    if not value:
        return None
    value = str(value).strip()
    candidates = [value]
    if not os.path.isabs(value):
        candidates.extend([os.path.join("visuals", os.path.basename(value)),
                           os.path.join(OUT_DIR, value)])
    return next((candidate for candidate in candidates if os.path.isfile(candidate)), None)


def fetch_wikimedia_visual(q, question_no):
    """Search several focused Commons queries, validate and cache one relevant image."""
    manual = _manual_visual_path(q.get("visual"))
    if manual:
        return manual, None

    queries = _visual_terms(q)
    if not queries:
        print(f"Q{question_no}: no useful image-search terms; using clean background.")
        return None, {
            "question_number": question_no,
            "status": "no_search_terms",
            "google_images_search_links": [],
        }

    google_links = _google_images_links(queries)
    print(f"Q{question_no}: Google Images review searches:")
    for item in google_links:
        print(f"  {item['url']}")

    os.makedirs(VISUAL_DIR, exist_ok=True)
    cache_key = hashlib.sha256(" | ".join(queries).casefold().encode("utf-8")).hexdigest()[:16]
    stem = f"q{question_no:03d}_{cache_key}"
    image_path = os.path.join(VISUAL_DIR, stem + ".jpg")
    metadata_path = os.path.join(VISUAL_DIR, stem + ".json")
    if os.path.isfile(image_path) and os.path.getsize(image_path) > 2048:
        try:
            with Image.open(image_path) as cached:
                cached.verify()
            metadata = None
            if os.path.isfile(metadata_path):
                with open(metadata_path, encoding="utf-8") as fh:
                    metadata = json.load(fh)
            if metadata is None:
                metadata = {}
            metadata.setdefault("google_images_search_links", _google_images_links(queries))
            return image_path, metadata
        except (OSError, ValueError, json.JSONDecodeError):
            for stale in (image_path, metadata_path):
                try:
                    os.remove(stale)
                except OSError:
                    pass

    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}
    candidates_by_title = {}
    for search_query in queries[:5]:
        params = {
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": search_query, "gsrnamespace": 6, "gsrlimit": 25,
            "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1400,
        }
        try:
            time.sleep(0.35)
            response = requests.get(WIKIMEDIA_API, params=params, headers=headers, timeout=(8, 20))
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            print(f"Q{question_no}: Commons query failed for '{search_query}': {exc}")
            continue

        pages = list((payload.get("query", {}).get("pages") or {}).values())
        for page in pages:
            info = (page.get("imageinfo") or [{}])[0]
            title = str(page.get("title", ""))
            ext = info.get("extmetadata") or {}
            description = _plain_metadata(ext.get("ImageDescription", {}).get("value", ""))
            # Score against the whole question's salient words, but reward an
            # exact search phrase in title/description when available.
            all_terms = [t for phrase in queries for t in re.findall(r"[A-Za-z0-9]+", phrase)]
            score, title_hits = _visual_relevance(all_terms, title, description)
            title_low = title.casefold()
            desc_low = description.casefold()
            phrase_bonus = max((0.22 if phrase.casefold() in title_low else
                                0.10 if phrase.casefold() in desc_low else 0.0)
                               for phrase in queries)
            score = min(1.0, score + phrase_bonus)
            license_name = (_plain_metadata(ext.get("LicenseShortName", {}).get("value", ""))
                            or _plain_metadata(ext.get("UsageTerms", {}).get("value", "")))
            url = info.get("thumburl") or info.get("url")
            mime = str(info.get("mime", "")).lower()
            # Reject generic results; accept either a meaningful title match or
            # a strong exact phrase in the Commons description.
            strong_phrase = any(phrase.casefold() in title_low or phrase.casefold() in desc_low
                                for phrase in queries)
            min_title_hits = 1 if len(all_terms) <= 4 else 2
            if (not url or title in USED_VISUAL_TITLES or (mime and not mime.startswith("image/"))
                    or not license_name or (len(title_hits) < min_title_hits and not strong_phrase)
                    or score < 0.16):
                continue
            old = candidates_by_title.get(title)
            item = (score, title, url, ext, description, info, license_name)
            if old is None or score > old[0]:
                candidates_by_title[title] = item

    candidates = sorted(candidates_by_title.values(), key=lambda item: item[0], reverse=True)
    for score, title, url, ext, description, info, license_name in candidates[:10]:
        try:
            download = requests.get(url, headers=headers, timeout=(8, 30), stream=True)
            download.raise_for_status()
            content_type = download.headers.get("Content-Type", "").lower()
            if content_type and not content_type.startswith("image/"):
                continue
            data = bytearray()
            for chunk in download.iter_content(64 * 1024):
                if chunk:
                    data.extend(chunk)
                if len(data) > 15 * 1024 * 1024:
                    break
            if len(data) < 2048 or len(data) > 15 * 1024 * 1024:
                continue
            from io import BytesIO
            with Image.open(BytesIO(data)) as test_image:
                test_image.verify()
            with Image.open(BytesIO(data)) as source:
                if source.width < 280 or source.height < 180:
                    continue
                source.convert("RGB").save(image_path, "JPEG", quality=93, optimize=True)

            metadata = {
                "question_number": question_no,
                "search_queries": queries,
                "google_images_search_links": google_links,
                "relevance_score": round(score, 3),
                "commons_title": title,
                "source_page": "https://commons.wikimedia.org/wiki/" + title.replace(" ", "_"),
                "original_file_url": info.get("descriptionurl", ""),
                "artist": _plain_metadata(ext.get("Artist", {}).get("value", "")),
                "credit": _plain_metadata(ext.get("Credit", {}).get("value", "")),
                "license": license_name,
                "license_url": _plain_metadata(ext.get("LicenseUrl", {}).get("value", "")),
                "description": description[:1000],
            }
            with open(metadata_path, "w", encoding="utf-8") as fh:
                json.dump(metadata, fh, ensure_ascii=False, indent=2)
            USED_VISUAL_TITLES.add(title)
            print(f"Q{question_no}: selected '{title}' (relevance {score:.2f}; {license_name}).")
            return image_path, metadata
        except (requests.RequestException, OSError, ValueError) as exc:
            print(f"Q{question_no}: image candidate failed validation; trying next ({exc}).")

    print(f"Q{question_no}: no suitable licensed image found after {len(queries)} searches; using clean background.")
    search_report = {
        "question_number": question_no,
        "status": "no_suitable_licensed_image",
        "search_queries": queries,
        "google_images_search_links": google_links,
        "note": "Links are provided for manual review; no unlicensed image was auto-downloaded.",
    }
    report_path = os.path.join(VISUAL_DIR, stem + "_search.json")
    try:
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(search_report, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        print(f"Q{question_no}: could not save search report: {exc}")
    return None, search_report


def _paste_question_visual(img, visual_path):
    """Place the topic image in a dedicated lower-right panel, away from text."""
    if not visual_path or not os.path.isfile(str(visual_path)):
        return False
    try:
        visual = Image.open(visual_path).convert("RGB")
        area = (650, 630, 1060, 1035)
        target_w, target_h = area[2] - area[0], area[3] - area[1]
        # Center-crop to fill the panel; never stretch the source image.
        ratio = max(target_w / visual.width, target_h / visual.height)
        nw, nh = int(visual.width * ratio), int(visual.height * ratio)
        visual = visual.resize((nw, nh), Image.Resampling.LANCZOS)
        left = max(0, (nw - target_w) // 2)
        top = max(0, (nh - target_h) // 2)
        visual = visual.crop((left, top, left + target_w, top + target_h))
        mask = Image.new("L", (target_w, target_h), 0)
        md = ImageDraw.Draw(mask)
        md.rounded_rectangle((0, 0, target_w - 1, target_h - 1), radius=28, fill=255)
        img.paste(visual, (area[0], area[1]), mask)
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle(area, radius=28, outline=NAVY, width=5)
        return True
    except (OSError, ValueError) as exc:
        print(f"Warning: could not load question visual {visual_path}: {exc}")
        return False


def question_slide(q, question_no, total_questions, slide_no, total_slides, topic="General Knowledge"):
    """Render a 4:5 Daily GK Dose question slide based on the user's reference."""
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)

    # Main paper area and brand masthead.
    d.rectangle((0, 198, W, 1185), fill=PAPER)
    _draw_daily_gk_brand(d)

    # Automatic Wikimedia Commons search uses question wording only.
    # Optional JSON visual_search_terms can improve the search; answer/options are never used.
    visual_path, visual_metadata = fetch_wikimedia_visual(q, question_no)
    if visual_metadata:
        q["visual_source"] = visual_metadata
    else:
        q.pop("visual_source", None)
    has_visual = _paste_question_visual(img, visual_path)
    d = ImageDraw.Draw(img)

    # If no relevant image is available, keep the clean cream/sky treatment;
    # never substitute a random or unrelated image.
    if not has_visual:
        d.rectangle((650, 630, W, 1035), fill=(226, 239, 248))
        d.ellipse((760, 650, 1180, 1000), fill=(207, 229, 244))
        d.ellipse((850, 700, 1160, 990), fill=(190, 218, 238))
        # Subtle river-like bands provide a neutral geography-friendly texture.
        for offset in range(0, 5):
            yy = 820 + offset * 38
            d.arc((620, yy - 70, 1170, yy + 100), 190, 350,
                  fill=(154, 195, 218), width=5)

    # Quiz section ribbon.
    rounded(d, (195, 205, 885, 278), 38, YELLOW)
    section = "CURRENT AFFAIRS QUIZ"
    sf = en(43)
    sw = d.textlength(section, font=sf)
    d.text(((W - sw) / 2, 218), section, font=sf, fill=NAVY)
    d.line((20, 240, 180, 240), fill=NAVY, width=6)
    d.line((900, 240, 1060, 240), fill=NAVY, width=6)

    # Number badge, placed to the left of the question text.
    d.ellipse((42, 300, 214, 472), fill=NAVY)
    number = f"Q{question_no}"
    nf = en(57)
    nw = d.textlength(number, font=nf)
    d.text((128 - nw / 2, 345), number, font=nf, fill=YELLOW)
    # Small attention rays echo the reference image.
    d.line((28, 303, 14, 280), fill=YELLOW, width=8)
    d.line((57, 286, 48, 260), fill=YELLOW, width=8)
    d.line((89, 281, 86, 253), fill=YELLOW, width=8)

    # Question text. Exact source wording is retained; only visual wrapping changes.
    question = str(q["q"])
    qfont = text_font(question, 51)
    question_x, question_y, question_width = 245, 302, 790
    q_lines = wrap_text(d, question, qfont, question_width)
    while (len(q_lines) > 5 or len(q_lines) * int(qfont.size * 1.34) > 300) and qfont.size > 32:
        qfont = text_font(question, qfont.size - 2)
        q_lines = wrap_text(d, question, qfont, question_width)
    line_h = int(qfont.size * 1.34)
    question_bottom = draw_question_text(
        d, question, qfont, question_x, question_y,
        question_width, line_h, q.get("highlight_keywords", [])
    )

    # MCQ cards are uniform, outlined navy, cream-white and left aligned.
    options = q["options"]
    opt_x, opt_w = 55, 560
    opt_size = 47
    while opt_size > 29:
        wrapped = [wrap_text(d, str(opt), text_font(opt, opt_size), opt_w - 145)
                   for opt in options]
        heights = [max(88, len(lines) * int(opt_size * 1.28) + 28) for lines in wrapped]
        total_h = sum(heights) + 14 * 3
        if question_bottom + 18 + total_h <= 1035:
            break
        opt_size -= 2
    y = max(610, question_bottom + 22)
    # If a long question leaves less room, reduce option typography uniformly.
    if y + total_h > 1038:
        opt_size = max(25, opt_size - 4)
        wrapped = [wrap_text(d, str(opt), text_font(opt, opt_size), opt_w - 145) for opt in options]
        heights = [max(78, len(lines) * int(opt_size * 1.25) + 24) for lines in wrapped]

    for letter, option, lines, box_h in zip("ABCD", options, wrapped, heights):
        rounded(d, (opt_x, y, opt_x + opt_w, y + box_h), 44,
                (255, 254, 248), outline=NAVY, width=4)
        cy = y + box_h // 2
        d.ellipse((opt_x + 35, cy - 31, opt_x + 97, cy + 31), fill=NAVY)
        lf = en(37)
        lw = d.textlength(letter, font=lf)
        d.text((opt_x + 66 - lw / 2, cy - 24), letter, font=lf, fill=YELLOW)
        ofont = text_font(option, opt_size)
        line_h = int(opt_size * 1.25)
        ty = y + max(10, (box_h - len(lines) * line_h) // 2)
        for line in lines:
            d.text((opt_x + 125, ty), line, font=ofont, fill=NAVY)
            ty += line_h
        y += box_h + 14

    # Bright engagement strip.
    rounded(d, (32, 1050, 720, 1168), 58, YELLOW)
    # Lightbulb icon.
    d.ellipse((85, 1070, 160, 1145), outline=NAVY, width=6)
    d.arc((98, 1080, 147, 1134), 200, 340, fill=NAVY, width=5)
    d.line((109, 1144, 136, 1144), fill=NAVY, width=5)
    d.line((111, 1153, 134, 1153), fill=NAVY, width=5)
    footer = ("ఆలోచించి సమాధానం చెప్పండి!" if is_telugu(question)
              else "सोचें और जवाब दें!" if any("\u0900" <= ch <= "\u097f" for ch in question)
              else "Think & Answer!")
    ff = text_font(footer, 43)
    fw = d.textlength(footer, font=ff)
    d.text((195, 1081), footer, font=ff, fill=NAVY)
    d.line((198, 1144, min(675, 198 + fw - 15), 1144), fill=NAVY, width=5)

    # Navy engagement footer with clear save/share/follow cues.
    d.polygon([(0, 1195), (260, 1170), (520, 1210), (780, 1178),
               (W, 1138), (W, H), (0, H)], fill=NAVY)
    d.line((0, 1204, 300, 1180, 520, 1220, 790, 1188, W, 1150),
           fill=YELLOW, width=7)
    # Save icon (bookmark outline).
    d.line((32, 1260, 32, 1320, 58, 1300, 84, 1320, 84, 1260, 32, 1260),
           fill=WHITE, width=5)
    d.text((98, 1250), "Save", font=en(25), fill=WHITE)
    d.text((98, 1284), "for Revision", font=en(20), fill=WHITE)
    d.line((225, 1245, 225, 1330), fill=YELLOW, width=3)
    # Share paper-plane icon.
    d.polygon([(250, 1277), (300, 1250), (288, 1310), (274, 1287), (250, 1277)],
              outline=WHITE, fill=None)
    d.line((274, 1287, 300, 1250), fill=WHITE, width=3)
    d.text((315, 1250), "Share", font=en(25), fill=WHITE)
    d.text((315, 1284), "with Friends", font=en(20), fill=WHITE)
    d.line((450, 1245, 450, 1330), fill=YELLOW, width=3)
    # Follow/person icon.
    d.ellipse((480, 1250, 510, 1280), fill=WHITE)
    d.arc((470, 1275, 520, 1325), 180, 360, fill=WHITE, width=8)
    d.text((530, 1250), "Follow", font=en(25), fill=WHITE)
    d.text((530, 1284), "@dailygkjunction", font=en(19), fill=WHITE)
    # Brush-like challenge panel on the right.
    d.polygon([(760, 1240), (1065, 1217), (1040, 1324), (770, 1340),
               (790, 1300), (750, 1280)], fill=YELLOW)
    challenge = "Challenge Yourself!"
    cf = en(19)
    cw = d.textlength(challenge, font=cf)
    d.text((910 - cw / 2, 1270), challenge, font=cf, fill=NAVY)
    d.line((820, 1310, 1000, 1295), fill=NAVY, width=4)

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



def _topic_kind(text):
    t = str(text).casefold()
    rules = [
        ("international", ("india-bangladesh", "international", "bilateral", "treaty", "diplomatic", "foreign affairs", "united nations", "g20", "country relations")),
        ("polity", ("constitution", "article ", "parliament", "supreme court", "president", "governor", "amendment", "bill", "legislature", "state name")),
        ("geography", ("river", "mountain", "barrage", "geography", "ganga", "map", "climate", "monsoon", "border")),
        ("economy", ("rbi", "repo", "bank", "economy", "inflation", "currency", "gdp", "monetary", "finance", "tax")),
        ("science", ("science", "technology", "space", "isro", "satellite", "research", "ai", "artificial intelligence", "mission")),
        ("environment", ("environment", "forest", "wildlife", "climate", "ecology", "biodiversity", "pollution")),
        ("defence", ("defence", "defense", "military", "navy", "army", "air force", "missile", "security")),
        ("history", ("history", "historical", "freedom", "dynasty", "empire", "ancient", "medieval")),
    ]
    for kind, words in rules:
        if any(word in t for word in words):
            return kind
    return "general"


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
        swipe = "👉 అన్ని slides swipe చేసి ఈరోజు quiz challenge పూర్తి చేయండి!"
        ctas = "💬 మీ స్కోర్‌ను కామెంట్ చేయండి.\n📌 రివిజన్ కోసం సేవ్ చేసుకోండి.\n📤 మీ study partners‌తో షేర్ చేయండి.\n➕ మరిన్ని quizzes కోసం @dailygkjunction ను Follow చేయండి."
        tags = ["#DailyGK", "#TeluguGK", "#TeluguQuiz", "#CompetitiveExams", "#APPSC", "#TSPSC", "#GKQuiz"]
    elif lang == "hi":
        hook = f"🧠 {topic} पर आपकी तैयारी कितनी मजबूत है? क्विज़ में आज़माएँ!"
        intro = f"इस क्विज़ के साथ अपनी सामान्य ज्ञान की तैयारी दोहराएँ।"
        swipe = "👉 सभी स्लाइड्स स्वाइप करें और आज का क्विज़ पूरा करें!"
        ctas = "💬 अपना स्कोर कमेंट करें।\n📌 रिविज़न के लिए सेव करें।\n📤 अपने स्टडी पार्टनर्स के साथ शेयर करें।\n➕ ऐसे क्विज़ के लिए @dailygkjunction को फॉलो करें।"
        tags = ["#DailyGK", "#HindiGK", "#GKQuiz", "#CompetitiveExams", "#UPSC", "#SSC", "#SamanyaGyan"]
    elif lang == "multi":
        hook = f"🧠 TEST YOUR KNOWLEDGE | మీ జ్ఞానాన్ని పరీక్షించుకోండి!"
        intro = f"{topic}పై మీ అవగాహనను ఈ quiz ద్వారా పరీక్షించుకోండి."
        swipe = "👉 Swipe through all slides and take today’s quiz challenge!"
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
        swipe = "👉 Swipe through all slides and take today’s quiz challenge!"
        ctas = "💬 Comment your score.\n📌 Save this quiz for revision.\n📤 Share it with your study partners.\n➕ Follow @dailygkjunction for more quizzes."
        tags = ["#DailyGK", "#GKQuiz", "#GeneralKnowledge", "#CompetitiveExams", "#UPSC", "#SSC", "#CurrentAffairs"]

    caption = f"{hook}\n\n{intro}\n{swipe}{exam_line}{part_line}\n\n{ctas}"
    # Keep attribution with the published carousel for Creative Commons images.
    credits = []
    start = int(batch.get("question_start", 1)) - 1
    end = int(batch.get("question_end", len(quiz.get("questions", []))))
    for question in quiz.get("questions", [])[start:end]:
        source = question.get("visual_source") or {}
        if not source:
            continue
        title = str(source.get("commons_title") or "Wikimedia Commons image")
        artist = str(source.get("artist") or source.get("credit") or "")
        license_name = str(source.get("license") or "").strip()
        source_url = str(source.get("source_page") or "").strip()
        credit = " — ".join(part for part in (artist, "Wikimedia Commons", license_name) if part)
        line = f"{title}: {credit}" if credit else title
        if source_url:
            line += f" | {source_url}"
        if line not in credits:
            credits.append(line)
    if credits:
        caption += "\n\nImage credits: " + "\n".join(credits)
    custom_tags = quiz.get("hashtags") or []
    tags = list(dict.fromkeys([*custom_tags, *topic_tags, *tags]))[:8]
    caption += "\n\n" + " ".join(tags)
    if len(caption) > INSTAGRAM_CAPTION_LIMIT:
        raise ValueError(f"Generated caption is {len(caption)} characters; Instagram limit is {INSTAGRAM_CAPTION_LIMIT}.")
    return caption


def batches(items, quiz=None, size=7):
    return [items[i:i + size] for i in range(0, len(items), size)]



def render_slides(quiz):
    """Render batches of up to seven question slides plus one answer slide."""
    os.makedirs(OUT_DIR, exist_ok=True)
    qs = quiz["questions"]
    groups = batches(qs, quiz, 7)
    all_batches = []
    total_parts = len(groups)
    global_question_number = 1

    for part_index, group in enumerate(groups, 1):
        total_slides = len(group) + 1  # questions + answers; no cover page
        names = []
        for local_index, q in enumerate(group, 1):
            name = f"part{part_index:02d}_q{global_question_number:03d}.jpg"
            question_slide(
                q, global_question_number, len(qs), local_index, total_slides,
                quiz.get("topic", "General Knowledge")
            ).save(os.path.join(OUT_DIR, name), "JPEG", quality=94, optimize=True)
            names.append(name)
            global_question_number += 1

        question_start = sum(len(g) for g in groups[:part_index - 1]) + 1
        answer_name = f"part{part_index:02d}_answers.jpg"
        answers_slide(
            group, question_start, part_index, total_parts, len(group) + 1, total_slides
        ).save(os.path.join(OUT_DIR, answer_name), "JPEG", quality=94, optimize=True)
        names.append(answer_name)
        all_batches.append({
            "part": part_index,
            "question_start": question_start,
            "question_end": question_start + len(group) - 1,
            "slides": names,
        })

    return all_batches


def cmd_generate():
    USED_VISUAL_TITLES.clear()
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

    # Remove stale slide images from an earlier run for the same date so a
    # smaller replacement quiz cannot leave old carousel assets in the repo.
    os.makedirs(OUT_DIR, exist_ok=True)
    for stale_path in glob.glob(os.path.join(OUT_DIR, "part*_*.jpg")):
        try:
            os.remove(stale_path)
        except OSError as exc:
            raise RuntimeError(f"Could not remove stale slide {stale_path}: {exc}")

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
            "slides": [f"part{part_index:02d}_q{i:03d}.jpg" for i in range(question_start, question_end + 1)] +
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
