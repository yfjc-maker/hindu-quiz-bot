# డైలీ తెలుగు క్విజ్ బాట్

రోజూ ఉదయం 7:00 IST కి: The Hindu RSS వార్తలు -> Claude తో తెలుగు క్విజ్ -> స్లైడ్ ఇమేజ్‌లు -> Instagram కరోసెల్ + Facebook Page పోస్ట్.

## సెటప్ (ఒక్కసారి)
1. GitHub లో **Public** repo క్రియేట్ చేసి ఈ ఫైళ్లన్నీ అప్‌లోడ్ చేయండి.
   (Instagram ఇమేజ్‌లను raw.githubusercontent.com పబ్లిక్ లింక్ నుంచే తీసుకుంటుంది, అందుకే Public.)
2. Repo -> Settings -> Secrets and variables -> Actions -> New repository secret:
   - `ANTHROPIC_API_KEY`  (console.anthropic.com నుంచి)
   - `IG_USER_ID`         (Instagram Business/Creator account ID)
   - `FB_PAGE_ID`         (Facebook Page ID)
   - `FB_PAGE_TOKEN`      (Page access token, never-expiring)
3. Repo -> Settings -> Actions -> General -> Workflow permissions -> **Read and write** ఎంచుకోండి.
4. Actions ట్యాబ్ -> "Daily Telugu Quiz" -> **Run workflow** తో ఒకసారి టెస్ట్ చేయండి.

## Page token ఎలా తీసుకోవాలి
1. Graph API Explorer లో మీ App సెలెక్ట్ చేసి, permissions ఇచ్చి User token తీసుకోండి:
   `instagram_basic, instagram_content_publish, pages_show_list, pages_manage_posts, pages_read_engagement, business_management`
2. ఆ User token ని long-lived token గా మార్చండి:
   `GET /oauth/access_token?grant_type=fb_exchange_token&client_id=APP_ID&client_secret=APP_SECRET&fb_exchange_token=SHORT_TOKEN`
3. ఆ long-lived user token తో `GET /me/accounts` కాల్ చేయండి. మీ Page కి వచ్చే `access_token` (Page token) ఎప్పటికీ expire కాదు. అదే `FB_PAGE_TOKEN`. అదే రెస్పాన్స్‌లో Page `id` కూడా ఉంటుంది (`FB_PAGE_ID`).
4. Instagram ID కోసం: `GET /{PAGE_ID}?fields=instagram_business_account` -> వచ్చిన `id` ని `IG_USER_ID` గా వాడండి.

## లోకల్ టెస్ట్ (పోస్ట్ చేయకుండా)
```
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...
python quiz_bot.py generate
```
`public_images/<తేదీ>/` ఫోల్డర్‌లో ఇమేజ్‌లు చూసుకోండి. Telugu ఫాంట్ (Noto Sans Telugu) సిస్టమ్‌లో ఉండాలి.

## సెట్టింగ్‌లు
- ప్రశ్నల సంఖ్య: workflow లో env `NUM_QUESTIONS` (3-8, డిఫాల్ట్ 5).
- సమయం మార్చడానికి: workflow లో `cron` (UTC లో ఉంటుంది; IST = UTC + 5:30).
- మోడల్: env `CLAUDE_MODEL` (డిఫాల్ట్ claude-sonnet-5-5).

## గమనికలు
- వార్తల హెడ్‌లైన్లు + చిన్న సారాంశాలు మాత్రమే RSS నుంచి తీసుకుంటాం. పూర్తి ఆర్టికల్స్ స్క్రాప్ చేయం, ప్రశ్నలు Claude సొంత మాటల్లో ఉంటాయి.
- AI తప్పులు చేయొచ్చు. మొదటి కొన్ని రోజులు పోస్ట్ చేసే ముందు `generate` మాత్రమే నడిపి ప్రశ్నలు చెక్ చేయండి.
- Long-lived tokens ని ఎవరితోనూ షేర్ చేయకండి, repo లో కోడ్‌లో రాయకండి. Secrets లోనే ఉంచండి.
- రోజూ ఇమేజ్‌లు repo లో పేరుకుంటాయి (రోజుకు ~1-2 MB). అప్పుడప్పుడు పాత ఫోల్డర్లు డిలీట్ చేయండి.

## API key లేకుండా (మాన్యువల్ క్విజ్ మోడ్)
- ఇక్కడ చాట్‌లో Claude తయారు చేసిన క్విజ్ JSON ని repo లో `quizzes/YYYY-MM-DD.json` గా సేవ్ చేయండి (ఉదా: `quizzes/2026-12-14.json`, నమూనా ఫైల్ ఉంది).
- ఆ తేదీ ఫైల్ ఉంటే బాట్ దాన్నే వాడి స్లైడ్‌లు చేసి పోస్ట్ చేస్తుంది. `ANTHROPIC_API_KEY` అవసరం లేదు.
- ఆ రోజు ఫైల్ లేకపోతే మరియు API key కూడా లేకపోతే రన్ ఆగిపోతుంది (తప్పుడు పోస్ట్ ఏదీ వెళ్లదు).
