// Every rule about who may do what. The router asks allows() before anything else runs; decide() asks blocked().
import { baseDomain, isOwn, line } from "./util.js";

const RANK = { helper: 1, editor: 2, owner: 3 };

// What a route needs: "public", a role (that one or higher), or "editor-only", for what the owner can't do either.
export function allows(user, needs) {
  if (needs === "public") return true;
  if (!user) return false;
  if (needs === "editor-only") return user.role === "editor";
  return RANK[user.role] >= RANK[needs];
}

const words = (text) => ` ${String(text).normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim()} `;

// Whether something in a person's list of companies is the one this entry is about.
export function worksFor(companies, key, entry) {
  const domain = baseDomain(key);
  const names = [domain.replace(/_/g, " "), entry?.name, ...(entry?.companies || [])].filter(Boolean).map(words);
  return companies.some((c) => line(c, 100).toLowerCase() === domain || (words(c).trim() && names.some((n) => n.includes(words(c)))));
}

export const editorsNow = async (env) =>
  (await env.DB.prepare("SELECT COUNT(*) AS n FROM people WHERE role = 'editor' AND status = 'active'").first()).n;

// Why this person can't decide, recommend or claim, in words, or null.
export async function blocked(env, user, item, senderHash, entry, more = []) {
  const [mine, companies] = await Promise.all([
    senderHash ? env.DB.prepare("SELECT 1 FROM person_identities WHERE person_id = ? AND hash = ?").bind(user.id, senderHash).first() : null,
    env.DB.prepare("SELECT company FROM person_conflicts WHERE person_id = ?").bind(user.id).all(),
  ]);
  if (mine) return "You sent this yourself, so someone else decides.";
  // `more`: a pull request can be about several entries, and one of them is enough.
  const mineToo = companies.results.map((r) => r.company);
  if (worksFor(mineToo, item.domain, entry) || more.some((m) => worksFor(mineToo, m.key, m.entry))) return "You work for this company, so someone else decides.";
  if ((isOwn(item.domain) || more.some((m) => isOwn(m.key))) && user.role === "owner" && (await editorsNow(env)) > 0) return "This is about our own policy, so an editor decides.";
  return null;
}

// The same rules again in SQL, inside the change itself: two people, or a new editor, can arrive at the same moment.
// ?1 is the item, ?2 the person.
export const MAY_DECIDE = `
  EXISTS (SELECT 1 FROM people WHERE id = ?2 AND status = 'active' AND role IN ('editor', 'owner'))
  AND NOT EXISTS (SELECT 1 FROM person_identities pi WHERE pi.person_id = ?2 AND pi.hash IN (work_items.subject_hash,
    (SELECT reviewer_hash FROM reviews WHERE id = work_items.ref AND work_items.source IN ('review', 'servers'))))
  AND NOT ((work_items.domain = 'privacy_data_map' OR work_items.domain LIKE 'privacy\\_data\\_map@%' ESCAPE '\\')
    AND (SELECT role FROM people WHERE id = ?2) = 'owner' AND EXISTS (SELECT 1 FROM people WHERE role = 'editor' AND status = 'active'))`;
