import { useEffect, useState } from "react";
import L from "leaflet";
import {
  MapContainer,
  Marker,
  TileLayer,
  useMap,
  useMapEvents,
} from "react-leaflet";
import { useLang } from "../context/LangContext";

const PIN_ICON = L.divIcon({
  className: "custom-pin",
  html: '<div style="width:18px;height:18px;border-radius:50%;background:#e66c1a;border:3px solid #0f2942;box-shadow:0 2px 6px rgba(0,0,0,0.4);"></div>',
  iconSize: [18, 18],
  iconAnchor: [9, 9],
});

function ClickHandler({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
}

function FollowPin({ lat, lng }) {
  const map = useMap();
  useEffect(() => {
    if (lat != null && lng != null)
      map.setView([lat, lng], Math.max(map.getZoom(), 14));
  }, [lat, lng, map]);
  return null;
}

export default function MapPinPicker({
  lat,
  lng,
  onChange,
  locationText,
  onLocationTextChange,
}) {
  const { t } = useLang();
  const [geoMsg, setGeoMsg] = useState("");
  const center = [lat ?? 26.4499, lng ?? 80.3319];

  const askLocation = () => {
    setGeoMsg("");
    if (!navigator.geolocation) {
      setGeoMsg(
        t(
          "Location is not supported by this browser. You can tap the map or type an address.",
          "यह ब्राउज़र लोकेशन सपोर्ट नहीं करता। आप नक्शे पर पिन लगाएं या पता लिखें।",
        ),
      );
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        onChange(
          Number(pos.coords.latitude.toFixed(6)),
          Number(pos.coords.longitude.toFixed(6)),
        );
      },
      () => {
        setGeoMsg(
          t(
            "Location permission was declined. You can tap the map or type an address.",
            "लोकेशन की अनुमति नहीं मिली। आप नक्शे पर पिन लगाएं या पता लिखें।",
          ),
        );
      },
      { timeout: 8000 },
    );
  };

  return (
    <div style={{ marginTop: "0.75rem" }}>
      <div
        style={{
          display: "flex",
          gap: "0.5rem",
          flexWrap: "wrap",
          alignItems: "center",
          marginBottom: "0.5rem",
        }}
      >
        <button type="button" className="btn btn-outline" onClick={askLocation}>
          📍 {t("Use my current location", "मेरी वर्तमान लोकेशन लें")}
        </button>
        {lat != null && lng != null && (
          <span className="badge badge-ok">
            {t("Pin set", "पिन सेट")}: {lat.toFixed(4)}, {lng.toFixed(4)}
          </span>
        )}
      </div>

      {geoMsg && <div className="alert alert-warn">{geoMsg}</div>}

      <input
        type="text"
        className="text-input"
        placeholder={t(
          "Landmark / area / address (optional)",
          "आस-पास की पहचान / इलाका / पता (वैकल्पिक)",
        )}
        value={locationText}
        onChange={(e) => onLocationTextChange(e.target.value)}
      />

      <div className="map-box">
        <MapContainer
          center={center}
          zoom={13}
          style={{ height: "100%", width: "100%" }}
        >
          <TileLayer
            attribution="&copy; OpenStreetMap"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <FollowPin lat={lat} lng={lng} />
          <ClickHandler
            onPick={(la, ln) =>
              onChange(Number(la.toFixed(6)), Number(ln.toFixed(6)))
            }
          />
          {lat != null && lng != null && (
            <Marker position={[lat, lng]} icon={PIN_ICON} />
          )}
        </MapContainer>
      </div>
    </div>
  );
}
