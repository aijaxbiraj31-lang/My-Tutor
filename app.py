import os
import re
import json
import time
import hashlib
import secrets
import asyncio
import mimetypes
import streamlit as st
from google import genai
from google.genai import types
import edge_tts

# --- Page Config ---
st.set_page_config(
    page_title="TutorAI Pro",
    page_icon="🎓",
    layout="centered",
    initial_sidebar_state="collapsed"
)

# --- Storage Setup ---
DATA_DIR = "tutor_storage"
USERS_FILE = os.path.join(DATA_DIR, "users.json")
SESSIONS_FILE = os.path.join(DATA_DIR, "sessions.json")
NOTES_BASE_DIR = os.path.join(DATA_DIR, "notes")
SESSION_DURATION = 5 * 3600  # 5 Hours in seconds

os.makedirs(NOTES_BASE_DIR, exist_ok=True)

def load_json(path):
    if os.path.exists(path):
        try:
            with open(path, "r") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f)

def hash_pin(pin):
    return hashlib.sha256(pin.strip().encode()).hexdigest()

def clean_username(u):
    return re.sub(r"[^a-zA-Z0-9_]", "", u.strip().lower())

def create_session(username):
    sessions = load_json(SESSIONS_FILE)
    token = secrets.token_urlsafe(16)
    sessions[token] = {
        "user": username,
        "expires": time.time() + SESSION_DURATION
    }
    save_json(SESSIONS_FILE, sessions)
    st.query_params["session"] = token
    st.session_state.logged_in_user = username

def check_active_session():
    if st.session_state.get("logged_in_user"):
        return st.session_state.logged_in_user
    token = st.query_params.get("session")
    if not token:
        return None
    sessions = load_json(SESSIONS_FILE)
    info = sessions.get(token)
    if info and time.time() < info.get("expires", 0):
        st.session_state.logged_in_user = info["user"]
        return info["user"]
    # Expired token cleanup
    if token in sessions:
        del sessions[token]
        save_json(SESSIONS_FILE, sessions)
    st.query_params.clear()
    return None

def logout_user():
    token = st.query_params.get("session")
    if token:
        sessions = load_json(SESSIONS_FILE)
        if token in sessions:
            del sessions[token]
            save_json(SESSIONS_FILE, sessions)
    st.query_params.clear()
    st.session_state.logged_in_user = None
    st.session_state.page = "home"
    st.rerun()

# --- Per-User Notes Storage ---
def get_user_dir(username):
    udir = os.path.join(NOTES_BASE_DIR, username)
    os.makedirs(udir, exist_ok=True)
    return udir

def load_saved_notes(username):
    udir = get_user_dir(username)
    notes = []
    for fname in sorted(os.listdir(udir)):
        fpath = os.path.join(udir, fname)
        if os.path.isfile(fpath):
            mime, _ = mimetypes.guess_type(fpath)
            if not mime:
                mime = "application/pdf" if fname.lower().endswith(".pdf") else "image/jpeg"
            with open(fpath, "rb") as f:
                notes.append({
                    "name": fname,
                    "bytes": f.read(),
                    "mime": mime
                })
    return notes

def save_files_to_disk(username, files):
    udir = get_user_dir(username)
    for f in files:
        safe_name = os.path.basename(f.name)
        fpath = os.path.join(udir, safe_name)
        with open(fpath, "wb") as out:
            out.write(f.getvalue())

def clear_all_notes(username):
    udir = get_user_dir(username)
    for fname in os.listdir(udir):
        fpath = os.path.join(udir, fname)
        if os.path.isfile(fpath):
            os.remove(fpath)

