import type { StructureInfo, StructureValidationStatus } from '../services/api/types';

export type StructureSourceTag = 'ocsr' | 'rdkit' | 'user';
export type StructureStatusTone = 'valid' | 'uncertain' | 'invalid' | 'review';

export function structureStatusTone(status: string): StructureStatusTone {
  if (status === 'valid') return 'valid';
  if (status === 'uncertain') return 'uncertain';
  if (status === 'invalid') return 'invalid';
  return 'review';
}

export function structureStatusLabelKey(status: string): string {
  switch (structureStatusTone(status)) {
    case 'valid':
      return '校验通过';
    case 'uncertain':
      return '需留意';
    case 'invalid':
      return '解析失败';
    default:
      return '待核验';
  }
}

/**
 * Which provenance tags apply to a structure. The drawer always shows all
 * three source sections (OCSR / RDKit / user correction); these tags tell the
 * UI which ones currently carry data so sources are never conflated.
 */
export function structureSourceTags(structure: StructureInfo): StructureSourceTag[] {
  const tags: StructureSourceTag[] = [];
  if (structure.raw_smiles || (structure.ocsr_engine && structure.ocsr_engine !== 'disabled')) {
    tags.push('ocsr');
  }
  if (structure.canonical_smiles || structure.molecular_formula || structure.inchikey) {
    tags.push('rdkit');
  }
  if (structure.user_corrected || structure.corrected_smiles) {
    tags.push('user');
  }
  return tags;
}

export type StructureSanityTone = 'warning' | 'review';

export function structureSanityTone(severity: string): StructureSanityTone {
  return severity === 'review' ? 'review' : 'warning';
}

/** i18n key for a backend sanity finding code (see services/chemistry/sanity.py). */
export function structureSanityLabelKey(code: string): string {
  switch (code) {
    case 'metal_atom':
      return '金属原子';
    case 'wildcard_atom':
      return '占位原子 (*)';
    case 'radical_electron':
      return '自由基';
    case 'charged_species':
      return '形式电荷';
    case 'uncommon_element':
      return '非常见元素';
    case 'long_smiles':
      return '超长 SMILES';
    default:
      return '结构提示';
  }
}

export function isStructureRenderable(structure: StructureInfo): boolean {
  return Boolean(
    structure.rendered_image_url &&
      structure.effective_smiles &&
      (structure.validation_status === 'valid' ||
        structure.validation_status === 'uncertain' ||
        structure.validation_status === 'needs_review')
  );
}

/** Prompt seeded into the PDF chat box by the "Ask AI about this structure" action. */
export function buildStructureQuestion(structure: StructureInfo): string {
  const smiles = structure.effective_smiles || structure.raw_smiles || '';
  const details: string[] = [];
  if (smiles) details.push(`SMILES: ${smiles}`);
  if (structure.molecular_formula) details.push(`formula: ${structure.molecular_formula}`);
  if (structure.molecular_weight != null) {
    details.push(`molecular weight: ${structure.molecular_weight}`);
  }
  details.push(`page ${structure.page_number}`);
  const summary = details.join(', ');
  return `Please explain this chemical structure (${summary}). Describe its key functional groups, mechanism or pharmacological relevance, and what to check against the source figure.`;
}

export function formatStructureStatus(status: string): string {
  return structureStatusLabelKey(status);
}

export function isKnownValidationStatus(status: string): status is StructureValidationStatus {
  return (
    status === 'valid' ||
    status === 'invalid' ||
    status === 'uncertain' ||
    status === 'needs_review'
  );
}
