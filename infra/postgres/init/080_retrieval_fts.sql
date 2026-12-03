-- Keyword search with English stemming (improve-retrieval-basics, design D2).
--
-- One stored, weighted text-search column, so the index and the query share a
-- single definition: the title weighs more (A) than the body (B). The lexical
-- leg of hybrid retrieval matches any of the query's lexemes against it and
-- ranks with ts_rank_cd. The older 'simple' expression index stays for the
-- `retrieval.basics.english_fts: false` ablation switch.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=080_retrieval_fts.sql
-- Adding a stored column rewrites the table once (seconds at demo scale).

ALTER TABLE opencg.entity ADD COLUMN IF NOT EXISTS search_tsv tsvector
  GENERATED ALWAYS AS (
    setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
    setweight(to_tsvector('english', body), 'B')
  ) STORED;

CREATE INDEX IF NOT EXISTS entity_search_tsv_ix ON opencg.entity USING gin (search_tsv);
