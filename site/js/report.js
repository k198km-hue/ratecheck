/* RateCheck — printable Pro report (report.html?role=slug&region=code&level=all) */
(function () {
  "use strict";
  var CFG = window.RATECHECK_CONFIG || {};
  var PRO_STORE = "rc_pro_v1";
  var LEVEL_LABELS = { all: "All levels", junior: "Junior", mid: "Mid-level", senior: "Senior" };

  function $(s) { return document.querySelector(s); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function safeUrl(u) { return /^https?:\/\//i.test(String(u || "")) ? String(u) : "#"; }
  function fmtUsd(n) { return (n == null || isNaN(n)) ? "—" : "$" + Math.round(Number(n)).toLocaleString("en-US"); }
  function fmtDate(iso) {
    if (!iso) return "—";
    var d = new Date(iso); if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
  }
  function fmtDateTime(iso) {
    var d = iso ? new Date(iso) : new Date();
    return d.toLocaleString("en-US", { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";
  }
  // The RateCheck live report is free and open to everyone (RateCheck Pro $19 is the downloadable data pack).
  function proState() {
    return { kind: "free" };
  }
  function quantile(sorted, q) {
    var n = sorted.length; if (!n) return null; if (n === 1) return sorted[0];
    var k = (n - 1) * q, f = Math.floor(k), c = Math.ceil(k);
    if (f === c) return sorted[Math.round(k)];
    return sorted[f] + (sorted[c] - sorted[f]) * (k - f);
  }
  function computeStats(points) {
    if (!points || !points.length) return { n: 0, nVerified: 0, basisVerified: false };
    var verified = points.filter(function (p) { return p.verified; });
    var use = verified.length >= 3 ? verified : points;
    var vals = use.map(function (p) { return Number(p.value); }).filter(function (v) { return !isNaN(v); }).sort(function (a, b) { return a - b; });
    if (!vals.length) return { n: 0, nVerified: 0, basisVerified: false };
    return { n: vals.length, nVerified: verified.length, basisVerified: verified.length >= 3, min: vals[0], p25: quantile(vals, 0.25), median: quantile(vals, 0.5), p75: quantile(vals, 0.75), max: vals[vals.length - 1] };
  }

  function params() {
    var q = new URLSearchParams(location.search);
    return { role: q.get("role") || "", region: q.get("region") || "global", level: q.get("level") || "all" };
  }

  function renderDist(points, stats) {
    var span = Math.max(1, stats.max - stats.min);
    var dmin = Math.max(0, stats.min - span * 0.08), dmax = stats.max + span * 0.08, dspan = Math.max(1, dmax - dmin);
    function pos(v) { return Math.max(0, Math.min(100, ((v - dmin) / dspan) * 100)); }
    var h = '<div class="rp-dist"><div class="rp-dist-track">';
    h += '<div class="rp-dist-axis"></div>';
    h += '<div class="rp-dist-band" style="left:' + pos(stats.p25).toFixed(2) + '%;width:' + Math.max(1.5, pos(stats.p75) - pos(stats.p25)).toFixed(2) + '%"></div>';
    h += '<div class="rp-dist-median" style="left:' + pos(stats.median).toFixed(2) + '%"></div>';
    points.slice().sort(function (a, b) { return a.value - b.value; }).forEach(function (p, i) {
      h += '<div class="rp-dist-dot' + (p.verified ? "" : " unv") + '" style="left:' + pos(p.value).toFixed(2) + '%;top:' + (13 + (i % 3) * 8) + 'px"></div>';
    });
    h += '</div><div class="rp-dist-scale"><span>' + fmtUsd(dmin) + '</span><span>USD / hour · dots = rate points · band = P25–P75 · line = median</span><span>' + fmtUsd(dmax) + "</span></div></div>";
    return h;
  }

  function build(data, role, region, level) {
    var b = data.benchmarks[role.slug + "|" + region.code];
    if (!b) return null;
    var allPts = (b.points || []);
    var pts = level === "all" ? allPts.slice() : allPts.filter(function (p) { return p.seniority === level && p.verified; });
    var stats = computeStats(pts);
    var srcById = {};
    (b.sources || []).forEach(function (s) { srcById[s.id] = s; });
    var generated = fmtDateTime(null);
    var license = proState();

    var h = [];
    h.push('<header class="rp-head"><div><div class="rp-brand"><span class="mark">R</span> RateCheck</div><div style="font-size:10.5px;color:#667085;margin-top:4px">Live Freelance Rate Benchmarks · Ivy Studio</div></div>' +
      '<div class="rp-meta"><b>Freelance Rate Report</b><br>Generated ' + esc(generated) + '<br>Data snapshot <b>' + esc(fmtDate(data.meta.generated_at)) + '</b> (' + esc(data.meta.generated_at_kst || "") + ')<br>' +
      (license ? "Free live report · RateCheck 2026" : "Free live report · RateCheck 2026") + '</div></header>');

    h.push('<div class="rp-title-row"><p class="rp-kicker">Hourly rate benchmark · ' + esc(LEVEL_LABELS[level] || "All levels") + '</p><h1>' + esc(role.name) + ' rates in ' + esc(region.name) + '</h1>' +
      '<p class="sub">' + esc(role.category || "") + ' — ' + esc(role.blurb || "") + '</p></div>');

    if (!stats.n) {
      h.push('<p class="rp-note" style="margin-top:20px">No verified rate points were found for this slice in the latest snapshot. Try “All levels” or another region.</p>');
      return h.join("");
    }

    h.push('<div class="rp-kpis">' +
      '<div class="rp-kpi hero"><div class="lbl">Median</div><div class="val">' + fmtUsd(stats.median) + '</div><div class="sm">USD per hour</div></div>' +
      '<div class="rp-kpi"><div class="lbl">Typical range (P25–P75)</div><div class="val">' + fmtUsd(stats.p25) + "–" + fmtUsd(stats.p75) + '</div><div class="sm">middle half of rate points</div></div>' +
      '<div class="rp-kpi"><div class="lbl">Low – High</div><div class="val">' + fmtUsd(stats.min) + "–" + fmtUsd(stats.max) + '</div><div class="sm">collected range</div></div>' +
      '<div class="rp-kpi"><div class="lbl">Sample</div><div class="val">' + stats.n + '</div><div class="sm">' + stats.nVerified + ' quote-verified · ' + (b.n_sources || 0) + ' sources</div></div>' +
      '</div>');

    if (stats.n < 3 || !stats.basisVerified) {
      h.push('<p class="rp-note" style="margin-top:8px"><b>Limited data:</b> ' + stats.nVerified + ' of ' + stats.n + ' rate points in this slice passed quote re-verification. Treat these figures as directional.</p>');
    }

    h.push(renderDist(pts, stats));

    if (b.summary) {
      h.push('<h2>Market summary</h2><p>' + esc(b.summary) + '</p>');
    }

    // seniority breakdown
    var senKeys = ["junior", "mid", "senior"].filter(function (k) { return b.seniority && b.seniority[k]; });
    if (senKeys.length) {
      h.push('<h2>Median by experience level</h2><table><thead><tr><th>Level</th><th class="num">Median</th><th class="num">P25–P75</th><th class="num">Points</th></tr></thead><tbody>');
      senKeys.forEach(function (k) {
        var s = b.seniority[k];
        h.push("<tr><td>" + esc(LEVEL_LABELS[k]) + '</td><td class="num">' + fmtUsd(s.median) + '</td><td class="num">' + (s.n > 1 ? fmtUsd(s.p25) + "–" + fmtUsd(s.p75) : "—") + '</td><td class="num">' + s.n + "</td></tr>");
      });
      h.push("</tbody></table>");
    }

    // regional comparison
    var regRows = (data.regions || []).map(function (rg) {
      var rb = data.benchmarks[role.slug + "|" + rg.code];
      var rs = rb ? computeStats(rb.points || []) : { n: 0 };
      return { rg: rg, s: rs };
    });
    h.push('<h2>Same role across regions</h2><table><thead><tr><th>Region</th><th class="num">Median</th><th class="num">P25–P75</th><th class="num">Points</th></tr></thead><tbody>');
    regRows.forEach(function (x) {
      if (!x.s.n) { h.push("<tr><td>" + esc(x.rg.name) + '</td><td class="num">—</td><td class="num">—</td><td class="num">0</td></tr>'); return; }
      h.push("<tr><td>" + esc(x.rg.name) + (x.rg.code === region.code ? " (this report)" : "") + '</td><td class="num">' + fmtUsd(x.s.median) + '</td><td class="num">' + fmtUsd(x.s.p25) + "–" + fmtUsd(x.s.p75) + '</td><td class="num">' + x.s.n + "</td></tr>");
    });
    h.push("</tbody></table>");

    // rate points
    h.push('<h2>Rate points (' + pts.length + ')</h2><table><thead><tr><th class="num">USD/hr</th><th class="num">Stated range</th><th>Level</th><th>Market</th><th>Source</th><th>Quote check</th></tr></thead><tbody>');
    pts.slice().sort(function (a, c) { return a.value - c.value; }).forEach(function (p) {
      var src = srcById[p.source_id] || {};
      h.push('<tr><td class="num">' + fmtUsd(p.value) + '</td><td class="num">' + (p.low && p.high ? fmtUsd(p.low) + "–" + fmtUsd(p.high) : "—") + '</td><td>' + esc(LEVEL_LABELS[p.seniority] || "All levels") + '</td><td>' + esc(p.region_label || "—") + '</td><td>' + esc(src.title || src.url || "—") + '</td><td>' + (p.verified ? '<span class="rp-ok">Verified ' + Math.round((p.quote_score || 0) * 100) + '%</span>' : '<span class="rp-warn">Not re-verified</span>') + "</td></tr>");
    });
    h.push("</tbody></table>");

    // sources appendix
    h.push('<h2>Source appendix (' + (b.sources || []).length + ')</h2>');
    (b.sources || []).forEach(function (s) {
      var q = allPts.filter(function (p) { return p.source_id === s.id && p.quote; });
      h.push('<div class="rp-source"><div class="rp-source-top"><span class="rp-source-title">' + esc(s.title || s.url) + '</span><span class="rp-source-meta">' + (s.verified ? "Quote verified" : "Not re-verified") + ' · ' + q.length + ' point' + (q.length === 1 ? "" : "s") + '</span></div>');
      q.slice(0, 3).forEach(function (p) {
        h.push('<blockquote>“' + esc(p.quote) + '” <span>— ' + fmtUsd(p.value) + '/hr · match ' + Math.round((p.quote_score || 0) * 100) + '%</span></blockquote>');
      });
      h.push('<div class="rp-src-url">' + esc(s.url) + "</div></div>");
    });

    // methodology
    h.push('<h2>Methodology</h2><ul class="rp-method">' +
      '<li><b>Collection.</b> For each role and region the pipeline asks Context.dev (POST /v1/web/answers, fast mode) for recent public rate guides, surveys, marketplace rate pages and job posts that state freelance pay, with a verbatim quote and source URL for every figure. A second, differently phrased query fills thin benchmarks.</li>' +
      '<li><b>Normalisation.</b> Every point is converted to USD per hour. A stated range becomes its midpoint; a single stated typical/median rate is used as-is. Implausible values (under $2 or over $1,200 per hour) are dropped.</li>' +
      '<li><b>Quote verification.</b> Each unique source page is re-read with Context.dev Scrape and the quote is matched against the live page text (token coverage + numbers). Points that fail re-verification are marked and excluded from the headline statistics unless a benchmark has fewer than 3 verified points.</li>' +
      '<li><b>Statistics.</b> Median = 50th percentile of the verified points; typical range = 25th–75th percentile (linear interpolation). Points are unweighted, so “Worldwide” is a median across published points, not a market-size-weighted average.</li>' +
      '<li><b>Snapshot.</b> ' + esc(data.meta.provider || "Context.dev API") + '. Collected ' + esc(data.meta.generated_at_kst || data.meta.generated_at) + ' · ' + (data.meta.point_count || 0) + ' points · ' + (data.meta.verified_point_count || 0) + ' quote-verified · ' + (data.meta.source_count || 0) + ' unique sources.</li>' +
      '</ul>');
    h.push('<p class="rp-fine">Disclaimer: RateCheck is a research tool, not financial or legal advice. Rates are estimates built from public postings and rate guides and vary with scope, seniority, client and currency. Verify details against the linked sources. © 2026 Ivy Studio · ' + esc(CFG.contactEmail || "") + '</p>');
    h.push('<div class="rp-footer"><span>RateCheck — Live Freelance Rate Benchmarks</span><span>' + esc((CFG.siteUrl || "").replace(/^https?:\/\//, "")) + '</span></div>');
    return h.join("");
  }

  function init() {
    var p = params();
    var lock = $("#report-lock"), sheet = $("#report-sheet");
    var back = $("#back-link");
    if (back) back.href = "index.html" + (p.role ? "#/r/" + p.role + "/" + p.region + (p.level !== "all" ? "/" + p.level : "") : "");
    if ($("#print-btn")) $("#print-btn").addEventListener("click", function () { window.print(); });

    var pro = proState();
    if (!pro) {
      lock.hidden = false; sheet.hidden = true;
      return;
    }
    fetch("data/benchmarks.json").then(function (r) { return r.json(); }).then(function (data) {
      var role = (data.roles || []).filter(function (r) { return r.slug === p.role; })[0];
      var region = (data.regions || []).filter(function (r) { return r.code === p.region; })[0];
      if (!role || !region) { lock.hidden = false; lock.querySelector("h1").textContent = "Report not found"; return; }
      var html = build(data, role, region, ["all", "junior", "mid", "senior"].indexOf(p.level) >= 0 ? p.level : "all");
      if (!html) { lock.hidden = false; lock.querySelector("h1").textContent = "Report not found"; return; }
      document.title = role.name + " rates in " + region.name + " — RateCheck Report";
      sheet.innerHTML = html;
      sheet.hidden = false; lock.hidden = true;
    }).catch(function () { lock.hidden = false; lock.querySelector("h1").textContent = "Could not load report data"; });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
