import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { DiscoveredHospitalItem, TravelEstimateResponse } from "../../lib/api";

interface Props {
  patientLat: number | null;
  patientLng: number | null;
  accuracyMeters?: number | null;
  locationSource?: string | null;
  radiusKm: number | null;
  hospitals: DiscoveredHospitalItem[];
  selectedHospitalId: number | null;
  travel: TravelEstimateResponse | null;
  pickingPin: boolean;
  onSelectHospital: (hospitalId: number) => void;
  onViewResources: (hospitalId: number) => void;
  onPickPin: (lat: number, lng: number) => void;
  onTogglePickPin: () => void;
}

const DEFAULT_CENTER: [number, number] = [18.5204, 73.8567];

function usableBeds(h: DiscoveredHospitalItem, types: string[]): number | null {
  const row = h.resource_summaries.find((r) => types.includes(r.resource_type));
  if (!row) return null;
  return row.usable_capacity;
}

function markerStyle(h: DiscoveredHospitalItem, isSelected: boolean): {
  bg: string;
  border: string;
  symbol: string;
  label: string;
  dashed: boolean;
} {
  const er = usableBeds(h, ["ER_BED"]);
  const hasUsable = (er != null && er > 0) || h.resource_summaries.some((r) => r.usable_capacity > 0 && ["FUNCTIONAL", "ACTIVE", "LIMITED"].includes(r.operational_status));
  if (isSelected) {
    return { bg: "#0f172a", border: "#14b8a6", symbol: "★", label: "Selected", dashed: false };
  }
  if (h.readiness_status === "FRESH" && hasUsable) {
    return { bg: "#0d9488", border: "#0f766e", symbol: "✓", label: "Usable", dashed: false };
  }
  if (h.readiness_status === "UNKNOWN" || h.readiness_status === "STALE") {
    return { bg: "#64748b", border: "#334155", symbol: "?", label: "Verify", dashed: true };
  }
  return { bg: "#b45309", border: "#78350f", symbol: "0", label: "Full / 0", dashed: false };
}

