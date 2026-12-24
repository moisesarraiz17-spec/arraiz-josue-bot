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
VIP_FILE = "/tmp/arraiz_vip_24h.json"
MAX_VIP_24H = 2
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

MOTORES_BASE = [
    "M1 Ruptura",
    "M2 Pullback",
    "M3 Rango",
    "M4 Rechazo Mecha",
    "M5 Giro RSI7",
    "M6 Tendencia + Patrón",
]
def fecha_ve():
    return datetime.now(TZ_VE).strftime("%Y-%m-%d")

def stats_motores_vacios():
    return {m: {"w": 0, "l": 0} for m in MOTORES_BASE}

def cargar_racha_disco():
    hoy = fecha_ve()
    base_m = stats_motores_vacios()
    try:
        if os.path.exists(RACHA_FILE):
            with open(RACHA_FILE, "r") as f:
                data = json.load(f)
            if data.get("fecha") == hoy:
                guardados = data.get("motores", {})
                for m in MOTORES_BASE:
                    if m in guardados:
                        base_m[m] = {
                            "w": int(guardados[m].get("w", 0)),
                            "l": int(guardados[m].get("l", 0)),
                        }
                return (
                    int(data.get("wins_5m", 0)),
                    int(data.get("loss_5m", 0)),
                    int(data.get("wins_15m", 0)),
                    int(data.get("loss_15m", 0)),
                    base_m,
                )
    except Exception:
        pass
    return 0, 0, 0, 0, base_m

def guardar_racha_disco(w5, l5, w15, l15, motores=None):
    try:
        with open(RACHA_FILE, "w") as f:
            json.dump({
                "fecha": fecha_ve(),
                "wins_5m": w5,
                "loss_5m": l5,
                "wins_15m": w15,
                "loss_15m": l15,
                "motores": motores if motores is not None else ESTADO.get("motores_stats", stats_motores_vacios()),
            }, f)
    except Exception:
        pass
W5_INIT, L5_INIT, W15_INIT, L15_INIT, MOTORES_INIT = cargar_racha_disco()
ESTADO = {
    "fecha_racha": fecha_ve(),
    "vela_id": None,
    "vela15_id": None,
    "tipo": "neutro",
    "tipo_15m": "neutro",
    "calidad": "",
    "score": 0,
    "regimen": "ANALIZANDO",
    "senal": "SIN ENTRADA • ESPERANDO CONFIRMACIÓN",
    "detalle": "Ruptura + Pullback + Rango + Rechazo Mecha + Giro RSI7 + Tendencia/Patrón",
    "confirmacion": None,
    "invalidacion": None,
    "entrada": None,
    "entrada_15m": None,
    "modo": "",
    "modo_15m": "",
    "score_15m": 0,
    "calidad_15m": "",
    "telegram_enviado": False,
    "telegram_15m_enviado": False,
    "radar_enviado": False,
    "ultimo_radar_ts": 0,
    "radar_activo": True,
    "pausa_manual": False,
    "wins_5m": W5_INIT,
    "loss_5m": L5_INIT,
    "wins_15m": W15_INIT,
    "loss_15m": L15_INIT,
    "motores_stats": MOTORES_INIT,
    "avisos": list(),
    "marcadores": list(),
    "marcadores_15m": list(),
}
def texto_racha_tf(etiqueta_tf):
    if etiqueta_tf == "15M":
        w, l = ESTADO["wins_15m"], ESTADO["loss_15m"]
    else:
        w, l = ESTADO["wins_5m"], ESTADO["loss_5m"]
    total = w + l
    ef = round((w / total) * 100, 1) if total > 0 else 0.0
    return f"{w}W y {l}L ({ef}%)"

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
        ESTADO["wins_5m"] = 0
        ESTADO["loss_5m"] = 0
        ESTADO["wins_15m"] = 0
        ESTADO["loss_15m"] = 0
        ESTADO["motores_stats"] = stats_motores_vacios()
        guardar_racha_disco(0, 0, 0, 0, ESTADO["motores_stats"])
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

def puede_enviar_vip_24h(registrar=False):
    ahora = int(time.time())
    corte = ahora - 86400
    marcas = []
    try:
        if os.path.exists(VIP_FILE):
            with open(VIP_FILE, "r") as f:
                marcas = [int(t) for t in json.load(f) if int(t) >= corte]
    except Exception:
        marcas = []
    if len(marcas) >= MAX_VIP_24H:
        return False
    if registrar:
        marcas.append(ahora)
        try:
            with open(VIP_FILE, "w") as f:
                json.dump(marcas, f)
        except Exception:
            pass
    return True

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
        return list()
    k = 2 / (periodo + 1)
    emas = [valores[0]]
    for precio in valores[1:]:
        emas.append(precio * k + emas[-1] * (1 - k))
    return emas

