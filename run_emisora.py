#!/usr/bin/env python3
"""
Redimidos Radio Imaging 2.0 — Spot automático de Radio Redimidos por Jesús (run_emisora.py).

Qué incluye:
  - Amplio repertorio de frases cristianas, bendiciones para la familia/hogar y palabras de fe según la hora.
  - Dúo dinámico (Elena y Tomás combinados en cada spot) con separador de transición FM en el medio.
  - Vocal FX aleatorios en la última frase (Eco Ping-Pong FM, Glitch Stutter + Eco, Filtro Radio o Limpio).
  - Canción instrumental de fondo y efectos climáticos según observaciones METAR SARE y estimaciones Open-Meteo.
  - Cinco franjas sonoras, historial de frases, validación del MP3 y modo local.
"""

import argparse
import json
import math
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
import asyncio
import glob
import io
import os
import random
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import requests
from pydub import AudioSegment

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------

NOMBRE_EMISORA = os.environ.get("NOMBRE_EMISORA", "Radio Redimidos por Jesús").strip()
VELOCIDAD_VOZ = os.environ.get("VELOCIDAD_VOZ", "").strip()

CIUDAD = "Resistencia"
LAT = -27.4514
LON = -58.9867
ZONA_HORARIA = ZoneInfo("America/Argentina/Buenos_Aires")

LOCAL_MP3 = "clima.mp3"
REMOTE_FILENAME = "clima.mp3"

ASSETS_DIR = "assets"
EXTENSIONES = (".mp3", ".wav", ".ogg", ".m4a", ".flac")
SR = 44100

REFERENCIA_RMS_DB = -18.5
EFECTOS_DB = -1.8
AMBIENTE_DB = -8.0
CAMA_EXTERNA_DB = -8.5

# ---------------------------------------------------------------------------
# Diccionarios y Funciones de Tiempo
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Horario argentino, repertorio y meteorología con validación de antigüedad
# ---------------------------------------------------------------------------
MOMENTOS = ('manana', 'mediodia', 'siesta', 'tarde', 'noche')
HISTORIAL = os.environ.get('REDIMIDOS_HISTORIAL', '.redimidos_history.json')
HIST = {}
PENDIENTES = {}


def cargar_historial():
    global HIST
    try:
        with open(HISTORIAL, encoding='utf-8') as f:
            datos = json.load(f)
        HIST = datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        HIST = {}
    PENDIENTES.clear()


