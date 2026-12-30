-- privacydatamap-reviews-eu (D1, restricted to the EU). No email addresses are ever stored.
CREATE TABLE IF NOT EXISTS reviews (
  id            TEXT PRIMARY KEY,
  domain        TEXT NOT NULL,              -- integration domain reviewed
  entry_hash    TEXT NOT NULL,              -- version of the entry that was checked
  source        TEXT NOT NULL CHECK (source IN ('email', 'github')),
  reviewer_hash TEXT NOT NULL,              -- HMAC of the normalised email, or of the GitHub user id
  answers       TEXT NOT NULL,              -- JSON: statement id -> yes | no | missing | fixed (disputed, then corrected)
  comment       TEXT NOT NULL DEFAULT '',
  ip_hash       TEXT,                       -- HMAC of the connection (IPv4 address, IPv6 /64), cleared after 30 days
  status        TEXT NOT NULL CHECK (status IN ('pending', 'confirmed', 'held')),
  token_hash    TEXT,                       -- SHA-256 of the confirmation token, cleared on use
  created_at    INTEGER NOT NULL,
  confirmed_at  INTEGER,
  ref           TEXT,                       -- github:#<issue>, or github:reviews/<path> for a review file
  net_hash      TEXT,                       -- HMAC of the network block (IPv4 /24, IPv6 /48), cleared after 90 days
  held_reason   TEXT,                       -- network | burst | quick | no_sources | disputes | servers, when held
  quotes        TEXT NOT NULL DEFAULT '',   -- JSON: disputed statement id -> what the reviewer pasted from the source
  servers       TEXT NOT NULL DEFAULT '',   -- JSON: verdict (fits | doesnt_fit | cant_tell), version, note. Review files only. Never published
  carried_from  TEXT                        -- the old version, if this review was carried across to the fixed questions
);
-- Added 30 December 2026. A database from before needs these once, by hand, before the Worker that uses them:
--   ALTER TABLE reviews ADD COLUMN servers TEXT NOT NULL DEFAULT '';
--   ALTER TABLE reviews ADD COLUMN carried_from TEXT;
CREATE INDEX IF NOT EXISTS reviews_token ON reviews (token_hash);
CREATE INDEX IF NOT EXISTS reviews_entry ON reviews (domain, entry_hash, status);
CREATE INDEX IF NOT EXISTS reviews_ip ON reviews (ip_hash, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS reviews_ref ON reviews (ref) WHERE ref IS NOT NULL;
CREATE INDEX IF NOT EXISTS reviews_net ON reviews (domain, entry_hash, net_hash);
CREATE INDEX IF NOT EXISTS reviews_reviewer_time ON reviews (reviewer_hash, created_at);
CREATE INDEX IF NOT EXISTS reviews_time ON reviews (created_at);
CREATE INDEX IF NOT EXISTS reviews_net_time ON reviews (net_hash, created_at);
-- One review per person per entry version, even if two arrive at the same moment.
CREATE UNIQUE INDEX IF NOT EXISTS reviews_once ON reviews (domain, entry_hash, reviewer_hash) WHERE status IN ('confirmed', 'held');

-- What we make of a disputed review, or of a comment on one that agrees, for the maintainer to decide on. See docs/DISPUTES.md. Deleted with the review, or once it is settled.
CREATE TABLE IF NOT EXISTS dispute_analysis (
  review_id   TEXT PRIMARY KEY,
  review_at   INTEGER NOT NULL,             -- the review's confirmed_at when it was read: a later edit makes this stale
  entry_hash  TEXT NOT NULL,                -- version of the entry it was compared with
  analysis    TEXT NOT NULL,                -- JSON, checked by scripts/disputes.py
  written_at  INTEGER NOT NULL,
  wording     TEXT,                         -- JSON: the wording the maintainer accepted, statement id -> fields
  accepted_at INTEGER,                      -- when they accepted it; published by the next daily run
  problem     TEXT,                         -- why accepted wording couldn't be published
  settled_at  INTEGER                       -- a comment on a review that disputes nothing was dealt with
);

-- Disputes about our own entry (privacy_data_map) that the maintainer turned down, with his reason. Published on the entry.
-- Nothing about the reviewer or their words, and no link to the review, which is deleted. Kept as long as the entry exists.
CREATE TABLE IF NOT EXISTS own_decisions (
  id         INTEGER PRIMARY KEY,
  day        TEXT NOT NULL,                 -- when it was turned down, UTC
  statements TEXT NOT NULL,                 -- JSON: ids of the disputed statements, or ["github"] for the whole entry
  reason     TEXT NOT NULL                  -- the maintainer's own words
);

-- GitHub reviews that were withdrawn, so that editing the closed issue doesn't bring one back. Deleted after a year.
CREATE TABLE IF NOT EXISTS withdrawn (
  ref           TEXT PRIMARY KEY,           -- github:#<issue> or github:reviews/<path>
  domain        TEXT,                       -- entry and version reviewed, if the review had been recorded
  entry_hash    TEXT,
  reviewer_hash TEXT NOT NULL,              -- HMAC of the GitHub user id
  by_maintainer INTEGER NOT NULL,           -- 1 if someone other than the author closed the issue or deleted the file
  withdrawn_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS withdrawn_reviewer ON withdrawn (reviewer_hash, domain, entry_hash);

-- Requests to add an integration. No personal data: a domain and counts.
CREATE TABLE IF NOT EXISTS requests (
  domain    TEXT PRIMARY KEY,               -- integration domain, from site/data/integrations.json
  count     INTEGER NOT NULL DEFAULT 0,     -- networks that asked
  first_at  INTEGER NOT NULL,
  last_at   INTEGER NOT NULL
);
-- One counted request per network per domain; rows deleted after 30 days.
CREATE TABLE IF NOT EXISTS request_log (
  domain     TEXT NOT NULL,
  net_hash   TEXT,                          -- HMAC of the network block (IPv4 /24, IPv6 /48)
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS request_log_net ON request_log (net_hash, created_at);
CREATE INDEX IF NOT EXISTS request_log_domain ON request_log (domain, net_hash);
CREATE INDEX IF NOT EXISTS request_log_time ON request_log (created_at);

-- Links to privacy policies sent for integrations on /no-policy/. Deleted after 90 days.
CREATE TABLE IF NOT EXISTS policy_submissions (
  domain     TEXT NOT NULL,
  url        TEXT NOT NULL,                 -- https link only
  net_hash   TEXT,                          -- HMAC of the network block, cleared after 30 days
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS policy_submissions_net ON policy_submissions (net_hash, created_at);
CREATE INDEX IF NOT EXISTS policy_submissions_domain ON policy_submissions (domain, url);

-- Sharing from Home Assistant (opt-in, off by default). See worker/share.js.
-- WITHOUT ROWID: rows are kept in key order, so the order they arrived in isn't recorded.

-- Weekly totals of health reports. The reports themselves are never stored. Deleted after 400 days.
CREATE TABLE IF NOT EXISTS share_totals (
  week  TEXT NOT NULL,                      -- Monday, UTC
  field TEXT NOT NULL,
  value TEXT NOT NULL,
  n     INTEGER NOT NULL,
  PRIMARY KEY (week, field, value)
) WITHOUT ROWID;
-- Which connections already reported this week. A new fingerprint each week; deleted after 8 days.
CREATE TABLE IF NOT EXISTS share_seen (
  home_hash TEXT PRIMARY KEY,               -- HMAC of the week and the connection (IPv4 address, IPv6 /64)
  day       TEXT NOT NULL
) WITHOUT ROWID;
-- Answers: which integration uses an address, as a hash of the pair. Deleted after 100 days.
CREATE TABLE IF NOT EXISTS share_answers (
  hash      TEXT NOT NULL,                  -- PBKDF2 of "domain|integration"
  home_hash TEXT NOT NULL,                  -- HMAC of this answer and the network block, so one home's answers don't match
  day       TEXT NOT NULL,
  PRIMARY KEY (hash, home_hash)
) WITHOUT ROWID;
-- The names behind a hash, accepted only once 10 networks sent it.
CREATE TABLE IF NOT EXISTS share_names (
  hash        TEXT PRIMARY KEY,
  domain      TEXT NOT NULL,
  integration TEXT NOT NULL,
  day         TEXT NOT NULL
) WITHOUT ROWID;
-- How much one network sent today, of any kind. A new fingerprint each day; deleted after a day or two.
CREATE TABLE IF NOT EXISTS share_rate (
  net_hash TEXT PRIMARY KEY,                -- HMAC of the day and the network block
  day      TEXT NOT NULL,
  n        INTEGER NOT NULL
) WITHOUT ROWID;