# --- Premium Font (Plus Jakarta Sans) & Clean Mobile App CSS ---
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

    #MainMenu, footer, header {visibility: hidden;}

    html, body, [class*="css"], .stApp, button, input, textarea, select {
        font-family: 'Plus Jakarta Sans', sans-serif !important;
    }

    .stApp {
        background: radial-gradient(circle at top, #17153b 0%, #0b0f19 55%, #05070d 100%);
        color: #f8fafc;
    }

    .app-header {
        text-align: center;
        padding: 12px 0 20px 0;
    }
    .app-title {
        font-size: 30px;
        font-weight: 800;
        letter-spacing: -0.5px;
        background: linear-gradient(90deg, #ffffff 0%, #a5b4fc 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin: 0;
    }
    .app-sub {
        color: #94a3b8;
        font-size: 13px;
        font-weight: 500;
        margin-top: 4px;
    }
    .status-pill {
        display: inline-block;
        margin-top: 12px;
        padding: 5px 14px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 600;
        background: rgba(99, 102, 241, 0.15);
        border: 1px solid rgba(129, 140, 248, 0.35);
        color: #c7d2fe;
    }

    div.stButton > button {
        width: 100%;
        border-radius: 16px;
        padding: 16px 20px;
        font-size: 16px;
        font-weight: 700;
        background: rgba(30, 41, 59, 0.65);
        border: 1px solid rgba(148, 163, 184, 0.2);
        color: #f8fafc;
        transition: all 0.2s ease;
        box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25);
    }
    div.stButton > button:hover {
        border-color: #818cf8;
        background: rgba(49, 46, 129, 0.55);
        transform: translateY(-2px);
    }

    div.stButton > button[kind="primary"] {
        background: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%);
        border: none;
        padding: 14px 20px;
        box-shadow: 0 6px 20px rgba(99, 102, 241, 0.4);
    }

    .answer-card {
        background: rgba(15, 23, 42, 0.85);
        border: 1px solid rgba(129, 140, 248, 0.28);
        border-left: 4px solid #818cf8;
        border-radius: 16px;
        padding: 18px;
        margin-top: 14px;
        line-height: 1.65;
        font-size: 15px;
    }

    .page-title {
        font-size: 22px;
        font-weight: 800;
        margin: 8px 0 4px 0;
        color: #ffffff;
    }
    .page-desc {
        font-size: 13px;
        color: #94a3b8;
        margin-bottom: 16px;
    }