def guardar_historial():
    HIST.update(PENDIENTES)
    try:
        with open(HISTORIAL + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(HIST, f, ensure_ascii=False)
        os.replace(HISTORIAL + '.tmp', HISTORIAL)
    except OSError as e:
        print(f'No se pudo guardar historial: {e}', file=sys.stderr)


def elegir(grupo, opciones):
    clave = NOMBRE_EMISORA + ':' + grupo
    usados = PENDIENTES.get(clave, HIST.get(clave, []))
    if not isinstance(usados, list):
        usados = []
    disponibles = [x for x in opciones if x not in usados]
    elegido = random.choice(disponibles or opciones)
    PENDIENTES[clave] = ([x for x in usados if x != elegido] + [elegido])[-min(8, max(1, len(opciones)-1)):]
    return elegido


def momento_del_dia(hora_actual):
    if 6 <= hora_actual < 12: return 'manana'
    if 12 <= hora_actual < 14: return 'mediodia'
    if 14 <= hora_actual < 17: return 'siesta'
    if 17 <= hora_actual < 20: return 'tarde'
    return 'noche'


def hora_en_espanol(hora, minuto):
    h = hora % 12 or 12
    inicio = 'Es la una' if h == 1 else f'Son las {h}'
    if minuto == 15: inicio += ' y cuarto'
    elif minuto == 30: inicio += ' y media'
    elif minuto: inicio += f' y {minuto}'
    franja = ('de la madrugada' if hora < 6 else 'de la mañana' if hora < 12 else
              'del mediodía' if hora == 12 else 'de la tarde' if hora < 20 else 'de la noche')
    return f'{inicio} {franja}'


SALUDOS = {
'manana': [
'Buen día, ¿cómo arrancaste?', 'Qué lindo encontrarnos esta mañana.', 'Buen día, prepará el mate que seguimos juntos.',
'Ya estamos del otro lado de la radio. Buen día.', 'Un saludo para los que ya salieron a trabajar.', 'Si recién te levantás, bienvenido a esta mañana de radio.',
'Buen día, Resistencia. Qué gusto acompañarte.', 'Para los que están en casa y los que andan en la calle, muy buen día.',
'¿Ya desayunaste? Nosotros seguimos haciendo radio para vos.', 'Arrancamos esta mañana con ganas de compartir buena música.',
'Buen día a quienes empiezan temprano su jornada.', 'Gracias por hacernos un lugar en tu mañana.'],
'mediodia': [
'Buen mediodía, ¿cómo viene esa jornada?', 'Hacemos una pausa y repasamos cómo está el tiempo.', 'Un saludo a quienes están preparando el almuerzo.',
'Si estás volviendo a casa para comer, te acompañamos.', 'Qué lindo compartir este ratito del mediodía.', 'Seguimos al aire, mientras vos seguís con tus cosas.',
'Llegamos al mediodía y nos encontramos otra vez.', 'Para los que recién tienen un ratito libre, buen mediodía.',
'¿Ya se armó la mesa en casa?', 'Entre una cosa y otra, hacemos lugar para la radio.', 'Un abrazo a los que siguen trabajando a esta hora.', 'Acá estamos, acompañándote también al mediodía.'],
'siesta': [
'Buenas tardes, vamos entrando en ese ratito de siesta.', '¿Un mate o unos minutos de descanso? Acá seguimos.', 'Un abrazo a quienes están trabajando mientras otros descansan.',
'Si estás en casa, gracias por dejarnos acompañarte.', 'Nos encontramos en plena siesta chaqueña.', 'Bajamos un poquito el ritmo, pero la radio sigue.',
'Qué bueno tener un ratito para escuchar música.', 'Buenas tardes a los que recién terminan de almorzar.',
'Si todavía te quedan cosas por hacer, acá estamos.', 'Una pausa en medio del día nunca viene mal.', 'Seguimos con vos en esta parte de la tarde.', '¿Cómo te trata la tarde por ahí?'],
 'tarde': [
'Buenas tardes, ¿cómo viene lo que queda del día?', 'Un saludo a los que están volviendo del trabajo.', 'Si vas camino a casa, te hacemos compañía.',
'La tarde sigue y nosotros seguimos al aire.', 'Qué gusto encontrarnos de nuevo.', 'Para los que están preparando el mate de la tarde, un abrazo.',
'Si todavía andás haciendo trámites o trabajando, buenas tardes.', 'Vamos acompañando las últimas horas de la tarde.',
'¿Ya pudiste hacer una pausa hoy?', 'Gracias por compartir un pedacito de tu tarde con nosotros.', 'Un saludo a todos los que nos escuchan desde el Chaco.', 'Seguimos haciendo radio mientras vos seguís con tu día.'],
'noche': [
'Buenas noches, qué lindo encontrarnos a esta hora.', 'Un abrazo para quienes todavía están despiertos.', 'Si estás en casa, gracias por elegirnos.',
'Seguimos del otro lado de la radio, también de noche.', 'Un saludo especial a quienes trabajan en el turno de noche.', 'Qué bueno compartir música a esta hora.',
'Para quienes están en viaje y para quienes descansan, acá estamos.', 'Buenas noches, ¿cómo estuvo tu día?',
'Si todavía no encontraste un momento de tranquilidad, quedate un ratito.', 'A los que nos acompañan hasta tarde, muchas gracias.', 'No importa la hora, seguimos haciendo radio para vos.', 'Un abrazo a quienes escuchan en silencio, desde casa.']}

CIERRES = {
'manana': [
'Antes de seguir con tus cosas, regalate un momento para agradecerle a Dios.', 'Que el Señor te dé paciencia para lo que hoy no salga como esperabas.', 'Poné en manos de Jesús eso que te preocupa desde temprano.',
'Que tengas una jornada en paz, en casa o en el trabajo.', 'Hoy también podés empezar de nuevo. Recordalo.', 'Pedile al Señor sabiduría para las decisiones de este día.',
'Que no te falte una palabra amable para alguien que la necesite.', 'Que Dios cuide a los que salen temprano y a los que esperan en casa.', 'Empezar el día con una oración hace bien.',
'No hace falta resolver todo hoy. Caminá con fe, paso a paso.', 'Que el amor de Cristo se note en las pequeñas cosas que hagas.', 'Ojalá encuentres un motivo para dar gracias en esta mañana.'],
'mediodia': [
'Si te sentás a la mesa, acordate de agradecer por el alimento.', 'Que Dios bendiga esa mesa y a quienes se sientan alrededor.', 'En medio de tanto movimiento, también hay lugar para una oración.',
'Que el Señor renueve tus fuerzas para lo que queda del día.', 'Si la mañana fue difícil, todavía queda camino por delante.', 'Compartí una palabra de aliento con quien tengas cerca.',
'Que haya paz en tu casa, aun cuando el día venga complicado.', 'Acordate de los que hoy no tienen lo necesario y necesitan una mano.', 'Que Jesús te acompañe en lo sencillo de cada día.',
'Date un minuto para respirar y agradecer por lo que sí tenés.', 'Que Dios te dé serenidad para continuar con tu jornada.', 'No todo tiene que resolverse a las corridas. Que el Señor te acompañe.'],
'siesta': [
'Si podés descansar un rato, aprovechalo. También es bueno hacer una pausa.', 'Que el Señor te regale un momento de paz en medio de la tarde.', 'A veces una canción nos ayuda a volver a poner el corazón en Dios.',
'Si hoy llevás una preocupación encima, podés hablar con Jesús de eso.', 'Que Dios cuide a los que están trabajando y a los que descansan.', 'Tomate un ratito para pensar en las personas que querés.',
'Que la tranquilidad de este momento te acompañe el resto del día.', 'No tenés que llevar cada carga en silencio. Buscá compañía si la necesitás.', 'Que el Señor te dé ánimo para seguir, sin apurarte.',
'Si tenés un ratito libre, compartilo con alguien que lo necesite.', 'Agradezcamos también por esos pequeños momentos de descanso.', 'Que la paz de Cristo encuentre lugar en tu casa esta tarde.'],
 'tarde': [
'Sea como haya sido tu día, siempre podemos ponerlo delante del Señor.', 'Que Dios cuide tu regreso a casa.', 'Si algo quedó pendiente, mañana será otra oportunidad para intentarlo.',
'Ojalá puedas compartir un rato con tu familia o con alguien querido.', 'Que el Señor te dé paciencia para las últimas tareas del día.', 'No te olvides de agradecer por aquello que hoy salió bien.',
'Si alguien te espera en casa, regalale un momento de tu tiempo.', 'Que Jesús te acompañe también en los viajes y las vueltas de cada día.', 'A veces escuchar al otro es una forma sencilla de mostrar amor.',
'Que el cansancio no te quite las ganas de hacer el bien.', 'Si el día no fue fácil, no pierdas la esperanza.', 'Que el amor de Dios se haga presente en tu tarde.'],
'noche': [
'Antes de descansar, entregale al Señor aquello que no pudiste resolver.', 'Que Dios cuide tu casa y a cada persona que querés.', 'Si tuviste un día difícil, no hace falta que escondas lo que sentís al orar.',
'Que tengas un descanso tranquilo cuando llegue tu momento de dormir.', 'Para quienes siguen trabajando, que el Señor les dé fuerzas.', 'Agradecé por lo vivido y dejá en manos de Dios lo que viene.',
'Si estás pasando una noche difícil, buscá a alguien de confianza con quien hablar.', 'Que la paz de Jesús acompañe tu noche.', 'Mañana habrá nuevas oportunidades. Por ahora, permitite descansar si podés.',
'Que Dios acompañe a quienes están lejos de sus familias.', 'Un momento de oración también puede acompañarte en el silencio.', 'Si alguien necesita de tu oración esta noche, acordate de esa persona.']}

PUENTES = [
'Vamos con los datos del tiempo.', 'Te contamos cómo está el tiempo.', 'Antes de la próxima canción, repasamos el tiempo.', 'Ahora, un vistazo al tiempo en Resistencia.',
'Para que tengas a mano el dato del tiempo.', 'Y de paso, te actualizamos la información del tiempo.', 'Estos son los datos que tenemos para Resistencia.',
'Si estás por salir, te contamos cómo está el tiempo.', 'Hacemos una actualización rápida del tiempo.', 'También tenemos información meteorológica para vos.',
'Vamos a ver qué temperatura tenemos.', 'Te dejamos el dato del tiempo antes de seguir con la música.']

REMATES = [
'Seguimos juntos en {radio}.', 'Gracias por elegir {radio}.', 'Quedate con nosotros, en {radio}.', 'Acá, en {radio}, seguimos compartiendo música.',
'Seguí escuchando {radio}.', 'Te acompañamos desde {radio}.', 'Esto es {radio}.', 'Seguimos con más música en {radio}.',
'Un abrazo de parte de {radio}.', 'No te vayas, sigue la música en {radio}.', 'Nos encontramos en {radio}.', 'Seguimos al aire en {radio}.']

COMENTARIOS = {
'calor_extremo': ['El calor está fuerte. Si podés, evitá el sol directo.', 'Está para tener agua a mano.', 'Cuidate del calor si tenés que salir.', 'Buscá un lugar fresco cuando puedas.', 'A esta hora conviene hidratarse bien.', 'No te olvides del agua, especialmente si estás trabajando afuera.'],
'calor': ['Se siente el calor en Resistencia.', 'Una temperatura alta para esta hora.', 'Está bastante cálido afuera.', 'Si salís, llevá agua.', 'El calor se hace notar.', 'Con estas temperaturas, viene bien una pausa a la sombra.'],
'pesado': ['Se siente bastante pesado el ambiente.', 'El calor y la humedad se hacen notar.', 'Está bastante húmedo y cálido.', 'Si estás afuera, acordate de hidratarte.', 'Con esta humedad, el calor puede sentirse más.', 'Una combinación de calor y humedad bien chaqueña.'],
'frio': ['Si vas a salir, llevate algo de abrigo.', 'Está fresquito afuera.', 'Una temperatura baja para andar sin abrigo.', 'Conviene abrigarse si salís de casa.', 'El aire está frío a esta hora.', 'No está de más tener un abrigo a mano.'],
'agradable': ['Una temperatura bastante agradable a esta hora.', 'Por temperatura, tenemos un ambiente templado.', 'No tenemos calor intenso en este momento.', 'Una temperatura moderada por acá.', 'El dato de temperatura viene bastante tranquilo.', 'Estamos con una temperatura templada.'],
'lluvia': ['Si vas a salir, llevate el paraguas.', 'Cuidado con las calles mojadas.', 'Si manejás, dejá más distancia.', 'Salí con un poquito más de tiempo si está en tus planes.', 'No te olvides de protegerte de la lluvia.', 'Si estás en viaje, manejá con precaución.'],
 'tormenta': ['Si escuchás truenos, buscá refugio en un lugar cerrado.', 'Evitá quedarte bajo los árboles durante la tormenta.', 'Si tenés que circular, extremá las precauciones.', 'Si estás afuera, procurá resguardarte.', 'No cruces calles inundadas.', 'Prestá atención a los avisos oficiales del tiempo.'],
 'viento': ['Si vas en moto o bicicleta, tené precaución con el viento.', 'El viento se hace notar.', 'Cuidado con los objetos sueltos al aire libre.', 'Si estás por salir, tené presente el viento.', 'Conviene manejar con precaución.', 'Asegurá las cosas livianas que tengas afuera.'],
 'rafagas': ['Hay ráfagas importantes; cuidado si estás en la calle.', 'Si podés, asegurá los objetos sueltos del patio.', 'Atención a las ráfagas si vas en bicicleta o moto.', 'Con estas ráfagas, conviene conducir con cuidado.', 'Mantenete atento al viento si estás al aire libre.', 'Prestá atención a las condiciones del tiempo antes de salir.'],
 'niebla': ['Si manejás, reducí la velocidad y usá las luces bajas.', 'Atención si circulás por la ruta.', 'La visibilidad puede estar reducida.', 'Dejá más distancia si vas manejando.', 'Con niebla, evitá las luces altas.', 'Si salís a la ruta, manejá con cuidado.'],
 'refresca': ['Los registros muestran que está bajando la temperatura.', 'De a poquito empieza a refrescar, según los últimos datos.', 'Tenemos una temperatura menor que en el registro anterior.', 'Se registra un descenso de temperatura.'],
 'sube': ['La temperatura viene subiendo según los últimos registros.', 'Tenemos algunos grados más que en el registro anterior.', 'Los datos muestran un aumento de temperatura.', 'Se registra una suba de temperatura.'],
}

CODIGOS_CLIMA = {0:'cielo despejado',1:'cielo mayormente despejado',2:'cielo parcialmente nublado',3:'cielo cubierto',45:'niebla',48:'niebla con escarcha',51:'llovizna débil',53:'llovizna moderada',55:'llovizna intensa',56:'llovizna helada',57:'llovizna helada intensa',61:'lluvia débil',63:'lluvia moderada',65:'lluvia intensa',66:'lluvia helada',67:'lluvia helada intensa',71:'nieve débil',73:'nieve moderada',75:'nieve intensa',77:'granos de nieve',80:'chubascos débiles',81:'chubascos moderados',82:'chubascos fuertes',85:'chubascos de nieve',86:'chubascos de nieve fuertes',95:'tormenta eléctrica',96:'tormenta con granizo',99:'tormenta fuerte con granizo'}


def numero(x, minimo, maximo):
    try:
        if isinstance(x, bool): return None
        x = float(x)
        return x if math.isfinite(x) and minimo <= x <= maximo else None
    except (ValueError, TypeError): return None


def fecha(x):
    try:
        if isinstance(x, (int, float)): return datetime.fromtimestamp(x, timezone.utc)
        d = datetime.fromisoformat(x.replace('Z', '+00:00'))
        return d if d.tzinfo else d.replace(tzinfo=ZONA_HORARIA)
    except (ValueError, TypeError, AttributeError, OSError, OverflowError): return None


def reciente(d, ahora, minutos):
    return d is not None and -120 <= (ahora-d).total_seconds() <= minutos*60


def consultar(url, params, intentos=3):
    for i in range(intentos):
        try:
            r = requests.get(url, params=params, timeout=(5, 12), headers={'User-Agent':'RedimidosWeather/2.0'})
            if r.status_code == 204: return None
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            print(f'Consulta meteorológica {i+1}/{intentos}: {e}', file=sys.stderr)
            if i+1 < intentos: time.sleep(2*(i+1))
    return None


def modelo(data, ahora):
    if not isinstance(data, dict): return None
    c = data.get('current') or {}
    d = fecha(c.get('time'))
    t = numero(c.get('temperature_2m'), -30, 60)
    if t is None or not reciente(d, ahora, 45): return None
    codigo = numero(c.get('weather_code'), 0, 99)
    salida = dict(source='Open-Meteo', observed=d, temp=t, apparent=numero(c.get('apparent_temperature'), -50, 75),
                  humidity=numero(c.get('relative_humidity_2m'), 0, 100), wind=numero(c.get('wind_speed_10m'), 0, 250),
                  gust=numero(c.get('wind_gusts_10m'), 0, 350), code=codigo, trend=None,
                  is_day=c.get('is_day') if c.get('is_day') in (0,1) else None)
    # Tendencia de la misma serie del modelo, sin mezclar estaciones.
    h = data.get('hourly') or {}
    previos = [(fecha(f), numero(v, -30, 60)) for f,v in zip(h.get('time',[]), h.get('temperature_2m',[]))]
    previos = [(f,v) for f,v in previos if f is not None and v is not None and 55 <= (d-f).total_seconds()/60 <= 120]
    if previos: salida['trend'] = t-max(previos, key=lambda x:x[0])[1]
    return salida


def codigo_metar(r):
    wx = str(r.get('wxString') or '').upper()
    if 'TS' in wx or 'VCTS' in wx:
        # Tormenta cercana no implica tormenta encima de la estación.
        if 'VCTS' in wx and not any(re.match(r'^[+-]?TS', x) for x in wx.split()): return None
        return 96 if 'GR' in wx or 'GS' in wx else 95
    if 'FZRA' in wx: return 66
    if 'FZDZ' in wx: return 56
    if 'SHRA' in wx: return 82 if '+SHRA' in wx else 80 if '-SHRA' in wx else 81
    if 'RA' in wx and 'VC' not in wx: return 65 if '+RA' in wx else 61 if '-RA' in wx else 63
    if 'DZ' in wx: return 55 if '+DZ' in wx else 51 if '-DZ' in wx else 53
    if 'SN' in wx: return 73
    if 'FG' in wx or 'BR' in wx: return 45
    if wx and wx not in ('NSW',): return None
    nubes = [str(x.get('cover','')).upper() for x in (r.get('clouds') or []) if isinstance(x, dict)]
    if 'OVC' in nubes or 'VV' in nubes: return 3
    if 'BKN' in nubes or 'SCT' in nubes: return 2
    if 'FEW' in nubes: return 1
    if set(nubes) & {'CLR','SKC','NSC','NCD','CAVOK'} or ' CAVOK ' in str(r.get('rawOb','')): return 0
    return None


def estacion(data, ahora):
    if not isinstance(data, list): return None
    filas = []
    for r in data:
        if not isinstance(r, dict) or r.get('icaoId') != 'SARE': continue
        d = fecha(r.get('obsTime') or r.get('reportTime'))
        t = numero(r.get('temp'), -30, 60)
        if d and t is not None: filas.append((d,t,r))
    if not filas: return None
    d,t,r = max(filas, key=lambda x:x[0])
    if not reciente(d, ahora, 75): return None
    dew = numero(r.get('dewp'), -50, 60)
    hum = None
    if dew is not None and dew <= t+0.5:
        hum = min(100, 100*math.exp(17.625*dew/(243.04+dew)-17.625*t/(243.04+t)))
    wind = numero(r.get('wspd'), 0, 150)
    gust = numero(r.get('wgst'), 0, 190)
    previos = [(f,v) for f,v,_ in filas if 45 <= (d-f).total_seconds()/60 <= 120]
    return dict(source='METAR SARE', observed=d, temp=t, apparent=None, humidity=hum,
                wind=wind*1.852 if wind is not None else None, gust=gust*1.852 if gust is not None else None,
                code=codigo_metar(r), trend=t-max(previos,key=lambda x:x[0])[1] if previos else None, is_day=None)


def seleccionar_clima(m, s):
    if not s: return m
    if m:
        delta = abs(s['temp']-m['temp'])
        print(f"Comparación: METAR {s['temp']}°C / modelo {m['temp']}°C (diferencia {delta:.1f}°C)")
        # Diferencia grande: conservar medición identificada, no mezclar ni promediar.
        # La térmica del modelo solo se agrega con identificación explícita y buena concordancia.
        if delta <= 1.5 and abs((s['observed']-m['observed']).total_seconds()) <= 1800:
            s['model_apparent'] = m['apparent']
        s['is_day'] = m['is_day']
    return s


def obtener_clima():
    params = {'latitude':LAT,'longitude':LON,'timezone':'America/Argentina/Buenos_Aires',
              'current':'temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,wind_gusts_10m,weather_code,is_day',
              'hourly':'temperature_2m','past_days':1,'forecast_days':1,'temperature_unit':'celsius','wind_speed_unit':'kmh'}
    # Fuentes independientes; un error no cancela la otra.
    with ThreadPoolExecutor(max_workers=2) as executor:
        fm = executor.submit(consultar,'https://api.open-meteo.com/v1/forecast',params)
        fs = executor.submit(consultar,'https://aviationweather.gov/api/data/metar',{'ids':'SARE','format':'json','hours':3})
        raw_m,raw_s = fm.result(),fs.result()
    ahora = datetime.now(ZONA_HORARIA)
    resultado = seleccionar_clima(modelo(raw_m, ahora), estacion(raw_s, ahora))
    print('Datos seleccionados:', resultado if resultado else 'Sin datos recientes; solo hora y mensaje.')
    return resultado


def analizar_estado_clima(data):
    if not data: return 'desconocido'
    c = data.get('code')
    if c in (95,96,99): return 'tormenta'
    if c in (51,53,55,56,57,61,63,65,66,67,80,81,82): return 'lluvia'
    if c in (45,48): return 'niebla'
    if (data.get('gust') or 0) >= 45 or (data.get('wind') or 0) >= 25: return 'viento'
    if c in (2,3): return 'nublado'
    if c in (0,1): return 'despejado'
    return 'desconocido'


def comentario_clima(data):
    if not data: return ''
    t, h = data['temp'], data.get('humidity')
    estado = analizar_estado_clima(data)
    if estado in ('tormenta','lluvia','niebla'): grupo = estado
    elif (data.get('gust') or 0) >= 45: grupo = 'rafagas'
    elif estado == 'viento': grupo = 'viento'
    elif max(t,data.get('apparent') or t) >= 38: grupo = 'calor_extremo'
    elif t >= 28 and h is not None and h >= 65: grupo = 'pesado'
    elif t >= 30: grupo = 'calor'
    elif t <= 13: grupo = 'frio'
    elif (data.get('trend') or 0) <= -2: grupo = 'refresca'
    elif (data.get('trend') or 0) >= 2: grupo = 'sube'
    elif 18 <= t <= 26: grupo = 'agradable'
    else: return ''
    return elegir('clima:'+grupo,COMENTARIOS[grupo])


def grados(x):
    # Enteros para locución: METAR suele reportar temperatura en grados enteros.
    n = math.floor(abs(x)+0.5)
    return f'{n} grados bajo cero' if x < 0 and n else f'{n} grado' if n == 1 else f'{n} grados'


def armar_dialogo_spot(data, ahora=None):
    ahora = ahora or datetime.now(ZONA_HORARIA)
    momento = momento_del_dia(ahora.hour)
    saludo = elegir('saludo:'+momento,SALUDOS[momento])
    if ahora.hour < 6:
        # Evitar referencias a terminar el día si es madrugada.
        saludo = elegir('madrugada',['Buen día a los que ya están despiertos.','Un saludo a quienes nos escuchan de madrugada.','Seguimos al aire, también a esta hora.','Un abrazo a los que trabajan de madrugada.'])
    hora = hora_en_espanol(ahora.hour,ahora.minute)
    if data:
        temp = grados(data['temp'])
        desc = CODIGOS_CLIMA.get(data.get('code'))
        if data['source'] == 'METAR SARE':
            plantillas = ['El último registro del aeropuerto de Resistencia marca {temp}.',
                          'Tenemos {temp} en el aeropuerto de Resistencia, según el último reporte.',
                          'Desde el aeropuerto de Resistencia, el dato de temperatura: {temp}.',
                          'En el aeropuerto de Resistencia, la última medición fue de {temp}.']
        else:
            plantillas = ['En Resistencia tenemos una temperatura estimada de {temp}.',
                          'El dato estimado para Resistencia es de {temp}.',
                          'Para Resistencia, el dato del momento es de {temp}, aproximadamente.',
                          'La estimación de temperatura para la ciudad: {temp}.']
        clima = elegir('temperatura:'+data['source'],plantillas).format(temp=temp)
        if desc:
            clima += ' ' + elegir('descripcion',['El reporte indica {desc}.','Tenemos {desc}, según el reporte.','Las condiciones indican {desc}.']).format(desc=desc)
        extras = []
        if data.get('apparent') is not None and abs(data['apparent']-data['temp']) >= 2:
            extras.append(f'La sensación térmica estimada es de {grados(data["apparent"])}.')
        elif data.get('model_apparent') is not None and abs(data['model_apparent']-data['temp']) >= 3:
            extras.append(f'Para la ciudad, el modelo meteorológico estima una sensación térmica de {grados(data["model_apparent"])}.')
        if data.get('humidity') is not None:
            extras.append(f'La humedad ronda el {round(data["humidity"])} por ciento.')
        if (data.get('gust') or 0) >= 45:
            extras.insert(0,f'Ráfagas de hasta {round(data["gust"])} kilómetros por hora.')
        elif (data.get('wind') or 0) >= 25:
            extras.insert(0,f'Viento de {round(data["wind"])} kilómetros por hora.')
        clima += ' ' + ' '.join(extras[:2]) if extras else ''
        comentario = comentario_clima(data)
    else:
        clima = elegir('sin_clima',['Por ahora no tenemos datos recientes del tiempo.','Todavía no pudimos actualizar la temperatura.','No tenemos un registro meteorológico actualizado en este momento.'])
        comentario = ''
    puente = elegir('puente',PUENTES)
    orden = elegir('estructura',['saludo','hora','directo'])
    if orden == 'hora': voz1 = f'{hora}. {saludo} {clima}'
    elif orden == 'directo': voz1 = f'{saludo} {hora}. {clima}'
    else: voz1 = f'{saludo} {hora}. {puente} {clima}'
    cierre = elegir('cierre:'+momento,CIERRES[momento])
    remate = elegir('remate',REMATES).format(radio=NOMBRE_EMISORA)
    voz2 = ' '.join(x for x in [comentario,cierre,remate] if x)
    return voz1, voz2

# ---------------------------------------------------------------------------
# Utilidades DSP y Efectos Especiales para Voz (Eco Throw, Glitch Stutter, Megáfono)
# ---------------------------------------------------------------------------

def seg_a_array(seg: AudioSegment) -> np.ndarray:
    seg = seg.set_frame_rate(SR).set_channels(2).set_sample_width(2)
    a = np.array(seg.get_array_of_samples(), dtype=np.float64)
    return a.reshape(-1, 2) / 32768.0


def array_a_seg(x: np.ndarray) -> AudioSegment:
    x = np.clip(x, -1.0, 1.0)
    datos = (x * 32767).astype(np.int16).tobytes()
    return AudioSegment(data=datos, sample_width=2, frame_rate=SR, channels=2)


def _est(mono: np.ndarray) -> np.ndarray:
    return np.column_stack((mono, mono))


def _t(dur_ms: float) -> np.ndarray:
    return np.arange(int(SR * dur_ms / 1000)) / SR


def _dur_ms(x: np.ndarray) -> float:
    return len(x) * 1000.0 / SR


def _g(db: float) -> float:
    return 10 ** (db / 20.0)


def _g_array(db: np.ndarray) -> np.ndarray:
    return 10 ** (db / 20.0)


def _pico(x: np.ndarray, objetivo: float = 0.9) -> np.ndarray:
    p = np.max(np.abs(x))
    return x * (objetivo / p) if p > 0 else x


def _rms(x: np.ndarray, db: float) -> np.ndarray:
    r = np.sqrt(np.mean(x ** 2))
    return x * (_g(db) / r) if r > 0 else x


def _fade(x: np.ndarray, entrada_ms: float, salida_ms: float) -> np.ndarray:
    x = x.copy()
    n = len(x)
    a = min(int(SR * entrada_ms / 1000), n)
    b = min(int(SR * salida_ms / 1000), n)
    if a > 0:
        x[:a] *= np.linspace(0, 1, a)[:, None]
    if b > 0:
        x[-b:] *= np.linspace(1, 0, b)[:, None]
    return x


def _pista(dur_ms: float) -> np.ndarray:
    return np.zeros((int(SR * dur_ms / 1000), 2))


def _sumar(destino: np.ndarray, x: np.ndarray, inicio_ms: float, ganancia: float = 1.0) -> None:
    i = max(0, int(SR * inicio_ms / 1000))
    fin = min(len(destino), i + len(x))
    if fin > i:
        destino[i:fin] += x[: fin - i] * ganancia


def _filtrar(x: np.ndarray, pasa_altos: float | None = None, pasa_bajos: float | None = None, orden: int = 2) -> np.ndarray:
    n = x.shape[0]
    if n == 0:
        return x
    X = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1.0 / SR)
    mascara = np.ones_like(f)
    if pasa_bajos:
        mascara *= 1.0 / (1.0 + (f / pasa_bajos) ** (2 * orden))
    if pasa_altos:
        h = (f / np.maximum(pasa_altos, 1e-3)) ** (2 * orden)
        mascara *= h / (1.0 + h)
    return np.fft.irfft(X * mascara[:, None], n=n, axis=0)


