// compare_panel.js – Multi-Stock Comparison component
import { postStockCompare } from "./api.js";

export async function renderComparePanel(symbols = ["RELIANCE", "TCS", "INFY"]) {
  const container = document.getElementById("compare-panel");
  if (!container) return;

  container.innerHTML = `
    <div class="p-6 bg-surface-lowest rounded-xl border border-surface-border/50 animate-pulse">
      <div class="h-6 bg-surface-high rounded w-1/3 mb-4"></div>
      <div class="h-32 bg-surface-high rounded mb-4"></div>
    </div>`;

  const data = await postStockCompare(symbols);
  const legacyItems = (data && data.comparison) ? data.comparison : (Array.isArray(data) ? data : null);
  const metricsMap = (data && data.metrics_data && typeof data.metrics_data === "object") ? data.metrics_data : null;
  const breakdownMap = (data && data.score_breakdown && typeof data.score_breakdown === "object") ? data.score_breakdown : {};

  let columns = "";
  if (legacyItems && legacyItems.length > 0) {
    columns = legacyItems.map(c => `
      <div class="p-4 bg-surface-low rounded-lg border border-surface-border/40 space-y-3">
        <div class="flex items-center justify-between border-b border-surface-border/30 pb-2">
          <h4 class="font-mono font-bold text-base text-gold cursor-pointer hover:underline" onclick="window.selectSymbol('${c.symbol}')">${(c.symbol || "").replace(".NS", "")}</h4>
          <span class="px-2 py-0.5 text-xs font-mono rounded border ${c.verdict === 'Buy' || c.verdict === 'Strong Buy' ? 'bg-green-900/60 text-green-300 border-green-700/50' : 'bg-surface-high text-gold border-surface-border'}">${c.verdict || "HOLD"}</span>
        </div>
        <div class="text-2xl font-mono font-bold text-white">${c.composite_score || 0} <span class="text-xs text-muted">/100</span></div>
        <div class="space-y-1.5 text-xs font-mono">
          <div class="flex justify-between text-muted"><span>Quality:</span> <strong class="text-white">${c.quality_score || "—"}</strong></div>
          <div class="flex justify-between text-muted"><span>Growth:</span> <strong class="text-white">${c.growth_score || "—"}</strong></div>
          <div class="flex justify-between text-muted"><span>Valuation:</span> <strong class="text-white">${c.valuation_score || "—"}</strong></div>
          <div class="flex justify-between text-muted"><span>Momentum:</span> <strong class="text-white">${c.momentum_score || "—"}</strong></div>
        </div>
      </div>`).join("");
  } else if (metricsMap && Object.keys(metricsMap).length > 0) {
    const fmt = (v, suffix = "") => (v !== null && v !== undefined && !Number.isNaN(Number(v))) ? `${Number(v).toFixed(2)}${suffix}` : "—";
    columns = Object.entries(metricsMap).map(([sym, m]) => {
      const sb = breakdownMap[sym] || {};
      const cleanSym = (sym || "").replace(".NS", "").replace(".BO", "");
      const retPct = m.price_return_pct;
      const retColor = (retPct != null && retPct >= 0) ? "text-green-300 border-green-700/50 bg-green-900/50" : "text-red-300 border-red-700/50 bg-red-900/40";
      const valTag = m.reverse_dcf_market_expectations || m.status || "OK";
      return `
      <div class="p-4 bg-surface-low rounded-lg border border-surface-border/40 space-y-3">
        <div class="flex items-center justify-between border-b border-surface-border/30 pb-2">
          <h4 class="font-mono font-bold text-base text-gold cursor-pointer hover:underline" onclick="window.selectSymbol('${cleanSym}')">${cleanSym}</h4>
          <span class="px-2 py-0.5 text-xs font-mono rounded border ${retColor}">${retPct != null ? (retPct >= 0 ? "+" : "") + fmt(retPct, "% 1Y") : (m.status || "N/A")}</span>
        </div>
        <div class="text-xl font-mono font-bold text-white">${m.price != null ? "₹" + Number(m.price).toLocaleString("en-IN") : "—"} <span class="text-xs text-muted font-normal">vs Bench: ${m.relative_return_vs_benchmark_pct != null ? fmt(m.relative_return_vs_benchmark_pct, "%") : "—"}</span></div>
        <div class="space-y-1.5 text-xs font-mono">
          <div class="flex justify-between text-muted"><span>ROCE / ROE:</span> <strong class="text-white">${fmt(m.roce_latest, "%")} / ${fmt(m.roe_latest, "%")}</strong></div>
          <div class="flex justify-between text-muted"><span>Debt / Equity:</span> <strong class="text-white">${fmt(m.debt_to_equity)}</strong></div>
          <div class="flex justify-between text-muted"><span>P/E &amp; Rev-DCF:</span> <strong class="text-white">${m.pe_ratio != null ? fmt(m.pe_ratio, "x") : "—"} | ${fmt(m.reverse_dcf_implied_growth_pct, "%")}</strong></div>
          <div class="flex justify-between text-muted"><span>Vol / Beta / Sharpe:</span> <strong class="text-white">${fmt(m.annualized_volatility_pct, "%")} / ${fmt(m.beta)} / ${sb.sharpe_ratio_proxy != null ? fmt(sb.sharpe_ratio_proxy) : "—"}</strong></div>
          <div class="flex justify-between text-muted"><span>ADTV (30d):</span> <strong class="text-white">${m.adtv_30d_cr != null ? "₹" + fmt(m.adtv_30d_cr, " Cr") : "—"}</strong></div>
          <div class="text-[11px] text-amber-300/90 pt-1 truncate" title="${valTag}">${valTag}</div>
        </div>
      </div>`;
    }).join("");
  } else {
    columns = `<div class="col-span-3 text-center text-xs text-muted p-4">No comparison metrics available for selected symbols.</div>`;
  }

  const corrEntries = (data && data.pairwise_correlations && typeof data.pairwise_correlations === "object")
    ? Object.entries(data.pairwise_correlations)
    : [];
  const corrFooter = corrEntries.length > 0
    ? `<div class="mt-3 pt-2 border-t border-surface-border/30 flex flex-wrap gap-3 text-xs font-mono text-muted"><span>Pairwise 1Y Return Correlations:</span>${corrEntries.map(([pair, val]) => `<span class="text-white">${pair.replaceAll(".NS", "")}: <strong class="text-gold">${Number(val).toFixed(3)}</strong></span>`).join("")}</div>`
    : "";

  const currentSymStr = symbols.join(", ");

  container.innerHTML = `
    <div class="p-6 bg-surface-lowest rounded-xl border border-surface-border/50 shadow-lg">
      <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-4">
        <div>
          <h3 class="text-lg font-bold text-white font-mono flex items-center gap-2">
            <span class="material-symbols-outlined text-gold">compare_arrows</span>
            Multi-Stock Fundamental & Technical Comparison
          </h3>
          <p class="text-xs text-muted mt-0.5 font-mono">Side-by-side Arbiter pillar metrics across selected equities</p>
        </div>
        
        <div class="flex items-center gap-2">
          <input type="text" id="compare-symbols-input" value="${currentSymStr}" placeholder="e.g. RELIANCE, TCS, INFY" 
                 class="px-3 py-1.5 text-xs font-mono bg-surface-low text-white rounded border border-surface-border focus:border-gold outline-none w-56">
          <button id="compare-btn" class="px-3 py-1.5 text-xs font-mono bg-gold/20 hover:bg-gold/30 text-gold rounded border border-gold/40 transition-colors">
            Compare
          </button>
        </div>
      </div>
      
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
        ${columns}
      </div>
      ${corrFooter}
    </div>`;

  // Attach click handler to Compare button
  const compareBtn = document.getElementById("compare-btn");
  const compareInput = document.getElementById("compare-symbols-input");

  if (compareBtn && compareInput) {
    compareBtn.addEventListener("click", () => {
      const raw = compareInput.value;
      const parsed = raw.split(",").map(s => s.trim().toUpperCase()).filter(Boolean);
      if (parsed.length > 0) {
        renderComparePanel(parsed);
      }
    });
  }
}

// Expose globally
window.renderComparePanel = renderComparePanel;
