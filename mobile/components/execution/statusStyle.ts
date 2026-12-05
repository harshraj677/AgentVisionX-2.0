import { colors } from '@/constants/theme';
import type { NodeAppearance } from '@/services/executionState';

/** Theme colours for each node tone. */
export const TONE: Record<NodeAppearance['tone'], { color: string; background: string; border: string }> = {
  neutral: { color: colors.textMuted, background: colors.surface, border: colors.border },
  active: { color: colors.primary, background: colors.primarySoft, border: colors.primary },
  success: { color: colors.success, background: colors.successSoft, border: colors.success },
  danger: { color: colors.danger, background: colors.dangerSoft, border: colors.danger },
  muted: { color: colors.textMuted, background: colors.surfaceMuted, border: colors.border },
};

export const LEVEL_COLOR = { INFO: colors.textMuted, WARNING: colors.warning, ERROR: colors.danger } as const;
