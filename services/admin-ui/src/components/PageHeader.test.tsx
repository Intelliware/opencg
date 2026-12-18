import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Breadcrumbs } from "./PageHeader";

describe("Breadcrumbs", () => {
  it("lets a long parent crumb truncate instead of widening the page at 360 px", () => {
    render(<Breadcrumbs crumbs={[{ label: "Ontology", href: "/ontology" }, { label: "Domain area e2e-20261218222402-27077", href: "/ontology?kind=k" }, { label: "Catalogue kind" }]} />);
    const parent = screen.getByRole("link", { name: "Domain area e2e-20261218222402-27077" });
    expect(parent).toHaveClass("truncate", "min-w-0");
    expect(parent).not.toHaveClass("shrink-0");
    expect(parent).toHaveAttribute("title", "Domain area e2e-20261218222402-27077");
  });
});
