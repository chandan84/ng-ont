# Playbook: ng-ont on Google Cloud

One personal project, region us-central1. A push to `dev` deploys. Nothing here needs a service account key.

| Piece | What it is |
|---|---|
| `ngont-app` | Control plane, chat widget and jobs. Sleeps when nobody uses it |
| `ngont-n8n` | n8n, on its own, always on while the system is up |
| `ngont-fuseki` | Apache Jena Fuseki, on its own, always on while the system is up. A copy: it reloads the live release at every start |
| Cloud SQL `ngont` | Postgres 17, databases `ngont` and `n8n`, private network only |
| Bucket `PROJECT-ngont-store` | Releases, source texts, snapshots, copies of the audit hash. Versioned |
| Bucket `PROJECT-ngont-tfstate` | Terraform state. It holds the database passwords, so only the project owner and the deploy account may read it |
| Secret Manager | API key, passwords, source logins |

## 1. Set up, once

1. Create a project at console.cloud.google.com and link billing. Set a budget alert under Billing > Budgets.
2. Open Cloud Shell and run:

   ```bash
   git clone -b dev https://github.com/chandan84/ng-ont && cd ng-ont
   bash deploy/bootstrap.sh YOUR_PROJECT_ID you@gmail.com
   ```

3. The script stops and prints two steps for the Google sign-in client. Do them, then paste the client ID, the client secret and the Anthropic
   API key at its prompts. The last two stay hidden and go straight to Secret Manager. Never put them in GitHub, a file or a chat.
4. Add the six variables it prints to the GitHub repository. They are not secret.
5. In GitHub, open Actions > deploy and re-run the last run, or push to `dev`. The first run is the longest, because it creates the database.
6. Run `bash deploy/verify.sh YOUR_PROJECT_ID`. Every line must say ok.

The run summary lists the addresses. Sign in to `ngont-app` with the email you gave: you are the first admin.

**n8n**: open it at once and create its owner account. Only the people in `ADMIN_EMAILS` reach it.
Then import `n8n/control-plane-events.json`. In its first node choose Header Auth, name `x-ngont-secret`, value from
`gcloud secrets versions access latest --secret=ngont-n8n-webhook`. Add your email or Slack step and publish the workflow.

## 2. On and off

```bash
bash deploy/power.sh down   YOUR_PROJECT_ID
bash deploy/power.sh up     YOUR_PROJECT_ID
bash deploy/power.sh status YOUR_PROJECT_ID
```

**Down** stops every container, the nightly job and the database machine. No machine is billed. Stored data still is: the database disk,
its backups, the buckets and the images, a few dollars a month. Only deleting the data brings that to zero (section 8).

**Up** starts them again with everything in place. While up, Cloud Run restarts n8n or Fuseki when one fails its health check. There is one of each and
one database zone, so a restart or Google maintenance can interrupt them for a minute or so. Set `db_high_availability = true` for a second zone. It about doubles the database cost.

A deploy while the system is down is skipped with a warning.

## 3. What it costs

