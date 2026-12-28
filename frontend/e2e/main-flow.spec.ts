import { expect, test, type Page } from '@playwright/test';
import { SAMPLE_VIDEO } from './global-setup';

const LOGIN_ID = process.env.E2E_LOGIN_ID ?? 'admin';
const PASSWORD = process.env.E2E_PASSWORD ?? 'dev-admin-password-1';
const TITLE = `E2Eテスト動画 ${Date.now()}`;
const EDITED_TEXT = 'E2Eで編集した発言テキストです。';

let videoPath = '';

async function login(page: Page): Promise<void> {
  await page.goto('/');
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel('ログインID').fill(LOGIN_ID);
  await page.getByLabel('パスワード').fill(PASSWORD);
  await page.getByRole('button', { name: 'ログイン' }).click();
  await expect(page.getByRole('heading', { name: '動画一覧' })).toBeVisible();
}

async function openTab(page: Page, name: RegExp): Promise<void> {
  await page.getByRole('tab', { name }).click();
}

/** Admin settings: switch AI image generation on/off (and make sure a daily limit is set). */
async function setAiEnabled(page: Page, enabled: boolean): Promise<void> {
  await page.goto('/admin');
  await openTab(page, /^設定$/);
  await expect(page.getByTestId('settings-form')).toBeVisible();
  await page.getByTestId('setting-ai-enabled').setChecked(enabled);
  if (enabled) await page.getByTestId('setting-ai-daily-limit').fill('20');
  await page.getByTestId('save-settings').click();
  await expect(page.getByText('設定を保存しました。')).toBeVisible();
}

test.describe.configure({ mode: 'serial' });

test('ログイン → アップロード → 文字起こし → 編集・保存 → 静止画抽出・採用 → ZIP出力', async ({ page }) => {
  await login(page);

  // --- upload a small synthetic video ---
  await page.getByLabel(/^タイトル（任意/).fill(TITLE);
  await page.getByTestId('upload-input').setInputFiles(SAMPLE_VIDEO);
  await expect(page.getByText('アップロード完了')).toBeVisible({ timeout: 60_000 });

  const card = page.getByTestId('video-card').filter({ hasText: TITLE });
  await expect(card).toBeVisible();
  await expect(card).toContainText('e2e-sample.mp4');
  await card.getByRole('link', { name: TITLE, exact: true }).click();
  await expect(page.getByTestId('video-title')).toHaveText(TITLE);
  videoPath = new URL(page.url()).pathname;

  // --- wait for the post-upload processing (playback version / thumbnail) ---
  await openTab(page, /^処理履歴/);
  await expect(page.locator('[data-testid="job-row"][data-type="PROXY_VIDEO"]')).toHaveAttribute('data-status', 'COMPLETED', {
    timeout: 90_000,
  });
  await expect(page.getByTestId('player')).toBeVisible();

  // --- transcription (mock provider) ---
  await expect(page.getByTestId('no-transcript')).toBeVisible();
  await page.getByTestId('start-transcription').click();
  const rows = page.getByTestId('segment-row');
  await expect(rows.first()).toBeVisible({ timeout: 90_000 });
  await expect(rows.first().getByTestId('segment-text')).toHaveValue(/テスト発話/);
  expect(await rows.count()).toBeGreaterThanOrEqual(2);

  // --- edit a segment, set the speaker, save ---
  await rows.first().getByTestId('segment-text').fill(EDITED_TEXT);
  await rows.first().getByTestId('segment-speaker').selectOption('回答者');
  await expect(page.getByTestId('unsaved-indicator')).toBeVisible();
  await page.getByTestId('save-transcript').click();
  await expect(page.getByTestId('saved-indicator')).toBeVisible();
  await expect(page.getByText('文字起こしを保存しました。')).toBeVisible();

  // --- reload: the edit persisted; the recognised text is still available ---
  await page.reload();
  const reloaded = page.getByTestId('segment-row').first();
  await expect(reloaded.getByTestId('segment-text')).toHaveValue(EDITED_TEXT);
  await expect(reloaded.getByTestId('segment-speaker')).toHaveValue('回答者');
  await expect(reloaded.getByText('編集済み')).toBeVisible();
  await expect(page.getByTestId('saved-indicator')).toBeVisible();

  // --- click a segment to seek, then extract a frame at the current position ---
  const second = page.getByTestId('segment-row').nth(1);
  await second.getByTestId('segment-seek').click();
  await expect(page.getByTestId('current-position')).toContainText('現在位置 0:05');
  await expect(second).toHaveAttribute('data-active', 'true');
  await page.getByTestId('extract-frame').click();

  const frame = page.locator('[data-testid="image-card"][data-kind="FRAME"]');
  await expect(frame).toHaveCount(1, { timeout: 60_000 });
  await expect(frame).toContainText('動画フレーム');
  await expect(frame).toContainText('0:05');

  // --- mark it as selected ---
  await frame.getByTestId('image-select').click();
  await expect(frame).toHaveAttribute('data-selection', 'SELECTED');

  // --- ZIP export ---
  await openTab(page, /^ダウンロード・ZIP$/);
  await expect(page.getByTestId('selected-image-count')).toHaveText('1');
  await expect(page.getByTestId('export-srt')).toBeVisible();
  await page.getByTestId('create-zip').click();
  await expect(page.getByTestId('zip-job')).toHaveAttribute('data-status', 'COMPLETED', { timeout: 60_000 });
  const link = page.getByTestId('zip-download');
  await expect(link).toBeVisible();
  const href = await link.getAttribute('href');
  expect(href).toBeTruthy();
  const zip = await page.request.get(href!);
  expect(zip.status()).toBe(200);
  expect(zip.headers()['content-type']).toContain('zip');
  expect((await zip.body()).subarray(0, 2).toString()).toBe('PK');
  await expect(page.getByTestId('exports-table').locator('tbody tr')).toHaveCount(1);
});

