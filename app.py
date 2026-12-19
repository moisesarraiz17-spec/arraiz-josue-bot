import os
import time
from datetime import datetime, timezone, timedelta
import requests
import threading
LOCK_TG = threading.Lock()

from flask import Flask, jsonify, request, render_template_string, Response

app = Flask(__name__)

SYMBOL = "BTCUSDT"
BINANCE_HOST = "data-api.binance." + "vision"
TG_HOST = "api.telegram." + "org"
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
WEB_USER = os.environ.get("WEB_USER", "").strip()
WEB_PASS = os.environ.get("WEB_PASS", "").strip()
TZ_VE = timezone(timedelta(hours=-4))

@app.before_request
def exigir_autenticacion():
    if request.path == "/ping" or not WEB_USER or not WEB_PASS:
        return None
    auth = request.authorization
    if not auth or auth.username != WEB_USER or auth.password != WEB_PASS:
        return Response("Acceso restringido • ARRAIZ MOISÉS PRO", 401, {"WWW-Authenticate": 'Basic realm="ARRAIZ PRO"'})


ESTADO = {
    "vela_id": None,
    "tipo": "neutro",
    "senal": "ESPERANDO PREAVISO / VENTANA",
    "detalle": "Analizando 1m/5m/15m, Micro-EMA 9, Clusters y Volume Delta...",
    "confirmacion": None,
    "invalidacion": None,
    "modo": "",
    "telegram_enviado": False,
    "retroceso_avisado": False,
    "loss_seguidos": 0,
    "vela_operada_id": None,
    "pausa_hasta": 0,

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
    ESTADO["avisos"] = ESTADO["avisos"][:30]

    if enviar_tg and TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
        icono = "🟢" if direccion == "up" else ("🔴" if direccion == "down" else "⚠️")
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
                "Cierre de Operación 5m",
                "up" if gano else "down",
                f"RESULTADO: {res_txt}",
                f"Entrada: {ESTADO['confirmacion']} -> Cierre: {cierre_vela_operada} ({ESTADO['modo']})",
                enviar_tg=True
                
            )
            if gano:
                ESTADO["loss_seguidos"] = 0
            else:
                ESTADO["loss_seguidos"] += 1
                if ESTADO["loss_seguidos"] >= 2:
                    ESTADO["pausa_hasta"] = time.time() + 900
                    ESTADO["loss_seguidos"] = 0
                    registrar_aviso("Escudo Anti-Racha", "down", "⏸️ PAUSA AUTOMÁTICA 15 MINUTOS", "2 Loss seguidos detectados. Protegiendo capital en rango lateral.", enviar_tg=True)

        ESTADO["vela_id"] = open_time_ms
        ESTADO["tipo"] = "neutro"
        ESTADO["senal"] = "OBSERVANDO ARRANQUE (05:00 - 04:20)"
        ESTADO["detalle"] = "Midiendo impulso inicial antes de abrir gatillo Rebote/Retesteo..."
        ESTADO["confirmacion"] = round(open_5m, 2)
        ESTADO["invalidacion"] = round(low_5m, 2)
        ESTADO["modo"] = ""
        ESTADO["telegram_enviado"] = False
        ESTADO["retroceso_avisado"] = False

    ahora_ms = int(time.time() * 1000)
    transcurrido_seg = max(0, (ahora_ms - open_time_ms) // 1000)
    restante_seg = max(0, 300 - transcurrido_seg)
    reloj_str = f"{restante_seg // 60:02d}:{restante_seg % 60:02d}"

        res_15m = round(float(r15[-2][2]), 2)
    sup_15m = round(float(r15[-2][3]), 2)
    res_5m = round(float(r5[-2][2]), 2)
    sup_5m = round(float(r5[-2][3]), 2)
    res_1m = round(max(float(x[2]) for x in r1[-6:-1]), 2)
    sup_1m = round(min(float(x[3]) for x in r1[-6:-1]), 2)

    v1_inicio = r1[-2] if int(r1[-2][0]) >= open_time_ms else r1[-1]
    o1_ini, h1_ini, l1_ini, c1_ini = float(v1_inicio[1]), float(v1_inicio[2]), float(v1_inicio[3]), float(v1_inicio[4])
    ruido_inicial = (h1_ini - l1_ini) > 0 and abs(c1_ini - o1_ini) < (h1_ini - l1_ini) * 0.08

    cierres_5m = [float(x[4]) for x in r5]
    emas_5m = calcular_ema(cierres_5m, 9)
    ema9_actual = round(emas_5m[-1], 2)

    bids_list = [(float(b[0]), float(b[1])) for b in depth["bids"]]
    asks_list = [(float(a[0]), float(a[1])) for a in depth["asks"]]
    bids_vol = sum(q for _, q in bids_list)
    asks_vol = sum(q for _, q in asks_list)
    imbalance = round((bids_vol / (bids_vol + asks_vol)) * 100, 1) if (bids_vol + asks_vol) > 0 else 50.0

    en_ventana_optima = 45 <= restante_seg <= 275
    distancia_apertura = abs(close_5m - open_5m)
    pago_saludable = distancia_apertura <= 85.0
    cierre_anterior = float(r5[-2][4])

    # === JERARQUÍA DINÁMICA: 15M PRINCIPAL -> 5M SECUNDARIO -> 1M SI VELAS APRETADAS ===
    rango_5m_prom = sum(float(x[2]) - float(x[3]) for x in r5[-5:-1]) / 4.0
    mercado_apretado = rango_5m_prom < 35.0
    if mercado_apretado:
        tf_nivel, res_clave, sup_clave = "1M", res_1m, sup_1m
    elif abs(close_5m - res_15m) <= 65.0 or abs(close_5m - sup_15m) <= 65.0:
        tf_nivel, res_clave, sup_clave = "15M", res_15m, sup_15m
    else:
        tf_nivel, res_clave, sup_clave = "5M", res_5m, sup_5m

    cuerpo_up = (close_5m - open_5m) >= 12.0
    cuerpo_down = (open_5m - close_5m) >= 12.0
    flujo_up = delta_actual > 1.2 and imbalance >= 38.0
    flujo_down = delta_actual < -1.2 and imbalance <= 62.0

    # === 3 ESCENARIOS UP ===
    up_rebote = cuerpo_up and flujo_up and (low_5m <= sup_clave + 18.0) and (close_5m > sup_clave)
    up_ruptura = cuerpo_up and flujo_up and (cierre_anterior <= res_clave) and (close_5m > res_clave + 5.0)
    up_fakeout = (close_5m > open_5m) and flujo_up and (low_5m < sup_clave - 4.0) and (close_5m > sup_clave + 3.0)

    # === 3 ESCENARIOS DOWN ===
    down_rebote = cuerpo_down and flujo_down and (high_5m >= res_clave - 18.0) and (close_5m < res_clave)
    down_ruptura = cuerpo_down and flujo_down and (cierre_anterior >= sup_clave) and (close_5m < sup_clave - 5.0)
    down_fakeout = (close_5m < open_5m) and flujo_down and (high_5m > res_clave + 4.0) and (close_5m < res_clave - 3.0)

    modo_up = f"Rebote Soporte {tf_nivel}" if up_rebote else (f"Ruptura Alcista {tf_nivel}" if up_ruptura else f"Falsa Ruptura Bajista {tf_nivel}")
    modo_down = f"Rebote Resistencia {tf_nivel}" if down_rebote else (f"Ruptura Bajista {tf_nivel}" if down_ruptura else f"Falsa Ruptura Alcista {tf_nivel}")

    preaviso = f"Evaluando 6 Escenarios en nivel {tf_nivel} ({sup_clave} - {res_clave}) + Delta + Libro."

    if ESTADO["tipo"] == "neutro":
            if time.time() < ESTADO["pausa_hasta"]:
            rest_pausa = int((ESTADO["pausa_hasta"] - time.time()) // 60) + 1
            ESTADO["senal"] = f"⏸️ PAUSA ANTI-RACHA ({rest_pausa} MIN)"
            ESTADO["detalle"] = "2 Loss seguidos: esperando 15m para evitar rango lateral."
            preaviso = f"⏸️ Escudo activo: pausa de seguridad ({rest_pausa} min restantes)."
        elif ESTADO["vela_operada_id"] == open_time_ms:
            ESTADO["senal"] = "🔒 VELA YA OPERADA (1 ENTRADA MÁX)"
            ESTADO["detalle"] = "Bloqueo antiduplicados activo hasta la próxima vela de 5m."
            preaviso = "🔒 Ya se ejecutó 1 entrada en esta vela de 5m."
    
    elif en_ventana_optima and ruido_inicial:        
            ESTADO["senal"] = "RUIDO / MECHA INICIAL (DESCARTADA)"
            ESTADO["detalle"] = "Primera vela 1M indecisa (Doji); protegemos capital."
            preaviso = "⚠️ Ruido inicial detectado en 1M. Se descarta esta vela."
        elif en_ventana_optima and not pago_saludable:
            ESTADO["senal"] = "MOVIMIENTO AVANZADO (NO ENTRAR)"
            ESTADO["detalle"] = f"Precio alejado {round(distancia_apertura,1)} USD de apertura; pago reducido."
            preaviso = "⚠️ Precio escapado de la apertura. Esperando próxima vela."
        elif en_ventana_optima and (up_rebote or up_ruptura or up_fakeout):
            ESTADO["tipo"] = "up"
            ESTADO["vela_operada_id"] = open_time_ms

            ESTADO["modo"] = modo_up
            ESTADO["senal"] = f"ENTRADA UP • {modo_up.upper()}"
            ESTADO["confirmacion"] = round(close_5m, 2)
            ESTADO["invalidacion"] = round(min(low_5m, sup_clave) - 10.0, 2)
            ESTADO["detalle"] = f"{modo_up} | Nivel: {sup_clave} | Delta: {delta_actual} | Bids: {imbalance}%"
            ESTADO["marcadores"].append({"time": open_time_ms // 1000, "position": "belowBar", "color": "#3fb950", "shape": "arrowUp", "text": "UP"})
            ESTADO["marcadores"] = ESTADO["marcadores"][-25:]
            with LOCK_TG:
                if not ESTADO["telegram_enviado"]:
                    ESTADO["telegram_enviado"] = True
                    registrar_aviso(f"Señal 5m • {modo_up}", "up", f"ENTRADA UP @ {ESTADO['confirmacion']}", f"Invalidación: {ESTADO['invalidacion']} | Nivel {tf_nivel}: {sup_clave} | Bids: {imbalance}%", enviar_tg=True)
        elif en_ventana_optima and (down_rebote or down_ruptura or down_fakeout):
            ESTADO["tipo"] = "down"
            ESTADO["vela_operada_id"] = open_time_ms

            ESTADO["modo"] = modo_down
            ESTADO["senal"] = f"ENTRADA DOWN • {modo_down.upper()}"
            ESTADO["confirmacion"] = round(close_5m, 2)
            ESTADO["invalidacion"] = round(max(high_5m, res_clave) + 10.0, 2)
            ESTADO["detalle"] = f"{modo_down} | Nivel: {res_clave} | Delta: {delta_actual} | Asks: {round(100-imbalance,1)}%"
            ESTADO["marcadores"].append({"time": open_time_ms // 1000, "position": "aboveBar", "color": "#ff7b72", "shape": "arrowDown", "text": "DOWN"})
            ESTADO["marcadores"] = ESTADO["marcadores"][-25:]
            with LOCK_TG:
                if not ESTADO["telegram_enviado"]:
                    ESTADO["telegram_enviado"] = True
                    registrar_aviso(f"Señal 5m • {modo_down}", "down", f"ENTRADA DOWN @ {ESTADO['confirmacion']}", f"Invalidación: {ESTADO['invalidacion']} | Nivel {tf_nivel}: {res_clave} | Asks: {round(100-imbalance,1)}%", enviar_tg=True)
        else:
            if restante_seg > 275:
                ESTADO["senal"] = "OBSERVANDO ARRANQUE (05:00 - 04:35)"
                ESTADO["detalle"] = "Midiendo impulso inicial antes de abrir gatillo de 6 escenarios..."
                preaviso = f"🟡 PREAVISO {tf_nivel}: Midiendo arranque inicial ({sup_clave} - {res_clave})."
            elif en_ventana_optima:
                ESTADO["senal"] = f"VENTANA ACTIVA • NIVEL {tf_nivel}"
                ESTADO["detalle"] = f"Soporte {tf_nivel}: {sup_clave} | Resistencia {tf_nivel}: {res_clave} | Buscando 6 escenarios..."
                if low_5m <= sup_clave + 25.0:
                    preaviso = f"🟡 PREAVISO ALCISTA ({tf_nivel}): Precio testeando soporte {sup_clave}."
                elif high_5m >= res_clave - 25.0:
                    preaviso = f"🟡 PREAVISO BAJISTA ({tf_nivel}): Precio testeando resistencia {res_clave}."
            else:
                ESTADO["senal"] = "VENTANA CERRADA • ESPERANDO NUEVA VELA"
                ESTADO["detalle"] = "Protegiendo pago óptimo: no entramos en los últimos 45 seg."
                preaviso = "🔒 Ventana cerrada (< 00:45). Preparando siguiente vela."

    else:
        preaviso = f"🔒 SEÑAL FIJADA EN ESTA VELA ({ESTADO['modo']}). No parpadea ni se borra."
        if ESTADO["tipo"] == "up":
            if close_5m <= ESTADO["invalidacion"]:
                ESTADO["detalle"] = f"⚠️ INVALIDACIÓN TOCADA ({ESTADO['invalidacion']}) — Patrón anulado."
            elif not ESTADO["retroceso_avisado"] and close_5m < ema9_actual and delta_actual < -2.0:
                ESTADO["retroceso_avisado"] = True
                registrar_aviso("Retroceso intravela", "down", "POSIBLE RETROCESO BAJISTA INTRAVELA", f"Precio cruzó bajo EMA 9 ({ema9_actual}) con Delta negativo. Evalúa asegurar.", enviar_tg=True)
        elif ESTADO["tipo"] == "down":
            if close_5m >= ESTADO["invalidacion"]:
                ESTADO["detalle"] = f"⚠️ INVALIDACIÓN TOCADA ({ESTADO['invalidacion']}) — Patrón anulado."
            elif not ESTADO["retroceso_avisado"] and close_5m > ema9_actual and delta_actual > 2.0:
                ESTADO["retroceso_avisado"] = True
                registrar_aviso("Retroceso intravela", "up", "POSIBLE RETROCESO ALCISTA INTRAVELA", f"Precio cruzó sobre EMA 9 ({ema9_actual}) con Delta comprador. Evalúa asegurar.", enviar_tg=True)

    serie_raw = r15 if tf == "15m" else (r1 if tf == "1m" else r5)
    velas = []
    deltas = []
    cierres_tf = []
    for k in serie_raw:
        t_sec = int(k[0]) // 1000
        o, h, l, c = float(k[1]), float(k[2]), float(k[3]), float(k[4])
        vt = float(k[5])
        vc = float(k[9])
        vv = vt - vc
        d_val = round(vc - vv, 2)
        velas.append({"time": t_sec, "open": o, "high": h, "low": l, "close": c})
        deltas.append({"time": t_sec, "value": d_val, "color": "rgba(63, 185, 80, 0.75)" if d_val >= 0 else "rgba(248, 81, 73, 0.75)"})
        cierres_tf.append(c)

    emas_tf = calcular_ema(cierres_tf, 9)
    ema_serie = [{"time": velas[i]["time"], "value": round(emas_tf[i], 2)} for i in range(len(velas))]

    return {
        "precio": round(close_5m, 2),
        "open_5m": round(open_5m, 2),
        "reloj": reloj_str,
        "en_ventana": en_ventana_optima,
        "delta": delta_actual,
        "imbalance": imbalance,
        "ema9": ema9_actual,
        "res_15m": res_15m,
        "sup_15m": sup_15m,
        "res_5m": res_5m,
        "sup_5m": sup_5m,
        "res_1m": res_1m,
        "sup_1m": sup_1m,
        "senal": ESTADO["senal"],
        "tipo": ESTADO["tipo"],
        "confirmacion": ESTADO["confirmacion"],
        "invalidacion": ESTADO["invalidacion"],
        "detalle": ESTADO["detalle"],
        "preaviso": preaviso,
        "avisos": ESTADO["avisos"],
        "velas": velas,
        "ema_serie": ema_serie,
        "deltas": deltas,
        "marcadores": ESTADO["marcadores"],
        "tg_ok": bool(TELEGRAM_TOKEN and TELEGRAM_CHAT_ID)
    }

HTML_PANEL = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARRAIZ • MOISÉS PRO</title>
<script>
document.write('<scr'+'ipt src="https://unpkg.'+'com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></scr'+'ipt>');
</script>

<style>
  * { box-sizing:border-box; }
  body { background:#0b0e14; color:#f0f6fc; font-family:system-ui,-apple-system,sans-serif; margin:0; padding:12px; }
  .header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #21262d; padding-bottom:10px; margin-bottom:12px; }
  .badge { background:linear-gradient(135deg,#f1c40f,#d4ac0d); color:#000; font-weight:900; padding:4px 9px; border-radius:6px; font-size:12px; }
  .reloj { font-size:24px; font-weight:800; color:#58a6ff; line-height:1; text-align:right; }
  .win-tag { font-size:10px; color:#8b949e; margin-top:2px; text-align:right; }
  .card { background:#131722; border:1px solid #2a2e39; border-radius:12px; padding:12px; margin-bottom:10px; }
  .precio-row { display:flex; justify-content:space-between; align-items:center; }
  .precio { font-size:28px; font-weight:800; }
  .lbl { font-size:10px; color:#8b949e; text-transform:uppercase; }
  .val { font-size:14px; font-weight:700; margin-top:2px; }
  .senal-box { text-align:center; padding:14px; border-radius:12px; font-weight:800; font-size:17px; border:2px dashed #484f58; }
  .up { background:rgba(30,132,73,0.22); border:2px solid #2ea043; color:#3fb950; }
  .down { background:rgba(169,50,38,0.22); border:2px solid #f85149; color:#ff7b72; }
  .neutro { background:rgba(212,172,13,0.08); border-color:#d4ac0d; color:#e3b341; }
  .preaviso-card { background:#161b26; border-left:4px solid #e3b341; padding:10px 12px; border-radius:8px; margin-bottom:10px; font-size:12px; }
  .toolbar { display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:8px; flex-wrap:wrap; }
  .btn { background:#1e222d; color:#d1d4dc; border:1px solid #363a45; padding:6px 10px; border-radius:6px; font-size:12px; font-weight:600; cursor:pointer; }
  .btn.active { background:#2962ff; color:#fff; border-color:#2962ff; }
  .btn-tg { background:#1b4332; color:#52b788; border-color:#2d6a4f; }
  #chart-wrap { width:100%; height:310px; border-radius:8px; overflow:hidden; }
  #delta-wrap { width:100%; height:95px; border-radius:8px; overflow:hidden; margin-top:4px; border-top:1px solid #2a2e39; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .box { background:#0d1117; padding:9px; border-radius:8px; border:1px solid #21262d; }
  .aviso-item { background:#0d1117; border:1px solid #21262d; border-left:3px solid #e3b341; padding:8px 10px; border-radius:6px; margin-top:6px; font-size:12px; }
  .aviso-up { border-left-color:#3fb950; }
  .aviso-down { border-left-color:#ff7b72; }
</style>
</head>
<body>
  <div class="header">
    <div><span class="badge">AM PRO</span> <strong>ARRAIZ • MOISÉS PRO</strong></div>
    <div><div id="reloj" class="reloj">05:00</div><div id="winTag" class="win-tag">VENTANA 04:20 - 02:30</div></div>
  </div>
  <div class="card precio-row">
    <div><div class="lbl">BTCUSDT.P EN VIVO</div><div id="precio" class="precio">--</div></div>
    <div style="text-align:center;"><div class="lbl">MICRO-EMA 9</div><div id="ema9" class="val" style="color:#f39c12;">--</div></div>
    <div style="text-align:right;"><div class="lbl">APERTURA 5M</div><div id="open5m" class="val">--</div></div>
  </div>
  <div id="senalCard" class="card senal-box neutro">
    <div id="senalTxt">CONECTANDO MOTOR...</div>
    <div id="detalleTxt" style="font-size:12px; font-weight:400; margin-top:5px; color:#c9d1d9;">--</div>
  </div>
  <div class="preaviso-card">
    <div class="lbl" style="color:#e3b341; font-weight:700;">PREAVISO 1M/5M • ANTES DE CONFIRMAR</div>
    <div id="preavisoTxt" style="margin-top:3px; color:#d1d4dc;">Analizando flujo en vivo...</div>
  </div>
  <div class="card">
    <div class="toolbar">
      <div>
        <button id="btn1m" class="btn" onclick="cambiarTF('1m')">1M</button>
        <button id="btn5m" class="btn active" onclick="cambiarTF('5m')">5M</button>
        <button id="btn15m" class="btn" onclick="cambiarTF('15m')">15M</button>
        <button id="btnNiveles" class="btn active" onclick="toggleNiveles()">Niveles</button>
      </div>
      <div>
        <button class="btn" onclick="centrarGrafico()">Centrar</button>
        <button class="btn btn-tg" onclick="probarTelegram()">Probar TG</button>
      </div>
    </div>
    <div id="chart-wrap"></div>
    <div class="lbl" style="margin-top:6px;">VOLUME DELTA REAL (COMPRAS VS VENTAS BINANCE)</div>
    <div id="delta-wrap"></div>
  </div>
  <div class="card grid">
    <div class="box"><div class="lbl">Confirmación Patrón</div><div id="conf" class="val" style="color:#e3b341;">--</div></div>
    <div class="box"><div class="lbl">Invalidación Patrón</div><div id="inval" class="val" style="color:#ff7b72;">--</div></div>
    <div class="box"><div class="lbl">Volume Delta 5m</div><div id="delta" class="val">--</div></div>
    <div class="box"><div class="lbl">Libro Órdenes (Bids)</div><div id="imb" class="val">--</div></div>
    <div class="box"><div class="lbl">Resistencia 15m / 5m</div><div id="res" class="val" style="color:#58a6ff;">--</div></div>
    <div class="box"><div class="lbl">Soporte 15m / 5m</div><div id="sup" class="val" style="color:#58a6ff;">--</div></div>
  </div>
  <div class="card">
    <div style="display:flex; justify-content:space-between; align-items:center;">
      <strong style="font-size:13px;">🔔 Centro de Avisos & Telegram</strong>
      <span id="tgStatus" class="lbl">--</span>
    </div>
    <div id="listaAvisos" style="margin-top:6px; color:#8b949e; font-size:12px;">Sin alertas recientes.</div>
  </div>
<script>
let tfActual = '5m';
let mostrarNiveles = true;
let lineasPrecio = [];
const chart = LightweightCharts.createChart(document.getElementById('chart-wrap'), {
  layout: { background: { color: '#131722' }, textColor: '#d1d4dc' },
  grid: { vertLines: { color: '#1e222d' }, horzLines: { color: '#1e222d' } },
  timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#2a2e39' },
  rightPriceScale: { borderColor: '#2a2e39' }
});
const candleSeries = chart.addCandlestickSeries({
  upColor: '#2ea043', downColor: '#f85149', borderUpColor: '#2ea043', borderDownColor: '#f85149', wickUpColor: '#2ea043', wickDownColor: '#f85149'
});
const emaSeries = chart.addLineSeries({ color: '#f39c12', lineWidth: 2, title: 'EMA 9' });
const deltaChart = LightweightCharts.createChart(document.getElementById('delta-wrap'), {
  layout: { background: { color: '#131722' }, textColor: '#8b949e' },
  grid: { vertLines: { color: '#1e222d' }, horzLines: { color: '#1e222d' } },
  timeScale: { visible: false },
  rightPriceScale: { borderColor: '#2a2e39' }
});
const deltaSeries = deltaChart.addHistogramSeries({ priceFormat: { type: 'volume' } });

function cambiarTF(tf) {
  tfActual = tf;
  document.getElementById('btn1m').classList.toggle('active', tf === '1m');
  document.getElementById('btn5m').classList.toggle('active', tf === '5m');
  document.getElementById('btn15m').classList.toggle('active', tf === '15m');
  actualizar();
}
function toggleNiveles() {
  mostrarNiveles = !mostrarNiveles;
  document.getElementById('btnNiveles').classList.toggle('active', mostrarNiveles);
  actualizar();
}
function centrarGrafico() {
  chart.timeScale().fitContent();
  deltaChart.timeScale().fitContent();
}
async function probarTelegram() {
  const r = await fetch('/api/test_tg');
  const d = await r.json();
  alert(d.mensaje);
  actualizar();
}
function dibujarLineas(d) {
  lineasPrecio.forEach(l => candleSeries.removePriceLine(l));
  lineasPrecio = [];
  if (!mostrarNiveles) return;
  const niveles = [
    { price: d.res_15m, color: '#F1C40F', lineWidth: 2, lineStyle: 0, title: 'RES 15M' },
    { price: d.sup_15m, color: '#F1C40F', lineWidth: 2, lineStyle: 0, title: 'SUP 15M' },
    { price: d.res_5m, color: '#1F618D', lineWidth: 2, lineStyle: 2, title: 'RES 5M' },
    { price: d.sup_5m, color: '#1F618D', lineWidth: 2, lineStyle: 2, title: 'SUP 5M' },
    { price: d.res_1m, color: '#00E5FF', lineWidth: 1, lineStyle: 3, title: 'RES 1M' },
    { price: d.sup_1m, color: '#00E5FF', lineWidth: 1, lineStyle: 3, title: 'SUP 1M' },
    { price: d.open_5m, color: '#ffffff', lineWidth: 1, lineStyle: 1, title: 'APERTURA' }
  ];
  if (d.tipo === 'up' || d.tipo === 'down') {
    niveles.push({ price: d.confirmacion, color: '#e3b341', lineWidth: 2, lineStyle: 0, title: 'CONFIRMACIÓN' });
    niveles.push({ price: d.invalidacion, color: '#ff7b72', lineWidth: 2, lineStyle: 2, title: 'INVALIDACIÓN' });
  }
  niveles.forEach(n => { if (n.price) lineasPrecio.push(candleSeries.createPriceLine(n)); });
}

async function actualizar() {
  try {
    const r = await fetch('/api/datos?tf=' + tfActual);
    const d = await r.json();
    if (d.error) return;
    document.getElementById('precio').innerText = d.precio.toFixed(1);
    document.getElementById('open5m').innerText = d.open_5m.toFixed(1);
    document.getElementById('ema9').innerText = d.ema9.toFixed(1);
    document.getElementById('reloj').innerText = d.reloj;
    const winTag = document.getElementById('winTag');
    winTag.innerText = d.en_ventana ? '🟢 VENTANA ÓPTIMA ACTIVA' : 'VENTANA 04:20 - 02:30';
    winTag.style.color = d.en_ventana ? '#3fb950' : '#8b949e';
    document.getElementById('conf').innerText = d.confirmacion ? d.confirmacion.toFixed(1) : '--';
    document.getElementById('inval').innerText = d.invalidacion ? d.invalidacion.toFixed(1) : '--';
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
    document.getElementById('preavisoTxt').innerText = d.preaviso;
    candleSeries.setData(d.velas);
    emaSeries.setData(d.ema_serie);
    candleSeries.setMarkers(d.marcadores || []);
    deltaSeries.setData(d.deltas);
    dibujarLineas(d);
    document.getElementById('tgStatus').innerText = d.tg_ok ? '🟢 Telegram Conectado' : '🔴 Sin Token TG';
    const lista = document.getElementById('listaAvisos');
    if (!d.avisos || d.avisos.length === 0) {
      lista.innerHTML = 'Sin alertas registradas en esta sesión todavía.';
    } else {
      lista.innerHTML = d.avisos.map(a => `<div class="aviso-item aviso-${a.direccion}"><div style="color:#8b949e; font-size:10px;">${a.categoria} • ${a.hora}</div><div style="font-weight:700; margin-top:2px;">${a.titulo}</div><div style="color:#c9d1d9; font-size:11px; margin-top:2px;">${a.subtitulo}</div></div>`).join('');
    }
  } catch (e) {}
}

window.addEventListener('resize', () => {
  chart.applyOptions({ width: document.getElementById('chart-wrap').clientWidth });
  deltaChart.applyOptions({ width: document.getElementById('delta-wrap').clientWidth });
});
setInterval(actualizar, 2000);
actualizar();
</script>
</body>
</html>"""

# === PROYECTOR AMARILLO PUNTEADO A 1 VELA UNIFICADO CON EL BOT ===
HTML_PROYECTOR_EXTRA = """
<style>
  #chart-wrap { position: relative; }
  #proyector-box {
    position: absolute; display: none; pointer-events: none;
    border: 1.5px dashed #F1C40F; background: rgba(241, 196, 15, 0.14);
    box-sizing: border-box; z-index: 15; border-radius: 2px;
  }
</style>
<script>
(function() {
  const wrap = document.getElementById('chart-wrap');
  if (!wrap) return;
  const box = document.createElement('div');
  box.id = 'proyector-box';
  wrap.appendChild(box);
  let ultDatos = null;

  function renderProyector() {
    if (!ultDatos || (ultDatos.tipo !== 'up' && ultDatos.tipo !== 'down') || !ultDatos.velas || !ultDatos.velas.length) {
      box.style.display = 'none';
      return;
    }
    const v = ultDatos.velas[ultDatos.velas.length - 1];
    const pOpen = ultDatos.confirmacion || v.open;
    const pMeta = ultDatos.tipo === 'up'
      ? (ultDatos.res_15m > pOpen ? ultDatos.res_15m : (ultDatos.res_5m > pOpen ? ultDatos.res_5m : pOpen + 60))
      : (ultDatos.sup_15m < pOpen ? ultDatos.sup_15m : (ultDatos.sup_5m < pOpen ? ultDatos.sup_5m : pOpen - 60));

    const y1 = candleSeries.priceToCoordinate(Math.max(pOpen, pMeta));
    const y2 = candleSeries.priceToCoordinate(Math.min(pOpen, pMeta));
    const x1 = chart.timeScale().timeToCoordinate(v.time);
    if (y1 === null || y2 === null || x1 === null) { box.style.display = 'none'; return; }

    let ancho = 26;
    if (ultDatos.velas.length >= 2) {
      const xPrev = chart.timeScale().timeToCoordinate(ultDatos.velas[ultDatos.velas.length - 2].time);
      if (xPrev !== null && x1 > xPrev) ancho = Math.max(14, (x1 - xPrev) * 0.92);
    }
    box.style.display = 'block';
    box.style.left = (x1 - ancho / 2) + 'px';
    box.style.width = ancho + 'px';
    box.style.top = y1 + 'px';
    box.style.height = Math.max(6, y2 - y1) + 'px';
  }

  const origDibujar = dibujarLineas;
  dibujarLineas = function(d) {
    ultDatos = d;
    origDibujar(d);
    renderProyector();
  };
  chart.timeScale().subscribeVisibleLogicalRangeChange(renderProyector);
})();
</script>
"""
HTML_PANEL = HTML_PANEL.replace("</body>", HTML_PROYECTOR_EXTRA + "\n</body>")

# === MOTOR AUTÓNOMO 24/7 EN SEGUNDO PLANO ===
import threading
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
    return render_template_string(HTML_PANEL)

@app.route("/api/datos")
def api_datos():
    tf = request.args.get("tf", "5m")
    try:
        return jsonify(obtener_datos_binance(tf))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/test_tg")
def api_test_tg():
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return jsonify({"mensaje": "⚠️ Faltan TELEGRAM_TOKEN o TELEGRAM_CHAT_ID en Render."})
    registrar_aviso("Prueba del sistema", "up", "CONEXIÓN TELEGRAM ACTIVA ✅", "ARRAIZ • MOISÉS PRO (Rebote/Retesteo + 24/7) activo.", enviar_tg=True)
    return jsonify({"mensaje": "✅ Alerta de prueba enviada. Revisa tu Telegram."})
@app.route("/ping")
def ping():
    return "OK", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
