type Tone = "positive" | "caution" | "neutral" | "danger";

interface StatusBadgeProps {
  value: string;
}

const LABELS: Record<string, { label: string; tone: Tone }> = {
  PASS: { label: "PASS", tone: "positive" },
  WARN: { label: "WARN", tone: "caution" },
  BLOCK: { label: "BLOCK", tone: "danger" },
  IMPROVED: { label: "Improved", tone: "positive" },
  RESOLVED_KNOWN_FAILURE: { label: "Resolved known failure", tone: "positive" },
  INCONCLUSIVE_WITHIN_NOISE: { label: "Within measurement noise", tone: "neutral" },
  SINGLE_RUN_NO_NOISE_ESTIMATE: { label: "Single run — no noise estimate", tone: "neutral" },
  UNCHANGED: { label: "Unchanged", tone: "neutral" },
  REGRESSED: { label: "Regressed", tone: "danger" },
  Active: { label: "Active", tone: "positive" },
  Revoked: { label: "Revoked", tone: "neutral" },
};

export function StatusBadge({ value }: StatusBadgeProps) {
  const meta = LABELS[value] ?? { label: value, tone: "neutral" as Tone };
  return (
    <span className="badge" data-tone={meta.tone} data-status={value}>
      {meta.label}
    </span>
  );
}
