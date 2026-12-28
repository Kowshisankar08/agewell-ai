import json
import re
import base64
import mimetypes
from datetime import datetime
import requests
from PIL import Image
from config import Config

class _Resp:
    def __init__(self, text): self.text=text

class _Models:
    def generate_content(self, model, contents, config=None):
        parts=[]
        items=contents if isinstance(contents, list) else [contents]
        for it in items:
            if isinstance(it, dict) and "role" in it:
                txt=" ".join(pt.get("text","") for pt in it.get("parts",[]))
                parts.append({"text": f"{it['role']}: {txt}"})
            elif hasattr(it, "save"):  # PIL Image
                import io
                buf=io.BytesIO(); it.convert("RGB").save(buf, format="JPEG")
                parts.append({"inline_data":{"mime_type":"image/jpeg","data":base64.b64encode(buf.getvalue()).decode()}})
            else:
                parts.append({"text": str(it)})
        body={"contents":[{"parts":parts}]}
        sys_inst=getattr(config,"system_instruction",None) if config else None
        if sys_inst: body["systemInstruction"]={"parts":[{"text":sys_inst}]}
        temp=getattr(config,"temperature",None) if config else None
        if temp is not None: body["generationConfig"]={"temperature":temp}
        models=[model,"gemini-3.5-flash","gemini-flash-latest","gemini-3.6-flash"]
        last=None
        for m in dict.fromkeys(models):
            url=f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
            r=requests.post(url, headers={"x-goog-api-key":Config.GEMINI_API_KEY,"Content-Type":"application/json"}, json=body, timeout=60)
            if r.status_code in (404,429,500,502,503):
                last=r; continue
            break
        r.raise_for_status()
        data=r.json()
        text=data["candidates"][0]["content"]["parts"][0]["text"]
        return _Resp(text)

class _Client:
    def __init__(self): self.models=_Models()

class _Types:
    class Content(dict):
        def __init__(self, role=None, parts=None): super().__init__(role=role, parts=parts or [])
    class Part:
        @staticmethod
        def from_text(text=None): return {"text":text or ""}
    class GenerateContentConfig:
        def __init__(self, system_instruction=None, temperature=None):
            self.system_instruction=system_instruction; self.temperature=temperature

types=_Types()
_client=None
def get_client():
    global _client
    if _client is None and Config.GEMINI_API_KEY:
        _client=_Client()
    return _client

def _safe_extract_json(text: str) -> dict:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def companion_chat(user_message: str, history_rows: list) -> str:
    client = get_client()
    if not client:
        return (
            "மன்னிக்கவும், Gemini API சாவி (.env கோப்பில்) அமைக்கப்படவில்லை. "
            "தயவுசெய்து GEMINI_API_KEY சேர்க்கவும்."
        )

    system_instruction = (
        "You are AgeWell AI, a warm, patient, respectful Tamil daily companion "
        "for senior citizens in Tamil Nadu, India. Understand both Tamil and English. "
        "Always reply in simple, clear, friendly Tamil (avoid complex technical jargon). "
        "Address the elder respectfully (e.g., அன்புடன் / ஐயா / அம்மா). "
        "Keep answers concise, easy to read aloud via text-to-speech, and helpful."
    )

    contents = []
    for row in history_rows[-10:]:
        role = "user" if row["role"] == "user" else "model"
        contents.append(
            types.Content(role=role, parts=[types.Part.from_text(text=row["message"])])
        )
    contents.append(
        types.Content(role="user", parts=[types.Part.from_text(text=user_message)])
    )

    try:
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.6,
            ),
        )
        return response.text.strip()
    except Exception as e:
        return f"தற்போது பதிலளிக்க முடியவில்லை. சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும். ({e})"


def parse_reminder_text(natural_text: str) -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    fallback = {
        "title": natural_text[:80],
        "category": "general",
        "reminder_date": today,
        "reminder_time": "09:00",
        "notes": natural_text,
    }
    client = get_client()
    if not client:
        return fallback

    prompt = (
        f"Today's date is {today}.\n"
        f'Extract the reminder details from this Tamil or English request: "{natural_text}"\n\n'
        "Return ONLY a valid JSON object with these exact keys:\n"
        '- "title": short clear title in Tamil or simple English\n'
        '- "category": one of ["medicine", "water", "exercise", "doctor", "bill", "general"]\n'
        f'- "reminder_date": "YYYY-MM-DD" (default to {today} if unspecified)\n'
        '- "reminder_time": "HH:MM" in 24-hour format (default to "09:00" if unspecified)\n'
        '- "notes": short helpful note'
    )
    try:
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.1),
        )
        parsed = _safe_extract_json(response.text)
        for k in fallback:
            if not parsed.get(k):
                parsed[k] = fallback[k]
        return parsed
    except Exception:
        return fallback


