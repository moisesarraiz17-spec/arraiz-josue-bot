import os
import time
import threading
from datetime import datetime, timezone, timedelta
import requests
from flask import Flask, jsonify, request, render_template_string

app = Flask(__name__)
LOCK_TG = threading.Lock()

SYMBOL = "BTCUSDT"
BINANCE_HOST = "data-api.binance." + "vision"
TG_HOST = "api.telegram." + "org"
CDN_JS = "https://" + "https://unpkg.com" + "lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
TZ_VE = timezone(timedelta(hours=-4))

ESTADO = {
    "vela_id": None,
    "tipo": "neutro",
    "senal": "ESPERANDO SEÑAL MULTI-SISTEMA",
    "detalle": "4 sistemas libres activos (Impulso, Rebote, Retesteo, EMA 9)...",
    "confirmacion": None,
    "invalidacion": None,
    "modo": "",
    "telegram_enviado": False,
    "preparate_avisado": False,
    "retroceso_avisado": False,
    "tg_activo": True,
    "avisos": [],
    "marcadores": []
}
def hora_ve():
    return datetime.now(TZ_VE).strftime("%I:%M:%S %p")

def registrar_aviso(categoria, direccion, titulo, subtitulo, enviar_tg=False):
    item = {
        "hora": hora_ve(),
        "categoria": categoria,
        "direccion": direccion,
        "titulo": titulo,
        "subtitulo": subtitulo
    }
    ESTADO["avisos"].insert(0, item)
    ESTADO["avisos"] = ESTADO["avisos"][:35]

    if enviar_tg and ESTADO["tg_activo"] and TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
        if direccion == "up":
            icono = "🟢"
        elif direccion == "down":
            icono = "🔴"
        elif direccion == "prep":
            icono = "⏳"
        else:
            icono = "⚠️"
        msg = f"{icono} ARRAIZ • MOISÉS PRO\n{titulo}\n📌 {subtitulo}\n🕒 Hora: {item['hora']}"
        try:
            requests.post(
                f"https://{TG_HOST}/bot{TELEGRAM_TOKEN}/sendMessage",
                json={"chat_id": TELEGRAM_CHAT_ID, "text": msg},
                timeout=4
            )
        except Exception:
            pass

def calcular_ema(valores, periodo=9):
    if not valores:
        return []
    k = 2 / (periodo + 1)
    emas = [valores[0]]
    for precio in valores[1:]:
        emas.append(precio * k + emas[-1] * (1 - k))
    return emas
