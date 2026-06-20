# Reprise MCP — 公開Space(Docker)。エンジンは private HF リポから「ビルドSecret」で取り込み、
# トークンもソースも公開リポ/イメージ層に残さない。GitHub不要（HF完結）。
FROM python:3.11-slim

# opencv / onnxruntime / rembg のためのOS依存
RUN apt-get update && apt-get install -y --no-install-recommends \
        git libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

# HF Spaces は uid:1000 の非rootで実行される。書き込み可能なホームを用意。
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PORT=7860 \
    GRADIO_SERVER_NAME=0.0.0.0
WORKDIR /home/user/app

# 1) 公開窓口の依存（gradio[mcp] と取り込み用 huggingface_hub）
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

# 2) エンジン本体＝private HF リポ `tepesama/reprise-engine` から取り込み。
#    HF_TOKEN は Space の「Settings → Secrets」に登録（ビルド時のみ /run/secrets で参照、
#    --mount=type=secret なのでイメージ層にトークンは残らない）。公開Spaceにソースは置かない。
RUN --mount=type=secret,id=HF_TOKEN,uid=1000 \
    HF_TOKEN="$(cat /run/secrets/HF_TOKEN)" \
    python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='tepesama/reprise-engine', repo_type='model', local_dir='/home/user/engine')" \
    && pip install --no-cache-dir --user /home/user/engine

# 3) 公開窓口だけコピー（エンジンのソースは公開リポに置かない）
#    example_sneaker.png は「Try it」タブのワンクリック例（ブランド中立の英語広告）。
COPY --chown=user app.py example_sneaker.png ./

EXPOSE 7860
CMD ["python", "app.py"]
