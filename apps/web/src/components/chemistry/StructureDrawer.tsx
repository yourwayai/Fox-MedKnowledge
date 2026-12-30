import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  Loader2,
  MessageSquare,
  RefreshCw,
  Save,
  ScanSearch,
  X,
} from 'lucide-react';

import { useI18n } from '../../i18n/useI18n';
import {
  assetImageUrl,
  parseSmiles,
} from '../../services/api/client';
import { describeApiError } from '../../services/api/errors';
import {
  useCorrectStructure,
  useSystemInfo,
  useValidateStructure,
} from '../../services/api/queries';
import type { StructureInfo, StructureParseResult } from '../../services/api/types';
import { usePdfWorkspaceStore } from '../../store/pdfWorkspaceStore';
import {
  buildStructureQuestion,
  structureSanityLabelKey,
  structureSanityTone,
  structureSourceTags,
  structureStatusLabelKey,
  structureStatusTone,
} from '../../utils/structures';

interface StructureDrawerProps {
  structure: StructureInfo;
  onClose: () => void;
}

const STATUS_CLASS: Record<string, string> = {
  valid: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300',
  uncertain: 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
  invalid: 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300',
  review: 'bg-orange-50 text-orange-700 dark:bg-orange-950/40 dark:text-orange-300',
};

function StatusBadge({ status }: { status: string }) {
  const { t } = useI18n();
  const tone = structureStatusTone(status);
  return (
    <span
      data-structure-status={tone}
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${STATUS_CLASS[tone]}`}
    >
      {tone === 'valid' ? (
        <CheckCircle2 className="h-3 w-3" />
      ) : (
        <AlertTriangle className="h-3 w-3" />
      )}
      {t(structureStatusLabelKey(status))}
    </span>
  );
}

function SourceTag({ active, children }: { active: boolean; children: React.ReactNode }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium ${
        active
          ? 'border-fox-orange/40 bg-orange-50 text-fox-darkOrange dark:bg-orange-950/30 dark:text-fox-orange'
          : 'border-neutral-200 text-neutral-400 dark:border-neutral-700 dark:text-neutral-500'
      }`}
    >
      {children}
    </span>
  );
}

function Field({
  label,
  value,
  mono = false,
  selectable = false,
}: {
  label: string;
  value: React.ReactNode;
  mono?: boolean;
  selectable?: boolean;
}) {
  return (
    <div className="space-y-0.5">
      <dt className="text-[10px] font-medium uppercase tracking-wide text-neutral-400">{label}</dt>
      <dd
        className={`break-words text-xs text-neutral-800 dark:text-neutral-100 ${
          mono ? 'font-mono' : ''
        } ${selectable ? 'select-all' : ''}`}
      >
        {value}
      </dd>
    </div>
  );
}

