import { ApiError, buildUrl, getCsrfToken, notifyUnauthorized, parseErrorBody } from './client';
import type { Video } from './types';

export interface UploadHandle {
  promise: Promise<Video>;
  abort: () => void;
}

/**
 * Upload one video as the raw request body. XMLHttpRequest is used (not fetch) because it reports
 * real upload progress and can be aborted.
 */
export function uploadVideo(
  file: File,
  title: string | undefined,
  onProgress: (loaded: number, total: number) => void,
): UploadHandle {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<Video>((resolve, reject) => {
    xhr.open('POST', buildUrl('/videos', { filename: file.name, title }));
    xhr.withCredentials = true;
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('Accept', 'application/json');
    const csrf = getCsrfToken();
    if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded, event.total);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as Video);
        } catch {
          reject(new ApiError(xhr.status, 'ERROR', ''));
        }
        return;
      }
      if (xhr.status === 401) notifyUnauthorized();
      reject(parseErrorBody(xhr.status, xhr.responseText));
    };
    xhr.onerror = () => reject(new ApiError(0, 'NETWORK_ERROR', ''));
    xhr.onabort = () => reject(new ApiError(0, 'UPLOAD_CANCELLED', ''));
    xhr.send(file);
  });
  return { promise, abort: () => xhr.abort() };
}
