# Security policy

CTEK CS ONE is a small open-source project. This page says how to report a vulnerability and what you can expect in return.

## Supported versions

| Version | Security fixes |
|---|---|
| Latest release | Yes |
| Older releases | No. Please update to the latest release first. |

Fixes are published as a new release. There are no backports to older versions.

## Report a vulnerability

Please do not report security problems in a public issue, discussion or pull request.

Report them privately through GitHub: open the **Security** tab of this repository and select **Report a vulnerability**, or go directly to <https://github.com/getbananalabs/ctek-cs-one/security/advisories/new>. Only you and the administrators of this repository can see the report.

If you cannot use GitHub's form, open an issue titled "Security contact" with no details, and I will reply with a private way to reach me.

## What to include

- The version of CTEK CS ONE and of Home Assistant, and how you installed it (HACS or manually).
- The firmware version of the charger, from its device page in Home Assistant.
- What an attacker needs: for example a Home Assistant user account, admin rights, access to the local network, or the ability to change a file.
- The steps to reproduce it, what happens, and what you expected to happen.
- A diagnostics file, if it helps. The integration puts no names, device identifiers or credentials into it. It does contain the times of the current charge, and Home Assistant adds your time zone, details of your system and the list of your custom integrations. Remove anything else you do not want to share.
- Whether you plan to publish your findings, and when.

**Never send your CTEK password, the application key or a token**, not even privately.

## What to expect

This is a small project, so these targets are deliberately modest:

| Step | Target |
|---|---|
| Acknowledgment of your report | Within 7 days |
| First assessment: in scope or not, and how serious | Within 14 days |
| Fix for a confirmed issue that exposes credentials or lets someone do what their role should not allow | Within 30 days, in a new release |
| Fix for other confirmed issues | In the next regular release |
| Status updates until the report is closed | At least every 14 days |

If you have not heard back within 7 days, please add a comment to your report.

## Scope

In scope:

- The integration in `custom_components/ctek_cs_one`.
- The GitHub Actions workflows and the release process of this repository.

Examples of what I want to hear about:

- The integration sends anything to a charger or to the CTEK cloud that changes a charge or a setting. It is meant to be read only.
- The CTEK password, the application key or a token appears in diagnostics, logs or entity attributes, or is sent anywhere other than the CTEK cloud.
- A connection to anything other than the CTEK cloud, or one without a valid TLS certificate.
- A way for a Home Assistant user without admin rights to read the credentials or change the settings of the integration.
- A workflow that gives untrusted code write access to the repository, its issues or its releases.

Out of scope here, please report these to the project concerned:

- Home Assistant: <https://www.home-assistant.io/security>
- The CTEK cloud, the CTEK app and the firmware of the charger: CTEK
- HACS: <https://github.com/hacs/integration/security>

Also out of scope:

- Attacks that need admin rights in Home Assistant, or shell or file access to the Home Assistant host. Each of these already gives full control over Home Assistant and its stored credentials.
- The application key itself. It belongs to CTEK.

## Disclosure

- I follow coordinated disclosure and agree on a publication date with you. By default, details are published when the fix is released, and at most 90 days after your report. If the issue is already public or being exploited, I publish sooner.
- Each confirmed vulnerability gets a GitHub security advisory that names the affected and fixed versions. When an issue warrants it, I request a CVE through GitHub.
- I credit you in the advisory, unless you prefer not to be named.
- There is no bug bounty.
