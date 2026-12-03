import io
import re
import time
import hashlib
import secrets
import asyncio
import requests
import streamlit as st
from pypdf import PdfReader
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

# --- Secrets Check ---
GEMINI_KEY = st.secrets.get("GEMINI_API_KEY")
SUPABASE_URL = st.secrets.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = st.secrets.get("SUPABASE_KEY")

if not GEMINI_KEY or not SUPABASE_URL or not SUPABASE_KEY:
    st.error("Secrets missing hain! Streamlit Settings > Secrets mein GEMINI_API_KEY, SUPABASE_URL, aur SUPABASE_KEY teeno add karein.")
    st.stop()

client = genai.Client(api_key=GEMINI_KEY)
SESSION_DURATION = 5 * 3600  # 5 Hours

# --- Supabase Fast REST Helper ---
SB_HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

def sb_get(table, params):
    r = requests.get(f"{SUPABASE_URL}/rest/v1/{table}", headers=SB_HEADERS, params=params, timeout=15)
    return r.json() if r.status_code == 200 else []

def sb_post(table, payload):
    r = requests.post(f"{SUPABASE_URL}/rest/v1/{table}", headers=SB_HEADERS, json=payload, timeout=30)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Database Save Error ({r.status_code}): {r.text[:200]}")
    return True

def sb_delete(table, params):
    r = requests.delete(f"{SUPABASE_URL}/rest/v1/{table}", headers=SB_HEADERS, params=params, timeout=15)
    return r.status_code in (200, 204)

# --- Auth & 5-Hour Session ---
def hash_pin(pin):
    return hashlib.sha256(pin.strip().encode()).hexdigest()

def clean_username(u):
    return re.sub(r"[^a-zA-Z0-9_]", "", u.strip().lower())

def create_session(username):
    token = secrets.token_urlsafe(16)
    sb_post("sessions", {
        "token": token,
        "username": username,
        "expires_at": time.time() + SESSION_DURATION
    })
    st.query_params["session"] = token
    st.session_state.logged_in_user = username

def check_active_session():
    if st.session_state.get("logged_in_user"):
        return st.session_state.logged_in_user
    token = st.query_params.get("session")
    if not token:
        return None
    rows = sb_get("sessions", {"token": f"eq.{token}", "select": "*"})
    if rows and time.time() < rows[0].get("expires_at", 0):
        st.session_state.logged_in_user = rows[0]["username"]
        return rows[0]["username"]
    if rows:
        sb_delete("sessions", {"token": f"eq.{token}"})
    st.query_params.clear()
    return None

def logout_user():
    token = st.query_params.get("session")
    if token:
        sb_delete("sessions", {"token": f"eq.{token}"})
    st.query_params.clear()
    st.session_state.logged_in_user = None
    st.session_state.page = "home"
    st.rerun()

# --- Smart Auto-Fallback Gemini Call (Consistent Output: temperature=0.0) ---
FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-2.0-flash"
]

def ask_gemini(contents):
    for model_name in FALLBACK_MODELS:
        for _ in range(2):
            try:
                res = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(temperature=0.0)
                )
                return res.text
            except Exception as e:
                err = str(e)
                if "503" in err or "429" in err or "UNAVAILABLE" in err:
                    time.sleep(1.2)
                    continue
                break
    raise RuntimeError("Server abhi busy hai. Kripya 5 second baad try karein.")

# --- Fast Indexing & Search ---
def split_chunks(text, chunk_size=1200):
    text = re.sub(r"\s+", " ", text).strip()
    return [text[i:i+chunk_size] for i in range(0, len(text), chunk_size) if text[i:i+chunk_size].strip()]

