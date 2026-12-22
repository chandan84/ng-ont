# n8n flows

**On Google Cloud** the control plane does the core work, and n8n adds your own steps around it. Import
`n8n/control-plane-events.json`: it receives `change.submitted`, `change.published` and `ticket.opened`. See docs/playbook.md.

**On your own server** (docker-compose), n8n drives the pipeline as below. Every call needs the header
`Authorization: Bearer <NGONT_API_TOKEN>`. Send the `draft_sha` that /run returned with /publish, so nobody can swap a reviewed draft.

`pipeline` is your load balancer when you run several servers. Turn on retries: every call is safe to repeat,
and 503 means "try again".

```
Webhook  POST /webhook/sop-approved
  -> Code: dedupe.js                      stop if this sha256 was already processed
  -> HTTP Request: POST http://pipeline:8000/run
       on 422 -> email/Slack the SHACL report to the pipeline owner
  -> HTTP Request: POST <your workflow>/review   (diff package back to approvers)

Webhook  POST /webhook/wiki-approved      (page ID)
  -> on the server: python -c "from ngont.wiki import fetch; print(fetch('<page_id>'))"   (prints the source to use below)
  -> HTTP Request: POST http://pipeline:8000/run     {doc_id: WIKI-<page_id>, version, source, sha256}
  -> HTTP Request: POST <your workflow>/review

Webhook  POST /webhook/code-merged        (your Git host, on merge to main)
  -> CI job or Execute Command: python scripts/dump_cst.py --repo <name> --commit <sha> --out trees <files>, then copy trees/ to the shared store
  -> HTTP Request: POST http://pipeline:8000/run-code     {trees: [...], source, sha256}
       on 422 -> report to the pipeline owner
  -> HTTP Request: POST <your workflow>/review   (diff, proposed SOP links, links to review again)

Webhook  POST /webhook/sop-decision
  -> HTTP Request: POST http://pipeline:8000/publish
     body must include approved_by       (fuseki-sync and the saver pick up the new release by themselves)

Schedule 02:00 daily
  -> on the server: bash scripts/db_scan.sh
  -> HTTP Request: POST http://pipeline:8000/drift   {engine, day}  (changed columns, and the SOP steps and code they touch)
       any change -> POST <your workflow>/review
  -> HTTP Request: POST http://pipeline:8000/align   {engine}   (SSSOM proposals)

Schedule 03:00 daily
  -> on the server: sh scripts/backup.sh /mnt/backups               (n8n data, and data/ when there is no bucket)

Schedule weekly (optional)
  -> Execute Command: make optimize   (GEPA; opens a PR with the new prompt, CI eval gate decides)
```
