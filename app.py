import time
import requests
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)

SYMBOL = "BTCUSDT"
FUTURES_BASE = "https://fapi.binance.com"

def obtener_datos_binance():
    r5 = requests.get(f"{FUTURES_BASE}/fapi/v1/klines", params={"symbol": SYMBOL, "interval": "5m", "limit": 30}, timeout=5).json()
    r15 = requests.get(f"{FUTURES_BASE}/fapi/v1/klines", params={"symbol": SYMBOL, "interval": "15m", "limit": 10}, timeout=5).json()
    depth = requests.get(f"{FUTURES_BASE}/fapi/v1/depth", params={"symbol": SYMBOL, "limit": 20}, timeout=5).json()

    v_actual = r5[-1]
    open_time_ms = int(v_actual[0])
    open_5m = float(v_actual[1])
    high_5m = float(v_actual[2])
    low_5m = float(v_actual[3])
    close_5m = float(v_actual[4])
    vol_total = float(v_actual[5])
    vol_compra = float(v_actual[9])
    vol_venta = vol_total - vol_compra
    delta_actual = round(vol_compra - vol_venta, 2)

    ahora_ms = int(time.time() * 1000)
    transcurrido_seg = max(0, (ahora_ms - open_time_ms) // 1000)
    restante_seg = max(0, 300 - transcurrido_seg)
    mins = restante_seg // 60
    segs = restante_seg % 60
    reloj_str = f"{mins:02d}:{segs:02d}"

    res_15m = float(r15[-3][2])
    sup_15m = float(r15[-3][3])

    res_5m = max(float(x[2]) for x in r5[-5:-1])
    sup_5m = min(float(x[3]) for x in r5[-5:-1])

    bids_vol = sum(float(b[1]) for b in depth["bids"])
    asks_vol = sum(float(a[1]) for a in depth["asks"])
    imbalance = round((bids_vol / (bids_vol + asks_vol)) * 100, 1) if (bids_vol + asks_vol) > 0 else 50.0

    senal = "ESPERANDO VENTANA / CONFIRMACIÓN"
    tipo = "neutro"
    confirmacion = open_5m
    invalidacion = low_5m
    detalle = "Observando comportamiento en los primeros 90 segundos..."

    en_ventana = 75 <= restante_seg <= 210

    toco_soporte = low_5m <= (max(sup_5m, sup_15m) + 18.0)
    rebote_vivo_up = close_5m > low_5m + ((high_5m - low_5m) * 0.35) and (delta_actual > 0 or imbalance >= 54.0)

    toco_resistencia = high_5m >= (min(res_5m, res_15m) - 18.0)
    rebote_vivo_down = close_5m < high_5m - ((high_5m - low_5m) * 0.35) and (delta_actual < 0 or imbalance <= 46.0)

    if en_ventana and toco_soporte and rebote_vivo_up:
        senal = "ENTRADA UP (ALCISTA)"
        tipo = "up"
        confirmacion = round(close_5m, 2)
        invalidacion = round(low_5m - 8.0, 2)
        detalle = f"Rechazo en soporte + Presión compradora ({imbalance}% Bids)"
    elif en_ventana and toco_resistencia and rebote_vivo_down:
        senal = "ENTRADA DOWN (BAJISTA)"
        tipo = "down"
        confirmacion = round(close_5m, 2)
        invalidacion = round(high_5m + 8.0, 2)
        detalle = f"Rechazo en resistencia + Presión vendedora ({round(100-imbalance,1)}% Asks)"
    elif not en_ventana:
        detalle = "Fuera de ventana óptima (espera entre 03:30 y 01:15 del reloj)."

    return {
        "precio": round(close_5m, 2),
        "open_5m": round(open_5m, 2),
        "reloj": reloj_str,
        "delta": delta_actual,
        "imbalance": imbalance,
        "res_15m": round(res_15m, 2),
        "sup_15m": round(sup_15m, 2),
        "res_5m": round(res_5m, 2),
        "sup_5m": round(sup_5m, 2),
        "senal": senal,
        "tipo": tipo,
        "confirmacion": confirmacion,
        "invalidacion": invalidacion,
        "detalle": detalle
    }

HTML_PANEL = """
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARRAIZ • JOSUÉ 1:9 PRO</title>
<style>
  body { background:#0d1117; color:#f0f6fc; font-family:system-ui,-apple-system,sans-serif; margin:0; padding:16px; }
  .header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #30363d; padding-bottom:12px; margin-bottom:16px; }
  .badge { background:#d4ac0d; color:#000; font-weight:bold; padding:4px 10px; border-radius:6px; font-size:14px; }
  .card { background:#161b22; border:1px solid #30363d; border-radius:12px; padding:16px; margin-bottom:14px; }
  .precio { font-size:32px; font-weight:800; letter-spacing:-0.5px; }
  .reloj { font-size:26px; font-weight:700; color:#58a6ff; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .box { background:#0d1117; padding:10px; border-radius:8px; border:1px solid #21262d; }
  .lbl { font-size:11px; color:#8b949e; text-transform:uppercase; }
  .val { font-size:16px; font-weight:700; margin-top:4px; }
  .senal-box { text-align:center; padding:18px; border-radius:12px; font-weight:800; font-size:20px; border:2px dashed #8b949e; }
  .up { background:rgba(30,132,73,0.25); border-color:#2ea043; color:#3fb950; }
  .down { background:rgba(169,50,38,0.25); border-color:#f85149; color:#ff7b72; }
  .neutro { background:rgba(212,172,13,0.1); border-color:#d4ac0d; color:#e3b341; }
</style>
</head>
<body>
  <div class="header">
    <div><span class="badge">AJ 1:9</span> <strong>ARRAIZ • JOSUÉ PRO</strong></div>
    <div id="reloj" class="reloj">05:00</div>
  </div>

  <div class="card" style="display:flex; justify-content:space-between; align-items:center;">
    <div>
      <div class="lbl">BTCUSDT.P EN VIVO</div>
      <div id="precio" class="precio">--</div>
    </div>
    <div style="text-align:right;">
      <div class="lbl">APERTURA 5M</div>
      <div id="open5m" class="val">--</div>
    </div>
  </div>

  <div id="senalCard" class="card senal-box neutro">
    <div id="senalTxt">CONECTANDO A BINANCE...</div>
    <div id="detalleTxt" style="font-size:12px; font-weight:400; margin-top:6px; color:#c9d1d9;">--</div>
  </div>

  <div class="card grid">
    <div class="box"><div class="lbl">Confirmación Patrón</div><div id="conf" class="val" style="color:#e3b341;">--</div></div>
    <div class="box"><div class="lbl">Invalidación Patrón</div><div id="inval" class="val" style="color:#ff7b72;">--</div></div>
    <div class="box"><div class="lbl">Volume Delta 5m</div><div id="delta" class="val">--</div></div>
    <div class="box"><div class="lbl">Libro Órdenes (Bids)</div><div id="imb" class="val">--</div></div>
    <div class="box"><div class="lbl">Resistencia 15m / 5m</div><div id="res" class="val">--</div></div>
    <div class="box"><div class="lbl">Soporte 15m / 5m</div><div id="sup" class="val">--</div></div>
  </div>

<script>
async function actualizar() {
  try {
    const r = await fetch('/api/datos');
    const d = await r.json();
    document.getElementById('precio').innerText = d.precio.toFixed(1);
    document.getElementById('open5m').innerText = d.open_5m.toFixed(1);
    document.getElementById('reloj').innerText = d.reloj;
    document.getElementById('conf').innerText = d.confirmacion.toFixed(1);
    document.getElementById('inval').innerText = d.invalidacion.toFixed(1);

    const elDelta = document.getElementById('delta');
    elDelta.innerText = (d.delta >= 0 ? '+' : '') + d.delta + ' BTC';
    elDelta.style.color = d.delta >= 0 ? '#3fb950' : '#ff7b72';

    document.getElementById('imb').innerText = d.imbalance + '% Compra';
    document.getElementById('res').innerText = d.res_15m + ' / ' + d.res_5m;
    document.getElementById('sup').innerText = d.sup_15m + ' / ' + d.sup_5m;

    const sCard = document.getElementById('senalCard');
    sCard.className = 'card senal-box ' + d.tipo;
    document.getElementById('senalTxt').innerText = d.senal;
    document.getElementById('detalleTxt').innerText = d.detalle;
  } catch (e) {}
}
setInterval(actualizar, 1500);
actualizar();
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(HTML_PANEL)

@app.route("/api/datos")
def api_datos():
    try:
        return jsonify(obtener_datos_binance())
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
