import re
import asyncio
import streamlit as st
from google import genai
from google.genai import types
import edge_tts

# --- Page Config ---
st.set_page_config(
    page_title="TutorAI Pro — Smart Home Tutor",
    page_icon="🎓",
    layout="centered",
    initial_sidebar_state="collapsed"
)

# --- Premium Dark Glassmorphism CSS ---
st.markdown("""
<style>
    /* Default Streamlit branding chhupana */
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
    header {visibility: hidden;}

    /* Premium Dark Background */
    .stApp {
        background: radial-gradient(circle at top left, #1e1b4b, #0f172a 55%, #020617 100%);
        color: #f8fafc;
        font-family: 'Inter', sans-serif;
    }

    /* Hero Banner */
    .hero-box {
        background: linear-gradient(135deg, rgba(99, 102, 241, 0.22), rgba(168, 85, 247, 0.15));
        border: 1px solid rgba(139, 92, 246, 0.35);
        border-radius: 20px;
        padding: 24px 20px;
        text-align: center;
        margin-bottom: 24px;
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
    }
    .hero-badge {
        display: inline-block;
        background: linear-gradient(90deg, #6366f1, #a855f7);
        color: white;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1.2px;
        padding: 4px 12px;
        border-radius: 999px;
        margin-bottom: 10px;
    }
    .hero-title {
        font-size: 32px;
        font-weight: 800;
        background: linear-gradient(90deg, #ffffff, #c4b5fd);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin: 0;
    }
    .hero-sub {
        color: #cbd5e1;
        font-size: 14px;
        margin-top: 6px;
    }

    /* Answer Card */
    .answer-card {
        background: rgba(30, 41, 59, 0.75);
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-left: 4px solid #8b5cf6;
        border-radius: 16px;
        padding: 20px;
        margin-top: 16px;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
    }

    /* Primary Gradient Button */
    div.stButton > button[kind="primary"] {
        background: linear-gradient(90deg, #6366f1, #8b5cf6);
        color: white;
        border: none;
        border-radius: 12px;
        padding: 12px 24px;
        font-weight: 700;
        font-size: 16px;
        width: 100%;
        box-shadow: 0 4px 15px rgba(99, 102, 241, 0.4);
        transition: all 0.2s ease;
    }
    div.stButton > button[kind="primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 6px 20px rgba(139, 92, 246, 0.6);
    }

    /* Clean Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
        background: rgba(15, 23, 42, 0.6);
        padding: 6px;
        border-radius: 14px;
        border: 1px solid rgba(148, 163, 184, 0.15);
    }
    .stTabs [data-baseweb="tab"] {
        border-radius: 10px;
        color: #cbd5e1;
        font-weight: 600;
        padding: 8px 16px;
    }
    .stTabs [aria-selected="true"] {
        background: linear-gradient(90deg, #6366f1, #8b5cf6) !important;
        color: white !important;
    }
</style>
""", unsafe_allow_html=True)

# --- Hero Header ---
st.markdown("""
<div class="hero-box">
    <div class="hero-badge">AI HOME TUTOR • VOICE ENABLED</div>
    <div class="hero-title">🎓 TutorAI Pro</div>
    <div class="hero-sub">Apne notes upload karein, apni bhasha mein sawal puchein, aur AI teacher ki awaaz mein samjhein.</div>
</div>
""", unsafe_allow_html=True)

# --- API Key Check ---
api_key = st.secrets.get("GEMINI_API_KEY")
if not api_key:
    st.error("API Key missing hai! Streamlit Settings > Secrets mein GEMINI_API_KEY add karein.")
    st.stop()

client = genai.Client(api_key=api_key)