test('AI画像生成: 無効時は理由を表示し他機能は使える／有効時は確認を経て生成しAI表示が付く', async ({ page }) => {
  test.skip(!videoPath, '先行テストで動画が作成されていません');
  await login(page);

  // remember the current setting so the test leaves the environment as it found it
  await page.goto('/admin');
  await openTab(page, /^設定$/);
  const wasEnabled = await page.getByTestId('setting-ai-enabled').isChecked();

  // --- disabled by the administrator ---
  await setAiEnabled(page, false);
  await page.goto(videoPath);
  await expect(page.locator('[data-testid="image-card"][data-kind="FRAME"]')).toHaveCount(1);
  await openTab(page, /^AI画像生成$/);
  await expect(page.getByTestId('ai-disabled')).toContainText('AI画像生成は現在利用できません');
  await expect(page.getByTestId('ai-disabled')).toContainText('管理画面の設定で無効');
  await expect(page.getByTestId('segment-row').first()).toBeVisible();

  // --- enabled: prompt → confirmation with three explicit checks → generated image is labelled ---
  await setAiEnabled(page, true);
  await page.goto(videoPath);
  await openTab(page, /^AI画像生成$/);
  await expect(page.getByTestId('ai-panel')).toBeVisible();
  await expect(page.getByTestId('ai-open-confirm')).toBeDisabled();
  await page.getByTestId('ai-prompt').fill('机に参考書とノートを広げて勉強する学生のイラスト');
  await page.getByTestId('ai-open-confirm').click();

  const dialog = page.getByRole('dialog', { name: 'AI画像生成の確認' });
  await expect(dialog.getByTestId('ai-confirm-summary')).toContainText('1 枚');
  await expect(dialog.getByTestId('ai-confirm-summary')).toContainText('外部送信');
  await expect(dialog).toContainText('料金が取り消されるとは限りません');
  const submit = dialog.getByRole('button', { name: '1 枚を生成する' });
  await expect(submit).toBeDisabled();
  await dialog.getByTestId('confirm-external').check();
  await dialog.getByTestId('confirm-cost').check();
  await expect(submit).toBeDisabled();
  await dialog.getByTestId('confirm-personal').check();
  await submit.click();
  await expect(dialog).toBeHidden();

  await openTab(page, /^画像ギャラリー/);
  const aiCard = page.locator('[data-testid="image-card"][data-kind="AI_GENERATED"]');
  await expect(aiCard).toHaveCount(1, { timeout: 60_000 });
  await expect(aiCard).toContainText('AI生成');
  await expect(aiCard).toContainText('実写ではありません');
  await aiCard.getByRole('button', { name: '拡大・詳細' }).click();
  await expect(page.getByTestId('ai-image-note')).toContainText('実際のインタビュー場面を撮影した写真ではありません');
  await page.keyboard.press('Escape');

  if (!wasEnabled) await setAiEnabled(page, false);
});

test('動画の削除: 範囲を明示した確認のあと削除され、一覧から消える', async ({ page }) => {
  test.skip(!videoPath, '先行テストで動画が作成されていません');
  await login(page);
  await page.goto(videoPath);
  await openTab(page, /^削除$/);
  await page.getByTestId('delete-video').click();
  const dialog = page.getByRole('dialog', { name: '動画を削除しますか？' });
  await expect(dialog.getByTestId('delete-scope')).toContainText('文字起こしの全ての版');
  await expect(dialog.getByTestId('delete-scope')).toContainText('全ての画像');
  const confirm = dialog.getByRole('button', { name: '動画と関連データをすべて削除' });
  await expect(confirm).toBeDisabled();
  await dialog.getByTestId('delete-understood').check();
  await confirm.click();
  await expect(page.getByTestId('deleting').or(page.getByTestId('video-gone'))).toBeVisible();
  await expect(page.getByTestId('video-gone')).toBeVisible({ timeout: 60_000 });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: '動画一覧' })).toBeVisible();
  await expect(page.getByTestId('video-card').filter({ hasText: TITLE })).toHaveCount(0);
});
