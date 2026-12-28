# StudySpace Content Studio

インタビュー動画から、記事制作用の**日本語文字起こし**と**画像素材**を作るための社内向け Web アプリです。
運営者・編集者が元動画と発言を見比べながら編集し、TXT / Markdown / SRT / JSON や ZIP で持ち出せます。

- 動画のアップロード・再生・検索・削除
- 文字起こし（サーバー内で faster-whisper を実行）、動画と同期した編集、話者ラベル、質問・回答の整理
- 動画からの静止画抽出（自動候補・任意時刻）、トリミング、採用管理
- AI による記事用画像生成（**既定で無効**。実 API は未接続で、モックで動作確認できる状態）

素材はすべて非公開で、ログインした担当者だけが扱えます。

## 現在の状態

Phase 1〜2 の機能をローカルで実装・テスト済み。**本番サーバーでは未検証・未デプロイ**です。
サーバー仕様の確認、実動画での精度・速度測定、AI 画像生成サービスの選定と承認が残っています → [docs/phase0.md](docs/phase0.md)

## セットアップ（ローカル）

必要なもの: Python 3.12+、[uv](https://docs.astral.sh/uv/)、Node.js 22、PostgreSQL、FFmpeg と ffprobe。

```bash
createdb studio

cd backend
cp ../.env.example .env             # DATABASE_URL などを環境に合わせて編集
uv sync --extra whisper             # 文字起こしを実際に動かさないなら --extra は不要
uv run alembic upgrade head
uv run python -m app.cli create-admin admin
uv run uvicorn app.main:app --port 8000     # API
uv run python -m app.worker.main            # ワーカー（別ターミナル）

cd ../frontend
npm ci
npm run dev                         # http://localhost:5173
```

Whisper を入れずに画面を試すときは `.env` で `TRANSCRIPTION_PROVIDER=mock` にします。
Docker Compose での起動と本番向けの注意は [docs/deployment.md](docs/deployment.md)。

## 使い方

1. 管理者が作成したアカウントでログインする。
2. 一覧画面で動画をアップロードする（MP4 / MOV / WebM、既定で 2 GiB・120 分まで）。
3. 動画を開き、「文字起こし」を実行する。終わると右側に発言が並ぶ。
4. 発言をクリックすると動画がその位置に移動する。本文・話者を直して保存する。必要なら質問・回答に整理する。
5. 「現在位置から静止画を抽出」または自動抽出で画像候補を作り、使うものを「採用」にする。
6. 文字起こしを形式別にダウンロードするか、採用画像とまとめて ZIP にする。

## テスト

```bash
cd backend  && uv run ruff check . && uv run pytest      # PostgreSQL と FFmpeg が必要
cd frontend && npm run lint && npm run typecheck && npm run build
cd frontend && PW_CHANNEL=msedge npm run test:e2e        # API とワーカーを起動した状態で実行
```

受け入れ基準ごとの結果: [docs/acceptance.md](docs/acceptance.md)

## 関連資料

| 文書 | 内容 |
| --- | --- |
| [docs/requirements.md](docs/requirements.md) | 技術要件書（原本） |
| [docs/phase0.md](docs/phase0.md) | 技術検証の結果と未決事項 |
| [docs/architecture.md](docs/architecture.md) | 構成、ジョブキュー、削除の順序、要件書から変えた点 |
| [docs/api.md](docs/api.md) / [openapi.json](docs/openapi.json) | API 仕様 |
| [docs/deployment.md](docs/deployment.md) | デプロイ・更新手順 |
| [docs/operations.md](docs/operations.md) | 監視、バックアップ、障害対応、設定の優先順位 |
| [docs/privacy.md](docs/privacy.md) | 個人情報・外部送信・ログの扱い |
| [docs/acceptance.md](docs/acceptance.md) | 受け入れ基準の確認結果 |

## 更新履歴

- 2026-12-28: 初版。バックエンド（API・ワーカー・ジョブキュー）、フロントエンド、CI、ドキュメントを追加。