def _comprimir(x: np.ndarray, thr_db: float = -20.0, ratio: float = 3.0,
               ataque_ms: float = 6.0, relajo_ms: float = 120.0, bloque_ms: float = 5.0) -> np.ndarray:
    n = x.shape[0]
    if n == 0:
        return x
    blk = max(1, int(SR * bloque_ms / 1000))
    nb = n // blk + 1
    pico = np.pad(np.abs(x).max(axis=1), (0, nb * blk - n)).reshape(nb, blk).max(axis=1)
    db = 20 * np.log10(np.maximum(pico, 1e-6))
    objetivo = -np.maximum(db - thr_db, 0.0) * (1.0 - 1.0 / ratio)

    a = np.exp(-bloque_ms / ataque_ms)
    r = np.exp(-bloque_ms / relajo_ms)
    suave = np.zeros(nb)
    g = 0.0
    for i in range(nb):
        coef = a if objetivo[i] < g else r
        g = coef * g + (1.0 - coef) * objetivo[i]
        suave[i] = g

    centros = (np.arange(nb) + 0.5) * blk
    ganancia = np.interp(np.arange(n), centros, _g_array(suave))
    return x * ganancia[:, None]


def _recortar_silencio(x: np.ndarray, umbral: float = 0.015) -> np.ndarray:
    env = np.abs(x).max(axis=1)
    activos = np.where(env > umbral)[0]
    if len(activos) == 0:
        return x
    margen_ini = int(SR * 0.025)
    margen_fin = int(SR * 0.045)
    ini = max(0, activos[0] - margen_ini)
    fin = min(len(x), activos[-1] + margen_fin)
    return _fade(x[ini:fin], 10, 20)