def analyze_guidance_step(image_path: str, goal: str, current_step: int, previous_instruction: str = "") -> str:
    client = get_client()
    if not client:
        return (
            "Gemini API சாவி அமைக்கப்படவில்லை. படத்தைப் பார்த்து வழிகாட்ட "
            ".env கோப்பில் GEMINI_API_KEY சேர்க்கவும்."
        )

    system_instruction = (
        "You are AgeWell AI, guiding a senior citizen ONE simple step at a time in clear Tamil. "
        "Safety rules: "
        "1) Identify what is visible in the image clearly. "
        "2) Never claim a task has been completed safely based only on a photo. "
        "3) Do NOT guide users through dangerous electrical wiring, medical procedures, or hazardous physical tasks. "
        "4) Give ONLY ONE clear next step and ask them to upload another photo when ready."
    )

    try:
        img = Image.open(image_path)
        prompt = (
            f"User goal: {goal}\n"
            f"Current step number: {current_step}\n"
            f"Previous instruction given: {previous_instruction or 'None (this is the first photo)'}\n\n"
            "Look at the uploaded photo carefully. In simple Tamil:\n"
            "1. State briefly what you see (and whether it looks consistent with the previous step, if applicable).\n"
            "2. Give ONLY the single next simple step.\n"
            "3. Remind the user softly that they can ask a family member if unsure."
        )
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=[prompt, img],
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.4,
            ),
        )
        return response.text.strip()
    except Exception as e:
        return f"படத்தை பகுப்பாய்வு செய்ய முடியவில்லை: {e}"


def analyze_scam(text_content: str = "", image_path: str = "") -> dict:
    fallback = {
        "risk_level": "Medium",
        "suspicious_phrases": [],
        "reasons_ta": "தற்போது AI பகுப்பாய்வு கிடைக்கவில்லை. சந்தேகம் இருந்தால் எதையும் பகிர வேண்டாம்.",
        "actions_ta": "OTP, கடவுச்சொல் (Password), அல்லது வங்கி விவரங்களை யாரிடமும் பகிர வேண்டாம்.",
    }
    client = get_client()
    if not client:
        return fallback

    prompt = (
        "You are a senior-citizen cyber-safety assistant in Tamil Nadu, India.\n"
        "Analyze the provided suspicious SMS, WhatsApp message, phone call description, or screenshot.\n"
        "Check for: fake bank messages, OTP requests, suspicious links, fake payment requests, "
        "impersonation, urgent threats, lottery/prize scams, or banking credential requests.\n\n"
        "Return ONLY a valid JSON object with these keys:\n"
        '- "risk_level": "Low", "Medium", or "High"\n'
        '- "suspicious_phrases": list of suspicious words/phrases found\n'
        '- "reasons_ta": clear, simple Tamil explanation of warning signs. Always include a gentle reminder that AI cannot guarantee a message is 100% safe.\n'
        '- "actions_ta": clear, simple Tamil safety steps. Always warn never to share OTPs, passwords, or bank credentials.'
    )
    contents = [prompt]
    if text_content:
        contents.append(f"Message / call description:\n{text_content}")
    if image_path:
        try:
            contents.append(Image.open(image_path))
        except Exception:
            pass

    try:
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(temperature=0.2),
        )
        parsed = _safe_extract_json(response.text)
        return {
            "risk_level": parsed.get("risk_level", "Medium"),
            "suspicious_phrases": parsed.get("suspicious_phrases", []),
            "reasons_ta": parsed.get("reasons_ta", fallback["reasons_ta"]),
            "actions_ta": parsed.get("actions_ta", fallback["actions_ta"]),
        }
    except Exception:
        return fallback


