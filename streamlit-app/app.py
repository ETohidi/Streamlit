

import json
import os
import re
import time
from typing import Optional

import google.generativeai as genai
import requests
import streamlit as st

from dotenv import load_dotenv
load_dotenv()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
HERA_API_KEY = os.environ.get("HERA_API_KEY")
HERA_BASE_URL = "https://api.hera.video/v1"

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)


SYSTEM_PROMPT = """You are a senior viral content strategist working for an AI Video Agent.
Your job is to read a long document or product description and extract a single,
sharp, scroll-stopping "viral hook" that will be turned into a short motion-graphics video.

You MUST respond using EXACTLY this format, with these section headers, in this order:

### Reasoning
Walk through your thinking out loud, in 4-8 short paragraphs. Cover:
- What the source text is really about (one line summary).
- Who the audience is and what they care about.
- Which specific tension, surprise, number, or contrarian claim has the most viral potential, and why you ruled out the others.
- The emotional register the hook should hit (curiosity, outrage, awe, FOMO, relief, etc.).
- The visual energy a motion-graphics video should carry (pace, color mood, type treatment).

Be candid and specific. This reasoning will be shown to the user before any video is generated.

### Viral Hook
A single line, 12 words or fewer, written as on-screen copy. No quotes, no emojis, no hashtags.

### Video Prompt
A vivid 2-4 sentence prompt for a motion-graphics video generator. Describe the kinetic typography,
color palette, pacing, transitions, and overall mood. Reference the viral hook as the on-screen text.
Keep it under 600 characters. No emojis."""


def parse_sections(text: str) -> dict:
    """Pull the three labeled sections out of the streamed Gemini response."""
    sections = {"reasoning": "", "hook": "", "video_prompt": ""}
    pattern = re.compile(
        r"###\s*(Reasoning|Viral Hook|Video Prompt)\s*\n(.*?)(?=\n###\s|\Z)",
        re.DOTALL | re.IGNORECASE,
    )
    for match in pattern.finditer(text):
        label = match.group(1).strip().lower()
        body = match.group(2).strip()
        if label == "reasoning":
            sections["reasoning"] = body
        elif label == "viral hook":
            sections["hook"] = body.splitlines()[0].strip() if body else ""
        elif label == "video prompt":
            sections["video_prompt"] = body
    return sections


def stream_agent_reasoning(source_text: str, reasoning_slot, status_slot):
    """Call Gemini, stream the reasoning into the UI, and return parsed sections."""
    model = genai.GenerativeModel(
        model_name="gemini-2.5-flash",
        system_instruction=SYSTEM_PROMPT,
    )

    user_msg = (
        "Here is the source material. Extract the most viral hook and write the "
        "video prompt as instructed.\n\n---\n\n" + source_text.strip()
    )

    status_slot.info("Thinking... Gemini is analyzing your text.")

    full_text = ""
    response = model.generate_content(user_msg, stream=True)
    for chunk in response:
        piece = getattr(chunk, "text", None)
        if not piece:
            continue
        full_text += piece
        # Render whatever's been streamed so far as the live "agent reasoning".
        live = parse_sections(full_text)
        display = live["reasoning"] or full_text
        reasoning_slot.markdown(display)

    status_slot.empty()
    return full_text, parse_sections(full_text)


def submit_hera_job(prompt: str) -> str:
    payload = {
        "prompt": prompt,
        "outputs": [
            {
                "format": "mp4",
                "aspect_ratio": "16:9",
                "fps": "30",
                "resolution": "1080p",
            }
        ],
        "duration_seconds": 8,
    }
    headers = {
        "Content-Type": "application/json",
        "x-api-key": HERA_API_KEY or "",
    }
    r = requests.post(f"{HERA_BASE_URL}/videos", json=payload, headers=headers, timeout=60)
    r.raise_for_status()
    data = r.json()
    video_id = data.get("id") or data.get("video_id")
    if not video_id:
        raise RuntimeError(f"Hera response did not include a video id: {data}")
    return video_id


def poll_hera_video(
    video_id: str,
    status_slot,
    progress_slot,
    interval: int = 5,
    timeout_s: int = 900,
) -> dict:
    headers = {"x-api-key": HERA_API_KEY or "", "Accept": "application/json"}
    url = f"{HERA_BASE_URL}/videos/{video_id}"
    started = time.time()
    progress_slot.progress(0.05)

    while True:
        r = requests.get(url, headers=headers, timeout=30)
        r.raise_for_status()
        data = r.json()
        status = (data.get("status") or "").lower()
        elapsed = int(time.time() - started)

        status_slot.info(
            f"Hera job `{video_id}` — status: **{status or 'unknown'}** ({elapsed}s elapsed)"
        )

        if status in ("completed", "succeeded", "success", "done"):
            progress_slot.progress(1.0)
            return data
        if status in ("failed", "error", "cancelled"):
            raise RuntimeError(
                f"Hera generation failed: {data.get('error') or data}"
            )

        # Smooth fake-progress so the bar moves while we wait.
        frac = min(0.95, 0.05 + (elapsed / max(timeout_s, 1)) * 0.9)
        progress_slot.progress(frac)

        if elapsed > timeout_s:
            raise TimeoutError(
                f"Hera job did not finish within {timeout_s}s. Last response: {data}"
            )
        time.sleep(interval)


def extract_video_url(hera_response: dict) -> Optional[str]:
    for key in ("video_url", "url", "output_url"):
        if hera_response.get(key):
            return hera_response[key]
    outputs = hera_response.get("outputs")
    if isinstance(outputs, list):
        for o in outputs:
            if isinstance(o, dict):
                for key in ("url", "video_url", "output_url"):
                    if o.get(key):
                        return o[key]
    return None


