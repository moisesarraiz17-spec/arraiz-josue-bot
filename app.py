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
INICIO_SERVIDOR = time.time()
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
    "vela15_id": None,
    "tipo": "neutro",
    "tipo_15m": "neutro",
    "calidad": "",
    "score": 0,
    "regimen": "ANALIZANDO",
    "senal": "ESPERANDO ESTRUCTURA / VENTANA",
    "detalle": "Motores 5M + 15M (Consenso libre + Rango) activos...",
    "confirmacion": None,
    "invalidacion": None,
    "entrada": None,
    "entrada_time": None,
    "entrada_15m": None,
    "entrada_15m_time": None,
    "modo": "",
    "modo_15m": "",
    "score_15m": 0,
    "calidad_15m": "",
    "telegram_enviado": False,
    "telegram_15m_enviado": False,
    "radar_enviado": False,
    "ultimo_radar_ts": 0,
    "radar_activo": True,
    "retroceso_avisado": False,
    "pausa_manual": False,
    "pausa_hasta": 0,
    "loss_seguidos": 0,
    "ultimo_loss_dir": "",
    "saltar_vela_loss": False,
    "wins_hoy": W_INIT,
    "loss_hoy": L_INIT,
    "avisos": [],
    "marcadores": [],
    "marcadores_15m": []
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

def formato_uptime():
    seg = int(time.time() - INICIO_SERVIDOR)
    return f"{seg // 3600}h {(seg % 3600) // 60}m"

def verificar_reset_diario():
    hoy = fecha_ve()
    if ESTADO["fecha_racha"] != hoy:
        ESTADO["fecha_racha"] = hoy
        ESTADO["wins_hoy"] = 0
        ESTADO["loss_hoy"] = 0
        ESTADO["loss_seguidos"] = 0
        ESTADO["ultimo_loss_dir"] = ""
        ESTADO["saltar_vela_loss"] = False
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
        if len(data) > 160:
            claves = sorted(data.keys(), key=lambda k: data[k])[-100:]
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

def calcular_rsi(cierres, periodo=7):
    if len(cierres) <= periodo:
        return 50.0
    ganancias, perdidas = [], []
    for i in range(1, len(cierres)):
        dif = cierres[i] - cierres[i - 1]
        ganancias.append(max(0.0, dif))
        perdidas.append(max(0.0, -dif))
    avg_g = sum(ganancias[:periodo]) / periodo
    avg_p = sum(perdidas[:periodo]) / periodo
    for i in range(periodo, len(ganancias)):
        avg_g = (avg_g * (periodo - 1) + ganancias[i]) / periodo
        avg_p = (avg_p * (periodo - 1) + perdidas[i]) / periodo
    if avg_p == 0:
        return 100.0
    return round(100.0 - (100.0 / (1.0 + (avg_g / avg_p))), 1)

def calcular_adx(r_klines, periodo=14):
    if len(r_klines) < periodo * 2:
        return 20.0
    tr_list, plus_dm, minus_dm = [], [], []
    for i in range(1, len(r_klines)):
        h, l = float(r_klines[i][2]), float(r_klines[i][3])
        prev_h, prev_l, prev_c = float(r_klines[i - 1][2]), float(r_klines[i - 1][3]), float(r_klines[i - 1][4])
        tr_list.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
        up_move, down_move = h - prev_h, prev_l - l
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)
    atr, p_smooth, m_smooth = sum(tr_list[:periodo]), sum(plus_dm[:periodo]), sum(minus_dm[:periodo])
    dx_list = []
    for i in range(periodo, len(tr_list)):
        atr = atr - (atr / periodo) + tr_list[i]
        p_smooth = p_smooth - (p_smooth / periodo) + plus_dm[i]
        m_smooth = m_smooth - (m_smooth / periodo) + minus_dm[i]
        if atr > 0:
            p_di, m_di = 100.0 * (p_smooth / atr), 100.0 * (m_smooth / atr)
            suma = p_di + m_di
            dx_list.append(100.0 * abs(p_di - m_di) / suma if suma > 0 else 0.0)
    return round(sum(dx_list[-periodo:]) / min(len(dx_list), periodo), 1) if dx_list else 20.0
def cerrar_operacion_tf(etiqueta_tf, tipo_dir, precio_entrada, cierre_vela, modo, calidad, score, vela_id_cerrada, lista_marcadores):
    gano = (cierre_vela > precio_entrada) if tipo_dir == "up" else (cierre_vela < precio_entrada)
    dif_pts = round(abs(cierre_vela - precio_entrada), 2)
    if lista_marcadores:
        lista_marcadores[-1]["text"] += " ✅" if gano else " ❌"
    if gano:
        ESTADO["wins_hoy"] += 1
        ESTADO["loss_seguidos"] = 0
        ESTADO["ultimo_loss_dir"] = ""
        ESTADO["saltar_vela_loss"] = False
        encabezado_res = f"✅🟢💰 PROFIT CONFIRMADO ({etiqueta_tf}: +{dif_pts} USD) 💰🟢✅"
        res_corto = f"PROFIT (+{dif_pts} USD)"
    else:
        ESTADO["loss_hoy"] += 1
        ESTADO["loss_seguidos"] += 1
        if etiqueta_tf == "5M":
            ESTADO["ultimo_loss_dir"] = tipo_dir
            ESTADO["saltar_vela_loss"] = True
        encabezado_res = f"❌🔴🛑 LOSS CONFIRMADO ({etiqueta_tf}: -{dif_pts} USD) 🛑🔴❌"
        res_corto = f"LOSS (-{dif_pts} USD)"
    guardar_racha_disco(ESTADO["wins_hoy"], ESTADO["loss_hoy"])
    total_ops = ESTADO["wins_hoy"] + ESTADO["loss_hoy"]
    efectividad = round((ESTADO["wins_hoy"] / total_ops) * 100, 1) if total_ops > 0 else 0.0
    racha_str = f"{ESTADO['wins_hoy']}W y {ESTADO['loss_hoy']}L ({efectividad}%)"
    msg_cierre = (
        f"{encabezado_res}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 Entrada: {precio_entrada} ➡️ Cierre: {cierre_vela}\n"
        f"🧩 Motor: {modo} ({calidad} • {score}/100)\n"
        f"📊 Racha hoy: {racha_str}"
    )
    registrar_aviso(
        f"Cierre {etiqueta_tf}", "up" if gano else "down",
        f"{'✅🟢💰' if gano else '❌🔴🛑'} {etiqueta_tf}: {res_corto}",
        f"Entrada: {precio_entrada} -> Cierre: {cierre_vela} | Racha: {racha_str}",
        msg_tg=msg_cierre, clave_unica=f"cierre_{etiqueta_tf}_{vela_id_cerrada}"
    )
    if ESTADO["loss_seguidos"] >= 2:
        ESTADO["pausa_hasta"] = int(time.time()) + 1500
        ESTADO["loss_seguidos"] = 0
        registrar_aviso(
            "Escudo Anti-Racha", "neutro", "⏸️ PAUSA AUTOMÁTICA (25 MIN)",
            "2 Loss seguidos detectados. Protegiendo capital.",
            msg_tg="⏸️🛡️ ESCUDO ANTI-RACHA ACTIVADO (25 MIN)\n⚠️ 2 Loss seguidos detectados.",
            clave_unica=f"pausa_{etiqueta_tf}_{vela_id_cerrada}"
        )

