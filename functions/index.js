const { initializeApp } = require("firebase-admin/app");
const { getStorage } = require("firebase-admin/storage");
const { defineSecret } = require("firebase-functions/params");
const { onSchedule } = require("firebase-functions/v2/scheduler");

initializeApp();

const moenvApiKey = defineSecret("MOENV_API_KEY");
const apiUrl = "https://data.moenv.gov.tw/api/v2/aqx_p_488";
const objectPath = "aqi/current.json";

function getRecords(payload) {
  if (Array.isArray(payload)) return payload;
  if (!payload || typeof payload !== "object") return null;
  if (Array.isArray(payload.records)) return payload.records;
  if (payload.result && Array.isArray(payload.result.records)) {
    return payload.result.records;
  }
  return null;
}

exports.refreshAqiSnapshot = onSchedule(
  {
    schedule: "every 60 minutes",
    timeZone: "Asia/Taipei",
    region: "asia-east1",
    timeoutSeconds: 60,
    memory: "256MiB",
    maxInstances: 1,
    secrets: [moenvApiKey],
  },
  async () => {
    const params = new URLSearchParams({
      language: "zh",
      offset: "0",
      limit: "1000",
      api_key: moenvApiKey.value(),
    });
    const response = await fetch(`${apiUrl}?${params}`, {
      signal: AbortSignal.timeout(20000),
    });

    let payload;
    try {
      payload = await response.json();
    } catch {
      throw new Error(`Environment API returned non-JSON data (HTTP ${response.status}).`);
    }
    if (!response.ok) {
      throw new Error(`Environment API request failed (HTTP ${response.status}).`);
    }

    const records = getRecords(payload);
    if (!records || records.length === 0) {
      throw new Error("Environment API returned no AQI records; keeping the previous snapshot.");
    }

    const fetchedAt = new Date().toISOString();
    const bucket = getStorage().bucket();
    const file = bucket.file(objectPath);
    await file.save(
      JSON.stringify({ fetched_at: fetchedAt, records }),
      {
        resumable: false,
        metadata: {
          contentType: "application/json; charset=utf-8",
          cacheControl: "public, max-age=300, s-maxage=300",
        },
      },
    );
    console.info(`Updated ${objectPath} with ${records.length} records at ${fetchedAt}.`);
  },
);
