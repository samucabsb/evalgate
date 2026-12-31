import { check, sleep } from "k6";
import http from "k6/http";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8080";
const PROFILE = __ENV.PROFILE || "smoke";
const SOAK_DURATION = __ENV.SOAK_DURATION || "15m";
const MANIFEST_SHA = "0".repeat(64);

function buildStages() {
  if (PROFILE === "load") {
    return [
      { duration: "20s", target: 10 },
      { duration: "1m20s", target: 10 },
      { duration: "20s", target: 0 },
    ];
  }
  if (PROFILE === "spike") {
    return [
      { duration: "15s", target: 2 },
      { duration: "20s", target: 20 },
      { duration: "35s", target: 20 },
      { duration: "20s", target: 2 },
    ];
  }
  if (PROFILE === "soak") {
    return [
      { duration: "30s", target: 5 },
      { duration: SOAK_DURATION, target: 5 },
      { duration: "30s", target: 0 },
    ];
  }
  // smoke (default, blocking in PR CI)
  return [{ duration: "12s", target: 3 }];
}

export const options = {
  stages: buildStages(),
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<1500"],
  },
};

function extractSessionCookie(res) {
  const cookies = res.cookies && res.cookies.evalgate_session;
  if (cookies && cookies.length > 0 && cookies[0].value) {
    return `evalgate_session=${cookies[0].value}`;
  }
  const raw = res.headers["Set-Cookie"] || res.headers["set-cookie"] || "";
  const match = raw.match(/evalgate_session=([^;]+)/);
  if (!match) {
    throw new Error(`Could not extract evalgate_session cookie (status=${res.status})`);
  }
  return `evalgate_session=${match[1]}`;
}

export function setup() {
  const ts = Date.now();
  const orgSlug = `k6-org-${ts}`;
  const reg = http.post(
    `${BASE_URL}/v1/auth/register`,
    JSON.stringify({
      email: `k6-load-${ts}@example.com`,
      password: "k6-synthetic-password-1234",
      org_slug: orgSlug,
      org_name: `K6 Org ${ts}`,
    }),
    { headers: { "Content-Type": "application/json" } },
  );
  if (reg.status !== 201) {
    throw new Error(`setup register failed: ${reg.status} ${reg.body}`);
  }
  const sessionHeaders = {
    "Content-Type": "application/json",
    Cookie: extractSessionCookie(reg),
  };

  const proj = http.post(
    `${BASE_URL}/v1/projects`,
    JSON.stringify({ slug: "k6-rag", name: "K6 RAG Project" }),
    { headers: sessionHeaders },
  );
  if (proj.status !== 201) {
    throw new Error(`setup project failed: ${proj.status} ${proj.body}`);
  }
  const projectId = proj.json("id");

  const keyResp = http.post(
    `${BASE_URL}/v1/api-keys`,
    JSON.stringify({ role: "editor", live: false }),
    { headers: sessionHeaders },
  );
  if (keyResp.status !== 201) {
    throw new Error(`setup api-key failed: ${keyResp.status} ${keyResp.body}`);
  }
  const apiKey = keyResp.json("api_key");
  const apiHeaders = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${apiKey}`,
  };

  const ds = http.post(
    `${BASE_URL}/v1/datasets`,
    JSON.stringify({
      project_id: projectId,
      name: "golden-k6",
      cases: [
        {
          case_id: "c1",
          query: "What is EvalGate?",
          relevant_doc_ids: ["doc-1"],
          evidence_ids: ["ev-1"],
          expected_schema: [],
        },
        {
          case_id: "c2",
          query: "Why measure noise floor?",
          relevant_doc_ids: ["doc-2"],
          evidence_ids: ["ev-2"],
          expected_schema: [],
        },
      ],
    }),
    { headers: apiHeaders },
  );
  if (ds.status !== 201) {
    throw new Error(`setup dataset failed: ${ds.status} ${ds.body}`);
  }
  const datasetId = ds.json("id");

  const baselineRunId = "baseline-k6";
  const baseRun = http.post(
    `${BASE_URL}/v1/runs`,
    JSON.stringify({
      dataset_id: datasetId,
      run_id: baselineRunId,
      manifest_sha256: MANIFEST_SHA,
      provider: "stub",
      repeats: 2,
      seed: 42,
      k: 5,
      failure_rate: "0",
    }),
    { headers: apiHeaders },
  );
  if (baseRun.status !== 201) {
    throw new Error(`setup baseline run failed: ${baseRun.status} ${baseRun.body}`);
  }

  return { apiKey, projectId, datasetId, baselineRunId };
}

export default function (data) {
  const headers = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${data.apiKey}`,
  };

  const ready = http.get(`${BASE_URL}/health/ready`);
  check(ready, { "health ready 200": (r) => r.status === 200 });

  const runId = `k6-vu${__VU}-it${__ITER}`;
  const runRes = http.post(
    `${BASE_URL}/v1/runs`,
    JSON.stringify({
      dataset_id: data.datasetId,
      run_id: runId,
      manifest_sha256: MANIFEST_SHA,
      provider: "stub",
      repeats: 1,
      seed: 42,
      k: 5,
      failure_rate: "0",
    }),
    { headers },
  );
  check(runRes, { "create run 201": (r) => r.status === 201 });

  const cmpRes = http.post(
    `${BASE_URL}/v1/compare`,
    JSON.stringify({
      baseline_run_id: data.baselineRunId,
      candidate_run_id: runId,
      lower_is_better: ["latency_p95_ms"],
      allow_dataset_mismatch: false,
      strict_warn: false,
    }),
    { headers },
  );
  check(cmpRes, { "compare runs 200": (r) => r.status === 200 });

  const listRes = http.get(`${BASE_URL}/v1/runs?limit=5`, { headers });
  check(listRes, { "list runs 200": (r) => r.status === 200 });

  sleep(0.2);
}