def gestionar_cambio_vela(open_time_ms, r5, open_15_ms, r15):
    verificar_reset_diario()
    with LOCK_TG:
        if ESTADO["vela_id"] != open_time_ms:
            estaba_en_loss = ESTADO["saltar_vela_loss"]
            ESTADO["saltar_vela_loss"] = False
            if ESTADO["vela_id"] is not None and ESTADO["tipo"] in ("up", "down") and ESTADO["entrada"] is not None:
                cerrar_operacion_tf(
                    "5M", ESTADO["tipo"], ESTADO["entrada"], float(r5[-2][4]),
                    ESTADO["modo"], ESTADO["calidad"], ESTADO["score"], ESTADO["vela_id"], ESTADO["marcadores"]
                )
            elif not estaba_en_loss:
                ESTADO["ultimo_loss_dir"] = ""
            ESTADO["vela_id"] = open_time_ms
            ESTADO["tipo"] = "neutro"
            ESTADO["calidad"] = ""
            ESTADO["score"] = 0
            ESTADO["entrada"] = None
            ESTADO["entrada_time"] = None
            ESTADO["modo"] = ""
            ESTADO["telegram_enviado"] = False
            ESTADO["radar_enviado"] = False
            ESTADO["retroceso_avisado"] = False
        if ESTADO["vela15_id"] != open_15_ms:
            if ESTADO["vela15_id"] is not None and ESTADO["tipo_15m"] in ("up", "down") and ESTADO["entrada_15m"] is not None:
                cerrar_operacion_tf(
                    "15M", ESTADO["tipo_15m"], ESTADO["entrada_15m"], float(r15[-2][4]),
                    ESTADO["modo_15m"], ESTADO["calidad_15m"], ESTADO["score_15m"], ESTADO["vela15_id"], ESTADO["marcadores_15m"]
                )
            ESTADO["vela15_id"] = open_15_ms
            ESTADO["tipo_15m"] = "neutro"
            ESTADO["calidad_15m"] = ""
            ESTADO["score_15m"] = 0
            ESTADO["entrada_15m"] = None
            ESTADO["entrada_15m_time"] = None
            ESTADO["modo_15m"] = ""
            ESTADO["telegram_15m_enviado"] = False
def detectar_sr_fractales(r_klines):
    velas = r_klines[:-1]
    n = len(velas)
    resistencias, soportes = [], []
    for i in range(2, n - 2):
        h, l = float(velas[i][2]), float(velas[i][3])
        t_sec = int(velas[i][0]) // 1000
        if h >= float(velas[i-1][2]) and h >= float(velas[i-2][2]) and h >= float(velas[i+1][2]) and h >= float(velas[i+2][2]):
            if not any(abs(h - r["precio"]) < 25.0 for r in resistencias):
                resistencias.append({"precio": round(h, 2), "time": t_sec})
        if l <= float(velas[i-1][3]) and l <= float(velas[i-2][3]) and l <= float(velas[i+1][3]) and l <= float(velas[i+2][3]):
            if not any(abs(l - s["precio"]) < 25.0 for s in soportes):
                soportes.append({"precio": round(l, 2), "time": t_sec})
    return resistencias[-4:], soportes[-4:]