const StructureDrawer: React.FC<StructureDrawerProps> = ({ structure, onClose }) => {
  const { t } = useI18n();
  const askAboutStructure = usePdfWorkspaceStore((s) => s.askAboutStructure);
  const systemInfoQuery = useSystemInfo();
  const ocsrDisabled =
    structure.ocsr_engine === 'disabled' ||
    (systemInfoQuery.isSuccess && systemInfoQuery.data?.capabilities.ocsr_available === false);
  const correctMutation = useCorrectStructure(structure.document_id);
  const validateMutation = useValidateStructure(structure.document_id);

  const [editSmiles, setEditSmiles] = useState(
    structure.effective_smiles || structure.raw_smiles || ''
  );
  const [editNote, setEditNote] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  const [previewInput, setPreviewInput] = useState('');
  const [previewResult, setPreviewResult] = useState<StructureParseResult | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  useEffect(() => {
    setEditSmiles(structure.effective_smiles || structure.raw_smiles || '');
    setEditNote('');
    setFormError(null);
    setActionMessage(null);
    setPreviewInput('');
    setPreviewResult(null);
    setPreviewError(null);
  }, [structure.id, structure.effective_smiles, structure.raw_smiles]);

  const tags = structureSourceTags(structure);
  const cropUrl =
    structure.asset_image_url || assetImageUrl(structure.document_id, structure.asset_id);
  const sanityFindings = structure.sanity_findings || [];
  const sanityMessages = new Set(sanityFindings.map((finding) => finding.message));
  const otherWarnings = structure.warnings.filter((warning) => !sanityMessages.has(warning));
  const saving = correctMutation.isPending;
  const validating = validateMutation.isPending;

  const handleSave = async () => {
    const smiles = editSmiles.trim();
    if (!smiles) {
      setFormError(t('请输入 SMILES'));
      return;
    }
    setFormError(null);
    setActionMessage(null);
    try {
      await correctMutation.mutateAsync({
        structureId: structure.id,
        smiles,
        note: editNote.trim() || null,
      });
      setEditNote('');
      setActionMessage(t('修正已保存'));
    } catch (error) {
      setFormError(describeApiError(error, t));
    }
  };

  const handleRevalidate = async () => {
    setFormError(null);
    setActionMessage(null);
    try {
      await validateMutation.mutateAsync(structure.id);
      setActionMessage(t('重新校验完成'));
    } catch (error) {
      setFormError(describeApiError(error, t));
    }
  };

  const handlePreview = async () => {
    const smiles = previewInput.trim();
    if (!smiles) {
      setPreviewError(t('请输入 SMILES'));
      return;
    }
    setPreviewLoading(true);
    setPreviewError(null);
    setPreviewResult(null);
    try {
      setPreviewResult(await parseSmiles(smiles));
    } catch (error) {
      setPreviewError(describeApiError(error, t));
    } finally {
      setPreviewLoading(false);
    }
  };

  return (
    <aside
      data-structure-drawer="true"
      className="flex w-80 flex-shrink-0 flex-col border-l border-neutral-200 bg-white dark:border-neutral-800 dark:bg-[#18181B] xl:w-96"
    >
      <div className="flex h-11 flex-shrink-0 items-center justify-between border-b border-neutral-200 px-3 dark:border-neutral-800">
        <span className="flex items-center gap-1.5 text-xs font-semibold text-neutral-800 dark:text-neutral-100">
          <FlaskConical className="h-3.5 w-3.5 text-fox-orange" />
          {t('结构核验')}
        </span>
        <button
          type="button"
          data-close-structure-drawer="true"
          onClick={onClose}
          title={t('关闭')}
          className="inline-flex h-7 w-7 items-center justify-center rounded-md text-neutral-500 hover:bg-neutral-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-xs">
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] leading-snug text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
          {t('SMILES 解析成功不代表与原图完全一致，请结合原始裁剪图核对。')}
        </p>

        {ocsrDisabled && (
          <p
            data-ocsr-disabled-hint="true"
            className="rounded-lg border border-neutral-200 bg-neutral-50 px-2.5 py-2 text-[11px] leading-snug text-neutral-600 dark:border-neutral-800 dark:bg-neutral-900/50 dark:text-neutral-300"
          >
            {t('当前部署未启用 OCSR 引擎（默认关闭）：请手动输入或修正 SMILES，RDKit 校验与 2D 渲染仍可正常使用。')}
          </p>
        )}

        <div className="grid grid-cols-2 gap-2">
          <figure className="space-y-1">
            <figcaption className="text-[10px] font-medium uppercase tracking-wide text-neutral-400">
              {t('原始裁剪图')}
            </figcaption>
            <div className="flex h-32 items-center justify-center overflow-hidden rounded-lg border border-neutral-200 bg-white dark:border-neutral-700">
              <img
                src={cropUrl}
                alt={t('原始裁剪图')}
                data-structure-crop="true"
                className="max-h-full max-w-full object-contain"
              />
            </div>
          </figure>
          <figure className="space-y-1">
            <figcaption className="text-[10px] font-medium uppercase tracking-wide text-neutral-400">
              {t('RDKit 2D 结构')}
            </figcaption>
            <div className="flex h-32 items-center justify-center overflow-hidden rounded-lg border border-neutral-200 bg-white dark:border-neutral-700">
              {structure.rendered_image_url ? (
                <img
                  src={structure.rendered_image_url}
                  alt={t('RDKit 2D 结构')}
                  data-structure-render="true"
                  className="max-h-full max-w-full object-contain"
                />
              ) : (
                <span className="px-2 text-center text-[11px] text-neutral-400">
                  {t('暂无结构图')}
                </span>
              )}
            </div>
          </figure>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <StatusBadge status={structure.validation_status} />
          <SourceTag active={tags.includes('ocsr')}>{t('机器识别 (OCSR)')}</SourceTag>
          <SourceTag active={tags.includes('rdkit')}>{t('RDKit 计算')}</SourceTag>
          <SourceTag active={tags.includes('user')}>{t('用户已修正')}</SourceTag>
          <span className="text-[10px] text-neutral-400">
            {t('第 {page} 页', { page: structure.page_number })}
          </span>
        </div>

        {structure.caption && (
          <p className="text-[11px] leading-snug text-neutral-500 dark:text-neutral-400">
            {structure.caption}
          </p>
        )}

        {sanityFindings.length > 0 && (
          <section
            data-structure-sanity="true"
            className="space-y-1.5 rounded-lg border border-orange-200 bg-orange-50/80 px-2.5 py-2 dark:border-orange-900/50 dark:bg-orange-950/20"
          >
            <p className="flex items-center gap-1 text-[11px] font-semibold text-orange-800 dark:text-orange-200">
              <AlertTriangle className="h-3.5 w-3.5" />
              {t('结构合理性提示')}
            </p>
            <ul className="space-y-1">
              {sanityFindings.map((finding, index) => (
                <li
                  key={`${finding.code}-${index}`}
                  data-structure-sanity-finding={finding.code}
                  data-sanity-tone={structureSanityTone(finding.severity)}
                  className="text-[11px] leading-snug"
                >
                  <span
                    className={`mr-1 inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      structureSanityTone(finding.severity) === 'review'
                        ? 'bg-orange-100 text-orange-800 dark:bg-orange-950/60 dark:text-orange-200'
                        : 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200'
                    }`}
                  >
                    {t(structureSanityLabelKey(finding.code))}
                  </span>
                  <span className="text-orange-900/90 dark:text-orange-100/90">
                    {finding.message}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="space-y-2 rounded-lg border border-neutral-200 p-2.5 dark:border-neutral-800">
          <h4 className="flex items-center gap-1.5 text-[11px] font-semibold text-neutral-700 dark:text-neutral-200">
            <ScanSearch className="h-3.5 w-3.5 text-neutral-400" />
            {t('机器识别 (OCSR)')}
          </h4>
          <dl className="space-y-1.5">
            <Field
              label={t('引擎')}
              value={
                structure.ocsr_engine === 'disabled'
                  ? t('未启用（默认）')
                  : `${structure.ocsr_engine || t('未知引擎')}${
                      structure.engine_version ? ` · ${structure.engine_version}` : ''
                    }`
              }
            />
            <Field
              label={t('原始 SMILES')}
              mono
              selectable
              value={structure.raw_smiles || t('未识别（OCSR 未启用或未返回结果）')}
            />
          </dl>
        </section>

        <section className="space-y-2 rounded-lg border border-neutral-200 p-2.5 dark:border-neutral-800">
          <h4 className="text-[11px] font-semibold text-neutral-700 dark:text-neutral-200">
            {t('RDKit 计算')}
          </h4>
          <dl className="space-y-1.5">
            <Field
              label={t('规范化 SMILES')}
              mono
              selectable
              value={structure.canonical_smiles || '—'}
            />
            <Field
              label={t('立体化学 SMILES')}
              mono
              selectable
              value={structure.isomeric_smiles || '—'}
            />
            <div className="grid grid-cols-2 gap-2">
              <Field label={t('分子式')} value={structure.molecular_formula || '—'} />
              <Field
                label={t('分子量')}
                value={
                  structure.molecular_weight != null ? structure.molecular_weight : '—'
                }
              />
            </div>
            <Field label={t('InChIKey')} mono selectable value={structure.inchikey || '—'} />
            <Field label={t('校验状态')} value={<StatusBadge status={structure.validation_status} />} />
          </dl>
          {otherWarnings.length > 0 && (
            <div className="space-y-1">
              <p className="text-[10px] font-medium uppercase tracking-wide text-amber-600 dark:text-amber-400">
                {t('警告')}
              </p>
              <ul className="list-disc space-y-1 pl-4 text-[11px] leading-snug text-amber-700 dark:text-amber-300">
                {otherWarnings.map((warning, index) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <section className="space-y-2 rounded-lg border border-neutral-200 p-2.5 dark:border-neutral-800">
          <h4 className="text-[11px] font-semibold text-neutral-700 dark:text-neutral-200">
            {t('用户已修正')}
          </h4>
          {structure.user_corrected ? (
            <dl className="space-y-1.5">
              <Field
                label={t('修正后的 SMILES')}
                mono
                selectable
                value={structure.corrected_smiles || '—'}
              />
            </dl>
          ) : (
            <p className="text-[11px] text-neutral-400">{t('尚未人工修正')}</p>
          )}
          <div className="space-y-1">
            <p className="text-[10px] font-medium uppercase tracking-wide text-neutral-400">
              {t('修订记录')}
            </p>
            {structure.revisions.length === 0 ? (
              <p className="text-[11px] text-neutral-400">{t('暂无修订记录')}</p>
            ) : (
              <ol className="space-y-1.5">
                {structure.revisions.map((revision, index) => (
                  <li
                    key={`${revision.at || index}-${index}`}
                    className="rounded-md bg-neutral-50 px-2 py-1.5 dark:bg-neutral-900/60"
                  >
                    <p className="break-all font-mono text-[11px] text-neutral-700 dark:text-neutral-200">
                      {revision.smiles}
                    </p>
                    {revision.note && (
                      <p className="mt-0.5 text-[11px] text-neutral-500 dark:text-neutral-400">
                        {revision.note}
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </div>
        </section>

        <section className="space-y-2 rounded-lg border border-neutral-200 p-2.5 dark:border-neutral-800">
          <h4 className="text-[11px] font-semibold text-neutral-700 dark:text-neutral-200">
            {t('人工修正 SMILES')}
          </h4>
          <textarea
            data-structure-smiles-input="true"
            value={editSmiles}
            onChange={(event) => setEditSmiles(event.target.value)}
            rows={2}
            placeholder={t('输入 SMILES 以校验并生成结构图')}
            className="w-full resize-y rounded-md border border-neutral-200 bg-white px-2 py-1.5 font-mono text-xs text-neutral-800 outline-none focus:border-fox-orange dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100"
          />
          <input
            data-structure-note-input="true"
            value={editNote}
            onChange={(event) => setEditNote(event.target.value)}
            placeholder={t('修正备注（可选）')}
            className="w-full rounded-md border border-neutral-200 bg-white px-2 py-1.5 text-xs text-neutral-800 outline-none focus:border-fox-orange dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100"
          />
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              data-save-structure="true"
              onClick={() => void handleSave()}
              disabled={saving || validating}
              className="inline-flex items-center gap-1 rounded-md bg-fox-orange px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-fox-darkOrange disabled:opacity-50"
            >
              {saving ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Save className="h-3 w-3" />
              )}
              {saving ? t('正在保存…') : t('保存修正')}
            </button>
            <button
              type="button"
              data-revalidate-structure="true"
              onClick={() => void handleRevalidate()}
              disabled={saving || validating}
              className="inline-flex items-center gap-1 rounded-md border border-neutral-200 px-2.5 py-1.5 text-[11px] font-medium text-neutral-600 hover:bg-neutral-50 disabled:opacity-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              {validating ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <RefreshCw className="h-3 w-3" />
              )}
              {validating ? t('校验中…') : t('重新校验')}
            </button>
          </div>
          {formError && (
            <p role="alert" className="text-[11px] text-red-600 dark:text-red-400">
              {formError}
            </p>
          )}
          {actionMessage && (
            <p className="text-[11px] text-emerald-600 dark:text-emerald-400">{actionMessage}</p>
          )}
        </section>

        <section className="space-y-2 rounded-lg border border-neutral-200 p-2.5 dark:border-neutral-800">
          <h4 className="text-[11px] font-semibold text-neutral-700 dark:text-neutral-200">
            {t('SMILES 快速校验（不保存）')}
          </h4>
          <div className="flex gap-1.5">
            <input
              data-structure-parse-input="true"
              value={previewInput}
              onChange={(event) => setPreviewInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault();
                  void handlePreview();
                }
              }}
              placeholder={t('粘贴 SMILES 后校验并预览 2D 结构')}
              className="min-w-0 flex-1 rounded-md border border-neutral-200 bg-white px-2 py-1.5 font-mono text-xs text-neutral-800 outline-none focus:border-fox-orange dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100"
            />
            <button
              type="button"
              data-structure-parse-button="true"
              onClick={() => void handlePreview()}
              disabled={previewLoading}
              className="inline-flex flex-shrink-0 items-center gap-1 rounded-md border border-neutral-200 px-2 py-1.5 text-[11px] font-medium text-neutral-600 hover:bg-neutral-50 disabled:opacity-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              {previewLoading && <Loader2 className="h-3 w-3 animate-spin" />}
              {previewLoading ? t('正在校验…') : t('校验并预览')}
            </button>
          </div>
          {previewError && (
            <p role="alert" className="text-[11px] text-red-600 dark:text-red-400">
              {previewError}
            </p>
          )}
          {previewResult && (
            <div data-structure-parse-result={previewResult.validation_status} className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <StatusBadge status={previewResult.validation_status} />
                {previewResult.molecular_formula && (
                  <span className="text-[11px] text-neutral-600 dark:text-neutral-300">
                    {previewResult.molecular_formula}
                  </span>
                )}
                {previewResult.molecular_weight != null && (
                  <span className="text-[11px] text-neutral-500 dark:text-neutral-400">
                    {previewResult.molecular_weight}
                  </span>
                )}
              </div>
              {previewResult.svg && (
                <div className="flex justify-center rounded-md border border-neutral-200 bg-white p-1 dark:border-neutral-700">
                  <img
                    src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(previewResult.svg)}`}
                    alt={t('RDKit 2D 结构')}
                    className="max-h-40 max-w-full object-contain"
                  />
                </div>
              )}
              {previewResult.warnings.length > 0 && (
                <ul className="list-disc space-y-1 pl-4 text-[11px] leading-snug text-amber-700 dark:text-amber-300">
                  {previewResult.warnings.map((warning, index) => (
                    <li key={index}>{warning}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>

        <button
          type="button"
          data-ask-structure="true"
          onClick={() => askAboutStructure(buildStructureQuestion(structure))}
          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-fox-orange/40 bg-orange-50 px-3 py-2 text-xs font-medium text-fox-darkOrange hover:bg-orange-100 dark:bg-orange-950/30 dark:text-fox-orange dark:hover:bg-orange-950/50"
        >
          <MessageSquare className="h-3.5 w-3.5" />
          {t('询问 AI 解释该结构')}
        </button>
      </div>
    </aside>
  );
};

export default StructureDrawer;
