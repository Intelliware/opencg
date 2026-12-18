import { describe, expect, it } from "vitest";

import { graphAction } from "./graph-actions";

describe("graphAction", () => {
  it.each([
    ["GET", ["kinds"], "view the knowledge graph"],
    ["POST", ["kinds"], "create a kind"],
    ["PATCH", ["kinds", "k1"], "edit this kind"],
    ["POST", ["kinds", "k1", "promote"], "confirm this kind"],
    ["POST", ["kinds", "k1", "demote"], "return this kind to candidate"],
    ["DELETE", ["kinds", "k1"], "reject this kind"],
    ["POST", ["kinds", "merge"], "merge kinds"],
    ["POST", ["kinds", "k1", "aliases", "l1", "promote"], "confirm this alias"],
    ["DELETE", ["kinds", "k1", "aliases", "l1"], "reject this alias"],
    ["POST", ["kinds", "induce"], "induce kinds"],
    ["PATCH", ["concepts", "c1"], "edit this concept"],
    ["POST", ["concepts", "merge"], "merge concepts"],
    ["POST", ["concepts", "c1", "promote"], "promote this concept"],
    ["POST", ["concepts", "c1", "links"], "add a link"],
    ["PATCH", ["links", "l1"], "edit this link"],
    ["POST", ["links", "l1", "promote"], "confirm this link"],
    ["POST", ["links", "l1", "demote"], "demote this link"],
    ["DELETE", ["links", "l1"], "tombstone this link"],
    ["POST", ["link-vocab"], "create a link type"],
    ["PATCH", ["edges", "e1"], "edit this relationship"],
    ["DELETE", ["edges", "e1"], "tombstone this relationship"],
    ["POST", ["vocab"], "create a relationship type"],
  ])("%s %j -> %s", (method, path, expected) => {
    expect(graphAction(method, path)).toBe(expected);
  });
});