</style>
""", unsafe_allow_html=True)

# --- Check Login First ---
current_user = check_active_session()

if not current_user:
    st.markdown("""
    <div class="app-header">
        <div class="app-title">🎓 TutorAI Pro</div>
        <div class="app-sub">Login karein — 5 ghante tak auto-login aur personal notes storage</div>
    </div>
    """, unsafe_allow_html=True)

    auth_tab1, auth_tab2 = st.tabs(["🔑 Login", "✨ New Account"])

    with auth_tab1:
        login_user = st.text_input("Mobile Number ya Username", placeholder="Jaise: rahul123", key="l_user")
        login_pin = st.text_input("4-Digit PIN", type="password", placeholder="****", key="l_pin")
        if st.button("Login Karein 🚀", type="primary", key="l_btn"):
            u = clean_username(login_user)
            users = load_json(USERS_FILE)
            if not u or not login_pin.strip():
                st.warning("Username aur PIN dono dalein.")
            elif u in users and users[u] == hash_pin(login_pin):
                create_session(u)
                st.rerun()
            else:
                st.error("Galat Username ya PIN. Agar naya account hai toh 'New Account' tab mein register karein.")

    with auth_tab2:
        reg_user = st.text_input("Apna Mobile Number ya Username chunein", placeholder="Jaise: rahul123", key="r_user")
        reg_pin = st.text_input("4-Digit PIN banayein", type="password", placeholder="****", key="r_pin")
        if st.button("Account Banayein ✅", type="primary", key="r_btn"):
            u = clean_username(reg_user)
            users = load_json(USERS_FILE)
            if len(u) < 3 or len(reg_pin.strip()) < 4:
                st.warning("Username kam se kam 3 akshar aur PIN kam se kam 4 digit ka hona chahiye.")
            elif u in users:
                st.error("Ye Username pehle se bana hua hai. Login tab se login karein.")
            else:
                users[u] = hash_pin(reg_pin)
                save_json(USERS_FILE, users)
                create_session(u)
                st.success("Account ban gaya! Login ho raha hai...")
                st.rerun()

    st.stop()

# --- API Key Check ---
api_key = st.secrets.get("GEMINI_API_KEY")
if not api_key:
    st.error("API Key missing hai! Streamlit Settings > Secrets mein GEMINI_API_KEY add karein.")
    st.stop()

client = genai.Client(api_key=api_key)

# --- Smart Auto-Fallback & Auto-Retry Function ---
FALLBACK_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.0-flash"
]

def ask_gemini(contents):
    for model_name in FALLBACK_MODELS:
        for _ in range(2):
            try:
                res = client.models.generate_content(
                    model=model_name,
                    contents=contents
                )
                return res.text
            except Exception as e:
                err_str = str(e)
                if "503" in err_str or "429" in err_str or "UNAVAILABLE" in err_str:
                    time.sleep(1.5)
                    continue
                else:
                    break
    raise RuntimeError("Server abhi bahut busy hai. Kripya 5 second baad dobara try karein.")

# --- Session State Setup ---
if "page" not in st.session_state:
    st.session_state.page = "home"
if "voice_label" not in st.session_state:
    st.session_state.voice_label = "Hindi (Swara - Female)"
if "voice_on" not in st.session_state:
    st.session_state.voice_on = True

# Current user ke saved notes load honge
saved_notes = load_saved_notes(current_user)

# --- Voice Config ---
VOICE_OPTIONS = {
    "Hindi (Swara - Female)": ("hi-IN-SwaraNeural", "Hindi (Devanagari script)"),
    "Hindi (Madhur - Male)": ("hi-IN-MadhurNeural", "Hindi (Devanagari script)"),
    "Indian English (Neerja)": ("en-IN-NeerjaNeural", "Simple Indian English"),
    "Bengali (Tanishaa)": ("bn-IN-TanishaaNeural", "Bengali script"),
    "Marathi (Aarohi)": ("mr-IN-AarohiNeural", "Marathi (Devanagari script)"),
    "Gujarati (Dhwani)": ("gu-IN-DhwaniNeural", "Gujarati script"),
    "Tamil (Pallavi)": ("ta-IN-PallaviNeural", "Tamil script"),
    "Telugu (Shruti)": ("te-IN-ShrutiNeural", "Telugu script"),
    "Kannada (Sapna)": ("kn-IN-SapnaNeural", "Kannada script"),
    "Malayalam (Sobhana)": ("ml-IN-SobhanaNeural", "Malayalam script"),
}

async def _tts_async(text, voice_id):
    communicate = edge_tts.Communicate(text, voice_id)
    audio_bytes = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_bytes += chunk["data"]
    return audio_bytes

def generate_voice(text, voice_id):
    clean_text = re.sub(r"[*#_`~>\[\]()]", "", text)
    clean_text = re.sub(r"\s+", " ", clean_text).strip()[:2500]
    return asyncio.run(_tts_async(clean_text, voice_id))

def go_to(page_name):
    st.session_state.page = page_name
    st.rerun()

voice_id, target_language = VOICE_OPTIONS[st.session_state.voice_label]

# ==========================================================
# PAGE 1: CLEAN HOME SCREEN
# ==========================================================
if st.session_state.page == "home":
    notes_count = len(saved_notes)
    status_text = f"👤 {current_user} • ✅ {notes_count} Notes Saved" if notes_count > 0 else f"👤 {current_user} • 📂 Upload Notes karein"

    st.markdown(f"""
    <div class="app-header">
        <div class="app-title">🎓 TutorAI Pro</div>
        <div class="app-sub">Aapka Personal AI Home Tutor</div>
        <div class="status-pill">{status_text}</div>
    </div>
    """, unsafe_allow_html=True)

    col1, col2 = st.columns(2)
    with col1:
        if st.button("📂 Upload Notes", use_container_width=True):
            go_to("upload")
        if st.button("⚡ Daily MCQ", use_container_width=True):
            go_to("mcq")
    with col2:
        if st.button("🎓 AI Home Tutor", use_container_width=True):
            go_to("tutor")
        if st.button("✅ Answer Checker", use_container_width=True):
            go_to("checker")

    st.markdown("<br>", unsafe_allow_html=True)
    with st.expander("⚙️ Voice, Language & Account"):
        st.session_state.voice_label = st.selectbox(
            "Tutor ki Bhasha aur Awaaz",
            list(VOICE_OPTIONS.keys()),
            index=list(VOICE_OPTIONS.keys()).index(st.session_state.voice_label)
        )
        st.session_state.voice_on = st.toggle("🔊 Voice Reply On", value=st.session_state.voice_on)
        st.markdown("---")
        if st.button("🚪 Logout", use_container_width=True):
            logout_user()

# ==========================================================
# PAGE 2: UPLOAD NOTES
# ==========================================================
elif st.session_state.page == "upload":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">📂 Upload Notes</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Ek baar save kar dein—aapke account mein saare notes store rahenge.</div>', unsafe_allow_html=True)

    files = st.file_uploader(
        "Photos ya PDF select karein",
        type=["pdf", "png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True
    )

    if files:
        if st.button("Save Notes ✅", type="primary"):
            save_files_to_disk(current_user, files)
            st.success("Notes save ho gaye hain!")
            st.rerun()

    if saved_notes:
        st.write("**Saved Files:**")
        for item in saved_notes:
            st.caption(f"📄 {item['name']}")
        if st.button("Clear All Notes 🗑️"):
            clear_all_notes(current_user)
            st.rerun()

# ==========================================================
# PAGE 3: AI HOME TUTOR
# ==========================================================
elif st.session_state.page == "tutor":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">🎓 AI Home Tutor</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Upload kiye huye notes se koi bhi doubt puchein, ya poora topic samjhein.</div>', unsafe_allow_html=True)

    if not saved_notes:
        st.warning("Abhi koi notes upload nahi hain. Pehle Upload Notes mein ja kar photo/PDF add karein.")
        if st.button("📂 Upload Notes par jayein", type="primary"):
            go_to("upload")
    else:
        style = st.selectbox("Answer Format", [
            "Step-by-Step Teacher Explanation",
            "5-Mark Exam Answer (Points)",
            "2-Mark Short Answer"
        ])
        audio_q = st.audio_input("🎙️ Bol kar sawal puchein")
        text_q = st.text_area(
            "✍️ Ya yahan likhein (Khali chhodein toh poora uploaded page samjhayega)",
            placeholder="Jaise: Ye topic simple bhasha mein samjhao...",
            height=80
        )

        if st.button("Samjho 🚀", type="primary"):
            with st.spinner("AI Tutor aapke notes padh kar samjha raha hai..."):
                try:
                    contents = [types.Part.from_bytes(data=n["bytes"], mime_type=n["mime"]) for n in saved_notes]
                    if audio_q:
                        contents.append(types.Part.from_bytes(data=audio_q.getvalue(), mime_type="audio/wav"))

                    user_query = text_q.strip() if text_q.strip() else (
                        "Listen to the student's audio question and answer it." if audio_q
                        else "Explain the entire uploaded notes/page step-by-step like a home tutor so the student understands everything clearly."
                    )

                    prompt = f"""
                    You are a warm, expert Indian Home Tutor teaching a student directly from their uploaded notes/book pages.
                    STRICT RULE: Base your explanation and answers ONLY on the uploaded notes/data. Do not add outside syllabus topics. If the student asks something that is not in the uploaded notes, politely tell them in {target_language} that this topic is not in their uploaded notes.
                    LANGUAGE: Write the entire response in {target_language} so it sounds natural when spoken aloud.
                    FORMAT: {style}.
                    STUDENT REQUEST: {user_query}
                    """
                    contents.append(prompt)
                    ans = ask_gemini(contents)

                    if st.session_state.voice_on:
                        try:
                            st.audio(generate_voice(ans, voice_id), format="audio/mp3")
                        except Exception:
                            pass
                    st.markdown(f'<div class="answer-card">{ans}</div>', unsafe_allow_html=True)
                except Exception as e:
                    st.warning(str(e))

# ==========================================================
# PAGE 4: DAILY MCQ
# ==========================================================
elif st.session_state.page == "mcq":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">⚡ Daily MCQ Practice</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Apne notes se turant exam-level MCQs banayein.</div>', unsafe_allow_html=True)

    if not saved_notes:
        st.warning("Pehle Upload Notes mein ja kar apni book ya notes upload karein.")
        if st.button("📂 Upload Notes par jayein", type="primary"):
            go_to("upload")
    else:
        num_q = st.select_slider("Kitne MCQs chahiye?", options=[5, 10, 15], value=5)
        if st.button("MCQs Banao ⚡", type="primary"):
            with st.spinner("Aapke notes se important MCQs ban rahe hain..."):
                try:
                    contents = [types.Part.from_bytes(data=n["bytes"], mime_type=n["mime"]) for n in saved_notes]
                    prompt = f"""
                    Create {num_q} important exam-level Multiple Choice Questions (MCQs) strictly from the uploaded notes.
                    Write in {target_language}. Give 4 options (A, B, C, D) for each question, and put the Answer Key at the very bottom.
                    """
                    contents.append(prompt)
                    ans = ask_gemini(contents)
                    st.markdown(f'<div class="answer-card">{ans}</div>', unsafe_allow_html=True)
                except Exception as e:
                    st.warning(str(e))

# ==========================================================
# PAGE 5: ANSWER CHECKER
# ==========================================================
elif st.session_state.page == "checker":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">✅ Answer-Sheet Checker</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Copy mein likhe answer ki photo dalein—AI marks aur galtiyan batayega.</div>', unsafe_allow_html=True)

    ans_photo = st.file_uploader("📸 Answer ki Photo Upload Karein", type=["png", "jpg", "jpeg", "webp"])
    max_marks = st.select_slider("Total Marks", options=[2, 3, 5, 10], value=5)

    if st.button("Copy Check Karwao ✅", type="primary"):
        if not ans_photo:
            st.warning("Pehle answer sheet ki photo upload karein.")
        else:
            with st.spinner("Teacher aapki copy check kar rahe hain..."):
                try:
                    mime = ans_photo.type or "image/jpeg"
                    prompt = f"""
                    You are a strict but helpful Indian board exam teacher checking this handwritten answer.
                    Write feedback in {target_language}:
                    1. Marks out of {max_marks} clearly at the top.
                    2. Good points.
                    3. Exact mistakes or missing keywords/diagrams.
                    4. Short improved answer for full marks.
                    """
                    fb = ask_gemini([types.Part.from_bytes(data=ans_photo.getvalue(), mime_type=mime), prompt])
                    if st.session_state.voice_on:
                        try:
                            st.audio(generate_voice(fb, voice_id), format="audio/mp3")
                        except Exception:
                            pass
                    st.markdown(f'<div class="answer-card">{fb}</div>', unsafe_allow_html=True)
                except Exception as e:
                    st.warning(str(e))
   