def calcular_rsi(cierres, periodo=7):
    if len(cierres) <= periodo:
        return 50.0
    ganancias, perdidas = list(), list()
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
    tr_list, plus_dm, minus_dm = list(), list(), list()
    for i in range(1, len(r_klines)):
        h, l = float(r_klines[i][2]), float(r_klines[i][3])
        prev_h, prev_l, prev_c = float(r_klines[i - 1][2]), float(r_klines[i - 1][3]), float(r_klines[i - 1][4])
        tr_list.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
        up_move, down_move = h - prev_h, prev_l - l
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)
    atr, p_smooth, m_smooth = sum(tr_list[:periodo]), sum(plus_dm[:periodo]), sum(minus_dm[:periodo])
    dx_list = list()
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
    clave_w = "wins_15m" if etiqueta_tf == "15M" else "wins_5m"
    clave_l = "loss_15m" if etiqueta_tf == "15M" else "loss_5m"
    ESTADO[clave_w if gano else clave_l] += 1
    if modo:
        campo = "w" if gano else "l"
        for nombre in [x.strip() for x in modo.split("+") if x.strip()]:
            if nombre in ESTADO["motores_stats"]:
                ESTADO["motores_stats"][nombre][campo] += 1
    guardar_racha_disco(
        ESTADO["wins_5m"], ESTADO["loss_5m"],
        ESTADO["wins_15m"], ESTADO["loss_15m"],
        ESTADO["motores_stats"]
    )
    racha_str = texto_racha_tf(etiqueta_tf)
    encabezado_res = (
        f"✅🟢💰 PROFIT CONFIRMADO ({etiqueta_tf}: +{dif_pts} USD) 💰🟢✅"
        if gano else
        f"❌🔴🛑 LOSS CONFIRMADO ({etiqueta_tf}: -{dif_pts} USD) 🛑🔴❌"
    )
    res_corto = f"PROFIT (+{dif_pts} USD)" if gano else f"LOSS (-{dif_pts} USD)"
    msg_cierre = (
        f"{encabezado_res}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 Entrada: {precio_entrada} ➡️ Cierre: {cierre_vela}\n"
        f"🧩 Motores: {modo} ({calidad} • {score}/100)\n"
        f"📊 Racha {etiqueta_tf} hoy: {racha_str}"
    )
    registrar_aviso(
        f"Cierre {etiqueta_tf}", "up" if gano else "down",
        f"{'✅🟢💰' if gano else '❌🔴🛑'} {etiqueta_tf}: {res_corto}",
        f"Entrada: {precio_entrada} -> Cierre: {cierre_vela} | Racha {etiqueta_tf}: {racha_str}",
        msg_tg=msg_cierre, clave_unica=f"cierre_{etiqueta_tf}_{vela_id_cerrada}"
    )

def gestionar_cambio_vela(open_time_ms, r5, open_15_ms, r15):
    verificar_reset_diario()
    with LOCK_TG:
        if ESTADO["vela_id"] != open_time_ms:
            if ESTADO["vela_id"] is not None and ESTADO["tipo"] in ("up", "down") and ESTADO["entrada"] is not None:
                cerrar_operacion_tf(
                    "5M", ESTADO["tipo"], ESTADO["entrada"], float(r5[-2][4]),
                    ESTADO["modo"], ESTADO["calidad"], ESTADO["score"], ESTADO["vela_id"], ESTADO["marcadores"]
                )
            ESTADO["vela_id"] = open_time_ms
            ESTADO["tipo"] = "neutro"
            ESTADO["calidad"] = ""
            ESTADO["score"] = 0
            ESTADO["entrada"] = None
            ESTADO["modo"] = ""
            ESTADO["telegram_enviado"] = False
            ESTADO["radar_enviado"] = False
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
            ESTADO["modo_15m"] = ""
            ESTADO["telegram_15m_enviado"] = False
def detectar_sr_fractales(r_klines):
    velas = r_klines[:-1]
    n = len(velas)
    resistencias, soportes = list(), list()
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

