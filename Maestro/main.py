import machine
from machine import reset, WDT
import mylib
import time, ntptime, gc, network

from Configurations import Configurations

configs = Configurations("main")
mylib.configure_output(configs.debug)

reset_reason = machine.reset_cause()
mylib.log_print("Causa del ultimo reset:", reset_reason)
watchdog_reset = reset_reason == getattr(machine, "WDT_RESET", None)
if watchdog_reset:
    mylib.log_print(
        "El watchdog reinicio el dispositivo",
        level=mylib.WARNING,
    )

wlan = network.WLAN(network.WLAN.IF_STA)

if configs.mqtt_enabled:
    from mqtt_manager import MqttManager
    mqtt = MqttManager(
        client_id=configs.client_id,
        server=configs.server,
        port=configs.port,
        topic_cmd=configs.topic_cmd,
        topic_status=configs.topic_status,
        topic_resp=configs.topic_resp
    )

UTC_OFFSET = -3 * 3600  # -3 horas en segundos
check_internet_flag = True
time_flag = False

BATTERY_CHECK_INTERVAL_MS = 2 * 60 * 1000
BATTERY_LOG_INTERVAL_MS = 60 * 60 * 1000
last_battery_check = None
last_battery_log = None

MQTT_RETRY_INTERVAL_MS = 30 * 1000
last_mqtt_retry = None
PC_SHUTDOWN_WAIT_MS = 10 * 1000

WIFI_RETRY_INTERVAL_MS = 10 * 1000
WIFI_REINIT_AFTER = 6
WIFI_RESET_AFTER_MS = 5 * 60 * 1000
last_wifi_retry = None
wifi_down_since = None
wifi_retry_count = 0

WATCHDOG_TIMEOUT_MS = 60 * 1000

ntp_warning_logged = False


mylib.log_print('Iniciando bot')

import utelegram, hardware

bot = utelegram.ubot(configs.debug)
mylib.log_print(f'Estado de debug: {configs.debug}')

mylib.log_print("Rele diferencial")
releDif = hardware.releDif(configs.relayDif_Pin) # relé utilizado para hacer saltar al diferencial
mylib.log_print("Rele contactor")
releContac = hardware.releContac(configs.relayContact_Pin) # relé utilizado para accionar el contactor de 220V
mylib.log_print("Sensor temperatura")
sensor_st = hardware.sensor(configs.sensorTH_Pin)  # sensor del estudio
mylib.log_print("Sensor AC")
AC_sensor = hardware.ACSensor(configs.sensorAC_IN_Pin, configs.sensorAC_OUT_Pin) #sensores de tension AC aguas arriba y abajo del relé principal
mylib.log_print("Sensor DC")
DC_sensor = hardware.DCSensor(configs.sensorDC_Pin) # sensor de tension DC de la bateria
mylib.log_print("Rele cargador")
cargadorBat = hardware.releCarga(configs.batt_Vmin,
                                 configs.batt_Vmax,
                                 configs.debug,
                                 configs.relayCharger_Pin) # Relé que activa el cargador de bateria

wdt = WDT(timeout=WATCHDOG_TIMEOUT_MS)


def shutdown_pc_before_power_cut():
    response = None
    if configs.mqtt_enabled:
        response = mqtt.request(
            b"shutdown",
            expected_response="apagando",
            timeout_ms=5000,
        )

    mylib.log_print(
        f'Respuesta de la computadora: {response}',
        level=mylib.DEBUG,
    )

    if response == "apagando":
        bot.send(
            bot.chat_id,
            "La computadora confirmó la orden de apagado. "
            "Se esperarán 10 segundos antes de cortar la alimentación.",
        )
    else:
        bot.send(
            bot.chat_id,
            "La computadora no confirmó el apagado. Por tratarse de una "
            "emergencia, se cortará la alimentación en 10 segundos.",
        )

    start = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < PC_SHUTDOWN_WAIT_MS:
        wdt.feed()
        time.sleep_ms(250)


