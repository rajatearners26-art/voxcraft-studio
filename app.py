import asyncio
import os
import re
import tempfile
import time
from typing import Dict, List, Tuple

import edge_tts
import gradio as gr

VOICES: Dict[str, str] = {
    "Andrew (US Male - Ultra Natural Multilingual)": "en-US-AndrewMultilingualNeural",
    "Brian (US Male - Deep Storytelling Multilingual)": "en-US-BrianMultilingualNeural",
    "Ava (US Female - Expressive Multilingual)": "en-US-AvaMultilingualNeural",
    "Emma (US Female - Warm Narrator Multilingual)": "en-US-EmmaMultilingualNeural",
    "Guy (US Male - Energetic YouTube)": "en-US-GuyNeural",
    "Aria (US Female - Dramatic & Conversational)": "en-US-AriaNeural",
    "Christopher (US Male - Crisp Documentary)": "en-US-ChristopherNeural",
    "Ryan (UK Male - Authoritative & Calm)": "en-GB-RyanNeural",
    "Sonia (UK Female - Smooth Documentary)": "en-GB-SoniaNeural",
    "Madhur (Hindi Male - Expressive Storyteller)": "hi-IN-MadhurNeural",
    "Swara (Hindi Female - Warm & Emotional)": "hi-IN-SwaraNeural",
    "Prabhat (Indian English Male - Clear)": "en-IN-PrabhatNeural",
    "Neerja (Indian English Female - Expressive)": "en-IN-NeerjaNeural",
}

EMOTION_PRESETS: Dict[str, Tuple[int, int, str]] = {
    "Natural / Balanced": (0, 0, "+0%"),
    "Emotional / Storytelling": (-10, -3, "+0%"),
    "Deep Documentary": (-8, -6, "+5%"),
    "Excited / YouTube Hook": (10, 5, "+10%"),
    "Suspense / Horror": (-15, -8, "-5%"),
    "Sad / Melancholic": (-14, -5, "-5%"),
    "Motivational / Bold": (4, -2, "+12%"),
    "Conversational / Podcast": (2, 1, "+0%"),
}

INLINE_TAG_MAP: Dict[str, str] = {
    "normal": "Natural / Balanced",
    "calm": "Natural / Balanced",
    "emotional": "Emotional / Storytelling",
    "story": "Emotional / Storytelling",
    "documentary": "Deep Documentary",
    "deep": "Deep Documentary",
    "excited": "Excited / YouTube Hook",
    "hook": "Excited / YouTube Hook",
    "suspense": "Suspense / Horror",
    "horror": "Suspense / Horror",
    "sad": "Sad / Melancholic",
    "motivational": "Motivational / Bold",
    "bold": "Motivational / Bold",
    "podcast": "Conversational / Podcast",
}

TAG_PATTERN = re.compile(
    r"\[(" + "|".join(INLINE_TAG_MAP.keys()) + r")\]",
    re.IGNORECASE,
)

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


def apply_preset(preset_name: str) -> Tuple[int, int]:
    speed, pitch, _ = EMOTION_PRESETS.get(preset_name, (0, 0, "+0%"))
    return speed, pitch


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
    voice_id = VOICES[voice_label]
    _, _, vol = EMOTION_PRESETS.get(emotion_preset, (0, 0, "+0%"))

    if voice_id.startswith("hi-IN"):
        sample = (
            "Namaste! Yeh aapki AI studio voice ka live preview hai. "
            "Ab aap kisi bhi topic par emotional aur natural voiceover bana sakte hain."
        )
    else:
        sample = (
            "Welcome to VoxCraft Studio. This is a live preview of your selected voice "
            "and emotion style, ready for storytelling, documentaries, or any topic."
        )

    out_dir = tempfile.mkdtemp(prefix="vox_preview_")
    out_path = os.path.join(out_dir, "preview.mp3")
    await synthesize_chunk(sample, voice_id, speed_pct, pitch_hz, vol, out_path)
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

    voice_id = VOICES[voice_label]
    _, _, default_vol = EMOTION_PRESETS.get(emotion_preset, (0, 0, "+0%"))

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
        f"| Size: {size_mb:.2f} MB"
    )
    progress(1.0, desc="Completed!")
    return final_mp3, final_mp3, status


with gr.Blocks(title="VoxCraft Studio - Expressive AI Voice Generator", css=CUSTOM_CSS) as demo:
    gr.HTML(
        """
        <div id="studio-header">
            <h1>VoxCraft Studio</h1>
            <p>ElevenLabs-inspired Free AI Voice Studio — All Topics, Emotion Presets, Director Tags &amp; 20+ Min MP3 Export.</p>
        </div>
        """
    )

    with gr.Row():
        voice_dropdown = gr.Dropdown(
            choices=list(VOICES.keys()),
            value="Andrew (US Male - Ultra Natural Multilingual)",
            label="1. Select AI Voice",
        )
        emotion_dropdown = gr.Dropdown(
            choices=list(EMOTION_PRESETS.keys()),
            value="Emotional / Storytelling",
            label="2. Emotion & Delivery Style",
        )

    with gr.Row():
        speed_slider = gr.Slider(
            minimum=-30, maximum=30, value=-10, step=1, label="Speaking Speed (%)"
        )
        pitch_slider = gr.Slider(
            minimum=-15, maximum=15, value=-3, step=1, label="Voice Pitch (Hz)"
        )
        filename_input = gr.Textbox(
            value="my_voiceover",
            label="Output MP3 Name",
            placeholder="e.g. story_episode_01",
        )

    with gr.Row():
        preview_btn = gr.Button("Test 5-Sec Voice Preview", variant="secondary")
        preview_audio = gr.Audio(label="Quick Voice Preview", type="filepath")

    script_input = gr.Textbox(
        lines=12,
        label="3. Paste Your Script (Any Topic — Supports 8 to 20+ Min Scripts)",
        placeholder=(
            "Tip: You can change emotion mid-script using tags!\n\n"
            "[excited] Wait until you hear what happened next!\n"
            "[suspense] The room went completely silent...\n"
            "[emotional] That single decision changed his entire life forever."
        ),
    )

    stats_md = gr.Markdown("**Words:** 0 | **Estimated Audio:** ~0.0 mins")
    gr.Markdown(
        "Optional Director Emotion Tags: `[excited]` `[emotional]` `[documentary]` "
        "`[suspense]` `[sad]` `[motivational]` `[podcast]` `[normal]`"
    )

    generate_btn = gr.Button("Generate Full MP3 Voiceover", variant="primary")

    status_box = gr.Textbox(label="Generation Status", interactive=False)
    final_audio = gr.Audio(label="Listen to Full Voiceover", type="filepath")
    mp3_file = gr.File(label="Download Final MP3")

    emotion_dropdown.change(
        fn=apply_preset,
        inputs=emotion_dropdown,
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
