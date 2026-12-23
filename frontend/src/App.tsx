import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  Database,
  Droplets,
  Eye,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Timer,
  Zap,
} from 'lucide-react';
import { Wss3DViewer } from './components/Wss3DViewer';
import { WssCharts } from './components/WssCharts';
import { detectInitialLang, TRANSLATIONS, type Lang } from './i18n';
import type {
  FluidFieldId,
  PaletteId,
  RheologyModel,
  VascularWssMetrics,
  VascularWssParams,
  VascularWssResponse,
  VesselGeometry,
  WallFieldId,
} from './types';

const DEFAULT_PARAMS: VascularWssParams = {
  geometry: 'carotid_bulb_plaque',
  rheology: 'BirdCarreau',
  diameter_mm: 6.5,
  severity_pct: 55,
  mean_flow_ml_min: 360,
  heart_rate_bpm: 75,
  pulsatility_index: 1.2,
};

function makeCachedResp(m: VascularWssMetrics): VascularWssResponse {
  return {
    status: 'ok',
    cached: true,
    backend: 'cloudflare-kv-cache',
    case_key: m.case_key,
    metrics: m,
    urls: {
      wall: `/api/results/${m.case_key}/wall.vtp`,
      slice_long: `/api/results/${m.case_key}/slice_long.vtp`,
      slice_cross: `/api/results/${m.case_key}/slice_cross.vtp`,
      streamlines: `/api/results/${m.case_key}/streamlines.vtp`,
      metrics: `/api/results/${m.case_key}/metrics.json`,
    },
  };
}

