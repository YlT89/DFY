import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ConfigProvider } from "antd";
import "./index.css";
import App from "./App.tsx";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ConfigProvider
      theme={{
        token: {
          colorPrimary: "#4d6bfe",
          colorBgContainer: "#ffffff",
          colorBorder: "#d9dee7",
          colorText: "#1f2328",
          colorTextPlaceholder: "#9ca3af",
        },
      }}
    >
      <App />
    </ConfigProvider>
  </StrictMode>,
);
