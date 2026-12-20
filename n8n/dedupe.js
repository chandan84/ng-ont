// n8n Code node: skip files whose hash was already processed.
// Workflow static data persists only for active (production) executions.
const seen = $getWorkflowStaticData('global');
seen.hashes = seen.hashes || {};

const out = [];
for (const item of $input.all()) {
  const { doc_id, sha256 } = item.json.body;
  if (seen.hashes[doc_id] === sha256) continue;   // unchanged -> no parsing, no LLM cost
  seen.hashes[doc_id] = sha256;
  out.push(item);
}
return out;
