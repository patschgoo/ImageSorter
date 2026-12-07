"""A small vision-language model (Qwen-VL family) on ONNX Runtime: pictures in, text out.

Used to write what happens in a video ("A boy blows out the candles on a birthday
cake") and to give photos and videos tags. The model is the onnx-community
export: a vision encoder, a token-embedding model and a decoder with a key/value
cache, all quantized to 4 bits. Decoding is done here (greedy), like Whisper's
in speech.py, so nothing but ONNX Runtime is needed: DirectML on any graphics
card, otherwise the processor.

How a prompt is built (as in the Qwen processor):
- a picture is resized to multiples of 32 pixels, cut into 16x16 patches, and
  the vision encoder turns every 2x2 block of patches into one token;
- the tokens get 3-D positions (time, row, column; "M-RoPE"), text tokens the
  same number three times;
- the picture tokens replace the <|image_pad|> placeholders of the prompt.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from imagesorter.ai.models import ModelFile, ModelSpec

log = logging.getLogger(__name__)

PATCH, MERGE, TEMPORAL = 16, 2, 2
FACTOR = PATCH * MERGE
PREFILL_CHUNK = 256          # prompt tokens per decoder call: bounds the memory for logits


@dataclass(frozen=True)
class VlmSpec(ModelSpec):
    image_token: int = 0
    stop_tokens: tuple[int, ...] = ()
    think: bool = False      # the chat template has <think> blocks (switched off in the prompt)


def _qwen_files(repo_files: dict[str, tuple[int, str]]) -> tuple[ModelFile, ...]:
    """The .onnx files get short names; their weights keep the names the .onnx files point to."""
    short = {"decoder_model_merged_q4.onnx": "decoder.onnx", "embed_tokens_q4.onnx": "embed.onnx",
             "vision_encoder_q4.onnx": "vision.onnx", "tokenizer.json": "tokenizer.json"}
    out = []
    for path, (size, sha) in repo_files.items():
        name = path.rsplit("/", 1)[-1]
        out.append(ModelFile(short.get(name, name), path, size, sha))
    return tuple(out)


# Qwen3-VL 2B Instruct (Alibaba Qwen, Apache-2.0), 4-bit ONNX by onnx-community: an ordinary
# transformer, which suits DirectML; the choice with a graphics card. The export leaves out
# Qwen3-VL's "DeepStack" picture features in the middle layers; the answers are still good, if
# longer and more often guessed than Qwen3.5's (docs/RESEARCH.md, 10.4).
QWEN3_VL_2B = VlmSpec(
    id="qwen3-vl-2b-q4",
    title="Qwen3-VL 2B",
    blurb="Longer, more detailed descriptions. Made of parts every graphics card runs well, so it is chosen when there is one.",
    repo="onnx-community/Qwen3-VL-2B-Instruct-ONNX",
    revision="5dc9194ba42fa62c2f1440d98a71f7cd5280afe2",
    files=_qwen_files({
        "onnx/vision_encoder_q4.onnx": (338758, "7ccbf866b2e0d0c59272c741715fd78764c8777f1063efe070d420191255c9fe"),
        "onnx/vision_encoder_q4.onnx_data": (217952256, "4582e91d7221675fb1593ab2f13115aa8403f601be2d9826bb0a84619e62af5a"),
        "onnx/embed_tokens_q4.onnx": (857, "9499fcdba2e1cbbc172913fb2fb950d9b53de54b6a9338997b0956feb035bbad"),
        "onnx/embed_tokens_q4.onnx_data": (199340032, "6c3b078ca20e4233f27de203812ba74c6b29d5ae4208932857886582ec6aa50d"),
        "onnx/decoder_model_merged_q4.onnx": (597123, "7fe8b951dd605513efc01553ee98a00c9335b41c22b68790433bd3563521782f"),
        "onnx/decoder_model_merged_q4.onnx_data": (1102630912, "35b8960257384ebe1eb293646f52fdec8d5d25177f37edfb116d63a90f92756c"),
        "tokenizer.json": (9117036, "40ae5d1ee027b985684a3bbeef4ee16b2b5697d1d90658bec5bc5d2a73018bd7"),
    }),
    image_size=0, dim=0, logit_scale=0.0, logit_bias=0.0,
    image_token=151655, stop_tokens=(151645, 151643), think=False,
)

# Qwen3.5 2B (Apache-2.0), 4-bit ONNX by onnx-community. A newer model whose layers are mostly
# "linear attention"; the export runs those as loops (If/Scan), which suit the processor but may
# not run on DirectML. On the processor its answers were shorter, more exact and about a fifth
# faster than Qwen3-VL's (44 test clips), so it is the choice without a graphics card.
QWEN35_2B = VlmSpec(
    id="qwen3.5-2b-q4",
    title="Qwen3.5 2B",
    blurb="Short, exact descriptions, and faster on the processor, so it is chosen when there is no graphics card.",
    repo="onnx-community/Qwen3.5-2B-ONNX",
    revision="315216e893038beefcc6eba41ac168913dd0d879",
    files=_qwen_files({
        "onnx/vision_encoder_q4.onnx": (338758, "7ccbf866b2e0d0c59272c741715fd78764c8777f1063efe070d420191255c9fe"),
        "onnx/vision_encoder_q4.onnx_data": (217952256, "0ea0ab9559904e1e5150a0ca194136922c6b8f1dfaaa44cc5e174ca59b231bb3"),
        "onnx/embed_tokens_q4.onnx": (857, "0255dd844858758f452d9678f1e2c91db178f21b7da254d29b12e7fe3d23e305"),
        "onnx/embed_tokens_q4.onnx_data": (325795840, "9a6404d9b1c79ffc038d5c28deec04d419efb4594125453c991be38b4522ecb6"),
        "onnx/decoder_model_merged_q4.onnx": (885982, "33f9c1311878df2140e7286f76d9e3acb29d77d91f724210674b0b63d8330df5"),
        "onnx/decoder_model_merged_q4.onnx_data": (1209126912, "c6f4807e1287961a354b0bc6f8d4c68c658f707a9541e771a297dfefaf4a1e14"),
        "tokenizer.json": (19226111, "89da80cc6689bef4d90cc1028249436975ffb0814618f1d93c65310e05801a9b"),
    }),
    image_size=0, dim=0, logit_scale=0.0, logit_bias=0.0,
    image_token=248056, stop_tokens=(248046, 248044), think=True,
)

MODELS: dict[str, VlmSpec] = {m.id: m for m in (QWEN3_VL_2B, QWEN35_2B)}
FOR_GPU = QWEN3_VL_2B
FOR_CPU = QWEN35_2B


def default(gpu: bool) -> VlmSpec:
    return FOR_GPU if gpu else FOR_CPU


@dataclass
class Picture:
    image: Image.Image
    label: str = ""          # text in front of the picture, e.g. "0:12 "


@dataclass
class Result:
    text: str
    prompt_tokens: int
    new_tokens: int
    seconds: dict = field(default_factory=dict)


def smart_resize(h: int, w: int, max_pixels: int, min_pixels: int = FACTOR * FACTOR * 4) -> tuple[int, int]:
    """Height and width in multiples of 32 near the original shape, at most max_pixels."""
    hb, wb = max(FACTOR, round(h / FACTOR) * FACTOR), max(FACTOR, round(w / FACTOR) * FACTOR)
    if hb * wb > max_pixels:
        beta = (h * w / max_pixels) ** 0.5
        hb = max(FACTOR, int(h / beta // FACTOR) * FACTOR)
        wb = max(FACTOR, int(w / beta // FACTOR) * FACTOR)
    elif hb * wb < min_pixels:
        beta = (min_pixels / (h * w)) ** 0.5
        hb = int(np.ceil(h * beta / FACTOR)) * FACTOR
        wb = int(np.ceil(w * beta / FACTOR)) * FACTOR
    return hb, wb


def patches(img: Image.Image, max_pixels: int) -> tuple[np.ndarray, tuple[int, int, int]]:
    """Vision-encoder input for one picture: (patches x 1536) and its grid (t, h, w)."""
    img = img.convert("RGB")
    h, w = smart_resize(img.height, img.width, max_pixels)
    if (w, h) != img.size:
        img = img.resize((w, h), Image.Resampling.BICUBIC)
    a = np.asarray(img, np.float32) * (2.0 / 255.0) - 1.0          # mean 0.5, std 0.5
    a = np.repeat(a.transpose(2, 0, 1)[None], TEMPORAL, axis=0)     # a still picture is two equal frames
    gh, gw = h // PATCH, w // PATCH
    p = a.reshape(1, TEMPORAL, 3, gh // MERGE, MERGE, PATCH, gw // MERGE, MERGE, PATCH)
    p = p.transpose(0, 3, 6, 4, 7, 2, 1, 5, 8)
    return p.reshape(gh * gw, 3 * TEMPORAL * PATCH * PATCH), (1, gh, gw)


class Vlm:
    """One loaded model. Not thread-safe by itself: generate() holds a lock."""

    def __init__(self, spec: VlmSpec, folder: Path, gpu: bool = True) -> None:
        from tokenizers import Tokenizer

        from imagesorter.ai.runtime import _session

        self.spec = spec
        self.folder = Path(folder)
        self.vision, dev_v = _session(self.folder / "vision.onnx", gpu)
        self.embed, _ = _session(self.folder / "embed.onnx", False)     # a table lookup: the processor is fine
        self.decoder, dev_d = _session(self.folder / "decoder.onnx", gpu)
        self.device = "gpu" if "gpu" in (dev_v, dev_d) else "cpu"
        self.tok = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        self._lock = threading.Lock()
        ins = {i.name: i for i in self.decoder.get_inputs()}
        self._dtype = np.float16 if "float16" in ins["inputs_embeds"].type else np.float32
        self._vtype = np.float16 if "float16" in self.vision.get_inputs()[0].type else np.float32
        self._state = [i for i in self.decoder.get_inputs() if i.name.startswith("past_")]
        self._out = [o.name for o in self.decoder.get_outputs()]
        log.info("vision-language model %s on %s (vision %s, decoder %s)", spec.id, self.device, dev_v, dev_d)

    # -- prompt -------------------------------------------------------------------------
    def _encode(self, text: str) -> list[int]:
        return self.tok.encode(text, add_special_tokens=False).ids

    def _empty_state(self) -> dict[str, np.ndarray]:
        st = {}
        for i in self._state:
            shape = [1 if d == "batch_size" else 0 if isinstance(d, str) or d is None else d for d in i.shape]
            st[i.name] = np.zeros(shape, np.float16 if "float16" in i.type else np.float32)
        return st

    def _next_state(self, out: list[np.ndarray]) -> dict[str, np.ndarray]:
        new = {}
        for name, value in zip(self._out[1:], out[1:]):
            new[name.replace("present_", "past_").replace("present.", "past_key_values.")] = value
        return new

    def generate(self, pictures: list[Picture], prompt: str, system: str | None = None,
                 max_pixels: int = 448 * 448, max_new: int = 256, should_stop=None) -> Result:
        import time

        with self._lock:
            sec: dict[str, float] = {}
            t = time.perf_counter()
            feats = None
            grids = []
            if pictures:
                pix = []
                for p in pictures:
                    x, g = patches(p.image, max_pixels)
                    pix.append(x)
                    grids.append(g)
                feats = self.vision.run(None, {
                    "pixel_values": np.concatenate(pix).astype(self._vtype),
                    "image_grid_thw": np.array(grids, np.int64),
                })[0]
            sec["vision"] = time.perf_counter() - t

            ids: list[int] = []
            pos: list[list[int]] = [[], [], []]
            cur = 0

            def text(s: str) -> None:
                nonlocal cur
                tid = self._encode(s)
                ids.extend(tid)
                for a in range(3):
                    pos[a].extend(range(cur, cur + len(tid)))
                cur += len(tid)

            if system:
                text(f"<|im_start|>system\n{system}<|im_end|>\n")
            text("<|im_start|>user\n")
            for p, (_, gh, gw) in zip(pictures, grids):
                text(f"{p.label}<|vision_start|>")
                lh, lw = gh // MERGE, gw // MERGE
                ids.extend([self.spec.image_token] * (lh * lw))
                rows, cols = np.meshgrid(np.arange(lh), np.arange(lw), indexing="ij")
                pos[0].extend([cur] * (lh * lw))
                pos[1].extend((cur + rows.ravel()).tolist())
                pos[2].extend((cur + cols.ravel()).tolist())
                cur += max(lh, lw)
                text("<|vision_end|>")
            text(f"{prompt}<|im_end|>\n<|im_start|>assistant\n")
            if self.spec.think:
                text("<think>\n\n</think>\n\n")

            ids_a = np.array(ids, np.int64)
            emb = self.embed.run(None, {"input_ids": ids_a[None]})[0]
            if feats is not None:
                mask = ids_a == self.spec.image_token
                if int(mask.sum()) != len(feats):
                    raise RuntimeError(f"picture tokens do not match: {int(mask.sum())} vs {len(feats)}")
                emb[0, mask] = feats.astype(emb.dtype)
            positions = np.array(pos, np.int64)[:, None, :]

            t = time.perf_counter()
            state = self._empty_state()
            total = 0
            logits = None
            for s in range(0, len(ids), PREFILL_CHUNK):
                if should_stop:
                    should_stop()
                e = min(len(ids), s + PREFILL_CHUNK)
                total = e
                out = self.decoder.run(None, {
                    "inputs_embeds": emb[:, s:e].astype(self._dtype),
                    "attention_mask": np.ones((1, total), np.int64),
                    "position_ids": positions[:, :, s:e],
                    **state,
                })
                logits = out[0][0, -1]
                state = self._next_state(out)
            sec["prompt"] = time.perf_counter() - t

            t = time.perf_counter()
            gen: list[int] = []
            nxt = cur
            for _ in range(max_new):
                tok = int(np.argmax(logits))
                if tok in self.spec.stop_tokens or _looping(gen):
                    break
                gen.append(tok)
                e = self.embed.run(None, {"input_ids": np.array([[tok]], np.int64)})[0]
                total += 1
                out = self.decoder.run(None, {
                    "inputs_embeds": e.astype(self._dtype),
                    "attention_mask": np.ones((1, total), np.int64),
                    "position_ids": np.full((3, 1, 1), nxt, np.int64),
                    **state,
                })
                nxt += 1
                logits = out[0][0, -1]
                state = self._next_state(out)
                if should_stop and len(gen) % 16 == 0:
                    should_stop()
            sec["answer"] = time.perf_counter() - t
            return Result(self.tok.decode(gen), len(ids), len(gen), sec)


def _looping(gen: list[int], span: int = 12, times: int = 3) -> bool:
    """The same few tokens over and over: a small model stuck in a loop."""
    if len(gen) < span * times:
        return False
    tail = gen[-span:]
    return all(gen[-span * (k + 1):len(gen) - span * k] == tail for k in range(1, times))


# ---------------------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------------------
def parse_json(text: str) -> dict | None:
    """The JSON object in a model's answer (it may come in a ```json block, or be cut off)."""
    s = text.strip()
    a = s.find("{")
    if a < 0:
        return None
    b = s.rfind("}")
    for candidate in ((s[a:b + 1],) if b > a else ()) + (s[a:] + '"]}', s[a:] + "]}", s[a:] + "}"):
        try:
            v = json.loads(candidate)
            return v if isinstance(v, dict) else None
        except ValueError:
            continue
    m = re.search(r'"summary"\s*:\s*"([^"]+)', s)
    return {"summary": m.group(1)} if m else None