def obtener_datos_binance(tf="5m"):
    r1 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "1m", "limit": 25}, timeout=5).json()
    r5 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "5m", "limit": 60}, timeout=5).json()
    r15 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "15m", "limit": 40}, timeout=5).json()
    depth = requests.get(f"https://{BINANCE_HOST}/api/v3/depth", params={"symbol": SYMBOL, "limit": 20}, timeout=5).json()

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

    if ESTADO["vela_id"] != open_time_ms:
        if ESTADO["vela_id"] is not None and ESTADO["tipo"] in ("up", "down") and ESTADO["confirmacion"] is not None:
            cierre_vela_operada = float(r5[-2][4])
            gano = (cierre_vela_operada > ESTADO["confirmacion"]) if ESTADO["tipo"] == "up" else (cierre_vela_operada < ESTADO["confirmacion"])
            dif_pts = round(abs(cierre_vela_operada - ESTADO["confirmacion"]), 2)
            res_txt = f"✅ PROFIT (+{dif_pts} USD)" if gano else f"❌ LOSS (-{dif_pts} USD)"
            if ESTADO["marcadores"]:
                ESTADO["marcadores"][-1]["text"] += " ✅" if gano else " ❌"
            registrar_aviso(
                "Cierre 5m",
                "up" if gano else "down",
                f"RESULTADO: {res_txt}",
                f"Entrada: {ESTADO['confirmacion']} -> Cierre: {cierre_vela_operada} ({ESTADO['modo']})",
                enviar_tg=True
            )

        ESTADO["vela_id"] = open_time_ms
        ESTADO["tipo"] = "neutro"
        ESTADO["senal"] = "ANALIZANDO VELA NUEVA"
        ESTADO["detalle"] = "Evaluando 4 sistemas técnicos en paralelo..."
        ESTADO["confirmacion"] = round(open_5m, 2)
        ESTADO["invalidacion"] = round(low_5m, 2)
        ESTADO["modo"] = ""
        ESTADO["telegram_enviado"] = False
        ESTADO["preparate_avisado"] = False
        ESTADO["retroceso_avisado"] = False
    ahora_ms = int(time.time() * 1000)
    transcurrido_seg = max(0, (ahora_ms - open_time_ms) // 1000)
    restante_seg = max(0, 300 - transcurrido_seg)
    reloj_str = f"{restante_seg // 60:02d}:{restante_seg % 60:02d}"

    res_15m = round(max(float(x[2]) for x in r15[-4:-1]), 2)
    sup_15m = round(min(float(x[3]) for x in r15[-4:-1]), 2)
    res_5m = round(max(float(x[2]) for x in r5[-6:-1]), 2)
    sup_5m = round(min(float(x[3]) for x in r5[-6:-1]), 2)
    res_1m = round(max(float(x[2]) for x in r1[-10:-1]), 2)
    sup_1m = round(min(float(x[3]) for x in r1[-10:-1]), 2)

    cierres_5m = [float(x[4]) for x in r5]
    emas_5m = calcular_ema(cierres_5m, 9)
    ema9_actual = round(emas_5m[-1], 2)
    ema9_prev = round(emas_5m[-2], 2)
    cierre_anterior = float(r5[-2][4])

    bids_vol = sum(float(b[1]) for b in depth["bids"])
    asks_vol = sum(float(a[1]) for a in depth["asks"])
    imbalance = round((bids_vol / (bids_vol + asks_vol)) * 100, 1) if (bids_vol + asks_vol) > 0 else 50.0
    asks_pct = round(100.0 - imbalance, 1)

    en_ventana = 25 <= restante_seg <= 290
    zona_soporte = max(sup_5m, sup_15m, sup_1m)
    zona_resistencia = min(res_5m, res_15m, res_1m)

    if ESTADO["tipo"] == "neutro" and not ESTADO["preparate_avisado"] and 45 <= restante_seg <= 295:
        cuerpo = abs(close_5m - open_5m)
        if cuerpo >= 6.0 and abs(delta_actual) >= 0.5:
            posible_dir = "UP" if close_5m > open_5m else "DOWN"
            with LOCK_TG:
                if not ESTADO["preparate_avisado"]:
                    ESTADO["preparate_avisado"] = True
                    registrar_aviso(
                        "Pre-alerta",
                        "prep",
                        f"PREPÁRATE: SE ACERCA ENTRADA {posible_dir}",
                        f"Cuerpo: {round(cuerpo, 1)} USD | Delta: {delta_actual} | Bids: {imbalance}%",
                        enviar_tg=True
                    )

    senales_up = []
    if (close_5m - open_5m) >= 12.0 and delta_actual > 1.2 and imbalance >= 38.0:
        senales_up.append("Impulso+Delta")
    if low_5m <= zona_soporte + 25.0 and close_5m > open_5m and delta_actual > 0.2:
        senales_up.append("Rebote Nivel")
    if cierre_anterior > res_1m and low_5m <= res_1m + 12.0 and close_5m > res_1m and delta_actual > 0.2:
        senales_up.append("Retesteo 1M")
    if cierre_anterior <= ema9_prev and close_5m > ema9_actual and delta_actual > 0.8:
        senales_up.append("Cruce EMA9")

    senales_down = []
    if (open_5m - close_5m) >= 12.0 and delta_actual < -1.2 and imbalance <= 62.0:
        senales_down.append("Impulso+Delta")
    if high_5m >= zona_resistencia - 25.0 and close_5m < open_5m and delta_actual < -0.2:
        senales_down.append("Rebote Nivel")
    if cierre_anterior < sup_1m and high_5m >= sup_1m - 12.0 and close_5m < sup_1m and delta_actual < -0.2:
        senales_down.append("Retesteo 1M")
    if cierre_anterior >= ema9_prev and close_5m < ema9_actual and delta_actual < -0.8:
        senales_down.append("Cruce EMA9")
    if ESTADO["tipo"] == "neutro":
        if en_ventana and len(senales_up) > len(senales_down):
            modo = f"{len(senales_up)}/4: " + " + ".join(senales_up)
            ESTADO["tipo"] = "up"
            ESTADO["modo"] = modo
            ESTADO["senal"] = f"ENTRADA UP ({len(senales_up)}/4)"
            ESTADO["confirmacion"] = round(close_5m, 2)
            ESTADO["invalidacion"] = round(min(low_5m, ema9_actual) - 10.0, 2)
            ESTADO["detalle"] = f"{modo} | Delta: {delta_actual} | Bids: {imbalance}%"
            ESTADO["marcadores"].append({"time": open_time_ms // 1000, "position": "belowBar", "color": "#3fb950", "shape": "arrowUp", "text": f"UP {len(senales_up)}/4"})
            ESTADO["marcadores"] = ESTADO["marcadores"][-25:]
            with LOCK_TG:
                if not ESTADO["telegram_enviado"]:
                    ESTADO["telegram_enviado"] = True
                    registrar_aviso(
                        f"Señal 5m • {modo}",
                        "up",
                        f"ENTRADA UP @ {ESTADO['confirmacion']} ({len(senales_up)}/4)",
                        f"Sistemas: {' + '.join(senales_up)} | Delta: {delta_actual} | Bids: {imbalance}% | Inval: {ESTADO['invalidacion']}",
                        enviar_tg=True
                    )
        elif en_ventana and len(senales_down) > len(senales_up):
            modo = f"{len(senales_down)}/4: " + " + ".join(senales_down)
            ESTADO["tipo"] = "down"
            ESTADO["modo"] = modo
            ESTADO["senal"] = f"ENTRADA DOWN ({len(senales_down)}/4)"
            ESTADO["confirmacion"] = round(close_5m, 2)
            ESTADO["invalidacion"] = round(max(high_5m, ema9_actual) + 10.0, 2)
            ESTADO["detalle"] = f"{modo} | Delta: {delta_actual} | Asks: {asks_pct}%"
            ESTADO["marcadores"].append({"time": open_time_ms // 1000, "position": "aboveBar", "color": "#ff7b72", "shape": "arrowDown", "text": f"DOWN {len(senales_down)}/4"})
            ESTADO["marcadores"] = ESTADO["marcadores"][-25:]
            with LOCK_TG:
                if not ESTADO["telegram_enviado"]:
                    ESTADO["telegram_enviado"] = True
                    registrar_aviso(
                        f"Señal 5m • {modo}",
                        "down",
                        f"ENTRADA DOWN @ {ESTADO['confirmacion']} ({len(senales_down)}/4)",
                        f"Sistemas: {' + '.join(senales_down)} | Delta: {delta_actual} | Asks: {asks_pct}% | Inval: {ESTADO['invalidacion']}",
                        enviar_tg=True
                    )
        else:
            ESTADO["senal"] = "ESCANEANDO 4 SISTEMAS LIBRES"
            ESTADO["detalle"] = f"Delta: {delta_actual} BTC | Bids: {imbalance}% | EMA9: {ema9_actual}"
    else:
        if ESTADO["tipo"] == "up":
            if close_5m <= ESTADO["invalidacion"]:
                ESTADO["detalle"] = f"⚠️ INVALIDACIÓN TOCADA ({ESTADO['invalidacion']})"
            elif not ESTADO["retroceso_avisado"] and close_5m < ema9_actual and delta_actual < -2.0:
                ESTADO["retroceso_avisado"] = True
                registrar_aviso("Peligro intravela", "down", "POSIBLE RETROCESO BAJISTA INTRAVELA", f"Precio bajo EMA 9 ({ema9_actual}) con Delta {delta_actual}. Evalúa cerrar.", enviar_tg=True)
        elif ESTADO["tipo"] == "down":
            if close_5m >= ESTADO["invalidacion"]:
                ESTADO["detalle"] = f"⚠️ INVALIDACIÓN TOCADA ({ESTADO['invalidacion']})"
            elif not ESTADO["retroceso_avisado"] and close_5m > ema9_actual and delta_actual > 2.0:
                ESTADO["retroceso_avisado"] = True
                registrar_aviso("Peligro intravela", "up", "POSIBLE RETROCESO ALCISTA INTRAVELA", f"Precio sobre EMA 9 ({ema9_actual}) con Delta {delta_actual}. Evalúa cerrar.", enviar_tg=True)

    serie_raw = r15 if tf == "15m" else (r1 if tf == "1m" else r5)
    velas = []
    cierres_tf = []
    for k in serie_raw:
        t_sec = int(k[0]) // 1000
        o, h, l, c = float(k[1]), float(k[2]), float(k[3]), float(k[4])
        velas.append({"time": t_sec, "open": o, "high": h, "low": l, "close": c})
        cierres_tf.append(c)

    emas_tf = calcular_ema(cierres_tf, 9)
    ema_serie = [{"time": velas[i]["time"], "value": round(emas_tf[i], 2)} for i in range(len(velas))]

    return {
        "precio": round(close_5m, 2),
        "reloj": reloj_str,
        "delta": delta_actual,
        "imbalance": imbalance,
        "ema9": ema9_actual,
        "res_5m": res_5m,
        "sup_5m": sup_5m,
        "senal": ESTADO["senal"],
        "tipo": ESTADO["tipo"],
        "detalle": ESTADO["detalle"],
        "avisos": ESTADO["avisos"],
        "velas": velas,
        "ema_serie": ema_serie,
        "marcadores": ESTADO["marcadores"],
        "tg_activo": ESTADO["tg_activo"],
        "tg_ok": bool(TELEGRAM_TOKEN and TELEGRAM_CHAT_ID)
    }
HTML_PANEL = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ARRAIZ • MOISÉS PRO</title>
<script src="{{ cdn_js }}"></script>
<style>
* { box-sizing:border-box; }
body { background:#0b0e14; color:#f0f6fc; font-family:system-ui,-apple-system,sans-serif; margin:0; padding:10px; }
.header { display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid #21262d; margin-bottom:8px; }
.reloj { font-size:20px; font-weight:800; color:#58a6ff; }
.senal-box { text-align:center; padding:10px; border-radius:10px; font-weight:800; font-size:15px; border:1px solid #30363d; margin-bottom:8px; background:#131722; }
.up { background:rgba(30,132,73,0.22); border-color:#2ea043; color:#3fb950; }
.down { background:rgba(169,50,38,0.22); border-color:#f85149; color:#ff7b72; }
.neutro { border-color:#d4ac0d; color:#e3b341; }
.toolbar { display:flex; flex-wrap:wrap; margin-bottom:6px; gap:5px; }
.btn { background:#1e222d; color:#d1d4dc; border:1px solid #363a45; padding:5px 9px; border-radius:6px; font-size:12px; font-weight:600; }
.btn.active { background:#2962ff; color:#fff; border-color:#2962ff; }
#chart-wrap { width:100%; height:280px; border-radius:8px; overflow:hidden; background:#131722; }
.aviso { background:#131722; border-left:3px solid #e3b341; padding:7px 9px; border-radius:6px; margin-top:6px; font-size:12px; }
.aviso.up { border-left-color:#3fb950; }
.aviso.down { border-left-color:#ff7b72; }
.aviso.prep { border-left-color:#58a6ff; }
</style>
</head>
<body>
<div class="header">
  <div><strong>ARRAIZ • MOISÉS PRO</strong> <span id="tg" style="font-size:12px; color:#8b949e;"></span></div>
  <div id="reloj" class="reloj">05:00</div>
</div>
<div id="senalCard" class="senal-box neutro">
  <div id="senalTxt">CONECTANDO...</div>
  <div id="detalleTxt" style="font-size:11px; font-weight:500; margin-top:3px; color:#c9d1d9;">--</div>
</div>
<div class="toolbar">
  <button id="b1m" class="btn" onclick="setTF('1m')">1M</button>
  <button id="b5m" class="btn active" onclick="setTF('5m')">5M</button>
  <button id="b15m" class="btn" onclick="setTF('15m')">15M</button>
  <button id="bSR" class="btn active" onclick="toggleSR()">S/R</button>
  <button id="bEma" class="btn active" onclick="toggleEma()">EMA 9</button>
  <button class="btn" onclick="centrarGrafico()">Centrar</button>
  <button id="bPause" class="btn active" onclick="toggleTG()">TG ON</button>
  <button class="btn" onclick="probarTG()">Probar TG</button>
</div>
<div id="chart-wrap"></div>
<div id="avisos"></div>
<script>
let tf = '5m';
let verSR = true;
let verEma = true;
let lineaRes = null;
let lineaSup = null;
let chart = null;
let candles = null;
let ema = null;

if (window.LightweightCharts) {
  chart = LightweightCharts.createChart(document.getElementById('chart-wrap'), {
    layout: { background: { color: '#131722' }, textColor: '#d1d4dc' },
    grid: { vertLines: { color: '#1e222d' }, horzLines: { color: '#1e222d' } },
    timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#2a2e39' },
    rightPriceScale: { borderColor: '#2a2e39' }
  });
  candles = chart.addCandlestickSeries({
    upColor: '#2ea043', downColor: '#f85149', borderUpColor: '#2ea043',
    borderDownColor: '#f85149', wickUpColor: '#2ea043', wickDownColor: '#f85149'
  });
  ema = chart.addLineSeries({ color: '#f39c12', lineWidth: 2 });
}

function centrarGrafico() {
  if (chart) chart.timeScale().fitContent();
}
function setTF(n) {
  tf = n;
  document.getElementById('b1m').classList.toggle('active', n === '1m');
  document.getElementById('b5m').classList.toggle('active', n === '5m');
  document.getElementById('b15m').classList.toggle('active', n === '15m');
  actualizar();
}
function toggleSR() {
  verSR = !verSR;
  document.getElementById('bSR').classList.toggle('active', verSR);
  actualizar();
}
function toggleEma() {
  verEma = !verEma;
  document.getElementById('bEma').classList.toggle('active', verEma);
  if (ema) ema.applyOptions({ visible: verEma });
}
async function toggleTG() {
  const r = await fetch('/api/toggle_tg');
  const d = await r.json();
  const btn = document.getElementById('bPause');
  btn.innerText = d.tg_activo ? 'TG ON' : 'TG OFF';
  btn.classList.toggle('active', d.tg_activo);
}
async function probarTG() {
  const r = await fetch('/api/test_tg');
  const d = await r.json();
  alert(d.mensaje);
}
async function actualizar() {
  try {
    const r = await fetch('/api/datos?tf=' + tf);
    const d = await r.json();
    if (d.error) return;
    document.getElementById('reloj').innerText = d.reloj;
    document.getElementById('tg').innerText = d.tg_ok ? (d.tg_activo ? '• TG ON' : '• TG PAUSADO') : '• SIN TG';
    const card = document.getElementById('senalCard');
    card.className = 'senal-box ' + d.tipo;
    document.getElementById('senalTxt').innerText = d.senal + ' | ' + d.precio;
    document.getElementById('detalleTxt').innerText = d.detalle;
    if (candles && ema) {
      candles.setData(d.velas);
      ema.setData(d.ema_serie);
      candles.setMarkers(d.marcadores || []);
      if (lineaRes) { candles.removePriceLine(lineaRes); lineaRes = null; }
      if (lineaSup) { candles.removePriceLine(lineaSup); lineaSup = null; }
      if (verSR) {
        lineaRes = candles.createPriceLine({ price: d.res_5m, color: '#ff7b72', lineWidth: 1, lineStyle: 2, title: 'R 5M' });
        lineaSup = candles.createPriceLine({ price: d.sup_5m, color: '#58a6ff', lineWidth: 1, lineStyle: 2, title: 'S 5M' });
      }
    }
    document.getElementById('avisos').innerHTML = (d.avisos || []).slice(0, 10).map(a =>
      `<div class="aviso ${a.direccion}"><strong>${a.titulo}</strong> (${a.hora})<br><span style="color:#c9d1d9; font-size:11px;">${a.subtitulo}</span></div>`
    ).join('');
  } catch (e) {}
}
setInterval(actualizar, 5000);
actualizar();
</script>
</body>
</html>
"""
def vigia_autonomo_24_7():
    while True:
        try:
            obtener_datos_binance("5m")
        except Exception:
            pass
        time.sleep(3)

threading.Thread(target=vigia_autonomo_24_7, daemon=True).start()

@app.route("/")
def index():
    return render_template_string(HTML_PANEL, cdn_js=CDN_JS)

@app.route("/api/datos")
def api_datos():
    tf = request.args.get("tf", "5m")
    try:
        return jsonify(obtener_datos_binance(tf))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/toggle_tg")
def api_toggle_tg():
    ESTADO["tg_activo"] = not ESTADO["tg_activo"]
    return jsonify({"tg_activo": ESTADO["tg_activo"]})

@app.route("/api/test_tg")
def api_test_tg():
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return jsonify({"mensaje": "⚠️ Faltan TELEGRAM_TOKEN o TELEGRAM_CHAT_ID en Render."})
    registrar_aviso("Prueba", "up", "TELEGRAM ACTIVO ✅", "4 sistemas libres + pre-alerta PREPÁRATE operando.", enviar_tg=True)
    return jsonify({"mensaje": "✅ Alerta de prueba enviada a Telegram."})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
