import os
import io
import urllib.parse
import requests
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import StreamingResponse
from PIL import Image, ImageDraw, ImageFont
import textwrap

app = FastAPI()

OCR_SPACE_API_KEY = os.getenv("OCR_SPACE_API_KEY", "")

@app.get("/")
def home():
    return {"ok": True, "message": "screen translator is running"}

def run_ocr(file_bytes: bytes) -> str:
    try:
        r = requests.post(
            "https://api.ocr.space/parse/image",
            files={"file": ("screen.png", file_bytes)},
            data={
                "apikey": OCR_SPACE_API_KEY,
                "language": "jpn",
                "isOverlayRequired": False,
                "OCREngine": 2,
            },
            timeout=60,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OCR request failed: {e}")

    if data.get("IsErroredOnProcessing"):
        raise HTTPException(status_code=400, detail=str(data.get("ErrorMessage")))

    parsed_results = data.get("ParsedResults") or []
    text = "\n".join((item.get("ParsedText") or "").strip() for item in parsed_results).strip()
    return text

def clean_text(text: str) -> str:
    lines = text.splitlines()
    cleaned = []

    for line in lines:
        s = line.strip()
        if not s:
            continue
        if len(s) < 2:
            continue
        cleaned.append(s)

    return "\n".join(cleaned)[:800].strip()

def translate_google_unofficial(text: str, target_lang: str = "vi") -> str:
    if not text:
        return ""

    encoded = urllib.parse.quote(text)
    url = (
        "https://translate.googleapis.com/translate_a/single"
        f"?client=gtx&sl=auto&tl={target_lang}&dt=t&q={encoded}"
    )

    try:
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Translate request failed: {e}")

    try:
        chunks = data[0]
        translated = "".join(chunk[0] for chunk in chunks if chunk and chunk[0])
        return translated.strip()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Translate parse failed: {e}")

def draw_translation_on_image(image_bytes: bytes, translated_text: str) -> io.BytesIO:
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size

    wrapped_lines = textwrap.wrap(translated_text, width=28)
    line_height = 36
    padding = 20
    box_height = max(180, padding * 2 + len(wrapped_lines) * line_height)

    new_img = Image.new("RGB", (w, h + box_height), "white")
    new_img.paste(img, (0, 0))

    draw = ImageDraw.Draw(new_img)

    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 28)
    except Exception:
        font = ImageFont.load_default()

    y = h + padding
    draw.text((20, y), "Ban dich:", fill="black", font=font)
    y += 40

    for line in wrapped_lines:
        draw.text((20, y), line, fill="black", font=font)
        y += line_height

    buf = io.BytesIO()
    new_img.save(buf, format="JPEG", quality=95)
    buf.seek(0)
    return buf

@app.post("/translate-image")
async def translate_image(file: UploadFile = File(...)):
    if not OCR_SPACE_API_KEY:
        raise HTTPException(status_code=500, detail="Missing OCR_SPACE_API_KEY")

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Empty file")

    original_text = run_ocr(file_bytes)
    cleaned_text = clean_text(original_text)

    if not cleaned_text:
        raise HTTPException(status_code=400, detail="No text found in image")

    translated_text = translate_google_unofficial(cleaned_text, "vi")
    output_image = draw_translation_on_image(file_bytes, translated_text)

    return StreamingResponse(output_image, media_type="image/jpeg")