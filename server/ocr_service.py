"""
ocr_service.py — runs OCR on uploaded diagnostic report photos using
OCR.space's free API (no card required, rate-limited).

SETUP REQUIRED before this works:
  1. Get a free API key: https://ocr.space/ocrapi/freekey
     (just an email address, no card, key arrives by email)
  2. Set it as an environment variable before starting the server:
       export OCR_SPACE_API_KEY="your-key-here"
     (macOS/Linux). On Windows: `set OCR_SPACE_API_KEY=...`

If you don't set a key, this falls back to OCR.space's shared public
demo key ("helloworld") so the feature still runs out of the box for
quick testing -- but that key is heavily rate-limited and shared by
everyone who hasn't set their own, so get your own free key before
relying on this for an actual demo.

HONEST LIMITATION: OCR.space's free tier (engine 2 below) handles
clean printed text well, but its handwriting support is limited
compared to paid/enterprise OCR services -- expect lower accuracy on
handwritten notes specifically. Fine for printed diagnostic report
printouts; less reliable for handwritten ones.
"""

import os
import requests

OCR_SPACE_URL = "https://api.ocr.space/parser/image"
_DEMO_FALLBACK_KEY = "helloworld"  # OCR.space's public shared demo key


class OcrConfigError(Exception):
    pass


class OcrRequestError(Exception):
    pass


def _get_api_key():
    key = os.environ.get("OCR_SPACE_API_KEY")
    if not key:
        print(
            "[ocr_service] WARNING: OCR_SPACE_API_KEY not set, using the shared "
            "public demo key. This is heavily rate-limited -- get your own free "
            "key at https://ocr.space/ocrapi/freekey for real use."
        )
        return _DEMO_FALLBACK_KEY
    return key


def run_ocr(image_bytes: bytes, filename: str = "report.jpg") -> str:
    """
    Sends image bytes to OCR.space and returns the extracted text.

    Raises OcrRequestError if the API call fails (bad key, quota
    exceeded, network error, malformed image, processing error, etc).
    OcrConfigError is defined for symmetry with the previous provider
    but isn't raised here since we fall back to a demo key instead of
    hard-failing when no key is set.
    """
    api_key = _get_api_key()

    try:
        response = requests.post(
            OCR_SPACE_URL,
            files={"file": (filename, image_bytes)},
            data={
                "apikey": api_key,
                "language": "eng",
                "OCREngine": "2",       # better accuracy than engine 1 for most documents
                "isOverlayRequired": "false",
                "scale": "true",        # upscales small/low-res images, helps accuracy
                "detectOrientation": "true",
            },
            timeout=30,
        )
    except requests.RequestException as e:
        raise OcrRequestError(f"Network error calling OCR.space: {e}")

    if response.status_code != 200:
        raise OcrRequestError(
            f"OCR.space returned HTTP {response.status_code}: {response.text[:300]}"
        )

    data = response.json()

    if data.get("IsErroredOnProcessing"):
        error_msg = data.get("ErrorMessage") or data.get("ErrorDetails") or "unknown OCR.space error"
        if isinstance(error_msg, list):
            error_msg = "; ".join(error_msg)
        raise OcrRequestError(f"OCR.space processing error: {error_msg}")

    parsed_results = data.get("ParsedResults") or []
    if not parsed_results:
        return ""  # no text detected -- not an error, just empty

    return parsed_results[0].get("ParsedText", "").strip()
