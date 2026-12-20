import os
import time
import threading
from functools import wraps
from datetime import datetime, timezone, timedelta
import requests
from flask import Flask, jsonify, request, render_template_string, Response

LOCK_TG = threading.Lock()
app = Flask(__name__)

SYMBOL = "BTCUSDT"
BINANCE_HOST = "data-api.binance." + "vision"
TG_HOST = "api.telegram." + "org"
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
WEB_USER = os.environ.get("WEB_USER", "moises").strip()
WEB_PASS = os.environ.get("WEB_PASS", "arraiz2026").strip()
TZ_VE = timezone(timedelta(hours=-4))

ESTADO = {
    "vela_id": None,
    "tipo": "neutro",
    "senal": "ESPERANDO PREAVISO / VENTANA",
    "detalle": "Analizando 15m -> 5m -> 1m, Impulso Real y Volume Delta...",
    "confirmacion": None,
    "invalidacion": None,
    "modo": "",
    "telegram_enviado": False,
    "radar_enviado": False,
    "retroceso_avisado": False,
    "loss_seguidos": 0,
    "pausa_hasta": 0,
    "avisos": [],
    "marcadores": []
}

def check_auth(username, password):
    return username == WEB_USER and password == WEB_PASS

def requires_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or not check_auth(auth.username, auth.password):
            return Response(
                "Acceso privado • ARRAIZ MOISÉS PRO", 401,
                {"WWW-Authenticate": 'Basic realm="Login Requerido"'}
            )
        return f(*args, **kwargs)
    return decorated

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
        if categoria == "Radar Temprano":
            icono = "📡"
        elif categoria == "Retroceso intravela":
            icono = "⚡"
        elif direccion == "up":
            icono = "🟢"
        elif direccion == "down":
            icono = "🔴"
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
def gestionar_cambio_vela(open_time_ms, open_5m, low_5m, r5):
    if ESTADO["vela_id"] == open_time_ms:
        return

    with LOCK_TG:
        if ESTADO["vela_id"] == open_time_ms:
            return

        if ESTADO["vela_id"] is not None and ESTADO["tipo"] in ("up", "down") and ESTADO["confirmacion"] is not None:
            cierre_vela_operada = float(r5[-2][4])
            gano = (cierre_vela_operada > ESTADO["confirmacion"]) if ESTADO["tipo"] == "up" else (cierre_vela_operada < ESTADO["confirmacion"])
            dif_pts = round(abs(cierre_vela_operada - ESTADO["confirmacion"]), 2)
            res_txt = f"✅ PROFIT (+{dif_pts} USD)" if gano else f"❌ LOSS (-{dif_pts} USD)"

            if ESTADO["marcadores"]:
                ESTADO["marcadores"][-1]["text"] += " ✅" if gano else " ❌"

            if gano:
                ESTADO["loss_seguidos"] = 0
            else:
                ESTADO["loss_seguidos"] += 1

            registrar_aviso(
                "Cierre de Operación 5m",
                "up" if gano else "down",
                f"RESULTADO: {res_txt}",
                f"Entrada: {ESTADO['confirmacion']} -> Cierre: {cierre_vela_operada} ({ESTADO['modo']})",
                enviar_tg=True
            )

            if ESTADO["loss_seguidos"] >= 2:
                ESTADO["pausa_hasta"] = int(time.time()) + 1800
                ESTADO["loss_seguidos"] = 0
                registrar_aviso(
                    "Escudo Anti-Racha",
                    "neutro",
                    "⏸️ PAUSA AUTOMÁTICA (30 MIN)",
                    "2 Loss seguidos detectados. Protegiendo capital del rango lateral.",
                    enviar_tg=True
                )

        ESTADO["vela_id"] = open_time_ms
        ESTADO["tipo"] = "neutro"
        ESTADO["senal"] = "OBSERVANDO ARRANQUE (05:00 - 04:40)"
        ESTADO["detalle"] = "Midiendo jerarquía 15M -> 5M -> 1M antes de abrir gatillo..."
        ESTADO["confirmacion"] = round(open_5m, 2)
        ESTADO["invalidacion"] = round(low_5m, 2)
        ESTADO["modo"] = ""
        ESTADO["telegram_enviado"] = False
        ESTADO["radar_enviado"] = False
        ESTADO["retroceso_avisado"] = False