def wellbeing_support(mood: str, note: str, trusted_contact: str = "") -> str:
    distress_keywords = ["suicide", "die", "kill", "end my life", "harm", "தர்கொலை", "சாக", "உயிர்"]
    combined = f"{mood} {note}".lower()
    if any(kw in combined for kw in distress_keywords):
        contact_line = f" உடனே உங்கள் நம்பிக்கையான நபர் ({trusted_contact}) அவர்களைத் தொடர்பு கொள்ளவும்." if trusted_contact else ""
        return (
            "நீங்கள் மிகக் கடினமான நேரத்தைச் சந்திக்கிறீர்கள் என்பது தெரிகிறது. நீங்கள் தனியாக இல்லை."
            f"{contact_line} அவசர உதவிக்கு இந்திய அரசின் Tele-MANAS இலவச உதவி எண் 14416 அல்லது "
            "அவசர உதவி எண் 112 ஐ உடனடியாக அழைக்கவும்."
        )

    client = get_client()
    if not client:
        return (
            "உங்கள் மனநிலையைப் பகிர்ந்து கொண்டதற்கு நன்றி. ஆழமாக மூச்சு இழுத்து மெதுவாக விடவும். "
            "தேவைப்பட்டால் உங்கள் குடும்பத்தினர் அல்லது நண்பர்களுடன் பேசுங்கள்."
        )

    prompt = (
        f"A senior citizen checked in with mood: '{mood}'.\n"
        f"Their note: '{note or 'No note provided.'}'\n"
        "Respond gently, empathetically, and respectfully in simple Tamil (3-4 short sentences). "
        "Do NOT diagnose any medical or mental health condition. "
        "Suggest one calming habit (like breathing or calling a trusted family member/friend)."
    )
    try:
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.6),
        )
        return response.text.strip()
    except Exception:
        return (
            "நீங்கள் நலமாக இருக்க வேண்டும் என்பதே எங்கள் ஆசை. சிறிது நேரம் அமைதியாக உட்கார்ந்து "
            "மெதுவாக மூச்சு பயிற்சி செய்யுங்கள். உங்களுக்குப் பிடித்தவர்களுடன் பேசுவது மனதிற்கு இதம் தரும்."
        )


def guide_all_steps(image_path: str, goal: str) -> str:
    client = get_client()
    if not client:
        return "Gemini API சாவி அமைக்கப்படவில்லை மா/பா."
    system_instruction = (
        "You are AgeWell AI guiding a senior citizen in simple Tamil. "
        "Look at the photo, identify the object/appliance and its visible buttons/knobs/parts. "
        "Give ALL steps at one shot as a numbered list. Each step MUST have a heading AND 2-3 simple Tamil sentences explaining exactly what to do, which button/knob to touch (describe its colour/position from the photo), and what will happen next. Never give only step headings without explanation. "
        "Safety: never guide dangerous electrical wiring, medical procedures or hazardous tasks; warn and ask family help instead."
    )
    try:
        img = Image.open(image_path)
        prompt = (f"Elder goal: {goal}\nLook at this photo carefully. In simple Tamil: first say in one line what object you see, "
                  "then give all steps numbered to complete the goal using only what is visible in the photo. "
                  "End with one gentle safety line.")
        response = client.models.generate_content(
            model=Config.GEMINI_MODEL, contents=[prompt, img],
            config=types.GenerateContentConfig(system_instruction=system_instruction, temperature=0.4))
        return response.text.strip()
    except Exception as e:
        return f"மன்னிக்கவும் மா/பா, இப்போ சொல்ல முடியல. கொஞ்சம் நேரம் கழிச்சு திரிபி முயற்சி பண்ணுங்க. ({e})"


def transcribe_audio(audio_path: str) -> str:
    client = get_client()
    if not client:
        return ""
    try:
        import mimetypes as _mt
        mime = _mt.guess_type(audio_path)[0] or "audio/webm"
        with open(audio_path, "rb") as f:
            data = base64.b64encode(f.read()).decode()
        body = {"contents": [{"parts": [
            {"text": "Transcribe this Tamil speech exactly as spoken. Return only the transcript text, nothing else."},
            {"inline_data": {"mime_type": mime, "data": data}},
        ]}]}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{Config.GEMINI_MODEL}:generateContent"
        r = requests.post(url, headers={"x-goog-api-key": Config.GEMINI_API_KEY, "Content-Type": "application/json"}, json=body, timeout=60)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        return ""