# Words that describe nearly every picture, or that are about how it was filmed: no use as tags.
GENERIC_TAGS = frozenset("""
speech audio transcript transcription talking speaking
person people man men woman women boy girl human individual someone adult adults
indoor indoors outdoor outdoors inside outside scene view video image picture photo photograph footage clip
close-up closeup shot camera background foreground daytime day light dark color colour colorful
red orange yellow green blue purple pink brown black white grey gray silver gold
standing sitting looking holding wearing smiling speaking talking showing shown
shirt pants jeans jacket clothing clothes outfit dress hair uniform t-shirt top
text overlay screen frame slow motion action activity moment event
place location setting objects object activities events tag tags
person personen mensch menschen mann männer frau frauen junge mädchen leute erwachsene jemand
drinnen draußen innen außen szene ansicht bild foto aufnahme kamera hintergrund vordergrund nahaufnahme
licht dunkel farbe farben bunt rot gelb grün blau lila rosa braun schwarz weiß grau silber
stehen stehend sitzen sitzend schauen halten tragen lächeln lächelnd sprechen reden zeigen
männlich weiblich hemd hose jacke kleidung kleid haare uniform bildschirm moment ereignis aktivität aktivitäten veranstaltung
ort orte umgebung objekt objekte schlagwort schlagwörter
""".split())

