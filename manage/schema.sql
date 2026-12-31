-- The management dashboard's own tables, in the same EU database as site/schema.sql. Additive only: nothing there changes.
-- LIVE since 31 December 2026, 08:08 UTC, and empty until the dashboard is. A change here has to be made in the live database by hand, before the code that needs it.
-- No email address is stored, and no token: only hashes.

CREATE TABLE IF NOT EXISTS people (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL,                 -- shown to the team and in the history
  role       TEXT NOT NULL CHECK (role IN ('helper', 'editor', 'owner')),
  status     TEXT NOT NULL CHECK (status IN ('invited', 'active', 'removed')),
  created_at INTEGER NOT NULL,
  last_at    INTEGER,                       -- last active, to the minute
  login_hash TEXT,                          -- fingerprint of the exact address that sign-in codes go to. Proven, never just typed in
  mails      INTEGER NOT NULL DEFAULT 0,    -- codes they asked us to send to an address since mails_from: ten a day at most
  mails_from INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS people_login ON people (login_hash) WHERE login_hash IS NOT NULL;
-- How we know a review is their own: the same keyed fingerprint the site stores with a review. Deleted when they leave.
CREATE TABLE IF NOT EXISTS person_identities (
  person_id TEXT NOT NULL,
  hash      TEXT NOT NULL,                  -- HMAC of "email:<normalised>" or "github:<id>", made by the site's Worker
  kind      TEXT NOT NULL CHECK (kind IN ('email', 'github')),
  shown     TEXT,                           -- the address or GitHub name itself, encrypted. Only that person is shown it. NULL: added before 31 December 2026
  PRIMARY KEY (person_id, hash)
) WITHOUT ROWID;
-- Companies they work for: no decisions about those. Deleted when they leave.
CREATE TABLE IF NOT EXISTS person_conflicts (
  person_id TEXT NOT NULL,
  company   TEXT NOT NULL,                  -- a company's name, or an integration's domain
  added_at  INTEGER NOT NULL,
  PRIMARY KEY (person_id, company)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS invitations (
  token_hash TEXT PRIMARY KEY,              -- SHA-256 of the token in the link
  person_id  TEXT NOT NULL,
  replaces   INTEGER NOT NULL DEFAULT 0,    -- 1: they lost their way in. Using it removes every old passkey and the authenticator app
  login_hash TEXT NOT NULL,                 -- fingerprint of the exact address it went to: it becomes the one for signing in
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS invitations_person ON invitations (person_id);

CREATE TABLE IF NOT EXISTS passkeys (
  id         TEXT PRIMARY KEY,              -- credential id, base64url
  person_id  TEXT NOT NULL,
  public_key TEXT NOT NULL,                 -- COSE key, base64url. Public, so not a secret
  counter    INTEGER NOT NULL,
  transports TEXT NOT NULL DEFAULT '[]',
  created_at INTEGER NOT NULL,
  used_at    INTEGER
);
CREATE INDEX IF NOT EXISTS passkeys_person ON passkeys (person_id);
-- An authenticator app, such as 1Password. One for each person.
CREATE TABLE IF NOT EXISTS totp (
  person_id  TEXT PRIMARY KEY,
  secret     TEXT NOT NULL,                 -- encrypted (AES-GCM) with TOTP_KEY, which only the Worker has
  last_step  INTEGER NOT NULL,              -- the half-minute of the last code used: a code works once
  created_at INTEGER NOT NULL,
  used_at    INTEGER,
  fails      INTEGER NOT NULL DEFAULT 0,    -- wrong codes since fails_from: after five, codes stop for an hour, then four, then a day
  fails_all  INTEGER NOT NULL DEFAULT 0,    -- wrong codes since the last right one: decides how long
  fails_from INTEGER NOT NULL DEFAULT 0,
  mails      INTEGER NOT NULL DEFAULT 0,    -- codes emailed since mails_from, to browsers we don't know: twenty a day at most
  mails_from INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;
-- Browsers someone has signed in with before. They have their own allowance of emailed codes, so that a stranger who asks for
-- many can't use up the real person's. It opens nothing by itself. Forgotten after 180 days.
CREATE TABLE IF NOT EXISTS known_browsers (
  hash       TEXT PRIMARY KEY,              -- SHA-256 of the cookie
  person_id  TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  mails      INTEGER NOT NULL DEFAULT 0,
  mails_from INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS known_browsers_person ON known_browsers (person_id);
-- Who signed in, when and how, for that person and the owner. Deleted after 90 days.
CREATE TABLE IF NOT EXISTS signins (
  person_id TEXT NOT NULL,
  at        INTEGER NOT NULL,
  how       TEXT NOT NULL CHECK (how IN ('passkey', 'code', 'code_refused'))
);
CREATE INDEX IF NOT EXISTS signins_person ON signins (person_id, at);
-- Each is used once, within minutes, by the browser it was given to.
CREATE TABLE IF NOT EXISTS challenges (
  hash       TEXT PRIMARY KEY,              -- SHA-256 of the challenge, or of something random
  flow_hash  TEXT NOT NULL,                 -- SHA-256 of the browser's flow cookie
  purpose    TEXT NOT NULL CHECK (purpose IN ('register', 'signin', 'code', 'totp', 'address')),
  person_id  TEXT,                          -- who is registering
  via        TEXT,                          -- invitation hash, 'setup' or 'signed-in'; for 'code', 'known' if the browser is
  name       TEXT,                          -- the first owner's name, for 'setup'
  secret     TEXT,                          -- 'totp': the new secret, encrypted, until its first code proves that it arrived
  mail_hash  TEXT,                          -- of the flow cookie and the emailed code, with a key that isn't in the database
  email_hash TEXT,                          -- 'totp' and 'address': fingerprint of the address being proven, as in reviews
  login_hash TEXT,                          -- 'totp': the same, of the exact address
  shown      TEXT,                          -- 'totp' and 'address': the address, encrypted, for person_identities.shown
  tries      INTEGER NOT NULL DEFAULT 0,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS challenges_expires ON challenges (expires_at);
CREATE INDEX IF NOT EXISTS challenges_flow ON challenges (flow_hash);
CREATE TABLE IF NOT EXISTS sessions (
  hash       TEXT PRIMARY KEY,              -- SHA-256 of the cookie
  person_id  TEXT NOT NULL,
  created_at INTEGER NOT NULL,              -- ends 12 hours after this
  seen_at    INTEGER NOT NULL,              -- ends an hour after this
  auth_at    INTEGER NOT NULL,              -- last time the passkey or a code was used
  change_hash  TEXT,                        -- SHA-256 of a second cookie, given only after checking again: needed to change ways in
  change_until INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS sessions_person ON sessions (person_id);

-- One row per thing to do. Never the reviewer's words or address: those stay in reviews, and go when the review goes.
CREATE TABLE IF NOT EXISTS work_items (
  id           TEXT PRIMARY KEY,
  kind         TEXT NOT NULL CHECK (kind IN ('dispute', 'comment', 'held', 'servers', 'first_pr', 'changed_answer', 'overruled', 'new_entry')),
  source       TEXT NOT NULL,               -- review | servers | pull | issue | request | link | reread | overrule
  ref          TEXT NOT NULL,               -- review id, pull request or issue number, domain...
  version      INTEGER NOT NULL,            -- when it last changed at its source: a newer one starts it again
  domain       TEXT NOT NULL,               -- entry key: "ring" or "ring@gb". '' if not known
  state        TEXT NOT NULL CHECK (state IN ('new', 'preparing', 'needs_decision', 'approved', 'publishing', 'done', 'failed')),
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL,
  claimed_by   TEXT,                        -- a person's id
  lease_until  INTEGER,                     -- for a claim, for 'preparing' and for 'publishing'
  lease        TEXT,                        -- which run holds it, for 'preparing' and 'publishing'
  attempts     INTEGER NOT NULL DEFAULT 0,  -- of the current step, by a machine
  op           TEXT,                        -- the last decision's id, so that its other changes happen only with it
  subject_hash TEXT,                        -- who sent the issue or pull request, as the same fingerprint as in reviews
  decided_by   TEXT,                        -- who approved it: undone if they leave before it is published
  first_by     TEXT,                        -- who said "doesn't fit" first. Someone else has to agree
  problem      TEXT,                        -- why it came back
  payload      TEXT NOT NULL DEFAULT '{}',  -- JSON: what is needed to look at it
  result       TEXT NOT NULL DEFAULT '{}'   -- JSON: Claude's work, or what was decided and has to be published
);
-- The same submission never makes two.
CREATE UNIQUE INDEX IF NOT EXISTS work_items_ref ON work_items (source, ref);
CREATE INDEX IF NOT EXISTS work_items_state ON work_items (state, updated_at);

CREATE TABLE IF NOT EXISTS recommendations (
  id        TEXT PRIMARY KEY,
  item_id   TEXT NOT NULL,
  version   INTEGER NOT NULL,               -- of the item
  person_id TEXT NOT NULL,
  action    TEXT,                           -- null for a plain note
  text      TEXT NOT NULL,
  wording   TEXT,                           -- JSON, suggested wording
  at        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS recommendations_item ON recommendations (item_id, at);

-- Who did what, when and why. Append-only: see the triggers.
CREATE TABLE IF NOT EXISTS decisions (
  id        TEXT PRIMARY KEY,
  at        INTEGER NOT NULL,
  person_id TEXT,                           -- null: done by the system
  item_id   TEXT,
  kind      TEXT NOT NULL,                  -- the item's kind, or team | reviewer | settings
  domain    TEXT NOT NULL DEFAULT '',
  action    TEXT NOT NULL,
  reason    TEXT NOT NULL DEFAULT '',
  detail    TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS decisions_at ON decisions (at);
CREATE INDEX IF NOT EXISTS decisions_person ON decisions (person_id, at);
CREATE INDEX IF NOT EXISTS decisions_item ON decisions (item_id, at);
CREATE TRIGGER IF NOT EXISTS decisions_no_update BEFORE UPDATE ON decisions BEGIN SELECT RAISE(ABORT, 'decisions are append-only'); END;
CREATE TRIGGER IF NOT EXISTS decisions_no_delete BEFORE DELETE ON decisions BEGIN SELECT RAISE(ABORT, 'decisions are append-only'); END;

-- GitHub reviewers whose pull requests need no first look. Their login is public.
CREATE TABLE IF NOT EXISTS trusted_reviewers (
  hash       TEXT PRIMARY KEY,              -- as in reviews.reviewer_hash
  login      TEXT NOT NULL,
  trusted_by TEXT NOT NULL,
  at         INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- What Claude costs. A row is written before each call with the most it can cost, then corrected.
CREATE TABLE IF NOT EXISTS ai_usage (
  id       TEXT PRIMARY KEY,
  at       INTEGER NOT NULL,
  month    TEXT NOT NULL,                   -- 2027-01, UTC
  item_id  TEXT,
  job      TEXT NOT NULL,
  provider TEXT NOT NULL,
  model    TEXT NOT NULL,
  tokens_in  INTEGER,
  tokens_out INTEGER,
  cost     INTEGER NOT NULL,                -- millionths of a US dollar
  ok       INTEGER                          -- null: no answer yet
);
CREATE INDEX IF NOT EXISTS ai_usage_month ON ai_usage (month);

-- GitHub messages already handled, by the SHA-256 of their signed body. Deleted after 30 days.
CREATE TABLE IF NOT EXISTS webhook_seen (
  hash TEXT PRIMARY KEY,
  at   INTEGER NOT NULL
);