def extract_and_store_file(username, uploaded_file):
    fname = uploaded_file.name
    fbytes = uploaded_file.getvalue()
    extracted_text = ""

    if fname.lower().endswith(".pdf"):
        try:
            reader = PdfReader(io.BytesIO(fbytes))
            pages_txt = [p.extract_text() or "" for p in reader.pages]
            extracted_text = "\n".join(pages_txt).strip()
        except Exception:
            extracted_text = ""

    if len(extracted_text) < 40:
        mime = uploaded_file.type or ("application/pdf" if fname.lower().endswith(".pdf") else "image/jpeg")
        ocr_prompt = "Extract ALL text, headings, formulas, and key diagram labels from this page accurately. Return only the extracted study text."
        extracted_text = ask_gemini([types.Part.from_bytes(data=fbytes, mime_type=mime), ocr_prompt])

    extracted_text = extracted_text.replace("\x00", "")
    chunks = split_chunks(extracted_text)
    if not chunks:
        raise RuntimeError(f"'{fname}' se koi text read nahi ho paya.")

    rows = [{"username": username, "book_name": fname, "page_text": c} for c in chunks]
    for i in range(0, len(rows), 25):
        sb_post("book_chunks", rows[i:i+25])
    return len(rows)

def get_user_books(username):
    rows = sb_get("book_chunks", {"username": f"eq.{username}", "select": "book_name"})
    return sorted(list({r["book_name"] for r in rows}))

def search_relevant_chunks(username, query, top_k=5):
    rows = sb_get("book_chunks", {"username": f"eq.{username}", "select": "book_name,page_text"})
    if not rows:
        return []
    if not query.strip():
        return rows[:top_k]

    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    scored = []
    for r in rows:
        txt_lower = (r["book_name"] + " " + r["page_text"]).lower()
        score = sum(txt_lower.count(w) for w in words)
        scored.append((score, r))

    scored.sort(key=lambda x: x[0], reverse=True)
    best = [r for s, r in scored[:top_k] if s > 0]
    return best if best else rows[:top_k]

# --- Voice Config (Fast, Engaging + Skip Hindi Before English Brackets) ---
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
    communicate = edge_tts.Communicate(text, voice_id, rate="+18%", pitch="+2Hz")
    audio_bytes = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_bytes += chunk["data"]
    return audio_bytes

