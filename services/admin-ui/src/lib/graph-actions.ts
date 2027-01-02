// Wording for permission-denied messages on graph proxy calls.

const NOUNS: Record<string, string> = {
  edges: "relationship",
  vocab: "relationship type",
  "link-vocab": "link type",
  kinds: "kind",
  links: "link",
};

/** Human wording for the permission-denied message, from method + path. */
export function graphAction(method: string, path: string[]): string {
  const [resource, , verb, , aliasVerb] = path;
  if (method === "GET" || method === "HEAD") return "view the knowledge graph";
  // /kinds/{id}/aliases/{label}[/promote]: the noun is the alias.
  if (resource === "kinds" && verb === "aliases") {
    return aliasVerb === "promote" ? "confirm this alias" : "reject this alias";
  }
  // /concepts/{id}/links: adding a link to a concept.
  if (resource === "concepts" && verb === "links") return "add a link";
  const noun = NOUNS[resource] ?? "concept";
  if (resource === "kinds" && verb === "promote") return "confirm this kind";
  if (resource === "kinds" && verb === "demote") return "return this kind to candidate";
  if (resource === "links" && verb === "promote") return "confirm this link";
  if (verb === "promote" || verb === "demote" || verb === "deprecate") return `${verb} this ${noun}`;
  if (path[1] === "merge") return resource === "kinds" ? "merge kinds" : "merge concepts";
  if (path[1] === "induce") return "induce kinds";
  if (method === "DELETE" && resource === "links") return "remove this link";
  if (method === "DELETE") return resource === "kinds" ? "reject this kind" : `tombstone this ${noun}`;
  if (method === "POST" && path.length === 1) return `create a ${noun}`;
  return `edit this ${noun}`;
}
