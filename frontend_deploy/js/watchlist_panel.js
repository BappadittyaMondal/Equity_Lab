/**
 * watchlist_panel.js — Live Database & Digest Watchlist Panel (watchlist_500)
 * Loads persisted watchlist symbols from /api/v1/watchlist and live digest scores
 * from /api/v1/digest/watchlist without fabricated mock scores or prices.
 */
import { selectSymbol } from "./main_canvas.js";
import { apiFetch } from "./api.js";

function _normalizeSym(sym) {
  return String(sym || "").trim().toUpperCase().replace(".NS", "").replace(".BO", "");
}

function _deriveRisk(score) {
  if (score === null || score === undefined || Number.isNaN(Number(score))) return "Unverified";
  const s = Number(score);
  return s >= 70 ? "Low" : s >= 45 ? "Med" : "High";
}

async function _hydrateWatchlistFromBackend() {
  let digestMap = {};
  try {
    const dResp = await apiFetch("/api/v1/digest/watchlist");
    if (dResp.ok) {
      const dPayload = await dResp.json();
      digestMap = dPayload.data || {};
    }
  } catch (_) {}

  try {
    const wResp = await apiFetch("/api/v1/watchlist");
    if (wResp.ok) {
      const wPayload = await wResp.json();
      const rawItems = Array.isArray(wPayload) ? wPayload : (wPayload.items || []);
      const normalized = rawItems.map(item => {
        const clean = _normalizeSym(item.symbol);
        const dig = digestMap[item.symbol] || digestMap[`${clean}.NS`] || digestMap[clean] || null;
        const score = (item.score !== undefined && item.score !== null)
          ? Number(item.score)
          : (dig && dig.conviction_score !== undefined ? Number(dig.conviction_score) : null);
        const price = (item.current_price !== undefined && item.current_price !== null && Number(item.current_price) > 0)
          ? Number(item.current_price)
          : (item.price !== undefined && item.price !== null && Number(item.price) > 0 ? Number(item.price) : null);
        const chg = (item.change_pct !== undefined && item.change_pct !== null) ? Number(item.change_pct) : null;
        return {
          symbol: clean,
          name: item.company_name || item.name || clean,
          price,
          chg,
          score,
          risk: _deriveRisk(score),
          category: item.category || "ALL",
        };
      });
      if (normalized.length > 0) {
        window.__IERL_WATCHLIST_DATA = normalized;
        return;
      }
    }
  } catch (_) {}

  // Fall back to digest symbols only if DB watchlist empty/unreachable (still zero fake scores)
  const digEntries = Object.entries(digestMap);
  if (digEntries.length > 0) {
    window.__IERL_WATCHLIST_DATA = digEntries.map(([sym, call]) => {
      const clean = _normalizeSym(sym);
      const sc = call && call.conviction_score !== undefined ? Number(call.conviction_score) : null;
      return {
        symbol: clean,
        name: clean,
        price: null,
        chg: null,
        score: sc,
        risk: _deriveRisk(sc),
        category: "ALL",
      };
    });
    return;
  }

  window.__IERL_WATCHLIST_DATA = window.__IERL_WATCHLIST_DATA || [];
}

export async function renderWatchlistPanel() {
  const container = document.getElementById("watchlist-body");
  if (!container) return;

  window.__IERL_WATCHLIST_DATA = window.__IERL_WATCHLIST_DATA || [];
  window.filterWatchlistCategory = filterWatchlistCategory;
  window.addSymbolToWatchlist = addSymbolToWatchlist;

  container.innerHTML = `
    <div class="flex flex-col h-full space-y-3">
      <div class="tab-bar">
        <button class="tab-btn active" data-cat="ALL" onclick="window.filterWatchlistCategory('ALL')">All (500)</button>
        <button class="tab-btn" data-cat="Multibagger" onclick="window.filterWatchlistCategory('Multibagger')">🚀 Multibagger</button>
        <button class="tab-btn" data-cat="SIP" onclick="window.filterWatchlistCategory('SIP')">💎 SIP</button>
        <button class="tab-btn" data-cat="Swing" onclick="window.filterWatchlistCategory('Swing')">⚡ Swing</button>
        <button class="tab-btn" data-cat="Turnaround" onclick="window.filterWatchlistCategory('Turnaround')">🔄 Turnaround</button>
      </div>

      <div class="flex items-center gap-2">
        <input type="text" id="watchlist-add-input" class="form-input text-xs" placeholder="Add Ticker to Watchlist (e.g., KEI)..." />
        <button onclick="window.addSymbolFromInput()" class="btn-primary text-xs px-3 py-1.5 whitespace-nowrap">+ Add</button>
      </div>

      <div class="flex-1 overflow-x-auto" id="watchlist-table-container">
        <p class="text-xs text-muted p-3">Loading live watchlist from backend...</p>
      </div>
    </div>
  `;

  window.addSymbolFromInput = () => {
    const input = document.getElementById("watchlist-add-input");
    if (input && input.value.trim()) {
      addSymbolToWatchlist(input.value.trim());
      input.value = "";
    }
  };

  await _hydrateWatchlistFromBackend();
  filterWatchlistCategory("ALL");
}

