import { ApiError } from './client';

/**
 * Translate an API failure into a user-facing message. Known HTTP statuses get
 * localized copy; backend `detail` strings are already safe to display.
 */
export function describeApiError(error: unknown, t: (source: string) => string): string {
  if (error instanceof ApiError) {
    if (error.status === 0) return t('无法连接后端服务，请确认 API 已启动');
    if (error.status === 413) return t('文件超过上传大小限制');
    if (error.status === 415) return t('仅支持上传 PDF 文件');
    if (error.status === 400) return error.detail || t('文件为空或不是有效的 PDF');
    if (error.status === 404) return t('文档不存在或已被删除');
    return error.detail || `${t('请求失败')} (${error.status})`;
  }
  return t('请求失败');
}