def aplicar_fx_final_voz(x: np.ndarray, permitir_glitch: bool = True) -> tuple[np.ndarray, str]:
    opciones = ["eco_espacial", "eco_espacial", "glitch_eco", "radio_filter", "limpio"]
    if not permitir_glitch:
        opciones = ["eco_espacial", "eco_espacial", "limpio"]
    modo_fx = random.choice(opciones)

    if modo_fx == "limpio":
        cola_vacia = np.zeros((int(SR * 0.15), 2))
        return np.vstack((x, cola_vacia)), "Limpio Natural"

    ventana = min(int(SR * 0.42), len(x) // 2)
    trozo_final = _fade(x[-ventana:].copy(), 25, 25)
    trozo_filtrado = _filtrar(trozo_final, pasa_altos=380, pasa_bajos=3200)

    if modo_fx == "eco_espacial":
        extra_ms = 1150
        out = np.pad(x, ((0, int(SR * extra_ms / 1000)), (0, 0)))
        paso_eco = int(SR * 0.25)
        inicio_eco = len(x) - int(SR * 0.12)

        for rep in range(1, 5):
            pos = inicio_eco + (rep - 1) * paso_eco
            gan = (0.52 ** rep)
            fin = min(len(out), pos + len(trozo_filtrado))
            largo = fin - pos
            if largo > 0:
                canal = rep % 2
                out[pos:fin, canal] += trozo_filtrado[:largo, canal] * gan * 0.95
                out[pos:fin, 1 - canal] += trozo_filtrado[:largo, 1 - canal] * gan * 0.30
        return out, "Eco Ping-Pong FM"

    elif modo_fx == "glitch_eco":
        stutter_len = min(int(SR * 0.11), len(x) // 4)
        silaba = _fade(x[-ventana : -ventana + stutter_len].copy(), 8, 8)
        silaba_eq = _filtrar(silaba, pasa_altos=450, pasa_bajos=4000) * 0.85
        s_l = np.column_stack((silaba_eq[:, 0], silaba_eq[:, 1] * 0.25))
        s_r = np.column_stack((silaba_eq[:, 0] * 0.25, silaba_eq[:, 1]))

        cuerpo_previo = x[:-ventana]
        remate = x[-ventana:]
        ensamble = np.vstack((cuerpo_previo, s_l, s_r, remate))

        out = np.pad(ensamble, ((0, int(SR * 0.90)), (0, 0)))
        paso_eco = int(SR * 0.24)
        ini_eco = len(ensamble) - int(SR * 0.10)
        for rep in range(1, 4):
            pos = ini_eco + (rep - 1) * paso_eco
            gan = 0.48 ** rep
            fin = min(len(out), pos + len(trozo_filtrado))
            if fin > pos:
                c = rep % 2
                out[pos:fin, c] += trozo_filtrado[: fin - pos, c] * gan
        return out, "Glitch Stutter + Eco FM"

    else:
        v_meg = min(int(SR * 0.55), len(x) // 2)
        out = x.copy()
        tramo_radio = _filtrar(out[-v_meg:], pasa_altos=550, pasa_bajos=2600)
        tramo_radio = np.tanh(tramo_radio * 2.2) * 0.65
        out[-v_meg:] = out[-v_meg:] * 0.35 + tramo_radio * 0.75

        out = np.pad(out, ((0, int(SR * 0.75)), (0, 0)))
        for rep, pos_ms in enumerate([0, 230, 460], start=1):
            pos = len(x) - int(SR * 0.08) + int(SR * pos_ms / 1000)
            fin = min(len(out), pos + len(trozo_filtrado))
            if fin > pos:
                out[pos:fin] += trozo_filtrado[: fin - pos] * (0.45 ** rep)
        return out, "Filtro Radio + Delay"


def _ducking_por_voz(fondo: np.ndarray, pista_voz: np.ndarray, reduccion_db: float = -3.8) -> np.ndarray:
    n = min(len(fondo), len(pista_voz))
    blk = int(SR * 0.015)
    nb = n // blk + 1
    env = np.pad(np.abs(pista_voz[:n]).max(axis=1), (0, nb * blk - n)).reshape(nb, blk).max(axis=1)
    hablando = (env > 0.04).astype(np.float64)

    a = np.exp(-15.0 / 30.0)
    r = np.exp(-15.0 / 240.0)
    suave = np.zeros(nb)
    val = 0.0
    for i in range(nb):
        coef = a if hablando[i] > val else r
        val = coef * val + (1.0 - coef) * hablando[i]
        suave[i] = val

    centros = (np.arange(nb) + 0.5) * blk
    curva_db = np.interp(np.arange(len(fondo)), centros, suave * reduccion_db)
    return fondo * _g_array(curva_db)[:, None]


def _stereo_delay(x: np.ndarray, delay_l_ms: float = 260.0, delay_r_ms: float = 390.0, feedback: float = 0.35, mezcla: float = 0.32) -> np.ndarray:
    out = x.copy()
    dl = int(SR * delay_l_ms / 1000)
    dr = int(SR * delay_r_ms / 1000)
    eco = _filtrar(x, pasa_altos=240, pasa_bajos=3800)
    for rep in range(1, 4):
        gan = (feedback ** rep) * mezcla
        desp_l = rep * dl
        desp_r = rep * dr
        if desp_l < len(out):
            out[desp_l:, 0] += eco[:-desp_l, 1] * gan
        if desp_r < len(out):
            out[desp_r:, 1] += eco[:-desp_r, 0] * gan
    return out


def _reverb_estereo(x: np.ndarray, seg: float = 1.4, mezcla: float = 0.34, brillo: float = 4800.0) -> np.ndarray:
    ir_n = int(SR * seg)
    t = np.arange(ir_n) / SR
    rng = np.random.default_rng(55)
    ir = rng.standard_normal((ir_n, 2)) * np.exp(-5.8 * t / seg)[:, None]
    ir = _filtrar(ir, pasa_altos=180, pasa_bajos=brillo)
    predelay = int(SR * 0.022)
    ir = np.pad(ir, ((predelay, 0), (0, 0)))[:ir_n]
    ir /= (np.sqrt(np.sum(ir ** 2, axis=0, keepdims=True)) + 1e-9)

    largo = x.shape[0] + ir_n
    nfft = 1 << (largo - 1).bit_length()
    humedo = np.fft.irfft(np.fft.rfft(x, nfft, axis=0) * np.fft.rfft(ir, nfft, axis=0), nfft, axis=0)[:largo]
    seco = np.pad(x, ((0, ir_n), (0, 0)))
    return seco + humedo * mezcla


# ---------------------------------------------------------------------------
# Instrumentos y Efectos Radio FM
# ---------------------------------------------------------------------------

def _piano_calido(freqs: list[float], dur_ms: float, decay: float = 2.0) -> np.ndarray:
    t = _t(dur_ms)
    out = np.zeros((len(t), 2))
    ataque = min(int(SR * 0.008), len(t))
    for i, f in enumerate(freqs):
        martillo = 0.25 * np.sin(2 * np.pi * f * 3.0 * t) * np.exp(-t * 16.0)
        onda_l = np.sin(2 * np.pi * f * t + martillo) + 0.20 * np.sin(2 * np.pi * f * 2.0 * t)
        onda_r = np.sin(2 * np.pi * (f * 1.0015) * t + martillo) + 0.20 * np.sin(2 * np.pi * (f * 2.003) * t)
        env = np.exp(-decay * t)
        env[:ataque] *= np.linspace(0, 1, ataque)
        pan = 0.25 + 0.5 * (i / max(1, len(freqs) - 1))
        out[:, 0] += onda_l * env * pan
        out[:, 1] += onda_r * env * (1.0 - pan)
    return _filtrar(out, pasa_altos=95, pasa_bajos=3800) * 0.34


def _bell_chime(freq: float, dur_ms: float = 800, pan: float = 0.5) -> np.ndarray:
    t = _t(dur_ms)
    mod = 2.0 * np.exp(-t * 14.0) * np.sin(2 * np.pi * (freq * 2.0) * t)
    onda = np.sin(2 * np.pi * freq * t + mod) + 0.30 * np.sin(2 * np.pi * (freq * 3.0) * t) * np.exp(-t * 8.0)
    env = np.exp(-t * 3.5)
    ataque = min(int(SR * 0.004), len(t))
    env[:ataque] *= np.linspace(0, 1, ataque)
    mono = onda * env * 0.32
    return np.column_stack((mono * pan, mono * (1.0 - pan)))


def _pad_celestial(freqs: list[float], dur_ms: float, corte_lp: float = 1500.0) -> np.ndarray:
    t = _t(dur_ms)
    out = np.zeros((len(t), 2))
    rng = np.random.default_rng(19)
    for f in freqs:
        for det, pl, pr in [(-0.007, 0.85, 0.15), (0.0, 0.5, 0.5), (0.007, 0.15, 0.85)]:
            fa = f * (1.0 + det)
            fase = rng.uniform(0, 1)
            saw = 2.0 * ((t * fa + fase) % 1.0) - 1.0
            out[:, 0] += saw * pl
            out[:, 1] += saw * pr
    out = _filtrar(out, pasa_altos=90, pasa_bajos=corte_lp)
    return _fade(out * 0.16, 300, 400)


def _bajo_fm(freq: float, dur_ms: float) -> np.ndarray:
    t = _t(dur_ms)
    onda = np.tanh((np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 2.0 * t)) * 1.5)
    env = np.exp(-3.2 * t)
    ataque = min(int(SR * 0.008), len(t))
    env[:ataque] *= np.linspace(0, 1, ataque)
    return _est(_filtrar(_est(onda * env), pasa_bajos=230)[:, 0] * 0.44)


def _bombo_radio(dur_ms: float = 260) -> np.ndarray:
    t = _t(dur_ms)
    f_env = 46.0 + 110.0 * np.exp(-t * 35.0)
    fase = 2 * np.pi * np.cumsum(f_env) / SR
    cuerpo = np.tanh(np.sin(fase) * 1.6) * np.exp(-t * 10.0)
    click = _filtrar(np.random.uniform(-1, 1, (len(t), 2)), pasa_altos=900, pasa_bajos=3800)
    click *= np.exp(-t * 90.0)[:, None] * 0.18
    return _est(cuerpo * 0.78) + click


def _clap_suave(dur_ms: float = 160) -> np.ndarray:
    t = _t(dur_ms)
    ruido = _filtrar(np.random.uniform(-1, 1, (len(t), 2)), pasa_altos=850, pasa_bajos=4500)
    env = np.exp(-t * 24.0)
    return ruido * env[:, None] * 0.22


def _shaker_estereo(dur_ms: float = 80, acento: bool = False) -> np.ndarray:
    t = _t(dur_ms)
    ruido = _filtrar(np.random.uniform(-1, 1, (len(t), 2)), pasa_altos=5800, pasa_bajos=12500)
    env = np.sin(np.pi * (t / (dur_ms / 1000.0))) ** 2
    return ruido * env[:, None] * (0.20 if acento else 0.12)


def _whoosh_fm(dur_ms: float = 650, f_ini: float = 300.0, f_fin: float = 4200.0) -> np.ndarray:
    t = _t(dur_ms)
    prog = t / (dur_ms / 1000.0)
    ruido = _filtrar(np.random.uniform(-1, 1, (len(t), 2)), pasa_altos=350, pasa_bajos=6500)
    f_curva = f_ini * ((f_fin / f_ini) ** (prog ** 1.5))
    fase = 2 * np.pi * np.cumsum(f_curva) / SR
    tono = np.sin(fase) * 0.22
    env = np.sin(np.pi * (prog ** 1.4)) ** 2
    pan_l = 0.15 + 0.85 * prog
    pan_r = 1.0 - 0.85 * prog
    out = (ruido * 0.55 + np.column_stack((tono * pan_l, tono * pan_r))) * env[:, None]
    return _pico(out, 0.85)


def _sub_drop_suave(dur_ms: float = 1100) -> np.ndarray:
    t = _t(dur_ms)
    f_curva = 34.0 + 75.0 * np.exp(-t * 7.5)
    fase = 2 * np.pi * np.cumsum(f_curva) / SR
    onda = np.tanh(np.sin(fase) * 1.6) * np.exp(-t * 2.5)
    return _est(onda * 0.75)


# ---------------------------------------------------------------------------
# Sweepers Radio Redimidos
# ---------------------------------------------------------------------------

PERFILES = {
    "manana": dict(bpm=106, rate="+2%", drums=.85, arps=.95, bass=.85, fx=-4, piano=1.0, pad=.80),
    "mediodia": dict(bpm=110, rate="+1%", drums=.70, arps=.80, bass=.85, fx=-5, piano=.95, pad=.85),
    "siesta": dict(bpm=76, rate="-4%", drums=.18, arps=.35, bass=.48, fx=-11, piano=1.10, pad=1.0),
    "tarde": dict(bpm=116, rate="+3%", drums=1.0, arps=1.0, bass=1.0, fx=-3, piano=.90, pad=.75),
    "noche": dict(bpm=68, rate="-5%", drums=.08, arps=.25, bass=.35, fx=-12, piano=1.10, pad=1.10),
}


def sintetizar_intro(momento: str) -> np.ndarray:
    pista = _pista(2700)

    _sumar(pista, _whoosh_fm(780, 250, 4800), 40, 0.38 if momento in ("siesta", "noche") else 0.85)
    for i, pos in enumerate([160, 400, 640]):
        dur = 220 if i == 2 else 65
        f_pip = 1174.66 if i == 2 else 587.33
        t = _t(dur)
        pip = np.sin(2 * np.pi * f_pip * t) * np.exp(-t * (8.0 if i == 2 else 24.0))
        _sumar(pista, _est(pip * 0.35), pos)

    _sumar(pista, _sub_drop_suave(1200), 780, 0.90)
    _sumar(pista, _bombo_radio(300), 800, PERFILES[momento]["drums"])

    if momento == "manana":
        acorde = [392.00, 493.88, 587.33, 740.00, 880.00]
        notas_logo = [(783.99, 0, 0.25), (987.77, 120, 0.75), (1174.66, 240, 0.30), (1567.98, 360, 0.70)]
        bajo_f = 98.00
    elif momento in ("tarde", "mediodia"):
        acorde = [440.00, 554.37, 659.25, 830.61, 987.77]
        notas_logo = [(880.00, 0, 0.3), (1108.73, 110, 0.7), (1318.51, 220, 0.3), (1760.00, 330, 0.65)]
        bajo_f = 110.00
    elif momento == "siesta":
        acorde = [329.63, 392.00, 493.88, 587.33]
        notas_logo = [(659.25, 0, .35), (783.99, 190, .65), (987.77, 380, .5)]
        bajo_f = 82.41
    else:
        acorde = [349.23, 440.00, 523.25, 659.25, 783.99]
        notas_logo = [(698.46, 0, 0.3), (880.00, 140, 0.7), (1046.50, 280, 0.4), (1318.51, 420, 0.6)]
        bajo_f = 87.31

    _sumar(pista, _bajo_fm(bajo_f, 1600), 800, 0.95)
    _sumar(pista, _piano_calido(acorde, 1650, decay=1.8), 800, 0.95)

    logo = _pista(1800)
    for f, pos, pan in notas_logo:
        _sumar(logo, _bell_chime(f, 850, pan=pan), pos, 1.0)
    _sumar(pista, _stereo_delay(logo, 240, 360, 0.38, 0.35), 830, 0.95)

    return _fade(_reverb_estereo(pista, seg=1.5, mezcla=0.35), 10, 350)


def sintetizar_transicion(momento: str) -> np.ndarray:
    pista = _pista(1550)
    _sumar(pista, _whoosh_fm(420, 3600, 350), 0, 0.90)
    _sumar(pista, _sub_drop_suave(950), 280, 0.90)
    _sumar(pista, _bombo_radio(260), 300, PERFILES[momento]["drums"])
    _sumar(pista, _clap_suave(160), 300, .85*PERFILES[momento]["drums"])

    notas_stinger = (
        [587.33, 880.00, 1174.66] if momento == "manana"
        else ([659.25, 987.77, 1318.51] if momento in ("tarde", "mediodia") else [493.88, 659.25, 783.99] if momento == "siesta" else [523.25, 783.99, 1046.50])
    )
    stinger = _pista(1150)
    for i, f in enumerate(notas_stinger):
        _sumar(stinger, _bell_chime(f, 600, pan=0.25 if i % 2 == 0 else 0.75), i * 90, 1.0)
    _sumar(stinger, _piano_calido(notas_stinger, 900, decay=2.4), 180, 0.85)
    _sumar(pista, _stereo_delay(stinger, 180, 270, 0.35, 0.32), 300, 0.95)

    return _fade(_reverb_estereo(pista, seg=1.1, mezcla=0.32), 10, 250)


def sintetizar_cierre(momento: str) -> np.ndarray:
    pista = _pista(2200)
    _sumar(pista, _whoosh_fm(480, 350, 3800), 0, 0.75)

    notas = {"manana":[1174.66,987.77,880,783.99], "mediodia":[1318.51,1108.73,987.77,880], "siesta":[987.77,783.99,659.25,493.88], "tarde":[1567.98,1318.51,1108.73,880], "noche":[1046.50,880,698.46,523.25]}[momento]
    mel = _pista(1850)
    for i, f in enumerate(notas):
        _sumar(mel, _bell_chime(f, 950, pan=0.75 - i * 0.16), i * 115, 0.95)
    _sumar(pista, _stereo_delay(mel, 260, 390, 0.35, 0.32), 0, 0.90)

    _sumar(pista, _sub_drop_suave(1250), 360, 0.90)
    _sumar(pista, _bombo_radio(320), 380, PERFILES[momento]["drums"])
    _sumar(pista, _bajo_fm(98.00, 1600), 380, 0.95)
    _sumar(pista, _piano_calido([392.00, 493.88, 587.33, 783.99], 1600, decay=1.9), 380, 0.95)

    return _fade(_reverb_estereo(pista, seg=1.6, mezcla=0.38), 10, 450)


# ---------------------------------------------------------------------------
# Canción de Fondo + Efectos del Clima
# ---------------------------------------------------------------------------

def ambiente_natural(momento, estado, dur_ms, is_day=None):
    tipo = estado if estado in ('lluvia','tormenta','viento') else (
        'pajaros' if estado == 'despejado' and momento == 'manana' and is_day != 0 else
        'grillos' if estado == 'despejado' and momento == 'noche' and is_day != 1 else None)
    if tipo is None: return None
    asset = buscar_asset('ambiente_' + tipo)
    if asset is not None:
        x = seg_a_array(asset)
        if len(x): return _fade(_rms(_extender(x, int(SR*dur_ms/1000)), -35), 500, 800)
    if tipo not in ('pajaros','grillos'): return None  # sintetizados por bed si no hay asset
    pista = _pista(dur_ms)
    pos = 350.0
    while pos < dur_ms - 350:
        t = _t(150 if tipo == 'pajaros' else 90)
        f = random.uniform(1800,3000) if tipo == 'pajaros' else random.uniform(3200,4400)
        fase = 2*np.pi*np.cumsum(f + 350*np.sin(2*np.pi*8*t))/SR
        mono = np.sin(fase)*np.sin(np.pi*np.arange(len(t))/len(t))**2
        pan = random.uniform(.2,.8)
        _sumar(pista,np.column_stack((mono*pan,mono*(1-pan))),pos,.09 if tipo == 'pajaros' else .035)
        pos += random.uniform(900,2400) if tipo == 'pajaros' else random.uniform(650,1300)
    return _fade(pista,300,650)


def bed_redimidos_dinamico(momento: str, estado_clima: str, dur_ms: float, ambiente_externo=False) -> np.ndarray:
    pista = _pista(dur_ms)
    t = _t(dur_ms)

    perfil = PERFILES[momento]
    bpm = perfil["bpm"]
    beat_ms = 60000.0 / bpm
    compas_ms = beat_ms * 4

    if estado_clima in ("lluvia", "tormenta"):
        progresion = [
            ([329.63, 392.00, 493.88, 587.33, 740.00], [659.25, 783.99, 987.77, 1174.66], 82.41),
            ([261.63, 329.63, 392.00, 493.88, 587.33], [523.25, 659.25, 783.99, 987.77], 65.41),
            ([392.00, 493.88, 587.33, 740.00, 783.99], [783.99, 987.77, 1174.66, 1480.0], 98.00),
            ([293.66, 369.99, 440.00, 587.33, 659.25], [587.33, 740.00, 880.00, 1174.66], 73.42),
        ]
    elif momento in ("tarde", "mediodia"):
        progresion = [
            ([440.00, 554.37, 659.25, 987.77], [880.00, 1108.73, 1318.51, 987.77], 110.00),
            ([415.30, 493.88, 659.25, 783.99], [830.61, 987.77, 1318.51, 1567.98], 103.83),
            ([369.99, 440.00, 554.37, 659.25], [740.00, 880.00, 1108.73, 1318.51], 92.50),
            ([293.66, 369.99, 440.00, 554.37], [587.33, 740.00, 880.00, 1108.73], 73.42),
        ]
    else:
        progresion = [
            ([392.00, 493.88, 587.33, 740.00], [783.99, 987.77, 1174.66, 1480.0], 98.00),
            ([369.99, 440.00, 587.33, 740.00], [740.00, 880.00, 1174.66, 1318.51], 92.50),
            ([329.63, 392.00, 493.88, 587.33], [659.25, 783.99, 987.77, 1174.66], 82.41),
            ([261.63, 329.63, 392.00, 493.88], [523.25, 659.25, 783.99, 987.77], 65.41),
        ]

    num_compases = int(dur_ms / compas_ms) + 2
    musica = _pista(dur_ms)

    for c in range(num_compases):
        ini_c = c * compas_ms
        if ini_c >= dur_ms:
            break
        acorde, arp, bajo = progresion[c % len(progresion)]
        _sumar(musica, _pad_celestial(acorde, compas_ms + 250, corte_lp=1600), ini_c, 0.90*perfil["pad"])
        _sumar(musica, _piano_calido(acorde, compas_ms * 0.85, decay=1.8), ini_c, 0.85*perfil["piano"])
        _sumar(musica, _piano_calido(acorde, beat_ms * 1.5, decay=2.5), ini_c + beat_ms * 1.5, 0.65*perfil["piano"])
        _sumar(musica, _piano_calido(acorde, beat_ms * 1.0, decay=3.0), ini_c + beat_ms * 3.0, 0.55*perfil["piano"])

        _sumar(musica, _bajo_fm(bajo, beat_ms * 1.8), ini_c, 0.90*perfil["bass"])
        _sumar(musica, _bajo_fm(bajo * 1.5 if c % 2 == 0 else bajo, beat_ms * 1.2), ini_c + beat_ms * 2.0, 0.75*perfil["bass"])
        _sumar(musica, _bajo_fm(bajo, beat_ms * 0.8), ini_c + beat_ms * 3.5, 0.70*perfil["bass"])

        corchea_ms = beat_ms * 0.5
        for k in range(0,8,2 if momento in ("siesta","noche") else 1):
            nota_f = arp[k % len(arp)]
            pan = 0.25 if k % 2 == 0 else 0.75
            _sumar(musica, _bell_chime(nota_f, 420, pan=pan), ini_c + k * corchea_ms, 0.55*perfil["arps"])

    fase_beat = (t * (1000.0 / beat_ms)) % 1.0
    sidechain = 0.60 + 0.40 * (1.0 - np.exp(-fase_beat * 4.8))
    musica *= sidechain[:, None]
    pista += _stereo_delay(musica, int(beat_ms * 0.5), int(beat_ms * 0.75), 0.30, 0.26)

    bombo = _bombo_radio(240)
    clap = _clap_suave(150)
    sh_fuerte = _shaker_estereo(70, acento=True)
    sh_debil = _shaker_estereo(60, acento=False)

    for b in range(int(dur_ms / beat_ms) + 1):
        pos_b = b * beat_ms
        _sumar(pista, bombo, pos_b, 0.80*perfil["drums"])
        if b % 2 == 1:
            _sumar(pista, clap, pos_b, 0.65*perfil["drums"])
        _sumar(pista, sh_fuerte, pos_b, 0.60*perfil["drums"])
        _sumar(pista, sh_debil, pos_b + beat_ms * 0.25, 0.45*perfil["drums"])
        _sumar(pista, sh_fuerte, pos_b + beat_ms * 0.50, 0.65*perfil["drums"])
        _sumar(pista, sh_debil, pos_b + beat_ms * 0.75, 0.45*perfil["drums"])

    if estado_clima in ("lluvia", "tormenta") and not ambiente_externo:
        agua = _filtrar(np.random.uniform(-1, 1, (len(t), 2)), pasa_altos=1000, pasa_bajos=7500)
        oleaje = 0.75 + 0.25 * np.sin(2 * np.pi * 0.28 * t)
        pista += agua * oleaje[:, None] * 0.22
        if estado_clima == "tormenta":
            for pos_tr in (dur_ms * 0.16, dur_ms * 0.58):
                t_tr = _t(2600)
                trueno = _filtrar(np.random.uniform(-1, 1, (len(t_tr), 2)), pasa_altos=30, pasa_bajos=150)
                env_tr = np.minimum(t_tr / 0.18, 1.0) * np.exp(-t_tr * 1.3)
                _sumar(pista, _pico(trueno * env_tr[:, None], 0.80), pos_tr, 0.75)

    elif estado_clima == "viento" and not ambiente_externo:
        brisa = _filtrar(np.random.uniform(-1, 1, (len(t), 2)), pasa_altos=200, pasa_bajos=850)
        mod = 0.5 + 0.5 * np.sin(2 * np.pi * 0.22 * t)
        pista += brisa * mod[:, None] * 0.22

    for pos_fx in np.arange(2000, dur_ms - 1800, 9500 if momento in ("siesta","noche") else 4200):
        _sumar(pista, _whoosh_fm(480, 400, 3400) * 0.38, pos_fx, 0.18 if momento in ("siesta","noche") else 0.48)

    return _filtrar(pista, pasa_altos=40, pasa_bajos=10500)


# ---------------------------------------------------------------------------
# Carga de Assets opcionales
# ---------------------------------------------------------------------------

def buscar_asset(base: str, generico=False) -> AudioSegment | None:
    candidatos = []
    for ext in EXTENSIONES:
        candidatos += glob.glob(os.path.join(ASSETS_DIR, f"{base}*{ext}"))
    if generico:
        candidatos = [x for x in candidatos if not any(os.path.basename(x).startswith("cama_" + m) for m in MOMENTOS)]
    if not candidatos:
        return None
    ruta = random.choice(sorted(candidatos))
    print(f"Usando archivo propio: {ruta}")
    try:
        return AudioSegment.from_file(ruta)
    except Exception as e:
        print(f"Asset no utilizable {ruta}: {e}", file=sys.stderr)
        return None


def _extender(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) < 2:
        return np.zeros((n, 2)) if not len(x) else np.repeat(x,n,axis=0)
    if len(x) >= n:
        return x[:n].copy()
    cf = max(1, min(int(SR * 0.4), len(x) // 3))
    salida = x.copy()
    while len(salida) < n:
        fade = np.linspace(0, 1, cf)[:, None]
        salida[-cf:] = salida[-cf:] * (1 - fade) + x[:cf] * fade
        salida = np.vstack((salida, x[cf:]))
    return salida[:n]


# ---------------------------------------------------------------------------
# Voces Edge TTS + Procesamiento Natural + FX de Cierre de Frase
# ---------------------------------------------------------------------------

async def _edge_tts_bytes(texto: str, nombre_voz: str, rate: str) -> bytes:
    import edge_tts
    comunicador = edge_tts.Communicate(texto, nombre_voz, rate=rate)
    buffer = bytearray()
    async for chunk in comunicador.stream():
        if chunk["type"] == "audio":
            buffer.extend(chunk["data"])
    return bytes(buffer)


def sintetizar_voz(texto: str, es_mujer: bool, momento='manana') -> np.ndarray:
    voz_edge = "es-AR-ElenaNeural" if es_mujer else "es-AR-TomasNeural"
    rate = VELOCIDAD_VOZ or PERFILES[momento]['rate']
    for intento in range(3):
        try:
            audio_bytes = asyncio.run(asyncio.wait_for(_edge_tts_bytes(texto, voz_edge, rate), timeout=65))
            if not audio_bytes: raise RuntimeError('Edge TTS devolvió audio vacío')
            seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format='mp3')
            voz = _recortar_silencio(seg_a_array(seg))
            if len(voz) < SR*.35 or np.max(np.abs(voz)) < .01:
                raise RuntimeError('Audio de voz vacío o demasiado corto')
            return voz
        except Exception as e:
            print(f'Edge TTS {voz_edge}, intento {intento+1}/3: {e}',file=sys.stderr)
            if intento == 2: raise
            time.sleep(3*(intento+1))


def procesar_voz(x: np.ndarray) -> np.ndarray:
    x = _filtrar(x, pasa_altos=80)
    calidez = _filtrar(x, pasa_altos=105, pasa_bajos=240)
    presencia = _filtrar(x, pasa_altos=2400, pasa_bajos=5400)
    aire = np.tanh(_filtrar(x, pasa_altos=6800) * 1.8) * 0.08
    x = x + 0.24 * calidez + 0.22 * presencia + aire

    d_l = int(SR * 0.012)
    d_r = int(SR * 0.017)
    doble = np.zeros_like(x)
    doble[d_l:, 0] = x[:-d_l, 0] * 0.10
    doble[d_r:, 1] = x[:-d_r, 1] * 0.10
    x = x + _filtrar(doble, pasa_altos=250, pasa_bajos=3800)

    cabina = _reverb_estereo(x, seg=0.35, mezcla=0.10, brillo=3800)[: len(x)]
    x = _comprimir(cabina, thr_db=-22.0, ratio=3.4, ataque_ms=5.0, relajo_ms=130.0)
    return _pico(x, 0.90)


def generar_spot(texto_voz_1: str, texto_voz_2: str, estado_clima: str, path_salida: str, ahora=None, is_day=None) -> None:
    ahora = ahora or datetime.now(ZONA_HORARIA)
    momento = momento_del_dia(ahora.hour)

    abre_mujer = elegir("locutor_inicio", ["Elena", "Tomas"]) == "Elena"
    print("Abre:", "Elena" if abre_mujer else "Tomás")
    voz_1_cruda = procesar_voz(sintetizar_voz(texto_voz_1, abre_mujer, momento))
    voz_2_cruda = procesar_voz(sintetizar_voz(texto_voz_2, not abre_mujer, momento))

    # Los datos del clima quedan limpios; los FX vocales se reservan al cierre.
    voz_1, fx_1_nombre = voz_1_cruda, "Limpio (información)"
    voz_2, fx_2_nombre = aplicar_fx_final_voz(voz_2_cruda, permitir_glitch=momento not in ("siesta", "noche"))
    print(f"FX final Locutor 1: [{fx_1_nombre}] | FX final Locutor 2: [{fx_2_nombre}]")

    intro = _pico(sintetizar_intro(momento), 0.94)
    trans = _pico(sintetizar_transicion(momento), 0.94)
    cierre = _pico(sintetizar_cierre(momento), 0.94)

    inicio_v1 = 1420.0
    fin_v1_seco = inicio_v1 + _dur_ms(voz_1_cruda)

    inicio_trans = fin_v1_seco + 60.0
    inicio_v2 = inicio_trans + (950.0 if momento in ("siesta","noche") else 780.0)
    fin_v2_seco = inicio_v2 + _dur_ms(voz_2_cruda)

    inicio_cierre = fin_v2_seco - 100.0
    total_ms = max(inicio_cierre + _dur_ms(cierre), inicio_v2 + _dur_ms(voz_2) + 300.0)

    bus_voces = _pista(total_ms + 500)
    _sumar(bus_voces, voz_1, inicio_v1, 1.0)
    _sumar(bus_voces, voz_2, inicio_v2, 1.0)

    dur_cancion = total_ms - 800.0
    ambiente = ambiente_natural(momento, estado_clima, dur_cancion, is_day)
    cancion_fondo = _fade(_rms(bed_redimidos_dinamico(momento, estado_clima, dur_cancion, ambiente_externo=ambiente is not None), REFERENCIA_RMS_DB), 300, 900)

    bus_cortina = _pista(total_ms + 500)
    _sumar(bus_cortina, cancion_fondo, 800.0, _g(AMBIENTE_DB))

    if ambiente is not None:
        _sumar(bus_cortina, ambiente, 800.0)
    # Priorizar cortina de franja; la genérica es compatible con assets anteriores.
    seg_cama_ext = buscar_asset("cama_" + momento)
    if seg_cama_ext is None:
        seg_cama_ext = buscar_asset("cama", generico=True)
    if seg_cama_ext is not None:
        cama_ext = _rms(seg_a_array(seg_cama_ext), REFERENCIA_RMS_DB)
        _sumar(bus_cortina, _extender(cama_ext, len(bus_cortina)), 0.0, _g(CAMA_EXTERNA_DB))

    bus_cortina = _ducking_por_voz(bus_cortina, bus_voces, reduccion_db=-5.5)

    bus_fx = _pista(total_ms + 500)
    _sumar(bus_fx, intro, 0.0, _g(PERFILES[momento]["fx"]))
    _sumar(bus_fx, trans, inicio_trans, _g(PERFILES[momento]["fx"]))
    _sumar(bus_fx, cierre, inicio_cierre, _g(PERFILES[momento]["fx"]))

    master = (bus_voces + bus_cortina + bus_fx)[: int(SR * total_ms / 1000)]
    master = _filtrar(master, pasa_altos=35)

    graves = _comprimir(_filtrar(master, pasa_bajos=200), thr_db=-18.0, ratio=3.2, ataque_ms=10.0, relajo_ms=150.0)
    medios = _comprimir(_filtrar(master, pasa_altos=200, pasa_bajos=4200), thr_db=-17.0, ratio=2.6, ataque_ms=8.0, relajo_ms=140.0)
    agudos = _comprimir(_filtrar(master, pasa_altos=4200), thr_db=-19.0, ratio=2.4, ataque_ms=4.0, relajo_ms=90.0)
    master = graves * 1.08 + medios * 1.0 + agudos * 1.12

    mid = 0.5 * (master[:, 0] + master[:, 1])
    side = 0.5 * (master[:, 0] - master[:, 1])
    side_amplio = _filtrar(_est(side), pasa_altos=220)[:, 0] * 1.28
    master = np.column_stack((mid + side_amplio, mid - side_amplio))

    master = _comprimir(master, thr_db=-13.5, ratio=3.8, ataque_ms=5.0, relajo_ms=120.0)
    final = _pico(np.tanh(master * 1.15), 0.95)

    temporal = str(path_salida) + '.tmp.mp3'
    try:
        array_a_seg(final).export(temporal, format='mp3', bitrate='192k')
        comprobacion = AudioSegment.from_file(temporal, format='mp3')
        if len(comprobacion) < 5000 or abs(len(comprobacion) - len(final)*1000/SR) > 500 or comprobacion.dBFS < -55:
            raise RuntimeError('MP3 incompleto o silencioso; no se publica')
        os.replace(temporal, path_salida)
    finally:
        if os.path.exists(temporal): os.remove(temporal)
    print(f"¡Spot Cristiano Dúo Redimidos ({len(final) / SR:.1f} s) guardado en {path_salida}!")


# ---------------------------------------------------------------------------
# Subida SFTP y Main
# ---------------------------------------------------------------------------

def subir_sftp(local_path: str, host: str, port: int, user: str, password: str, remote_dir: str) -> None:
    # SFTP_HOST_KEY es opcional para compatibilidad con el workflow existente.
    # En producción conviene configurarlo: formato "SHA256:..." de la clave del servidor.
    import base64, hashlib, hmac
    import paramiko
    transport = paramiko.Transport((host, port))
    try:
        transport.start_client(timeout=20)
        esperado = os.environ.get('SFTP_HOST_KEY','').strip()
        if esperado:
            actual = 'SHA256:' + base64.b64encode(hashlib.sha256(transport.get_remote_server_key().asbytes()).digest()).decode().rstrip('=')
            if not hmac.compare_digest(esperado,actual): raise RuntimeError('Huella SFTP incorrecta')
        else:
            print('Aviso: SFTP_HOST_KEY no configurado; no se verifica la identidad del servidor.',file=sys.stderr)
        transport.auth_password(user,password)
        sftp = paramiko.SFTPClient.from_transport(transport)
        sftp.get_channel().settimeout(40)
        remoto = remote_dir.rstrip('/') + '/' + REMOTE_FILENAME
        temporal = remoto + '.' + uuid.uuid4().hex + '.tmp'
        try:
            sftp.put(local_path,temporal,confirm=True)
            if sftp.stat(temporal).st_size != os.path.getsize(local_path): raise RuntimeError('Tamaño remoto incorrecto')
            try:
                sftp.posix_rename(temporal,remoto)
            except OSError:
                # Algunos SFTP no implementan posix-rename. Nunca borrar el spot vigente.
                # rename estándar puede funcionar si el archivo aún no existe.
                try:
                    sftp.rename(temporal,remoto)
                except OSError as e:
                    if os.environ.get('SFTP_ALLOW_DIRECT_UPLOAD') != '1':
                        raise RuntimeError('El servidor no admite reemplazo atómico. Se conserva el spot anterior. Para permitir subida directa, usar SFTP_ALLOW_DIRECT_UPLOAD=1.') from e
                    print('Aviso: reemplazo directo habilitado; no es atómico.',file=sys.stderr)
                    sftp.put(local_path,remoto,confirm=True)
            print(f'Subido correctamente a {remoto} ({host})')
        finally:
            try: sftp.remove(temporal)
            except OSError: pass
            sftp.close()
    finally:
        transport.close()


def main():
    parser = argparse.ArgumentParser(description='Redimidos Radio Imaging 2.0')
    parser.add_argument('--local',action='store_true',help='Genera MP3 sin subir a AzuraCast')
    parser.add_argument('--text-only',action='store_true',help='Solo muestra el guion, sin Edge TTS ni SFTP')
    parser.add_argument('--demo',choices=['calor','lluvia','tormenta','agradable','frio','sin-datos'],help='Datos ficticios: nunca se publican')
    parser.add_argument('--hora',help='Hora local de prueba HH:MM; nunca se publica')
    parser.add_argument('--output',default=LOCAL_MP3)
    args = parser.parse_args()
    local = args.local or args.text_only or args.demo is not None or args.hora is not None
    cargar_historial()
    print(f'=== REDIMIDOS RADIO IMAGING 2.0 | {NOMBRE_EMISORA} ===')
    if not local:
        faltantes = [n for n in ('SFTP_HOST','SFTP_USER','SFTP_PASS') if not os.environ.get(n,'').strip()]
        if faltantes: parser.error('Faltan variables SFTP: ' + ', '.join(faltantes))
    ahora = datetime.now(ZONA_HORARIA)
    if args.hora:
        try:
            h,m = map(int,args.hora.split(':'))
            ahora = ahora.replace(hour=h,minute=m,second=0,microsecond=0)
        except ValueError: parser.error('--hora debe ser HH:MM, por ejemplo 14:30')
    if args.demo:
        demos = {'calor':(35,42,70,0),'lluvia':(23,23,90,63),'tormenta':(26,28,84,95),'agradable':(24,24,52,1),'frio':(10,8,60,2)}
        if args.demo == 'sin-datos': datos = None
        else:
            t,a,h,c = demos[args.demo]
            datos = dict(source='Open-Meteo',observed=ahora,temp=t,apparent=a,humidity=h,code=c,wind=12,gust=20,trend=None,is_day=int(6<=ahora.hour<20))
        print('MODO DEMO: información ficticia, sin subida.')
    else: datos = obtener_clima()
    if not args.hora: ahora = datetime.now(ZONA_HORARIA)
    v1,v2 = armar_dialogo_spot(datos,ahora)
    estado = analizar_estado_clima(datos)
    print(f'Franja: {momento_del_dia(ahora.hour)} | Ambiente: {estado}\nVOZ 1: {v1}\nVOZ 2: {v2}')
    if args.text_only: return
    generar_spot(v1,v2,estado,args.output,ahora,datos.get('is_day') if datos else None)
    if not local:
        subir_sftp(args.output,os.environ['SFTP_HOST'].strip(),int(os.environ.get('SFTP_PORT') or '2022'),os.environ['SFTP_USER'].strip(),os.environ['SFTP_PASS'],os.environ.get('SFTP_REMOTE_DIR') or '/clima')
        guardar_historial()
    elif not args.demo and not args.hora: guardar_historial()
    print('Listo.')


if __name__ == '__main__':
    main()