export function filterWatchlistCategory(cat = "ALL") {
  const tabBtns = document.querySelectorAll("#watchlist-window .tab-btn");
  tabBtns.forEach(btn => {
    btn.classList.toggle("active", btn.getAttribute("data-cat") === cat);
  });

  const tableContainer = document.getElementById("watchlist-table-container");
  if (!tableContainer) return;

  const data = window.__IERL_WATCHLIST_DATA || [];
  const filtered = cat === "ALL" ? data : data.filter(item => item.category === cat);

  if (filtered.length === 0) {
    tableContainer.innerHTML = `<p class="text-xs text-muted p-3">No verified watchlist entries loaded for '${cat}'. Add a symbol or verify backend connectivity.</p>`;
    return;
  }

  const rows = filtered.map(item => {
    const hasChg = item.chg !== null && item.chg !== undefined && !Number.isNaN(Number(item.chg));
    const chgColor = !hasChg ? "text-muted" : (item.chg >= 0 ? "text-green font-semibold" : "text-red font-semibold");
    const arrow = !hasChg ? "" : (item.chg >= 0 ? "▲ " : "▼ ");
    const chgDisplay = hasChg ? `${arrow}${Number(item.chg).toFixed(2)}%` : "Unverified";
    const priceDisplay = (item.price !== null && item.price !== undefined) ? `₹${Number(item.price).toLocaleString("en-IN")}` : "Unverified";
    const hasScore = item.score !== null && item.score !== undefined && !Number.isNaN(Number(item.score));
    const scoreBadgeClass = !hasScore ? "badge-neutral" : (item.score >= 70 ? "badge-success" : item.score >= 45 ? "badge-warning" : "badge-neutral");
    const scoreDisplay = hasScore ? `${Number(item.score)} Conviction` : "UNVERIFIED";

    return `
      <tr class="border-b border-surface-border/40 hover:bg-surface-high/60 transition-colors cursor-pointer" onclick="window.selectSymbol('${item.symbol}')">
        <td class="py-2 px-3 font-mono font-bold text-gold text-xs">${item.symbol}</td>
        <td class="py-2 px-3 text-xs font-mono text-white">${priceDisplay}</td>
        <td class="py-2 px-3 text-xs font-mono ${chgColor}">${chgDisplay}</td>
        <td class="py-2 px-3 text-xs text-right">
          <span class="badge ${scoreBadgeClass}">${scoreDisplay}</span>
        </td>
      </tr>
    `;
  }).join("");

  tableContainer.innerHTML = `
    <table class="data-table">
      <thead>
        <tr>
          <th>Symbol</th>
          <th>Price</th>
          <th>Change</th>
          <th class="text-right">Conviction Level</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

export async function addSymbolToWatchlist(symbol, category = "Multibagger") {
  if (!symbol) return;
  const cleanSym = _normalizeSym(symbol);

  window.__IERL_WATCHLIST_DATA = window.__IERL_WATCHLIST_DATA || [];

  if (window.__IERL_WATCHLIST_DATA.some(i => i.symbol === cleanSym)) {
    filterWatchlistCategory("ALL");
    return;
  }

  let realPrice = null;
  let realChg = null;
  let realScore = null;

  try {
    await apiFetch("/api/v1/watchlist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol: cleanSym, company_name: cleanSym, notes: category })
    });
  } catch (_) {}

  try {
    const qResp = await apiFetch(`/api/v1/ticker/${encodeURIComponent(cleanSym)}`);
    if (qResp.ok) {
      const qData = await qResp.json();
      if (qData && qData.price) {
        realPrice = Number(qData.price);
        realChg = qData.change_percent !== undefined ? Number(qData.change_percent) : null;
      }
    }
  } catch (_) {}

  try {
    const sResp = await apiFetch(`/api/v1/research/scorecard?symbol=${encodeURIComponent(cleanSym)}`);
    if (sResp.ok) {
      const sData = await sResp.json();
      if (sData && sData.scores && sData.scores.overall_score !== undefined && sData.scores.overall_score !== null) {
        realScore = Number(sData.scores.overall_score);
      }
    }
  } catch (_) {}

  window.__IERL_WATCHLIST_DATA.unshift({
    symbol: cleanSym,
    name: cleanSym,
    price: realPrice,
    chg: realChg,
    score: realScore,
    risk: _deriveRisk(realScore),
    category
  });

  filterWatchlistCategory("ALL");
}