# --- Regional Voices (100% Free Neural Voices) ---
VOICE_OPTIONS = {
    "Hindi (Swara - Female)": ("hi-IN-SwaraNeural", "Hindi (Devanagari script so voice reads naturally)"),
    "Hindi (Madhur - Male)": ("hi-IN-MadhurNeural", "Hindi (Devanagari script so voice reads naturally)"),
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

# --- Language & Voice Controls ---
col1, col2 = st.columns([2, 1])
with col1:
    selected_voice_label = st.selectbox("🗣️ Tutor ki Bhasha aur Awaaz Chunein", list(VOICE_OPTIONS.keys()))
with col2:
    voice_enabled = st.toggle("🔊 Voice Reply On", value=True)

voice_id, target_language = VOICE_OPTIONS[selected_voice_label]

# --- Tabs for 2 Modes ---
tab1, tab2 = st.tabs(["📖 AI Home Tutor", "✅ Answer-Sheet Checker"])

# ==================== TAB 1: AI HOME TUTOR ====================
with tab1:
    uploaded_files = st.file_uploader(
        "📂 Notes ya Book Pages Upload Karein (Photos / PDFs)",
        type=["pdf", "png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
        key="tutor_files"
    )

    answer_style = st.selectbox(
        "📝 Answer ka Style",
        [
            "Step-by-Step Teacher Explanation",
            "5-Mark Exam Answer (Points)",
            "2-Mark Short Answer",
            "5 Important MCQs (With Answers)"
        ]
    )

    st.write("**Sawal likhein YA mic se bol kar puchein:**")
    audio_question = st.audio_input("🎙️ Bol kar sawal puchein")
    text_question = st.text_area(
        "✍️ Ya yahan type karein",
        placeholder="Jaise: Ye topic simple bhasha mein samjhao... (MCQs ke liye khali chhod sakte hain)",
        height=80
    )

    if st.button("Tutor se Samjho 🚀", type="primary", key="tutor_btn"):
        if not uploaded_files:
            st.warning("Pehle apni notes ki Photos ya PDF upload kijiye.")
        elif not text_question.strip() and not audio_question and answer_style != "5 Important MCQs (With Answers)":
            st.warning("Kripya apna sawal type karein ya mic se bolein.")
        else:
            with st.spinner("AI Tutor aapke notes padh kar answer taiyar kar raha hai..."):
                try:
                    contents = []
                    for file in uploaded_files:
                        mime_type = file.type or ("application/pdf" if file.name.lower().endswith(".pdf") else "image/jpeg")
                        contents.append(types.Part.from_bytes(data=file.getvalue(), mime_type=mime_type))

                    if audio_question:
                        contents.append(types.Part.from_bytes(data=audio_question.getvalue(), mime_type="audio/wav"))

                    prompt = f"""
                    You are a warm, expert Indian Home Tutor.
                    STRICT RULE: Answer ONLY using the uploaded notes/book pages. If the topic is missing from the notes, politely say so in {target_language}.
                    LANGUAGE RULE: Write the entire response in {target_language} so it can be read aloud naturally by a voice engine.
                    FORMAT: {answer_style}.
                    STUDENT QUESTION: {text_question if text_question.strip() else "Listen to the student's audio question (or create 5 MCQs if no audio was given)."}
                    """
                    contents.append(prompt)

                    response = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=contents
                    )
                    answer_text = response.text

                    # Voice Output
                    if voice_enabled:
                        with st.spinner("🔊 Regional voice generate ho rahi hai..."):
                            try:
                                audio_mp3 = generate_voice(answer_text, voice_id)
                                st.audio(audio_mp3, format="audio/mp3", autoplay=False)
                            except Exception:
                                st.info("Voice generate hone mein thodi dikkat aayi, par text answer niche ready hai.")

                    st.markdown(f'<div class="answer-card">{answer_text}</div>', unsafe_allow_html=True)

                except Exception as e:
                    st.error(f"Error aa gaya: {str(e)}")

# ==================== TAB 2: ANSWER-SHEET CHECKER ====================
with tab2:
    st.caption("Apni copy mein likhe huye answer ki photo upload karein—AI teacher marks de kar galtiyan batayega.")
    ans_photo = st.file_uploader(
        "📸 Likhe huye Answer ki Photo Upload Karein",
        type=["png", "jpg", "jpeg", "webp"],
        key="checker_file"
    )
    max_marks = st.select_slider("Ye sawal kitne marks ka tha?", options=[2, 3, 5, 10], value=5)

    if st.button("Copy Check Karwao ✅", type="primary", key="check_btn"):
        if not ans_photo:
            st.warning("Pehle apni handwritten answer sheet ki photo upload karein.")
        else:
            with st.spinner("Teacher aapki copy check kar rahe hain..."):
                try:
                    mime_type = ans_photo.type or "image/jpeg"
                    prompt = f"""
                    You are a strict but helpful Indian board exam teacher checking a student's handwritten answer sheet photo.
                    Write your feedback in {target_language}.
                    1. Give marks out of {max_marks} clearly at the top.
                    2. List what the student wrote well.
                    3. List exact mistakes or missing points (like diagrams, keywords, steps).
                    4. Show a short improved version to score full marks.
                    """
                    response = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=[
                            types.Part.from_bytes(data=ans_photo.getvalue(), mime_type=mime_type),
                            prompt
                        ]
                    )
                    feedback_text = response.text

                    if voice_enabled:
                        with st.spinner("🔊 Teacher ka voice feedback ban raha hai..."):
                            try:
                                audio_mp3 = generate_voice(feedback_text, voice_id)
                                st.audio(audio_mp3, format="audio/mp3")
                            except Exception:
                                pass

                    st.markdown(f'<div class="answer-card">{feedback_text}</div>', unsafe_allow_html=True)

                except Exception as e:
                    st.error(f"Error aa gaya: {str(e)}")
