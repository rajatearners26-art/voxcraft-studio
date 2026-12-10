```python
import asyncio
import os
import re
import tempfile
import time
from typing import Dict, List, Tuple

import edge_tts
import gradio as gr

# Format: Display Label -> (voice_id, default_speed_pct, default_pitch_hz, default_volume)
PRESET_PROFILES: Dict[str, Tuple[str, int, int, str]] = {
    # --- Finance & Business (Deep, Calm, Trustworthy) ---
    "Finance Hindi Male - Deep Authority (Madhur)": ("hi-IN-MadhurNeural", -2, -3, "+5%"),
    "Finance Indian English Male - Clear (Prabhat)": ("en-IN-PrabhatNeural", -2, -2, "+5%"),
    "Finance Hindi Female - Crisp Explainer (Swara)": ("hi-IN-SwaraNeural", -2, -1, "+0%"),
    "Finance Indian English Female - Pro (Neerja)": ("en-IN-NeerjaNeural", -2, -1, "+0%"),
    "Finance US/Global Male - Documentary (Andrew)": ("en-US-AndrewMultilingualNeural", -2, -2, "+5%"),
    "Finance UK Male - Authoritative (Ryan)": ("en-GB-RyanNeural", -3, -2, "+5%"),
    # --- Moral Story & Emotional Storytelling ---
    "Moral Story Hindi Male - Warm Narrator (Madhur)": ("hi-IN-MadhurNeural", -1, -1, "+0%"),
    "Moral Story Hindi Female - Emotional (Swara)": ("hi-IN-SwaraNeural", -3, -1, "+0%"),
    "Moral Story Multilingual Deep Male (Brian)": ("en-US-BrianMultilingualNeural", -4, -3, "+5%"),
    "Moral Story Multilingual Warm Female (Ava)": ("en-US-AvaMultilingualNeural", -3, -1, "+0%"),
    "Moral Story Indian English Male (Prabhat)": ("en-IN-PrabhatNeural", -3, -1, "+0%"),
    # --- Comedy & Entertainment (Punchy, Fast, Expressive) ---
    "Comedy Hindi Male - Energetic Punch (Madhur)": ("hi-IN-MadhurNeural", 10, 2, "+8%"),
    "Comedy Hindi Female - Lively Expressive (Swara)": ("hi-IN-SwaraNeural", 8, 2, "+8%"),
    "Entertainment Indian English Male (Prabhat)": ("en-IN-PrabhatNeural", 8, 2, "+8%"),
    "Entertainment Indian English Female (Neerja)": ("en-IN-NeerjaNeural", 8, 2, "+8%"),
    "Entertainment US Male - High Energy (Guy)": ("en-US-GuyNeural", 8, 2, "+8%"),
    "Entertainment US Female - Dramatic (Aria)": ("en-US-AriaNeural", 6, 2, "+8%"),
    # --- Kids Stories & Cartoons (Soft, Playful, Bright) ---
    "Kids Story Hindi Female - Sweet & Playful (Swara)": ("hi-IN-SwaraNeural", 3, 5, "+0%"),
    "Kids Story Indian English Female - Bright (Neerja)": ("en-IN-NeerjaNeural", 2, 4, "+0%"),
    "Kids Story Hindi Male - Friendly Uncle (Madhur)": ("hi-IN-MadhurNeural", 2, 3, "+0%"),
    "Kids Story Bright Girl Voice (Maisie UK)": ("en-GB-MaisieNeural", 0, 2, "+0%"),
    "Kids Story Friendly English Female (Emma)": ("en-US-EmmaMultilingualNeural", 2, 3, "+0%"),
    # --- Indian English Creator / UGC ---
    "Indian English Male - Natural Creator (Prabhat)": ("en-IN-PrabhatNeural", 4, 0, "+5%"),
    "Indian English Female - Natural Creator (Neerja)": ("en-IN-NeerjaNeural", 3, 0, "+5%"),
    "Multilingual Hindi+English Male (Remy)": ("fr-FR-RemyMultilingualNeural", 0, 0, "+0%"),
    "Multilingual Hindi+English Female (Vivienne)": ("fr-FR-VivienneMultilingualNeural", 0, 0, "+0%"),
}

FILTER_CATEGORIES = [
    "Indian & Creator Presets (Finance / Story / Comedy / Kids)",
    "Finance & Business Voices",
    "Moral Story & Documentary Voices",
    "Comedy & Entertainment Voices",
    "Kids Stories & Cartoon Voices",
    "Indian English & Hindi (All)",
    "English (US / UK / AU)",
    "All 300+ Global Voices",
]

EMOTION_PRESETS: Dict[str, Tuple[int, int, str]] = {
    "Use Voice Default (Recommended)": (0, 0, "+0%"),
    "Natural / Balanced": (0, 0, "+0%"),
    "Emotional / Storytelling": (-6, -2, "+0%"),
    "Deep Documentary": (-5, -4, "+5%"),
    "Excited / Comedy / Hook": (8, 3, "+10%"),
    "Suspense / Horror": (-12, -5, "-5%"),
    "Sad / Melancholic": (-10, -3, "-5%"),
    "Kids / Playful": (3, 5, "+0%"),
}

INLINE_TAG_MAP: Dict[str, str] = {
    "normal": "Natural / Balanced",
    "calm": "Natural / Balanced",
    "emotional": "Emotional / Storytelling",
    "story": "Emotional / Storytelling",
    "documentary": "Deep Documentary",
    "deep": "Deep Documentary",
    "excited": "Excited / Comedy / Hook",
    "comedy": "Excited / Comedy / Hook",
    "hook": "Excited / Comedy / Hook",
    "suspense": "Suspense / Horror",
    "horror": "Suspense / Horror",
    "sad": "Sad / Melancholic",
    "kids": "Kids / Playful",
}

TAG_PATTERN = re.compile(
    r"\[(" + "|".join(INLINE_TAG_MAP.keys()) + r")\]",
    re.IGNORECASE,
)

ALL_VOICES_CACHE: Dict[str, str] = {}

CUSTOM_CSS = """
.gradio-container {
    max-width: 960px !important;
    margin: auto !important;
}
#studio-header {
    background: linear-gradient(135deg, #0f172a 0%, #1e1b4b 100%);
    border: 1px solid #334155;
    border-radius: 14px;
    padding: 20px 24px;
    margin-bottom: 14px;
    color: #f8fafc;
}
#studio-header h1 {
    margin: 0 0 6px 0;
    font-size: 1.7rem;
    color: #ffffff;
}
#studio-header p {
    margin: 0;
    color: #cbd5e1;
    font-size: 0.95rem;
}
"""


def _format_voice_label(v: dict) -> str:
    short = v.get("ShortName", "")
    gender = v.get("Gender", "")
    locale = v.get("Locale", "")
    friendly = short.replace(f"{locale}-", "").replace("Neural", "")
    return f"{friendly} ({locale} - {gender}) [{short}]"


async def _fetch_all_voices_async() -> Dict[str, str]:
    voices = await edge_tts.list_voices()
    mapping: Dict[str, str] = {}
    for v in sorted(voices, key=lambda x: (x.get("Locale", ""), x.get("ShortName", ""))):
        short = v.get("ShortName", "")
        if short:
            mapping[_format_voice_label(v)] = short
    return mapping


def load_all_voices() -> Dict[str, str]:
    global ALL_VOICES_CACHE
    if ALL_VOICES_CACHE:
        return ALL_VOICES_CACHE
    try:
        ALL_VOICES_CACHE = asyncio.run(_fetch_all_voices_async())
    except Exception:
        ALL_VOICES_CACHE = {k: v[0] for k, v in PRESET_PROFILES.items()}
    return ALL_VOICES_CACHE


def get_choices_for_category(category: str) -> List[str]:
    if category == "Indian & Creator Presets (Finance / Story / Comedy / Kids)":
        return list(PRESET_PROFILES.keys())
    if category == "Finance & Business Voices":
        return [k for k in PRESET_PROFILES if k.startswith("Finance ")]
    if category == "Moral Story & Documentary Voices":
        return [k for k in PRESET_PROFILES if k.startswith("Moral Story ")]
    if category == "Comedy & Entertainment Voices":
        return [k for k in PRESET_PROFILES if k.startswith(("Comedy ", "Entertainment "))]
    if category == "Kids Stories & Cartoon Voices":
        return [k for k in PRESET_PROFILES if k.startswith("Kids Story ")]

    all_voices = load_all_voices()
    if category == "Indian English & Hindi (All)":
        choices = [
            lbl
            for lbl, vid in all_voices.items()
            if vid.startswith(("hi-IN-", "en-IN-")) or "Multilingual" in vid
        ]
        return choices or list(PRESET_PROFILES.keys())
    if category == "English (US / UK / AU)":
        choices = [
            lbl
            for lbl, vid in all_voices.items()
            if vid.startswith(("en-US-", "en-GB-", "en-AU-"))
        ]
        return choices or list(PRESET_PROFILES.keys())
    return list(all_voices.keys())


def on_category_change(category: str):
    choices = get_choices_for_category(category)
    first = choices[0] if choices else None
    speed, pitch = 0, 0
    if first in PRESET_PROFILES:
        _, speed, pitch, _ = PRESET_PROFILES[first]
    return gr.Dropdown(choices=choices, value=first), speed, pitch


def on_voice_change(voice_label: str, emotion_name: str):
    if emotion_name == "Use Voice Default (Recommended)" and voice_label in PRESET_PROFILES:
        _, speed, pitch, _ = PRESET_PROFILES[voice_label]
        return speed, pitch
    if voice_label in PRESET_PROFILES:
        _, speed, pitch, _ = PRESET_PROFILES[voice_label]
        return speed, pitch
    return 0, 0


def on_emotion_change(emotion_name: str, voice_label: str):
    if emotion_name == "Use Voice Default (Recommended)":
        if voice_label in PRESET_PROFILES:
            _, speed, pitch, _ = PRESET_PROFILES[voice_label]
            return speed, pitch
        return 0, 0
    speed, pitch, _ = EMOTION_PRESETS.get(emotion_name, (0, 0, "+0%"))
    return speed, pitch


def resolve_voice_settings(voice_label: str) -> Tuple[str, str]:
    if voice_label in PRESET_PROFILES:
        vid, _, _, vol = PRESET_PROFILES[voice_label]
        return vid, vol
    all_voices = load_all_voices()
    if voice_label in all_voices:
        return all_voices[voice_label], "+0%"
    match = re.search(r"\[([a-zA-Z0-9-]+)\]$", voice_label or "")
    if match:
        return match.group(1), "+0%"
    return "hi-IN-MadhurNeural", "+0%"


def clean_text(text: str) -> str:
    text = re.sub(r"[*_#`~]+", "", text)
    text = re.sub(r"\r\n|\r", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def split_chunks(text: str, max_chars: int = 1800) -> List[str]:
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks: List[str] = []
    current = ""

    for para in paragraphs:
        sentences = re.split(r"(?<=[.!?।])\s+", para)
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(sentence) > max_chars:
                words = sentence.split()
                part = ""
                for word in words:
                    if len(part) + len(word) + 1 <= max_chars:
                        part = f"{part} {word}".strip()
                    else:
                        if part:
                            chunks.append(part)
                        part = word
                if part:
                    if len(current) + len(part) + 1 <= max_chars:
                        current = f"{current} {part}".strip()
                    else:
                        if current:
                            chunks.append(current)
                        current = part
            elif len(current) + len(sentence) + 1 <= max_chars:
                current = f"{current} {sentence}".strip()
            else:
                if current:
                    chunks.append(current)
                current = sentence
        if current and len(current) > max_chars * 0.8:
            chunks.append(current)
            current = ""

    if current:
        chunks.append(current)
    return chunks


def parse_emotional_segments(
    script: str, default_speed: int, default_pitch: int, default_vol: str
) -> List[Tuple[str, int, int, str]]:
    segments: List[Tuple[str, int, int, str]] = []
    current_speed, current_pitch, current_vol = default_speed, default_pitch, default_vol

    pos = 0
    for match in TAG_PATTERN.finditer(script):
        before = clean_text(script[pos : match.start()])
        if before:
            segments.append((before, current_speed, current_pitch, current_vol))
        tag_key = match.group(1).lower()
        preset_name = INLINE_TAG_MAP[tag_key]
        current_speed, current_pitch, current_vol = EMOTION_PRESETS[preset_name]
        pos = match.end()

    tail = clean_text(script[pos:])
    if tail:
        segments.append((tail, current_speed, current_pitch, current_vol))

    return segments


def estimate_stats(script: str) -> str:
    stripped = TAG_PATTERN.sub("", script or "")
    cleaned = clean_text(stripped)
    words = len(cleaned.split()) if cleaned else 0
    est_mins = round(words / 145, 1) if words else 0.0
    tags_found = len(TAG_PATTERN.findall(script or ""))
    tag_note = f" | Emotion Shifts: {tags_found}" if tags_found else ""
    return f"**Words:** {words:,} | **Estimated Audio:** ~{est_mins} mins{tag_note}"


async def synthesize_chunk(
    text: str,
    voice: str,
    speed_pct: int,
    pitch_hz: int,
    volume: str,
    out_path: str,
    retries: int = 3,
) -> None:
    rate_str = f"{speed_pct:+d}%"
    pitch_str = f"{pitch_hz:+d}Hz"
    last_err = None

    for attempt in range(1, retries + 1):
        try:
            communicate = edge_tts.Communicate(
                text=text,
                voice=voice,
                rate=rate_str,
                pitch=pitch_str,
                volume=volume,
            )
            await communicate.save(out_path)
            if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                return
        except Exception as exc:
            last_err = exc
            await asyncio.sleep(1.5 * attempt)

    raise RuntimeError(f"Audio chunk failed after {retries} attempts: {last_err}")


async def preview_voice(
    voice_label: str, emotion_preset: str, speed_pct: int, pitch_hz: int
) -> str:
    voice_id, preset_vol = resolve_voice_settings(voice_label)
    if emotion_preset != "Use Voice Default (Recommended)":
        _, _, preset_vol = EMOTION_PRESETS.get(emotion_preset, (0, 0, preset_vol))

    if voice_id.startswith("hi-IN"):
        sample = (
            "नमस्ते! यह आपकी एआई स्टूडियो वॉइस का लाइव प्रीव्यू है। "
            "अब आप फाइनेंस, कॉमेडी, किड्स या मोरल स्टोरी पर क्लियर वॉइसओवर बना सकते हैं।"
        )
    elif voice_id.startswith("en-IN"):
        sample = (
            "Hello! This is a live preview of your Indian English creator voice, "
            "tuned for finance explainers, storytelling, and engaging videos."
        )
    else:
        sample = (
            "Welcome to VoxCraft Studio. This is a live preview of your selected voice, "
            "ready for finance, moral stories, kids content, or entertainment."
        )

    out_dir = tempfile.mkdtemp(prefix="vox_preview_")
    out_path = os.path.join(out_dir, "preview.mp3")
    await synthesize_chunk(sample, voice_id, speed_pct, pitch_hz, preset_vol, out_path)
    return out_path


async def generate_full_mp3(
    script: str,
    voice_label: str,
    emotion_preset: str,
    speed_pct: int,
    pitch_hz: int,
    filename_prefix: str,
    progress=gr.Progress(),
) -> Tuple[str, str, str]:
    if not (script or "").strip():
        raise gr.Error("Please paste your script first.")

    voice_id, default_vol = resolve_voice_settings(voice_label)
    if emotion_preset != "Use Voice Default (Recommended)":
        _, _, default_vol = EMOTION_PRESETS.get(emotion_preset, (0, 0, default_vol))

    segments = parse_emotional_segments(script, speed_pct, pitch_hz, default_vol)
    if not segments:
        raise gr.Error("Script has no readable text after removing emotion tags.")

    jobs: List[Tuple[str, int, int, str]] = []
    for seg_text, seg_speed, seg_pitch, seg_vol in segments:
        for chunk in split_chunks(seg_text, max_chars=1800):
            jobs.append((chunk, seg_speed, seg_pitch, seg_vol))

    total_jobs = len(jobs)
    safe_prefix = re.sub(
        r"[^a-zA-Z0-9_-]+", "_", (filename_prefix or "voxcraft_audio").strip()
    ).strip("_") or "voxcraft_audio"
    timestamp = time.strftime("%Y%m%d_%H%M%S")

    out_dir = tempfile.mkdtemp(prefix="voxcraft_")
    final_mp3 = os.path.join(out_dir, f"{safe_prefix}_{timestamp}.mp3")

    chunk_files: List[str] = []
    progress(0, desc=f"Preparing {total_jobs} audio part(s)...")

    for idx, (chunk_text, c_speed, c_pitch, c_vol) in enumerate(jobs, start=1):
        progress(
            (idx - 1) / total_jobs,
            desc=f"Generating part {idx}/{total_jobs}...",
        )
        part_path = os.path.join(out_dir, f"part_{idx:03d}.mp3")
        await synthesize_chunk(
            chunk_text, voice_id, c_speed, c_pitch, c_vol, part_path
        )
        chunk_files.append(part_path)
        if idx < total_jobs:
            await asyncio.sleep(0.4)

    progress(0.95, desc="Merging final MP3...")
    with open(final_mp3, "wb") as outfile:
        for cf in chunk_files:
            with open(cf, "rb") as infile:
                outfile.write(infile.read())
            try:
                os.remove(cf)
            except OSError:
                pass

    plain_words = len(clean_text(TAG_PATTERN.sub("", script)).split())
    size_mb = os.path.getsize(final_mp3) / (1024 * 1024)
    status = (
        f"Done! {plain_words:,} words converted across {total_jobs} part(s) "
        f"| Voice: {voice_id} | Size: {size_mb:.2f} MB"
    )
    progress(1.0, desc="Completed!")
    return final_mp3, final_mp3, status


with gr.Blocks(title="VoxCraft Studio - Indian & Global AI Voice Studio", css=CUSTOM_CSS) as demo:
    gr.HTML(
        """
        <div id="studio-header">
            <h1>VoxCraft Studio</h1>
            <p>Indian &amp; Global AI Voices — Tuned Presets for Finance, Moral Stories, Comedy, Kids &amp; 300+ Voices.</p>
        </div>
        """
    )

    with gr.Row():
        category_dropdown = gr.Dropdown(
            choices=FILTER_CATEGORIES,
            value="Indian & Creator Presets (Finance / Story / Comedy / Kids)",
            label="1. Choose Category / Language",
        )
        voice_dropdown = gr.Dropdown(
            choices=list(PRESET_PROFILES.keys()),
            value="Finance Hindi Male - Deep Authority (Madhur)",
            label="2. Select Voice Style (Auto-Tuned)",
        )

    with gr.Row():
        emotion_dropdown = gr.Dropdown(
            choices=list(EMOTION_PRESETS.keys()),
            value="Use Voice Default (Recommended)",
            label="3. Emotion Override",
        )
        filename_input = gr.Textbox(
            value="my_voiceover",
            label="Output MP3 Name",
            placeholder="e.g. moral_story_01",
        )

    with gr.Row():
        speed_slider = gr.Slider(
            minimum=-30, maximum=30, value=-2, step=1, label="Speaking Speed (%)"
        )
        pitch_slider = gr.Slider(
            minimum=-10, maximum=10, value=-3, step=1, label="Voice Pitch (Hz)"
        )

    with gr.Row():
        preview_btn = gr.Button("Test 5-Sec Voice Preview", variant="secondary")
        preview_audio = gr.Audio(label="Quick Voice Preview", type="filepath")

    script_input = gr.Textbox(
        lines=12,
        label="4. Paste Your Script (Hindi Devanagari + English words sound clearest)",
        placeholder=(
            "Tip: Hindi voices sound ultra-natural in Devanagari (हिंदी) + English words!\n\n"
            "[hook] क्या आपने कभी सोचा है...\n"
            "[emotional] उस एक फैसले ने उसकी पूरी जिंदगी बदल दी।"
        ),
    )

    stats_md = gr.Markdown("**Words:** 0 | **Estimated Audio:** ~0.0 mins")
    gr.Markdown(
        "Optional Director Tags: `[excited]` `[comedy]` `[emotional]` `[documentary]` "
        "`[suspense]` `[sad]` `[kids]` `[normal]`"
    )

    generate_btn = gr.Button("Generate Full MP3 Voiceover", variant="primary")

    status_box = gr.Textbox(label="Generation Status", interactive=False)
    final_audio = gr.Audio(label="Listen to Full Voiceover", type="filepath")
    mp3_file = gr.File(label="Download Final MP3")

    category_dropdown.change(
        fn=on_category_change,
        inputs=category_dropdown,
        outputs=[voice_dropdown, speed_slider, pitch_slider],
    )
    voice_dropdown.change(
        fn=on_voice_change,
        inputs=[voice_dropdown, emotion_dropdown],
        outputs=[speed_slider, pitch_slider],
    )
    emotion_dropdown.change(
        fn=on_emotion_change,
        inputs=[emotion_dropdown, voice_dropdown],
        outputs=[speed_slider, pitch_slider],
    )
    script_input.change(fn=estimate_stats, inputs=script_input, outputs=stats_md)
    preview_btn.click(
        fn=preview_voice,
        inputs=[voice_dropdown, emotion_dropdown, speed_slider, pitch_slider],
        outputs=preview_audio,
    )
    generate_btn.click(
        fn=generate_full_mp3,
        inputs=[
            script_input,
            voice_dropdown,
            emotion_dropdown,
            speed_slider,
            pitch_slider,
            filename_input,
        ],
        outputs=[final_audio, mp3_file, status_box],
    )

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 7860))
    demo.queue().launch(server_name="0.0.0.0", server_port=port)
```
