(function () {
  if (window.__FS_BEACON_LOADED__) return;
  window.__FS_BEACON_LOADED__ = true;

  const startTime = Date.now();
  let pasteCount = 0;

  document.addEventListener("paste", () => {
    pasteCount += 1;
  });

  function computeCanvasHash() {
    try {
      const canvas = document.createElement("canvas");
      const ctx = canvas.getContext("2d");
      ctx.textBaseline = "top";
      ctx.font = "14px Arial";
      ctx.fillStyle = "#f60";
      ctx.fillRect(12, 1, 62, 20);
      ctx.fillStyle = "#069";
      ctx.fillText("FraudShieldAI_FP_2026", 2, 15);
      const data = canvas.toDataURL();
      let hash = 0;
      for (let i = 0; i < data.length; i++) {
        hash = (hash << 5) - hash + data.charCodeAt(i);
        hash |= 0;
      }
      return "dev_" + Math.abs(hash).toString(16);
    } catch (e) {
      return "dev_unavailable";
    }
  }

  function getTelemetryPayload() {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "Unknown";
    return {
      device_hash: computeCanvasHash(),
      timezone: tz,
      language: navigator.language || "en",
      screen: `${window.screen.width}x${window.screen.height}`,
      webdriver: Boolean(navigator.webdriver),
      paste_events: pasteCount,
      checkout_seconds: Math.round((Date.now() - startTime) / 1000),
      user_agent: navigator.userAgent.slice(0, 180)
    };
  }

  window.FraudShieldTelemetry = {
    getSignals: getTelemetryPayload,
    attachToOrder: function (orderObj) {
      return Object.assign({}, orderObj, { telemetry: getTelemetryPayload() });
    }
  };

  try {
    sessionStorage.setItem("fs_device_telemetry", JSON.stringify(getTelemetryPayload()));
  } catch (e) {}
})();