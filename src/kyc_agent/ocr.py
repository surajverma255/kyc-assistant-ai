"""Turns an uploaded image into text. Free and local: RapidOCR (ONNX), models bundled.

The upload is UNTRUSTED input, so we validate before decoding: size cap, magic bytes (not
the client's claimed content type), pixel cap against decompression bombs, then re-decode.
The image itself is never stored; only the extracted text is kept.
"""
import io
import json
import os
import subprocess
import sys
import threading

MAX_BYTES = 2_000_000
MAX_PIXELS = 20_000_000
MAX_SIDE = 2000
# The text detector works on at most this many pixels on the long side. Its default upsizes small
# images and costs ~100 MB more memory, which a 512 MB free host cannot spare.
DET_SIDE = int(__import__('os').environ.get('OCR_DET_SIDE', '1000'))

PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"


class BadUpload(ValueError):
    """The file is not an acceptable image. The message is safe to show the customer."""


class OcrUnavailable(RuntimeError):
    """OCR engine not installed or failed to start."""


_engine = None
_lock = threading.Lock()
# One recognition at a time: each run can briefly use ~300 MB, so parallel runs could exhaust a small
# free-tier host. Requests queue instead of crashing the service.
_run_lock = threading.Semaphore(1)


def _get_engine():
    global _engine
    with _lock:
        if _engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:  # pragma: no cover - depends on the environment
                raise OcrUnavailable("OCR engine is not installed") from exc
            _engine = RapidOCR(det_model_path=None, det_limit_type="max", det_limit_side_len=DET_SIDE)
        return _engine


def validate_image(data: bytes):
    """Returns a PIL image or raises BadUpload."""
    if not data:
        raise BadUpload("The file is empty.")
    if len(data) > MAX_BYTES:
        raise BadUpload("The file is too large (maximum 2 MB).")
    if not (data.startswith(PNG) or data.startswith(JPEG)):
        raise BadUpload("Please upload a PNG or JPEG photo of your document.")
    from PIL import Image, UnidentifiedImageError
    try:
        probe = Image.open(io.BytesIO(data))
        if probe.width * probe.height > MAX_PIXELS:
            raise BadUpload("The image resolution is too high; please upload a smaller photo.")
        img = Image.open(io.BytesIO(data))
        img.load()
    except BadUpload:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise BadUpload("We couldn't open that image. Please try another photo.") from None
    img = img.convert("RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    return img


def rows_from_boxes(result) -> list[str]:
    """Rebuild reading-order rows from OCR boxes.

    The engine returns each detected fragment separately ("Name:", "RAHUL", "VERMA"). Fragments
    whose vertical centres are close belong to the same visual row, so we join them left to
    right. This restores "Name: RAHUL VERMA" however the engine happened to split the words.
    """
    items = []
    for box, text, *_ in result:
        ys = [pt[1] for pt in box]
        xs = [pt[0] for pt in box]
        items.append({"text": text.strip(), "x": min(xs), "cy": sum(ys) / len(ys),
                      "h": max(ys) - min(ys)})
    items = [i for i in items if i["text"]]
    if not items:
        return []
    items.sort(key=lambda i: i["cy"])
    tolerance = 0.6 * sorted(i["h"] for i in items)[len(items) // 2]
    rows, current = [], [items[0]]
    for item in items[1:]:
        if abs(item["cy"] - sum(i["cy"] for i in current) / len(current)) <= tolerance:
            current.append(item)
        else:
            rows.append(current)
            current = [item]
    rows.append(current)
    return [" ".join(i["text"] for i in sorted(row, key=lambda i: i["x"])) for row in rows]


def _recognize(img) -> list[str]:
    import numpy as np
    engine = _get_engine()
    with _run_lock:
        result, _ = engine(np.array(img))
    return rows_from_boxes(result or [])


def _recognize_isolated(img) -> list[str]:
    """Run the engine in a short-lived child process.

    On a small host an out-of-memory kill then takes down only the child, not the web server, and
    the memory is returned to the system after every document. The cost is a slower start.
    """
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    with _run_lock:
        try:
            # The child must import this same package, wherever it is installed or checked out.
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [root, os.environ.get("PYTHONPATH")]))}
            done = subprocess.run([sys.executable, "-m", "kyc_agent.ocr"], input=buf.getvalue(), env=env,
                                  capture_output=True, timeout=int(os.environ.get("OCR_TIMEOUT", "90")))
        except subprocess.TimeoutExpired:
            raise OcrUnavailable("OCR timed out") from None
        except OSError:
            # The worker could not even be started (missing interpreter, no memory to fork).
            raise OcrUnavailable("OCR worker could not start") from None
    if done.returncode != 0:
        raise OcrUnavailable("OCR worker failed")
    try:
        return json.loads(done.stdout.decode("utf-8"))
    except ValueError:
        raise OcrUnavailable("OCR worker returned garbage") from None


def extract_text(data: bytes) -> str:
    """Image bytes -> text, one visual row per line."""
    img = validate_image(data)
    lines = _recognize_isolated(img) if os.environ.get("OCR_ISOLATE") == "1" else _recognize(img)
    if not lines:
        raise BadUpload("We couldn't read any text on that image. Try a clearer, well-lit photo.")
    return "\n".join(lines)


if __name__ == "__main__":  # the isolated worker: PNG on stdin, JSON list of lines on stdout
    from PIL import Image
    _image = Image.open(io.BytesIO(sys.stdin.buffer.read())).convert("RGB")
    sys.stdout.write(json.dumps(_recognize(_image)))