def evaluar_6_escenarios(r1, r5, r15, depth, delta_actual):
    v_actual = r5[-1]
    open_5m, high_5m, low_5m, close_5m = float(v_actual[1]), float(v_actual[2]), float(v_actual[3]), float(v_actual[4])
    v_prev = r5[-2]
    open_prev, high_prev, low_prev, close_prev = float(v_prev[1]), float(v_prev[2]), float(v_prev[3]), float(v_prev[4])

    res_15m = round(max(float(x[2]) for x in r15[-4:-1]), 2)
    sup_15m = round(min(float(x[3]) for x in r15[-4:-1]), 2)
    t_15m = int(r15[-2][0]) // 1000

    res_5m = round(max(float(x[2]) for x in r5[-4:-1]), 2)
    sup_5m = round(min(float(x[3]) for x in r5[-4:-1]), 2)
    t_5m = int(r5[-2][0]) // 1000

    res_1m = round(max(float(x[2]) for x in r1[-8:-1]), 2)
    sup_1m = round(min(float(x[3]) for x in r1[-8:-1]), 2)

    bids_vol = sum(float(b[1]) for b in depth.get("bids", []))
    asks_vol = sum(float(a[1]) for a in depth.get("asks", []))
    imbalance = round((bids_vol / (bids_vol + asks_vol)) * 100, 1) if (bids_vol + asks_vol) > 0 else 50.0

    cuerpo_up = close_5m - open_5m
    cuerpo_down = open_5m - close_5m
    mecha_sup = high_5m - max(open_5m, close_5m)
    mecha_inf = min(open_5m, close_5m) - low_5m

    flujo_up = cuerpo_up >= 13.0 and delta_actual > 1.1 and imbalance >= 39.0 and mecha_sup <= cuerpo_up * 0.45
    flujo_down = cuerpo_down >= 13.0 and delta_actual < -1.1 and imbalance <= 61.0 and mecha_inf <= cuerpo_down * 0.45

    def evaluar_nivel(sup_lvl, res_lvl, tag, margen_espacio):
        espacio_arriba = ((res_15m - close_5m) >= 28.0 or close_5m > res_15m + 10.0) and ((res_5m - close_5m) >= 26.0 or close_5m > res_5m + 10.0)
        espacio_abajo = ((close_5m - sup_15m) >= 28.0 or close_5m < sup_15m - 10.0) and ((close_5m - sup_5m) >= 26.0 or close_5m < sup_5m - 10.0)

        s_up, m_up = False, ""
        if flujo_up:
            falsa_up = (low_5m <= sup_lvl + 8.0 or low_prev <= sup_lvl + 5.0) and close_5m > sup_lvl + 8.0 and close_5m > open_5m and espacio_arriba
            ruptura_up = close_prev <= res_lvl and close_5m > res_lvl + 12.0 and ((res_15m - close_5m) >= 25.0 or close_5m > res_15m + 10.0)
            rebote_up = (low_5m <= sup_lvl + 18.0 or low_prev <= sup_lvl + 15.0) and (res_lvl - close_5m) >= margen_espacio and espacio_arriba
            if falsa_up:
                s_up, m_up = True, f"Falsa Ruptura Alcista {tag}"
            elif ruptura_up:
                s_up, m_up = True, f"Ruptura Alcista {tag}"
            elif rebote_up:
                s_up, m_up = True, f"Rebote Soporte {tag}"

        s_down, m_down = False, ""
        if flujo_down:
            falsa_down = (high_5m >= res_lvl - 8.0 or high_prev >= res_lvl - 5.0) and close_5m < res_lvl - 8.0 and close_5m < open_5m and espacio_abajo
            ruptura_down = close_prev >= sup_lvl and close_5m < sup_lvl - 12.0 and ((close_5m - sup_15m) >= 25.0 or close_5m < sup_15m - 10.0)
            rebote_down = (high_5m >= res_lvl - 18.0 or high_prev >= res_lvl - 15.0) and (close_5m - sup_lvl) >= margen_espacio and espacio_abajo
            if falsa_down:
                s_down, m_down = True, f"Falsa Ruptura Bajista {tag}"
            elif ruptura_down:
                s_down, m_down = True, f"Ruptura Bajista {tag}"
            elif rebote_down:
                s_down, m_down = True, f"Rebote Resistencia {tag}"

        return s_up, m_up, s_down, m_down

    senal_up, modo_up, senal_down, modo_down = False, "", False, ""
    for sup_l, res_l, tag_l, marg_l in [
        (sup_15m, res_15m, "15M", 28.0),
        (sup_5m, res_5m, "5M", 26.0),
        (sup_1m, res_1m, "1M", 20.0),
    ]:
        u, mu, d, md = evaluar_nivel(sup_l, res_l, tag_l, marg_l)
        if u and not senal_up:
            senal_up, modo_up = True, mu
        if d and not senal_down:
            senal_down, modo_down = True, md

    radar_msg = ""
    if abs(close_5m - res_15m) <= 18.0 or high_5m >= res_15m - 8.0:
        radar_msg = f"Tocando Resistencia 15M ({res_15m}) | Precio: {round(close_5m, 2)}"
    elif abs(close_5m - sup_15m) <= 18.0 or low_5m <= sup_15m + 8.0:
        radar_msg = f"Tocando Soporte 15M ({sup_15m}) | Precio: {round(close_5m, 2)}"
    elif abs(close_5m - res_5m) <= 14.0 or high_5m >= res_5m - 5.0:
        radar_msg = f"Tocando Resistencia 5M ({res_5m}) | Precio: {round(close_5m, 2)}"
    elif abs(close_5m - sup_5m) <= 14.0 or low_5m <= sup_5m + 5.0:
        radar_msg = f"Tocando Soporte 5M ({sup_5m}) | Precio: {round(close_5m, 2)}"

    niveles = {
        "res_15m": res_15m, "sup_15m": sup_15m, "t_15m": t_15m,
        "res_5m": res_5m, "sup_5m": sup_5m, "t_5m": t_5m,
        "res_1m": res_1m, "sup_1m": sup_1m, "imbalance": imbalance,
        "radar_msg": radar_msg
    }
    return senal_up, modo_up, senal_down, modo_down, niveles