def evaluar_motores_libres(r_klines, depth, delta_actual, ema9_s, ema21_s, ema_ref_mayor, adx, rsi7, rsi7_prev, etiqueta_tf="5M"):
    v_actual, v_prev, v_prev2 = r_klines[-1], r_klines[-2], r_klines[-3]
    open_v, high_v, low_v, close_v = float(v_actual[1]), float(v_actual[2]), float(v_actual[3]), float(v_actual[4])
    open_prev, high_prev, low_prev, close_prev = float(v_prev[1]), float(v_prev[2]), float(v_prev[3]), float(v_prev[4])
    open_p2, close_p2 = float(v_prev2[1]), float(v_prev2[4])
    ema9, ema21 = round(ema9_s[-1], 2), round(ema21_s[-1], 2)
    escala = 2.0 if etiqueta_tf == "15M" else 1.0
    tol_sr = 45.0 * escala
    tol_rup = 3.0 * escala

    res_sr, sup_sr = detectar_sr_fractales(r_klines)
    cerca_sup = any(abs(low_v - s["precio"]) <= tol_sr or abs(low_prev - s["precio"]) <= tol_sr for s in sup_sr)
    cerca_res = any(abs(high_v - r["precio"]) <= tol_sr or abs(high_prev - r["precio"]) <= tol_sr for r in res_sr)
    rompio_res = any(open_v <= r["precio"] and close_v > r["precio"] + tol_rup for r in res_sr)
    rompio_sup = any(open_v >= s["precio"] and close_v < s["precio"] - tol_rup for s in sup_sr)
    ventana_caja = r_klines[-19:-1]
    techo_caja = round(max(float(x[2]) for x in ventana_caja), 2)
    piso_caja = round(min(float(x[3]) for x in ventana_caja), 2)
    amplitud = round(techo_caja - piso_caja, 2)
    zona_techo = techo_caja - max(32.0 * escala, amplitud * 0.22)
    zona_piso = piso_caja + max(32.0 * escala, amplitud * 0.22)

    bids_vol = sum(float(b[1]) for b in depth.get("bids", list()))
    asks_vol = sum(float(a[1]) for a in depth.get("asks", list()))
    imbalance = round((bids_vol / (bids_vol + asks_vol)) * 100, 1) if (bids_vol + asks_vol) > 0 else 50.0
    asks_pct = round(100.0 - imbalance, 1)
    en_tendencia = adx >= 22.0
    regimen = "TENDENCIA" if en_tendencia else "RANGO / LATERAL"
    up_hits, dn_hits = list(), list()
    if en_tendencia:
        if (close_v > techo_caja + tol_rup or rompio_res) and close_v > open_v:
            up_hits.append("M1 Ruptura")
        if (close_v < piso_caja - tol_rup or rompio_sup) and close_v < open_v:
            dn_hits.append("M1 Ruptura")
        if close_v > ema9 and ema9 >= ema21 and (low_v <= ema9 + 30.0 * escala or low_prev <= ema21 + 22.0 * escala) and close_v > open_v:
            up_hits.append("M2 Pullback")
        if close_v < ema9 and ema9 <= ema21 and (high_v >= ema9 - 30.0 * escala or high_prev >= ema21 - 22.0 * escala) and close_v < open_v:
            dn_hits.append("M2 Pullback")
    else:
        if (low_v <= zona_piso or cerca_sup) and close_v > open_v and rsi7 <= 68.0:
            up_hits.append("M3 Rango")
        if (high_v >= zona_techo or cerca_res) and close_v < open_v and rsi7 >= 32.0:
            dn_hits.append("M3 Rango")
        if rsi7_prev <= 34.0 and rsi7 > rsi7_prev and close_v > open_v:
            up_hits.append("M5 Giro RSI7")
        if rsi7_prev >= 66.0 and rsi7 < rsi7_prev and close_v < open_v:
            dn_hits.append("M5 Giro RSI7")

    rango_v = max(0.0, high_v - low_v)
    mecha_inf = min(open_v, close_v) - low_v
    mecha_sup = high_v - max(open_v, close_v)
    if rango_v >= 8.0 * escala and mecha_inf >= rango_v * 0.45 and mecha_sup <= rango_v * 0.30 and close_v > open_v:
        up_hits.append("M4 Rechazo Mecha")
    if rango_v >= 8.0 * escala and mecha_sup >= rango_v * 0.45 and mecha_inf <= rango_v * 0.30 and close_v < open_v:
        dn_hits.append("M4 Rechazo Mecha")

    rango_prev = max(0.0, high_prev - low_prev)
    env_up = close_prev > open_prev and close_p2 < open_p2 and close_prev >= open_p2 and open_prev <= close_p2
    env_dn = close_prev < open_prev and close_p2 > open_p2 and close_prev <= open_p2 and open_prev >= close_p2
    pin_up = rango_prev >= 10.0 * escala and (min(open_prev, close_prev) - low_prev) >= rango_prev * 0.50 and close_prev > open_prev
    pin_dn = rango_prev >= 10.0 * escala and (high_prev - max(open_prev, close_prev)) >= rango_prev * 0.50 and close_prev < open_prev
    lt_alcista = len(sup_sr) >= 2 and sup_sr[-1]["precio"] > sup_sr[-2]["precio"] and low_prev >= sup_sr[-1]["precio"] - 22.0 * escala
    lt_bajista = len(res_sr) >= 2 and res_sr[-1]["precio"] < res_sr[-2]["precio"] and high_prev <= res_sr[-1]["precio"] + 22.0 * escala
    if lt_alcista and (env_up or pin_up):
        up_hits.append("M6 Tendencia + Patrón")
    if lt_bajista and (env_dn or pin_dn):
        dn_hits.append("M6 Tendencia + Patrón")

    score_up = min(100, 25 + len(up_hits) * 18 + (10 if close_v > ema_ref_mayor else 0) + (8 if delta_actual > 1.0 else 0) + (5 if imbalance >= 52.0 else 0))
    score_dn = min(100, 25 + len(dn_hits) * 18 + (10 if close_v < ema_ref_mayor else 0) + (8 if delta_actual < -1.0 else 0) + (5 if asks_pct >= 52.0 else 0))
    s_up = len(up_hits) >= 2 and len(dn_hits) == 0
    s_dn = len(dn_hits) >= 2 and len(up_hits) == 0

    acercamiento_msg = ""
    if high_v >= zona_techo and close_v <= techo_caja + 10.0 * escala:
        acercamiento_msg = f"Se acerca operación en {etiqueta_tf} cerca de {techo_caja} | Precio: {round(close_v, 2)}"
    elif low_v <= zona_piso and close_v >= piso_caja - 10.0 * escala:
        acercamiento_msg = f"Se acerca operación en {etiqueta_tf} cerca de {piso_caja} | Precio: {round(close_v, 2)}"

    meta = {
        "techo_caja": techo_caja, "piso_caja": piso_caja,
        "t_inicio_caja": int(ventana_caja[0][0]) // 1000,
        "imbalance": imbalance, "res_sr": res_sr, "sup_sr": sup_sr,
        "regimen": regimen, "acercamiento_msg": acercamiento_msg,
        "consenso_up": f"{len(up_hits)}/6", "consenso_dn": f"{len(dn_hits)}/6",
        "num_up": len(up_hits), "num_dn": len(dn_hits)
    }
    return (
        s_up, " + ".join(up_hits), "CONFIABLE" if score_up >= 75 else "LIBRE", score_up,
        s_dn, " + ".join(dn_hits), "CONFIABLE" if score_dn >= 75 else "LIBRE", score_dn, meta
    )