def evaluar_motor_sistematico(r_klines, depth, delta_actual, ema9, ema21, ema50, ema21_15m, adx, rsi7, etiqueta_tf="5M"):
    v_actual, v_prev = r_klines[-1], r_klines[-2]
    open_v, high_v, low_v, close_v = float(v_actual[1]), float(v_actual[2]), float(v_actual[3]), float(v_actual[4])
    vol_actual = float(v_actual[5])
    high_prev, low_prev = float(v_prev[2]), float(v_prev[3])

    res_sr, sup_sr = detectar_sr_fractales(r_klines)
    cerca_sup_sr = any(abs(low_v - s["precio"]) <= 42.0 or abs(low_prev - s["precio"]) <= 42.0 for s in sup_sr)
    cerca_res_sr = any(abs(high_v - r["precio"]) <= 42.0 or abs(high_prev - r["precio"]) <= 42.0 for r in res_sr)
    rompio_res_sr = any(open_v <= r["precio"] and close_v > r["precio"] + 4.0 for r in res_sr)
    rompio_sup_sr = any(open_v >= s["precio"] and close_v < s["precio"] - 4.0 for s in sup_sr)
    ventana_caja = r_klines[-19:-1]
    techo_caja = round(max(float(x[2]) for x in ventana_caja), 2)
    piso_caja = round(min(float(x[3]) for x in ventana_caja), 2)
    amplitud_caja = round(techo_caja - piso_caja, 2)
    t_inicio_caja = int(ventana_caja[0][0]) // 1000

    vols_previos = [float(x[5]) for x in r_klines[-11:-1]]
    vol_promedio = sum(vols_previos) / len(vols_previos) if vols_previos else vol_actual
    vol_ratio = round(vol_actual / vol_promedio, 2) if vol_promedio > 0 else 1.0
    vol_activo = vol_ratio >= 0.35

    bids_vol = sum(float(b[1]) for b in depth.get("bids", []))
    asks_vol = sum(float(a[1]) for a in depth.get("asks", []))
    imbalance = round((bids_vol / (bids_vol + asks_vol)) * 100, 1) if (bids_vol + asks_vol) > 0 else 50.0
    asks_pct = round(100.0 - imbalance, 1)
    cuerpo_up, cuerpo_down = close_v - open_v, open_v - close_v
    mecha_sup = high_v - max(open_v, close_v)
    mecha_inf = min(open_v, close_v) - low_v

    mercado_muerto = amplitud_caja < 38.0
    regimen = "TENDENCIA" if adx >= 22.0 else "RANGO / LATERAL"
    sobreextendido_up = ((close_v - ema9) > 105.0) or ((close_v - low_v) > 145.0)
    sobreextendido_down = ((ema9 - close_v) > 105.0) or ((high_v - close_v) > 145.0)

    flujo_up = (
        cuerpo_up >= 4.5 and delta_actual > 0.25 and vol_activo
        and mecha_sup <= max(10.0, cuerpo_up * 0.80) and not sobreextendido_up and imbalance >= 25.0
    )
    flujo_down = (
        cuerpo_down >= 4.5 and delta_actual < -0.25 and vol_activo
        and mecha_inf <= max(10.0, cuerpo_down * 0.80) and not sobreextendido_down and asks_pct >= 25.0
    )
    zona_techo = techo_caja - max(32.0, amplitud_caja * 0.22)
    zona_piso = piso_caja + max(32.0, amplitud_caja * 0.22)
    toco_piso_caja = low_v <= zona_piso or low_prev <= zona_piso
    toco_techo_caja = high_v >= zona_techo or high_prev >= zona_techo
    rompio_techo_caja = close_v > techo_caja + 4.0
    rompio_piso_caja = close_v < piso_caja - 4.0

    emas_alcistas = close_v > ema9 and ema9 >= ema21
    emas_bajistas = close_v < ema9 and ema9 <= ema21
    tendencia_15m_up = close_v > ema21_15m
    tendencia_15m_down = close_v < ema21_15m
    pullback_up = emas_alcistas and (low_v <= ema9 + 28.0 or low_prev <= ema21 + 20.0) and close_v > open_v
    pullback_down = emas_bajistas and (high_v >= ema9 - 28.0 or high_prev >= ema21 - 20.0) and close_v < open_v

    def calcular_puntaje_up(es_ruptura, es_giro):
        pts = 45
        if tendencia_15m_up: pts += 15
        if emas_alcistas: pts += 10
        if imbalance >= 45.0: pts += 10
        elif imbalance >= 36.0: pts += 5
        if delta_actual >= 2.5: pts += 10
        elif delta_actual >= 1.0: pts += 5
        if (es_ruptura and vol_ratio >= 0.80) or (es_giro and rsi7 <= 48.0) or (adx >= 22.0):
            pts += 10
        return max(0, min(100, pts))

    def calcular_puntaje_down(es_ruptura, es_giro):
        pts = 45
        if tendencia_15m_down: pts += 15
        if emas_bajistas: pts += 10
        if asks_pct >= 45.0: pts += 10
        elif asks_pct >= 36.0: pts += 5
        if delta_actual <= -2.5: pts += 10
        elif delta_actual <= -1.0: pts += 5
        if (es_ruptura and vol_ratio >= 0.80) or (es_giro and rsi7 >= 52.0) or (adx >= 22.0):
            pts += 10
        return max(0, min(100, pts))
    votos_up = int(toco_piso_caja or cerca_sup_sr or rompio_res_sr or rompio_techo_caja) + int(tendencia_15m_up or emas_alcistas) + int(delta_actual >= 0.8 and imbalance >= 38.0)
    votos_dn = int(toco_techo_caja or cerca_res_sr or rompio_sup_sr or rompio_piso_caja) + int(tendencia_15m_down or emas_bajistas) + int(delta_actual <= -0.8 and asks_pct >= 38.0)

    senal_up, modo_up, cal_up, score_up = False, "", "", 0
    if not mercado_muerto and flujo_up and votos_up >= 1:
        if rompio_techo_caja or rompio_res_sr:
            senal_up, modo_up = True, f"M1 • Ruptura Expansión {etiqueta_tf}"
            score_up = calcular_puntaje_up(True, False)
        elif adx >= 20.0 and pullback_up:
            senal_up, modo_up = True, f"M2 • Pullback Tendencia {etiqueta_tf} (ADX {adx})"
            score_up = calcular_puntaje_up(False, False)
        elif (toco_piso_caja or cerca_sup_sr) and close_v > piso_caja + 1.5 and rsi7 <= 68.0:
            senal_up, modo_up = True, f"M3 • Reversión en Soporte {etiqueta_tf} (RSI7 {rsi7})"
            score_up = calcular_puntaje_up(False, True)
        if senal_up:
            cal_up = "CONFIABLE" if score_up >= 75 else "ALTO RIESGO"

    senal_down, modo_down, cal_down, score_down = False, "", "", 0
    if not mercado_muerto and flujo_down and votos_dn >= 1:
        if rompio_piso_caja or rompio_sup_sr:
            senal_down, modo_down = True, f"M1 • Ruptura Expansión {etiqueta_tf}"
            score_down = calcular_puntaje_down(True, False)
        elif adx >= 20.0 and pullback_down:
            senal_down, modo_down = True, f"M2 • Pullback Tendencia {etiqueta_tf} (ADX {adx})"
            score_down = calcular_puntaje_down(False, False)
        elif (toco_techo_caja or cerca_res_sr) and close_v < techo_caja - 1.5 and rsi7 >= 32.0:
            senal_down, modo_down = True, f"M3 • Reversión en Resistencia {etiqueta_tf} (RSI7 {rsi7})"
            score_down = calcular_puntaje_down(False, True)
        if senal_down:
            cal_down = "CONFIABLE" if score_down >= 75 else "ALTO RIESGO"

    acercamiento_msg = ""
    if not mercado_muerto:
        if high_v >= zona_techo and close_v <= techo_caja + 10.0:
            acercamiento_msg = f"Se acerca operación en {etiqueta_tf} cerca de {techo_caja} | Precio: {round(close_v, 2)}"
        elif low_v <= zona_piso and close_v >= piso_caja - 10.0:
            acercamiento_msg = f"Se acerca operación en {etiqueta_tf} cerca de {piso_caja} | Precio: {round(close_v, 2)}"
        elif cerca_res_sr:
            acercamiento_msg = f"Se acerca operación en {etiqueta_tf} en resistencia ({res_sr[-1]['precio']}) | Precio: {round(close_v, 2)}"
        elif cerca_sup_sr:
            acercamiento_msg = f"Se acerca operación en {etiqueta_tf} en soporte ({sup_sr[-1]['precio']}) | Precio: {round(close_v, 2)}"

    datos_meta = {
        "techo_caja": techo_caja, "piso_caja": piso_caja, "amplitud_caja": amplitud_caja,
        "t_inicio_caja": t_inicio_caja, "imbalance": imbalance, "mercado_muerto": mercado_muerto,
        "sobreextendido": sobreextendido_up or sobreextendido_down, "acercamiento_msg": acercamiento_msg,
        "res_sr": res_sr, "sup_sr": sup_sr, "regimen": regimen
    }
    return senal_up, modo_up, cal_up, score_up, senal_down, modo_down, cal_down, score_down, datos_meta
