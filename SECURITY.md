# Security

Please report vulnerabilities privately through GitHub's **Report a vulnerability** button on the Security tab of this repository, not in a public issue.

Privacy Data Map makes no network calls unless you turn one on, and is designed to store no personal data. In 0.1.x there is one to turn on: optional live medal updates, off by default: when turned on, one request a day, and one after each start, to `https://privacydatamap.org/api/live-medals`, carrying nothing about the home, whose signed response can change only medal levels. Any other network call, any request that carries more than that, or any way for that response to change more than medal levels is treated as a security issue, as is anything that stores personal data. 0.2.0 adds two connections, also off by default, and will describe them here.

## privacydatamap.org

The review site is in scope too: the Worker in `site/worker/`, its review and confirmation endpoints, and the GitHub
review workflow. Report privacy concerns about the site to privacy@privacydatamap.org; report vulnerabilities as above.
The live medal signing key (an Ed25519 Worker secret) and the request form are in scope too. The site stores no email addresses or network addresses, only keyed fingerprints; any way to recover one from what it stores is a vulnerability.
