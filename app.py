import os
import json
import time
import threading
from functools import wraps
from datetime import datetime, timezone, timedelta
import requests
from flask import Flask, jsonify, request, render_template_string, Response

LOCK_TG = threading.Lock()
LOCK_FILE = "/tmp/arraiz_tg_locks.json"
RACHA_FILE = "/tmp/arraiz_racha_diaria.json"
app = Flask(__name__)

SYMBOL = "BTCUSDT"
BINANCE_HOST = "data-api.binance." + "vision"
TG_HOST = "api.telegram." + "org"
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
WEB_USER = os.environ.get("WEB_USER", "moises").strip()
WEB_PASS = os.environ.get("WEB_PASS", "arraiz2026").strip()
TZ_VE = timezone(timedelta(hours=-4))

def fecha_ve():
    return datetime.now(TZ_VE).strftime("%Y-%m-%d")

def cargar_racha_disco():
    hoy = fecha_ve()
    try:
        if os.path.exists(RACHA_FILE):
            with open(RACHA_FILE, "r") as f:
                data = json.load(f)
            if data.get("fecha") == hoy:
                return int(data.get("wins", 0)), int(data.get("loss", 0))
    except Exception:
        pass
    return 0, 0

def guardar_racha_disco(wins, loss):
    try:
        with open(RACHA_FILE, "w") as f:
            json.dump({"fecha": fecha_ve(), "wins": wins, "loss": loss}, f)
    except Exception:
        pass

W_INIT, L_INIT = cargar_racha_disco()

ESTADO = {
    "fecha_racha": fecha_ve(),
    "vela_id": None,
    "tipo": "neutro",
    "calidad": "",
    "senal": "ESPERANDO ESTRUCTURA / VENTANA",
    "detalle": "Analizando Caja (18v) + Fractales S/R + EMAs + Brújula 15M...",
    "confirmacion": None,
    "invalidacion": None,
    "entrada": None,
    "modo": "",
    "telegram_enviado": False,
    "radar_enviado": False,
    "retroceso_avisado": False,
    "pausa_manual": False,
    "pausa_hasta": 0,
    "loss_seguidos": 0,
    "wins_hoy": W_INIT,
    "loss_hoy": L_INIT,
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

def verificar_reset_diario():
    hoy = fecha_ve()
    if ESTADO["fecha_racha"] != hoy:
        ESTADO["fecha_racha"] = hoy
        ESTADO["wins_hoy"] = 0
        ESTADO["loss_hoy"] = 0
        ESTADO["loss_seguidos"] = 0
        guardar_racha_disco(0, 0)

def ya_enviado_disco(clave_unica):
    try:
        data = {}
        if os.path.exists(LOCK_FILE):
            with open(LOCK_FILE, "r") as f:
                data = json.load(f)
        if clave_unica in data:
            return True
        data[clave_unica] = int(time.time())
        if len(data) > 120:
            claves = sorted(data.keys(), key=lambda k: data[k])[-80:]
            data = {k: data[k] for k in claves}
        with open(LOCK_FILE, "w") as f:
            json.dump(data, f)
        return False
    except Exception:
        return False

def enviar_tg_directo(texto_completo):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://{TG_HOST}/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": texto_completo},
            timeout=5
        )
    except Exception:
        pass

def registrar_aviso(categoria, direccion, titulo, subtitulo, msg_tg="", clave_unica=None):
    item = {
        "hora": hora_ve(),
        "categoria": categoria,
        "direccion": direccion,
        "titulo": titulo,
        "subtitulo": subtitulo
    }
    ESTADO["avisos"].insert(0, item)
    ESTADO["avisos"] = ESTADO["avisos"][:30]

    if msg_tg and TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
        if clave_unica and ya_enviado_disco(clave_unica):
            return
        enviar_tg_directo(f"{msg_tg}\n🕒 {item['hora']}")

def calcular_ema(valores, periodo=9):
    if not valores:
        return []
    k = 2 / (periodo + 1)
    emas = [valores[0]]
    for precio in valores[1:]:
        emas.append(precio * k + emas[-1] * (1 - k))
    return emas
