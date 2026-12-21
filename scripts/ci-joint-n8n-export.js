// CI-only export proof. Called after bootstrap and credential import.
function compareKeys(left, right) {
  // A total order even when locale collation considers distinct keys equivalent.
  const order = left.localeCompare(right, "en");
  if (order !== 0 || left === right) return order;
  return left < right ? -1 : 1;
}
function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort(compareKeys).map(key => [key, canonical(value[key])]));
  }
  return value;
}
function equal(left, right) {
  return JSON.stringify(canonical(left)) === JSON.stringify(canonical(right));
}
function exactCredentialIds(items) {
  const expected = ["careeropsReviewCI", "careeropsStatusCI"];
  if (!Array.isArray(items) || items.length !== expected.length) return false;
  const ids = new Set(items.map(item => item?.id));
  return ids.size === expected.length && expected.every(id => ids.has(id));
}
function jointExportMatches(input, exp, raw, wf, workflowRaw, fixture, expectedId) {
  if (!exactCredentialIds(input) || !exactCredentialIds(exp)) return false;
  const values = input.map(item => item.data?.value);
  if (new Set(values).size !== 2 || input.some(item => item.type !== "httpHeaderAuth" ||
      item.data?.name !== "Authorization" || typeof item.data?.value !== "string" ||
      !/^Bearer [A-Za-z0-9_-]{32,128}$/.test(item.data.value))) return false;
  if (exp.some(item => item.type !== "httpHeaderAuth" || typeof item.data !== "string" ||
      !item.data.length) || new Set(exp.map(item => item.data)).size !== 2) return false;
  if (values.some(value => raw.includes(value) || raw.includes(value.slice(7)) ||
      workflowRaw.includes(value) || workflowRaw.includes(value.slice(7)))) return false;
  if (!Array.isArray(wf) || wf.length !== 1 || wf[0].id !== expectedId ||
      !inactiveExport(wf[0]) || !equal(wf[0].connections, fixture.connections)) return false;
  const actual = wf[0];
  const keys = ["id", "name", "type", "typeVersion", "parameters", "credentials", "position"];
  const project = node => Object.fromEntries(keys.map(key => [key, node[key]]));
  if (!Array.isArray(actual.nodes) || actual.nodes.length !== fixture.nodes.length ||
      !equal(actual.nodes.map(project).sort((a,b) => a.id.localeCompare(b.id)),
             fixture.nodes.map(project).sort((a,b) => a.id.localeCompare(b.id)))) return false;
  // Do not admit flags that could skip, replay or continue past a denied node.
  if (actual.nodes.some(node => node.disabled || node.continueOnFail || node.retryOnFail ||
      node.executeOnce || node.alwaysOutputData || (node.onError && node.onError !== "stopWorkflow"))) return false;
  const options = actual.settings || {};
  if (Object.keys(fixture.settings).some(key => !equal(options[key], fixture.settings[key])) ||
      options.errorWorkflow) return false;
  const req = actual.nodes.filter(node => node.type === "n8n-nodes-base.httpRequest");
  if (req.length !== 2 || new Set(req.map(node => node.credentials?.httpHeaderAuth?.id)).size !== 2 ||
      req.some(node => node.parameters.sendHeaders || node.parameters.sendBody ||
        node.parameters.options.allowUnauthorizedCerts ||
        node.parameters.options.redirect.redirect.followRedirects !== false)) return false;
  return true;
}

if (process.argv[1] !== undefined) {
  const fs = require("node:fs");
  const p = "/home/node/.n8n/";
  try {
    const input = JSON.parse(fs.readFileSync(p + "input.json", "utf8"));
    const raw = fs.readFileSync(p + "encrypted.json", "utf8");
    const workflowRaw = fs.readFileSync(p + "workflow-export.json", "utf8");
    const fixture = JSON.parse(fs.readFileSync("/fixtures/workflow.json", "utf8"));
    if (!jointExportMatches(input, JSON.parse(raw), raw, JSON.parse(workflowRaw),
      workflowRaw, fixture, process.argv[1])) process.exit(94);
    console.log("PASS_ENCRYPTED_INACTIVE_NO_INLINE_TOKEN");
  } catch {
    process.exit(94);
  }
}
