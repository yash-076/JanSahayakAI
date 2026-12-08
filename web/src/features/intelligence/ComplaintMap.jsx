import { useEffect, useMemo } from "react";
import {
  MapContainer,
  TileLayer,
  Marker,
  Popup,
  Circle,
  useMap,
} from "react-leaflet";
import L from "leaflet";
import { Link } from "react-router-dom";
import { useLang } from "../../context/LangContext";
import { Badge, humanize } from "../../components/UI";

const COLORS = {
  WATER: "#147db3",
  ELEC: "#d58b12",
  PWD: "#9a4ec0",
  MC: "#188365",
  WCD: "#d14d88",
  REVIEW: "#64748b",
};
const EXTRA = ["#bd5147", "#386bb5", "#787923", "#955e38"];
export function departmentColor(code) {
  return (
    COLORS[code] ||
    EXTRA[[...code].reduce((a, c) => a + c.charCodeAt(0), 0) % EXTRA.length]
  );
}
function markerIcon(point) {
  const colors = point.departments.map((d) => departmentColor(d.code));
  const cross = point.resolved;
  const circumference = 2 * Math.PI * 9;
  const shapes = cross
    ? [
        [5, 5, 14, 14],
        [23, 5, 14, 14],
        [5, 23, 14, 14],
        [23, 23, 14, 14],
      ]
        .map(
          (p, i) =>
            `<line x1="${p[0]}" y1="${p[1]}" x2="${p[2]}" y2="${p[3]}" stroke="${colors[i % colors.length]}" stroke-width="4" stroke-linecap="round"/>`,
        )
        .join("")
    : colors
        .map(
          (c, i) =>
            `<circle cx="14" cy="14" r="9" fill="none" stroke="${c}" stroke-width="4" stroke-dasharray="${circumference / colors.length} ${circumference}" stroke-dashoffset="${(-i * circumference) / colors.length}" transform="rotate(-90 14 14)"/>`,
        )
        .join("");
  return L.divIcon({
    className: "complaint-map-marker",
    html: `<svg viewBox="0 0 28 28" width="28" height="28" aria-hidden="true"><circle cx="14" cy="14" r="13" fill="white" fill-opacity=".94"/>${shapes}</svg>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });
}
function Fit({ points, selected }) {
  const map = useMap();
  const boundsKey = points.map((p) => `${p.lat},${p.lng}`).join(";");
  useEffect(() => {
    const fit = () => {
      if (points.length)
        map.fitBounds(
          points.map((p) => [p.lat, p.lng]),
          { padding: [35, 35], maxZoom: 15, animate: false },
        );
    };
    fit();
    let timer;
    const resize = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        map.invalidateSize({ pan: false, animate: false });
        fit();
      }, 150);
    };
    window.addEventListener("resize", resize);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("resize", resize);
    };
  }, [map, boundsKey]);
  useEffect(() => {
    if (selected)
      map.setView([selected.lat, selected.lng], 16, { animate: false });
  }, [map, selected]);
  return null;
}
export default function ComplaintMap({ points, selected, hotspots = [] }) {
  const { t } = useLang();
  const bounds = useMemo(
    () => [...points, ...hotspots.map((h) => h.facts)],
    [points, hotspots],
  );
  return (
    <MapContainer
      className="admin-complaint-map"
      center={[26.8, 80.9]}
      zoom={6}
      scrollWheelZoom={false}
      aria-label={t("Complaint location map", "शिकायत स्थान मानचित्र")}
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <Fit points={bounds} selected={selected} />
      {hotspots.map((h) => (
        <Circle
          key={h.id}
          center={[h.facts.lat, h.facts.lng]}
          radius={h.facts.radius_m}
          pathOptions={{
            color: departmentColor(h.department_code),
            fillOpacity: 0.08,
            dashArray: "6 5",
          }}
        >
          <Popup>
            {h.department_code} · {h.facts.report_count} reports ·{" "}
            {h.facts.radius_m}m
          </Popup>
        </Circle>
      ))}
      {points.map((p) => (
        <Marker
          key={p.grievance_id}
          position={[p.lat, p.lng]}
          icon={markerIcon(p)}
          title={`${p.public_id} · ${p.resolved ? "Resolved ×" : "Unresolved ○"} · ${p.departments.map((d) => d.code).join(", ")}`}
        >
          <Popup>
            <strong>
              {p.public_id} ·{" "}
              {p.resolved
                ? t("Resolved ×", "हल हुई ×")
                : t("Unresolved ○", "लंबित ○")}
            </strong>
            <p>
              {p.location_text || p.district || t("Reported pin", "दर्ज पिन")}
            </p>
            {p.departments.map((d) => (
              <p key={d.code}>
                <span
                  className="dept-dot"
                  style={{ background: departmentColor(d.code) }}
                />{" "}
                {d.code} ·{" "}
                {d.resolved ? t("Closed", "बंद") : t("Open work", "कार्य बाकी")}
                <br />
                {d.categories.map(humanize).join(", ")}
              </p>
            ))}
            {p.location_resolution?.precision &&
              !["pin", "landmark"].includes(
                p.location_resolution.precision,
              ) && (
                <Badge tone="amber">
                  {t("Approximate location", "अनुमानित स्थान")}
                </Badge>
              )}
            <p>
              <Link to={`/citizen/track?id=${encodeURIComponent(p.public_id)}`}>
                {t("Open complaint timeline", "शिकायत विवरण खोलें")}
              </Link>
            </p>
          </Popup>
        </Marker>
      ))}
    </MapContainer>
  );
}
