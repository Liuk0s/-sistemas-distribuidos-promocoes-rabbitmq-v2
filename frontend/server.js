// Servidor de frontend em Node.js
// Apenas serve os arquivos estaticos; toda a logica conversa com o MS Gateway
// exclusivamente via API REST + SSE.

const express = require("express");
const path = require("path");

const app = express();
const PORT = process.env.PORT || 3000;

// URL do backend (MS Gateway). O navegador usa este valor para REST e SSE.
const GATEWAY_URL = process.env.GATEWAY_URL || "http://localhost:5000";

app.use(express.static(path.join(__dirname, "public")));

// Expoe a configuracao para o navegador (qual backend chamar).
app.get("/config.js", (req, res) => {
  res.type("application/javascript");
  res.send("window.GATEWAY_URL = " + JSON.stringify(GATEWAY_URL) + ";");
});

app.listen(PORT, () => {
  console.log("Frontend rodando em http://localhost:" + PORT);
  console.log("Conversando com o Gateway em " + GATEWAY_URL);
});
