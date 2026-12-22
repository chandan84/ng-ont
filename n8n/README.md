# n8n flows

```
Webhook  POST /webhook/sop-approved
  -> Code: dedupe.js                      stop if this sha256 was already processed
  -> HTTP Request: POST http://pipeline:8000/run
       on 422 -> email/Slack the SHACL report to the pipeline owner
  -> HTTP Request: POST <your workflow>/review   (diff package back to approvers)

Webhook  POST /webhook/code-merged        (your Git host, on merge to main)
  -> CI job or Execute Command: python scripts/dump_cst.py --repo <name> --commit <sha> --out trees/<name>/<sha> <files>
  -> HTTP Request: POST http://pipeline:8000/run-code     {trees: [...], source, sha256}
       on 422 -> report to the pipeline owner
  -> HTTP Request: POST <your workflow>/review   (diff, proposed SOP links, links to review again)

Webhook  POST /webhook/sop-decision
  -> HTTP Request: POST http://pipeline:8000/publish
  -> on the server (SSH node): bash scripts/save_release.sh <doc_id> <version>   (commit + push to Git)
  -> HTTP Request: PUT  http://fuseki:3030/sop/data?default   (reload release/ontology.ttl)

Schedule 02:00 daily
  -> Execute Command: bash scripts/db_scan.sh
  -> HTTP Request: POST http://pipeline:8000/align   (new or changed columns -> SSSOM proposals)

Schedule weekly (optional)
  -> Execute Command: make optimize   (GEPA; opens a PR with the new prompt, CI eval gate decides)
```
