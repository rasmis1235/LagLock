/**
 * Optional privacy-preserving active user counter for LagLock (Cloudflare Worker).
 *
 * Counts daily and monthly unique active installs WITHOUT storing IP addresses,
 * hardware IDs, usernames, or installed games.
 *
 * Setup:
 * 1. Create a Cloudflare Workers KV namespace named `COUNTS`.
 * 2. Deploy this file as a Cloudflare Worker with KV binding `COUNTS`.
 * 3. (Optional) Set secret `ADMIN_KEY` so only you can read `GET /stats`.
 *
 * Client sends JSON POST /:
 *   {
 *     "v": "1.9.3",
 *     "os": "win11",
 *     "day_id": "<sha256(install_salt + YYYY-MM-DD)>",
 *     "month_id": "<sha256(install_salt + YYYY-MM)>"
 *   }
 */

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "POST" && url.pathname === "/") {
      let body;
      try {
        body = await request.json();
      } catch {
        return new Response("bad json", { status: 400 });
      }

      const dayId = typeof body.day_id === "string" ? body.day_id.slice(0, 64) : "";
      const monthId = typeof body.month_id === "string" ? body.month_id.slice(0, 64) : "";
      const version = typeof body.v === "string" ? body.v.slice(0, 20) : "unknown";
      const osName = body.os === "win10" || body.os === "win11" ? body.os : "other";

      if (!/^[a-f0-9]{32,64}$/i.test(dayId) || !/^[a-f0-9]{32,64}$/i.test(monthId)) {
        return new Response("invalid id", { status: 400 });
      }

      const now = new Date();
      const dayKey = now.toISOString().slice(0, 10);
      const monthKey = now.toISOString().slice(0, 7);

      // Deduplicate per rotating hash using short-lived markers in KV.
      const seenDayKey = `seen:d:${dayKey}:${dayId}`;
      const seenMonthKey = `seen:m:${monthKey}:${monthId}`;

      const [seenDay, seenMonth] = await Promise.all([
        env.COUNTS.get(seenDayKey),
        env.COUNTS.get(seenMonthKey),
      ]);

      const writes = [];
      if (!seenDay) {
        writes.push(env.COUNTS.put(seenDayKey, "1", { expirationTtl: 60 * 60 * 48 }));
        writes.push(increment(env.COUNTS, `dau:${dayKey}`));
        writes.push(increment(env.COUNTS, `ver:${dayKey}:${version}`));
        writes.push(increment(env.COUNTS, `os:${dayKey}:${osName}`));
      }
      if (!seenMonth) {
        writes.push(env.COUNTS.put(seenMonthKey, "1", { expirationTtl: 60 * 60 * 24 * 45 }));
        writes.push(increment(env.COUNTS, `mau:${monthKey}`));
      }
      await Promise.all(writes);
      return Response.json({ ok: true });
    }

    if (request.method === "GET" && url.pathname === "/stats") {
      if (env.ADMIN_KEY && request.headers.get("Authorization") !== `Bearer ${env.ADMIN_KEY}`) {
        return new Response("unauthorized", { status: 401 });
      }
      const list = await env.COUNTS.list({ prefix: "dau:" });
      const month = new Date().toISOString().slice(0, 7);
      const mau = Number((await env.COUNTS.get(`mau:${month}`)) || 0);
      const daily = {};
      for (const k of list.keys.slice(-30)) {
        daily[k.name.slice(4)] = Number((await env.COUNTS.get(k.name)) || 0);
      }
      return Response.json({ month, mau, daily });
    }

    return new Response("not found", { status: 404 });
  },
};

async function increment(kv, key) {
  const cur = Number((await kv.get(key)) || 0);
  await kv.put(key, String(cur + 1));
}
