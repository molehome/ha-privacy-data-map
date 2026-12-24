# Security

Please report vulnerabilities privately through GitHub's **Report a vulnerability** button on the Security tab of this repository, not in a public issue.

Privacy Data Map is designed to make no network calls and to store no personal data beyond the names of the automations, scripts and other items that send data out (beta), kept on that Home Assistant. The one exception in normal releases is optional live medal updates, off by default: when turned on, one daily request to `https://privacydatamap.org/api/live-medals`, carrying nothing about the home, whose signed response can change only medal levels. Beta versions add a second, also off by default: if the user adds their own DNS server, Home Assistant's own lookups are read from it, on the local network only, and the hostnames are stored on that Home Assistant. Reaching an address outside the local network, reading or storing another device's lookups, changing anything on that server, or exposing the token, password or hostnames is a security issue. A third, in beta versions and off by default too: [sharing](docs/SHARING.md) sends fixed messages to `https://privacydatamap.org/api/share/`. Sending any of them without the user turning it on, a field beyond those listed there, a domain from the user's own settings, or anything that links two messages to one home is a security issue. So is any other network call, any live medal request that carries more than that, any way for its response to change more than medal levels, and anything else that stores personal data.

## privacydatamap.org

The review site is in scope too: the Worker in `site/worker/`, its review and confirmation endpoints, and the GitHub
review workflow. Report privacy concerns about the site to privacy@privacydatamap.org; report vulnerabilities as above.
The live medal signing key (an Ed25519 Worker secret) and the request form are in scope too. The site stores no email addresses or network addresses, only keyed fingerprints; any way to recover one from what it stores is a vulnerability. So is any way for one person to make a review count twice, to bring back
a review a maintainer withdrew, or to get round the sending and dispute limits in [site/README.md](site/README.md#limits).

For sharing, any way to make the Worker store a network address or a whole health report, to link two answers to one home, or to have a name accepted before ten networks sent its hash is a vulnerability too.