def obtener_datos_binance(tf="5m"):
    r1 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "1m", "limit": 25}, timeout=5).json()
    r5 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "5m", "limit": 60}, timeout=5).json()
    r15 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "15m", "limit": 40}, timeout=5).json()
    depth = requests.get(f"https://{BINANCE_HOST}/api/v3/depth", params={"symbol": SYMBOL, "limit": 20}, timeout=5).json()

    v_actual = r5[-1]
    open_time_ms = int(v_actual[0])
    open_5m, high_5m, low_5m, close_5m = float(v_actual[1]), float(v_actual[2]), float(v_actual[3]), float(v_actual[4])
    vol_total = float(v_actual[5])
    vol_compra = float(v_actual[9])
    delta_actual = round(vol_compra - (vol_total - vol_compra), 2)

    gestionar_cambio_vela(open_time_ms, open_5m, low_5m, r5)

    ahora_seg = int(time.time())
    transcurrido_seg = max(0, ahora_seg - (open_time_ms // 1000))
    restante_seg = max(0, 300 - transcurrido_seg)
    reloj_str = f"{restante_seg // 60:02d}:{restante_seg % 60:02d}"

    cierres_5m = [float(x[4]) for x in r5]
    ema9_actual = round(calcular_ema(cierres_5m, 9)[-1], 2)

    senal_up, modo_up, senal_down, modo_down, niv = evaluar_6_escenarios(r1, r5, r15, depth, delta_actual)

    en_ventana_optima = 65 <= restante_seg <= 280
    distancia_apertura = abs(close_5m - open_5m)
    pago_saludable = distancia_apertura <= 85.0
    en_pausa = ahora_seg < ESTADO["pausa_hasta"]

    preaviso = "Evaluando 6 Escenarios Simétricos en paralelo (15M / 5M / 1M) + Delta."

    if en_pausa:
        min_rest = max(1, (ESTADO["pausa_hasta"] - ahora_seg) // 60)
        ESTADO["senal"] = f"⏸️ ESCUDO ANTI-RACHA ACTIVO ({min_rest} MIN)"
        ESTADO["detalle"] = "Pausa automática tras 2 Loss seguidos para evitar rango lateral."
        preaviso = f"🛡️ Bot en reposo preventivo. Se reactiva en {min_rest} minutos."
    elif ESTADO["tipo"] == "neutro":
        if niv["radar_msg"] and restante_seg >= 150 and not ESTADO["radar_enviado"] and not (senal_up or senal_down):
            with LOCK_TG:
                if not ESTADO["radar_enviado"] and ESTADO["tipo"] == "neutro":
                    ESTADO["radar_enviado"] = True
                    registrar_aviso(
                        "Radar Temprano",
                        "neutro",
                        "📡 PREAVISO EN NIVEL",
                        f"{niv['radar_msg']} | Prepara TradingView y Binance",
                        enviar_tg=True
                    )

        if en_ventana_optima and not pago_saludable:
            ESTADO["senal"] = "MOVIMIENTO AVANZADO (NO ENTRAR)"
            ESTADO["detalle"] = f"Precio alejado {round(distancia_apertura, 1)} USD de apertura."
            preaviso = "⚠️ Precio escapado de la apertura. Esperando próxima vela."
        elif en_ventana_optima and (senal_up or senal_down):
            with LOCK_TG:
                if ESTADO["tipo"] == "neutro" and not ESTADO["telegram_enviado"]:
                    es_up = bool(senal_up)
                    modo = modo_up if es_up else modo_down
                    ESTADO["tipo"] = "up" if es_up else "down"
                    ESTADO["modo"] = modo
                    ESTADO["senal"] = f"ENTRADA {'UP' if es_up else 'DOWN'} • {modo.upper()}"
                    ESTADO["confirmacion"] = round(close_5m, 2)
                    ESTADO["invalidacion"] = round((low_5m - 10.0) if es_up else (high_5m + 10.0), 2)
                    ESTADO["detalle"] = f"{modo} | Delta {delta_actual} | Libro {niv['imbalance']}%"
                    ESTADO["telegram_enviado"] = True
                    ESTADO["marcadores"].append({
                        "time": open_time_ms // 1000,
                        "position": "belowBar" if es_up else "aboveBar",
                        "color": "#3fb950" if es_up else "#ff7b72",
                        "shape": "arrowUp" if es_up else "arrowDown",
                        "text": "UP" if es_up else "DOWN"
                    })
                    ESTADO["marcadores"] = ESTADO["marcadores"][-25:]
                    info_libro = f"Bids: {niv['imbalance']}%" if es_up else f"Asks: {round(100 - niv['imbalance'], 1)}%"
                    registrar_aviso(
                        f"Señal 5m • {modo}",
                        "up" if es_up else "down",
                        f"ENTRADA {'UP' if es_up else 'DOWN'} @ {ESTADO['confirmacion']}",
                        f"Patrón: {modo} | Inval: {ESTADO['invalidacion']} | {info_libro}",
                        enviar_tg=True
                    )
        else:
            if restante_seg > 280:
                ESTADO["senal"] = "OBSERVANDO ARRANQUE (05:00 - 04:40)"
                ESTADO["detalle"] = "Midiendo primeros 20s de la vela..."
            elif en_ventana_optima:
                ESTADO["senal"] = "VENTANA ACTIVA (04:40 - 01:05)"
                ESTADO["detalle"] = f"15M: {niv['sup_15m']}-{niv['res_15m']} | 5M: {niv['sup_5m']}-{niv['res_5m']}"
                if niv["radar_msg"]:
                    preaviso = f"📡 RADAR: {niv['radar_msg']}"
            else:
                ESTADO["senal"] = "VENTANA CERRADA • ESPERANDO NUEVA VELA"
                ESTADO["detalle"] = "Último 01:05 protegido contra entradas tardías."
    else:
        preaviso = f"🔒 SEÑAL ÚNICA FIJADA ({ESTADO['modo']}). Bloqueado contra duplicados."
        if ESTADO["tipo"] == "up" and not ESTADO["retroceso_avisado"] and close_5m < ema9_actual and delta_actual < -2.0:
            ESTADO["retroceso_avisado"] = True
            registrar_aviso("Retroceso intravela", "down", "POSIBLE RETROCESO BAJISTA INTRAVELA", f"Precio cruzó bajo EMA 9 ({ema9_actual}) con Delta negativo.", enviar_tg=True)
        elif ESTADO["tipo"] == "down" and not ESTADO["retroceso_avisado"] and close_5m > ema9_actual and delta_actual > 2.0:
            ESTADO["retroceso_avisado"] = True
            registrar_aviso("Retroceso intravela", "up", "POSIBLE RETROCESO ALCISTA INTRAVELA", f"Precio cruzó sobre EMA 9 ({ema9_actual}) con Delta comprador.", enviar_tg=True)

    serie_raw = r15 if tf == "15m" else (r1 if tf == "1m" else r5)
    velas, deltas, cierres_tf = [], [], []
    for k in serie_raw:
        t_sec = int(k[0]) // 1000
        o, h, l, c = float(k[1]), float(k[2]), float(k[3]), float(k[4])
        d_val = round(float(k[9]) - (float(k[5]) - float(k[9])), 2)
        velas.append({"time": t_sec, "open": o, "high": h, "low": l, "close": c})
        deltas.append({"time": t_sec, "value": d_val, "color": "rgba(63, 185, 80, 0.75)" if d_val >= 0 else "rgba(248, 81, 73, 0.75)"})
        cierres_tf.append(c)

    emas_tf = calcular_ema(cierres_tf, 9)
    ema_serie = [{"time": velas[i]["time"], "value": round(emas_tf[i], 2)} for i in range(len(velas))]

    return {
        "precio": round(close_5m, 2), "open_5m": round(open_5m, 2), "reloj": reloj_str,
        "en_ventana": en_ventana_optima, "delta": delta_actual, "imbalance": niv["imbalance"],
        "ema9": ema9_actual, "res_15m": niv["res_15m"], "sup_15m": niv["sup_15m"], "t_15m": niv["t_15m"],
        "res_5m": niv["res_5m"], "sup_5m": niv["sup_5m"], "t_5m": niv["t_5m"],
        "res_1m": niv["res_1m"], "sup_1m": niv["sup_1m"], "senal": ESTADO["senal"],
        "tipo": ESTADO["tipo"], "confirmacion": ESTADO["confirmacion"], "invalidacion": ESTADO["invalidacion"],
        "detalle": ESTADO["detalle"], "preaviso": preaviso, "avisos": ESTADO["avisos"],
        "velas": velas, "ema_serie": ema_serie, "deltas": deltas, "marcadores": ESTADO["marcadores"],
        "tg_ok": bool(TELEGRAM_TOKEN and TELEGRAM_CHAT_ID)
    }
HTML_PANEL_HEAD = """<!DOCTYPE html>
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
  #chart-wrap { width:100%; height:310px; border-radius:8px; overflow:hidden; position:relative; }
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
    <div><div id="reloj" class="reloj">05:00</div><div id="winTag" class="win-tag">VENTANA 04:40 - 01:05</div></div>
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
    <div class="lbl" style="color:#e3b341; font-weight:700;">MOTOR SIMÉTRICO • 15M | 5M | 1M</div>
    <div id="preavisoTxt" style="margin-top:3px; color:#d1d4dc;">Analizando flujo en vivo...</div>
  </div>
  <div class="card">
    <div class="toolbar">
      <div>
        <button id="btn1m" class="btn" onclick="cambiarTF('1m')">1M</button>
        <button id="btn5m" class="btn active" onclick="cambiarTF('5m')">5M</button>
        <button id="btn15m" class="btn" onclick="cambiarTF('15m')">15M</button>
        <button id="btnNiveles" class="btn active" onclick="toggleNiveles()">Niveles TV</button>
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
  </div>"""
HTML_PANEL_JS_1 = """
<script>
let tfActual = '5m';
let mostrarNiveles = true;
let lineasPrecio = [];
const chart = LightweightCharts.createChart(document.getElementById('chart-wrap'), {
  layout: { background: { color: '#131722' }, textColor: '#d1d4dc' },
  grid: { vertLines: { color: '#1e222d' }, horzLines: { color: '#1e222d' } },
  timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#2a2e39', rightOffset: 6 },
  rightPriceScale: { borderColor: '#2a2e39' }
});
const candleSeries = chart.addCandlestickSeries({
  upColor: '#2ea043', downColor: '#f85149', borderUpColor: '#2ea043', borderDownColor: '#f85149', wickUpColor: '#2ea043', wickDownColor: '#f85149'
});
const emaSeries = chart.addLineSeries({ color: '#f39c12', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });

const sRes15 = chart.addLineSeries({ color: '#2962ff', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
const sSup15 = chart.addLineSeries({ color: '#2962ff', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
const sRes5 = chart.addLineSeries({ color: '#9598a1', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
const sSup5 = chart.addLineSeries({ color: '#9598a1', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });

const deltaChart = LightweightCharts.createChart(document.getElementById('delta-wrap'), {
  layout: { background: { color: '#131722' }, textColor: '#8b949e' },
  grid: { vertLines: { color: '#1e222d' }, horzLines: { color: '#1e222d' } },
  timeScale: { visible: false, rightOffset: 6 },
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
  if (!mostrarNiveles || !d.velas || d.velas.length < 4) {
    sRes15.setData([]); sSup15.setData([]); sRes5.setData([]); sSup5.setData([]);
    return;
  }
  const tFin = d.velas[d.velas.length - 1].time;
  const tIni15 = d.velas[Math.max(0, d.velas.length - 8)].time;
  const tIni5 = d.velas[Math.max(0, d.velas.length - 4)].time;

  sRes15.setData([{ time: tIni15, value: d.res_15m }, { time: tFin, value: d.res_15m }]);
  sSup15.setData([{ time: tIni15, value: d.sup_15m }, { time: tFin, value: d.sup_15m }]);
  sRes5.setData([{ time: tIni5, value: d.res_5m }, { time: tFin, value: d.res_5m }]);
  sSup5.setData([{ time: tIni5, value: d.sup_5m }, { time: tFin, value: d.sup_5m }]);

  if (d.tipo === 'up' || d.tipo === 'down') {
    lineasPrecio.push(candleSeries.createPriceLine({ price: d.confirmacion, color: '#e3b341', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '' }));
    lineasPrecio.push(candleSeries.createPriceLine({ price: d.invalidacion, color: '#ff7b72', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '' }));
  }
}"""
HTML_PANEL_JS_2 = """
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
    winTag.innerText = d.en_ventana ? '🟢 VENTANA ÓPTIMA ACTIVA' : 'VENTANA 04:40 - 01:05';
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
<style>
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
</body>
</html>"""

HTML_PANEL = HTML_PANEL_HEAD + HTML_PANEL_JS_1 + HTML_PANEL_JS_2
def vigia_autonomo_24_7():
    while True:
        try:
            obtener_datos_binance("5m")
        except Exception:
            pass
        time.sleep(3)

threading.Thread(target=vigia_autonomo_24_7, daemon=True).start()

@app.route("/ping")
def ping():
    return "OK", 200

@app.route("/")
@requires_auth
def index():
    return render_template_string(HTML_PANEL)

@app.route("/api/datos")
@requires_auth
def api_datos():
    tf = request.args.get("tf", "5m")
    try:
        return jsonify(obtener_datos_binance(tf))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/test_tg")
@requires_auth
def api_test_tg():
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return jsonify({"mensaje": "⚠️ Faltan TELEGRAM_TOKEN o TELEGRAM_CHAT_ID en Render."})
    registrar_aviso("Prueba del sistema", "up", "CONEXIÓN TELEGRAM ACTIVA ✅", "ARRAIZ • MOISÉS PRO (Simétrico UP/DOWN + Escudos + 24/7) activo.", enviar_tg=True)
    return jsonify({"mensaje": "✅ Alerta de prueba enviada. Revisa tu Telegram."})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