def gestionar_cambio_vela(open_time_ms, open_5m, low_5m, r5):
    verificar_reset_diario()
    if ESTADO["vela_id"] == open_time_ms:
        return

    with LOCK_TG:
        if ESTADO["vela_id"] == open_time_ms:
            return

        if ESTADO["vela_id"] is not None and ESTADO["tipo"] in ("up", "down") and ESTADO["entrada"] is not None:
            cierre_vela_operada = float(r5[-2][4])
            gano = (cierre_vela_operada > ESTADO["entrada"]) if ESTADO["tipo"] == "up" else (cierre_vela_operada < ESTADO["entrada"])
            dif_pts = round(abs(cierre_vela_operada - ESTADO["entrada"]), 2)

            if ESTADO["marcadores"]:
                ESTADO["marcadores"][-1]["text"] += " ✅" if gano else " ❌"

            if gano:
                ESTADO["wins_hoy"] += 1
                ESTADO["loss_seguidos"] = 0
                res_txt = f"PROFIT (+{dif_pts} USD)"
                icono_res = "🏁💰"
            else:
                ESTADO["loss_hoy"] += 1
                ESTADO["loss_seguidos"] += 1
                res_txt = f"LOSS (-{dif_pts} USD)"
                icono_res = "🏁🛑"

            guardar_racha_disco(ESTADO["wins_hoy"], ESTADO["loss_hoy"])
            total_ops = ESTADO["wins_hoy"] + ESTADO["loss_hoy"]
            efectividad = round((ESTADO["wins_hoy"] / total_ops) * 100, 1) if total_ops > 0 else 0.0

            msg_cierre = (
                f"{icono_res} RESULTADO VELA 5M: {res_txt}\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📌 Entrada: {ESTADO['entrada']} ➡️ Cierre: {cierre_vela_operada}\n"
                f"🧩 Patrón: {ESTADO['modo']} ({ESTADO['calidad']})\n"
                f"📊 Racha hoy: {ESTADO['wins_hoy']}W - {ESTADO['loss_hoy']}L ({efectividad}%)"
            )

            registrar_aviso(
                "Cierre de Operación 5m",
                "up" if gano else "down",
                f"RESULTADO: {res_txt}",
                f"Entrada: {ESTADO['entrada']} -> Cierre: {cierre_vela_operada} | Racha: {ESTADO['wins_hoy']}W-{ESTADO['loss_hoy']}L",
                msg_tg=msg_cierre,
                clave_unica=f"cierre_{ESTADO['vela_id']}"
            )

            if ESTADO["loss_seguidos"] >= 2:
                ESTADO["pausa_hasta"] = int(time.time()) + 1500
                ESTADO["loss_seguidos"] = 0
                msg_pausa = (
                    f"⏸️🛡️ ESCUDO ANTI-RACHA ACTIVADO (25 MIN)\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"⚠️ 2 Loss seguidos detectados en rango complejo.\n"
                    f"💤 Pausando alertas automáticamente para proteger capital."
                )
                registrar_aviso(
                    "Escudo Anti-Racha",
                    "neutro",
                    "⏸️ PAUSA AUTOMÁTICA (25 MIN)",
                    "2 Loss seguidos detectados. Protegiendo capital.",
                    msg_tg=msg_pausa,
                    clave_unica=f"pausa_{open_time_ms}"
                )

        ESTADO["vela_id"] = open_time_ms
        ESTADO["tipo"] = "neutro"
        ESTADO["calidad"] = ""
        ESTADO["senal"] = "OBSERVANDO ARRANQUE (05:00 - 04:40)"
        ESTADO["detalle"] = "Midiendo Caja Estructural (18v) + Fractales S/R + 15M..."
        ESTADO["entrada"] = None
        ESTADO["modo"] = ""
        ESTADO["telegram_enviado"] = False
        ESTADO["radar_enviado"] = False
        ESTADO["retroceso_avisado"] = False
def detectar_sr_fractales(r5):
    velas = r5[:-1]
    n = len(velas)
    resistencias = []
    soportes = []
    for i in range(2, n - 2):
        h = float(velas[i][2])
        l = float(velas[i][3])
        t_sec = int(velas[i][0]) // 1000
        if h >= float(velas[i-1][2]) and h >= float(velas[i-2][2]) and h >= float(velas[i+1][2]) and h >= float(velas[i+2][2]):
            if not any(abs(h - r["precio"]) < 25.0 for r in resistencias):
                resistencias.append({"precio": round(h, 2), "time": t_sec})
        if l <= float(velas[i-1][3]) and l <= float(velas[i-2][3]) and l <= float(velas[i+1][3]) and l <= float(velas[i+2][3]):
            if not any(abs(l - s["precio"]) < 25.0 for s in soportes):
                soportes.append({"precio": round(l, 2), "time": t_sec})
    return resistencias[-4:], soportes[-4:]

