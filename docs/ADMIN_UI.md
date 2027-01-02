# Using the admin UI

This page explains how to find your way around openCG's admin UI, the web app at `http://localhost:3000` where you browse the catalogue, review the knowledge graph and run ingestion. Read it if you use the admin UI day to day and want to work faster, or if you need to know what the sign-in modes look like. Setting the stack up is covered in [`OPERATIONS.md`](./OPERATIONS.md).

## The layout

Every page has the same frame, so you always know where to look:

- **The sidebar** on the left lists the ten pages in four groups: Overview, then Explore (Graph, Ontology, Vectors, Entities), then Operate (Queries, Ingestion, Connect), then Test (Chat, Agent). The current page is highlighted.
- **"Search or jump to…"** at the top of the sidebar opens the [command palette](#the-command-palette).
- **The user menu** at the bottom of the sidebar shows who you are, and holds the theme, keyboard shortcuts, the help page and Sign out.
- **The page header** gives each page its title and a one-line description. Detail pages add a breadcrumb back to their list.

On a screen 768 pixels wide or more, you can collapse the sidebar to a narrow rail of icons with the control at its top or the `[` key. The admin UI remembers that choice the next time you load a page. On a narrower screen, such as a phone, the sidebar becomes a drawer: open it with the menu button in the top bar, which also has a button for the palette.

## The pages

| Page | What you can do there |
|---|---|
| Overview (`/`) | See recent queries, entity and candidate-edge counts, connectors and the top sources at a glance |
| Graph (`/graph`) | Explore an interactive map of the knowledge graph, browse concepts, review the relationships the extractor suggested and edit the relationship vocabulary |
| Ontology (`/ontology`) | Browse the vocabulary by kind, review the kinds the model proposed, and open a concept to read and edit its kind, definition, relationships and links, and to see where each came from |
| Vectors (`/vectors`) | Search the catalogue by meaning, and see each hit's score, source and snippet |
| Entities (`/entities`) | Browse and filter entities, open one for its detail and lineage, or tombstone it |
| Queries (`/queries`) | Read the audit log of recent retrievals: tokens, cost, the principal, latency and the assembled context |
| Ingestion (`/ingestion`) | Check the connectors, follow recent runs and start a git ingestion run |
| Connect (`/connect`) | Add openCG to your AI tool: one-click installs for Claude, VS Code and Cursor, and step-by-step instructions for every client |
| Chat (`/chat`) | Ask a question in plain language and see how the answer was built: the tools the model called, the context it read, the graph behind it and which document each citation came from |
| Agent (`/agent`) | Simulate an orchestrator agent: give a goal, see how it finds context in openCG and turns it into a plan of work for other agents (lookups real, actions simulated) |
| Help and status (`/help`) | Check that the services are answering, find the MCP endpoint, and look up a shortcut |

Help and status isn't in the sidebar. Reach it from the user menu, the palette, the `G` then `H` shortcut, or the "Check service status" link on an error page.

## Page by page

This section walks through each page with a screenshot, so you can see what to expect before you sign in. The screenshots use the synthetic Juniper Bay Financial Group corpus, a fictional bank that ships with the demo, so every name and figure is made up. The counts and times on your screen will differ. Where a page behaves differently for admins and readers, the section says so.

Two roles matter. A reader can search and browse what their access rules allow. An admin can also change things, such as editing a description or starting an ingestion run.

### Overview

![The Overview page: four summary tiles, a chart of audited retrievals per day and a list of the top sources.](images/admin-ui/overview.png)

Overview is the page you land on. It answers "is anything happening, and is the catalogue healthy?" in one glance.

- **Summary tiles:** recent queries, entities, candidate edges (relationships the graph proposed and nobody has reviewed yet) and connectors.
- **Query activity:** a chart of audited retrievals per day.
- **Top sources by entities:** which sources hold the most content. If the count can't be loaded, the card says so.

Everyone who can sign in sees the same page.

### Queries

![The Queries page: a table of recent audited retrievals showing time, principal, tool, query text, cost, latency and status.](images/admin-ui/queries.png)

Queries is the audit log of retrievals. Every time an AI tool or an agent asks openCG for context, a row appears with the time, who asked (the principal), which tool, the question, the estimated cost, the latency and whether it succeeded. Use it to check who is asking what, and what it costs.

Click a row to open its audit record.

![An audit record: who asked, the question, token usage, estimated cost by provider and the fragments in the final context.](images/admin-ui/query-detail.png)

The record shows the principal and the roles it held, the tool, the latency, a hash of the final context, the tokens used and the estimated cost by provider. It also shows how many candidates retrieval considered and which fragments made it into the final answer. Audit rows are append-only: nothing on this page edits or deletes them.

### Vectors

![The Vectors page: a search box, a table of token cost and a ranked list of matching fragments with scores and sources.](images/admin-ui/vectors.png)

Vectors searches the catalogue by meaning, not by exact words. Type a phrase, choose how many hits you want and press **Search**. Each hit shows its rank, title, source, address, a snippet and a similarity score. The page also shows which embedding model ran the search, and what it cost in tokens.

Use it to check whether a question can find the right documents. **Show neighbours** lists the fragments closest to a hit. Press `/` to jump to the search box.

Readers and admins can both run a search.

### Entities

![The Entities page: filters for source, classification and freshness above a table of entities.](images/admin-ui/entities.png)

Entities is the catalogue itself: every document, and every chunk cut from a document. Filter by source, classification or freshness, sort the list, and press **Apply**. The header says how many entities match. Click a title to open it.

![An entity page as an admin sees it: description with an Edit button, metadata, lineage and the document body.](images/admin-ui/entity-detail.png)

An entity page holds the document's description and understanding, its metadata (source, address, classification, freshness and timestamps), its lineage and its body. Lineage links a document to the chunks cut from it, or a chunk back to its parent. Admins can edit the description and tombstone the entity; tombstoning asks you to confirm.

![The same entity page as a reader sees it, without the Edit button.](images/admin-ui/entity-detail-reader.png)

A reader sees the same page without the **Edit** button and the admin actions. Documents a reader's access rules hide don't appear in the list at all.

### Graph

![The Graph page: a map of concepts and relationships, with depth controls and a concept search.](images/admin-ui/graph.png)

Graph shows the knowledge graph openCG extracted from your documents: concepts as nodes and relationships as lines. Four tabs split the work:

- **Map:** an interactive map of one concept and its neighbours, with a list of the concepts it shows and a switch for candidate relationships.
- **Concepts:** a searchable list of concepts, 50 at a time.
- **Candidates:** relationships the extractor proposed, waiting for a decision.
- **Vocabulary:** the relationship types the graph uses.

Click a concept to open its [concept panel](#the-concept-panel). Reviewing candidates and editing the vocabulary are admin actions; readers can explore the map and the concepts. [The Graph page](#the-graph-page) explains each tab in detail.

### Ontology

Ontology shows the same concepts as Graph, but as the domain's vocabulary: grouped by kind, the sort of thing each concept is, such as "Payment rail" or "Regulatory control". Pick a kind in the tree to list its concepts, or search across every kind. Open a concept for its definition, relationships, links and where each came from, or open **Review kinds** to check the kinds the model proposed.

Confirming, renaming and merging kinds, and editing concepts and links, are admin actions; readers can browse everything their access rules allow. [The ontology](#the-ontology) covers the page in detail.

### Ingestion

![The Ingestion page: connector cards, a Run now form for a git repository and an empty run history.](images/admin-ui/ingestion.png)

Ingestion is where content comes in. The connector cards show which connectors this deployment supports, such as git, a custom API and the web, and which are not yet available. **Run now** takes a git repository address and starts an ingestion run. Run history lists past runs, which you can filter by source and status.

Starting a run is an admin action. [`OPERATIONS.md`](./OPERATIONS.md) covers ingestion in depth.

### Chat

![The Chat page: example questions, a question box and a panel for inspecting an answer.](images/admin-ui/chat.png)

Chat answers a question in plain language and shows its working. Pick an example or type your own, press **Ask**, then open the inspector to see the tools the model called, the context it read and where each citation came from. It sees only what your account may read. [Asking a question in Chat](#asking-a-question-in-chat) explains the inspector tab by tab.

### Agent

![The Agent page: a simulation banner, a goal box, an optional input and a list of downstream agents.](images/admin-ui/agent.png)

Agent simulates an orchestrator: you give it a goal, and it looks for context in openCG and turns what it finds into a plan of work for other agents. The lookups are real, and the actions are simulated and never run. Use it to judge whether openCG gives an orchestrator the right context. [Running an agent](#running-an-agent) covers the form and the inspector.

### Connect

![The Connect page: this deployment's MCP endpoint and a tab for each AI tool.](images/admin-ui/connect.png)

Connect shows the MCP endpoint and a ready-made configuration for each AI tool, with one-click installs where the tool supports them. [Connecting an AI tool](#connecting-an-ai-tool) has the details.

### Help and status

![The Help and status page: service status, the MCP endpoint and the keyboard shortcuts.](images/admin-ui/help.png)

Help and status checks that the services are answering and shows the MCP endpoint and the shortcuts. It works without internet access. [The help page](#the-help-page) describes it.

## The Graph page

The knowledge graph is the set of concepts openCG extracted from your documents and the relationships between them, such as "Ledger uses General ledger". The Graph page has four tabs: Map, Concepts, Candidates and Vocabulary. Move between them with the arrow keys, then press `Enter` to open one. Each tab has its own address, such as `/graph?tab=candidates`, so you can bookmark or share it.

### The map

The map draws one concept and its neighbours. When you open it without choosing a concept, it starts on the concept that appears most often among the 50 strongest confirmed relationships. If nothing is confirmed yet, it does the same with candidates, shows them, and says so. If the graph has no relationships at all, it lists a few concepts to start from instead.

Beside the map, a list names every concept it shows, with how many connections each has. Choosing a concept in the list, a node on the map or a result in the map's search moves the map there and opens the concept panel. A key under the toolbar explains the solid lines (confirmed) and the dashed ones (candidates), and the "Show candidate relationships" switch adds or hides the dashed ones.

### Concepts and vocabulary

The Concepts tab lists concepts 50 at a time, with Previous and Next at the bottom and the page number in the address. Search by name, and click a row to open the concept panel. The Vocabulary tab lists the relationship types the extractor may use; admins can add one, edit its description or deprecate it.

### Reviewing candidates

A candidate is a relationship the extractor suggested but nobody has confirmed. The Candidates tab is where you review them. Each one reads as a sentence, such as "Ledger uses General ledger", followed by what the relationship type means, what both concepts are, and the passage from your documents that supports it. Click either concept's name to open it in the concept panel.

Candidates are grouped by the document they came from, so you can review one document's suggestions together; a group that carries on from the previous page says "continued". Filter by relationship type, source document or extractor, or sort by confidence, newest or type. Each choice shows how many candidates it matches, and the filters stay in the address. Confidence shows as a bar on each row. When every candidate has the same confidence, the bars are hidden and a note says so, because the evidence is then the better guide.

As an admin, you review with three actions:

- **Promote** confirms the relationship, so it appears on the map.
- **Reject** removes it from the queue after you confirm. It's kept, tombstoned, with the reason "rejected in candidate review", and the audit log records who rejected it.
- **More actions** has Edit type (choose another relationship type), Open in map and Copy IDs.

To review many at once, tick their boxes, Shift-click to select a range, or use "Select all" on a group. A bar then offers Promote selected and Reject selected; rejecting asks once for the whole selection. If some fail, a single message counts what worked and what didn't, and the failed rows stay selected with the reason beside them. When nothing is left, the tab says "Nothing to review" and links to the map. You can also review from the keyboard; see [Keyboard shortcuts](#keyboard-shortcuts).

## The concept panel

A concept is a term the knowledge graph extracted from your documents, such as a product, a team or a policy. Clicking a concept on the Graph page opens its details in a panel on the right, over the page you were on, so you keep your place in the list or map. Concepts open the panel from a node on the map, the map's search and concept list, a row on the Concepts tab, and either name in a candidate.

The panel shows, for the concept:

1. Its description, aliases, how many relationships point in and out, the extractor that found it, and when it was added.
2. Its source documents, linked to their entity pages, each with its description and quality score. The first one also shows its understanding, which you can rate, and admins can edit its description there.
3. Its relationships, confirmed and candidate, each read as a sentence such as "Ledger uses General ledger", with the passage that supports it and links to the documents it came from.

Click a concept's name inside a relationship to show that concept in the panel; on the map, the map moves to it as well. The arrow at the top left goes back, up to ten concepts. Admins get Promote, Demote, Edit and Tombstone at the bottom of the panel, and "Merge into…" in its menu, which merges concepts you pick by name into this one. From the Concepts tab, "Open in map" shows the concept on the map.

The panel is part of the page's address, as `concept=<id>`, so you can share a link that opens it. Press Esc, the close button or your browser's Back button to close it; focus returns to what you clicked. A concept you can't see, because it doesn't exist or its documents are hidden from you, shows "Concept not available" and nothing else.
## The ontology

The knowledge graph holds concepts: the terms your documents talk about. The ontology page groups them by **kind**, the sort of thing each one is, such as "Payment rail" or "Regulatory control". Kinds nest, so "Wire" can sit under "Payment rail". Use the page to browse the vocabulary, check what the model proposed, and correct it. It reads the same graph as the Graph page, but as lists and pages rather than a map.

### Browsing

1. Open **Ontology** in the sidebar, or press `G` then `K`.
2. Pick a kind in the tree on the left. Its concepts appear on the right, with their aliases and whether each is confirmed or a candidate. Kinds with narrower kinds have an arrow to open them.
3. Type in the search box (or press `/`) to find concepts by name across every kind. The results are grouped under their kinds, and "Unkinded" comes last.

On a phone, the tree is behind the "Kind" button at the top of the list. The address holds your choices, so you can share a link to any view.

Click a concept's name to see it in the panel on the right without leaving the list; press `Esc` to close it. "Open full page" in the panel takes you to the concept's own page.

### A concept's page

A concept's page shows, in order:

- its definition, aliases and kind, with the kinds above it in the breadcrumb;
- broader and narrower concepts, and its other relationships, grouped by type;
- its links to documents, code files and web addresses;
- its lineage: where it came from, newest first, with the document, the model or the person behind each step.

Use **Assign kind** to set or clear its kind, **Edit** to change its definition and aliases, and the menu beside them to promote, demote or tombstone it. **Add link** links the concept to a document it came from, to another document by its ID, or to a web address. Each link has Promote, Reject, Edit and Remove actions, and "Where this came from" loads that link's own lineage.

Each relationship has a small menu. It can promote, demote or remove the relationship, change its type, or make the other concept broader or narrower by re-typing the relationship as `broader`. The page doesn't create a relationship from nothing: a relationship needs the evidence an extraction found, so a new one comes from re-extraction or an import.

### Reviewing kinds

**Kinds** (the "Review kinds" button on the Ontology page) lists the kinds the model proposed, candidates first, with a definition, up to three example concepts and any proposed aliases. For each candidate you can:

- **Confirm** it. Its proposed aliases stay candidates until you review them.
- **Reject** it, after a confirmation.
- **Rename** it, or **edit its definition**. A rename keeps the old name as an alias.
- **Change parent**, or pick "No parent" to make it a top-level kind.
- **Merge into…** another kind. Every concept of this kind moves to the target, this kind is removed, and its names become aliases of the target.

A kind's own page adds its narrower kinds, its concepts and its lineage. Each proposed alias there has Promote and Reject, and Reject tells the model not to propose that alias for the kind again.

### Who sees what

What you see depends on which documents you may read. The pages show exactly what the graph returned for you and say nothing about what it left out:

- A concept or kind you can't see looks the same as one that doesn't exist: the page says it can't be found.
- A concept whose kind you can't see shows "No kind", and a kind whose parent you can't see sits at the top level.
- Lists have no totals, so a total can't hint at hidden rows. Empty lists say "to show", as in "No kinds to show".
- When the access policy service is down, the page says so instead of showing partial data.

When you write text, remember who reads it. A definition or alias you write on a concept is shown to everyone who can see that concept. A kind name you write is shown to everyone who can read the graph, even readers who can't see the documents the kind was induced from. Each dialog says so beside the field.

Everyone sees the edit buttons. If your role can't make a change, the admin UI tells you which action was refused and leaves the page as it was.


## Searching by meaning on Vectors

The Vectors page finds the passages in your catalogue closest in meaning to what you type, even when they share no words with it. A passage is one chunk of a document, the unit openCG indexes. Each search turns your text into a vector once, then compares it with every passage you may read.

1. Type what you're looking for in "Search the catalogue…", or press `/` to jump there.
2. Optionally change the number of results, from 1 to 100 (10 by default).
3. Press **Search**. The results appear with a line such as "10 passages from 8 documents".

Every search is part of the page's address, as `/vectors?q=<text>&k=<number>`, so you can bookmark it or share it with someone who has the same access. Your browser's Back and Forward buttons move between your earlier searches and show their results again without searching a second time. A search link opened from another website only fills in the field: it runs when you press **Search**.

### Reading the results

Each result is one document, in the order of its best passage, so a document appears once even when several of its passages match. A result shows:

- the document's title, which opens its entity page, with its source, classification and location;
- its best passage, with its rank among all the passages, its score to four decimal places and a "Passage N" link that opens that chunk's entity page;
- "N more passages from this document", which reveals the document's other matches.

"More like this" on any passage runs a new search for that passage's text, with the same number of results, so you can explore what sits near it. It's an ordinary search, so Back returns you to where you were.

Under the count, the usage line says what the search spent: the embedding model, the provider, the query tokens and the estimated cost, with the cost by provider beneath. Open "What's this?" for a one-line explanation.
## Asking a question in Chat

The Chat page shows how openCG builds an answer, so you can check where it came from. It is the first page in the Test group of the sidebar, before [Agent](#running-an-agent). Open it at `/chat`, with `G` then `T`, or with "Ask a question" in the palette; the old address `/sandbox` redirects here. Type a question and press **Ask** (or `Ctrl+Enter`). A chat model reads your question, calls the same retrieval tools an AI tool can call, and answers with citations such as `F1`. It sees only what your account may read.

Before your first question the page offers three examples. Pick one, or write your own. The page shows these states instead of an answer when something stops it:

- **Not set up:** the chat page needs a chat model that supports tool calling. [`OPERATIONS.md`](./OPERATIONS.md#answer-sandbox) says how to turn it on.
- **Hourly limit reached:** the page says how long to wait.
- **Already running:** you can have one question in flight at a time.
- **The model didn't answer:** the provider failed or timed out. Ask again.

Under the question box, a **Model** menu lists the chat models your administrator has made available to you. It starts on the default; pick another before you ask, and each answer shows the name of the model that wrote it. A model that can't be used is greyed out with the reason. With only one model, the page shows its name instead of a menu. The choice lasts for the tab and is not saved.

Answers are plain text. Markup in an answer shows as characters, never as formatting or links. Answers come from a model and can be wrong, so check the sources.

Each answer has an inspector with four tabs. On a phone it opens as a full-screen sheet from the **Inspect** button.

| Tab | What it shows |
|---|---|
| Reasoning | Each model turn, tool call and tool result, in order. Open a step for its arguments and the exact text the model received. If the model returns its own reasoning, it appears here; openCG never writes one for it. |
| Context window | How this context was built, then every block of the model's last call in order, with tokens by kind. |
| Sources | The fragments the tools returned, grouped by tool call: label, title, source, URI, classification, score and tokens, marked cited or unused. Each has a one-sentence reason it was chosen. Each links to its entity and to the audit record of the retrieval. |
| Graph | The knowledge-graph concepts and relationships involved in the answer, drawn as a map. |

Click a citation such as `F1` in an answer to open Sources with that fragment highlighted. A citation with no matching fragment is marked with a question mark. Under each answer you see the model, tokens, estimated cost and time, and **Copy trace** copies every event as JSON. **New conversation** clears the history. The conversation lives in your browser tab only, so a reload clears it. The pipeline keeps the audit rows of the retrievals and no transcript.

### Why a source was chosen

Under each source in the Sources tab, one sentence says why retrieval kept it, for example "2nd by meaning (0.81), 1st by keywords; kept within the budget". The sentence is labelled "Computed by openCG": openCG writes it from the retrieval's own ranks and scores, and the model never sees it or writes it.

### How this context was built

At the top of the Context window tab, a funnel counts the candidates at each retrieval stage, from the searches by meaning and by keywords, through merging, to what was returned. It also counts what was dropped and why: replaced by a newer version, beyond the top results, cut by reranking, near-duplicates, and cut to fit the token budget (with the titles). A count for content removed by access rules appears only if you are an administrator. Every count covers only what your account may read, so no number reveals content you can't see.

### Reading the Graph tab

The Graph tab draws the concepts and relationships behind an answer. Each concept has one of three roles, labelled in the tab:

| Role | What it means |
|---|---|
| Used by the model | Concepts the model's own graph-traversal calls returned |
| Added by retrieval | Concepts retrieval added by itself. This is always empty today, because retrieval doesn't use the graph yet |
| Linked to your sources (not used to build this answer) | Concepts whose evidence is one of the fragments in the context. They show what the graph knows about your sources, not what shaped the answer |

Beside the map, a list of the same concepts works with the keyboard; each entry links to that concept on the Graph page. Concepts and relationships follow the same access rules as the Graph page, and a very large result is trimmed with a note saying how many were left out.

## Running an agent

The Agent page simulates the orchestrator agent that would sit outside openCG: it takes a goal, finds the right context in openCG and turns it into a plan of work for other agents. Use it to see how well openCG's context serves such an orchestrator. The lookups are real. The actions are simulated and never executed.

The run form has the same **Model** menu as Chat, and the plan's header shows which model produced it.

A banner on the page says so. Here is what is real and what isn't:

| Part | What happens |
|---|---|
| openCG lookups (`retrieve_for_context`, `traverse_graph`, `lookup_graph`) | Run for real as you, with the same access rules and audit rows as an AI tool's calls |
| Actions for other agents | Simulated. Nothing is executed, no other system is called and no audit row is written |

Open the page at `/agent`, with `G` then `A`, or with "Run an agent" in the palette.

To run one:

1. Write the goal, up to 1,000 characters.
2. Optionally add an input, text or JSON, up to 20,000 characters. It is used for this run only and is never stored or written to audit rows, although the agent's searches may quote it.
3. Check the list of downstream agents, which the orchestrator may hand work to. It starts with `payments-agent`, `notify-agent` and `case-agent`. Edit, add or remove entries: each has a name (1 to 80 characters) and a description (up to 500), and the list holds at most 20 by default. The model reads them as data.
4. Press **Run**. Success is a numbered plan appearing, then steps arriving as the agent works.

A run stops after 12 tool calls or 180 seconds by default, and simulated actions count against the call limit. Your administrator can raise the call limit to 24. The page shows the same "not set up", "hourly limit" and "already running" states as Chat, and you can have one Chat or Agent request in flight at a time.

The inspector has four tabs, in this order:

- **Context gathered:** start here. It shows everything retrieved for the goal, grouped by step, with the reason each piece was chosen, which work items and findings rely on it, and a "Not used in the plan" group for the rest. It answers whether openCG gave the orchestrator the right context.
- **Plan and steps:** the agent's numbered plan and its revisions with reasons, then each step with the intent stated before it, or "No intent stated". Reads are marked "openCG lookup". Simulated actions are marked "Simulated, not executed" and name the agent they were for. Steps are also flagged as dead ends, repeats or over budget.
- **Navigation:** the graph with the path of visits numbered in order, fragments as `F1` and graph concepts as `N1`, with an ordered list beside it.
- **Context window:** every block of the model call you pick.

The report appears as an orchestration plan. It has an outcome (done, partial or cannot complete), findings citing `F1` or `N1`, gaps and next actions. Its work items each show the agent, the action, the inputs, chips for the context they rely on and the work items they depend on. If the agent submits no report, the outcome is cannot complete with the reason "no report submitted". The footer shows steps used, tokens, estimated cost and time, and **Copy trace** copies every event as JSON.

Two labels tell you who wrote what. "The agent's own account; not verified" marks the plan, the intents and the report: the model wrote them, and openCG hasn't checked them. "Computed by openCG" marks the path, the sources, the reasons and the graph roles, which openCG works out from what the tools returned.

## Connecting an AI tool

The Connect page shows this deployment's MCP endpoint, the address AI tools use to reach openCG, and a tab for each AI tool: Claude Code, Claude Desktop, Cursor, VS Code, claude.ai, ChatGPT and other MCP clients. Each tab's configuration already has your endpoint in it, with a copy button.

Where a tool has an install link, its tab starts with a button: **Add to Claude** opens claude.ai's Add custom connector dialog with openCG filled in, **Install in VS Code** and **Add to Cursor** open those editors' install screens. You confirm in the tool before anything is added. ChatGPT has no install link, so its button opens ChatGPT's plugins page, with the name and address to paste. claude.ai and ChatGPT connect from their own servers, so their buttons stay off until the endpoint is a public HTTPS address.

If your identity provider doesn't let tools register themselves, open "My administrator gave me a client ID" and enter the client ID and callback port you were given; every configuration updates, and the values stay in your browser. Send a colleague straight to their tool with a link such as `/connect?client=vscode`.

## The command palette

The command palette is a search box for everything the admin UI can do. Open it with `⌘K` on a Mac or `Ctrl+K` elsewhere, even while you're typing in a field, or click "Search or jump to…". Then:

1. Type a few letters to filter the commands.
2. Move through them with the arrow keys.
3. Press `Enter` to run the highlighted command, or `Esc` to close the palette.

It holds these commands:

- **Go to** each page, including Ontology and Help and status.
- **Review candidate kinds:** opens the Kinds page on its candidates.
- **Page actions**, offered only on the page they belong to: on a concept page, Assign kind, Edit definition, Add link and Open this concept in the map; on a kind page, Confirm kind, Rename kind, Change parent and Merge kind into…. Each opens the dialog the page's buttons open.
- **Start a git ingestion run:** opens the Ingestion page with the repository URL field focused.
- **Browse concepts**, **Review candidate relationships** and **Manage relationship types:** open the Graph page's Concepts, Candidates and Vocabulary tabs.
- **Switch to light, dark or system theme.**
- **Collapse or expand sidebar**, and **Keyboard shortcuts.**
- **Sign out**, when you're signed in.

Whatever you type is also offered to three pages: "Search vectors for …" runs that vector search, "Find in ontology …" searches the ontology by kind, and "Find concept …" searches the graph's concepts. The palette sends nothing over the network until you run a command, so it opens instantly.

## Keyboard shortcuts

Press `?` anywhere outside a text field to see this list in the admin UI.

| Keys | What it does |
|---|---|
| `⌘K` or `Ctrl+K` | Open or close the command palette |
| `G` then `O` | Go to Overview |
| `G` then `G` | Go to Graph |
| `G` then `K` | Go to Ontology |
| `G` then `V` | Go to Vectors |
| `G` then `E` | Go to Entities |
| `G` then `Q` | Go to Queries |
| `G` then `I` | Go to Ingestion |
| `G` then `C` | Go to Connect |
| `G` then `T` | Go to Chat |
| `G` then `A` | Go to Agent |
| `G` then `H` | Go to Help and status |
| `/` | Focus the page's search field |
| `[` | Collapse or expand the sidebar |
| `?` | Show keyboard shortcuts |
| `Esc` | Close the open dialog, palette or drawer |
| `J` | Next candidate |
| `K` | Previous candidate |
| `P` | Promote the current candidate |
| `R` | Reject the current candidate |
| `X` | Select or clear the current candidate |
| `Shift+X` | Select from the last selected candidate to the current one |

How they behave:

- **Sequences:** for the "Go to" shortcuts, press `G`, let go, then press the second key within one second.
- **Fields are safe:** single-key shortcuts never fire while you're typing in a field, so typing "ge" in a search box stays text. `⌘K`, `Ctrl+K` and `Esc` work everywhere.
- **The page search:** `/` works on pages with a search field: Vectors, Ontology, Kinds, the graph's map and its Concepts tab. Elsewhere the key does what your browser normally does with it.
- **Candidate review:** `J`, `K`, `P`, `R` and `X` work only on the graph's Candidates tab. `R` asks you to confirm before it rejects.
- **Turning them off:** if you use speech input or your screen reader's own single-key commands, switch off "Single-key shortcuts" in the shortcuts dialog. This browser remembers the setting, and `⌘K`, `Ctrl+K` and `Esc` keep working.

## Themes

The admin UI has a light and a dark theme. Choose Light, Dark or System from the user menu or the palette. System, the default, follows your operating system's setting and changes when it does. The admin UI keeps your choice in this browser.

## The help page

The Help and status page (`/help`) works without internet access, which matters where the admin UI runs on a closed network. It has three parts:

- **Service status:** whether the pipeline and the ingestion service are answering. Start here when a page shows an error.
- **Connect an AI tool:** the MCP endpoint, with a button to copy it, and short steps for Claude Code, Claude Desktop and Cursor. The endpoint is the MCP server's public URL with `/mcp` added, for example `http://localhost:8181/mcp`. The page shows it when `OPENCG__MCP__PUBLIC_URL` is set, which Docker Compose does by default; otherwise it says where to find it. [`MCP.md`](./MCP.md) has the full connection guide.
- **Keyboard shortcuts:** the same list as above.

## Loading, errors and missing pages

While a page loads, its header appears straight away and grey placeholders hold the space for the content, so nothing jumps when the data arrives.

If a page can't load, it says so instead, with three things to try:

1. Select **Retry**, which loads the page again without a full reload.
2. Select **Check service status** to see which service isn't answering.
3. If you report the problem, include the **Reference** shown on the page. It matches a line in the admin UI's server log, or in your browser's console when the error happened in the browser.

An address that doesn't exist, such as a mistyped entity link, shows a "We couldn't find that page" message with links back to the Overview and the help page.

## Sign-in modes

The admin UI runs in one of two modes, chosen by `OPENCG__AUTH__MODE`. [Authentication and access control](./OPERATIONS.md#authentication-and-access-control) explains how to set each one up.

| Mode | What you see |
|---|---|
| `oidc` | You sign in through your organisation's identity provider. The user menu shows your name and roles, and has Sign out, which the palette offers too. An action your role doesn't allow shows a "permission denied" message rather than failing silently. |
| `none` | There's no sign-in. A banner on every page reads "Unauthenticated mode — local use only.", and its "Why?" link explains the risk: anyone who can reach the page can delete content and start ingestion runs. The user menu says "Local mode", and there's no Sign out. Use this mode only on your own machine. |

## Accessibility

The admin UI is built to work without a mouse and with assistive technology:

- **Skip link:** the first `Tab` on any page reveals "Skip to content", which moves focus past the sidebar to the page.
- **Visible focus:** every control shows a focus ring when you reach it with the keyboard.
- **Contrast:** text and controls meet WCAG 2.2 AA contrast in both themes.
- **Reduced motion:** if your operating system asks for reduced motion, the admin UI turns its animations off.
