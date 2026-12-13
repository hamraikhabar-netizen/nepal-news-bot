Hamraikhabar Facebook News Video update
This package is intended for the existing repository: hamraikhabar-netizen/nepal-news-bot
Replace only:
news_bot.py
.github/workflows/news.yml
Keep your existing facebook.py, youtube.py, news.py, render.py, logo, fonts, and existing repository files.
What it does
Reads only Onlinekhabar and Setopati RSS.
Selects stories published within the previous 10 hours.
Uses the original article's og:image; no Pexels/stock-image fallback.
Skips stories if the original article image cannot be downloaded.
Up to 10 stories, ordered: National → Accident/Disaster → International → Sports.
Uses the visual style from the reference video: full-screen image, red lower-third, yellow/orange/white chevrons, diagonal navy/red wipe, subtle zoom.
Nepali narration uses the existing Edge TTS Nepali voice setting (ne-NP-HemkalaNeural).
Schedules upload to the already connected Facebook Page using the existing FB_PAGE_ID and FB_PAGE_TOKEN secrets.
Important
Keep the existing GitHub Actions secrets FB_PAGE_ID and FB_PAGE_TOKEN. Do not paste tokens into code.
Workflow retains the existing 7 AM and 7 PM Nepal-time publication slots.
A Facebook Page video is scheduled for the next slot by the Python script.
RSS/article page structure may change. If a publisher's article date or og:image is unavailable, that item is skipped.
This code has not yet been run against your live Facebook Page. Test with workflow_dispatch first.