while True:
    try:
        if wlan.isconnected():
            if wifi_down_since is not None:
                mylib.log_print('Conexion Wi-Fi recuperada')
                wifi_down_since = None
                wifi_retry_count = 0
                last_wifi_retry = None
                time_flag = False

            if configs.mqtt_enabled:
                if mqtt.connected:
                    mqtt.loop()
                else:
                    now = time.ticks_ms()

                    if (
                        last_mqtt_retry is None
                        or time.ticks_diff(now, last_mqtt_retry)
                            >= MQTT_RETRY_INTERVAL_MS
                    ):
                        last_mqtt_retry = now
                        mqtt.connect()
            
            if not time_flag:
                try:
                    ntptime.host = "pool.ntp.org"
                    ntptime.settime()
                    time_flag = True
                    ntp_recovered = ntp_warning_logged
                    ntp_warning_logged = False
                    mylib.log_print("Sistema iniciado")
                    if ntp_recovered:
                        mylib.log_print("Servicio NTP recuperado")
                    else:
                        mylib.log_print("Hora sincronizada por NTP")
                except OSError as e:
                    if not ntp_warning_logged:
                        mylib.log_print(
                            "No se pudo sincronizar NTP:",
                            repr(e),
                            level=mylib.WARNING,
                            exception=e,
                        )
                        ntp_warning_logged = True
            gc.collect()
            if bot.commands is None:
                commands = bot.getCommands()
                if commands is not None:
                    mylib.log_print(f'Lista de comandos: {commands}')
            else:
                if bot.message_offset is None:
                    bot.get_msg_id()

                if not bot.greeting:
                    bot.greeting = bot.saluda(watchdog_reset)
                    if not bot.greeting:
                        wdt.feed()
                        time.sleep(3)
                        continue

                now = time.ticks_ms()

                if ( last_battery_check is None
                    or time.ticks_diff(now, last_battery_check) >= BATTERY_CHECK_INTERVAL_MS ):
                    Vbat = DC_sensor.getStatus()
                    if (
                        last_battery_log is None
                        or time.ticks_diff(now, last_battery_log)
                            >= BATTERY_LOG_INTERVAL_MS
                    ):
                        mylib.log_print(f"Tension de bateria: {Vbat} V")
                        last_battery_log = now

                    if configs.charger_enabled:
                        previous_charger_status = cargadorBat.status()
                        charger_status = cargadorBat.checkCarga(Vbat)
                        if charger_status is not None and charger_status != previous_charger_status:
                            mylib.log_print(
                                "Cargador de bateria {} con tension {:.2f} V".format(
                                    "encendido" if charger_status else "apagado",
                                    Vbat,
                                )
                            )
                        last_battery_check = now
                
                message_received = bot.read_once()
                if bot.get_updates_failures >= 3:
                    mylib.log_print(
                        "Tres fallos consecutivos de Telegram",
                        level=mylib.WARNING,
                    )
                    bot.get_updates_failures = 0
                    wdt.feed()
                    time.sleep(1)
                    continue

                if message_received:

                    # Analiza el comando recibido y responde
                    if bot.command == '/ping':
                        if bot.reply_ping(bot.chat_id):
                            mylib.log_print("Respuesta al comando /ping enviada")
                        # estado de la computadora
                        mylib.log_print(
                            f"configs.mqtt_enabled: {configs.mqtt_enabled}",
                            level=mylib.DEBUG,
                        )

                        if not configs.mqtt_enabled:
                            pc_status = "MQTT deshabilitado"
                        elif not mqtt.connected:
                            pc_status = "Sin conexión MQTT"
                        else:
                            resp = mqtt.request(
                                b"ping",
                                expected_response="pong",
                                timeout_ms=5000,
                            )
                            mylib.log_print(
                                f'Respuesta de la computadora: {resp}',
                                level=mylib.DEBUG,
                            )
                            if resp == "pong":
                                pc_status = "Encendida"
                            else:
                                pc_status = "Sin respuesta"

                        bot.send(bot.chat_id, "Computadora: " + pc_status)

                    elif bot.command == '/estado':
                        msg = ""
                        # Obtiene los valores de temperatura y humedad del sensor cableado (estudio)
                        if sensor_st.update_values():
                            msg = "Temperatura: {:.1f} °C | Humedad: {:.1f} %".format(sensor_st.get_temp(), sensor_st.get_hum())
                            msg = msg + '\n'
                            mylib.log_print(
                                "Temperatura: {:.1f} °C | Humedad: {:.1f} %".format(sensor_st.get_temp(), sensor_st.get_hum()),
                                level=mylib.DEBUG,
                            )
                        else:
                            msg = 'Temperatura - humedad: sin datos de sensor\n'
                        
                        # Estado de la red de 220V
                        tension_AC_In, hayTension_AC_In = AC_sensor.getStatusAC_In()
                        tension_AC_Out, hayTension_AC_Out = AC_sensor.getStatusAC_Out()

                        mylib.log_print(
                            f"estado: AC In: {tension_AC_In:.0f} V - "
                            f"AC Out: {tension_AC_Out:.0f} V",
                            level=mylib.DEBUG,
                        )

                        
                        if hayTension_AC_In:
                            rele_in_status = "Conectado"
                        else:
                            rele_in_status = "Desconectado"

                        mylib.log_print(
                            f"Energía pilar: {rele_in_status}",
                            level=mylib.DEBUG,
                        )

                        if hayTension_AC_Out:
                            rele_out_status = "Conectado"
                        else:
                            rele_out_status = "Desconectado" 

                        mylib.log_print(
                            "Energía interna: " + rele_out_status,
                            level=mylib.DEBUG,
                        )

                        msg = msg + "Suministro pilar: " + rele_in_status + '\n'
                        msg = msg + "Suministro interno: " + rele_out_status + '\n'
                        msg += "Tensión AC: {:.1f} V\n".format(tension_AC_Out)
                        msg += "Tensión batería: {:.1f} V\n".format(DC_sensor.getStatus())
                        
                        # Estado de la bateria
                        if configs.charger_enabled:
                            msg += "Cargador bateria: " + {0: "Apagado", 1: "Encendido"}.get(cargadorBat.status(), "Estado desconocido") + "\n"
                        else:
                            msg += "Cargador bateria: Deshabilitado\n"
                        
                        # estado de la computadora
                        if not configs.mqtt_enabled:
                            pc_status = "MQTT deshabilitado"
                        elif not mqtt.connected:
                            pc_status = "Sin conexión MQTT"
                        else:
                            resp = mqtt.request(
                                b"status",
                                expected_response="encendida",
                                timeout_ms=5000,
                            )
                            mylib.log_print(
                                f'Respuesta de la computadora: {resp}',
                                level=mylib.DEBUG,
                            )
                            if resp == "encendida":
                                pc_status = "Encendida"
                            else:
                                pc_status = "Sin respuesta"

                        msg = msg + "Computadora: " + pc_status + '\n'
                        msg = msg + mylib.formatTime(time, UTC_OFFSET)

                        if not bot.send(bot.chat_id, msg):
                            mylib.log_print(
                                "Error de respuesta al comando estado",
                                level=mylib.ERROR,
                            )
                        else:
                            mylib.log_print(f"Respuesta al comando /estado: {msg}", level=mylib.DEBUG)
                        
                    elif bot.command == '/cortar':
                        # se activa relé que pone a tierra el vivo de la red de 220V.
                        mylib.log_print(
                            'Ejecutando apagado de emergencia',
                            level=mylib.WARNING,
                        )
                        bot.send(bot.chat_id, "Ok, vamos a cortar la energía")
                        shutdown_pc_before_power_cut()

                        if releDif.shutdown():
                            mylib.log_print("Se corto la energia mediante el rele diferencial")
                            bot.send(bot.chat_id, "Se ha cortado la energía")
                        else:
                            mylib.log_print(
                                "No se pudo accionar el rele diferencial",
                                level=mylib.ERROR,
                            )
                            bot.send(bot.chat_id, "No he logrado cortar la energia")

                    elif bot.command == "/apagar":
                        #Acciona contactor que releva la red de 220V
                        mylib.log_print("Solicitud para apagar la radio")
                        bot.send(bot.chat_id, "Ok, vamos a apagar la radio")

                        # se notifica a la pc que tiene que apagar
                        shutdown_pc_before_power_cut()

                        mylib.log_print("Consultando datos AC", level=mylib.DEBUG)
                        _, AC_in_status = AC_sensor.getStatusAC_In()
                        _, AC_out_status = AC_sensor.getStatusAC_Out()
                        
                        
                        if AC_in_status and AC_out_status:
                            # Se detecta tension arriba y abajo del relé.
                            bot.send(bot.chat_id, "Apagando la radio")
                            releContac.changeStatus()

                            mylib.log_print(
                                "Consultando sensor salida AC",
                                level=mylib.DEBUG,
                            )
                            _, AC_out_status = AC_sensor.getStatusAC_Out()
                            mylib.log_print(
                                f"Respuesta sensor: {AC_out_status}",
                                level=mylib.DEBUG,
                            )
                            if not AC_out_status:
                                msg = "Se ha apagado la radio"
                                mylib.log_print("Radio apagada")
                                bot.send(bot.chat_id, msg)
                            else:
                                msg = "No he logrado apagar la radio"
                                mylib.log_print(
                                    "No se pudo apagar la radio",
                                    level=mylib.ERROR,
                                )
                                bot.send(bot.chat_id, msg)

                                
                        elif AC_in_status and not AC_out_status:
                            mylib.log_print("La radio ya estaba apagada")
                            bot.send(bot.chat_id, "Ya está apagada")

 
                    elif bot.command == "/encender":
                        #Acciona contactor que conecta la red de 220V
                        _, AC_in_status = AC_sensor.getStatusAC_In()
                        _, AC_out_status = AC_sensor.getStatusAC_Out()
                        mylib.log_print("Solicitud para encender la radio")
                        if not AC_out_status:
                            bot.send(bot.chat_id, "Encendiendo la radio")
                            releContac.changeStatus()
                            time.sleep(0.5)
                            _, AC_out_status = AC_sensor.getStatusAC_Out()
                            if AC_out_status:
                                msg = "Se ha encendido la radio"
                                mylib.log_print("Radio encendida")
                                bot.send(bot.chat_id, msg)
                            else:
                                msg = "Parece que no lo he logrado"
                                mylib.log_print(
                                    "No se pudo encender la radio",
                                    level=mylib.ERROR,
                                )
                                bot.send(bot.chat_id, "Parece que no lo he logrado")


                        elif AC_in_status and AC_out_status:
                            mylib.log_print("La radio ya estaba encendida")
                            bot.send(bot.chat_id, "Ya está encendida")



                    elif bot.command == '/reset':
                        mylib.log_print(
                            'Reinicio de dispositivo solicitado',
                            level=mylib.WARNING,
                        )
                        delay = configs.reset_delay
                        bot.send(bot.chat_id, f'Ok, voy a reiniciarme en {delay} segundos.')
                        time.sleep(delay)
                        reset()
        else:
            now = time.ticks_ms()

            if wifi_down_since is None:
                wifi_down_since = now
                mylib.log_print(
                    'Conexion Wi-Fi perdida',
                    level=mylib.WARNING,
                )

            if time.ticks_diff(now, wifi_down_since) >= WIFI_RESET_AFTER_MS:
                mylib.log_print(
                    'Wi-Fi no se recupero; reiniciando dispositivo',
                    level=mylib.ERROR,
                )
                reset()

            if (
                last_wifi_retry is None
                or time.ticks_diff(now, last_wifi_retry)
                    >= WIFI_RETRY_INTERVAL_MS
            ):
                last_wifi_retry = now
                wifi_retry_count += 1

                try:
                    if wifi_retry_count % WIFI_REINIT_AFTER == 0:
                        mylib.log_print(
                            'Reinicializando interfaz Wi-Fi',
                            level=mylib.WARNING,
                        )
                        wlan.active(False)
                        time.sleep_ms(250)
                        wlan.active(True)
                        wlan.config(pm=wlan.PM_NONE)

                    wlan.connect(configs.wifi_ssid, configs.wifi_password)
                except OSError as e:
                    mylib.log_print(
                        'Error intentando reconectar Wi-Fi:',
                        repr(e),
                        level=mylib.WARNING,
                        exception=e,
                    )

            wdt.feed()
            time.sleep_ms(250)
            continue
    
        time.sleep(3)
        gc.collect()
        t = time.localtime(time.time() + UTC_OFFSET)
        if t[4] == 0 and t[5] < 10 and check_internet_flag:
            check_internet_flag = False
            if not bot.test_connection():
                mylib.log_print("Check de internet: Error", level=mylib.WARNING)

        elif t[4] != 0:
            check_internet_flag = True

        wdt.feed()
    
    except Exception as e:
        mylib.log_print(
            'Error en loop principal:',
            e,
            level=mylib.ERROR,
            exception=e,
        )
        gc.collect()
        time.sleep(3)

    