def evaluar_sistema_hibrido(r5, depth, delta_actual, ema9, ema21, ema50, ema21_15m):
    v_actual = r5[-1]
    open_5m, high_5m, low_5m, close_5m = float(v_actual[1]), float(v_actual[2]), float(v_actual[3]), float(v_actual[4])
    vol_actual = float(v_actual[5])

    v_prev = r5[-2]
    open_prev, high_prev, low_prev, close_prev = float(v_prev[1]), float(v_prev[2]), float(v_prev[3]), float(v_prev[4])

    res_sr, sup_sr = detectar_sr_fractales(r5)
    cerca_sup_sr = any(abs(low_5m - s["precio"]) <= 18.0 or abs(low_prev - s["precio"]) <= 18.0 for s in sup_sr)
    cerca_res_sr = any(abs(high_5m - r["precio"]) <= 18.0 or abs(high_prev - r["precio"]) <= 18.0 for r in res_sr)
    rompio_res_sr = any(open_5m <= r["precio"] and close_5m > r["precio"] + 5.0 for r in res_sr)
    rompio_sup_sr = any(open_5m >= s["precio"] and close_5m < s["precio"] - 5.0 for s in sup_sr)

    ventana_caja = r5[-19:-1]
    techo_caja = round(max(float(x[2]) for x in ventana_caja), 2)
    piso_caja = round(min(float(x[3]) for x in ventana_caja), 2)
    amplitud_caja = round(techo_caja - piso_caja, 2)
    t_inicio_caja = int(ventana_caja[0][0]) // 1000

    vols_previos = [float(x[5]) for x in r5[-11:-1]]
    vol_promedio = sum(vols_previos) / len(vols_previos) if vols_previos else vol_actual
    vol_activo = vol_actual >= (vol_promedio * 0.65)

    bids_vol = sum(float(b[1]) for b in depth.get("bids", []))
    asks_vol = sum(float(a[1]) for a in depth.get("asks", []))
    imbalance = round((bids_vol / (bids_vol + asks_vol)) * 100, 1) if (bids_vol + asks_vol) > 0 else 50.0
    asks_pct = round(100.0 - imbalance, 1)
    cuerpo_up = close_5m - open_5m
    cuerpo_down = open_5m - close_5m
    mecha_sup = high_5m - max(open_5m, close_5m)
    mecha_inf = min(open_5m, close_5m) - low_5m

    mercado_muerto = amplitud_caja < 55.0

    # Escudo Anti-Mecha / Anti-Sobreextensión
    dist_ema9_up = close_5m - ema9
    dist_ema9_down = ema9 - close_5m
    recorrido_up = close_5m - low_5m
    recorrido_down = high_5m - close_5m

    sobreextendido_up = (dist_ema9_up > 80.0) or (recorrido_up > 115.0)
    sobreextendido_down = (dist_ema9_down > 80.0) or (recorrido_down > 115.0)

    # Validación real del libro de órdenes (sin muros contrarios)
    libro_ok_up = imbalance >= 32.0
    libro_fuerte_up = imbalance >= 42.0
    libro_ok_down = asks_pct >= 32.0
    libro_fuerte_down = asks_pct >= 42.0

    flujo_up = (
        cuerpo_up >= 11.0 and delta_actual > 1.0 and vol_activo
        and mecha_sup <= cuerpo_up * 0.45 and not sobreextendido_up and libro_ok_up
    )
    flujo_down = (
        cuerpo_down >= 11.0 and delta_actual < -1.0 and vol_activo
        and mecha_inf <= cuerpo_down * 0.45 and not sobreextendido_down and libro_ok_down
    )

    zona_techo = techo_caja - max(18.0, amplitud_caja * 0.14)
    zona_piso = piso_caja + max(18.0, amplitud_caja * 0.14)

    toco_piso_caja = low_5m <= zona_piso or low_prev <= zona_piso
    toco_techo_caja = high_5m >= zona_techo or high_prev >= zona_techo

    rompio_techo_caja = close_5m > techo_caja + 6.0
    rompio_piso_caja = close_5m < piso_caja - 6.0

    emas_alcistas = close_5m > ema9 and ema9 >= ema21
    emas_bajistas = close_5m < ema9 and ema9 <= ema21
    tendencia_15m_up = close_5m > ema21_15m
    tendencia_15m_down = close_5m < ema21_15m

    senal_up, modo_up, calidad_up = False, "", ""
    if not mercado_muerto and flujo_up:
        if rompio_techo_caja:
            senal_up = True
            modo_up = "Ruptura Techo Caja + S/R" if rompio_res_sr else "Ruptura Techo Caja Estructural"
            es_conf = emas_alcistas and tendencia_15m_up and libro_fuerte_up and (delta_actual >= 2.2 or rompio_res_sr)
            calidad_up = "CONFIABLE" if es_conf else "ALTO RIESGO"
        elif (toco_piso_caja or cerca_sup_sr) and close_5m > piso_caja + 6.0 and close_5m > ema9:
            senal_up = True
            modo_up = "Rebote en Soporte S/R + Caja" if cerca_sup_sr else "Absorción / Giro en Piso Caja"
            es_conf = tendencia_15m_up and libro_fuerte_up and delta_actual >= 2.0
            calidad_up = "CONFIABLE" if es_conf else "ALTO RIESGO"
        elif close_5m > high_prev + 4.0 and (techo_caja - close_5m) >= 22.0 and emas_alcistas:
            senal_up = True
            modo_up = "Ruptura Resistencia S/R en Caja" if rompio_res_sr else "Continuación Alcista en Caja"
            es_conf = (ema21 > ema50 or rompio_res_sr) and tendencia_15m_up and libro_fuerte_up and delta_actual >= 2.3
            calidad_up = "CONFIABLE" if es_conf else "ALTO RIESGO"

    senal_down, modo_down, calidad_down = False, "", ""
    if not mercado_muerto and flujo_down:
        if rompio_piso_caja:
            senal_down = True
            modo_down = "Ruptura Piso Caja + S/R" if rompio_sup_sr else "Ruptura Piso Caja Estructural"
            es_conf = emas_bajistas and tendencia_15m_down and libro_fuerte_down and (delta_actual <= -2.2 or rompio_sup_sr)
            calidad_down = "CONFIABLE" if es_conf else "ALTO RIESGO"
        elif (toco_techo_caja or cerca_res_sr) and close_5m < techo_caja - 6.0 and close_5m < ema9:
            senal_down = True
            modo_down = "Rechazo en Resistencia S/R + Caja" if cerca_res_sr else "Rechazo / Giro en Techo Caja"
            es_conf = tendencia_15m_down and libro_fuerte_down and delta_actual <= -2.0
            calidad_down = "CONFIABLE" if es_conf else "ALTO RIESGO"
        elif close_5m < low_prev - 4.0 and (close_5m - piso_caja) >= 22.0 and emas_bajistas:
            senal_down = True
            modo_down = "Ruptura Soporte S/R en Caja" if rompio_sup_sr else "Continuación Bajista en Caja"
            es_conf = (ema21 < ema50 or rompio_sup_sr) and tendencia_15m_down and libro_fuerte_down and delta_actual <= -2.3
            calidad_down = "CONFIABLE" if es_conf else "ALTO RIESGO"

    radar_msg = ""
    if not mercado_muerto:
        if high_5m >= zona_techo and close_5m <= techo_caja + 10.0:
            radar_msg = f"BTC en Zona Confirmación Patrón ({techo_caja}) | Precio: {round(close_5m, 2)}"
        elif low_5m <= zona_piso and close_5m >= piso_caja - 10.0:
            radar_msg = f"BTC en Zona Invalidación Patrón ({piso_caja}) | Precio: {round(close_5m, 2)}"
        elif cerca_res_sr:
            radar_msg = f"BTC tocando Resistencia Fractal S/R ({res_sr[-1]['precio']}) | Precio: {round(close_5m, 2)}"
        elif cerca_sup_sr:
            radar_msg = f"BTC tocando Soporte Fractal S/R ({sup_sr[-1]['precio']}) | Precio: {round(close_5m, 2)}"

    datos_caja = {
        "techo_caja": techo_caja,
        "piso_caja": piso_caja,
        "amplitud_caja": amplitud_caja,
        "t_inicio_caja": t_inicio_caja,
        "imbalance": imbalance,
        "mercado_muerto": mercado_muerto,
        "sobreextendido": sobreextendido_up or sobreextendido_down,
        "radar_msg": radar_msg,
        "res_sr": res_sr,
        "sup_sr": sup_sr
    }
    return senal_up, modo_up, calidad_up, senal_down, modo_down, calidad_down, datos_caja
