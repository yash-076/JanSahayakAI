import { MapContainer, TileLayer, CircleMarker, Popup } from "react-leaflet";
import { useLang } from "../../context/LangContext";
import { Badge, Icon } from "../../components/UI";

export default function LocationSuggestions({
  result,
  onChoose,
  onChoosePin,
  busy,
}) {
  const { t } = useLang();
  if (!result?.candidates?.length && !result?.written_location) return null;
  if (!result.candidates?.length) return (
    <section className="location-suggestions" aria-label={t("Confirm written issue address", "समस्या का लिखित पता पुष्ट करें")}>
      <h3>{t("Confirm the address you provided", "आपके दिए पते की पुष्टि करें")}</h3>
      <p>{result.written_location.label}</p>
      <p>{t(
        "We can use this written address without a map pin. Its exact map position will remain unverified.",
        "हम बिना पिन के इस लिखित पते का उपयोग कर सकते हैं। नक्शे पर सटीक स्थान असत्यापित रहेगा।",
      )}</p>
      <button className="btn btn-primary" disabled={busy} onClick={() => onChoose(result.written_location)}>
        {t("Use this written address", "इस लिखित पते का उपयोग करें")}
      </button>
      <button className="text-btn" disabled={busy} onClick={onChoosePin}>
        {t("Choose a map pin instead", "इसके बजाय नक्शे पर पिन चुनें")}
      </button>
    </section>
  );
  const first = result.candidates[0];
  return (
    <section
      className="location-suggestions"
      aria-label={t("Suggested issue locations", "समस्या के संभावित स्थान")}
    >
      <div className="panel-heading">
        <div>
          <h3>
            {t(
              "We found a possible issue location",
              "समस्या का संभावित स्थान मिला",
            )}
          </h3>
          <p>
            {t(
              "Based on the place mentioned in your message. Please confirm or refine it.",
              "आपके संदेश में दिए स्थान के आधार पर। कृपया पुष्टि करें या पिन सुधारें।",
            )}
          </p>
        </div>
        <Icon name="pin" />
      </div>
      <div className="suggestion-map">
        <MapContainer
          key={`${first.lat}-${first.lng}`}
          center={[first.lat, first.lng]}
          zoom={13}
          style={{ height: "100%", width: "100%" }}
        >
          <TileLayer
            attribution="© OpenStreetMap contributors"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          {result.candidates.map((place, i) => (
            <CircleMarker
              key={i}
              center={[place.lat, place.lng]}
              radius={8}
              pathOptions={{ color: "#18715b", fillOpacity: 0.65 }}
            >
              <Popup>{place.label}</Popup>
            </CircleMarker>
          ))}
        </MapContainer>
      </div>
      {result.candidates.map((place, index) => (
        <div className="location-candidate" key={index}>
          <div>
            <strong>{place.label}</strong>
            <div>
              <Badge tone="amber">
                {t("Approximate map match", "नक्शे का अनुमानित स्थान")}
              </Badge>{" "}
              <small>{place.precision}</small>
            </div>
            <p>
              {t(
                "An area/landmark point, not a verified exact incident location.",
                "यह इलाके / पहचान का बिंदु है, समस्या का सत्यापित सटीक स्थान नहीं।",
              )}
            </p>
          </div>
          <button
            className="btn btn-small btn-primary"
            disabled={busy}
            onClick={() => onChoose(place)}
          >
            {t("Use this location", "यह स्थान चुनें")}
          </button>
        </div>
      ))}
      <div className="suggestion-footer">
        <small>© OpenStreetMap contributors · Photon</small>
        <button className="text-btn" disabled={busy} onClick={onChoosePin}>
          {t("Tag a pin instead", "इसके बजाय नक्शे पर पिन लगाएं")}
        </button>
      </div>
    </section>
  );
}
