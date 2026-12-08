import { MapContainer, TileLayer, CircleMarker, Popup } from "react-leaflet";
import { useLang } from "../context/LangContext";
import { Icon } from "./UI";
export default function IssueLocationMap({
  lat,
  lng,
  resolution = {},
  label = "",
  district = "",
  compact = false,
}) {
  const { t } = useLang();
  const hasCoordinates =
    lat != null &&
    lng != null &&
    Number.isFinite(Number(lat)) &&
    Number.isFinite(Number(lng));
  if (!hasCoordinates && !compact) return null;
  const approximate = resolution?.source === "confirmed_geocoder";
  const address =
    label || resolution?.label || t("Address not provided", "पता नहीं दिया गया");
  const coordinates = hasCoordinates
    ? `${Number(lat).toFixed(5)}, ${Number(lng).toFixed(5)}`
    : null;
  const mapUrl = hasCoordinates
    ? `https://www.openstreetmap.org/?mlat=${Number(lat)}&mlon=${Number(lng)}#map=17/${Number(lat)}/${Number(lng)}`
    : null;
  if (compact)
    return (
      <section
        className="officer-location-card"
        aria-label={t("Complaint location", "शिकायत का स्थान")}
      >
        <div className="officer-location-info">
          <div className="officer-location-heading">
            <Icon name="pin" size={17} />
            <strong>{t("Issue location", "समस्या का स्थान")}</strong>
          </div>
          <p className="officer-location-address">{address}</p>
          {district && (
            <span className="officer-location-district">{district}</span>
          )}
          {coordinates ? (
            <>
              <span className="officer-location-coordinates">
                {coordinates}
              </span>
              <small>
                {approximate
                  ? t(
                      "Approximate match · confirmed by citizen",
                      "अनुमानित स्थान · नागरिक की पुष्टि",
                    )
                  : t("Citizen-tagged pin", "नागरिक द्वारा चुना गया पिन")}
              </small>
              <a
                className="text-btn"
                href={mapUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                {t("Open full map", "पूरा नक्शा खोलें")}
              </a>
            </>
          ) : (
            <small className="officer-location-missing">
              {t(
                "No pin recorded for this older complaint.",
                "इस पुरानी शिकायत का पिन दर्ज नहीं है।",
              )}
            </small>
          )}
        </div>
        {hasCoordinates && (
          <div className="officer-location-preview">
            <MapContainer
              key={`${lat}-${lng}`}
              center={[lat, lng]}
              zoom={approximate ? 14 : 16}
              zoomControl={false}
              scrollWheelZoom={false}
              dragging={false}
              touchZoom={false}
              doubleClickZoom={false}
              keyboard={false}
              style={{ height: "100%", width: "100%" }}
            >
              <TileLayer
                attribution="© OpenStreetMap"
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              />
              <CircleMarker
                center={[lat, lng]}
                radius={7}
                pathOptions={{ color: "#18715b", fillOpacity: 0.8 }}
              />
            </MapContainer>
          </div>
        )}
      </section>
    );
  return (
    <div className="issue-location-map">
      <div className="field-label">{t("Issue location", "समस्या का स्थान")}</div>
      <div className="map-box">
        <MapContainer
          key={`${lat}-${lng}`}
          center={[lat, lng]}
          zoom={approximate ? 14 : 16}
          style={{ height: "100%", width: "100%" }}
        >
          <TileLayer
            attribution="© OpenStreetMap contributors"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <CircleMarker
            center={[lat, lng]}
            radius={9}
            pathOptions={{ color: "#18715b", fillOpacity: 0.7 }}
          >
            <Popup>
              {label ||
                resolution?.label ||
                t(
                  "Citizen-confirmed location",
                  "नागरिक द्वारा पुष्टि किया गया स्थान",
                )}
            </Popup>
          </CircleMarker>
        </MapContainer>
      </div>
      <p className="caption">
        {approximate
          ? t(
              "Approximate map-data match, confirmed by the citizen.",
              "नागरिक द्वारा पुष्टि किया गया नक्शे का अनुमानित स्थान।",
            )
          : t(
              "Pin provided by the citizen.",
              "नागरिक द्वारा दिया गया पिन।",
            )}{" "}
        {Number(lat).toFixed(5)}, {Number(lng).toFixed(5)}
      </p>
    </div>
  );
}