# ------------------------------------------------------------------ UI ------

st.set_page_config(page_title="AI Video Agent", page_icon="🎬", layout="wide")

st.title("AI Video Agent")
st.caption(
    "Paste a long document or product description. The agent uses Google Gemini "
    "to extract a viral hook, shows its reasoning, then asks Hera to render a "
    "motion-graphics video from that hook."
)

# Keep state across reruns (the polling step takes a while).
for key, default in [
    ("agent_text", ""),
    ("sections", None),
    ("video_id", None),
    ("video_data", None),
    ("source_text", ""),
    ("stage", "idle"),  # idle | analyzed | generating | done | error
    ("error", None),
]:
    if key not in st.session_state:
        st.session_state[key] = default

with st.sidebar:
    st.subheader("Status")
    gem_ok = bool(GEMINI_API_KEY)
    hera_ok = bool(HERA_API_KEY)
    st.write(f"Gemini key: {'✅ loaded' if gem_ok else '❌ missing'}")
    st.write(f"Hera key:   {'✅ loaded' if hera_ok else '❌ missing'}")
    st.divider()
    if st.button("Reset session", use_container_width=True):
        for k in ["agent_text", "sections", "video_id", "video_data",
                  "source_text", "stage", "error"]:
            st.session_state[k] = "" if k in ("agent_text", "source_text") else None
        st.session_state["stage"] = "idle"
        st.rerun()

source_text = st.text_area(
    "Source document or product description",
    value=st.session_state.get("source_text", ""),
    height=260,
    placeholder=(
        "Paste a long-form document, a product spec, a press release, a blog "
        "post, an investor memo... anything with substance the agent can chew on."
    ),
)

col_a, col_b = st.columns([1, 3])
with col_a:
    analyze_clicked = st.button(
        "Analyze with Gemini",
        type="primary",
        use_container_width=True,
        disabled=not (GEMINI_API_KEY and source_text.strip()),
    )

if analyze_clicked:
    st.session_state["source_text"] = source_text
    st.session_state["sections"] = None
    st.session_state["video_id"] = None
    st.session_state["video_data"] = None
    st.session_state["error"] = None
    st.session_state["stage"] = "analyzing"

if st.session_state["stage"] == "analyzing":
    st.subheader("Agent's Reasoning")
    reasoning_slot = st.empty()
    status_slot = st.empty()
    try:
        full, parsed = stream_agent_reasoning(
            st.session_state["source_text"], reasoning_slot, status_slot
        )
        st.session_state["agent_text"] = full
        st.session_state["sections"] = parsed
        st.session_state["stage"] = "analyzed"
    except Exception as e:  # noqa: BLE001
        st.session_state["error"] = f"Gemini call failed: {e}"
        st.session_state["stage"] = "error"
        st.rerun()
    st.rerun()

if st.session_state["stage"] in ("analyzed", "generating", "done"):
    parsed = st.session_state["sections"] or {}
    st.subheader("Agent's Reasoning")
    st.markdown(parsed.get("reasoning") or "_No reasoning captured._")

    st.subheader("Extracted Viral Hook")
    hook = parsed.get("hook") or "_No hook extracted._"
    st.success(hook)

    with st.expander("Video prompt sent to Hera", expanded=False):
        st.code(parsed.get("video_prompt") or "(empty)", language="markdown")

if st.session_state["stage"] == "analyzed":
    st.divider()
    st.write(
        "Review the reasoning and the extracted hook above. When you're ready, "
        "send the video prompt to the Hera Video API to render the motion graphic."
    )
    can_generate = bool(
        HERA_API_KEY
        and st.session_state["sections"]
        and st.session_state["sections"].get("video_prompt")
    )
    if st.button(
        "Generate motion-graphics video with Hera",
        type="primary",
        disabled=not can_generate,
    ):
        st.session_state["stage"] = "generating"
        st.rerun()

if st.session_state["stage"] == "generating":
    st.divider()
    st.subheader("Hera Video Generation")
    status_slot = st.empty()
    progress_slot = st.empty()
    try:
        if not st.session_state.get("video_id"):
            status_slot.info("Submitting job to Hera...")
            vp = st.session_state["sections"]["video_prompt"]
            video_id = submit_hera_job(vp)
            st.session_state["video_id"] = video_id

        data = poll_hera_video(
            st.session_state["video_id"], status_slot, progress_slot
        )
        st.session_state["video_data"] = data
        st.session_state["stage"] = "done"
        st.rerun()
    except Exception as e:  # noqa: BLE001
        st.session_state["error"] = f"Hera call failed: {e}"
        st.session_state["stage"] = "error"
        st.rerun()

if st.session_state["stage"] == "done":
    st.divider()
    st.subheader("Your Motion-Graphics Video")
    data = st.session_state["video_data"] or {}
    url = extract_video_url(data)
    if url:
        st.video(url)
        st.markdown(f"[Open video in a new tab]({url})")
    else:
        st.warning(
            "Hera returned success but no playable URL was found. Full response "
            "is below — check for a download link."
        )
    with st.expander("Raw Hera response", expanded=False):
        st.json(data)
    
    if "outputs" in data and len(data["outputs"]) > 0:
        video_url = data["outputs"][0].get("file_url")
        if video_url:
            st.success("Video generated successfully 🎬")
            st.video(video_url)
            st.markdown(f"[Download video]({video_url})")
        else:
            st.error("No video URL found.")
    else:
        st.error("Invalid Hera response format.")

if st.session_state["stage"] == "error" and st.session_state["error"]:
    st.error(st.session_state["error"])
    if st.button("Try again"):
        st.session_state["stage"] = "idle"
        st.session_state["error"] = None
        st.rerun()
