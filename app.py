"""
Reprise — remote MCP server (public thin wrapper)
=================================================
公開されるのはこの薄い窓口だけ。エンジン本体(reprise)は private リポジトリから
ビルド時に取り込まれ、ソースは一切露出しない。Gradio の MCP サーバ機能で
reproduce / autodetect / diagnose を MCP ツールとして HTTP 公開する。

MCP エンドポイント（Gradio）：  /gradio_api/mcp/sse
ローカル検証： REPRISE_ENGINE_PATH=../../pip python3 app.py
"""
import os, sys, json, base64, tempfile, urllib.request, pathlib, glob

# エンジンの取り込み先。HFでは private から pip 済み（reprise）。ローカル検証は pip/ を指す。
_eng_path = os.environ.get("REPRISE_ENGINE_PATH")
if _eng_path:
    sys.path.insert(0, _eng_path)

import gradio as gr
import reprise as eng                    # reproduce / verify / ...（エンジン本体）
from reprise import autodetect as _ad     # 要素自動検出


def _resolve_image(val: str) -> str:
    """http(s) URL / base64(data URL可) を受け取り、ローカルtmpパスにして返す（リモート前提＝生パスは受けない）。"""
    if not isinstance(val, str) or not val.strip():
        raise ValueError("image is required: an http(s) URL or a base64 data URL")
    val = val.strip()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="reprise_in_")) / "in.png"
    if val.startswith(("http://", "https://")):
        req = urllib.request.Request(val, headers={"User-Agent": "reprise-mcp"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            tmp.write_bytes(resp.read())
        return str(tmp)
    if val.startswith("data:"):
        val = val.split(",", 1)[1]
    try:
        raw = base64.b64decode(val, validate=True)
        tmp.write_bytes(raw)
        return str(tmp)
    except Exception:
        pass
    # ローカル検証時のみ：実在パスを許可
    p = pathlib.Path(val)
    if p.exists():
        return str(p)
    raise ValueError("could not read image — pass an http(s) URL or base64 data URL")


def reproduce(image: str) -> str:
    """Un-flatten a flat design image into editable layers and reproduce it bit-perfect, returning the fidelity score.

    Args:
        image: The source design image as an http(s) URL or a base64 data URL.

    Returns:
        A JSON string with a bit_perfect flag and fidelity metrics (mae, psnr, exact-match %, stray px).
    """
    src = _resolve_image(image)
    outdir = tempfile.mkdtemp(prefix="reprise_out_")
    r = eng.reproduce(src, outdir=outdir)
    v = r.get("verify", {}) or {}
    return json.dumps({
        "ok": True,
        "element_count": len(r.get("elements", [])),
        "auto_detected": r.get("auto_detected"),
        "bit_perfect": (v.get("over") == 0 and (v.get("maxerr") or 0) == 0),
        "mae": v.get("mae"),
        "psnr": v.get("psnr"),
        "strict_match_pct": v.get("strict"),
        "stray_px": v.get("over"),
        "max_err": v.get("maxerr"),
    }, ensure_ascii=False)


def autodetect(image: str) -> str:
    """Auto-detect the elements (subjects and text) in a design image as relative bounding boxes.

    Args:
        image: The design image as an http(s) URL or a base64 data URL.

    Returns:
        A JSON string with the detected elements (relative bboxes) and their count.
    """
    src = _resolve_image(image)
    els, _info = _ad.detect_elements(src)
    return json.dumps({"ok": True, "count": len(els), "elements": els}, ensure_ascii=False)


def diagnose(original: str, reproduction: str) -> str:
    """Score how faithfully a reproduction matches an original (MAE / PSNR / exact-match % / stray px).

    Args:
        original: The original image as an http(s) URL or a base64 data URL.
        reproduction: The reproduced image to compare, as an http(s) URL or a base64 data URL.

    Returns:
        A JSON string with the fidelity metrics.
    """
    o = _resolve_image(original)
    r = _resolve_image(reproduction)
    return json.dumps({"ok": True, "verify": eng.verify(o, r)}, ensure_ascii=False)


# ── 人間がブラウザでクリックして試せるデモUI ─────────────────────────
# MCP/API はエージェント向け（上の3関数）。ここは「画像を投げると、その場でレイヤー分解
# ＋ビット完全スコアが見える」ブラウザ用。再現は元ピクセルの貼り戻しなので、自動検出の
# 精度に関わらずスコアは高い。レイヤー分解の綺麗さだけは画像により粗くなる（auto-detect=v1）。
_EXAMPLE = os.path.join(os.path.dirname(__file__), "example_sneaker.png")


def _demo_run(img_path):
    """アップロード画像 → reproduce → (再現画像, レイヤーgallery, スコアmarkdown)。"""
    if not img_path:
        raise gr.Error("Upload a flat design image first (PNG or JPG).")
    outdir = tempfile.mkdtemp(prefix="reprise_ui_")
    r = eng.reproduce(img_path, outdir=outdir)
    v = r.get("verify", {}) or {}
    bit_perfect = (v.get("over") == 0 and (v.get("maxerr") or 0) == 0)
    mae = v.get("mae")
    psnr = v.get("psnr")
    strict = v.get("strict")
    stray = v.get("over")

    def _fmt(x, suf=""):
        return (f"{x:.2f}{suf}" if isinstance(x, (int, float)) else "—")

    verdict = "✅ **Bit-perfect** — reproduced with zero loss" if bit_perfect \
        else "✔ Reproduced (near-lossless)"
    score_md = (
        f"### {verdict}\n"
        f"| metric | value |\n|---|---|\n"
        f"| MAE (0 = identical) | **{_fmt(mae)}** |\n"
        f"| PSNR | {_fmt(psnr, ' dB')} |\n"
        f"| exact-match pixels | {_fmt(strict, '%')} |\n"
        f"| stray pixels | {stray if stray is not None else '—'} |\n"
        f"| elements detected | {len(r.get('elements', []))} "
        f"({'auto' if r.get('auto_detected') else 'manual'}) |\n\n"
        "*Reproduction keeps your original pixels, so unedited regions are exact. "
        "Auto element-detection is v1 — it can miss small text; the score is always measured, never claimed.*"
    )

    layers = sorted(glob.glob(os.path.join(r.get("layers_dir", ""), "*.png")))
    plate = r.get("plate")
    gallery = []
    if plate and os.path.exists(plate):
        gallery.append((plate, "plate (background, holes filled)"))
    for i, lp in enumerate(layers, 1):
        gallery.append((lp, f"layer {i}"))
    return r.get("recompose_lossless"), gallery, score_md


_HEADER = (
    "# Reprise — un-flatten any flat AI design\n"
    "You made a great design with AI. Then you needed to change one word — and you couldn't, "
    "because it's a flat PNG. **Reprise turns that flat image back into editable layers and "
    "rebuilds it bit-perfect** (it returns a fidelity score, so you can verify rather than trust). "
    "Reproducing runs locally and free.\n\n"
    "→ Early access & pricing at [reprise.design](https://reprise.design)"
)

_MCP_DOC = (
    "### Use it from your agent (MCP-native)\n"
    "Reprise is built for agents, not just humans. Add it to Claude / Cursor / any MCP client:\n\n"
    "```bash\n"
    "claude mcp add --transport http reprise \\\n"
    "  https://tepesama-reprise-mcp.hf.space/gradio_api/mcp/http\n"
    "```\n\n"
    "Then call from your agent:\n\n"
    "```\n"
    "reproduce(image)   → editable layers + a fidelity score (MAE / PSNR / exact-match% / stray px)\n"
    "autodetect(image)  → detected elements (relative bboxes)\n"
    "diagnose(a, b)     → how faithfully b reproduces a\n"
    "```\n\n"
    "`image` is an http(s) URL or a base64 data URL. "
    "MCP schema: `/gradio_api/mcp/schema` · streamable-HTTP: `/gradio_api/mcp/http`\n\n"
    "*Honest about what it does: reproduction and unedited layers are bit-perfect (0.00 MAE); "
    "when you edit a region (swap a subject), that part is newly generated — never pixel-identical. "
    "We measure everything so we never overclaim.*"
)

with gr.Blocks(title="Reprise — un-flatten any flat AI design (bit-perfect)") as demo:
    gr.Markdown(_HEADER)
    with gr.Tab("Try it"):
        with gr.Row():
            with gr.Column():
                inp = gr.Image(type="filepath", sources=["upload", "clipboard"],
                               label="Drop a flat design (PNG / JPG)")
                run_btn = gr.Button("Un-flatten & reproduce", variant="primary")
                if os.path.exists(_EXAMPLE):
                    gr.Examples(examples=[[_EXAMPLE]], inputs=inp,
                                label="No image handy? Click this sample →")
                gr.Markdown(
                    "*Runs on a free CPU — a reproduce takes a few seconds and may queue under load. "
                    "Big launch day? Be kind. 🙂*"
                )
            with gr.Column():
                out_img = gr.Image(label="Reproduced (lossless recompose)")
                out_score = gr.Markdown()
        out_gallery = gr.Gallery(label="Un-flattened layers", columns=4, height=320,
                                 object_fit="contain")
        run_btn.click(_demo_run, inputs=inp, outputs=[out_img, out_gallery, out_score],
                      api_name=False)
    with gr.Tab("Use from your agent (MCP)"):
        gr.Markdown(_MCP_DOC)

    # MCP ツール登録（UIなし・docstring と型ヒントがそのままツール定義／schema は3ツールのまま）。
    gr.api(reproduce, api_name="reproduce")
    gr.api(autodetect, api_name="autodetect")
    gr.api(diagnose, api_name="diagnose")

if __name__ == "__main__":
    demo.queue(default_concurrency_limit=2).launch(
        server_name="0.0.0.0", server_port=int(os.environ.get("PORT", 7860)),
        mcp_server=True)