def obtener_datos_binance(tf="5m"):
    r1 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "1m", "limit": 30}, timeout=5).json()
    r5 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "5m", "limit": 70}, timeout=5).json()
    r15 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "15m", "limit": 45}, timeout=5).json()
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
    ema21_actual = round(calcular_ema(cierres_5m, 21)[-1], 2)
    ema50_actual = round(calcular_ema(cierres_5m, 50)[-1], 2)

    cierres_15m = [float(x[4]) for x in r15]
    ema21_15m = round(calcular_ema(cierres_15m, 21)[-1], 2)

    senal_up, modo_up, cal_up, senal_down, modo_down, cal_down, caja = evaluar_sistema_hibrido(
        r5, depth, delta_actual, ema9_actual, ema21_actual, ema50_actual, ema21_15m
    )

    ESTADO["confirmacion"] = caja["techo_caja"]
    ESTADO["invalidacion"] = caja["piso_caja"]

    en_ventana_optima = 65 <= restante_seg <= 280
    en_pausa = ESTADO["pausa_manual"] or (ahora_seg < ESTADO["pausa_hasta"])

    dir_15m = "Alcista" if close_5m > ema21_15m else "Bajista"
    preaviso = f"Caja 18v: {caja['piso_caja']} - {caja['techo_caja']} | Brújula 15M: {dir_15m} ({ema21_15m})"
    if en_pausa:
        if ESTADO["pausa_manual"]:
            ESTADO["senal"] = "⏸️ BOT PAUSADO DESDE TELEGRAM (/activar)"
            ESTADO["detalle"] = "Envía /activar en Telegram para reanudar alertas."
            preaviso = "🛑 Pausado manualmente por el usuario."
        else:
            min_rest = max(1, (ESTADO["pausa_hasta"] - ahora_seg) // 60)
            ESTADO["senal"] = f"⏸️ ESCUDO ANTI-RACHA ACTIVO ({min_rest} MIN)"
            ESTADO["detalle"] = "Pausa automática tras 2 Loss seguidos."
            preaviso = f"🛡️ Reactivación automática en {min_rest} minutos."
    elif caja["mercado_muerto"]:
        ESTADO["senal"] = "😴 MERCADO SIN VOLUMEN (CAJA ESTRECHA)"
        ESTADO["detalle"] = f"Amplitud actual {caja['amplitud_caja']} USD (< 55 USD). Esperando volatilidad."
        preaviso = "⚠️ Rango demasiado plano. Protegiendo contra trampas laterales."
    elif ESTADO["tipo"] == "neutro":
        if caja["radar_msg"] and restante_seg >= 145 and not ESTADO["radar_enviado"] and not (senal_up or senal_down):
            with LOCK_TG:
                if not ESTADO["radar_enviado"] and ESTADO["tipo"] == "neutro":
                    ESTADO["radar_enviado"] = True
                    msg_radar = (
                        f"📡👀 RADAR DE ZONA • PREPÁRATE 👀📡\n"
                        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"📍 {caja['radar_msg']}\n"
                        f"⚡ Vigila ruptura o rechazo en TradingView"
                    )
                    registrar_aviso(
                        "Radar de Zona",
                        "neutro",
                        "📡 RADAR DE ZONA • PREPÁRATE",
                        caja["radar_msg"],
                        msg_tg=msg_radar,
                        clave_unica=f"radar_{open_time_ms}"
                    )

        if en_ventana_optima and caja["sobreextendido"]:
            ESTADO["senal"] = "🚫 VELA SOBREEXTENDIDA (NO PERSEGUIR)"
            ESTADO["detalle"] = f"Precio alejado >80 USD de EMA 9 ({ema9_actual}). Escudo anti-mecha activo."
            preaviso = "🛡️ Mechazo detectado. Bloqueando entrada tardía."
        elif en_ventana_optima and (senal_up or senal_down):
            with LOCK_TG:
                if ESTADO["tipo"] == "neutro" and not ESTADO["telegram_enviado"]:
                    es_up = bool(senal_up)
                    modo = modo_up if es_up else modo_down
                    calidad = cal_up if es_up else cal_down
                    dir_txt = "UP" if es_up else "DOWN"
                    ESTADO["tipo"] = "up" if es_up else "down"
                    ESTADO["calidad"] = calidad
                    ESTADO["modo"] = modo
                    ESTADO["entrada"] = round(close_5m, 2)
                    ESTADO["senal"] = f"{'💎' if calidad == 'CONFIABLE' else '⚠️'} ENTRADA {dir_txt} • {calidad}"
                    ESTADO["detalle"] = f"{modo} | Delta {delta_actual} | 15M {dir_15m}"
                    ESTADO["telegram_enviado"] = True
                    ESTADO["marcadores"].append({
                        "time": open_time_ms // 1000,
                        "position": "belowBar" if es_up else "aboveBar",
                        "color": "#3fb950" if es_up else "#ff7b72",
                        "shape": "arrowUp" if es_up else "arrowDown",
                        "text": f"{dir_txt} ({'OK' if calidad == 'CONFIABLE' else 'AR'})"
                    })
                    ESTADO["marcadores"] = ESTADO["marcadores"][-25:]

                    info_libro = f"Bids: {caja['imbalance']}%" if es_up else f"Asks: {round(100 - caja['imbalance'], 1)}%"
                    if calidad == "CONFIABLE":
                        encabezado = f"🟢🟢 SEÑAL CONFIABLE • ENTRADA {dir_txt} 🟢🟢" if es_up else f"🔴🔴 SEÑAL CONFIABLE • ENTRADA {dir_txt} 🔴🔴"
                        etiqueta_cal = f"💎 Calidad: ALTA CONFIANZA (5M + S/R + Brújula 15M {dir_15m})"
                    else:
                        encabezado = f"🟠⚠️ OPERACIÓN DE ALTO RIESGO • ENTRADA {dir_txt} ⚠️🟠"
                        etiqueta_cal = f"🔥 Calidad: ALTO RIESGO (Contra 15M {dir_15m} o Libro moderado)"

                    msg_entrada = (
                        f"{encabezado}\n"
                        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"{etiqueta_cal}\n"
                        f"🧩 Patrón: {modo}\n"
                        f"🎯 Entrada: {ESTADO['entrada']}\n"
                        f"✅ Confirmación Patrón: {caja['techo_caja']}\n"
                        f"🛑 Invalidación Patrón: {caja['piso_caja']}\n"
                        f"📊 Flujo: Delta {delta_actual} BTC | {info_libro}"
                    )

                    registrar_aviso(
                        f"Señal {calidad} • {modo}",
                        "up" if es_up else "down",
                        f"{'💎 SEÑAL CONFIABLE' if calidad == 'CONFIABLE' else '⚠️ ALTO RIESGO'} • {dir_txt} @ {ESTADO['entrada']}",
                        f"{modo} | Conf: {caja['techo_caja']} | Inval: {caja['piso_caja']}",
                        msg_tg=msg_entrada,
                        clave_unica=f"entrada_{open_time_ms}"
                    )
        else:
            if restante_seg > 280:
                ESTADO["senal"] = "OBSERVANDO ARRANQUE (05:00 - 04:40)"
                ESTADO["detalle"] = "Midiendo primeros 20s de la vela..."
            elif en_ventana_optima:
                ESTADO["senal"] = "VENTANA ACTIVA (04:40 - 01:05)"
                ESTADO["detalle"] = f"Conf. Patrón: {caja['techo_caja']} | Inval. Patrón: {caja['piso_caja']}"
                if caja["radar_msg"]:
                    preaviso = f"📡 RADAR: {caja['radar_msg']}"
            else:
                ESTADO["senal"] = "VENTANA CERRADA • ESPERANDO NUEVA VELA"
                ESTADO["detalle"] = "Último 01:05 protegido contra entradas tardías."
    else:
        preaviso = f"🔒 SEÑAL FIJADA ({ESTADO['calidad']} • {ESTADO['modo']}). Antiduplicado activo."
        if ESTADO["tipo"] == "up" and not ESTADO["retroceso_avisado"] and close_5m < ema9_actual and delta_actual < -1.5:
            ESTADO["retroceso_avisado"] = True
            msg_ret = (
                f"🔄⚡ RETROCESO VIGILADO A LA BAJA ⚡🔄\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📉 Pullback detectado bajo EMA 9 ({ema9_actual})\n"
                f"💵 Precio: {round(close_5m, 2)} | Delta: {delta_actual} BTC\n"
                f"🛡️ Vigila si absorbe y retoma el impulso alcista"
            )
            registrar_aviso(
                "Retroceso Vigilado",
                "down",
                "🔄 RETROCESO VIGILADO A LA BAJA",
                f"Precio ({round(close_5m, 2)}) cruzó bajo EMA 9 ({ema9_actual})",
                msg_tg=msg_ret,
                clave_unica=f"retro_{open_time_ms}"
            )
        elif ESTADO["tipo"] == "down" and not ESTADO["retroceso_avisado"] and close_5m > ema9_actual and delta_actual > 1.5:
            ESTADO["retroceso_avisado"] = True
            msg_ret = (
                f"🔄⚡ RETROCESO VIGILADO AL ALZA ⚡🔄\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📈 Pullback detectado sobre EMA 9 ({ema9_actual})\n"
                f"💵 Precio: {round(close_5m, 2)} | Delta: +{delta_actual} BTC\n"
                f"🛡️ Vigila si rechaza y retoma la caída"
            )
            registrar_aviso(
                "Retroceso Vigilado",
                "up",
                "🔄 RETROCESO VIGILADO AL ALZA",
                f"Precio ({round(close_5m, 2)}) cruzó sobre EMA 9 ({ema9_actual})",
                msg_tg=msg_ret,
                clave_unica=f"retro_{open_time_ms}"
            )

    serie_raw = r15 if tf == "15m" else (r1 if tf == "1m" else r5)
    velas, deltas, cierres_tf = [], [], []
    for k in serie_raw:
        t_sec = int(k[0]) // 1000
        o, h, l, c = float(k[1]), float(k[2]), float(k[3]), float(k[4])
        d_val = round(float(k[9]) - (float(k[5]) - float(k[9])), 2)
        velas.append({"time": t_sec, "open": o, "high": h, "low": l, "close": c})
        deltas.append({"time": t_sec, "value": d_val, "color": "rgba(63, 185, 80, 0.75)" if d_val >= 0 else "rgba(248, 81, 73, 0.75)"})
        cierres_tf.append(c)

    emas9_tf = calcular_ema(cierres_tf, 9)
    emas21_tf = calcular_ema(cierres_tf, 21)
    emas50_tf = calcular_ema(cierres_tf, 50)
    ema9_serie = [{"time": velas[i]["time"], "value": round(emas9_tf[i], 2)} for i in range(len(velas))]
    ema21_serie = [{"time": velas[i]["time"], "value": round(emas21_tf[i], 2)} for i in range(len(velas))]
    ema50_serie = [{"time": velas[i]["time"], "value": round(emas50_tf[i], 2)} for i in range(len(velas))]

    return {
        "precio": round(close_5m, 2), "open_5m": round(open_5m, 2), "reloj": reloj_str,
        "en_ventana": en_ventana_optima, "delta": delta_actual, "imbalance": caja["imbalance"],
        "ema9": ema9_actual, "ema21": ema21_actual, "ema50": ema50_actual,
        "techo_caja": caja["techo_caja"], "piso_caja": caja["piso_caja"], "t_inicio_caja": caja["t_inicio_caja"],
        "res_sr": caja["res_sr"], "sup_sr": caja["sup_sr"],
        "senal": ESTADO["senal"], "tipo": ESTADO["tipo"], "calidad": ESTADO["calidad"],
        "confirmacion": ESTADO["confirmacion"], "invalidacion": ESTADO["invalidacion"], "entrada": ESTADO["entrada"],
        "detalle": ESTADO["detalle"], "preaviso": preaviso, "avisos": ESTADO["avisos"],
        "velas": velas, "ema9_serie": ema9_serie, "ema21_serie": ema21_serie, "ema50_serie": ema50_serie,
        "deltas": deltas, "marcadores": ESTADO["marcadores"],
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
  .toolbar { display:flex; justify-content:space-between; align-items:center; gap:5px; margin-bottom:8px; flex-wrap:wrap; }
  .btn { background:#1e222d; color:#d1d4dc; border:1px solid #363a45; padding:5px 8px; border-radius:6px; font-size:11px; font-weight:600; cursor:pointer; }
  .btn.active { background:#2962ff; color:#fff; border-color:#2962ff; }
  .btn-sr.active { background:#0284c7; color:#fff; border-color:#38bdf8; }
  .btn-tg { background:#1b4332; color:#52b788; border-color:#2d6a4f; }
  #chart-wrap { width:100%; height:310px; border-radius:8px; overflow:hidden; position:relative; }
  #delta-wrap { width:100%; height:95px; border-radius:8px; overflow:hidden; margin-top:4px; border-top:1px solid #2a2e39; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .box { background:#0d1117; padding:9px; border-radius:8px; border:1px solid #21262d; }
  .aviso-item { background:#0d1117; border:1px solid #21262d; border-left:3px solid #e3b341; padding:8px 10px; border-radius:6px; margin-top:6px; font-size:12px; }
  .aviso-up { border-left-color:#3fb950; }
  .aviso-down { border-left-color:#ff7b72; }
</style>
</head>"""
HTML_PANEL_BODY = """
<body>
  <div class="header">
    <div><span class="badge">AM PRO</span> <strong>ARRAIZ • MOISÉS PRO</strong></div>
    <div><div id="reloj" class="reloj">05:00</div><div id="winTag" class="win-tag">VENTANA 04:40 - 01:05</div></div>
  </div>
  <div class="card precio-row">
    <div><div class="lbl">BTCUSDT.P EN VIVO</div><div id="precio" class="precio">--</div></div>
    <div style="text-align:center;"><div class="lbl">EMAs 9 / 21</div><div id="ema9" class="val" style="color:#f39c12;">--</div></div>
    <div style="text-align:right;"><div class="lbl">APERTURA 5M</div><div id="open5m" class="val">--</div></div>
  </div>
  <div id="senalCard" class="card senal-box neutro">
    <div id="senalTxt">CONECTANDO MOTOR...</div>
    <div id="detalleTxt" style="font-size:12px; font-weight:400; margin-top:5px; color:#c9d1d9;">--</div>
  </div>
  <div class="preaviso-card">
    <div class="lbl" style="color:#e3b341; font-weight:700;">ESTRUCTURA CAJA + FRACTALES S/R + BRÚJULA 15M</div>
    <div id="preavisoTxt" style="margin-top:3px; color:#d1d4dc;">Analizando estructura en vivo...</div>
  </div>
  <div class="card">
    <div class="toolbar">
      <div style="display:flex; gap:4px; flex-wrap:wrap;">
        <button id="btn1m" class="btn" onclick="cambiarTF('1m')">1M</button>
        <button id="btn5m" class="btn active" onclick="cambiarTF('5m')">5M</button>
        <button id="btn15m" class="btn" onclick="cambiarTF('15m')">15M</button>
        <button id="btnNiveles" class="btn active" onclick="toggleNiveles()">Caja Patrón</button>
        <button id="btnSR" class="btn btn-sr active" onclick="toggleSR()">S/R</button>
      </div>
      <div style="display:flex; gap:4px;">
        <button class="btn" onclick="centrarGrafico()">Centrar</button>
        <button class="btn btn-tg" onclick="probarTelegram()">TG</button>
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
let mostrarSR = true;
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
const ema9Series = chart.addLineSeries({ color: '#f39c12', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
const ema21Series = chart.addLineSeries({ color: '#38bdf8', lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
const ema50Series = chart.addLineSeries({ color: '#a855f7', lineWidth: 1, priceLineVisible: false, lastValueVisible: false });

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
function toggleSR() {
  mostrarSR = !mostrarSR;
  document.getElementById('btnSR').classList.toggle('active', mostrarSR);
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
  if (mostrarNiveles) {
    if (d.confirmacion) {
      lineasPrecio.push(candleSeries.createPriceLine({ price: d.confirmacion, color: '#e3b341', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Confirmación' }));
    }
    if (d.invalidacion) {
      lineasPrecio.push(candleSeries.createPriceLine({ price: d.invalidacion, color: '#ff7b72', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Invalidación' }));
    }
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
    document.getElementById('ema9').innerText = d.ema9.toFixed(1) + ' / ' + d.ema21.toFixed(1);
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
    const sCard = document.getElementById('senalCard');
    sCard.className = 'card senal-box ' + d.tipo;
    document.getElementById('senalTxt').innerText = d.senal;
    document.getElementById('detalleTxt').innerText = d.detalle;
    document.getElementById('preavisoTxt').innerText = d.preaviso;
    candleSeries.setData(d.velas);
    ema9Series.setData(d.ema9_serie);
    ema21Series.setData(d.ema21_serie);
    ema50Series.setData(d.ema50_serie);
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
</script>"""
HTML_PANEL_OVERLAYS = """
<style>
  #caja-estructural-box {
    position: absolute; display: none; pointer-events: none;
    border: 1.5px dashed #F1C40F; background: rgba(241, 196, 15, 0.08);
    box-sizing: border-box; z-index: 12; border-radius: 3px;
  }
  #sr-overlay-layer {
    position: absolute; inset: 0; pointer-events: none; z-index: 11; overflow: hidden;
  }
  .sr-ray {
    position: absolute; height: 0; border-top: 1.5px dashed; opacity: 0.85;
  }
  .sr-ray span {
    position: absolute; right: 4px; top: -13px; font-size: 9px; font-weight: 700;
    padding: 0 3px; border-radius: 2px; background: rgba(19, 23, 34, 0.85);
  }
</style>
<script>
(function() {
  const wrap = document.getElementById('chart-wrap');
  if (!wrap) return;
  const box = document.createElement('div');
  box.id = 'caja-estructural-box';
  wrap.appendChild(box);
  const srLayer = document.createElement('div');
  srLayer.id = 'sr-overlay-layer';
  wrap.appendChild(srLayer);

  let ultDatos = null;
  function renderOverlays() {
    if (!ultDatos || !ultDatos.velas || ultDatos.velas.length < 18) {
      box.style.display = 'none';
      srLayer.innerHTML = '';
      return;
    }
    if (mostrarNiveles) {
      const vIni = ultDatos.velas[ultDatos.velas.length - 18];
      const vFin = ultDatos.velas[ultDatos.velas.length - 1];
      const y1 = candleSeries.priceToCoordinate(ultDatos.techo_caja);
      const y2 = candleSeries.priceToCoordinate(ultDatos.piso_caja);
      const x1 = chart.timeScale().timeToCoordinate(vIni.time);
      const x2 = chart.timeScale().timeToCoordinate(vFin.time);
      if (y1 !== null && y2 !== null && x1 !== null && x2 !== null) {
        box.style.display = 'block';
        box.style.left = Math.min(x1, x2) + 'px';
        box.style.width = Math.max(20, Math.abs(x2 - x1)) + 'px';
        box.style.top = Math.min(y1, y2) + 'px';
        box.style.height = Math.max(10, Math.abs(y2 - y1)) + 'px';
      } else {
        box.style.display = 'none';
      }
    } else {
      box.style.display = 'none';
    }

    srLayer.innerHTML = '';
    if (mostrarSR && tfActual === '5m') {
      const vFin = ultDatos.velas[ultDatos.velas.length - 1];
      const xFin = chart.timeScale().timeToCoordinate(vFin.time);
      const xMax = xFin !== null ? xFin + 35 : wrap.clientWidth;
      (ultDatos.res_sr || []).forEach(r => {
        const y = candleSeries.priceToCoordinate(r.precio);
        const x0 = chart.timeScale().timeToCoordinate(r.time);
        if (y !== null && x0 !== null && xMax > x0) {
          const ray = document.createElement('div');
          ray.className = 'sr-ray';
          ray.style.top = y + 'px';
          ray.style.left = Math.max(0, x0) + 'px';
          ray.style.width = Math.max(15, xMax - Math.max(0, x0)) + 'px';
          ray.style.borderColor = '#38bdf8';
          ray.innerHTML = `<span style="color:#38bdf8;">R ${r.precio}</span>`;
          srLayer.appendChild(ray);
        }
      });
      (ultDatos.sup_sr || []).forEach(s => {
        const y = candleSeries.priceToCoordinate(s.precio);
        const x0 = chart.timeScale().timeToCoordinate(s.time);
        if (y !== null && x0 !== null && xMax > x0) {
          const ray = document.createElement('div');
          ray.className = 'sr-ray';
          ray.style.top = y + 'px';
          ray.style.left = Math.max(0, x0) + 'px';
          ray.style.width = Math.max(15, xMax - Math.max(0, x0)) + 'px';
          ray.style.borderColor = '#2dd4bf';
          ray.innerHTML = `<span style="color:#2dd4bf;">S ${s.precio}</span>`;
          srLayer.appendChild(ray);
        }
      });
    }
  }
  const origDibujar = dibujarLineas;
  dibujarLineas = function(d) {
    ultDatos = d;
    origDibujar(d);
    renderOverlays();
  };
  chart.timeScale().subscribeVisibleLogicalRangeChange(renderOverlays);
})();
</script>
</body>
</html>"""

HTML_PANEL = HTML_PANEL_HEAD + HTML_PANEL_BODY + HTML_PANEL_JS_1 + HTML_PANEL_JS_2 + HTML_PANEL_OVERLAYS
def escuchar_comandos_telegram():
    ultimo_id = 0
    while True:
        try:
            if TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
                resp = requests.get(
                    f"https://{TG_HOST}/bot{TELEGRAM_TOKEN}/getUpdates",
                    params={"offset": ultimo_id + 1, "timeout": 10},
                    timeout=15
                ).json()
                for upd in resp.get("result", []):
                    ultimo_id = upd["update_id"]
                    msg = upd.get("message", {})
                    chat_id = str(msg.get("chat", {}).get("id", ""))
                    texto = msg.get("text", "").strip().lower()
                    if chat_id != TELEGRAM_CHAT_ID:
                        continue
                    if texto == "/pausa":
                        ESTADO["pausa_manual"] = True
                        enviar_tg_directo("⏸️ BOT PAUSADO MANUALMENTE.\nEnvía /activar cuando quieras volver a recibir entradas.")
                    elif texto == "/activar":
                        ESTADO["pausa_manual"] = False
                        ESTADO["pausa_hasta"] = 0
                        enviar_tg_directo("▶️ BOT REACTIVADO Y VIGILANDO.\nEscaneando Caja + Fractales S/R + Brújula 15M.")
                    elif texto == "/estado":
                        verificar_reset_diario()
                        total = ESTADO["wins_hoy"] + ESTADO["loss_hoy"]
                        ef = round((ESTADO["wins_hoy"] / total) * 100, 1) if total > 0 else 0.0
                        estado_txt = "PAUSADO" if ESTADO["pausa_manual"] else "ACTIVO 24/7"
                        enviar_tg_directo(
                            f"📊 ESTADO • ARRAIZ MOISÉS PRO\n"
                            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"⚙️ Motor: {estado_txt}\n"
                            f"✅ Conf. Patrón: {ESTADO['confirmacion']}\n"
                            f"🛑 Inval. Patrón: {ESTADO['invalidacion']}\n"
                            f"🏆 Racha hoy: {ESTADO['wins_hoy']}W - {ESTADO['loss_hoy']}L ({ef}%)"
                        )
        except Exception:
            time.sleep(5)
        time.sleep(1)

def vigia_autonomo_24_7():
    while True:
        try:
            obtener_datos_binance("5m")
        except Exception:
            pass
        time.sleep(3)

threading.Thread(target=vigia_autonomo_24_7, daemon=True).start()
threading.Thread(target=escuchar_comandos_telegram, daemon=True).start()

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
    msg_prueba = (
        f"🟢🟢 CONEXIÓN TELEGRAM ACTIVA ✅ 🟢🟢\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💎 Sistema: Caja + S/R + Escudo Anti-Mecha + 15M\n"
        f"🛡️ Antiduplicado + Racha persistente activos\n"
        f"📲 Comandos disponibles: /estado | /pausa | /activar"
    )
    registrar_aviso("Prueba del sistema", "up", "CONEXIÓN TELEGRAM ACTIVA ✅", "Motor Blindado listo.", msg_tg=msg_prueba)
    return jsonify({"mensaje": "✅ Alerta de prueba enviada. Revisa tu Telegram."})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