export const App: React.FC = () => {
  const [lang, setLang] = useState<Lang>(detectInitialLang);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [params, setParams] = useState<VascularWssParams>(DEFAULT_PARAMS);

  const [wallField, setWallField] = useState<WallFieldId>('TAWSS_pa');
  const [fluidField, setFluidField] = useState<FluidFieldId>('U_mag');
  const [palette, setPalette] = useState<PaletteId>('arterial');
  const [wallOpacity, setWallOpacity] = useState(0.75);
  const [showWall, setShowWall] = useState(true);
  const [cutaway, setCutaway] = useState(true);
  const [showLong, setShowLong] = useState(true);
  const [showCross, setShowCross] = useState(false);
  const [showStreams, setShowStreams] = useState(true);
  const [showEdges, setShowEdges] = useState(false);

  const [result, setResult] = useState<VascularWssResponse | null>(null);
  const [cachedList, setCachedList] = useState<VascularWssMetrics[]>([]);
  const [solving, setSolving] = useState(false);
  const [error, setError] = useState('');

  const t = TRANSLATIONS[lang];

  useEffect(() => {
    document.title = t.pageTitle;
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
    try { localStorage.setItem('of_wss_lang', lang); } catch {}
  }, [lang, t.pageTitle]);

  useEffect(() => {
    (async () => {
      try {
        const r = await fetch('/api/cases');
        if (!r.ok) return;
        const data = (await r.json()) as { cases?: VascularWssMetrics[] };
        const list = data.cases ?? [];
        setCachedList(list);
        if (list.length > 0) {
          setParams(list[0].params);
          setResult(makeCachedResp(list[0]));
        }
      } catch {}
    })();
  }, []);

  const handleSimulate = async () => {
    setSolving(true);
    setError('');
    try {
      const resp = await fetch('/api/simulate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      });
      const data = (await resp.json()) as VascularWssResponse & { error?: string };
      if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
      setResult(data);
      const cr = await fetch('/api/cases');
      if (cr.ok) {
        const cd = (await cr.json()) as { cases?: VascularWssMetrics[] };
        setCachedList(cd.cases ?? []);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSolving(false);
    }
  };

  const PRESETS: Array<{ label: string; p: VascularWssParams }> = [
    {
      label: '⚡ 血透动静脉内瘘 AVF 摆动段 55% (高流量内膜增生 · Bird-Carreau)',
      p: { geometry: 'av_fistula_swing_segment', rheology: 'BirdCarreau', diameter_mm: 6.5, severity_pct: 55, mean_flow_ml_min: 920, heart_rate_bpm: 76, pulsatility_index: 1.1 },
    },
    {
      label: '🫧 感染性真菌性假性动脉瘤子囊 75% (偏心泡极高 RRT · Casson)',
      p: { geometry: 'mycotic_saccular_bleb', rheology: 'Casson', diameter_mm: 7.0, severity_pct: 75, mean_flow_ml_min: 440, heart_rate_bpm: 84, pulsatility_index: 1.3 },
    },
    {
      label: '🌀 锁骨下动脉 3D 空间扭折 55% (强螺旋 Dean 涡 · Bird-Carreau)',
      p: { geometry: 'subclavian_artery_kink', rheology: 'BirdCarreau', diameter_mm: 7.0, severity_pct: 55, mean_flow_ml_min: 480, heart_rate_bpm: 72, pulsatility_index: 1.4 },
    },
    {
      label: '💋 腹主-髂动脉对吻支架 D 形重塑 50% (分流隔嵴低剪切 · Casson)',
      p: { geometry: 'iliac_kissing_stents', rheology: 'Casson', diameter_mm: 9.0, severity_pct: 50, mean_flow_ml_min: 820, heart_rate_bpm: 70, pulsatility_index: 1.5 },
    },
    {
      label: '🕸️ 颈动脉蹼薄隔膜滞留袋 55% (青年卒中高 RRT/ECAP · Casson)',
      p: { geometry: 'carotid_web_shelf', rheology: 'Casson', diameter_mm: 6.5, severity_pct: 55, mean_flow_ml_min: 350, heart_rate_bpm: 72, pulsatility_index: 1.3 },
    },
    {
      label: '📿 纤维肌性发育不良 FMD 串珠样肾动脉 55% (多级振荡涡 · Bird-Carreau)',
      p: { geometry: 'fmd_string_of_beads', rheology: 'BirdCarreau', diameter_mm: 5.5, severity_pct: 55, mean_flow_ml_min: 440, heart_rate_bpm: 74, pulsatility_index: 1.2 },
    },
    {
      label: '🧠 椎基底动脉 3D 延长迂曲扩张 VBD 75% (极低剪切卒中血栓 · Casson)',
      p: { geometry: 'vertebrobasilar_dolichoectasia', rheology: 'Casson', diameter_mm: 4.5, severity_pct: 75, mean_flow_ml_min: 170, heart_rate_bpm: 72, pulsatility_index: 1.1 },
    },
    {
      label: '🪡 外科搭桥血管端侧吻合口兜帽狭窄 55% (吻合趾部高 OSI · Bird-Carreau)',
      p: { geometry: 'graft_anastomosis_hood', rheology: 'BirdCarreau', diameter_mm: 5.0, severity_pct: 55, mean_flow_ml_min: 240, heart_rate_bpm: 76, pulsatility_index: 1.5 },
    },
    {
      label: '🦵 腘动脉屈膝卡压弯曲 58% (PAES 强 Dean 涡 + 内弯高 OSI · Bird-Carreau)',
      p: { geometry: 'popliteal_entrapment_bend', rheology: 'BirdCarreau', diameter_mm: 6.0, severity_pct: 58, mean_flow_ml_min: 320, heart_rate_bpm: 74, pulsatility_index: 1.7 },
    },
    {
      label: '🦿 股浅动脉 SFA 支架双端再狭窄 55% (高脉动下肢波形 · Casson)',
      p: { geometry: 'femoral_stent_overlap', rheology: 'Casson', diameter_mm: 6.5, severity_pct: 55, mean_flow_ml_min: 380, heart_rate_bpm: 70, pulsatility_index: 1.8 },
    },
    {
      label: '🧬 3D 迂曲 S 型腹主动脉瘤 AAA 80% (扭转低剪切血栓 · Casson)',
      p: { geometry: 'tortuous_aaa_ectasia', rheology: 'Casson', diameter_mm: 18.0, severity_pct: 80, mean_flow_ml_min: 1900, heart_rate_bpm: 74, pulsatility_index: 1.5 },
    },
    {
      label: '🫘 肾动脉开口弯曲偏心斑块 55% (肾血管高血压 · Bird-Carreau)',
      p: { geometry: 'renal_ostial_plaque', rheology: 'BirdCarreau', diameter_mm: 5.5, severity_pct: 55, mean_flow_ml_min: 480, heart_rate_bpm: 76, pulsatility_index: 1.1 },
    },
    {
      label: '🌀 3D 立体螺旋扭转动脉 (Caro 螺旋流抑 OSI · Bird-Carreau)',
      p: { geometry: 'helical_swirl_artery', rheology: 'BirdCarreau', diameter_mm: 6.0, severity_pct: 35, mean_flow_ml_min: 360, heart_rate_bpm: 75, pulsatility_index: 1.3 },
    },
    {
      label: '💥 斑块狭窄 + 狭窄后动脉瘤囊 (极高→极低剪切跃变 · Casson)',
      p: { geometry: 'post_stenotic_aneurysm', rheology: 'Casson', diameter_mm: 6.5, severity_pct: 55, mean_flow_ml_min: 360, heart_rate_bpm: 75, pulsatility_index: 1.3 },
    },
    {
      label: '🫧 颅内偏心囊状脑动脉瘤 85% (Casson · 瘤顶高 RRT/ECAP)',
      p: { geometry: 'saccular_berry_aneurysm', rheology: 'Casson', diameter_mm: 4.5, severity_pct: 85, mean_flow_ml_min: 180, heart_rate_bpm: 72, pulsatility_index: 1.3 },
    },
    {
      label: '🌊 主动脉弓缩窄 CoA 55% + 缩窄后扩张 (Bird-Carreau)',
      p: { geometry: 'aortic_arch_coarctation', rheology: 'BirdCarreau', diameter_mm: 15.0, severity_pct: 55, mean_flow_ml_min: 2800, heart_rate_bpm: 76, pulsatility_index: 1.5 },
    },
    {
      label: '🫀 颈动脉窦膨大 + 55% 脂质斑块 (Bird-Carreau)',
      p: { geometry: 'carotid_bulb_plaque', rheology: 'BirdCarreau', diameter_mm: 6.5, severity_pct: 55, mean_flow_ml_min: 360, heart_rate_bpm: 75, pulsatility_index: 1.2 },
    },
    {
      label: '🩸 腹主动脉大动脉瘤 AAA 85% (Casson 屈服应力)',
      p: { geometry: 'fusiform_aaa', rheology: 'Casson', diameter_mm: 18.0, severity_pct: 85, mean_flow_ml_min: 1800, heart_rate_bpm: 72, pulsatility_index: 1.6 },
    },
    {
      label: '🐍 迂曲冠脉 S 型弯 + 50% 斑块 (Bird-Carreau)',
      p: { geometry: 'coronary_s_curve', rheology: 'BirdCarreau', diameter_mm: 3.5, severity_pct: 50, mean_flow_ml_min: 120, heart_rate_bpm: 80, pulsatility_index: 1.1 },
    },
    {
      label: '🔥 偏心重度 65% 颈动脉狭窄 (Herschel-Bulkley)',
      p: { geometry: 'eccentric_stenosis', rheology: 'HerschelBulkley', diameter_mm: 6.0, severity_pct: 65, mean_flow_ml_min: 380, heart_rate_bpm: 78, pulsatility_index: 1.4 },
    },
    {
      label: '🔗 支架内串联双再狭窄 (55% · 高脉动 PI=1.5)',
      p: { geometry: 'tandem_stent_restenosis', rheology: 'BirdCarreau', diameter_mm: 4.0, severity_pct: 55, mean_flow_ml_min: 160, heart_rate_bpm: 75, pulsatility_index: 1.5 },
    },
    {
      label: '⚖️ 颈动脉窦斑块牛顿基准对比 (Newtonian 3.5 mPa·s)',
      p: { geometry: 'carotid_bulb_plaque', rheology: 'Newtonian', diameter_mm: 6.5, severity_pct: 55, mean_flow_ml_min: 360, heart_rate_bpm: 75, pulsatility_index: 1.2 },
    },
  ];

  const k = result?.metrics.kpis;
  const tm = result?.metrics.timing_sec;

  return (
    <div className={`app-layout ${sidebarOpen ? '' : 'sidebar-collapsed'}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-top">
            <div className="brand-badge">{t.badge}</div>
            <div className="lang-switch">
              <button type="button" className={lang === 'zh' ? 'active' : ''} onClick={() => setLang('zh')}>中文</button>
              <button type="button" className={lang === 'en' ? 'active' : ''} onClick={() => setLang('en')}>EN</button>
            </div>
          </div>
          <h1>{t.title}</h1>
          <p>{t.subtitle}</p>
        </div>

        <section className="panel-section">
          <div className="section-title"><Droplets size={14} /> {t.sectionInput}</div>

          <div>
            <span className="sub-label">{t.presetsTitle}</span>
            <div className="preset-grid">
              {PRESETS.map((item) => (
                <button key={item.label} type="button" className="chip-preset" onClick={() => setParams(item.p)}>
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          <label className="select-row">
            <span>{t.geomLabel}</span>
            <select value={params.geometry} onChange={(e) => setParams({ ...params, geometry: e.target.value as VesselGeometry })}>
              <option value="carotid_bulb_plaque">{t.geomCarotid}</option>
              <option value="eccentric_stenosis">{t.geomStenosis}</option>
              <option value="fusiform_aaa">{t.geomAaa}</option>
              <option value="coronary_s_curve">{t.geomCoronary}</option>
              <option value="tandem_stent_restenosis">{t.geomTandem}</option>
              <option value="saccular_berry_aneurysm">{t.geomBerry}</option>
              <option value="aortic_arch_coarctation">{t.geomCoarct}</option>
              <option value="helical_swirl_artery">{t.geomHelical}</option>
              <option value="post_stenotic_aneurysm">{t.geomPostSac}</option>
              <option value="tortuous_aaa_ectasia">{t.geomTortAaa}</option>
              <option value="renal_ostial_plaque">{t.geomRenal}</option>
              <option value="popliteal_entrapment_bend">{t.geomPopliteal}</option>
              <option value="femoral_stent_overlap">{t.geomFemoralSfa}</option>
              <option value="vertebrobasilar_dolichoectasia">{t.geomDolicho}</option>
              <option value="graft_anastomosis_hood">{t.geomBypass}</option>
              <option value="carotid_web_shelf">{t.geomCarotidWeb}</option>
              <option value="fmd_string_of_beads">{t.geomFmdBeads}</option>
              <option value="subclavian_artery_kink">{t.geomSubclavianKink}</option>
              <option value="iliac_kissing_stents">{t.geomIliacKissing}</option>
              <option value="av_fistula_swing_segment">{t.geomAvfSwing}</option>
              <option value="mycotic_saccular_bleb">{t.geomMycoticBleb}</option>
            </select>
          </label>

          <label className="select-row">
            <span>{t.rheoLabel}</span>
            <select value={params.rheology} onChange={(e) => setParams({ ...params, rheology: e.target.value as RheologyModel })}>
              <option value="BirdCarreau">{t.rheoBC}</option>
              <option value="Casson">{t.rheoCasson}</option>
              <option value="HerschelBulkley">{t.rheoHB}</option>
              <option value="Newtonian">{t.rheoNewt}</option>
            </select>
          </label>

          <label className="input-row">
            <div className="input-head">
              <span>{t.diameter}</span>
              <input type="number" min={2.5} max={24} step={0.5} value={params.diameter_mm} onChange={(e) => setParams({ ...params, diameter_mm: Number(e.target.value) })} />
            </div>
            <input type="range" min={2.5} max={24} step={0.5} value={params.diameter_mm} onChange={(e) => setParams({ ...params, diameter_mm: Number(e.target.value) })} />
          </label>

          <label className="input-row">
            <div className="input-head">
              <span>{t.severity}</span>
              <input type="number" min={0} max={params.geometry === 'fusiform_aaa' || params.geometry === 'saccular_berry_aneurysm' || params.geometry === 'tortuous_aaa_ectasia' || params.geometry === 'vertebrobasilar_dolichoectasia' ? 90 : 70} step={5} value={params.severity_pct} onChange={(e) => setParams({ ...params, severity_pct: Number(e.target.value) })} />
            </div>
            <input type="range" min={0} max={params.geometry === 'fusiform_aaa' || params.geometry === 'saccular_berry_aneurysm' || params.geometry === 'tortuous_aaa_ectasia' || params.geometry === 'vertebrobasilar_dolichoectasia' ? 90 : 70} step={5} value={params.severity_pct} onChange={(e) => setParams({ ...params, severity_pct: Number(e.target.value) })} />
          </label>

          <label className="input-row">
            <div className="input-head">
              <span>{t.flowRate}</span>
              <input type="number" min={40} max={4500} step={20} value={params.mean_flow_ml_min} onChange={(e) => setParams({ ...params, mean_flow_ml_min: Number(e.target.value) })} />
            </div>
            <input type="range" min={40} max={3000} step={20} value={Math.min(params.mean_flow_ml_min, 3000)} onChange={(e) => setParams({ ...params, mean_flow_ml_min: Number(e.target.value) })} />
          </label>

          <label className="input-row">
            <div className="input-head">
              <span>{t.heartRate}</span>
              <input type="number" min={50} max={120} step={2} value={params.heart_rate_bpm} onChange={(e) => setParams({ ...params, heart_rate_bpm: Number(e.target.value) })} />
            </div>
            <input type="range" min={50} max={120} step={2} value={params.heart_rate_bpm} onChange={(e) => setParams({ ...params, heart_rate_bpm: Number(e.target.value) })} />
          </label>

          <label className="input-row">
            <div className="input-head">
              <span>{t.pulsatility}</span>
              <input type="number" min={0.4} max={2.2} step={0.1} value={params.pulsatility_index} onChange={(e) => setParams({ ...params, pulsatility_index: Number(e.target.value) })} />
            </div>
            <input type="range" min={0.4} max={2.2} step={0.1} value={params.pulsatility_index} onChange={(e) => setParams({ ...params, pulsatility_index: Number(e.target.value) })} />
          </label>

          <button type="button" className="run-btn" disabled={solving} onClick={handleSimulate}>
            {solving ? <Loader2 size={15} className="spin" /> : <Play size={15} />}
            {solving ? t.runningBtn : t.runBtn}
          </button>

          {error && (
            <div className="error-banner">
              <AlertCircle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{error}</span>
            </div>
          )}
        </section>

        <section className="panel-section">
          <div className="section-title"><Eye size={14} /> {t.sectionVisual}</div>

          <label className="select-row">
            <span>{t.wallFieldLabel}</span>
            <select value={wallField} onChange={(e) => setWallField(e.target.value as WallFieldId)}>
              <option value="TAWSS_pa">{t.wallFields.TAWSS_pa}</option>
              <option value="OSI">{t.wallFields.OSI}</option>
              <option value="RRT">{t.wallFields.RRT}</option>
              <option value="ECAP">{t.wallFields.ECAP}</option>
              <option value="Peak_WSS_pa">{t.wallFields.Peak_WSS_pa}</option>
              <option value="p_mmhg">{t.wallFields.p_mmhg}</option>
              <option value="mu_mpas">{t.wallFields.mu_mpas}</option>
            </select>
          </label>

          <label className="select-row">
            <span>{t.fluidFieldLabel}</span>
            <select value={fluidField} onChange={(e) => setFluidField(e.target.value as FluidFieldId)}>
              <option value="U_mag">{t.fluidFields.U_mag}</option>
              <option value="mu_mpas">{t.fluidFields.mu_mpas}</option>
              <option value="Shear_s">{t.fluidFields.Shear_s}</option>
              <option value="p_mmhg">{t.fluidFields.p_mmhg}</option>
            </select>
          </label>

          <label className="select-row">
            <span>{t.paletteLabel}</span>
            <select value={palette} onChange={(e) => setPalette(e.target.value as PaletteId)}>
              <option value="arterial">Arterial Clinical</option>
              <option value="rainbow">CAE Rainbow</option>
              <option value="viridis">Viridis Scientific</option>
            </select>
          </label>

          <label className="input-row">
            <div className="input-head">
              <span>{t.wallOpacity}</span>
              <span>{Math.round(wallOpacity * 100)}%</span>
            </div>
            <input type="range" min={0.15} max={1.0} step={0.05} value={wallOpacity} onChange={(e) => setWallOpacity(Number(e.target.value))} />
          </label>

          <label className="check-row"><input type="checkbox" checked={showWall} onChange={(e) => setShowWall(e.target.checked)} /> {t.toggleWall}</label>
          <label className="check-row"><input type="checkbox" checked={cutaway} onChange={(e) => setCutaway(e.target.checked)} /> {t.toggleCutaway}</label>
          <label className="check-row"><input type="checkbox" checked={showLong} onChange={(e) => setShowLong(e.target.checked)} /> {t.toggleLong}</label>
          <label className="check-row"><input type="checkbox" checked={showCross} onChange={(e) => setShowCross(e.target.checked)} /> {t.toggleCross}</label>
          <label className="check-row"><input type="checkbox" checked={showStreams} onChange={(e) => setShowStreams(e.target.checked)} /> {t.toggleStreams}</label>
          <label className="check-row"><input type="checkbox" checked={showEdges} onChange={(e) => setShowEdges(e.target.checked)} /> {t.toggleEdges}</label>
        </section>

        {cachedList.length > 0 && (
          <section className="panel-section">
            <div className="section-title"><Database size={14} /> {t.recentCases} ({cachedList.length})</div>
            <div className="cache-list">
              {cachedList.map((c) => (
                <button
                  key={c.case_key}
                  type="button"
                  className={`cache-item ${result?.case_key === c.case_key ? 'active' : ''}`}
                  onClick={() => {
                    setParams(c.params);
                    setResult(makeCachedResp(c));
                  }}
                >
                  <span>{c.params.geometry} · {c.params.rheology} · {c.params.severity_pct}%</span>
                  <strong>OSI {c.kpis.max_osi}</strong>
                </button>
              ))}
            </div>
          </section>
        )}
      </aside>

      <main className="main-stage">
        <header className="topbar">
          <div className="topbar-left">
            <button type="button" className="icon-btn" onClick={() => setSidebarOpen((s) => !s)}>
              {sidebarOpen ? <PanelLeftClose size={15} /> : <PanelLeftOpen size={15} />}
            </button>
            {result && (
              <>
                <span className={`pill-meta ${result.cached ? 'pill-ok' : 'pill-live'}`}>
                  <Zap size={12} /> {result.cached ? t.cachedTag : t.freshTag}
                </span>
                <span className="pill-meta">
                  <Activity size={12} /> {k?.n_cells.toLocaleString()} hex · {result.metrics.params.rheology}
                </span>
                {tm && (
                  <span className="pill-meta">
                    <Timer size={12} /> {tm.total}s (pimpleFoam {tm.pimple_foam}s)
                  </span>
                )}
              </>
            )}
          </div>
        </header>

        {k && (
          <section className="kpi-grid">
            <div className="kpi-card">
              <span>{t.kpiTawss}</span>
              <strong>{k.mean_tawss_pa} / {k.max_tawss_pa} Pa</strong>
              <small>Peak Sys: {k.peak_systolic_wss_pa} Pa</small>
            </div>
            <div className="kpi-card">
              <span>{t.kpiOsi}</span>
              <strong>{k.max_osi}</strong>
              <small>High OSI (&gt;0.2): {k.high_osi_area_pct}% area</small>
            </div>
            <div className="kpi-card">
              <span>{t.kpiRrt}</span>
              <strong>{k.max_rrt} Pa⁻¹</strong>
              <small>ECAP max: {k.max_ecap}</small>
            </div>
            <div className="kpi-card">
              <span>{t.kpiLowWss}</span>
              <strong>{k.low_tawss_area_pct}%</strong>
              <small>Mean OSI: {k.mean_osi}</small>
            </div>
            <div className="kpi-card">
              <span>{t.kpiFluid}</span>
              <strong>{k.peak_velocity_ms} m/s</strong>
              <small>Peak ΔP: {k.peak_dp_mmhg} mmHg</small>
            </div>
            <div className="kpi-card">
              <span>{t.kpiRheo}</span>
              <strong>{k.mean_viscosity_mpas} mPa·s</strong>
              <small>Re {k.reynolds_mean} · α = {k.womersley_alpha}</small>
            </div>
          </section>
        )}

        <div className="viewport-panel">
          <Wss3DViewer
            urls={result?.urls ?? null}
            wallField={wallField}
            fluidField={fluidField}
            palette={palette}
            wallOpacity={wallOpacity}
            showWall={showWall}
            cutaway={cutaway}
            showLong={showLong}
            showCross={showCross}
            showStreams={showStreams}
            showEdges={showEdges}
            loadingLabel={t.loadingVtp}
          />
        </div>

        {result && (
          <WssCharts
            metrics={result.metrics}
            axTitle={t.chartAxTitle}
            axSub={t.chartAxSub}
            beatTitle={t.chartBeatTitle}
            beatSub={t.chartBeatSub}
          />
        )}
      </main>
    </div>
  );
};
