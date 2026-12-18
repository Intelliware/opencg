import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { EntityTargetPicker, type EntityLoader } from "./EntityTargetPicker";

function Harness({ loadEntity, onChange }: { loadEntity: EntityLoader; onChange: (v: string | null) => void }) {
  const [value, setValue] = useState<string | null>(null);
  return (
    <EntityTargetPicker
      value={value}
      shortlist={[{ entity_id: "e1", title: "Doc one", source_uri: "git://one" }]}
      loadEntity={loadEntity}
      onChange={(v) => { setValue(v); onChange(v); }}
    />
  );
}

describe("EntityTargetPicker", () => {
  it("chooses from the shortlist", () => {
    const onChange = vi.fn();
    render(<Harness loadEntity={vi.fn()} onChange={onChange} />);
    fireEvent.click(screen.getByLabelText(/Doc one/));
    expect(onChange).toHaveBeenLastCalledWith("e1");
  });

  it("only sets a pasted ID after a successful preview, and clears it on edit", async () => {
    const onChange = vi.fn();
    const loadEntity = vi.fn<EntityLoader>().mockResolvedValue({ status: "ok", entity: { entity_id: "e9", title: "Nine", source_uri: "git://nine", classification: "internal" } });
    render(<Harness loadEntity={loadEntity} onChange={onChange} />);
    const input = screen.getByLabelText("Or paste an entity ID");
    fireEvent.change(input, { target: { value: "e9" } });
    expect(onChange).toHaveBeenLastCalledWith(null);
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByText("Nine")).toBeInTheDocument();
    expect(screen.getByText("internal")).toBeInTheDocument();
    expect(onChange).toHaveBeenLastCalledWith("e9");
    fireEvent.change(input, { target: { value: "e90" } });
    expect(onChange).toHaveBeenLastCalledWith(null);
    expect(screen.queryByText("Nine")).toBeNull();
  });

  it("shows exactly the not-found message for a missing document", async () => {
    render(<Harness loadEntity={async () => ({ status: "missing" })} onChange={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Or paste an entity ID"), { target: { value: "zz" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByText("No document with this ID")).toBeInTheDocument();
  });
});
