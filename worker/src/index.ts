export interface Env {
  OPENFOAM_WSS_KV: KVNamespace;
  RATE_LIMIT_KV: KVNamespace;
  COMPUTE_BASE_URL?: string;
  COMPUTE_AUTH_TOKEN?: string;
  ALLOWED_ORIGIN: string;
  MAX_RUNS_PER_IP_PER_HOUR: string;
  ASSETS?: Fetcher;
}

interface VascularWssParams {
  geometry:
    | 'carotid_bulb_plaque'
    | 'eccentric_stenosis'
    | 'fusiform_aaa'
    | 'coronary_s_curve'
    | 'tandem_stent_restenosis'
    | 'saccular_berry_aneurysm'
    | 'aortic_arch_coarctation'
    | 'helical_swirl_artery'
    | 'post_stenotic_aneurysm'
    | 'tortuous_aaa_ectasia'
    | 'renal_ostial_plaque'
    | 'popliteal_entrapment_bend'
    | 'femoral_stent_overlap'
    | 'vertebrobasilar_dolichoectasia'
    | 'graft_anastomosis_hood'
    | 'carotid_web_shelf'
    | 'fmd_string_of_beads'
    | 'subclavian_artery_kink'
    | 'iliac_kissing_stents'
    | 'av_fistula_swing_segment'
    | 'mycotic_saccular_bleb';
  rheology: 'BirdCarreau' | 'Casson' | 'HerschelBulkley' | 'Newtonian';
  diameter_mm: number;
  severity_pct: number;
  mean_flow_ml_min: number;
  heart_rate_bpm: number;
  pulsatility_index: number;
}

const VALID_FILES = new Set([
  'wall.vtp',
  'slice_long.vtp',
  'slice_cross.vtp',
  'streamlines.vtp',
  'metrics.json',
]);

function corsHeaders(env: Env): Record<string, string> {
  return {
    'Access-Control-Allow-Origin': env.ALLOWED_ORIGIN || '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization',
  };
}

function jsonResp(data: unknown, status: number, env: Env): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', ...corsHeaders(env) },
  });
}

function normalize(raw: Partial<VascularWssParams>): VascularWssParams {
  const gRaw = String(raw.geometry ?? 'carotid_bulb_plaque').toLowerCase().trim();
  const geometry: VascularWssParams['geometry'] =
    gRaw === 'eccentric_stenosis'
      ? 'eccentric_stenosis'
      : gRaw === 'fusiform_aaa'
        ? 'fusiform_aaa'
        : gRaw === 'coronary_s_curve'
          ? 'coronary_s_curve'
          : gRaw === 'tandem_stent_restenosis'
            ? 'tandem_stent_restenosis'
            : gRaw === 'saccular_berry_aneurysm'
              ? 'saccular_berry_aneurysm'
              : gRaw === 'aortic_arch_coarctation'
                ? 'aortic_arch_coarctation'
                : gRaw === 'helical_swirl_artery'
                  ? 'helical_swirl_artery'
                  : gRaw === 'post_stenotic_aneurysm'
                    ? 'post_stenotic_aneurysm'
                    : gRaw === 'tortuous_aaa_ectasia'
                      ? 'tortuous_aaa_ectasia'
                      : gRaw === 'renal_ostial_plaque'
                        ? 'renal_ostial_plaque'
                        : gRaw === 'popliteal_entrapment_bend'
                          ? 'popliteal_entrapment_bend'
                          : gRaw === 'femoral_stent_overlap'
                            ? 'femoral_stent_overlap'
                            : gRaw === 'vertebrobasilar_dolichoectasia'
                              ? 'vertebrobasilar_dolichoectasia'
                              : gRaw === 'graft_anastomosis_hood'
                                ? 'graft_anastomosis_hood'
                                : gRaw === 'carotid_web_shelf'
                                  ? 'carotid_web_shelf'
                                  : gRaw === 'fmd_string_of_beads'
                                    ? 'fmd_string_of_beads'
                                    : gRaw === 'subclavian_artery_kink'
                                      ? 'subclavian_artery_kink'
                                      : gRaw === 'iliac_kissing_stents'
                                        ? 'iliac_kissing_stents'
                                        : gRaw === 'av_fistula_swing_segment'
                                          ? 'av_fistula_swing_segment'
                                          : gRaw === 'mycotic_saccular_bleb'
                                            ? 'mycotic_saccular_bleb'
                                            : 'carotid_bulb_plaque';
  const rRaw = String(raw.rheology ?? 'BirdCarreau').toLowerCase().trim();
  const rheology: VascularWssParams['rheology'] =
    rRaw === 'casson'
      ? 'Casson'
      : rRaw === 'herschelbulkley'
        ? 'HerschelBulkley'
        : rRaw === 'newtonian'
          ? 'Newtonian'
          : 'BirdCarreau';
  const diameter_mm = Number(Math.min(Math.max(Number(raw.diameter_mm ?? 6.5), 2.5), 24.0).toFixed(1));
  const maxSev =
    geometry === 'fusiform_aaa' ||
    geometry === 'saccular_berry_aneurysm' ||
    geometry === 'tortuous_aaa_ectasia' ||
    geometry === 'vertebrobasilar_dolichoectasia'
      ? 90
      : 70;
  const severity_pct = Number(Math.min(Math.max(Number(raw.severity_pct ?? 55), 0), maxSev).toFixed(0));
  const mean_flow_ml_min = Number(Math.min(Math.max(Number(raw.mean_flow_ml_min ?? 360), 40), 4500).toFixed(0));
  const heart_rate_bpm = Number(Math.min(Math.max(Number(raw.heart_rate_bpm ?? 75), 50), 120).toFixed(0));
  const pulsatility_index = Number(Math.min(Math.max(Number(raw.pulsatility_index ?? 1.2), 0.4), 2.2).toFixed(2));
  return {
    geometry,
    rheology,
    diameter_mm,
    severity_pct,
    mean_flow_ml_min,
    heart_rate_bpm,
    pulsatility_index,
  };
}

