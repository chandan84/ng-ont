# Plan, upgraded

The first plan covered the product: control plane, chat widget, governance, Google Cloud setup. This one adds what a specialist
in governed claims-policy systems would insist on, and says what is left out on purpose.

## 1. What a specialist would add

| Addition | Why | Size |
|---|---|---|
| **Undo**: bring back an earlier version of a document, through normal approval | A wrong rule went live. "Fix it forward" is too slow | One button |
| **Independent checker** that shares no code with the app | An app that checks itself repeats its own mistakes | One script |
| **Chat exam**: fixed questions with known answers, including ones it must refuse | Shows if a model or prompt change made answers worse | One file, one command |
| **Live check** after each deployment | "Deployed" is not "works" | One script |
| **Restore drill** for the database and bucket | A backup nobody restored is a hope | Playbook steps |

Left out on purpose: Kubernetes, a vector database, multi-region, a separate model gateway, more roles, single sign-on beyond Google,
automatic publishing, and any use of patient data. Nothing in the present need calls for them.

## 2. Raw materials

| Material | From | State |
|---|---|---|
| 5 to 10 real SOPs, with at least one old and new version of the same SOP | You | Needed |
| The correct facts for 3 of them, marked by a claims expert (`tests/gold/`) | Your expert | Needed. Without it extraction accuracy is unknown |
| 20 to 30 real staff questions with the right answer (`tests/exam/chat.json`) | Your claims staff | 10 starter questions exist, mostly ones it must refuse |
| One database with a read-only login, one code repository | You | Needed |
| Code lists CARC, RARC, CPT | X12 and AMA. CPT text needs a licence, so only code numbers are stored | Numbers only |
| Google Cloud project, OAuth client, Anthropic API key | You, with `deploy/bootstrap.sh` | Needed |

## 3. Tools and methods

- **Reading**: Claude Sonnet with a fixed output schema. Every fact must quote the source word for word, or it is dropped.
- **Shape check**: SHACL. A draft with a broken shape cannot be submitted.
- **Approval**: by risk, bound to a hash of what the reviewer saw. Single-person mode is a logged switch.
- **Chat**: Haiku screens, Sonnet looks rules up with tools, the server rejects any answer whose source was not looked up.
- **Hosting**: Cloud Run, Cloud SQL Postgres, Cloud Storage, Secret Manager, Terraform, GitHub Actions without keys.
- **Tools beside it**: n8n and Fuseki, each its own service, each behind Google sign-in.

## 4. Independent verification

| Claim | Check | Passes when |
|---|---|---|
| Live rules come from their source | `tools/verify_release.py` finds each quoted text in the stored source | Every fact found, or listed as an amendment |
| Nobody skipped approval | Same script counts approvers in the release file | Two people, or marked single-person |
| The log was not edited | Same script recomputes the hash chain from the exported CSV and compares it with the bucket | All hashes match |
| Extraction is accurate | `make eval` on the expert's facts | Precision at least 0.90 |
| Chat is right and refuses when it must | `python tools/chat_exam.py URL` against the running system | All must-refuse questions refused, at least 90% of the rest right |
| The deployment works | `deploy/verify.sh` | Every line says ok |
| Backups work | Restore drill in the playbook | The checker passes on the restored copy |

The person who runs the checker should not be the person who approved the rules.

## 5. The prompt, rewritten

> Build ng-ont into a governed product for health-claims policy on branch `dev`. No patient data, one company, internal staff.
>
> **Deliver** a control plane (upload, review, approve, undo, audit, budgets, people), an embeddable chat widget that answers only from
> approved rules with a checked source, and sources for files, Confluence, Git code and database schemas. Use the Anthropic Messages API:
> Sonnet reads and answers, Haiku screens and routes. Run n8n and Fuseki as separate services, open in the browser after Google sign-in.
>
> **Host** in one personal Google Cloud project in us-central1, with Terraform and GitHub Actions without keys. One command turns it all
> on, one turns it off so that only storage is billed.
>
> **Rules** Two people approve what can alter a claim decision, one approves the rest, nobody approves their own. An admin can switch
> single-person mode on and off, and every use is marked. The model never publishes.
>
> **Prove it** Test on SQLite and Postgres, run the real containers, and give an independent checker that shares no code with the app.
> Report what was not tested. Add nothing outside this list.