Estimates from list prices for a full month up. Check the [calculator](https://cloud.google.com/products/calculator).

| | Per month |
|---|---|
| n8n and Fuseki, 1 CPU each, always on, after the free tier | about $105 |
| Database, small shared machine, 10 GB, backups | about $30 |
| App, buckets, secrets, images | $1 to $5 |
| Claude | Your use. The control plane stops at its monthly limit, $50 at first |
| **Everything down** | **about $3 to $5** |

Up only on working days costs roughly a third of the first two lines.

## 4. Add sources

**File**: Sources > drop it in. A scanned PDF without text is refused, unless `DOCLING_SERVE_URL` points to a docling server.

**Wiki, code, database**: store the login first. The name must start with `ngont-src-`, the only names the app can read for sources.

```bash
read -rs V; printf %s "$V" | gcloud secrets create ngont-src-NAME --data-file=-; unset V
```

| Source | What the secret holds |
|---|---|
| Confluence | An API token for the login email |
| Git | A read-only token for that one repository. None for a public one |
| Database | A SQLAlchemy URL with a **read-only** login, such as `postgresql+psycopg://reader:PASSWORD@host:5432/db`. Only table and column names are read |

The database must accept connections from Cloud Run, whose public address is not fixed. For an allowlist, add Cloud NAT with a fixed address.
Postgres, Oracle, MySQL and SQL Server work. DB2 does not yet: use `scripts/db_scan.sh`.

## 5. Approve, undo, single-person mode

- A change that can alter a claim decision needs two people, neither of them its author. So does removing or rewording any live step or limit. Anything else needs one.
- A change sent through the chat widget, an API token or a wiki page always needs two, because the app cannot prove who wrote it. The owner of a token never
  counts as an approver of what it sent.
- Two corrections of the same document at once: the first goes live, the second is refused and says so. Send it again. A change that cannot go live can be closed.
- **Alone for now?** Governance > Use single-person mode. Give a reason. A yellow bar stays on every page, and each approval is marked for good.
  Go back to two people the same way.
- **A wrong rule went live?** Documents > the version before > Bring back. It goes through approval and then replaces the wrong version. The wrong one no longer
  counts, also for past dates of service.
- Roles: viewer, editor, approver, auditor, admin. Add people under Governance. Google sign-in only proves who someone is.

## 6. Put the chat on your site

1. Governance > Add site, with the exact address, such as `https://claims.example.com`. Copy the key into **your server's** secret store.
2. Your server answers `POST /ngont-token` for its signed-in user:

   ```python
   now = int(time.time())
   return {"token": jwt.encode({"sub": user.email, "aud": "SITE_ID", "iat": now, "exp": now + 300}, SITE_KEY, "HS256")}
   ```

3. The page loads the widget:

   ```html
   <script src="https://YOUR-APP/widget.js" data-site="SITE_ID" data-token-url="/ngont-token" defer></script>
   ```

The person must also be in the ng-ont user list. The key must never reach the browser: whoever holds it can sign in as any of your users in the chat.

## 7. Prove that it works

- **Outside view**: `bash deploy/verify.sh PROJECT`, after each deploy.
- **Release**: download the CSV on the Audit page, then

  ```bash
  gcloud storage cp -r gs://PROJECT-ngont-store/ng-ont ./store
  pip install pyoxigraph && python tools/verify_release.py ./store/ng-ont audit.csv     # or ./store, where release/ is
  ```

- **Chat**: Governance > New token, role viewer, then `NGONT_TOKEN=... python tools/chat_exam.py https://YOUR-APP`. Replace the sample questions with yours first.
- **Extraction**: put an expert's facts in `tests/gold/` and run `make eval`. Until then the accuracy on your documents is unknown.

## 8. Backup, restore, remove

The database is backed up daily, kept 14 times, and can go back to any minute of the last 7 days. Bucket files keep old versions.

**Restore drill, every quarter.** It proves the copy, and does not touch the live system.

```bash
P=YOUR_PROJECT_ID
gcloud sql instances clone ngont ngont-drill
SA=$(gcloud sql instances describe ngont-drill --format='value(serviceAccountEmailAddress)')
gcloud storage buckets create gs://$P-drill --location=us-central1 --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets add-iam-policy-binding gs://$P-drill --member=serviceAccount:$SA --role=roles/storage.objectAdmin
gcloud sql export csv ngont-drill gs://$P-drill/audit.csv --database=ngont --query='select seq,stamp,actor,action,target,detail,prev,hash from audit order by seq'
(echo seq,at,actor,action,target,detail,prev,hash; gcloud storage cat gs://$P-drill/audit.csv) > audit.csv
python tools/verify_release.py ./store/ng-ont audit.csv
gcloud sql instances patch ngont-drill --no-deletion-protection --quiet; gcloud sql instances delete ngont-drill; gcloud storage rm -r gs://$P-drill
```

**Real restore**: `gcloud sql backups list --instance=ngont`, then `gcloud sql backups restore ID --restore-instance=ngont`. For a bucket file,
`gcloud storage ls -a` shows its versions.

**Remove everything for good**: `gcloud projects delete PROJECT`. This deletes all rules, the audit log and the backups. Download the audit CSV and the store first.

## 9. When something goes wrong

| Sign | Do this |
|---|---|
| App does not answer | `gcloud run services logs read ngont-app --region=us-central1 --limit=50`. Check `power.sh status` |
| First page is slow | The app was asleep. To keep one warm: `gcloud run services update ngont-app --region=us-central1 --min=1`, about $13 a month |
| Sign-in fails with `origin_mismatch` or `redirect_uri_mismatch` | The addresses in the Google client differ from the ones that `bootstrap.sh` printed |
| "Another version went live" | Expected: someone published first. Submit again |
| Claude stopped | Monthly limit reached, or a switch is off. See Governance |
| **The audit page says the log was altered** | Stop approvals: set everyone but one admin to viewer. Clone the database as in the drill to a time before the change. Compare both logs from the record it names. Rotate `ngont-db-app` |
| **Patient data got in** | Do not copy it further. Delete the file and its old versions from the bucket (`gcloud storage rm --all-versions`), delete the backups that hold it, and tell your privacy officer |
| **The API key leaked** | Revoke it in the Claude Console. Add the new one: `gcloud secrets versions add ngont-anthropic-key --data-file=-`, then deploy again |
| Bad deploy | Revert the commit on `dev` |

To rotate `ngont-session-key`, add a version and deploy: everyone signs in again. Never change `ngont-n8n-key`: n8n could not read its saved logins.

## 10. Known limits

- The filter for patient data finds IDs, dates of birth and similar patterns before anything leaves. A bare name can still reach Claude Haiku, which then blocks it. Do not enter patient data.
- Uploaded documents go to the Anthropic API. Check your contract before you use confidential ones.
- The database has no migration tool yet. New tables are created, changed columns are not.
- Fuseki and n8n users are the admins in `ADMIN_EMAILS`. Edits in Fuseki are lost at the next start, on purpose.
