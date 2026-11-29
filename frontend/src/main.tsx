import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "maplibre-gl/dist/maplibre-gl.css";
import "./styles.css";
import TransitExplorer from "../components/TransitExplorer";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TransitExplorer />
  </StrictMode>
);