_SINGULAR = {"children": "child", "kids": "child", "kid": "child", "babies": "baby", "dogs": "dog", "cats": "cat",
             "horses": "horse", "cars": "car", "birds": "bird", "trees": "tree", "flowers": "flower",
             "mountains": "mountains", "candles": "candles", "fireworks": "fireworks", "vegetables": "vegetables"}


# The kinds of tags the request names. One alone can be a real tag ("food"); several in one
# answer are the request copied back.
PROMPT_ECHO = frozenset("objects animals food activities place event dinge tiere essen tätigkeiten ort anlass".split())


def clean_tags(tags, limit: int = 10) -> list[str]:
    """Lower case, singular where it is simple, no generic words, no duplicates."""
    out: list[str] = []
    seen: list[str] = []
    tags = tags if isinstance(tags, list) else []
    if sum(1 for t in tags if isinstance(t, str) and t.strip().lower() in PROMPT_ECHO) >= 2:
        tags = [t for t in tags if not (isinstance(t, str) and t.strip().lower() in PROMPT_ECHO)]
    for t in tags:
        if not isinstance(t, str):
            continue
        t = re.sub(r"[^\w\s'&-]", "", t.lower()).strip()
        t = re.sub(r"\s+", " ", t)
        if not t or len(t) > 30 or len(t.split()) > 3:
            continue
        t = _SINGULAR.get(t, t)
        if t in GENERIC_TAGS or all(w in GENERIC_TAGS for w in t.split()):
            continue
        cut = any(o != t and o.startswith(t) and o[len(t)].isalpha() for o in seen)
        seen.append(t)
        if cut:
            continue        # "grün-gr" after "grün-grün": the end of an answer cut short
        words = re.split(r"[\s-]+", t)
        if len(set(words)) < len(words):
            continue        # "grün-grün": a small model repeating itself
        if t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out


def clean_summary(s) -> str:
    if not isinstance(s, str):
        return ""
    s = re.sub(r"\s+", " ", s).strip().strip('"')
    s = re.sub(r"^(the|this) (video|clip|image|picture|photo) (shows|features|captures|depicts) ", "", s, flags=re.I)
    return s[:1].upper() + s[1:] if s else s
