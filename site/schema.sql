-- privacydatamap-reviews (D1). No email addresses are ever stored.
CREATE TABLE IF NOT EXISTS reviews (
  id            TEXT PRIMARY KEY,
  domain        TEXT NOT NULL,              -- integration domain reviewed
  entry_hash    TEXT NOT NULL,              -- version of the entry that was checked
  source        TEXT NOT NULL CHECK (source IN ('email', 'github')),
  reviewer_hash TEXT NOT NULL,              -- HMAC of the normalised email, or of the GitHub user id
  answers       TEXT NOT NULL,              -- JSON: statement id -> yes | no | missing
  comment       TEXT NOT NULL DEFAULT '',
  ip_hash       TEXT,                       -- HMAC of the IP, cleared after 30 days
  status        TEXT NOT NULL CHECK (status IN ('pending', 'confirmed', 'held')),
  token_hash    TEXT,                       -- SHA-256 of the confirmation token, cleared on use
  created_at    INTEGER NOT NULL,
  confirmed_at  INTEGER,
  ref           TEXT,                       -- github:#<issue> for GitHub reviews
  net_hash      TEXT,                       -- HMAC of the network block (IPv4 /24, IPv6 /48), cleared after 90 days
  held_reason   TEXT                        -- network | burst | quick | no_sources, when held
);
CREATE INDEX IF NOT EXISTS reviews_token ON reviews (token_hash);
CREATE INDEX IF NOT EXISTS reviews_entry ON reviews (domain, entry_hash, status);
CREATE INDEX IF NOT EXISTS reviews_ip ON reviews (ip_hash, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS reviews_ref ON reviews (ref) WHERE ref IS NOT NULL;
CREATE INDEX IF NOT EXISTS reviews_net ON reviews (domain, entry_hash, net_hash);
CREATE INDEX IF NOT EXISTS reviews_reviewer_time ON reviews (reviewer_hash, created_at);
CREATE INDEX IF NOT EXISTS reviews_time ON reviews (created_at);
