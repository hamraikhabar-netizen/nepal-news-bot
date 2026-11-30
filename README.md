# Nepali News Video Bot

Automatic top-10 news video (Onlinekhabar + Setopati, last 8 hours, photo required) -> YouTube.
Runs on GitHub Actions at 07:00, 14:00 and 19:00 Nepal time.

## Setup
1. Put your files in `assets/`: `logo.png` (transparent PNG) and `bg.mp3` (background music).
   Optional: `assets/font.ttf` (Devanagari font) if you do not want the default Noto font.
2. Repo -> Settings -> Secrets and variables -> Actions -> add:
   - `GEMINI_API_KEY` (from aistudio.google.com)
   - `YT_CLIENT_ID`, `YT_CLIENT_SECRET` (Google Cloud -> YouTube Data API v3 -> OAuth client "Desktop app")
   - `YT_REFRESH_TOKEN` (run `python get_refresh_token.py` once on your computer)
3. Actions tab -> "News Video" -> Run workflow (test). Video/thumbnail also saved as artifact `output`.

## Notes
- Model names are in env `GEMINI_TEXT_MODEL` / `GEMINI_TTS_MODEL` (default gemini-3.8-flash / gemini-3.8-flash-tts). Voice: Charon.
- News without a photo is skipped. Photo edges (bottom/sides) are cropped to remove site logos/watermarks.
- No Pixabay or stock photos are used.
- New YouTube API projects may upload as private until the project passes Google's audit.