function escapeHtml(raw: string): string {
  return raw
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export default function EmergencyHospitalMap({
  patientLat,
  patientLng,
  accuracyMeters,
  locationSource,
  radiusKm,
  hospitals,
  selectedHospitalId,
  travel,
  pickingPin,
  onSelectHospital,
  onViewResources,
  onPickPin,
  onTogglePickPin,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerGroupRef = useRef<L.LayerGroup | null>(null);
  const [tileError, setTileError] = useState(false);

  const onPickPinRef = useRef(onPickPin);
  const pickingPinRef = useRef(pickingPin);
  const onSelectRef = useRef(onSelectHospital);
  const onViewRef = useRef(onViewResources);
  onPickPinRef.current = onPickPin;
  pickingPinRef.current = pickingPin;
  onSelectRef.current = onSelectHospital;
  onViewRef.current = onViewResources;

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      center: patientLat != null && patientLng != null ? [patientLat, patientLng] : DEFAULT_CENTER,
      zoom: patientLat != null && patientLng != null ? 13 : 11,
      zoomControl: true,
    });

    const tiles = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
      maxZoom: 19,
    });
    tiles.on("tileerror", () => setTileError(true));
    tiles.on("tileload", () => setTileError(false));
    tiles.addTo(map);

    const group = L.layerGroup().addTo(map);
    mapRef.current = map;
    layerGroupRef.current = group;

    map.on("click", (ev: L.LeafletMouseEvent) => {
      if (pickingPinRef.current) {
        onPickPinRef.current(Number(ev.latlng.lat.toFixed(6)), Number(ev.latlng.lng.toFixed(6)));
      }
    });

    const resizeTimer = window.setTimeout(() => map.invalidateSize(), 200);
    return () => {
      window.clearTimeout(resizeTimer);
      map.remove();
      mapRef.current = null;
      layerGroupRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.getContainer().style.cursor = pickingPin ? "crosshair" : "";
  }, [pickingPin]);

  function fitMapBounds() {
    const map = mapRef.current;
    if (!map) return;
    const pts: L.LatLngExpression[] = [];
    if (patientLat != null && patientLng != null) pts.push([patientLat, patientLng]);
    for (const h of hospitals) {
      if (h.lat != null && h.lng != null) pts.push([h.lat, h.lng]);
    }
    if (travel?.route_geometry?.length) {
      for (const pt of travel.route_geometry) pts.push(pt);
    }
    if (pts.length >= 2) {
      map.fitBounds(L.latLngBounds(pts), { padding: [36, 36], maxZoom: 15 });
    } else if (pts.length === 1) {
      map.setView(pts[0], 13);
    } else {
      map.setView(DEFAULT_CENTER, 11);
    }
  }

  useEffect(() => {
    const map = mapRef.current;
    const group = layerGroupRef.current;
    if (!map || !group) return;
    group.clearLayers();

    if (patientLat != null && patientLng != null) {
      if (radiusKm != null && radiusKm > 0) {
        L.circle([patientLat, patientLng], {
          radius: radiusKm * 1000,
          color: "#0f766e",
          weight: 1.5,
          dashArray: "6 6",
          fillColor: "#14b8a6",
          fillOpacity: 0.06,
        }).addTo(group);
      }

      if (accuracyMeters != null && accuracyMeters > 0 && accuracyMeters < 15000) {
        L.circle([patientLat, patientLng], {
          radius: accuracyMeters,
          color: "#2563eb",
          weight: 1,
          fillColor: "#3b82f6",
          fillOpacity: 0.14,
        }).addTo(group);
      }

      const originIcon = L.divIcon({
        className: "",
        iconSize: [34, 34],
        iconAnchor: [17, 17],
        html: `<div style="display:flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:9999px;background:#1d4ed8;color:#fff;border:3px solid #fff;box-shadow:0 2px 8px rgba(0,0,0,0.35);font-size:13px;font-weight:700;">●</div>`,
      });
      const originMarker = L.marker([patientLat, patientLng], { icon: originIcon, title: "Reported Emergency / Device Location" }).addTo(group);
      originMarker.bindPopup(
        `<div style="font-size:12px;min-width:180px;"><strong>Current Origin</strong><br/>${patientLat.toFixed(5)}, ${patientLng.toFixed(5)}<br/>Source: ${escapeHtml(locationSource || "UNSPECIFIED")}${accuracyMeters ? `<br/>Accuracy: ±${Math.round(accuracyMeters)}m` : ""}</div>`
      );
    }

    for (const h of hospitals) {
      if (h.lat == null || h.lng == null) continue;
      const isSelected = h.hospital_id === selectedHospitalId;
      const st = markerStyle(h, isSelected);
      const hospIcon = L.divIcon({
        className: "",
        iconSize: [96, 32],
        iconAnchor: [48, 16],
        html: `<div style="display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border-radius:9999px;background:${st.bg};color:#fff;border:2px ${st.dashed ? "dashed" : "solid"} ${st.border};box-shadow:0 2px 8px rgba(15,23,42,0.35);font-size:11px;font-weight:700;white-space:nowrap;"><span>${st.symbol}</span><span>${escapeHtml(st.label)}</span></div>`,
      });

      const marker = L.marker([h.lat, h.lng], { icon: hospIcon, title: h.hospital_name }).addTo(group);
      const er = usableBeds(h, ["ER_BED"]);
      const icu = usableBeds(h, ["ICU_BED"]);
      const gen = usableBeds(h, ["GENERAL_BED", "WARD_BED", "GENERAL_WARD_BED"]);
      const capText = h.verified_capabilities.length
        ? h.verified_capabilities.map((c) => escapeHtml(c.name)).slice(0, 4).join(", ")
        : "Not listed";
      const routeLine = isSelected && travel?.distance_type === "ROUTE_DISTANCE"
        ? `<div><strong>Road route:</strong> ${travel.route_distance_km} km${travel.eta_minutes != null ? ` (~${travel.eta_minutes} min)` : ""}</div>`
        : "";
      const freshLabel = h.last_verified_at
        ? `${escapeHtml(h.readiness_status)} (${new Date(h.last_verified_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })})`
        : escapeHtml(h.readiness_status);

      const container = document.createElement("div");
      container.style.fontSize = "12px";
      container.style.minWidth = "220px";
      container.innerHTML = `
        <div style="font-weight:700;font-size:13px;color:#0f172a;margin-bottom:2px;">${escapeHtml(h.hospital_name)}</div>
        <div style="color:#0f766e;font-weight:600;margin-bottom:4px;">Verified Participating Hospital</div>
        <div><strong>Geographic distance:</strong> ${h.distance_km != null ? `${h.distance_km} km` : "Unavailable"}</div>
        ${routeLine}
        <div><strong>Capabilities:</strong> ${capText}</div>
        <div><strong>Usable beds:</strong> ER ${er ?? "?"} · ICU ${icu ?? "?"} · Gen ${gen ?? "?"}</div>
        <div style="margin-bottom:8px;"><strong>Readiness:</strong> ${freshLabel}</div>
      `;
      const btnRow = document.createElement("div");
      btnRow.style.display = "flex";
      btnRow.style.gap = "6px";
      const selBtn = document.createElement("button");
      selBtn.type = "button";
      selBtn.textContent = isSelected ? "Selected" : "Select Hospital";
      selBtn.style.cssText = "background:#0d9488;color:#fff;border:none;border-radius:6px;padding:4px 8px;font-weight:600;cursor:pointer;font-size:11px;";
      selBtn.onclick = () => onSelectRef.current(h.hospital_id);
      const resBtn = document.createElement("button");
      resBtn.type = "button";
      resBtn.textContent = "View Resources";
      resBtn.style.cssText = "background:#f1f5f9;color:#0f172a;border:1px solid #cbd5e1;border-radius:6px;padding:4px 8px;font-weight:600;cursor:pointer;font-size:11px;";
      resBtn.onclick = () => onViewRef.current(h.hospital_id);
      btnRow.appendChild(selBtn);
      btnRow.appendChild(resBtn);
      container.appendChild(btnRow);
      marker.bindPopup(container);
    }

    // Draw road route polyline (or honest dashed straight-line preview when road geometry unavailable)
    const selected = hospitals.find((h) => h.hospital_id === selectedHospitalId);
    if (travel?.distance_type === "ROUTE_DISTANCE" && travel.route_geometry && travel.route_geometry.length >= 2) {
      L.polyline(travel.route_geometry, {
        color: "#0d9488",
        weight: 5,
        opacity: 0.9,
      }).addTo(group);
    } else if (patientLat != null && patientLng != null && selected?.lat != null && selected?.lng != null) {
      L.polyline(
        [[patientLat, patientLng], [selected.lat, selected.lng]],
        {
          color: "#64748b",
          weight: 2.5,
          dashArray: "6 8",
          opacity: 0.75,
        }
      ).addTo(group);
    }

    fitMapBounds();
  }, [patientLat, patientLng, accuracyMeters, locationSource, radiusKm, hospitals, selectedHospitalId, travel]);

  return (
    <section aria-label="Interactive nearby hospital map" className="card overflow-hidden border border-navy-900/15">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-navy-900/10 bg-white px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-display text-sm font-bold text-navy-900">Nearby Participating Hospital Map</h2>
          <span className="pill bg-navy-900/5 text-[11px] font-semibold text-navy-900">
            {radiusKm != null ? `${radiusKm} km radius` : "All verified cities"}
          </span>
          <span className="text-[11px] text-navy-900/60 hidden sm:inline">
            ★ Selected · ✓ Usable capacity · 0 None reported · ? Verify freshness
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onTogglePickPin}
            className={`rounded-md border px-2.5 py-1 text-xs font-semibold ${
              pickingPin
                ? "border-teal-600 bg-teal-600 text-white"
                : "border-navy-900/15 bg-white text-navy-900 hover:bg-navy-900/5"
            }`}
          >
            {pickingPin ? "Click map to drop pin (Cancel)" : "Pick Pin on Map"}
          </button>
          <button
            type="button"
            onClick={fitMapBounds}
            className="btn-secondary !py-1 !px-2.5 text-xs"
          >
            Recenter Map
          </button>
        </div>
      </div>

      {pickingPin && (
        <div className="bg-teal-50 border-b border-teal-200 px-4 py-2 text-xs font-medium text-teal-950">
          Click anywhere on the map to set manual incident/device coordinates (`MANUAL_PIN`). Coordinates remain local to this emergency case unless explicitly shared.
        </div>
      )}

      {tileError && (
        <div className="bg-amber-50 border-b border-amber-200 px-4 py-2 text-xs text-amber-900">
          OpenStreetMap tiles could not load cleanly (offline or blocked network). Hospital selection and resource readiness below remain fully functional.
        </div>
      )}

      <div
        ref={containerRef}
        data-testid="emergency-hospital-map"
        className="relative z-0 h-[350px] sm:h-[420px] w-full bg-slate-100"
      />
    </section>
  );
}
