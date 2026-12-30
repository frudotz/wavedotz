CREATE TABLE projects(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, source_key TEXT UNIQUE,
  status TEXT NOT NULL DEFAULT 'active', active_revision INTEGER NOT NULL DEFAULT 0,
  rights TEXT NOT NULL DEFAULT 'unknown', cloud_audio INTEGER NOT NULL DEFAULT 0);
CREATE TABLE revisions(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), number INTEGER NOT NULL,
  parent_id TEXT REFERENCES revisions(id), snapshot_hash TEXT NOT NULL, snapshot TEXT NOT NULL,
  flp_artifact_id TEXT, reason TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
  UNIQUE(project_id, number));
CREATE TABLE artifacts(
  id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id), revision_id TEXT REFERENCES revisions(id),
  kind TEXT NOT NULL, relative_path TEXT NOT NULL, sha256 TEXT NOT NULL, media TEXT NOT NULL DEFAULT '{}',
  rights TEXT NOT NULL DEFAULT 'unknown', status TEXT NOT NULL DEFAULT 'complete', created_at TEXT NOT NULL);
CREATE TABLE runs(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), base_revision INTEGER NOT NULL,
  prompt TEXT NOT NULL, mode TEXT NOT NULL, scope TEXT NOT NULL, budget TEXT NOT NULL, provider TEXT,
  status TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
  plan TEXT, start_at TEXT NOT NULL, end_at TEXT);
CREATE TABLE events(
  run_id TEXT NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL, type TEXT NOT NULL, task_id TEXT,
  revision INTEGER, at TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, seq));
CREATE TABLE tasks(
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), role TEXT NOT NULL, provider TEXT NOT NULL,
  model TEXT NOT NULL, prompt_version TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
  memory_ids TEXT NOT NULL DEFAULT '[]', error TEXT NOT NULL DEFAULT '', started_at TEXT NOT NULL, ended_at TEXT);
CREATE TABLE operations(
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), plan_id TEXT NOT NULL, position INTEGER NOT NULL,
  type TEXT NOT NULL, payload TEXT NOT NULL, expected_revision INTEGER NOT NULL, before TEXT, after TEXT,
  status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', idempotency_key TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
CREATE TABLE analyses(
  id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL REFERENCES artifacts(id), algorithm_version TEXT NOT NULL,
  metrics TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(artifact_id, algorithm_version));
CREATE TABLE feedback(
  id TEXT PRIMARY KEY, revision_id TEXT NOT NULL REFERENCES revisions(id), decision TEXT NOT NULL,
  ratings TEXT NOT NULL, comment TEXT NOT NULL, target TEXT NOT NULL, genre TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TRIGGER feedback_immutable BEFORE UPDATE ON feedback
  BEGIN SELECT RAISE(ABORT, 'feedback degistirilemez'); END;
CREATE TABLE preferences(
  id TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY(id, version));
CREATE TABLE memory_docs(
  path TEXT PRIMARY KEY, note_id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL,
  genres TEXT NOT NULL DEFAULT '[]', content_hash TEXT NOT NULL, indexed_at TEXT NOT NULL);
CREATE VIRTUAL TABLE memory_fts USING fts5(path UNINDEXED, title, body, tokenize='unicode61 remove_diacritics 2');
CREATE TABLE eval_cases(
  id TEXT PRIMARY KEY, split TEXT NOT NULL CHECK(split IN ('personalization','holdout')), song_group TEXT NOT NULL,
  fixture TEXT NOT NULL, constraints TEXT NOT NULL);
CREATE TABLE eval_results(
  id TEXT PRIMARY KEY, suite_version TEXT NOT NULL, policy_version TEXT NOT NULL, case_id TEXT NOT NULL,
  metrics TEXT NOT NULL, passed INTEGER NOT NULL, human_score REAL, created_at TEXT NOT NULL);
CREATE TABLE provider_usage(
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL, task_id TEXT, provider TEXT NOT NULL, model TEXT NOT NULL,
  input_tokens INTEGER, output_tokens INTEGER, seconds REAL NOT NULL, cost REAL, currency TEXT, created_at TEXT NOT NULL);
CREATE TABLE jobs(
  name TEXT PRIMARY KEY, last_period TEXT NOT NULL, last_run_at TEXT NOT NULL, status TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '');
CREATE INDEX runs_project ON runs(project_id, start_at);
CREATE INDEX operations_run ON operations(run_id, position);