def obtener_datos_binance(tf="5m"):
    r5 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "5m", "limit": 70}, timeout=5).json()
    r15 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "15m", "limit": 65}, timeout=5).json()
    r1 = requests.get(f"https://{BINANCE_HOST}/api/v3/klines", params={"symbol": SYMBOL, "interval": "1m", "limit": 30}, timeout=5).json() if tf == "1m" else r5
    depth = requests.get(f"https://{BINANCE_HOST}/api/v3/depth", params={"symbol": SYMBOL, "limit": 20}, timeout=5).json()

    v_actual, v15_actual = r5[-1], r15[-1]
    open_time_ms, open_15_ms = int(v_actual[0]), int(v15_actual[0])
    open_5m, close_5m = float(v_actual[1]), float(v_actual[4])
    delta_actual = round(float(v_actual[9]) - (float(v_actual[5]) - float(v_actual[9])), 2)
    delta_15m = round(float(v15_actual[9]) - (float(v15_actual[5]) - float(v15_actual[9])), 2)

    gestionar_cambio_vela(open_time_ms, r5, open_15_ms, r15)
    ahora_seg = int(time.time())
    restante_seg = max(0, 300 - max(0, ahora_seg - (open_time_ms // 1000)))
    restante_15_seg = max(0, 900 - max(0, ahora_seg - (open_15_ms // 1000)))
    reloj_str = f"{restante_seg // 60:02d}:{restante_seg % 60:02d}"

    cierres_5m = [float(x[4]) for x in r5]
    ema9_5s, ema21_5s = calcular_ema(cierres_5m, 9), calcular_ema(cierres_5m, 21)
    ema9_actual, ema21_actual = round(ema9_5s[-1], 2), round(ema21_5s[-1], 2)
    ema50_actual = round(calcular_ema(cierres_5m, 50)[-1], 2)
    rsi7_actual, rsi7_prev = calcular_rsi(cierres_5m, 7), calcular_rsi(cierres_5m[:-1], 7)
    adx_actual = calcular_adx(r5, 14)

    cierres_15m = [float(x[4]) for x in r15]
    ema9_15s, ema21_15s = calcular_ema(cierres_15m, 9), calcular_ema(cierres_15m, 21)
    ema21_15m = round(ema21_15s[-1], 2)
    ema50_15m = round(calcular_ema(cierres_15m, 50)[-1], 2)
    rsi7_15m, rsi7_15_prev = calcular_rsi(cierres_15m, 7), calcular_rsi(cierres_15m[:-1], 7)
    adx_15m = calcular_adx(r15, 14)
    s_up, m_up, c_up, sc_up, s_dn, m_dn, c_dn, sc_dn, meta = evaluar_motores_libres(
        r5, depth, delta_actual, ema9_5s, ema21_5s, ema21_15m, adx_actual, rsi7_actual, rsi7_prev, "5M"
    )
    s15_up, m15_up, c15_up, sc15_up, s15_dn, m15_dn, c15_dn, sc15_dn, meta15 = evaluar_motores_libres(
        r15, depth, delta_15m, ema9_15s, ema21_15s, ema50_15m, adx_15m, rsi7_15m, rsi7_15_prev, "15M"
    )
    ESTADO["confirmacion"], ESTADO["invalidacion"], ESTADO["regimen"] = meta["techo_caja"], meta["piso_caja"], meta["regimen"]
    en_ventana_5m = 120 <= restante_seg <= 275
    en_ventana_15m = (180 <= restante_15_seg <= 660) and (adx_15m >= 20.0)
    dir_15m = "Alcista" if close_5m > ema21_15m else "Bajista"
    preaviso = f"5M: {meta['regimen']} (ADX {adx_actual} | RSI7 {rsi7_actual}) | 15M: {dir_15m} (ADX {adx_15m})"
    racha_5m = texto_racha_tf("5M")
    racha_15m = texto_racha_tf("15M")
    if not ESTADO["pausa_manual"] and ESTADO["tipo_15m"] == "neutro" and en_ventana_15m and (s15_up or s15_dn):
        with LOCK_TG:
            if ESTADO["tipo_15m"] == "neutro" and not ESTADO["telegram_15m_enviado"]:
                es_up15 = bool(s15_up)
                dir15 = "UP" if es_up15 else "DOWN"
                cons15 = meta15["consenso_up"] if es_up15 else meta15["consenso_dn"]
                ESTADO["tipo_15m"] = "up" if es_up15 else "down"
                ESTADO["calidad_15m"] = c15_up if es_up15 else c15_dn
                ESTADO["score_15m"] = sc15_up if es_up15 else sc15_dn
                ESTADO["modo_15m"] = m15_up if es_up15 else m15_dn
                ESTADO["entrada_15m"] = round(close_5m, 2)
                ESTADO["telegram_15m_enviado"] = True
                ESTADO["marcadores_15m"].append({
                    "time": open_15_ms // 1000,
                    "position": "belowBar" if es_up15 else "aboveBar",
                    "color": "#ffffff",
                    "shape": "arrowUp" if es_up15 else "arrowDown",
                    "text": f"15M {dir15} {cons15}"
                })
                ESTADO["marcadores_15m"] = ESTADO["marcadores_15m"][-25:]
                msg_15 = (
                    f"⚪🚀 ENTRADA 15M ({ESTADO['calidad_15m']}) • {dir15} 🚀⚪\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🤝 Acuerdo: {cons15} sistemas | 💎 Puntaje: {ESTADO['score_15m']}/100\n"
                    f"🧩 Motores: {ESTADO['modo_15m']}\n🎯 Entrada: {ESTADO['entrada_15m']}\n"
                    f"✅ Conf: {meta15['techo_caja']} | 🛑 Inval: {meta15['piso_caja']}\n"
                    f"📊 Racha 15M hoy: {racha_15m}"
                )
                registrar_aviso(
                    f"Señal 15M ({cons15})", "up" if es_up15 else "down",
                    f"15M • {dir15} @ {ESTADO['entrada_15m']} ({cons15})",
                    f"{ESTADO['modo_15m']} | Racha 15M: {racha_15m}", msg_tg=msg_15, clave_unica=f"entrada15_{open_15_ms}"
                )
    if ESTADO["pausa_manual"]:
        ESTADO["senal"] = "⏸️ BOT PAUSADO DESDE TELEGRAM (/activar)"
        ESTADO["detalle"] = "Envía /activar en Telegram para reanudar alertas."
    elif ESTADO["tipo"] == "neutro":
        aviso_prox = meta["acercamiento_msg"] or meta15["acercamiento_msg"]
        tf_prox = "5M" if meta["acercamiento_msg"] else "15M"
        racha_prox = racha_5m if tf_prox == "5M" else racha_15m
        if ESTADO["radar_activo"] and (ahora_seg - ESTADO["ultimo_radar_ts"]) >= 1200 and aviso_prox and not ESTADO["radar_enviado"] and not (s_up or s_dn):
            with LOCK_TG:
                if not ESTADO["radar_enviado"] and ESTADO["tipo"] == "neutro":
                    ESTADO["radar_enviado"] = True
                    ESTADO["ultimo_radar_ts"] = ahora_seg
                    msg_prox = f"🚨🟡 SE ACERCA OPERACIÓN EN {tf_prox} 🟡🚨\n━━━━━━━━━━━━━━━━━━━━━━━━\n📍 {aviso_prox}\n🧭 Régimen: {meta['regimen']} | 15M: {dir_15m}\n📊 Racha {tf_prox} hoy: {racha_prox}"
                    registrar_aviso(f"Proximidad {tf_prox}", "neutro", f"🚨🟡 SE ACERCA OPERACIÓN EN {tf_prox} 🟡🚨", aviso_prox, msg_tg=msg_prox, clave_unica=f"prox_{open_time_ms}")
        if en_ventana_5m and (s_up or s_dn):
            with LOCK_TG:
                if ESTADO["tipo"] == "neutro" and not ESTADO["telegram_enviado"]:
                    es_up = bool(s_up)
                    modo = m_up if es_up else m_dn
                    calidad = c_up if es_up else c_dn
                    score = sc_up if es_up else sc_dn
                    cons5 = meta["consenso_up"] if es_up else meta["consenso_dn"]
                    num5 = meta["num_up"] if es_up else meta["num_dn"]
                    dir_txt = "UP" if es_up else "DOWN"
                    es_vip = (num5 >= 3 and score >= 85 and puede_enviar_vip_24h(registrar=False))
                    ESTADO["tipo"] = "up" if es_up else "down"
                    ESTADO["calidad"], ESTADO["score"], ESTADO["modo"] = calidad, score, modo
                    ESTADO["entrada"] = round(close_5m, 2)
                    ESTADO["senal"] = f"👑 SOÑADORA • 5M {dir_txt} ({cons5})" if es_vip else f"5M {dir_txt} • {cons5} ({score}/100)"
                    ESTADO["detalle"] = f"{modo} | Delta {delta_actual} | ADX {adx_actual}"
                    ESTADO["telegram_enviado"] = True
                    ESTADO["marcadores"].append({
                        "time": open_time_ms // 1000,
                        "position": "belowBar" if es_up else "aboveBar",
                        "color": "#f1c40f" if es_vip else "#ffffff",
                        "shape": "arrowUp" if es_up else "arrowDown",
                        "text": f"SOÑADORA 5M {dir_txt} {cons5}" if es_vip else f"5M {dir_txt} {cons5}"
                    })
                    ESTADO["marcadores"] = ESTADO["marcadores"][-25:]
                    info_libro = f"Bids: {meta['imbalance']}%" if es_up else f"Asks: {round(100 - meta['imbalance'], 1)}%"
                    encabezado = f"🟢🟢 ENTRADA 5M {calidad} • {dir_txt} 🟢🟢" if es_up else f"🔴🔴 ENTRADA 5M {calidad} • {dir_txt} 🔴🔴"
                    msg_entrada = (
                        f"{encabezado}\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"🤝 Acuerdo: {cons5} sistemas | 💎 Puntaje: {score}/100\n"
                        f"🧭 Régimen: {meta['regimen']} (ADX {adx_actual} | RSI7 {rsi7_actual})\n"
                        f"🧩 Motores: {modo}\n🎯 Entrada: {ESTADO['entrada']}\n"
                        f"✅ Conf: {meta['techo_caja']} | 🛑 Inval: {meta['piso_caja']}\n"
                        f"📊 Flujo: Delta {delta_actual} BTC | {info_libro} | 15M: {dir_15m}\n"
                        f"🏆 Racha 5M hoy: {racha_5m}"
                    )
                    registrar_aviso(
                        f"Señal 5M ({cons5})", "up" if es_up else "down",
                        f"5M • {dir_txt} @ {ESTADO['entrada']} ({cons5})",
                        f"{modo} | Racha 5M: {racha_5m}",
                        msg_tg=msg_entrada, clave_unica=f"entrada_{open_time_ms}"
                    )
                    if es_vip and puede_enviar_vip_24h(registrar=True):
                        msg_vip = (
                            f"👑💎 SUPER SOÑADORA • 5M {dir_txt} 💎👑\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"🤝 Acuerdo: {cons5} sistemas | 🎯 Puntaje: {score}/100\n"
                            f"🧩 Motores: {modo}\n🎯 Entrada: {ESTADO['entrada']}\n"
                            f"📊 Flujo: Delta {delta_actual} BTC | {info_libro} | 15M: {dir_15m}\n"
                            f"🏆 Racha 5M hoy: {racha_5m}"
                        )
                        registrar_aviso(
                            f"SUPER SOÑADORA ({cons5})", "up" if es_up else "down",
                            f"👑 SUPER SOÑADORA • 5M {dir_txt} @ {ESTADO['entrada']}",
                            f"{modo} | Puntaje {score}/100",
                            msg_tg=msg_vip, clave_unica=f"vip_5M_{open_time_ms}"
                        )
        else:
            ESTADO["senal"] = f"SIN ENTRADA • {meta['regimen']}"
            ESTADO["detalle"] = f"Esperando corrección o ruptura | Conf: {meta['techo_caja']} | Inval: {meta['piso_caja']}"
    es_15 = (tf == "15m")
    serie_raw = r15 if es_15 else (r1 if tf == "1m" else r5)
    velas, deltas, cierres_tf = list(), list(), list()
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
        "en_ventana": en_ventana_5m, "delta": delta_actual, "imbalance": meta["imbalance"],
        "ema9": ema9_actual, "ema21": ema21_actual, "ema50": ema50_actual,
        "techo_caja": meta_vis["techo_caja"], "piso_caja": meta_vis["piso_caja"],
        "res_sr": meta_vis["res_sr"], "sup_sr": meta_vis["sup_sr"],
        "senal": ESTADO["senal"], "tipo": ESTADO["tipo"],
        "confirmacion": ESTADO["confirmacion"], "invalidacion": ESTADO["invalidacion"],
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
  body { background:#0b0e14; color:#f0f6fc; font-family:system-ui,-apple-system,sans-serif; margin:0; padding:10px; }
  .header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #21262d; padding-bottom:8px; margin-bottom:10px; }
  .badge { background:#f1c40f; color:#000; font-weight:900; padding:3px 8px; border-radius:6px; font-size:11px; }
  .reloj { font-size:22px; font-weight:800; color:#58a6ff; line-height:1; text-align:right; }
  .card { background:#131722; border:1px solid #2a2e39; border-radius:10px; padding:10px; margin-bottom:8px; }
  .senal-box { text-align:center; padding:11px; font-weight:800; font-size:15px; border:1.5px dashed #484f58; }
  .up { background:rgba(30,132,73,0.22); border:1.5px solid #2ea043; color:#3fb950; }
  .down { background:rgba(169,50,38,0.22); border:1.5px solid #f85149; color:#ff7b72; }
  .neutro { background:rgba(212,172,13,0.08); border-color:#d4ac0d; color:#e3b341; }
  .toolbar { display:flex; justify-content:space-between; align-items:center; gap:5px; margin-bottom:6px; flex-wrap:wrap; }
  .btn { background:#1e222d; color:#d1d4dc; border:1px solid #363a45; padding:4px 8px; border-radius:6px; font-size:11px; font-weight:600; cursor:pointer; }
  .btn.active { background:#2962ff; color:#fff; border-color:#2962ff; }
  #chart-wrap { width:100%; height:320px; border-radius:8px; overflow:hidden; position:relative; }
  .aviso-item { background:#0d1117; border:1px solid #21262d; border-left:3px solid #e3b341; padding:7px 9px; border-radius:6px; margin-top:6px; font-size:11px; }
  .aviso-up { border-left-color:#3fb950; } .aviso-down { border-left-color:#ff7b72; }
</style></head>
<body>
  <div class="header"><div><span class="badge">AM PRO</span> <strong id="precio">--</strong></div><div id="reloj" class="reloj">05:00</div></div>
  <div id="senalCard" class="card senal-box neutro"><div id="senalTxt">CONECTANDO...</div><div id="detalleTxt" style="font-size:11px; font-weight:400; margin-top:4px; color:#c9d1d9;">--</div><div id="preavisoTxt" style="font-size:10px; margin-top:4px; color:#8b949e;">--</div></div>
  <div class="card">
    <div class="toolbar">
      <div style="display:flex; gap:4px;"><button id="btn1m" class="btn" onclick="cambiarTF('1m')">1M</button><button id="btn5m" class="btn active" onclick="cambiarTF('5m')">5M</button><button id="btn15m" class="btn" onclick="cambiarTF('15m')">15M</button><button id="btnNiveles" class="btn active" onclick="toggleNiveles()">Caja</button><button id="btnSR" class="btn active" onclick="toggleSR()">S/R</button></div>
      <div style="display:flex; gap:4px;"><button class="btn" onclick="centrarGrafico()">Centrar</button><button class="btn" onclick="probarTelegram()">TG</button></div>
    </div>
    <div id="chart-wrap"></div>
  </div>
  <div class="card"><div style="display:flex; justify-content:space-between; font-size:12px;"><strong>Notificaciones</strong><span id="tgStatus" style="color:#8b949e;">--</span></div><div id="listaAvisos" style="margin-top:6px; color:#8b949e; font-size:11px;">Sin alertas recientes.</div></div>"""
HTML_PANEL_JS = """
<script>
let tfActual = '5m', mostrarNiveles = true, mostrarSR = true, lineasPrecio = new Array();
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
function cambiarTF(tf) {
  tfActual = tf;
  const tfs = new Array('1m', '5m', '15m');
  for (let i = 0; i < tfs.length; i++) {
    document.getElementById('btn' + tfs[i]).classList.toggle('active', tf === tfs[i]);
  }
  actualizar();
}
function toggleNiveles() { mostrarNiveles = !mostrarNiveles; document.getElementById('btnNiveles').classList.toggle('active', mostrarNiveles); actualizar(); }
function toggleSR() { mostrarSR = !mostrarSR; document.getElementById('btnSR').classList.toggle('active', mostrarSR); actualizar(); }
function centrarGrafico() { chart.timeScale().fitContent(); }
async function probarTelegram() { const d = await (await fetch('/api/test_tg')).json(); alert(d.mensaje); actualizar(); }
function dibujarLineas(d) {
  for (let i = 0; i < lineasPrecio.length; i++) { candleSeries.removePriceLine(lineasPrecio[i]); }
  lineasPrecio = new Array();
  if (mostrarNiveles) {
    if (d.confirmacion) lineasPrecio.push(candleSeries.createPriceLine({ price: d.confirmacion, color: '#e3b341', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Conf' }));
    if (d.invalidacion) lineasPrecio.push(candleSeries.createPriceLine({ price: d.invalidacion, color: '#ff7b72', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Inval' }));
  }
  if (d.linea_entrada) {
    lineasPrecio.push(candleSeries.createPriceLine({ price: d.linea_entrada, color: '#ffffff', lineWidth: 1, lineStyle: 0, axisLabelVisible: true, title: '' }));
  }
}
async function actualizar() {
  try {
    const d = await (await fetch('/api/datos?tf=' + tfActual)).json();
    if (d.error) return;
    document.getElementById('precio').innerText = 'BTC ' + d.precio.toFixed(1);
    document.getElementById('reloj').innerText = d.reloj;
    document.getElementById('senalCard').className = 'card senal-box ' + d.tipo;
    document.getElementById('senalTxt').innerText = d.senal;
    document.getElementById('detalleTxt').innerText = d.detalle;
    document.getElementById('preavisoTxt').innerText = d.preaviso;
    candleSeries.setData(d.velas);
    ema9Series.setData(d.ema9_serie);
    ema21Series.setData(d.ema21_serie);
    ema50Series.setData(d.ema50_serie);
    candleSeries.setMarkers(d.marcadores ? d.marcadores : new Array());
    dibujarLineas(d);
    document.getElementById('tgStatus').innerText = d.tg_ok ? '🟢 TG OK' : '🔴 Sin Token';
    const lista = document.getElementById('listaAvisos');
    if (!d.avisos || d.avisos.length === 0) {
      lista.innerHTML = 'Sin alertas recientes.';
    } else {
      let h = '';
      for (let i = 0; i < d.avisos.length; i++) {
        const a = d.avisos[i];
        h += '<div class="aviso-item aviso-' + a.direccion + '"><div>' + a.categoria + ' • ' + a.hora + '</div><strong>' + a.titulo + '</strong><div>' + a.subtitulo + '</div></div>';
      }
      lista.innerHTML = h;
    }
  } catch (e) {}
}
window.addEventListener('resize', function() { chart.applyOptions({ width: document.getElementById('chart-wrap').clientWidth }); });
setInterval(actualizar, 5000);
actualizar();
</script>"""
HTML_PANEL_OVERLAYS = """
<style>
  #caja-estructural-box { position:absolute; display:none; pointer-events:none; border:1.5px dashed #F1C40F; background:rgba(241,196,15,0.08); box-sizing:border-box; z-index:12; border-radius:3px; }
  #sr-overlay-layer { position:absolute; inset:0; pointer-events:none; z-index:11; overflow:hidden; }
  .sr-line { position:absolute; height:1px; opacity:0.9; }
  .sr-pill { position:absolute; right:6px; top:-9px; font-size:9px; font-weight:700; padding:1px 6px; border-radius:999px; background:rgba(11,14,20,0.92); border:1px solid currentColor; white-space:nowrap; }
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
  dibujarLineas = function(d) { ultDatos = d; origDibujar(d); renderOverlays(); };
  chart.timeScale().subscribeVisibleLogicalRangeChange(renderOverlays);
})();
</script></body></html>"""

HTML_PANEL = HTML_PANEL_HEAD + HTML_PANEL_JS + HTML_PANEL_OVERLAYS
HTML_LIGERO = """<!DOCTYPE html>
<html lang="es"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARRAIZ LITE</title>
<style>
  body { background:#0b0e14; color:#f0f6fc; font-family:system-ui,sans-serif; margin:0; padding:10px; }
  .top { display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; }
  .card { background:#131722; border:1px solid #2a2e39; border-radius:10px; padding:10px; margin-bottom:8px; font-size:12px; }
  .up { border-color:#2ea043; color:#3fb950; }
  .down { border-color:#f85149; color:#ff7b72; }
  .neutro { border-color:#d4ac0d; color:#e3b341; }
  .item { background:#0d1117; border-left:3px solid #e3b341; padding:6px 8px; border-radius:6px; margin-top:6px; font-size:11px; }
</style></head>
<body>
  <div class="top"><strong id="precio">BTC --</strong><strong id="reloj" style="color:#58a6ff;">05:00</strong></div>
  <div id="box" class="card neutro"><strong id="senal">CARGANDO...</strong><div id="det" style="color:#c9d1d9;margin-top:4px;">--</div><div id="pre" style="color:#8b949e;margin-top:4px;font-size:11px;">--</div></div>
  <div class="card"><strong>Últimas alertas</strong><div id="avisos">--</div></div>
<script>
async function tick() {
  try {
    const d = await (await fetch('/api/datos?tf=5m')).json();
    if (d.error) return;
    document.getElementById('precio').innerText = 'BTC ' + d.precio.toFixed(1);
    document.getElementById('reloj').innerText = d.reloj;
    document.getElementById('box').className = 'card ' + d.tipo;
    document.getElementById('senal').innerText = d.senal;
    document.getElementById('det').innerText = d.detalle;
    document.getElementById('pre').innerText = d.preaviso;
    const html = (d.avisos || new Array()).slice(0, 8).map(function(a) {
      return '<div class="item"><strong>' + a.titulo + '</strong><br>' + a.hora + ' • ' + a.subtitulo + '</div>';
    }).join('');
    document.getElementById('avisos').innerHTML = html || 'Sin alertas aún.';
  } catch (e) {}
}
setInterval(tick, 5000);
tick();
</script></body></html>"""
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
                for upd in (resp.get("result") or list()):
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
                        enviar_tg_directo("▶️ BOT REACTIVADO Y VIGILANDO.\n6 Motores libres en 5M y 15M.")
                    elif texto == "/radar off":
                        ESTADO["radar_activo"] = False
                        enviar_tg_directo("🔕 AVISOS DE PROXIMIDAD SILENCIADOS.\nSolo recibirás entradas y cierres.")
                    elif texto == "/radar on":
                        ESTADO["radar_activo"] = True
                        enviar_tg_directo("🔭 AVISOS DE PROXIMIDAD 5M / 15M ACTIVADOS.")
                    elif texto == "/estado":
                        verificar_reset_diario()
                        estado_txt = "PAUSADO" if ESTADO["pausa_manual"] else "ACTIVO 24/7"
                        racha_5m = texto_racha_tf("5M")
                        racha_15m = texto_racha_tf("15M")
                        wt = ESTADO["wins_5m"] + ESTADO["wins_15m"]
                        lt = ESTADO["loss_5m"] + ESTADO["loss_15m"]
                        eft = round((wt / (wt + lt)) * 100, 1) if (wt + lt) > 0 else 0.0
                        lineas_m = list()
                        for m in MOTORES_BASE:
                            st = ESTADO["motores_stats"].get(m, {"w": 0, "l": 0})
                            tot = st["w"] + st["l"]
                            pct = round((st["w"] / tot) * 100, 1) if tot > 0 else 0.0
                            corto = m.split(" ", 1)[0]
                            lineas_m.append(f"{corto}: {st['w']}W/{st['l']}L ({pct}%)")
                        resumen_motores = "\n".join(lineas_m)
                        enviar_tg_directo(
                            f"📊 ESTADO • ARRAIZ MOISÉS PRO\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"⚙️ Motor: {estado_txt} (Uptime: {formato_uptime()})\n"
                            f"🧭 Régimen: {ESTADO['regimen']}\n"
                            f"✅ Conf. Caja: {ESTADO['confirmacion']} | 🛑 Inval: {ESTADO['invalidacion']}\n"
                            f"🏆 Racha 5M: {racha_5m}\n"
                            f"⚪ Racha 15M: {racha_15m}\n"
                            f"📈 Global: {wt}W y {lt}L ({eft}%)\n"
                            f"🧩 Motores hoy:\n{resumen_motores}"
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

@app.route("/lite")
@requires_auth
def lite():
    return render_template_string(HTML_LIGERO)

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
        f"🧭 Motores 5M + 15M: Ruptura + Pullback + Rango + Rechazo Mecha + Giro RSI7 + Tendencia/Patrón\n"
        f"🎯 Puntaje objetivo: 0 a 100 pts (Confiable >= 75)\n"
        f"⏱️ Uptime actual: {formato_uptime()}\n"
        f"📲 Comandos: /estado | /pausa | /activar | /radar off | /radar on"
    )
    registrar_aviso("Prueba del sistema", "up", "MOTOR SISTEMÁTICO ACTIVO ✅", "Multi-Régimen 5M y 15M listo.", msg_tg=msg_prueba)
    return jsonify({"mensaje": "✅ Alerta de prueba enviada. Revisa tu Telegram."})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
