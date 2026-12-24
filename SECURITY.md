# Security

Please report vulnerabilities privately through GitHub's **Report a vulnerability** button on the Security tab of this repository, not in a public issue.

Only the latest release gets security fixes.

## What it promises

Privacy Data Map makes no network calls and stores no personal data, apart from what is listed here and in the [README](README.md#your-data). Anything that breaks one of these promises is a security issue.

| | What it may do | A security issue if |
| --- | --- | --- |
| **Any version** | Read Home Assistant's own configuration, and show the map to administrators | It makes any other network call, stores other personal data, or shows more than integration names and counts to someone who isn't an administrator, or an account name or email address to anyone |
| **Live medal updates** (off by default) | At most one request a day to `https://privacydatamap.org/api/live-medals`, carrying nothing about the home. The signed reply changes medal levels only | It carries more, runs without being turned on, or its reply can change anything else |
| **What you send, and addresses** | Store the names of what the user set up that sends data out, and fingerprints of settings, on that Home Assistant | Any of it, or a host from the user's settings, leaves that Home Assistant or reaches an entity, the download or diagnostics |
| **DNS lookups** (off by default) | Read Home Assistant's own lookups from the user's DNS server, on the local network, and store the hostnames on that Home Assistant | It reaches outside the local network, reads or stores another device's lookups, changes anything on that server, or exposes the token, password or hostnames |
| **[Sharing](docs/SHARING.md)** (off by default) | Send fixed messages to `https://privacydatamap.org/api/share/` | It sends one without being turned on or with DNS lookups off, a field that isn't listed, a domain from the user's own settings, a cookie, or anything that links two messages to one home |

## privacydatamap.org

The review site is in scope too: the Worker in `site/worker/`, its review and confirmation endpoints, and the GitHub
review workflow. Report privacy concerns about the site to privacy@privacydatamap.org; report vulnerabilities as above.
The live medal signing key (an Ed25519 Worker secret) and the request form are in scope too. The site stores no email addresses or network addresses, only keyed fingerprints; any way to recover one from what it stores is a vulnerability. So is any way for one person to make a review count twice, to bring back
a review a maintainer withdrew, or to get round the sending and dispute limits in [site/README.md](site/README.md#limits).

For sharing, any way to make the Worker store a network address or a whole health report, to link two answers to one home, or to have a name accepted before ten networks sent its hash is a vulnerability too.
