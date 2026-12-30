// A passkey in software, for the tests: makes the two answers a browser would.
import { createHash, generateKeyPairSync, randomBytes, sign } from "node:crypto";

const b64 = (x) => Buffer.from(x).toString("base64url");
const sha = (x) => createHash("sha256").update(x).digest();
const head = (major, n) => (n < 24 ? Buffer.from([(major << 5) | n]) : n < 256 ? Buffer.from([(major << 5) | 24, n]) : Buffer.from([(major << 5) | 25, n >> 8, n & 255]));
function cbor(v) {
  if (typeof v === "number") return v >= 0 ? head(0, v) : head(1, -1 - v);
  if (typeof v === "string") return Buffer.concat([head(3, Buffer.byteLength(v)), Buffer.from(v)]);
  if (Buffer.isBuffer(v)) return Buffer.concat([head(2, v.length), v]);
  const pairs = v instanceof Map ? [...v] : Object.entries(v);
  return Buffer.concat([head(5, pairs.length), ...pairs.flatMap(([k, x]) => [cbor(k), cbor(x)])]);
}

export class Authenticator {
  constructor({ alg = -7, origin = "https://manage.privacydatamap.org", rpId = "manage.privacydatamap.org", verified = true } = {}) {
    Object.assign(this, { alg, origin, rpId, verified, id: randomBytes(32), counter: 0, user: null });
    this.keys = alg === -7 ? generateKeyPairSync("ec", { namedCurve: "P-256" }) : generateKeyPairSync("rsa", { modulusLength: 2048 });
    const jwk = this.keys.publicKey.export({ format: "jwk" });
    const part = (x) => Buffer.from(x, "base64url");
    this.cose = alg === -7 ? new Map([[1, 2], [3, -7], [-1, 1], [-2, part(jwk.x)], [-3, part(jwk.y)]]) : new Map([[1, 3], [3, -257], [-1, part(jwk.n)], [-2, part(jwk.e)]]);
  }
  data(attested) {
    const count = Buffer.alloc(4);
    count.writeUInt32BE(this.counter);
    const flags = 1 | (this.verified ? 4 : 0) | (attested ? 64 : 0);
    return Buffer.concat([sha(this.rpId), Buffer.from([flags]), count, ...(attested ? [Buffer.alloc(16), Buffer.from([0, 32]), this.id, cbor(this.cose)] : [])]);
  }
  client(type, challenge) { return Buffer.from(JSON.stringify({ type, challenge, origin: this.origin, crossOrigin: false })); }
  create(options) {
    this.user = options.user.id;
    const attestationObject = cbor({ fmt: "none", attStmt: {}, authData: this.data(true) });
    return { id: b64(this.id), rawId: b64(this.id), type: "public-key", clientExtensionResults: {}, response: { clientDataJSON: b64(this.client("webauthn.create", options.challenge)), attestationObject: b64(attestationObject), transports: ["internal"] } };
  }
  get(options) {
    this.counter += 1;
    const [data, client] = [this.data(false), this.client("webauthn.get", options.challenge)];
    const signature = sign("sha256", Buffer.concat([data, sha(client)]), this.keys.privateKey);
    return { id: b64(this.id), rawId: b64(this.id), type: "public-key", clientExtensionResults: {}, response: { clientDataJSON: b64(client), authenticatorData: b64(data), signature: b64(signature), userHandle: this.user } };
  }
}
