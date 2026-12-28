# AgeWell AI — Complete Ready-to-Run Project
**Tagline:** Remind. Protect. Calm. Guide.

Intelligent Daily Companion for Senior Citizens built with Python, Flask, SQLite, and the official Google Gen AI SDK (`google-genai`).

## Features Included
1. **Tamil Voice Companion** (`/companion`) — Bilingual Tamil/English chat with speech-to-text & text-to-speech.
2. **Intelligent Daily Reminders** (`/reminders`) — Natural-language AI parsing + SQLite scheduling + browser notifications.
3. **Step-by-Step Photo Guidance** (`/guidance`) — Upload photos and receive one simple Tamil instruction at a time.
4. **Scam Message & Call Protection** (`/scam-check`) — Analyze SMS, WhatsApp messages, screenshots, and call descriptions.
5. **Emotional Wellbeing Support** (`/wellbeing`) — Daily mood check-in, guided breathing, supportive replies, crisis safety numbers.
6. **Connect with Friends** (`/friends`) — Senior profiles, interests, and friend connection requests.

## How to Run
1. Extract `agewell_ai_complete.zip` and open a terminal inside `agewell_ai/`.
2. Create and activate a virtual environment:
   ```bash
   python -m venv venv
   venv\Scripts\activate      # Windows
   source venv/bin/activate    # macOS / Linux
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env` and add your `GEMINI_API_KEY`.
5. Run the app (SQLite database initializes automatically):
   ```bash
   python app.py
   ```
6. Open `http://127.0.0.1:5000` in your browser.
