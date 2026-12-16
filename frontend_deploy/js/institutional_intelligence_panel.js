// institutional_intelligence_panel.js — Institutional Intelligence UI Component
import * as api from './api.js';

function _esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function _actionBadgeColor(action) {
  const act = String(action || "").toUpperCase();
  if (act.includes("FRESH") || act.includes("INCREASE")) return "bg-emerald-500/20 text-emerald-300";
  if (act.includes("EXIT") || act.includes("TRIM")) return "bg-rose-500/20 text-rose-300";
  return "bg-slate-700 text-slate-300";
}

export async function renderInstitutionalPanel(containerId = 'institutional-panel-container', symbol = 'SHILCHAR') {
  const container = document.getElementById(containerId);
  if (!container) return;

  container.innerHTML = `<div class="p-4 text-xs font-mono text-gold animate-pulse">Loading Institutional Intelligence for ${_esc(symbol)}...</div>`;

  const [rankData, scoreData, altData, catalysts, concall, promoter, shareholding, superstarRecon, superstarRadar] = await Promise.all([
    api.loadInstitutionalRank(),
    api.loadInstitutionalScore(symbol),
    api.loadMultibaggerAltData(symbol),
    api.loadMultibaggerCatalysts(symbol),
    api.loadMultibaggerConcall(symbol),
    api.loadPromoterIntelligence(symbol),
    api.loadShareholdingPattern(symbol),
    api.loadSuperstarReconstruct(symbol),
    api.loadSuperstarRadar(),
  ]);

  const score = scoreData?.institutional_conviction_score ?? 'N/A';
  const rank = rankData?.ranked_universe?.[0]?.symbol ?? 'N/A';
  const concallSentiment = concall?.sentiment_label ?? 'NEUTRAL';
  const promoterHolding = promoter?.promoter_holding_pct ?? '—';
  const fiiHolding = shareholding?.pattern_intelligence?.fii_holding_pct ?? shareholding?.fii_holding_pct ?? '—';
  const diiHolding = shareholding?.pattern_intelligence?.dii_mf_holding_pct ?? shareholding?.dii_mf_holding_pct ?? '—';

  const reconDeals = (superstarRecon?.reconstructed_deals || []).slice(0, 5);
  const radarFeed = (superstarRadar?.results || []).slice(0, 5);

  const reconHtml = reconDeals.length
    ? reconDeals.map((d) => {
        const px = d.trade_price_inr != null ? `₹${Number(d.trade_price_inr).toFixed(2)}` : '—';
        const cmpDiff = d.cmp_vs_exec_pct != null ? `${d.cmp_vs_exec_pct > 0 ? '+' : ''}${d.cmp_vs_exec_pct}%` : '—';
        const dt = d.deal_date || 'Q-End';
        const valCr = d.trade_value_cr != null ? `₹${d.trade_value_cr} Cr` : `${d.current_holding_pct ?? 0}%`;
        const followTag = d.attribution?.follow_status || d.tier || '';
        return `
          <div class="flex flex-wrap items-center justify-between gap-2 py-1.5 border-b border-slate-800/70 text-[11px]">
            <div class="flex items-center gap-2">
              <span class="px-1.5 py-0.5 rounded font-mono ${_actionBadgeColor(d.action)}">${_esc(d.action)}</span>
              <span class="text-slate-200 font-medium">${_esc(d.investor_name)}</span>
              <span class="text-slate-500 font-mono">(${_esc(d.tier)})</span>
            </div>
            <div class="font-mono text-slate-300">
              ${_esc(dt)} · Entry ${px} · CMP ${cmpDiff} · ${valCr}
              ${followTag ? `<span class="ml-1 text-amber-300">[${_esc(followTag)}]</span>` : ''}
            </div>
          </div>`;
      }).join('')
    : `<p class="text-slate-400">No dated smart-money entry/exit events stored for ${_esc(symbol)} yet.</p>`;

  const radarHtml = radarFeed.length
    ? radarFeed.map((r) => `
        <div class="flex items-center justify-between py-1 border-b border-slate-800/60 text-[11px]">
          <span><strong class="text-gold">${_esc(r.symbol)}</strong> · ${_esc(r.entity_name || r.client_name)}</span>
          <span class="font-mono ${_actionBadgeColor(r.action)} px-1.5 rounded">${_esc(r.action)} · ${_esc(r.deal_date || '')} · ₹${r.trade_price_inr ?? '—'}</span>
        </div>`).join('')
    : `<p class="text-slate-400">No live market-wide NSE bulk/block alerts ingested yet.</p>`;

  container.innerHTML = `
    <div class="bg-slate-900 border border-gold/30 rounded-lg p-5 font-sans space-y-4">
      <div class="flex items-center justify-between border-b border-slate-800 pb-3">
        <h3 class="text-base font-bold text-gold flex items-center gap-2">
          🏛️ Institutional Rank & Follow-the-Money Screener — ${_esc(symbol)}
        </h3>
        <span class="text-xs px-2 py-1 bg-gold/10 text-gold rounded font-mono">Tier-1 Institutional Radar</span>
      </div>

      <div class="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
        <div class="bg-slate-800/60 p-3 rounded border border-slate-700">
          <div class="text-slate-400">Institutional Conviction</div>
          <div class="text-lg font-bold text-emerald-400 mt-1">${score} / 100</div>
        </div>
        <div class="bg-slate-800/60 p-3 rounded border border-slate-700">
          <div class="text-slate-400">Top Rated Symbol</div>
          <div class="text-lg font-bold text-gold mt-1">${_esc(rank)}</div>
        </div>
        <div class="bg-slate-800/60 p-3 rounded border border-slate-700">
          <div class="text-slate-400">Concall Tone</div>
          <div class="text-lg font-bold text-amber-400 mt-1">${_esc(concallSentiment)}</div>
        </div>
        <div class="bg-slate-800/60 p-3 rounded border border-slate-700">
          <div class="text-slate-400">Promoter / FII / DII</div>
          <div class="text-lg font-bold text-blue-400 mt-1">${promoterHolding}% / ${fiiHolding}% / ${diiHolding}%</div>
        </div>
      </div>

      <div class="bg-slate-800/50 p-3 rounded border border-slate-700/70 text-xs">
        <h4 class="font-semibold text-emerald-300 mb-2">💰 Follow the Money — Dated Entry / Exit Ledger (${_esc(symbol)})</h4>
        ${reconHtml}
      </div>

      <div class="bg-slate-800/50 p-3 rounded border border-slate-700/70 text-xs">
        <h4 class="font-semibold text-gold mb-2">📡 Live Market Superstar Radar (NSE Bulk/Block Deals)</h4>
        ${radarHtml}
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
        <div class="bg-slate-800/40 p-3 rounded border border-slate-700/60">
          <h4 class="font-semibold text-slate-200 mb-2">📡 Alt-Data & Scuttlebutt Signals</h4>
          <p class="text-slate-400 leading-relaxed">${_esc(altData?.scuttlebutt_summary || 'No alt-data signals recorded for symbol.')}</p>
        </div>
        <div class="bg-slate-800/40 p-3 rounded border border-slate-700/60">
          <h4 class="font-semibold text-slate-200 mb-2">🚀 Growth Catalysts & Order Book</h4>
          <p class="text-slate-400 leading-relaxed">${_esc(catalysts?.catalysts_summary || 'Order book & expansion pipeline active.')}</p>
        </div>
      </div>
    </div>
  `;
}