async function caseKeyOf(p: VascularWssParams): Promise<string> {
  const canonical =
    `ofwss1|g=${p.geometry}|r=${p.rheology}|d=${p.diameter_mm.toFixed(1)}|` +
    `s=${p.severity_pct.toFixed(0)}|q=${p.mean_flow_ml_min.toFixed(0)}|hr=${p.heart_rate_bpm.toFixed(0)}|pi=${p.pulsatility_index.toFixed(2)}`;
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(canonical));
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
    .slice(0, 16);
}

function buildUrls(caseKey: string) {
  return {
    wall: `/api/results/${caseKey}/wall.vtp`,
    slice_long: `/api/results/${caseKey}/slice_long.vtp`,
    slice_cross: `/api/results/${caseKey}/slice_cross.vtp`,
    streamlines: `/api/results/${caseKey}/streamlines.vtp`,
    metrics: `/api/results/${caseKey}/metrics.json`,
  };
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: corsHeaders(env) });
    }

    const url = new URL(request.url);
    const path = url.pathname;

    if (!path.startsWith('/api/')) {
      if (env.ASSETS) return env.ASSETS.fetch(request);
      return new Response('Not Found', { status: 404 });
    }

    if (path === '/api/health') {
      return jsonResp(
        {
          status: 'ok',
          service: 'openfoam-vascular-wss-cloud',
          solver: 'OpenFOAM v2512 pimpleFoam (BirdCarreau / Casson / HerschelBulkley / Newtonian)',
          compute_configured: Boolean(env.COMPUTE_BASE_URL),
        },
        200,
        env
      );
    }

    if (path === '/api/cases' && request.method === 'GET') {
      const raw = await env.OPENFOAM_WSS_KV.get('index:cases');
      const kvList: Array<{ case_key: string }> = raw ? JSON.parse(raw) : [];
      let staticList: Array<{ case_key: string }> = [];
      if (env.ASSETS) {
        try {
          const sr = await env.ASSETS.fetch(new Request(new URL('/precomputed/index.json', request.url)));
          if (sr.ok) staticList = (await sr.json()) as Array<{ case_key: string }>;
        } catch {}
      }
      const seen = new Set(staticList.map((x) => x.case_key));
      return jsonResp({ cases: [...staticList, ...kvList.filter((x) => !seen.has(x.case_key))] }, 200, env);
    }

    const resMatch = path.match(/^\/api\/results\/([a-f0-9]{16})\/([a-z0-9_.-]+)$/);
    if (resMatch && (request.method === 'GET' || request.method === 'HEAD')) {
      const [, caseKey, filename] = resMatch;
      if (!VALID_FILES.has(filename)) {
        return jsonResp({ error: 'Invalid artifact file' }, 400, env);
      }
      let val = await env.OPENFOAM_WSS_KV.get(`case:${caseKey}:${filename}`);
      if (!val && env.ASSETS) {
        try {
          const ar = await env.ASSETS.fetch(new Request(new URL(`/precomputed/${caseKey}/${filename}`, request.url)));
          if (ar.ok) val = await ar.text();
        } catch {}
      }
      if (!val) return jsonResp({ error: 'Not found in KV or Edge Assets' }, 404, env);
      const isJson = filename.endsWith('.json');
      return new Response(request.method === 'HEAD' ? null : val, {
        status: 200,
        headers: {
          'Content-Type': isJson ? 'application/json; charset=utf-8' : 'application/xml; charset=utf-8',
          'Cache-Control': 'public, max-age=31536000, immutable',
          ...corsHeaders(env),
        },
      });
    }

    if (path === '/api/simulate' && request.method === 'POST') {
      let body: Partial<VascularWssParams> & { force?: boolean };
      try {
        body = (await request.json()) as Partial<VascularWssParams> & { force?: boolean };
      } catch {
        return jsonResp({ error: 'Invalid JSON body' }, 400, env);
      }

      const params = normalize(body);
      const caseKey = await caseKeyOf(params);

      if (!body.force) {
        let cachedMetrics = await env.OPENFOAM_WSS_KV.get(`case:${caseKey}:metrics.json`);
        if (!cachedMetrics && env.ASSETS) {
          try {
            const ar = await env.ASSETS.fetch(new Request(new URL(`/precomputed/${caseKey}/metrics.json`, request.url)));
            if (ar.ok) cachedMetrics = await ar.text();
          } catch {}
        }
        if (cachedMetrics) {
          return jsonResp(
            {
              status: 'ok',
              cached: true,
              backend: 'cloudflare-kv-cache',
              case_key: caseKey,
              metrics: JSON.parse(cachedMetrics),
              urls: buildUrls(caseKey),
            },
            200,
            env
          );
        }
      }

      if (!env.COMPUTE_BASE_URL) {
        return jsonResp({ error: 'COMPUTE_BASE_URL not configured' }, 503, env);
      }

      const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
      const hourBucket = Math.floor(Date.now() / 3600000);
      const rlKey = `rl:ofwss:${ip}:${hourBucket}`;
      const limit = Number(env.MAX_RUNS_PER_IP_PER_HOUR || '30');
      const used = Number((await env.RATE_LIMIT_KV.get(rlKey)) || '0');
      if (!body.force && used >= limit) {
        return jsonResp({ error: `Rate limit reached (${limit}/hour)` }, 429, env);
      }

      const modalHeaders: Record<string, string> = { 'Content-Type': 'application/json' };
      if (env.COMPUTE_AUTH_TOKEN) modalHeaders['Authorization'] = `Bearer ${env.COMPUTE_AUTH_TOKEN}`;

      const modalRes = await fetch(`${env.COMPUTE_BASE_URL.replace(/\/$/, '')}/simulate`, {
        method: 'POST',
        headers: modalHeaders,
        body: JSON.stringify(params),
      });
      if (!modalRes.ok) {
        const errText = await modalRes.text();
        return jsonResp({ error: `OpenFOAM Cloud failed (${modalRes.status}): ${errText.slice(0, 600)}` }, 502, env);
      }

      const payload = (await modalRes.json()) as {
        metrics: { case_key?: string } & Record<string, unknown>;
        vtps: Record<string, string>;
      };

      try {
        const writes: Promise<void>[] = [
          env.OPENFOAM_WSS_KV.put(`case:${caseKey}:metrics.json`, JSON.stringify(payload.metrics)),
        ];
        for (const [fname, content] of Object.entries(payload.vtps || {})) {
          if (VALID_FILES.has(fname) && content) {
            writes.push(env.OPENFOAM_WSS_KV.put(`case:${caseKey}:${fname}`, content));
          }
        }
        await Promise.all(writes);

        const idxRaw = await env.OPENFOAM_WSS_KV.get('index:cases');
        const idxList: Array<{ case_key: string }> = idxRaw ? JSON.parse(idxRaw) : [];
        const updated = [
          payload.metrics as { case_key: string },
          ...idxList.filter((x) => x.case_key !== caseKey),
        ].slice(0, 48);
        await Promise.all([
          env.OPENFOAM_WSS_KV.put('index:cases', JSON.stringify(updated)),
          env.RATE_LIMIT_KV.put(rlKey, String(used + 1), { expirationTtl: 3900 }),
        ]);
      } catch {}

      return jsonResp(
        {
          status: 'ok',
          cached: false,
          backend: 'modal-openfoam2512-pimple-nonnewtonian',
          case_key: caseKey,
          metrics: payload.metrics,
          urls: buildUrls(caseKey),
        },
        200,
        env
      );
    }

    return jsonResp({ error: 'Not found' }, 404, env);
  },
};
