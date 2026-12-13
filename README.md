Ron News Reels — Setopati + Onlinekhabar
This workflow builds a 16:9 Nepali news video in the visual style of the supplied reference:
full-screen original article photographs
red lower-third headline strap
yellow/white chevrons
gentle zoom motion and cross-fade transitions
Nepali male narration
story order: National → Accidents/Disasters → International → Sports
News selection
Only Setopati and Onlinekhabar RSS feeds are used.
Only stories published in the previous 10 hours are eligible.
The original article page's Open Graph photo is used; items without a usable photo are skipped.
Up to 10 stories are included.
Gemini free-tier is optional for short narration. If it is unavailable, the program uses the RSS excerpt/headline.
Edge TTS (ne-NP-SagarNeural) provides the Nepali narration.
GitHub Secrets
Repository → Settings → Secrets and variables → Actions → New repository secret:
YT_CLIENT_ID
YT_CLIENT_SECRET
YT_REFRESH_TOKEN
GEMINI_API_KEY (optional; use only a free-tier key)
The YouTube upload uses the existing OAuth refresh token. UPLOAD_PRIVACY can be set as a repository variable; default is private.
Install
Replace main.py, requirements.txt, and .github/workflows/reels.yml with the files in this package. Then run: Actions → Ron News Reels - Daily News Video → Run workflow.
Scheduled upload: daily at 7:00 PM Nepal time.
Important
YouTube API quota and Gemini free-tier availability are controlled by Google and can change. No paid API or paid hosting is configured here.
Publisher RSS/article HTML can change, so an article may be skipped if its date or image cannot be read.
The video is uploaded as Private by default. Change UPLOAD_PRIVACY only when ready to publish publicly.
