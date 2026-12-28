# デプロイ手順

> **本番サーバーでは未検証。** サーバーの OS・Docker 対応・常駐プロセス可否が未確認のため（[phase0.md](phase0.md)）、`compose.yaml` はローカルでもまだ起動確認できていない（開発機の Docker デーモンが停止中だった）。本番サーバーへの変更・公開は必ず事前に承認を得る。

## ローカル開発（Docker なし）

必要なもの: Python 3.12+、[uv](https://docs.astral.sh/uv/)、Node.js 22、PostgreSQL 15+、FFmpeg と ffprobe（6 以降を推奨）。

```bash
# 1. DB
createdb studio

# 2. バックエンド
cd backend
cp ../.env.example .env          # DATABASE_URL, STORAGE_ROOT, FFMPEG_PATH などを自分の環境に合わせる
uv sync                          # 実際に文字起こしするなら: uv sync --extra whisper
uv run alembic upgrade head
uv run python -m app.cli create-admin admin        # パスワードを対話入力（12 文字以上）
uv run uvicorn app.main:app --port 8000            # API
uv run python -m app.worker.main                   # ワーカー（別ターミナル）

# 3. フロントエンド
cd ../frontend
npm ci
npm run dev                      # http://localhost:5173 （/api は 8000 番へプロキシ）
```

`TRANSCRIPTION_PROVIDER=mock` にすると Whisper なしで画面とジョブの流れを確認できる（5 秒ごとのダミー発話を返す）。`AI_IMAGE_ENABLED=true` と `IMAGE_GENERATION_PROVIDER=mock` で、外部通信なしに AI 画像生成の流れを確認できる。

## Docker Compose（単一サーバー）

```bash
cp .env.example .env
# .env を編集: SESSION_SECRET (openssl rand -hex 32), POSTGRES_PASSWORD, APP_BASE_URL, 各上限値
docker compose build
docker compose up -d
docker compose run --rm api python -m app.cli create-admin <login_id>
```

- `migrate` サービスが起動時に `alembic upgrade head` を実行し、成功してから `api` と `worker` が起動する。
- `web` は `127.0.0.1:8080` だけで待ち受ける。既存のリバースプロキシ（HTTPS 終端）からここへ転送する。
- 既存プロキシ側で必要な設定:
  - `client_max_body_size`（nginx の場合）を `MAX_UPLOAD_BYTES` と同じ値にする。`infra/nginx/default.conf` 側は 2g。
  - アップロードとストリーミングのためにリクエスト/レスポンスのバッファリングを切り、タイムアウトを長くする。
  - `X-Forwarded-Proto` を渡す。
- Whisper のモデルは初回の文字起こし時に `models` ボリュームへダウンロードされる。外向き通信を閉じる運用なら、事前に同ボリュームへ配置する。
- CPU・メモリ上限は `compose.yaml` の `deploy.resources.limits`。既存サービスを圧迫しない値にサーバー実測後に調整する。

## Docker が使えない場合

共用レンタルサーバーなどで Docker・FFmpeg・常駐ワーカーが使えない場合、既存構成は変更しない。処理用 VPS への分離案と費用を提示して承認を得る（要件書 §3）。

## 更新

```bash
git pull
docker compose build
docker compose up -d          # migrate が先に走る
```

- 更新前に必ずバックアップを取る（[operations.md](operations.md)）。
- マイグレーションは `backend/migrations/versions/` に追加する。CI が「マイグレーション適用後のスキーマとモデルが一致すること」を確認する。
- 実行中のジョブはワーカー停止で中断され、lease 切れ後に自動で再実行される（AI 画像生成だけは再実行されず `EXTERNAL_OUTCOME_UNKNOWN` になる）。長い処理中の更新は避ける。

## バージョン固定

- Python 依存: `backend/uv.lock`、フロントエンド: `frontend/package-lock.json`。
- Docker ベースイメージと `uv` のタグは、最初の本番ビルド時にダイジェストまたは具体的なバージョンへ固定する（現状 `python:3.12-slim-bookworm`, `postgres:17`, `nginx:1.27-alpine`, `uv:latest`）。
- Whisper モデルは `WHISPER_MODEL` で指定する。
