import { useEffect } from "react";
import { MapContainer, TileLayer, CircleMarker, Popup, Tooltip, useMap } from "react-leaflet";
import { Link } from "react-router-dom";
import "leaflet/dist/leaflet.css";
import { T, scoreColor } from "../styles/tokens.js";

// Free OpenStreetMap tiles, no API key — matches this project's pattern of
// avoiding paid/keyed services everywhere else (CCD, CRDC, ZHVI, geocodes).
// Note for later: raw tile.openstreetmap.org is fair-use only, not meant for
// heavy production traffic — fine to start with, swap to a tile CDN
// (several have generous free tiers) if this site gets real traffic.
const TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

function FitToMarkers({ points }) {
  const map = useMap();
  useEffect(() => {
    if (points.length === 0) return;
    if (points.length === 1) {
      map.setView([points[0].latitude, points[0].longitude], 14);
    } else {
      map.fitBounds(
        points.map((p) => [p.latitude, p.longitude]),
        { padding: [24, 24] },
      );
    }
  }, [points, map]);
  return null;
}

// `schools`: array of {nces_school_id, name, latitude, longitude, safety_score, scoreable}.
// Entries missing coordinates are silently skipped (not every school is geocoded yet).
export default function SchoolMap({ schools, height = 380 }) {
  const points = schools.filter((s) => s.latitude != null && s.longitude != null);

  if (points.length === 0) {
    return (
      <div style={{ fontSize: 13, color: T.mutedSolid, fontStyle: "italic", padding: "8px 0" }}>
        No mappable locations for these results yet.
      </div>
    );
  }

  return (
    <div
      role="region"
      aria-label="Map of schools"
      style={{ height, borderRadius: 10, overflow: "hidden", border: `1px solid ${T.line}` }}
    >
      {/* preferCanvas: the search map now plots every match (up to 1,000) rather
          than one page of 50. Leaflet's default SVG renderer makes a DOM node per
          marker, which gets visibly slow to pan/zoom at that count; the canvas
          renderer draws them all into one element and still supports popups. */}
      <MapContainer
        preferCanvas
        center={[points[0].latitude, points[0].longitude]}
        zoom={12}
        style={{ height: "100%", width: "100%" }}
      >
        <TileLayer url={TILE_URL} attribution={ATTRIBUTION} />
        <FitToMarkers points={points} />
        {points.map((s) => {
          const color = scoreColor(s.scoreable ? s.safety_score : null);
          const scoreText = s.scoreable
            ? `Safety score ${Math.round(s.safety_score)} out of 100`
            : "No score";
          return (
            <CircleMarker
              key={s.nces_school_id}
              center={[s.latitude, s.longitude]}
              radius={10}
              pathOptions={{ color: "#fff", weight: 2, fillColor: color, fillOpacity: 0.9 }}
            >
              <Tooltip>
                {s.name}: {scoreText}
              </Tooltip>
              <Popup>
                <div style={{ fontFamily: T.body, minWidth: 160 }}>
                  <div style={{ fontWeight: 600, marginBottom: 4 }}>{s.name}</div>
                  <div style={{ fontSize: 12.5, color: T.mutedSolid, marginBottom: 6 }}>
                    {s.scoreable ? scoreText : "No score: not enough data"}
                  </div>
                  <Link to={`/schools/${s.nces_school_id}`} style={{ fontSize: 12.5, fontWeight: 600 }}>
                    View report →
                  </Link>
                </div>
              </Popup>
            </CircleMarker>
          );
        })}
      </MapContainer>
    </div>
  );
}