def obtener_datos_binance(tf="5m"):
    r1 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "1m", "limit": 30}, timeout=5).json()
    r5 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "5m", "limit": 70}, timeout=5).json()
    r15 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "15m", "limit": 65}, timeout=5).json()
    depth = requests.get(f"https://{BINANCE_HOST}/api/v3/depth", params={"symbol": SYMBOL, "limit": 20}, timeout=5).json()

    v_actual, v15_actual = r5[-1], r15[-1]
    open_time_ms, open_15_ms = int(v_actual[0]), int(v15_actual[0])
    open_5m, close_5m = float(v_actual[1]), float(v_actual[4])
    vol_total, vol_compra = float(v_actual[5]), float(v_actual[9])
    delta_actual = round(vol_compra - (vol_total - vol_compra), 2)
    delta_15m = round(float(v15_actual[9]) - (float(v15_actual[5]) - float(v15_actual[9])), 2)

    gestionar_cambio_vela(open_time_ms, r5, open_15_ms, r15)
    ahora_seg = int(time.time())
    restante_seg = max(0, 300 - max(0, ahora_seg - (open_time_ms // 1000)))
    restante_15_seg = max(0, 900 - max(0, ahora_seg - (open_15_ms // 1000)))
    reloj_str = f"{restante_seg // 60:02d}:{restante_seg % 60:02d}"

    cierres_5m = [float(x[4]) for x in r5]
    ema9_actual = round(calcular_ema(cierres_5m, 9)[-1], 2)
    ema21_actual = round(calcular_ema(cierres_5m, 21)[-1], 2)
    ema50_actual = round(calcular_ema(cierres_5m, 50)[-1], 2)
    rsi7_actual, adx_actual = calcular_rsi(cierres_5m, 7), calcular_adx(r5, 14)

    cierres_15m = [float(x[4]) for x in r15]
    ema9_15m = round(calcular_ema(cierres_15m, 9)[-1], 2)
    ema21_15m = round(calcular_ema(cierres_15m, 21)[-1], 2)
    ema50_15m = round(calcular_ema(cierres_15m, 50)[-1], 2)
    rsi7_15m, adx_15m = calcular_rsi(cierres_15m, 7), calcular_adx(r15, 14)

    s_up, m_up, c_up, sc_up, s_dn, m_dn, c_dn, sc_dn, meta = evaluar_motor_sistematico(
        r5, depth, delta_actual, ema9_actual, ema21_actual, ema50_actual, ema21_15m, adx_actual, rsi7_actual, "5M"
    )
    if ESTADO["ultimo_loss_dir"] == "up":
        s_up = False
    elif ESTADO["ultimo_loss_dir"] == "down":
        s_dn = False
    s15_up, m15_up, c15_up, sc15_up, s15_dn, m15_dn, c15_dn, sc15_dn, meta15 = evaluar_motor_sistematico(
        r15, depth, delta_15m, ema9_15m, ema21_15m, ema50_15m, ema21_15m, adx_15m, rsi7_15m, "15M"
    )
    ESTADO["confirmacion"], ESTADO["invalidacion"], ESTADO["regimen"] = meta["techo_caja"], meta["piso_caja"], meta["regimen"]
    en_ventana_optima = 65 <= restante_seg <= 280
    en_ventana_15m = 45 <= restante_15_seg <= 895
    en_pausa = ESTADO["pausa_manual"] or (ahora_seg < ESTADO["pausa_hasta"])
    dir_15m = "Alcista" if close_5m > ema21_15m else "Bajista"
    preaviso = f"Régimen 5M: {meta['regimen']} (ADX {adx_actual} | RSI7 {rsi7_actual}) | 15M: {dir_15m} (ADX {adx_15m})"
    if not en_pausa and not meta15["mercado_muerto"] and ESTADO["tipo_15m"] == "neutro" and en_ventana_15m and (s15_up or s15_dn):
        with LOCK_TG:
            if ESTADO["tipo_15m"] == "neutro" and not ESTADO["telegram_15m_enviado"]:
                es_up15 = bool(s15_up)
                dir15 = "UP" if es_up15 else "DOWN"
                ESTADO["tipo_15m"] = "up" if es_up15 else "down"
                ESTADO["calidad_15m"] = c15_up if es_up15 else c15_dn
                ESTADO["score_15m"] = sc15_up if es_up15 else sc15_dn
                ESTADO["modo_15m"] = m15_up if es_up15 else m15_dn
                ESTADO["entrada_15m"] = round(close_5m, 2)
                ESTADO["entrada_15m_time"] = open_15_ms // 1000
                ESTADO["telegram_15m_enviado"] = True
                ESTADO["marcadores_15m"].append({
                    "time": open_15_ms // 1000,
                    "position": "belowBar" if es_up15 else "aboveBar",
                    "color": "#ffffff",
                    "shape": "arrowUp" if es_up15 else "arrowDown",
                    "text": f"15M {dir15} {ESTADO['score_15m']}%"
                })
                ESTADO["marcadores_15m"] = ESTADO["marcadores_15m"][-25:]
                msg_15 = (
                    f"⚪🚀 ENTRADA 15M ({ESTADO['calidad_15m']}) • {dir15} 🚀⚪\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"💎 Puntaje: {ESTADO['score_15m']}/100 | ADX 15M: {adx_15m} | RSI7: {rsi7_15m}\n"
                    f"🧩 Motor: {ESTADO['modo_15m']}\n🎯 Entrada: {ESTADO['entrada_15m']}\n"
                    f"✅ Conf: {meta15['techo_caja']} | 🛑 Inval: {meta15['piso_caja']}"
                )
                registrar_aviso(
                    f"Señal 15M {ESTADO['calidad_15m']}", "up" if es_up15 else "down",
                    f"15M • {dir15} @ {ESTADO['entrada_15m']} ({ESTADO['score_15m']}/100)",
                    f"{ESTADO['modo_15m']} | ADX {adx_15m}", msg_tg=msg_15, clave_unica=f"entrada15_{open_15_ms}"
                )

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
    elif meta["mercado_muerto"]:
        ESTADO["senal"] = "😴 MERCADO SIN VOLUMEN (CAJA ESTRECHA)"
        ESTADO["detalle"] = f"Amplitud {meta['amplitud_caja']} USD (< 38 USD) | ADX: {adx_actual}"
        preaviso = "⚠️ Rango muerto. Motores en espera."
    elif ESTADO["tipo"] == "neutro":
        aviso_prox = meta["acercamiento_msg"] or meta15["acercamiento_msg"]
        tf_prox = "5M" if meta["acercamiento_msg"] else "15M"
        if ESTADO["radar_activo"] and (ahora_seg - ESTADO["ultimo_radar_ts"]) >= 1500 and aviso_prox and restante_seg >= 150 and not ESTADO["radar_enviado"] and not (s_up or s_dn):
            with LOCK_TG:
                if not ESTADO["radar_enviado"] and ESTADO["tipo"] == "neutro":
                    ESTADO["radar_enviado"] = True
                    ESTADO["ultimo_radar_ts"] = ahora_seg
                    msg_prox = f"🚨🟡 SE ACERCA OPERACIÓN EN {tf_prox} 🟡🚨\n━━━━━━━━━━━━━━━━━━━━━━━━\n📍 {aviso_prox}\n🧭 Régimen: {meta['regimen']} | 15M: {dir_15m}"
                    registrar_aviso(f"Proximidad {tf_prox}", "neutro", f"🚨🟡 SE ACERCA OPERACIÓN EN {tf_prox} 🟡🚨", aviso_prox, msg_tg=msg_prox, clave_unica=f"prox_{open_time_ms}")
        if en_ventana_optima and meta["sobreextendido"]:
            ESTADO["senal"] = "🚫 VELA SOBREEXTENDIDA (NO PERSEGUIR)"
            ESTADO["detalle"] = f"Alejado >105 USD de EMA 9 ({ema9_actual}). Escudo anti-mecha."
            preaviso = "🛡️ Mechazo detectado. Bloqueando entrada tardía."
        elif en_ventana_optima and (s_up or s_dn):
            with LOCK_TG:
                if ESTADO["tipo"] == "neutro" and not ESTADO["telegram_enviado"]:
                    es_up = bool(s_up)
                    modo = m_up if es_up else m_dn
                    calidad = c_up if es_up else c_dn
                    score = sc_up if es_up else sc_dn
                    dir_txt = "UP" if es_up else "DOWN"
                    ESTADO["tipo"] = "up" if es_up else "down"
                    ESTADO["calidad"], ESTADO["score"], ESTADO["modo"] = calidad, score, modo
                    ESTADO["entrada"] = round(close_5m, 2)
                    ESTADO["entrada_time"] = open_time_ms // 1000
                    ESTADO["senal"] = f"{'💎' if calidad == 'CONFIABLE' else '⚠️'} 5M {dir_txt} • {calidad} ({score}/100)"
                    ESTADO["detalle"] = f"{modo} | Delta {delta_actual} | ADX {adx_actual}"
                    ESTADO["telegram_enviado"] = True
                    ESTADO["marcadores"].append({
                        "time": open_time_ms // 1000,
                        "position": "belowBar" if es_up else "aboveBar",
                        "color": "#ffffff",
                        "shape": "arrowUp" if es_up else "arrowDown",
                        "text": f"5M {dir_txt} {score}%"
                    })
                    ESTADO["marcadores"] = ESTADO["marcadores"][-25:]
                    info_libro = f"Bids: {meta['imbalance']}%" if es_up else f"Asks: {round(100 - meta['imbalance'], 1)}%"
                    encabezado = f"🟢🟢 ENTRADA 5M {calidad} • {dir_txt} 🟢🟢" if es_up else f"🔴🔴 ENTRADA 5M {calidad} • {dir_txt} 🔴🔴"
                    msg_entrada = (
                        f"{encabezado}\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"💎 Puntaje Sistemático: {score}/100\n"
                        f"🧭 Régimen: {meta['regimen']} (ADX {adx_actual} | RSI7 {rsi7_actual})\n"
                        f"🧩 Motor: {modo}\n🎯 Entrada: {ESTADO['entrada']}\n"
                        f"✅ Conf. Caja: {meta['techo_caja']} | 🛑 Inval: {meta['piso_caja']}\n"
                        f"📊 Flujo: Delta {delta_actual} BTC | {info_libro} | 15M: {dir_15m}"
                    )
                    registrar_aviso(
                        f"Señal 5M {calidad} ({score}/100)", "up" if es_up else "down",
                        f"5M • {dir_txt} @ {ESTADO['entrada']} ({score}/100)",
                        f"{modo} | ADX {adx_actual} | RSI7 {rsi7_actual}",
                        msg_tg=msg_entrada, clave_unica=f"entrada_{open_time_ms}"
                    )
        else:
            if restante_seg > 280:
                ESTADO["senal"] = "OBSERVANDO ARRANQUE (05:00 - 04:40)"
                ESTADO["detalle"] = "Midiendo primeros 20s de la vela..."
            elif en_ventana_optima:
                ESTADO["senal"] = "VENTANA ACTIVA 5M / 15M"
                ESTADO["detalle"] = f"Conf: {meta['techo_caja']} | Inval: {meta['piso_caja']} | ADX: {adx_actual}"
            else:
                ESTADO["senal"] = "VENTANA CERRADA • ESPERANDO NUEVA VELA"
                ESTADO["detalle"] = "Último 01:05 protegido contra entradas tardías."
    else:
        preaviso = f"🔒 SEÑAL 5M FIJADA ({ESTADO['calidad']} {ESTADO['score']}/100 • {ESTADO['modo']})."
        if ESTADO["tipo"] == "up" and not ESTADO["retroceso_avisado"] and close_5m < ema9_actual and delta_actual < -1.5:
            ESTADO["retroceso_avisado"] = True
            registrar_aviso(
                "Retroceso Vigilado", "down", "🔄 RETROCESO VIGILADO A LA BAJA",
                f"Precio ({round(close_5m, 2)}) cruzó bajo EMA 9 ({ema9_actual})",
                msg_tg=f"🔄⚡ RETROCESO VIGILADO A LA BAJA\n📉 Bajo EMA 9 ({ema9_actual}) | Delta: {delta_actual} BTC",
                clave_unica=f"retro_{open_time_ms}"
            )
        elif ESTADO["tipo"] == "down" and not ESTADO["retroceso_avisado"] and close_5m > ema9_actual and delta_actual > 1.5:
            ESTADO["retroceso_avisado"] = True
            registrar_aviso(
                "Retroceso Vigilado", "up", "🔄 RETROCESO VIGILADO AL ALZA",
                f"Precio ({round(close_5m, 2)}) cruzó sobre EMA 9 ({ema9_actual})",
                msg_tg=f"🔄⚡ RETROCESO VIGILADO AL ALZA\n📈 Sobre EMA 9 ({ema9_actual}) | Delta: +{delta_actual} BTC",
                clave_unica=f"retro_{open_time_ms}"
            )

    es_15 = (tf == "15m")
    serie_raw = r15 if es_15 else (r1 if tf == "1m" else r5)
    velas, deltas, cierres_tf = [], [], []
    for k in serie_raw:
        t_sec = int(k[0]) // 1000
        o, h, l, c = float(k[1]), float(k[2]), float(k[3]), float(k[4])
        d_val = round(float(k[9]) - (float(k[5]) - float(k[9])), 2)
        velas.append({"time": t_sec, "open": o, "high": h, "low": l, "close": c})
        deltas.append({"time": t_sec, "value": d_val, "color": "rgba(63, 185, 80, 0.75)" if d_val >= 0 else "rgba(248, 81, 73, 0.75)"})
        cierres_tf.append(c)

    emas9_tf, emas21_tf, emas50_tf = calcular_ema(cierres_tf, 9), calcular_ema(cierres_tf, 21), calcular_ema(cierres_tf, 50)
    meta_vis = meta15 if es_15 else meta
    ent_tipo = ESTADO["tipo_15m"] if es_15 else ESTADO["tipo"]
    ent_precio = ESTADO["entrada_15m"] if es_15 else ESTADO["entrada"]
    return {
        "precio": round(close_5m, 2), "open_5m": round(open_5m, 2), "reloj": reloj_str,
        "en_ventana": en_ventana_optima, "delta": delta_actual, "imbalance": meta["imbalance"],
        "ema9": ema9_actual, "ema21": ema21_actual, "ema50": ema50_actual,
        "techo_caja": meta_vis["techo_caja"], "piso_caja": meta_vis["piso_caja"], "t_inicio_caja": meta_vis["t_inicio_caja"],
        "res_sr": meta_vis["res_sr"], "sup_sr": meta_vis["sup_sr"],
        "senal": ESTADO["senal"], "tipo": ESTADO["tipo"], "calidad": ESTADO["calidad"],
        "confirmacion": ESTADO["confirmacion"], "invalidacion": ESTADO["invalidacion"], "entrada": ESTADO["entrada"],
        "linea_entrada": ent_precio if ent_tipo in ("up", "down") else None,
        "detalle": ESTADO["detalle"], "preaviso": preaviso, "avisos": ESTADO["avisos"], "velas": velas,
        "ema9_serie": [{"time": velas[i]["time"], "value": round(emas9_tf[i], 2)} for i in range(len(velas))],
        "ema21_serie": [{"time": velas[i]["time"], "value": round(emas21_tf[i], 2)} for i in range(len(velas))],
        "ema50_serie": [{"time": velas[i]["time"], "value": round(emas50_tf[i], 2)} for i in range(len(velas))],
        "deltas": deltas, "marcadores": ESTADO["marcadores_15m"] if es_15 else ESTADO["marcadores"], "tg_ok": bool(TELEGRAM_TOKEN and TELEGRAM_CHAT_ID)
    }
HTML_PANEL_HEAD = """<!DOCTYPE html>
<html lang="es"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARRAIZ • MOISÉS PRO</title>
<script>document.write('<scr'+'ipt src="https://unpkg.'+'com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></scr'+'ipt>');</script>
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
  .aviso-up { border-left-color:#3fb950; } .aviso-down { border-left-color:#ff7b72; }
</style></head>"""

HTML_PANEL_BODY = """
<body>
  <div class="header"><div><span class="badge">AM PRO</span> <strong>ARRAIZ • MOISÉS PRO</strong></div><div><div id="reloj" class="reloj">05:00</div><div id="winTag" class="win-tag">VENTANA 5M / 15M</div></div></div>
  <div class="card precio-row"><div><div class="lbl">BTCUSDT.P EN VIVO</div><div id="precio" class="precio">--</div></div><div style="text-align:center;"><div class="lbl">EMAs 9 / 21</div><div id="ema9" class="val" style="color:#f39c12;">--</div></div><div style="text-align:right;"><div class="lbl">APERTURA 5M</div><div id="open5m" class="val">--</div></div></div>
  <div id="senalCard" class="card senal-box neutro"><div id="senalTxt">CONECTANDO MOTOR...</div><div id="detalleTxt" style="font-size:12px; font-weight:400; margin-top:5px; color:#c9d1d9;">--</div></div>
  <div class="preaviso-card"><div class="lbl" style="color:#e3b341; font-weight:700;">MOTORES 5M + 15M (CONSENSO • PULLBACK • RANGO)</div><div id="preavisoTxt" style="margin-top:3px; color:#d1d4dc;">Analizando régimen de mercado en vivo...</div></div>
  <div class="card">
    <div class="toolbar">
      <div style="display:flex; gap:4px; flex-wrap:wrap;"><button id="btn1m" class="btn" onclick="cambiarTF('1m')">1M</button><button id="btn5m" class="btn active" onclick="cambiarTF('5m')">5M</button><button id="btn15m" class="btn" onclick="cambiarTF('15m')">15M</button><button id="btnNiveles" class="btn active" onclick="toggleNiveles()">Caja Patrón</button><button id="btnSR" class="btn btn-sr active" onclick="toggleSR()">S/R</button></div>
      <div style="display:flex; gap:4px;"><button class="btn" onclick="centrarGrafico()">Centrar</button><button class="btn btn-tg" onclick="probarTelegram()">TG</button></div>
    </div>
    <div id="chart-wrap"></div><div class="lbl" style="margin-top:6px;">VOLUME DELTA REAL (COMPRAS VS VENTAS BINANCE)</div><div id="delta-wrap"></div>
  </div>
  <div class="card grid"><div class="box"><div class="lbl">Confirmación Patrón</div><div id="conf" class="val" style="color:#e3b341;">--</div></div><div class="box"><div class="lbl">Invalidación Patrón</div><div id="inval" class="val" style="color:#ff7b72;">--</div></div><div class="box"><div class="lbl">Volume Delta 5m</div><div id="delta" class="val">--</div></div><div class="box"><div class="lbl">Libro Órdenes (Bids)</div><div id="imb" class="val">--</div></div></div>
  <div class="card"><div style="display:flex; justify-content:space-between; align-items:center;"><strong style="font-size:13px;">🔔 Centro de Avisos & Telegram</strong><span id="tgStatus" class="lbl">--</span></div><div id="listaAvisos" style="margin-top:6px; color:#8b949e; font-size:12px;">Sin alertas recientes.</div></div>"""
HTML_PANEL_JS_1 = """
<script>
let tfActual = '5m', mostrarNiveles = true, mostrarSR = true, lineasPrecio = [];
const chart = LightweightCharts.createChart(document.getElementById('chart-wrap'), {
  layout: { background: { color: '#131722' }, textColor: '#d1d4dc' },
  grid: { vertLines: { color: '#1e222d' }, horzLines: { color: '#1e222d' } },
  timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#2a2e39', rightOffset: 8 },
  rightPriceScale: { borderColor: '#2a2e39' }
});
const candleSeries = chart.addCandlestickSeries({ upColor: '#2ea043', downColor: '#f85149', borderUpColor: '#2ea043', borderDownColor: '#f85149', wickUpColor: '#2ea043', wickDownColor: '#f85149' });
const ema9Series = chart.addLineSeries({ color: '#f39c12', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
const ema21Series = chart.addLineSeries({ color: '#38bdf8', lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
const ema50Series = chart.addLineSeries({ color: '#a855f7', lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
const deltaChart = LightweightCharts.createChart(document.getElementById('delta-wrap'), {
  layout: { background: { color: '#131722' }, textColor: '#8b949e' },
  grid: { vertLines: { color: '#1e222d' }, horzLines: { color: '#1e222d' } },
  timeScale: { visible: false, rightOffset: 8 }, rightPriceScale: { borderColor: '#2a2e39' }
});
const deltaSeries = deltaChart.addHistogramSeries({ priceFormat: { type: 'volume' } });
function cambiarTF(tf) { tfActual = tf; ['1m','5m','15m'].forEach(x => document.getElementById('btn'+x).classList.toggle('active', tf === x)); actualizar(); }
function toggleNiveles() { mostrarNiveles = !mostrarNiveles; document.getElementById('btnNiveles').classList.toggle('active', mostrarNiveles); actualizar(); }
function toggleSR() { mostrarSR = !mostrarSR; document.getElementById('btnSR').classList.toggle('active', mostrarSR); actualizar(); }
function centrarGrafico() { chart.timeScale().fitContent(); deltaChart.timeScale().fitContent(); }
async function probarTelegram() { const d = await (await fetch('/api/test_tg')).json(); alert(d.mensaje); actualizar(); }
function dibujarLineas(d) {
  lineasPrecio.forEach(l => candleSeries.removePriceLine(l)); lineasPrecio = [];
  if (mostrarNiveles) {
    if (d.confirmacion) lineasPrecio.push(candleSeries.createPriceLine({ price: d.confirmacion, color: '#e3b341', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Confirmación' }));
    if (d.invalidacion) lineasPrecio.push(candleSeries.createPriceLine({ price: d.invalidacion, color: '#ff7b72', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Invalidación' }));
  }
  if (d.linea_entrada) {
    lineasPrecio.push(candleSeries.createPriceLine({ price: d.linea_entrada, color: '#ffffff', lineWidth: 1, lineStyle: 0, axisLabelVisible: true, title: '' }));
  }
}"""
HTML_PANEL_JS_2 = """
async function actualizar() {
  try {
    const d = await (await fetch('/api/datos?tf=' + tfActual)).json();
    if (d.error) return;
    document.getElementById('precio').innerText = d.precio.toFixed(1);
    document.getElementById('open5m').innerText = d.open_5m.toFixed(1);
    document.getElementById('ema9').innerText = d.ema9.toFixed(1) + ' / ' + d.ema21.toFixed(1);
    document.getElementById('reloj').innerText = d.reloj;
    const winTag = document.getElementById('winTag');
    winTag.innerText = d.en_ventana ? '🟢 VENTANA ÓPTIMA ACTIVA' : 'VENTANA 5M / 15M';
    winTag.style.color = d.en_ventana ? '#3fb950' : '#8b949e';
    document.getElementById('conf').innerText = d.confirmacion ? d.confirmacion.toFixed(1) : '--';
    document.getElementById('inval').innerText = d.invalidacion ? d.invalidacion.toFixed(1) : '--';
    const elDelta = document.getElementById('delta');
    elDelta.innerText = (d.delta >= 0 ? '+' : '') + d.delta + ' BTC';
    elDelta.style.color = d.delta >= 0 ? '#3fb950' : '#ff7b72';
    document.getElementById('imb').innerText = d.imbalance + '% Compra';
    document.getElementById('senalCard').className = 'card senal-box ' + d.tipo;
    document.getElementById('senalTxt').innerText = d.senal;
    document.getElementById('detalleTxt').innerText = d.detalle;
    document.getElementById('preavisoTxt').innerText = d.preaviso;
    candleSeries.setData(d.velas); ema9Series.setData(d.ema9_serie); ema21Series.setData(d.ema21_serie); ema50Series.setData(d.ema50_serie);
    candleSeries.setMarkers(d.marcadores || []); deltaSeries.setData(d.deltas); dibujarLineas(d);
    document.getElementById('tgStatus').innerText = d.tg_ok ? '🟢 Telegram Conectado' : '🔴 Sin Token TG';
    const lista = document.getElementById('listaAvisos');
    lista.innerHTML = (!d.avisos || d.avisos.length === 0) ? 'Sin alertas registradas en esta sesión todavía.' :
      d.avisos.map(a => `<div class="aviso-item aviso-${a.direccion}"><div style="color:#8b949e; font-size:10px;">${a.categoria} • ${a.hora}</div><div style="font-weight:700; margin-top:2px;">${a
HTML_PANEL_JS_2 = """
async function actualizar() {
  try {
    const d = await (await fetch('/api/datos?tf=' + tfActual)).json();
    if (d.error) return;
    document.getElementById('precio').innerText = d.precio.toFixed(1);
    document.getElementById('open5m').innerText = d.open_5m.toFixed(1);
    document.getElementById('ema9').innerText = d.ema9.toFixed(1) + ' / ' + d.ema21.toFixed(1);
    document.getElementById('reloj').innerText = d.reloj;
    const winTag = document.getElementById('winTag');
    winTag.innerText = d.en_ventana ? '🟢 VENTANA ÓPTIMA ACTIVA' : 'VENTANA 5M / 15M';
    winTag.style.color = d.en_ventana ? '#3fb950' : '#8b949e';
    document.getElementById('conf').innerText = d.confirmacion ? d.confirmacion.toFixed(1) : '--';
    document.getElementById('inval').innerText = d.invalidacion ? d.invalidacion.toFixed(1) : '--';
    const elDelta = document.getElementById('delta');
    elDelta.innerText = (d.delta >= 0 ? '+' : '') + d.delta + ' BTC';
    elDelta.style.color = d.delta >= 0 ? '#3fb950' : '#ff7b72';
    document.getElementById('imb').innerText = d.imbalance + '% Compra';
    document.getElementById('senalCard').className = 'card senal-box ' + d.tipo;
    document.getElementById('senalTxt').innerText = d.senal;
    document.getElementById('detalleTxt').innerText = d.detalle;
    document.getElementById('preavisoTxt').innerText = d.preaviso;
    candleSeries.setData(d.velas);
    ema9Series.setData(d.ema9_serie);
    ema21Series.setData(d.ema21_serie);
    ema50Series.setData(d.ema50_serie);
    candleSeries.setMarkers(d.marcadores ? d.marcadores : []);
    deltaSeries.setData(d.deltas);
    dibujarLineas(d);
    document.getElementById('tgStatus').innerText = d.tg_ok ? '🟢 Telegram Conectado' : '🔴 Sin Token TG';
    const lista = document.getElementById('listaAvisos');
    if (!d.avisos || d.avisos.length === 0) {
      lista.innerHTML = 'Sin alertas registradas en esta sesión todavía.';
    } else {
      let htmlAvisos = '';
      for (let i = 0; i < d.avisos.length; i++) {
        const a = d.avisos[i];
        htmlAvisos += '<div class="aviso-item aviso-' + a.direccion + '">'
          + '<div style="color:#8b949e; font-size:10px;">' + a.categoria + ' • ' + a.hora + '</div>'
          + '<div style="font-weight:700; margin-top:2px;">' + a.titulo + '</div>'
          + '<div style="color:#c9d1d9; font-size:11px; margin-top:2px;">' + a.subtitulo + '</div>'
          + '</div>';
      }
      lista.innerHTML = htmlAvisos;
    }
  } catch (e) {}
}
window.addEventListener('resize', function() {
  chart.applyOptions({ width: document.getElementById('chart-wrap').clientWidth });
  deltaChart.applyOptions({ width: document.getElementById('delta-wrap').clientWidth });
});
setInterval(actualizar, 2000);
actualizar();
</script>"""
HTML_PANEL_OVERLAYS = """
<style>
  #caja-estructural-box { position:absolute; display:none; pointer-events:none; border:1.5px dashed #F1C40F; background:rgba(241,196,15,0.08); box-sizing:border-box; z-index:12; border-radius:3px; }
  #sr-overlay-layer { position:absolute; inset:0; pointer-events:none; z-index:11; overflow:hidden; }
  .sr-line { position:absolute; height:1px; opacity:0.9; }
  .sr-pill { position:absolute; right:6px; top:-9px; font-size:9px; font-weight:700; letter-spacing:0.3px; padding:1px 6px; border-radius:999px; background:rgba(11,14,20,0.92); border:1px solid currentColor; white-space:nowrap; }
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
    if (mostrarSR && (tfActual === '5m' || tfActual === '15m')) {
      const vFin = ultDatos.velas[ultDatos.velas.length - 1];
      const xFin = chart.timeScale().timeToCoordinate(vFin.time);
      const xMax = xFin !== null ? xFin + 42 : wrap.clientWidth;
      const usadasY = new Array();
      function pintar(arr, col, rgb, lbl) {
        if (!arr) return;
        for (let i = 0; i < arr.length; i++) {
          const it = arr[i];
          const y = candleSeries.priceToCoordinate(it.precio);
          const x0 = chart.timeScale().timeToCoordinate(it.time);
          const ocupada = usadasY.some(function(u) { return Math.abs(u - y) < 16; });
          if (y !== null && x0 !== null && xMax > x0 && !ocupada) {
            usadasY.push(y);
            const xIni = Math.max(0, x0);
            const line = document.createElement('div');
            line.className = 'sr-line';
            line.style.top = Math.round(y) + 'px';
            line.style.left = xIni + 'px';
            line.style.width = Math.max(24, xMax - xIni) + 'px';
            line.style.background = 'linear-gradient(90deg, rgba(' + rgb + ',0.18) 0%, rgba(' + rgb + ',0.85) 100%)';
            line.innerHTML = '<span class="sr-pill" style="color:' + col + ';">' + lbl + ' ' + it.precio + '</span>';
            srLayer.appendChild(line);
          }
        }
      }
      pintar(ultDatos.res_sr, '#38bdf8', '56,189,248', 'R');
      pintar(ultDatos.sup_sr, '#2dd4bf', '45,212,191', 'S');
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
</script></body></html>"""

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
                lista_upd = resp.get("result") or list()
                for upd in lista_upd:
                    ultimo_id = upd["update_id"]
                    msg = upd.get("message", {})
                    if str(msg.get("chat", {}).get("id", "")) != TELEGRAM_CHAT_ID:
                        continue
                    texto = msg.get("text", "").strip().lower()
                    if texto == "/pausa":
                        ESTADO["pausa_manual"] = True
                        enviar_tg_directo("⏸️ BOT PAUSADO MANUALMENTE.\nEnvía /activar cuando quieras volver.")
                    elif texto == "/activar":
                        ESTADO["pausa_manual"] = False
                        ESTADO["pausa_hasta"] = 0
                        enviar_tg_directo("▶️ BOT REACTIVADO Y VIGILANDO.\nMotores 5M y 15M activos.")
                    elif texto == "/radar off":
                        ESTADO["radar_activo"] = False
                        enviar_tg_directo("🔕 AVISOS DE PROXIMIDAD SILENCIADOS.\nSolo recibirás entradas y cierres.")
                    elif texto == "/radar on":
                        ESTADO["radar_activo"] = True
                        enviar_tg_directo("🔭 AVISOS DE PROXIMIDAD 5M / 15M ACTIVADOS.")
                    elif texto == "/estado":
                        verificar_reset_diario()
                        total = ESTADO["wins_hoy"] + ESTADO["loss_hoy"]
                        ef = round((ESTADO["wins_hoy"] / total) * 100, 1) if total > 0 else 0.0
                        estado_txt = "PAUSADO" if ESTADO["pausa_manual"] else "ACTIVO 24/7"
                        w_hoy = ESTADO["wins_hoy"]
                        l_hoy = ESTADO["loss_hoy"]
                        racha_txt = f"{w_hoy}W y {l_hoy}L ({ef}%)"
                        enviar_tg_directo(
                            f"📊 ESTADO • ARRAIZ MOISÉS PRO\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"⚙️ Motor: {estado_txt} (Uptime: {formato_uptime()})\n"
                            f"🧭 Régimen: {ESTADO['regimen']}\n"
                            f"✅ Conf. Caja: {ESTADO['confirmacion']} | 🛑 Inval: {ESTADO['invalidacion']}\n"
                            f"🏆 Racha hoy: {racha_txt}"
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
    return f"OK • Uptime: {formato_uptime()}", 200

@app.route("/")
@requires_auth
def index():
    return render_template_string(HTML_PANEL)

@app.route("/api/datos")
@requires_auth
def api_datos():
    try:
        return jsonify(obtener_datos_binance(request.args.get("tf", "5m")))
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/test_tg")
@requires_auth
def api_test_tg():
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return jsonify({"mensaje": "⚠️ Faltan TELEGRAM_TOKEN o TELEGRAM_CHAT_ID en Render."})
    msg_prueba = (
        f"🟢🟢 MOTOR SISTEMÁTICO ACTIVO ✅ 🟢🟢\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🧭 Motores 5M + 15M: Ruptura + Pullback + Rango\n"
        f"🎯 Puntaje objetivo: 0 a 100 pts (Confiable >= 75)\n"
        f"⏱️ Uptime actual: {formato_uptime()}\n"
        f"📲 Comandos: /estado | /pausa | /activar | /radar off | /radar on"
    )
    registrar_aviso("Prueba del sistema", "up", "MOTOR SISTEMÁTICO ACTIVO ✅", "Multi-Régimen 5M y 15M listo.", msg_tg=msg_prueba)
    return jsonify({"mensaje": "✅ Alerta de prueba enviada. Revisa tu Telegram."})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