def generate_voice(text, voice_id):
    def replace_hindi_before_english(match):
        before_text = match.group(1)
        eng_text = match.group(2).strip()
        eng_word_count = len(eng_text.split())
        words = before_text.split()
        kept_words = words[:-eng_word_count] if len(words) >= eng_word_count else []
        prefix = (" ".join(kept_words) + " ") if kept_words else ""
        return prefix + eng_text

    while re.search(r"([^\n()]+?)\s*\(([A-Za-z0-9][A-Za-z0-9\s\-\/]*)\)", text):
        text = re.sub(
            r"([^\n()]+?)\s*\(([A-Za-z0-9][A-Za-z0-9\s\-\/]*)\)",
            replace_hindi_before_english,
            text,
            count=1
        )

    clean_text = re.sub(r"[*#_`~>\[\]()]", "", text)
    clean_text = re.sub(r"\s+", " ", clean_text).strip()[:2500]
    return asyncio.run(_tts_async(clean_text, voice_id))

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

    .app-header { text-align: center; padding: 12px 0 20px 0; }
    .app-title {
        font-size: 30px; font-weight: 800; letter-spacing: -0.5px;
        background: linear-gradient(90deg, #ffffff 0%, #a5b4fc 100%);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent; margin: 0;
    }
    .app-sub { color: #94a3b8; font-size: 13px; font-weight: 500; margin-top: 4px; }
    .status-pill {
        display: inline-block; margin-top: 12px; padding: 5px 14px; border-radius: 999px;
        font-size: 12px; font-weight: 600; background: rgba(99, 102, 241, 0.15);
        border: 1px solid rgba(129, 140, 248, 0.35); color: #c7d2fe;
    }

    div.stButton > button {
        width: 100%; border-radius: 16px; padding: 16px 20px; font-size: 16px; font-weight: 700;
        background: rgba(30, 41, 59, 0.65); border: 1px solid rgba(148, 163, 184, 0.2);
        color: #f8fafc; transition: all 0.2s ease; box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25);
    }
    div.stButton > button:hover {
        border-color: #818cf8; background: rgba(49, 46, 129, 0.55); transform: translateY(-2px);
    }
    div.stButton > button[kind="primary"] {
        background: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%);
        border: none; padding: 14px 20px; box-shadow: 0 6px 20px rgba(99, 102, 241, 0.4);
    }
    .answer-card {
        background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(129, 140, 248, 0.28);
        border-left: 4px solid #818cf8; border-radius: 16px; padding: 18px;
        margin-top: 14px; line-height: 1.65; font-size: 15px;
    }
    .page-title { font-size: 22px; font-weight: 800; margin: 8px 0 4px 0; color: #ffffff; }
    .page-desc { font-size: 13px; color: #94a3b8; margin-bottom: 16px; }
</style>
""", unsafe_allow_html=True)

# --- Check Login ---
current_user = check_active_session()

if not current_user:
    st.markdown("""
    <div class="app-header">
        <div class="app-title">🎓 TutorAI Pro</div>
        <div class="app-sub">Permanent Cloud Library • 5-Hour Auto-Login</div>
    </div>
    """, unsafe_allow_html=True)

    t1, t2 = st.tabs(["🔑 Login", "✨ New Account"])
    with t1:
        lu = st.text_input("Mobile Number ya Username", placeholder="Jaise: rahul123", key="lu")
        lp = st.text_input("4-Digit PIN", type="password", placeholder="****", key="lp")
        if st.button("Login Karein 🚀", type="primary", key="lb"):
            try:
                u = clean_username(lu)
                rows = sb_get("users", {"username": f"eq.{u}", "select": "*"})
                if rows and rows[0]["pin_hash"] == hash_pin(lp):
                    create_session(u)
                    st.rerun()
                else:
                    st.error("Galat Username ya PIN. Naye user hain toh 'New Account' banayein.")
            except Exception as e:
                st.error(str(e))

    with t2:
        ru = st.text_input("Apna Username / Mobile chunein", placeholder="Jaise: rahul123", key="ru")
        rp = st.text_input("4-Digit PIN banayein", type="password", placeholder="****", key="rp")
        if st.button("Account Banayein ✅", type="primary", key="rb"):
            try:
                u = clean_username(ru)
                if len(u) < 3 or len(rp.strip()) < 4:
                    st.warning("Username kam se kam 3 akshar aur PIN 4 digit ka hona chahiye.")
                elif sb_get("users", {"username": f"eq.{u}", "select": "username"}):
                    st.error("Ye Username pehle se bana hai. Login karein.")
                else:
                    sb_post("users", {"username": u, "pin_hash": hash_pin(rp)})
                    create_session(u)
                    st.rerun()
            except Exception as e:
                st.error(str(e))
    st.stop()

# --- App State ---
if "page" not in st.session_state:
    st.session_state.page = "home"
if "voice_label" not in st.session_state:
    st.session_state.voice_label = "Hindi (Swara - Female)"
if "voice_on" not in st.session_state:
    st.session_state.voice_on = True
if "last_tutor_ans" not in st.session_state:
    st.session_state.last_tutor_ans = ""
if "last_tutor_audio" not in st.session_state:
    st.session_state.last_tutor_audio = None
if "last_check_ans" not in st.session_state:
    st.session_state.last_check_ans = ""
if "last_check_audio" not in st.session_state:
    st.session_state.last_check_audio = None

def go_to(p):
    st.session_state.page = p
    st.rerun()

voice_id, target_language = VOICE_OPTIONS[st.session_state.voice_label]
user_books = get_user_books(current_user)

# ==========================================================
# PAGE 1: CLEAN HOME SCREEN
# ==========================================================
if st.session_state.page == "home":
    status_text = f"👤 {current_user} • 📚 {len(user_books)} Books Saved" if user_books else f"👤 {current_user} • 📂 Upload Books karein"
    st.markdown(f"""
    <div class="app-header">
        <div class="app-title">🎓 TutorAI Pro</div>
        <div class="app-sub">Aapki Permanent AI Study Library</div>
        <div class="status-pill">{status_text}</div>
    </div>
    """, unsafe_allow_html=True)

    c1, c2 = st.columns(2)
    with c1:
        if st.button("📂 Upload Books", use_container_width=True):
            go_to("upload")
        if st.button("⚡ Daily MCQ", use_container_width=True):
            go_to("mcq")
    with c2:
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
        st.session_state.voice_on = st.toggle("🔊 Auto Voice Reply (Hindi/Regional)", value=st.session_state.voice_on)
        st.markdown("---")
        if st.button("🚪 Logout", use_container_width=True):
            logout_user()

# ==========================================================
# PAGE 2: UPLOAD BOOKS (Permanent Cloud Indexing)
# ==========================================================
elif st.session_state.page == "upload":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">📂 Upload Books & Notes</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Ek baar upload karein—ye aapke cloud database mein hamesha save rahega.</div>', unsafe_allow_html=True)

    files = st.file_uploader("Book PDFs ya Notes ki Photos select karein", type=["pdf", "png", "jpg", "jpeg", "webp"], accept_multiple_files=True)

    if files:
        if st.button("Cloud mein Save Karein ☁️", type="primary"):
            with st.spinner("Aapki books read aur permanently save ho rahi hain..."):
                try:
                    total_chunks = 0
                    for f in files:
                        total_chunks += extract_and_store_file(current_user, f)
                    st.success(f"Done! {len(files)} file(s) ({total_chunks} parts) permanently save ho gayi hain.")
                    time.sleep(1)
                    st.rerun()
                except Exception as e:
                    st.error(f"Upload failed: {str(e)}")

    if user_books:
        st.write("**Aapki Saved Library:**")
        for b in user_books:
            st.caption(f"📘 {b}")
        if st.button("Clear All Saved Books 🗑️"):
            sb_delete("book_chunks", {"username": f"eq.{current_user}"})
            st.rerun()

# ==========================================================
# PAGE 3: AI HOME TUTOR (Consistent + Same as Uploaded Option)
# ==========================================================
elif st.session_state.page == "tutor":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">🎓 AI Home Tutor</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Apni saved library se koi bhi sawal puchein—answer aur voice turant milegi.</div>', unsafe_allow_html=True)

    if not user_books:
        st.warning("Abhi koi book saved nahi hai. Pehle Upload Books mein ja kar add karein.")
        if st.button("📂 Upload Books par jayein", type="primary"):
            go_to("upload")
    else:
        style = st.selectbox("Answer Format", [
            "Same as Uploaded (Exact Book Text)",
            "Step-by-Step Teacher Explanation",
            "5-Mark Exam Answer (Points)",
            "2-Mark Short Answer"
        ])
        audio_q = st.audio_input("🎙️ Bol kar sawal puchein")
        text_q = st.text_area("✍️ Ya yahan likhein", placeholder="Jaise: Line clearance kya h...", height=80)

        if st.button("Samjho ⚡", type="primary"):
            with st.spinner("Answer aur voice taiyar ho rahi hai..."):
                try:
                    matched = search_relevant_chunks(current_user, text_q, top_k=5)
                    context_text = "\n\n".join([f"[Book: {m['book_name']}]\n{m['page_text']}" for m in matched])

                    contents = []
                    if audio_q:
                        contents.append(types.Part.from_bytes(data=audio_q.getvalue(), mime_type="audio/wav"))

                    q_text = text_q.strip() if text_q.strip() else "Listen to the student's audio question (or give the main topic from the study material above)."

                    if style == "Same as Uploaded (Exact Book Text)":
                        prompt = f"""
                        STUDY MATERIAL FROM STUDENT'S UPLOADED BOOK:
                        {context_text}

                        STRICT INSTRUCTIONS:
                        1. Return the EXACT relevant text, headings, and bullet points from the study material above that answer the student's question.
                        2. Do NOT rewrite, summarize, translate, or change the wording. Keep it word-for-word identical to the uploaded material.
                        3. Do NOT add any greetings or intro/outro lines (no "Hello", "Namaste", "Are beta", etc.).
                        4. If the topic is missing from the study material, simply state that it is not in the uploaded notes.
                        STUDENT QUESTION: {q_text}
                        """
                    else:
                        prompt = f"""
                        You are a direct, clear Indian Home Tutor.
                        STUDY MATERIAL FROM STUDENT'S SAVED BOOKS:
                        {context_text}

                        STRICT RULE: Answer ONLY using the study material above. Do NOT add unnecessary greetings. Be consistent and stick strictly to the facts in the material. If missing, politely say so in {target_language}.
                        LANGUAGE: Write clearly in {target_language} so it sounds natural when spoken aloud.
                        FORMAT: {style}.
                        STUDENT QUESTION: {q_text}
                        """

                    contents.append(prompt)
                    ans = ask_gemini(contents)
                    st.session_state.last_tutor_ans = ans

                    if st.session_state.voice_on:
                        try:
                            st.session_state.last_tutor_audio = generate_voice(ans, voice_id)
                        except Exception:
                            st.session_state.last_tutor_audio = None
                    else:
                        st.session_state.last_tutor_audio = None
                except Exception as e:
                    st.warning(str(e))

        if st.session_state.last_tutor_audio:
            st.audio(st.session_state.last_tutor_audio, format="audio/mp3", autoplay=True)
        if st.session_state.last_tutor_ans:
            st.markdown(f'<div class="answer-card">{st.session_state.last_tutor_ans}</div>', unsafe_allow_html=True)

# ==========================================================
# PAGE 4: DAILY MCQ
# ==========================================================
elif st.session_state.page == "mcq":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">⚡ Daily MCQ Practice</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Apni saved books se turant exam-level MCQs banayein.</div>', unsafe_allow_html=True)

    if not user_books:
        st.warning("Pehle Upload Books mein ja kar apni book upload karein.")
        if st.button("📂 Upload Books par jayein", type="primary"):
            go_to("upload")
    else:
        topic_hint = st.text_input("Kisi khaas topic par MCQ chahiye? (Optional)", placeholder="Khali chhodein toh saved book se random banega")
        num_q = st.select_slider("Kitne MCQs chahiye?", options=[5, 10, 15], value=5)

        if st.button("MCQs Banao ⚡", type="primary"):
            with st.spinner("MCQs ban rahe hain..."):
                try:
                    matched = search_relevant_chunks(current_user, topic_hint, top_k=5)
                    context_text = "\n\n".join([m["page_text"] for m in matched])
                    prompt = f"""
                    Create {num_q} exam-level MCQs strictly from this study material:
                    {context_text}
                    Write in {target_language}. Give 4 options (A, B, C, D) and put the Answer Key at the bottom.
                    """
                    ans = ask_gemini(prompt)
                    st.markdown(f'<div class="answer-card">{ans}</div>', unsafe_allow_html=True)
                except Exception as e:
                    st.warning(str(e))

# ==========================================================
# PAGE 5: ANSWER CHECKER (Auto Hindi Voice)
# ==========================================================
elif st.session_state.page == "checker":
    if st.button("← Back to Home"):
        go_to("home")

    st.markdown('<div class="page-title">✅ Answer-Sheet Checker</div>', unsafe_allow_html=True)
    st.markdown('<div class="page-desc">Copy mein likhe answer ki photo dalein—AI marks aur galtiyan Hindi voice mein batayega.</div>', unsafe_allow_html=True)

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
                    st.session_state.last_check_ans = fb

                    if st.session_state.voice_on:
                        try:
                            st.session_state.last_check_audio = generate_voice(fb, voice_id)
                        except Exception:
                            st.session_state.last_check_audio = None
                    else:
                        st.session_state.last_check_audio = None
                except Exception as e:
                    st.warning(str(e))

    if st.session_state.last_check_audio:
        st.audio(st.session_state.last_check_audio, format="audio/mp3", autoplay=True)
    if st.session_state.last_check_ans:
        st.markdown(f'<div class="answer-card">{st.session_state.last_check_ans}</div>', unsafe_allow_html=True)
