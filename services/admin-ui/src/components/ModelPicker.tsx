"use client";

import type { SandboxModel } from "@opencg/shared";

import { UNAVAILABLE_REASON } from "@/lib/sandbox-models";

export interface ModelPickerProps {
  models: readonly SandboxModel[];
  /** The chosen model's ID; null when none is available. */
  value: string | null;
  onChange: (id: string) => void;
  disabled?: boolean;
  /** Unique per page, for the label. */
  id?: string;
}

const optionText = (m: SandboxModel) =>
  `${m.label}${m.default ? " (default)" : ""}${m.available ? "" : ` (unavailable: ${m.unavailable_reason ? (UNAVAILABLE_REASON[m.unavailable_reason] ?? m.unavailable_reason) : "unknown"})`}`;

/**
 * The model for the next question or run (add-chat-model-selection D9). One model shows as
 * text, several as a select with unavailable ones disabled and the reason in the option.
 * Shared by the Chat page's composer and the Agent page's run form. Shows nothing when
 * the list is empty: the server then applies the tenant's default.
 */
export function ModelPicker({ models, value, onChange, disabled = false, id = "model-picker" }: ModelPickerProps) {
  if (models.length === 0) return null;
  if (models.length === 1) {
    const only = models[0];
    return (
      <p className="text-sm" data-testid="model-single">
        <span className="font-medium">Model: </span>
        <span>{only.label}</span>
        {only.available ? null : <span className="text-fg-muted">{` (unavailable: ${only.unavailable_reason ? (UNAVAILABLE_REASON[only.unavailable_reason] ?? only.unavailable_reason) : "unknown"})`}</span>}
      </p>
    );
  }
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="text-sm font-medium">
        Model
      </label>
      <select
        id={id}
        value={value ?? ""}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-md border bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60 sm:w-auto sm:min-w-[16rem]"
      >
        {value === null ? <option value="">No model available</option> : null}
        {models.map((m) => (
          <option key={m.id} value={m.id} disabled={!m.available}>
            {optionText(m)}
          </option>
        ))}
      </select>
    </div>
  );
}
