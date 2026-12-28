import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
export const SAMPLE_VIDEO = path.join(here, '.tmp', 'e2e-sample.mp4');

/** Generate a small synthetic test video (colour bars + sine tone). No real footage is ever used or committed. */
export default function globalSetup(): void {
  mkdirSync(path.dirname(SAMPLE_VIDEO), { recursive: true });
  if (existsSync(SAMPLE_VIDEO)) return;
  const ffmpeg = process.env.FFMPEG_PATH || 'ffmpeg';
  execFileSync(
    ffmpeg,
    [
      '-y',
      '-loglevel', 'error',
      '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=25',
      '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100',
      '-t', '8',
      '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
      '-c:a', 'aac', '-b:a', '96k',
      '-movflags', '+faststart',
      SAMPLE_VIDEO,
    ],
    { stdio: 'inherit' },
  );
}
