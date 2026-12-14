(async function () {
  const [study, demGrid, indiaGeo] = await Promise.all([
    fetch("../data/kutch_rajasthan_reverse_river.json").then((r) => r.json()),
    fetch("../data/india_dem_4km.json").then((r) => r.json()),
    fetch("../vendor/india_states.json").then((r) => r.json()),
  ]);

  const FX_INR = study.desalination.fx_inr_per_usd || 85.0;
  const SCENARIOS = study.desalination.scenarios;
  const SCEN_IDS = Object.keys(SCENARIOS);
  const CORRIDORS = study.corridors;
  const CORR_IDS = Object.keys(CORRIDORS);
  const BASELINE_LCOW = SCENARIOS.baseline_2026.total_coastal_inr_m3;

  // Decode int16 Pan-India DEM grid for zoomed Gujarat-Rajasthan terrain map
  const rawBin = atob(demGrid.data_b64);
  const u8 = new Uint8Array(rawBin.length);
  for (let i = 0; i < rawBin.length; i++) u8[i] = rawBin.charCodeAt(i);
  const elevArr = new Int16Array(u8.buffer);

  function gridElev(lat, lon) {
    if (lat < demGrid.lat_min || lat >= demGrid.lat_max || lon < demGrid.lon_min || lon >= demGrid.lon_max) return null;
    const r = Math.floor((demGrid.lat_max - lat) / demGrid.step_deg);
    const c = Math.floor((lon - demGrid.lon_min) / demGrid.step_deg);
    if (r < 0 || r >= demGrid.rows || c < 0 || c >= demGrid.cols) return null;
    const v = elevArr[r * demGrid.cols + c];
    return v === demGrid.nodata ? null : v;
  }

  // Physics helpers matching main/geoharness/reverse_river.py
  function crf(wacc, lifeYr) {
    if (wacc <= 0) return 1 / Math.max(1, lifeYr);
    const f = Math.pow(1 + wacc, lifeYr);
    return (wacc * f) / (f - 1);
  }

  function computeThermoMinSec(salinityGl, recovery = 0.50, tempC = 28.0) {
    const molarMass = 58.44;
    const iEff = 1.855;
    const rGas = 8.31446;
    const tk = 273.15 + tempC;
    const piMpa = (iEff * (salinityGl / molarMass) * rGas * tk) / 1000.0;
    const secThermo = (piMpa / recovery) * Math.log(1 / (1 - recovery)) / 3.6;
    const secPractical = secThermo * 1.38;
    const piRef = (iEff * (35.0 / molarMass) * rGas * 298.15) / 1000.0;
    const secRef = (piRef / 0.50) * Math.log(1 / 0.50) / 3.6;
    return {
      piMpa,
      secThermo,
      secPractical,
      secRef,
      penaltyPct: (100 * (secThermo - secRef)) / secRef,
    };
  }

  function computeConveyance(lengthKm, staticLiftM, diamM, flowM3s, tariffInr, tunnelShare, pumpEff = 0.82, wacc = 0.07, lifeYr = 40) {
    const area = Math.PI * (diamM / 2) * (diamM / 2);
    const vel = flowM3s / area;
    const fDw = 0.014;
    const frictionHeadM = fDw * ((lengthKm * 1000) / diamM) * (vel * vel) / (2 * 9.81);
    const totalHeadM = staticLiftM + frictionHeadM;
    const pumpKwh = (9810 * totalHeadM) / (3.6e6 * pumpEff);
    const pumpOpex = pumpKwh * tariffInr;

    const diamScale = Math.pow(diamM / 5.0, 1.35);
    const blendedCrKm = (1 - tunnelShare) * (42.0 * diamScale) + tunnelShare * (210.0 * diamScale);
    const totalCapexInr = blendedCrKm * 1e7 * lengthKm;
    const annualM3 = flowM3s * 86400 * 365 * 0.90;
    const annualCostInr = totalCapexInr * (crf(wacc, lifeYr) + 0.012);
    const pipeCapexOm = annualCostInr / annualM3;

    return {
      vel,
      frictionHeadM,
      staticLiftM,
      pumpKwh,
      pumpOpex,
      pipeCapexOm,
      totalConveyance: pipeCapexOm + pumpOpex,
      capexCr: totalCapexInr / 1e7,
    };
  }

  // State
  const state = {
    presetId: "breakthrough_2040",
    salinity: 39.0,
    sec: 1.85,
    tariff: 1.50,
    cf: 0.62,
    capexUsd: 450,
    omUsd: 0.06,
    brineInr: -4.5,
    waccDesal: 0.065,
    lifeDesal: 28,
    corridorId: "kutch_barmer_spine",
    diamM: 5.0,
    flowM3s: 25,
    tunnelShare: 0.08,
    nodeId: "barmer_460km",
    urbanReuse: 0.68,
    urbanPopM: 20,
    indMld: 1600,
  };

  const SLIDERS = {
    sal: document.getElementById("sl-sal"),
    sec: document.getElementById("sl-sec"),
    tariff: document.getElementById("sl-tariff"),
    cf: document.getElementById("sl-cf"),
    capex: document.getElementById("sl-capex"),
    om: document.getElementById("sl-om"),
    brine: document.getElementById("sl-brine"),
    diam: document.getElementById("sl-diam"),
    flow: document.getElementById("sl-flow"),
    tun: document.getElementById("sl-tun"),
    reuse: document.getElementById("sl-reuse"),
    pop: document.getElementById("sl-pop"),
    indmld: document.getElementById("sl-indmld"),
  };

  function applyPreset(pid) {
    const sc = SCENARIOS[pid];
    state.presetId = pid;
    state.salinity = 39.0;
    state.sec = sc.sec_kwh_m3;
    state.tariff = sc.energy_tariff_inr_kwh;
    state.cf = sc.capacity_factor;
    state.capexUsd = sc.capex_usd_per_m3d;
    state.omUsd = sc.om_chem_usd_m3;
    state.brineInr = sc.brine_net_inr_m3;
    state.waccDesal = sc.wacc;
    state.lifeDesal = sc.life_yr;

    SLIDERS.sal.value = state.salinity;
    SLIDERS.sec.value = state.sec;
    SLIDERS.tariff.value = state.tariff;
    SLIDERS.cf.value = state.cf;
    SLIDERS.capex.value = state.capexUsd;
    SLIDERS.om.value = state.omUsd;
    SLIDERS.brine.value = state.brineInr;

    syncPresetPills();
    renderAll();
  }

  function applyCorridorDefaults(cid) {
    const co = CORRIDORS[cid];
    state.corridorId = cid;
    state.diamM = co.design_diam_m;
    state.flowM3s = co.design_flow_m3_s;
    state.tunnelShare = co.tunnel_share;
    SLIDERS.diam.value = state.diamM;
    SLIDERS.flow.value = state.flowM3s;
    SLIDERS.tun.value = state.tunnelShare;
  }

  function computeLiveDesal() {
    const thermo = computeThermoMinSec(state.salinity, 0.50, 28.0);
    const c = crf(state.waccDesal, state.lifeDesal);
    const capexInr = (state.capexUsd * FX_INR * c) / (365.0 * state.cf);
    const energyInr = state.sec * state.tariff;
    const omInr = state.omUsd * FX_INR;
    const grossInr = capexInr + energyInr + omInr;
    const netInr = grossInr + state.brineInr;
    return {
      thermo,
      capexInr,
      energyInr,
      omInr,
      brineInr: state.brineInr,
      grossInr,
      netInr,
      netUsd: netInr / FX_INR,
      pctCut: (100 * (BASELINE_LCOW - netInr)) / BASELINE_LCOW,
      ratioThermo: state.sec / thermo.secThermo,
    };
  }

  function liveCorridorMetrics(cid, liveDesal) {
    const co = CORRIDORS[cid];
    const conv = computeConveyance(co.total_km, co.static_lift_m, state.diamM, state.flowM3s, state.tariff, state.tunnelShare);
    return {
      ...conv,
      deliveredInr: liveDesal.netInr + conv.totalConveyance,
      totalSysKwh: state.sec + conv.pumpKwh,
    };
  }

  // Preset strip
  const presetStrip = document.getElementById("preset-strip");
  SCEN_IDS.forEach((pid) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "pill";
    b.dataset.pid = pid;
    b.textContent = `${SCENARIOS[pid].year}`;
    b.title = SCENARIOS[pid].label;
    b.addEventListener("click", () => applyPreset(pid));
    presetStrip.appendChild(b);
  });
  const customChip = document.createElement("span");
  customChip.className = "pill custom-badge";
  customChip.id = "custom-chip";
  customChip.textContent = "Custom";
  customChip.style.display = "none";
  presetStrip.appendChild(customChip);

  function syncPresetPills() {
    presetStrip.querySelectorAll("button.pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.pid === state.presetId);
    });
    customChip.style.display = state.presetId === "custom" ? "inline-block" : "none";
  }

  // Render Breakthrough cards once
  document.getElementById("breakthrough-grid").innerHTML = study.desalination.breakthrough_roadmap
    .map(
      (b) => `<div class="proj-card">
        <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">
          <h3>${b.title}</h3>
          <span class="badge info">${b.trl}</span>
        </div>
        <p><strong>Bottleneck:</strong> ${b.bottleneck}</p>
        <p><strong>Ceiling:</strong> ${b.physics_ceiling}</p>
        <div class="chip-list"><span class="chip" style="color:var(--sage);font-weight:600">${b.cost_lever_inr_m3}</span></div>
      </div>`
    )
    .join("");

  // Render IMD climate chart & table once
  function renderClimateSection() {
    const rows = study.district_climate;
    document.querySelector("#climate-table tbody").innerHTML = rows
      .map(
        (d) => `<tr>
          <td><strong>${d.district}</strong> <span style="color:var(--muted);font-size:11.5px">(${d.state})</span></td>
          <td class="mono">${d.pop_2026_est_m}M</td>
          <td class="mono">${d.annual_rain_mm}</td>
          <td class="mono">${d.pet_mm}</td>
          <td class="mono" style="color:var(--terra);font-weight:600">${d.p_minus_pet_mm}</td>
          <td class="mono">${d.rx1day_mm}</td>
          <td class="mono">${d.whiplash_index}</td>
        </tr>`
      )
      .join("");

    const svg = d3.select("#svg-climate");
    svg.selectAll("*").remove();
    const m = { t: 20, r: 18, b: 28, l: 108 };
    const pw = 540 - m.l - m.r;
    const ph = 370 - m.t - m.b;
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const sorted = [...rows].sort((a, b) => a.p_minus_pet_mm - b.p_minus_pet_mm);
    const y = d3.scaleBand().domain(sorted.map((d) => d.district)).range([0, ph]).padding(0.24);
    const x = d3.scaleLinear().domain([0, 2000]).range([0, pw]);

    sorted.forEach((d) => {
      // PET background bar
      g.append("rect")
        .attr("x", 0)
        .attr("y", y(d.district))
        .attr("width", x(d.pet_mm))
        .attr("height", y.bandwidth())
        .attr("fill", "#F2DDD6")
        .attr("stroke", "#C0553A")
        .attr("stroke-width", 0.6);
      // Actual rainfall foreground bar
      g.append("rect")
        .attr("x", 0)
        .attr("y", y(d.district))
        .attr("width", x(d.annual_rain_mm))
        .attr("height", y.bandwidth())
        .attr("fill", "#1A6B6D");
      g.append("text")
        .attr("x", x(d.pet_mm) + 4)
        .attr("y", y(d.district) + y.bandwidth() * 0.72)
        .attr("font-size", 9.5)
        .attr("fill", "#7C2B17")
        .text(`${Math.round(d.p_minus_pet_mm)}`);
    });
    g.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(x).ticks(5).tickFormat((v) => `${v} mm`));
    g.append("g").call(d3.axisLeft(y));
    g.append("rect").attr("x", pw - 165).attr("y", -14).attr("width", 10).attr("height", 10).attr("fill", "#1A6B6D");
    g.append("text").attr("x", pw - 151).attr("y", -5).attr("font-size", 10).attr("fill", "#4C5760").text("Rain");
    g.append("rect").attr("x", pw - 105).attr("y", -14).attr("width", 10).attr("height", 10).attr("fill", "#F2DDD6").attr("stroke", "#C0553A");
    g.append("text").attr("x", pw - 91).attr("y", -5).attr("font-size", 10).attr("fill", "#4C5760").text("PET Deficit");
  }

  // Zoomed Western India Copernicus DEM canvas (21.4..27.4 N, 68.2..74.6 E)
  const MAP_BOUNDS = { latMin: 21.4, latMax: 27.4, lonMin: 68.2, lonMax: 74.6 };
  const canvas = document.getElementById("kr-map-canvas");
  const ctx = canvas.getContext("2d");
  const CW = canvas.width;
  const CH = canvas.height;
  const xOfLon = (lon) => ((lon - MAP_BOUNDS.lonMin) / (MAP_BOUNDS.lonMax - MAP_BOUNDS.lonMin)) * CW;
  const yOfLat = (lat) => ((MAP_BOUNDS.latMax - lat) / (MAP_BOUNDS.latMax - MAP_BOUNDS.latMin)) * CH;

  function hypsoRGB(e) {
    if (e === null) return [198, 222, 224]; // Sea / outside India
    if (e <= 10) return [184, 212, 200];
    if (e <= 80) return [201, 221, 182];
    if (e <= 200) return [226, 221, 174];
    if (e <= 400) return [222, 200, 148];
    if (e <= 800) return [202, 162, 114];
    return [176, 124, 94];
  }

  const img = ctx.createImageData(CW, CH);
  for (let py = 0; py < CH; py++) {
    const lat = MAP_BOUNDS.latMax - (py / CH) * (MAP_BOUNDS.latMax - MAP_BOUNDS.latMin);
    for (let px = 0; px < CW; px++) {
      const lon = MAP_BOUNDS.lonMin + (px / CW) * (MAP_BOUNDS.lonMax - MAP_BOUNDS.lonMin);
      const e = gridElev(lat, lon);
      const [r, g, b] = hypsoRGB(e);
      const idx = (py * CW + px) * 4;
      img.data[idx] = r;
      img.data[idx + 1] = g;
      img.data[idx + 2] = b;
      img.data[idx + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);

  // SVG overlay on zoomed map
  const mapSvg = d3.select("#kr-map-svg");
  function ringToPath(flat) {
    let d = "";
    for (let i = 0; i < flat.length; i += 2) {
      const x = xOfLon(flat[i] / 1000).toFixed(1);
      const y = yOfLat(flat[i + 1] / 1000).toFixed(1);
      d += (i === 0 ? "M" : "L") + x + "," + y;
    }
    return d + "Z";
  }

  if (indiaGeo && Array.isArray(indiaGeo.states)) {
    const sg = mapSvg.append("g").style("pointer-events", "none");
    indiaGeo.states.forEach((st) => {
      (st.r || []).forEach((ring) => {
        sg.append("path")
          .attr("d", ringToPath(ring))
          .attr("fill", "none")
          .attr("stroke", "#2A343B")
          .attr("stroke-opacity", 0.45)
          .attr("stroke-width", 1.1);
      });
    });
  }

  const corrMapLayer = mapSvg.append("g");
  function renderMapOverlay() {
    corrMapLayer.selectAll("*").remove();
    const lineGen = d3.line().x((p) => xOfLon(p.lon)).y((p) => yOfLat(p.lat));
    // Draw inactive corridors first, active last
    const ordered = [...CORR_IDS.filter((id) => id !== state.corridorId), state.corridorId];
    ordered.forEach((cid) => {
      const co = CORRIDORS[cid];
      const active = cid === state.corridorId;
      corrMapLayer
        .append("path")
        .datum(co.points)
        .attr("d", lineGen)
        .attr("fill", "none")
        .attr("stroke", active ? "#C0553A" : "#1A6B6D")
        .attr("stroke-width", active ? 4.2 : 2.2)
        .attr("stroke-opacity", active ? 0.95 : 0.55)
        .style("cursor", "pointer")
        .on("click", () => {
          applyCorridorDefaults(cid);
          syncCorridorPills();
          renderAll();
        });
    });

    // Milestone dots for active corridor (find closest point by dist_km)
    const activeCo = CORRIDORS[state.corridorId];
    activeCo.milestones.forEach((ms) => {
      let best = activeCo.points[0];
      let bestDiff = Infinity;
      activeCo.points.forEach((p) => {
        const diff = Math.abs(p.dist_km - ms.dist_km);
        if (diff < bestDiff) {
          bestDiff = diff;
          best = p;
        }
      });
      const cx = xOfLon(best.lon);
      const cy = yOfLat(best.lat);
      corrMapLayer
        .append("circle")
        .attr("cx", cx)
        .attr("cy", cy)
        .attr("r", 5.2)
        .attr("fill", "#C0553A")
        .attr("stroke", "#fff")
        .attr("stroke-width", 1.5);
      corrMapLayer
        .append("text")
        .attr("x", Math.min(CW - 88, cx + 8))
        .attr("y", Math.max(14, cy + 4))
        .attr("font-size", 10.5)
        .attr("font-weight", 700)
        .attr("fill", "#1F272D")
        .attr("paint-order", "stroke")
        .attr("stroke", "#F2EFE8")
        .attr("stroke-width", 3)
        .text(ms.name.split(" (")[0]);
    });
  }

  mapSvg.on("mousemove", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const lon = MAP_BOUNDS.lonMin + ((ev.clientX - rect.left) / rect.width) * (MAP_BOUNDS.lonMax - MAP_BOUNDS.lonMin);
    const lat = MAP_BOUNDS.latMax - ((ev.clientY - rect.top) / rect.height) * (MAP_BOUNDS.latMax - MAP_BOUNDS.latMin);
    const e = gridElev(lat, lon);
    document.getElementById("map-hover").textContent =
      e === null ? `${lat.toFixed(2)}°N, ${lon.toFixed(2)}°E · Arabian Sea / Outside` : `${lat.toFixed(2)}°N, ${lon.toFixed(2)}°E · Elev: ${e} m (GLO-90)`;
  });

  // Render controls
  const corrPills = document.getElementById("corr-pills");
  corrPills.innerHTML = CORR_IDS.map((id) => `<button type="button" class="pill" data-cid="${id}">${CORRIDORS[id].name}</button>`).join("");
  function syncCorridorPills() {
    corrPills.querySelectorAll(".pill").forEach((b) => b.classList.toggle("active", b.dataset.cid === state.corridorId));
    document.getElementById("map-selected").textContent = `${CORRIDORS[state.corridorId].total_km} km · Max ${CORRIDORS[state.corridorId].max_elev_m} m`;
  }
  corrPills.querySelectorAll(".pill").forEach((b) =>
    b.addEventListener("click", () => {
      applyCorridorDefaults(b.dataset.cid);
      syncCorridorPills();
      renderAll();
    })
  );

  const NODE_DEFS = [
    { id: "kutch_100km", label: "Kutch / Khavda (~100 km)" },
    { id: "barmer_460km", label: "Sanchore -> Barmer (~463 km)" },
    { id: "jodhpur_495km", label: "Pali -> Jodhpur (~512 km)" },
    { id: "active_terminus", label: "Active Corridor Terminus" },
  ];
  const nodePills = document.getElementById("node-pills");
  nodePills.innerHTML = NODE_DEFS.map((n) => `<button type="button" class="pill" data-nid="${n.id}">${n.label}</button>`).join("");
  function syncNodePills() {
    nodePills.querySelectorAll(".pill").forEach((b) => b.classList.toggle("active", b.dataset.nid === state.nodeId));
  }
  nodePills.querySelectorAll(".pill").forEach((b) =>
    b.addEventListener("click", () => {
      state.nodeId = b.dataset.nid;
      syncNodePills();
      renderAll();
    })
  );

  function renderDesalCharts(live) {
    document.getElementById("val-sal").textContent = `${state.salinity.toFixed(1)} g/L`;
    document.getElementById("hint-thermo").textContent = `Van 't Hoff min: ${live.thermo.secThermo.toFixed(3)} kWh/m³ · Practical floor: ${live.thermo.secPractical.toFixed(2)} kWh/m³`;
    document.getElementById("val-sec").textContent = `${state.sec.toFixed(2)} kWh/m³`;
    const rowSec = document.getElementById("row-sec");
    if (state.sec < live.thermo.secPractical) {
      rowSec.classList.add("warn");
      document.getElementById("hint-sec").textContent = `Below practical SWRO floor (${live.thermo.secPractical.toFixed(2)} kWh/m³) — ${live.ratioThermo.toFixed(2)}x thermo min`;
    } else {
      rowSec.classList.remove("warn");
      document.getElementById("hint-sec").textContent = `${live.ratioThermo.toFixed(2)}x thermodynamic floor (${live.thermo.secThermo.toFixed(2)} kWh/m³)`;
    }
    document.getElementById("val-tariff").textContent = `₹${state.tariff.toFixed(2)}/kWh`;
    document.getElementById("val-cf").textContent = `${Math.round(state.cf * 100)}%`;
    document.getElementById("val-capex").textContent = `$${state.capexUsd}/(m³/d)`;
    document.getElementById("val-om").textContent = `$${state.omUsd.toFixed(3)}/m³`;
    document.getElementById("val-brine").textContent = `${state.brineInr >= 0 ? "+" : ""}₹${state.brineInr.toFixed(1)}/m³`;

    document.getElementById("thermo-callout").innerHTML =
      `<strong>Live Coastal Plant Output:</strong> Gross production ₹${live.grossInr.toFixed(2)}/m³ (CAPEX ₹${live.capexInr.toFixed(1)} + Energy ₹${live.energyInr.toFixed(1)} + O&amp;M ₹${live.omInr.toFixed(1)}) + Brine ${live.brineInr >= 0 ? "+" : ""}₹${live.brineInr.toFixed(1)} = <strong>₹${live.netInr.toFixed(2)}/m³ ($${live.netUsd.toFixed(3)}/m³)</strong> &mdash; <strong>${live.pctCut.toFixed(1)}% change</strong> vs. 2026 baseline (₹${BASELINE_LCOW.toFixed(1)}/m³).`;

    // Stacked Waterfall Chart comparing 4 presets + Live
    const svg = d3.select("#svg-lcow");
    svg.selectAll("*").remove();
    const m = { t: 24, r: 16, b: 36, l: 48 };
    const pw = 580 - m.l - m.r;
    const ph = 280 - m.t - m.b;
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);

    const bars = SCEN_IDS.map((id) => ({
      name: String(SCENARIOS[id].year),
      capex: SCENARIOS[id].capex_inr_m3,
      energy: SCENARIOS[id].energy_inr_m3,
      om: SCENARIOS[id].om_chem_inr_m3,
      brine: SCENARIOS[id].brine_net_inr_m3,
      total: SCENARIOS[id].total_coastal_inr_m3,
      gross: SCENARIOS[id].gross_coastal_inr_m3,
      isLive: false,
    }));
    bars.push({
      name: "Live",
      capex: live.capexInr,
      energy: live.energyInr,
      om: live.omInr,
      brine: live.brineInr,
      total: live.netInr,
      gross: live.grossInr,
      isLive: true,
    });

    const x = d3.scaleBand().domain(bars.map((b) => b.name)).range([0, pw]).padding(0.28);
    const y = d3.scaleLinear().domain([-10, Math.max(72, d3.max(bars, (b) => b.gross + Math.max(0, b.brine)) * 1.12)]).range([ph, 0]);
    g.append("line").attr("x1", 0).attr("x2", pw).attr("y1", y(0)).attr("y2", y(0)).attr("stroke", "#4C5760");

    const segs = [
      ["capex", "#445B7E", "CAPEX"],
      ["energy", "#B58129", "Energy"],
      ["om", "#1A6B6D", "O&M"],
    ];
    bars.forEach((b) => {
      let acc = 0;
      segs.forEach(([k, col]) => {
        const v = b[k];
        g.append("rect")
          .attr("x", x(b.name))
          .attr("width", x.bandwidth())
          .attr("y", y(acc + v))
          .attr("height", Math.max(0, y(acc) - y(acc + v)))
          .attr("fill", col)
          .attr("stroke", b.isLive ? "#1F272D" : "none")
          .attr("stroke-width", b.isLive ? 1 : 0);
        acc += v;
      });
      if (b.brine >= 0) {
        g.append("rect")
          .attr("x", x(b.name))
          .attr("width", x.bandwidth())
          .attr("y", y(acc + b.brine))
          .attr("height", y(acc) - y(acc + b.brine))
          .attr("fill", "#C0553A");
      } else {
        g.append("rect")
          .attr("x", x(b.name))
          .attr("width", x.bandwidth())
          .attr("y", y(0))
          .attr("height", y(b.brine) - y(0))
          .attr("fill", "#4B7957");
      }
      g.append("text")
        .attr("x", x(b.name) + x.bandwidth() / 2)
        .attr("y", y(b.gross + Math.max(0, b.brine)) - 6)
        .attr("text-anchor", "middle")
        .attr("font-size", 11)
        .attr("font-weight", 700)
        .attr("fill", b.isLive ? "#C0553A" : "#1F272D")
        .text(`₹${b.total.toFixed(1)}`);
    });
    g.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(x));
    g.append("g").call(d3.axisLeft(y).ticks(5).tickFormat((v) => `₹${v}`));

    [
      ["CAPEX", "#445B7E"],
      ["Energy", "#B58129"],
      ["O&M", "#1A6B6D"],
      ["Brine Credit", "#4B7957"],
      ["Outfall Cost", "#C0553A"],
    ].forEach(([lbl, col], i) => {
      const lx = 10 + i * 102;
      g.append("rect").attr("x", lx).attr("y", -18).attr("width", 9).attr("height", 9).attr("fill", col);
      g.append("text").attr("x", lx + 12).attr("y", -10).attr("font-size", 10).attr("fill", "#4C5760").text(lbl);
    });
  }

  function renderCorridorCharts(liveDesal, activeMetrics) {
    const co = CORRIDORS[state.corridorId];
    document.getElementById("val-diam").textContent = `${state.diamM.toFixed(2)} m`;
    document.getElementById("val-flow").textContent = `${state.flowM3s} m³/s (${Math.round(state.flowM3s * 86.4).toLocaleString()} MLD)`;
    document.getElementById("val-tun").textContent = `${Math.round(state.tunnelShare * 100)}%`;

    document.getElementById("corr-stats").innerHTML = [
      { k: "Corridor Length", v: `${co.total_km} km` },
      { k: "Max Elev / Lift", v: `${co.max_elev_m} m` },
      { k: "Flow Velocity", v: `${activeMetrics.vel.toFixed(2)} m/s` },
      { k: "Friction Head", v: `${activeMetrics.frictionHeadM.toFixed(1)} m` },
      { k: "Pump Energy", v: `${activeMetrics.pumpKwh.toFixed(3)} kWh/m³` },
      { k: "Live Delivered", v: `₹${activeMetrics.deliveredInr.toFixed(1)}/m³` },
      { k: "Conduit CAPEX", v: `₹${Math.round(activeMetrics.capexCr).toLocaleString()} Cr` },
    ]
      .map((s) => `<div class="stat-mini"><div class="k">${s.k}</div><div class="v">${s.v}</div></div>`)
      .join("");

    const osm = co.osm_proximity_15km;
    document.getElementById("corr-callout").innerHTML =
      `<strong>${co.subtitle} · OSM Spine (15 km buffer):</strong> <strong>${osm.rail_corridors}</strong> rail ways, <strong>${osm.nh_trunk_corridors}</strong> NH/trunk segments, <strong>${osm.power_substations}</strong> substations, <strong>${osm.waterways_major}</strong> waterways, and <strong>${osm.quarries}</strong> quarries (potential MAR recharge pits), with only ${osm.protected_forests} protected forest intersections. At ${state.diamM.toFixed(2)} m &amp; ${state.flowM3s} m³/s: coastal desal = ₹${liveDesal.netInr.toFixed(1)} + pipe CAPEX/O&amp;M = ₹${activeMetrics.pipeCapexOm.toFixed(1)} + pump power = ₹${activeMetrics.pumpOpex.toFixed(1)} &rarr; <strong>₹${activeMetrics.deliveredInr.toFixed(1)}/m³</strong>. An open canal instead would lose <strong>${co.open_canal_evap_mcm_yr} MCM/yr</strong> to Thar PET.`;

    // Elevation profile SVG
    const esvg = d3.select("#svg-elev");
    esvg.selectAll("*").remove();
    const m = { t: 16, r: 14, b: 28, l: 40 };
    const pw = 360 - m.l - m.r;
    const ph = 220 - m.t - m.b;
    const eg = esvg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const xE = d3.scaleLinear().domain([0, co.total_km]).range([0, pw]);
    const yE = d3.scaleLinear().domain([0, Math.max(80, co.max_elev_m * 1.18)]).range([ph, 0]);
    eg.append("path")
      .datum(co.points)
      .attr("fill", "#D6E7E6")
      .attr("d", d3.area().x((d) => xE(d.dist_km)).y0(ph).y1((d) => yE(d.elev_m)));
    eg.append("path")
      .datum(co.points)
      .attr("fill", "none")
      .attr("stroke", "#1A6B6D")
      .attr("stroke-width", 2)
      .attr("d", d3.line().x((d) => xE(d.dist_km)).y((d) => yE(d.elev_m)));
    co.milestones.forEach((ms) => {
      eg.append("circle").attr("cx", xE(ms.dist_km)).attr("cy", yE(ms.elev_m)).attr("r", 3.5).attr("fill", "#C0553A");
    });
    eg.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(xE).ticks(4).tickFormat((d) => `${d}km`));
    eg.append("g").call(d3.axisLeft(yE).ticks(4).tickFormat((d) => `${d}m`));

    // Delivered cost breakdown along distance checkpoints
    const dsvg = d3.select("#svg-dist");
    dsvg.selectAll("*").remove();
    const dg = dsvg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const ptsD = [{ dist_km: 0, desal: liveDesal.netInr, pipe: 0, pump: 0, total: liveDesal.netInr }];
    co.distance_checkpoints.forEach((cp) => {
      const subLift = Math.max(0, cp.max_elev_m - co.start_elev_m);
      const c = computeConveyance(cp.dist_km, subLift, state.diamM, state.flowM3s, state.tariff, state.tunnelShare);
      ptsD.push({
        dist_km: cp.dist_km,
        desal: liveDesal.netInr,
        pipe: c.pipeCapexOm,
        pump: c.pumpOpex,
        total: liveDesal.netInr + c.totalConveyance,
      });
    });
    const xD = d3.scaleLinear().domain([0, co.total_km]).range([0, pw]);
    const yD = d3.scaleLinear().domain([0, Math.max(60, d3.max(ptsD, (p) => p.total) * 1.15)]).range([ph, 0]);

    const layers = [
      { k: "desal", y0: () => 0, y1: (p) => p.desal, col: "#D6E7E6" },
      { k: "pipe", y0: (p) => p.desal, y1: (p) => p.desal + p.pipe, col: "#DCE2EC" },
      { k: "pump", y0: (p) => p.desal + p.pipe, y1: (p) => p.total, col: "#F2E7CF" },
    ];
    layers.forEach((ly) => {
      dg.append("path")
        .datum(ptsD)
        .attr("fill", ly.col)
        .attr("d", d3.area().x((p) => xD(p.dist_km)).y0((p) => yD(ly.y0(p))).y1((p) => yD(ly.y1(p))));
    });
    dg.append("path")
      .datum(ptsD)
      .attr("fill", "none")
      .attr("stroke", "#C0553A")
      .attr("stroke-width", 2.3)
      .attr("d", d3.line().x((p) => xD(p.dist_km)).y((p) => yD(p.total)));
    const endPt = ptsD[ptsD.length - 1];
    dg.append("text")
      .attr("x", pw - 4)
      .attr("y", yD(endPt.total) - 6)
      .attr("text-anchor", "end")
      .attr("font-size", 10.5)
      .attr("font-weight", 700)
      .attr("fill", "#C0553A")
      .text(`₹${endPt.total.toFixed(1)}/m³`);
    dg.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(xD).ticks(4).tickFormat((d) => `${d}km`));
    dg.append("g").call(d3.axisLeft(yD).ticks(4).tickFormat((d) => `₹${d}`));

    // 1/D^5 Diameter sweep chart
    const psvg = d3.select("#svg-diam");
    psvg.selectAll("*").remove();
    const pm = { t: 18, r: 24, b: 28, l: 48 };
    const ppw = 600 - pm.l - pm.r;
    const pph = 175 - pm.t - pm.b;
    const pg = psvg.append("g").attr("transform", `translate(${pm.l},${pm.t})`);
    const diams = [2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0].map((d) => {
      const c = computeConveyance(co.total_km, co.static_lift_m, d, state.flowM3s, state.tariff, state.tunnelShare);
      return { d, fric: c.frictionHeadM, pumpKwh: c.pumpKwh, totalDeliv: liveDesal.netInr + c.totalConveyance };
    });
    const xP = d3.scaleBand().domain(diams.map((r) => `${r.d.toFixed(1)}m`)).range([0, ppw]).padding(0.28);
    const yP = d3.scaleLinear().domain([0, Math.min(400, Math.max(40, d3.max(diams, (r) => r.fric) * 1.1))]).range([pph, 0]);
    diams.forEach((r) => {
      const lbl = `${r.d.toFixed(1)}m`;
      const isCur = Math.abs(r.d - state.diamM) < 0.13;
      const barH = Math.min(pph, pph - yP(Math.min(yP.domain()[1], r.fric)));
      pg.append("rect")
        .attr("x", xP(lbl))
        .attr("y", pph - barH)
        .attr("width", xP.bandwidth())
        .attr("height", barH)
        .attr("fill", isCur ? "#C0553A" : "#445B7E");
      pg.append("text")
        .attr("x", xP(lbl) + xP.bandwidth() / 2)
        .attr("y", pph - barH - 4)
        .attr("text-anchor", "middle")
        .attr("font-size", 9.5)
        .attr("font-weight", isCur ? 700 : 500)
        .attr("fill", isCur ? "#C0553A" : "#1F272D")
        .text(`${Math.round(r.fric)}m · ₹${Math.round(r.totalDeliv)}`);
    });
    pg.append("g").attr("transform", `translate(0,${pph})`).call(d3.axisBottom(xP));
    pg.append("g").call(d3.axisLeft(yP).ticks(4).tickFormat((v) => `${v}m`));
  }

  function getLiveNodeRate(liveDesal, activeMetrics) {
    if (state.nodeId === "active_terminus") return activeMetrics.deliveredInr;
    if (state.nodeId === "kutch_100km") {
      const c = computeConveyance(100.0, 25.0, state.diamM, state.flowM3s, state.tariff, state.tunnelShare);
      return liveDesal.netInr + c.totalConveyance;
    }
    if (state.nodeId === "barmer_460km") {
      const co = CORRIDORS.kutch_barmer_spine;
      const c = computeConveyance(co.total_km, co.static_lift_m, state.diamM, state.flowM3s, state.tariff, state.tunnelShare);
      return liveDesal.netInr + c.totalConveyance;
    }
    const co = CORRIDORS.sanchore_jodhpur_extension;
    const c = computeConveyance(co.total_km, co.static_lift_m, state.diamM, state.flowM3s, state.tariff, state.tunnelShare);
    return liveDesal.netInr + c.totalConveyance;
  }

  function renderIndustries(liveRate) {
    const inds = study.demand.industries;
    const nonStaple = inds.filter((i) => i.id !== "open_field_staples");
    const viableCount = nonStaple.filter((i) => (100 * i.net_m3_per_unit * liveRate) / i.product_value_inr_per_unit <= 2.5).length;

    const control = inds.find((i) => i.id === "open_field_staples");
    const ctrlPct = (100 * control.net_m3_per_unit * liveRate) / control.product_value_inr_per_unit;
    document.getElementById("ind-control-callout").innerHTML =
      `<strong>Why Agriculture Cannot Use Direct Desal (Physical Negative Control):</strong> At the active node rate of <strong>₹${liveRate.toFixed(1)}/m³</strong>, open-field wheat/cotton/sugarcane (~1,400 m³/t, ₹24,000/t value) has a water cost of <strong>${ctrlPct.toFixed(0)}% of crop value</strong> (₹${Math.round(1400 * liveRate).toLocaleString()}/t). Instead, moving cities &amp; industries onto Reverse Rivers frees Sanchore Narmada Canal water and generates tertiary urban return flows for farming, while high-tech CEA hydroponics stays viable at <strong>${((100 * inds[6].net_m3_per_unit * liveRate) / inds[6].product_value_inr_per_unit).toFixed(2)}%</strong>.`;

    const svg = d3.select("#svg-ind");
    svg.selectAll("*").remove();
    const m = { t: 16, r: 42, b: 28, l: 170 };
    const pw = 520 - m.l - m.r;
    const ph = 270 - m.t - m.b;
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const rows = nonStaple.map((i) => ({
      name: i.name.split(" (")[0].slice(0, 26),
      pct: (100 * i.net_m3_per_unit * liveRate) / i.product_value_inr_per_unit,
    }));
    const y = d3.scaleBand().domain(rows.map((r) => r.name)).range([0, ph]).padding(0.28);
    const xMax = Math.max(2.6, d3.max(rows, (r) => r.pct) * 1.15);
    const x = d3.scaleLinear().domain([0, xMax]).range([0, pw]);

    g.append("line")
      .attr("x1", x(2.0))
      .attr("x2", x(2.0))
      .attr("y1", 0)
      .attr("y2", ph)
      .attr("stroke", "#C0553A")
      .attr("stroke-dasharray", "4,3");
    g.append("text").attr("x", x(2.0) + 3).attr("y", 10).attr("font-size", 9.5).attr("fill", "#C0553A").text("2% limit");

    rows.forEach((r) => {
      g.append("rect")
        .attr("x", 0)
        .attr("y", y(r.name))
        .attr("width", x(r.pct))
        .attr("height", y.bandwidth())
        .attr("fill", r.pct <= 1.0 ? "#4B7957" : r.pct <= 2.5 ? "#B58129" : "#C0553A");
      g.append("text")
        .attr("x", x(r.pct) + 4)
        .attr("y", y(r.name) + y.bandwidth() * 0.7)
        .attr("font-size", 10)
        .attr("font-weight", 600)
        .attr("fill", "#1F272D")
        .text(`${r.pct.toFixed(2)}%`);
    });
    g.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(x).ticks(5).tickFormat((v) => `${v}%`));
    g.append("g").call(d3.axisLeft(y));

    document.querySelector("#ind-table tbody").innerHTML = inds
      .map((ind) => {
        const pct = (100 * ind.net_m3_per_unit * liveRate) / ind.product_value_inr_per_unit;
        const badge = pct <= 1.0 ? "badge" : pct <= 2.5 ? "badge warn" : "badge bad";
        const lbl = pct <= 1.0 ? "Trivial" : pct <= 2.5 ? "Viable" : "Unviable";
        return `<tr>
          <td><strong>${ind.name}</strong><br><span style="color:var(--muted);font-size:11.5px">${ind.unit}</span></td>
          <td class="mono">${ind.gross_m3_per_unit} &rarr; ${ind.net_m3_per_unit} m³ (${Math.round(ind.recycle_rate * 100)}%)</td>
          <td class="mono">₹${Number(ind.value_density_inr_per_net_m3).toLocaleString()}/m³</td>
          <td class="mono"><strong>${pct.toFixed(2)}%</strong> <span class="${badge}">${lbl}</span></td>
          <td class="mono">₹${ind.max_affordable_inr_m3_at_2pct}/m³</td>
          <td style="font-size:12px;color:var(--ink-2)"><strong>${ind.target_nodes}</strong><br>${ind.synergy}</td>
        </tr>`;
      })
      .join("");

    return viableCount;
  }

  function renderCities(liveDesal, activeMetrics, liveRate) {
    document.getElementById("val-reuse").textContent = `${Math.round(state.urbanReuse * 100)}%`;
    document.getElementById("val-pop").textContent = `${state.urbanPopM} M`;
    document.getElementById("val-indmld").textContent = `${state.indMld.toLocaleString()} MLD`;

    const grossLpcd = 135;
    const netLpcd = grossLpcd * (1 - state.urbanReuse);
    const urbanMld = state.urbanPopM * netLpcd;
    const totalMld = urbanMld + state.indMld;
    const totalM3s = totalMld / 86.4;
    const totalBcm = (totalMld * 365) / 1e6;
    const avgSysSec = state.sec + activeMetrics.pumpKwh * 0.75; // weighted network avg pump
    const annualTwh = (totalBcm * 1e9 * avgSysSec) / 1e9;
    const solarGw = annualTwh / 1.95; // Kutch solar yield ~1,950 kWh/kWp/yr

    document.getElementById("agg-stats").innerHTML = [
      { k: "Net Urban Makeup", v: `${netLpcd.toFixed(1)} LPCD` },
      { k: "Total Regional Makeup", v: `${Math.round(totalMld).toLocaleString()} MLD` },
      { k: "Flow / Annual Vol", v: `${totalM3s.toFixed(1)} m³/s · ${totalBcm.toFixed(2)} BCM` },
      { k: "5m Trunks (25 m³/s)", v: `${(totalM3s / 25).toFixed(2)} trunks` },
      { k: "Annual Energy", v: `${annualTwh.toFixed(2)} TWh/yr` },
      { k: "Solar Needed (% Khavda)", v: `${solarGw.toFixed(2)} GW (${((100 * solarGw) / 30).toFixed(1)}%)` },
    ]
      .map((s) => `<div class="stat-mini"><div class="k">${s.k}</div><div class="v">${s.v}</div></div>`)
      .join("");

    const kutchRate = liveDesal.netInr + computeConveyance(100, 25, state.diamM, state.flowM3s, state.tariff, state.tunnelShare).totalConveyance;
    const barmerRate = liveDesal.netInr + computeConveyance(CORRIDORS.kutch_barmer_spine.total_km, CORRIDORS.kutch_barmer_spine.static_lift_m, state.diamM, state.flowM3s, state.tariff, state.tunnelShare).totalConveyance;
    const nodeRates = [kutchRate, barmerRate, liveRate];

    document.getElementById("urban-cards").innerHTML = study.demand.urban_archetypes
      .map((u, idx) => {
        const archReuse = Math.min(0.88, Math.max(0.40, state.urbanReuse + (idx === 0 ? 0.04 : idx === 1 ? -0.02 : -0.10)));
        const uNetLpcd = u.gross_lpcd * (1 - archReuse);
        const hhNetM3Mo = (uNetLpcd * 4.5 * 30) / 1000;
        const rate = nodeRates[idx];
        const bill = Math.round(hhNetM3Mo * rate);
        const agriRet = Math.max(0, u.gross_lpcd * (0.85 - archReuse)).toFixed(1);
        return `<div class="proj-card">
          <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">
            <h3>${u.name}</h3>
            <span class="badge">${Math.round(archReuse * 100)}% reuse</span>
          </div>
          <p>${u.location_note}</p>
          <div class="chip-list">
            <span class="chip">Net: ${uNetLpcd.toFixed(1)} LPCD</span>
            <span class="chip">Delivered: ₹${rate.toFixed(1)}/m³</span>
            <span class="chip">HH Bill: ₹${bill}/mo</span>
            <span class="chip">Agri Return: ${agriRet} MLD/1M</span>
          </div>
        </div>`;
      })
      .join("");

    return { solarGw, totalMld };
  }

  function renderAll() {
    const liveDesal = computeLiveDesal();
    const activeMetrics = liveCorridorMetrics(state.corridorId, liveDesal);
    const liveRate = getLiveNodeRate(liveDesal, activeMetrics);

    renderDesalCharts(liveDesal);
    renderMapOverlay();
    renderCorridorCharts(liveDesal, activeMetrics);
    const viableInds = renderIndustries(liveRate);
    const urbanSummary = renderCities(liveDesal, activeMetrics, liveRate);

    const kutch100 = liveDesal.netInr + computeConveyance(100, 25, state.diamM, state.flowM3s, state.tariff, state.tunnelShare).totalConveyance;
    const barmerMetrics = liveCorridorMetrics("kutch_barmer_spine", liveDesal);

    document.getElementById("hero-kpis").innerHTML = [
      { label: "Live Coastal LCOW", val: `₹${liveDesal.netInr.toFixed(1)}/m³`, sub: `$${liveDesal.netUsd.toFixed(3)}/m³ (${liveDesal.pctCut >= 0 ? "-" : "+"}${Math.abs(liveDesal.pctCut).toFixed(1)}% vs 2026)` },
      { label: "Khavda 100 km Rate", val: `₹${kutch100.toFixed(1)}/m³`, sub: "Solar + Green H₂ anchor" },
      { label: "Barmer 463 km Rate", val: `₹${barmerMetrics.deliveredInr.toFixed(1)}/m³`, sub: `Pump ${barmerMetrics.pumpKwh.toFixed(2)} kWh/m³ · ${CORRIDORS.kutch_barmer_spine.max_elev_m} m max` },
      { label: "Thermo Ratio", val: `${liveDesal.ratioThermo.toFixed(2)}x`, sub: `Floor ${liveDesal.thermo.secThermo.toFixed(2)} kWh/m³ (${state.salinity} g/L)` },
      { label: "Viable Industries", val: `${viableInds} / 7`, sub: `At ₹${liveRate.toFixed(1)}/m³ (≤2.5% share)` },
      { label: "2045 Solar Share", val: `${urbanSummary.solarGw.toFixed(2)} GW`, sub: `${((100 * urbanSummary.solarGw) / 30).toFixed(1)}% of Khavda 30 GW (${Math.round(urbanSummary.totalMld).toLocaleString()} MLD)` },
    ]
      .map((k) => `<div class="kpi"><div class="label">${k.label}</div><div class="val">${k.val}</div><div class="sub">${k.sub}</div></div>`)
      .join("");
  }

  // Bind slider events
  ["sal", "sec", "tariff", "cf", "capex", "om", "brine"].forEach((k) => {
    SLIDERS[k].addEventListener("input", () => {
      state.presetId = "custom";
      state.salinity = parseFloat(SLIDERS.sal.value);
      state.sec = parseFloat(SLIDERS.sec.value);
      state.tariff = parseFloat(SLIDERS.tariff.value);
      state.cf = parseFloat(SLIDERS.cf.value);
      state.capexUsd = parseFloat(SLIDERS.capex.value);
      state.omUsd = parseFloat(SLIDERS.om.value);
      state.brineInr = parseFloat(SLIDERS.brine.value);
      syncPresetPills();
      renderAll();
    });
  });

  ["diam", "flow", "tun"].forEach((k) => {
    SLIDERS[k].addEventListener("input", () => {
      state.diamM = parseFloat(SLIDERS.diam.value);
      state.flowM3s = parseFloat(SLIDERS.flow.value);
      state.tunnelShare = parseFloat(SLIDERS.tun.value);
      renderAll();
    });
  });

  ["reuse", "pop", "indmld"].forEach((k) => {
    SLIDERS[k].addEventListener("input", () => {
      state.urbanReuse = parseFloat(SLIDERS.reuse.value);
      state.urbanPopM = parseFloat(SLIDERS.pop.value);
      state.indMld = parseFloat(SLIDERS.indmld.value);
      renderAll();
    });
  });

  document.getElementById("btn-reset-preset").addEventListener("click", () => {
    applyPreset(state.presetId === "custom" ? "breakthrough_2040" : state.presetId);
  });

  // Boot
  renderClimateSection();
  applyCorridorDefaults("kutch_barmer_spine");
  syncCorridorPills();
  syncNodePills();
  applyPreset("breakthrough_2040");
})();
